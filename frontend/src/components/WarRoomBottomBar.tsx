import { useEffect, useMemo, useRef, useState } from "react";
import type { ChiefVerdict, Plan } from "../types";

interface WarRoomBottomBarProps {
  plan: Plan;
  verdict: ChiefVerdict;
  runKey: number;
}

interface ParsedCue {
  index: number;
  atSeconds: number;
  raw: string;
}

function parseCue(raw: string, index: number): ParsedCue {
  const match = raw.match(/^\s*(\d+(?:\.\d+)?)\s*s\b/i);
  const atSeconds = match ? Number(match[1]) : index * 4;
  return { index, atSeconds, raw };
}

export function WarRoomBottomBar({ plan, verdict, runKey }: WarRoomBottomBarProps) {
  const cues = useMemo(
    () => (verdict.callout_script ?? []).map((line, i) => parseCue(line, i)),
    [verdict.callout_script],
  );

  const armySummary = useMemo(() => {
    const counts = new Map<string, number>();
    for (const dep of plan.deployments) {
      counts.set(dep.troop, (counts.get(dep.troop) ?? 0) + dep.count);
    }
    return Array.from(counts.entries()).map(([troop, count]) => ({ troop, count }));
  }, [plan.deployments]);

  const sortedSpells = useMemo(
    () => [...plan.spells].sort((a, b) => a.at - b.at),
    [plan.spells],
  );

  const speechSupported = typeof window !== "undefined" && "speechSynthesis" in window;
  const [muted, setMuted] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [activeIdx, setActiveIdx] = useState(-1);
  const [replayNonce, setReplayNonce] = useState(0);
  const spokenSetRef = useRef<Set<number>>(new Set());

  useEffect(() => {
    if (cues.length === 0) return;
    if (speechSupported) {
      window.speechSynthesis.cancel();
    }
    spokenSetRef.current = new Set();
    setActiveIdx(-1);
    setSpeaking(true);
    const startMs = performance.now();

    const triggerDue = (sec: number) => {
      for (const cue of cues) {
        if (!spokenSetRef.current.has(cue.index) && sec >= cue.atSeconds) {
          spokenSetRef.current.add(cue.index);
          setActiveIdx(cue.index);
          if (speechSupported && !muted) {
            const utt = new SpeechSynthesisUtterance(cue.raw);
            utt.rate = 1.05;
            window.speechSynthesis.speak(utt);
          }
        }
      }
    };

    triggerDue(0);
    const id = window.setInterval(() => {
      const sec = (performance.now() - startMs) / 1000;
      triggerDue(sec);
      const lastSec = cues.at(-1)?.atSeconds ?? 0;
      if (sec >= lastSec + 4) {
        setSpeaking(false);
        window.clearInterval(id);
      }
    }, 100);

    return () => {
      window.clearInterval(id);
      if (speechSupported) window.speechSynthesis.cancel();
    };
  }, [runKey, replayNonce, cues, muted, speechSupported]);

  return (
    <section className="panel wood-frame bottom-blueprint-bar" aria-label="Approved Attack Blueprint Summary">
      <div className="bottom-bar-grid">
        <div className="bottom-block">
          <h3>Army Composition</h3>
          <div className="chip-row">
            {armySummary.map((item) => (
              <span key={item.troop} className="army-chip">
                <strong>{item.count}x</strong> {item.troop.replace(/_/g, " ")}
              </span>
            ))}
            {verdict.clan_castle_request && (
              <span className="army-chip cc-chip">CC: {verdict.clan_castle_request}</span>
            )}
          </div>
        </div>

        <div className="bottom-block">
          <h3>Spell Timeline</h3>
          <div className="chip-row">
            {sortedSpells.length === 0 ? (
              <span className="summary-muted">No spells</span>
            ) : (
              sortedSpells.map((sp, i) => (
                <span key={`${sp.spell}-${i}`} className={`spell-chip spell-${sp.spell}`}>
                  <strong>{sp.at.toFixed(0)}s</strong> {sp.spell}
                </span>
              ))
            )}
          </div>
        </div>

        <div className="bottom-block bottom-callout-block">
          <div className="callout-bar-head">
            <h3>Live Raid Callouts {speaking ? "· Speaking" : ""}</h3>
            <div className="panel-actions">
              <button
                type="button"
                className="btn btn-sm btn-wood"
                onClick={() => setMuted((m) => !m)}
              >
                {muted ? "Unmute" : "Mute"}
              </button>
              <button
                type="button"
                className="btn btn-sm btn-gold"
                onClick={() => setReplayNonce((n) => n + 1)}
              >
                Replay Voice
              </button>
            </div>
          </div>

          <ol className="bottom-cue-list">
            {cues.map((cue) => {
              const isActive = cue.index === activeIdx;
              const isDone = activeIdx > cue.index;
              return (
                <li
                  key={cue.index}
                  className={`bottom-cue-item ${isActive ? "is-active" : ""} ${isDone ? "is-done" : ""}`}
                >
                  <span className="cue-time">{cue.atSeconds}s</span>
                  <span className="cue-body">{cue.raw.replace(/^\s*\d+(?:\.\d+)?\s*s\s*:?\s*/i, "")}</span>
                </li>
              );
            })}
          </ol>
        </div>
      </div>
    </section>
  );
}
