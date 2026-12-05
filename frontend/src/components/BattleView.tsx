import { useEffect, useMemo, useState } from "react";
import { extractBestReplay } from "../api";
import { buildTransformFromCorners } from "../homography";
import type { AgentEvent, BaseMap, BattleResult, ReplayFrame, TransformData } from "../types";
import { AgentLog } from "./AgentLog";
import { AgentNetwork } from "./AgentNetwork";
import { IsometricCanvas } from "./IsometricCanvas";
import { ScreenshotPlanCanvas } from "./ScreenshotPlanCanvas";

interface BattleViewProps {
  base: BaseMap;
  screenshotUrl: string;
  transform: TransformData | null;
  events: AgentEvent[];
  result: BattleResult | null;
  isRunning: boolean;
  offlineMode: boolean;
  hasSavedRun: boolean;
  onReplayDemo: () => void;
  onOpenRaidMode: () => void;
}

const DEFAULT_FALLBACK_TRANSFORM: TransformData = buildTransformFromCorners(
  {
    top: [960, 290],
    right: [1730, 955],
    bottom: [960, 1615],
    left: [190, 955],
  },
  { width: 1920, height: 1920 },
);

function getFrameAt(frames: ReplayFrame[], t: number): ReplayFrame | null {
  if (!frames.length) return null;
  let chosen = frames[0];
  for (const f of frames) {
    if (f.t <= t) chosen = f;
    else break;
  }
  return chosen;
}

