import { useEffect, useMemo, useState } from "react";
import { extractBestReplay } from "../api";
import type { BaseMap, BattleResult, CriticFindings, ReplayFrame } from "../types";
import { IsometricCanvas } from "./IsometricCanvas";

interface ReplayViewProps {
  base: BaseMap;
  result: BattleResult | null;
  findings?: CriticFindings | null;
  offlineMode: boolean;
  hasSavedRun: boolean;
  onReplayDemo: () => void;
}

function getFrameAt(frames: ReplayFrame[], t: number): ReplayFrame | null {
  if (!frames.length) return null;
  let chosen = frames[0];
  for (const f of frames) {
    if (f.t <= t) chosen = f;
    else break;
  }
  return chosen;
}

export function ReplayView({
  base,
  result,
  findings = null,
  offlineMode,
  hasSavedRun,
  onReplayDemo,
}: ReplayViewProps) {
  const replay = useMemo(() => extractBestReplay(result), [result]);
  const duration = replay?.duration ?? (replay?.frames?.at(-1)?.t ?? 0);

  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<1 | 2>(1);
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

  return (
    <div className="replay-tab-layout">
      <section className="panel wood-frame replay-tab-card">
        <header className="panel-header">
          <div className="panel-title-wrap">
            <h2>Isometric Battle Replay</h2>
            <span className="pill">{replay ? `${duration.toFixed(1)}s` : "Run Analyse first"}</span>
            {offlineMode && <span className="pill pill-warn-inline">Offline Demo</span>}
          </div>
          <button type="button" className="btn btn-wood btn-sm" onClick={onReplayDemo}>
            Replay demo {hasSavedRun ? "(saved)" : "(sample)"}
          </button>
        </header>

        <IsometricCanvas
          base={base}
          mode="replay"
          findings={findings}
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
            {([1, 2] as const).map((s) => (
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
  );
}