export function BattleView({
  base,
  screenshotUrl,
  transform,
  events,
  result,
  isRunning,
  offlineMode,
  hasSavedRun,
  onReplayDemo,
  onOpenRaidMode,
}: BattleViewProps) {
  const replay = useMemo(() => extractBestReplay(result), [result]);
  const finalPlan = result?.final_plan ?? result?.best?.plan ?? null;
  const trapZones = result?.briefing?.trap_zones ?? [];
  const duration = replay?.duration ?? (replay?.frames?.at(-1)?.t ?? 0);

  const [blueprintTab, setBlueprintTab] = useState<"screenshot" | "isometric">("screenshot");
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<1 | 2 | 4>(2);
  const [currentTime, setCurrentTime] = useState(0);

  useEffect(() => {
    setCurrentTime(0);
    setPlaying(Boolean(replay));
  }, [replay]);

  useEffect(() => {
    if (!playing || !replay || duration <= 0) return;
    let lastTs = performance.now();
    let rafId = 0;

    const tick = (now: number) => {
      const dt = (now - lastTs) / 1000;
      lastTs = now;
      setCurrentTime((prev) => {
        const next = prev + dt * speed;
        if (next >= duration) {
          setPlaying(false);
          return duration;
        }
        return next;
      });
      rafId = requestAnimationFrame(tick);
    };

    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, [playing, speed, duration, replay]);

  const activeFrame = useMemo(
    () => (replay ? getFrameAt(replay.frames, currentTime) : null),
    [replay, currentTime],
  );

  const totalBuildings = Math.max(1, base.buildings.length);
  const destroyedCount = activeFrame?.destroyed.length ?? 0;
  const destructionPct = replay
    ? currentTime >= duration - 0.05
      ? replay.destruction
      : Math.round((1000 * destroyedCount) / totalBuildings) / 10
    : 0;
  const thDestroyed = Boolean(
    activeFrame?.destroyed.some((id) =>
      base.buildings.some((b) => b.id === id && b.type === "town_hall"),
    ),
  );
  const liveStars = replay
    ? currentTime >= duration - 0.05
      ? replay.stars
      : (destructionPct >= 50 ? 1 : 0) + (thDestroyed ? 1 : 0) + (destroyedCount === totalBuildings ? 1 : 0)
    : 0;
  const troopsAlive = activeFrame ? activeFrame.troops.length : replay?.troops_deployed ?? 0;

  const activeTransform = transform?.inverse_matrix ? transform : DEFAULT_FALLBACK_TRANSFORM;
  const rejectedCritiques = useMemo(
    () => (result?.critiques ?? []).filter((c) => c.verdict === "reject"),
    [result],
  );
  const experimentSummaries = useMemo(
    () => events.filter((ev) => Boolean(ev.data?.is_experiment_summary)),
    [events],
  );

  return (
    <div className="battle-layout">
      <div className="battle-toolbar">
        <div className="battle-toolbar-info">
          <span className="pill">{base.name || "War Base"}</span>
          {offlineMode && (
            <span className="pill pill-warn-inline">
              Offline Chronicle Mode — fallback / saved demo
            </span>
          )}
        </div>
        <button
          type="button"
          className="btn btn-wood btn-sm"
          onClick={onReplayDemo}
          title="Replay the last saved run's events at real speed (or sample demo if none saved)"
        >
          Replay demo {hasSavedRun ? "(saved)" : "(sample)"}
        </button>
      </div>

      <AgentNetwork events={events} isRunning={isRunning} />

      {result && result.verdict && (
        <section className="panel wood-frame summary-card" aria-label="War Council Summary">
          <header className="panel-header">
            <div className="panel-title-wrap">
              <h2>Council Decision Summary</h2>
              <span className={`pill ${result.verdict.verdict === "approve" ? "pill-ok" : "pill-bad"}`}>
                {result.verdict.verdict === "approve" ? "Approved" : "Vetoed"}
              </span>
              <span className="pill badge-count">Rounds: {result.round ?? 1}</span>
            </div>
            {result.verdict.callout_script.length > 0 && (
              <button type="button" className="btn btn-gold btn-sm" onClick={onOpenRaidMode}>
                Launch Raid Mode ({result.verdict.callout_script.length} cues)
              </button>
            )}
          </header>

          <div className="summary-grid">
            <div className="summary-block">
              <h3>Rejected Plans &amp; Why</h3>
              {rejectedCritiques.length === 0 ? (
                <p className="summary-muted">No plans rejected in this run.</p>
              ) : (
                <ul className="summary-list">
                  {rejectedCritiques.map((c, idx) => (
                    <li key={`${c.plan}-${idx}`}>
                      <strong>{c.plan}</strong>
                      {typeof c.round === "number" ? ` (Round ${c.round})` : ""}: {c.reason}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="summary-block">
              <h3>Critic&apos;s Self-Improvement</h3>
              {experimentSummaries.length === 0 ? (
                <p className="summary-muted">
                  Best odds:{" "}
                  {typeof result.best?.summary?.p_3star === "number"
                    ? `${Math.round(result.best.summary.p_3star * 100)}% 3-star`
                    : "n/a"}
                </p>
              ) : (
                <ul className="summary-list">
                  {experimentSummaries.map((ev, idx) => (
                    <li key={`exp-sum-${idx}`}>{ev.text}</li>
                  ))}
                </ul>
              )}
            </div>

            <div className="summary-block">
              <h3>Final Plan</h3>
              <p>
                <strong>{finalPlan?.name ?? "Winning plan"}:</strong> {result.verdict.player_plan}
              </p>
              {result.verdict.clan_castle_request && (
                <p className="summary-muted">CC Request: {result.verdict.clan_castle_request}</p>
              )}
            </div>

            <div className="summary-block">
              <h3>Callout Script</h3>
              {result.verdict.callout_script.length === 0 ? (
                <p className="summary-muted">No timed callouts generated.</p>
              ) : (
                <ol className="summary-list">
                  {result.verdict.callout_script.map((line, idx) => (
                    <li key={`cue-${idx}`}>{line}</li>
                  ))}
                </ol>
              )}
            </div>
          </div>
        </section>
      )}

      <div className="battle-grid">
        <AgentLog events={events} isRunning={isRunning} title="War Room Chronicle" />

        <section className="panel wood-frame">
          <header className="panel-header">
            <div className="panel-title-wrap">
              <h2>Tactical Blueprint</h2>
              {finalPlan && <span className="pill">{finalPlan.name}</span>}
            </div>
            {result?.verdict && (
              <span className={`pill ${result.verdict.verdict === "approve" ? "pill-ok" : "pill-bad"}`}>
                Chief: {result.verdict.verdict}
              </span>
            )}
          </header>

          <div className="subtabs" role="tablist" aria-label="Blueprint view mode">
            <button
              type="button"
              role="tab"
              aria-selected={blueprintTab === "screenshot"}
              className="subtab"
              onClick={() => setBlueprintTab("screenshot")}
            >
              Real Screenshot
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={blueprintTab === "isometric"}
              className="subtab"
              onClick={() => setBlueprintTab("isometric")}
            >
              Isometric
            </button>
          </div>

          <div role="tabpanel">
            {blueprintTab === "screenshot" ? (
              <ScreenshotPlanCanvas
                imageUrl={screenshotUrl}
                transform={activeTransform}
                base={base}
                plan={finalPlan}
                trapZones={trapZones}
              />
            ) : (
              <IsometricCanvas
                base={base}
                mode="blueprint"
                plan={finalPlan}
                trapZones={trapZones}
              />
            )}
          </div>

          <div className="legend-row">
            <span className="legend-item">
              <i className="swatch swatch-arrow" /> Deploy Arrow
            </span>
            <span className="legend-item">
              <i className="swatch swatch-heal" /> Heal
            </span>
            <span className="legend-item">
              <i className="swatch swatch-freeze" /> Freeze
            </span>
            <span className="legend-item">
              <i className="swatch swatch-trap" /> Trap Likelihood
            </span>
          </div>

          {result?.verdict?.player_plan && (
            <div className="parchment-inset">
              <p>{result.verdict.player_plan}</p>
              {result.verdict.callout_script.length > 0 && (
                <button type="button" className="btn btn-gold btn-sm" onClick={onOpenRaidMode}>
                  Launch Raid Mode ({result.verdict.callout_script.length} cues)
                </button>
              )}
            </div>
          )}
        </section>

        <section className="panel wood-frame">
          <header className="panel-header">
            <div className="panel-title-wrap">
              <h2>Battle Replay</h2>
              <span className="pill">{replay ? `${duration.toFixed(1)}s` : "Pending"}</span>
            </div>
          </header>

          <IsometricCanvas
            base={base}
            mode="replay"
            replay={replay}
            currentTime={currentTime}
          />

          <div className="telemetry-bar">
            <div className="telemetry-cell">
              <span>Stars</span>
              <strong className="stars-display" aria-label={`${liveStars} of 3 stars`}>
                {"★".repeat(liveStars)}
                {"☆".repeat(Math.max(0, 3 - liveStars))}
              </strong>
            </div>
            <div className="telemetry-cell">
              <span>Destruction</span>
              <strong>{destructionPct.toFixed(1)}%</strong>
            </div>
            <div className="telemetry-cell">
              <span>Troops Alive</span>
              <strong>
                {troopsAlive}
                {replay ? ` / ${replay.troops_deployed}` : ""}
              </strong>
            </div>
          </div>

          <div className="replay-controls">
            <button
              type="button"
              className="btn btn-gold btn-sm"
              disabled={!replay}
              onClick={() => {
                if (currentTime >= duration) setCurrentTime(0);
                setPlaying((p) => !p);
              }}
            >
              {playing ? "Pause" : currentTime >= duration && duration > 0 ? "Replay" : "Play"}
            </button>

            <div className="speed-group" role="group" aria-label="Playback speed">
              {([1, 2, 4] as const).map((s) => (
                <button
                  key={s}
                  type="button"
                  className={`btn btn-sm ${speed === s ? "btn-gold" : "btn-wood"}`}
                  onClick={() => setSpeed(s)}
                >
                  {s}x
                </button>
              ))}
            </div>

            <input
              type="range"
              aria-label="Replay timeline scrubber"
              className="scrubber"
              min={0}
              max={Math.max(0.5, duration)}
              step={0.1}
              value={currentTime}
              disabled={!replay}
              onChange={(e) => {
                setPlaying(false);
                setCurrentTime(Number(e.target.value));
              }}
            />
            <span className="time-readout">
              {currentTime.toFixed(1)}s / {duration.toFixed(1)}s
            </span>
          </div>
        </section>
      </div>
    </div>
  );
}
