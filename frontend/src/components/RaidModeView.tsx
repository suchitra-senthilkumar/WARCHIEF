import { useEffect, useMemo, useRef, useState } from "react";
import { SAMPLE_BATTLE_RESULT } from "../data/demo";

interface RaidModeViewProps {
  callouts: string[];
  planName?: string;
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

export function RaidModeView({ callouts, planName }: RaidModeViewProps) {
  const script = callouts.length > 0 ? callouts : SAMPLE_BATTLE_RESULT.verdict?.callout_script ?? [];
  const cues = useMemo(() => script.map((c, i) => parseCue(c, i)), [script]);

  const [active, setActive] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [spokenIdx, setSpokenIdx] = useState<number>(-1);
  const spokenSetRef = useRef<Set<number>>(new Set());

  const speechSupported = typeof window !== "undefined" && "speechSynthesis" in window;

  const speak = (text: string) => {
    if (!speechSupported) return;
    const utt = new SpeechSynthesisUtterance(text);
    utt.rate = 1.05;
    window.speechSynthesis.speak(utt);
  };

  useEffect(() => {
    return () => {
      if (speechSupported) window.speechSynthesis.cancel();
    };
  }, [speechSupported]);

  useEffect(() => {
    if (!active) return;
    spokenSetRef.current = new Set();
    const startMs = performance.now();

    const triggerDue = (sec: number) => {
      for (const cue of cues) {
        if (!spokenSetRef.current.has(cue.index) && sec >= cue.atSeconds) {
          spokenSetRef.current.add(cue.index);
          setSpokenIdx(cue.index);
          speak(cue.raw);
        }
      }
    };

    triggerDue(0);
    const id = window.setInterval(() => {
      const sec = (performance.now() - startMs) / 1000;
      setElapsed(sec);
      triggerDue(sec);
      const maxCue = cues.at(-1)?.atSeconds ?? 0;
      if (sec >= maxCue + 4) {
        setActive(false);
      }
    }, 100);

    return () => {
      window.clearInterval(id);
    };
  }, [active, cues]);

  const handleStart = () => {
    if (speechSupported) window.speechSynthesis.cancel();
    setElapsed(0);
    setSpokenIdx(-1);
    setActive(true);
  };

  const handleStop = () => {
    setActive(false);
    if (speechSupported) window.speechSynthesis.cancel();
  };

  return (
    <div className="raid-layout">
      <section className="panel parchment-card raid-card">
        <header className="panel-header">
          <div className="panel-title-wrap">
            <h2>Raid Voice Caller</h2>
            {planName && <span className="pill">{planName}</span>}
          </div>
          <span className="pill timer-pill">{elapsed.toFixed(1)}s</span>
        </header>

        <p className="lead">
          Timed tactical callouts from the Chief Reviewer. Press <strong>Start</strong> to track
          battle seconds and hear each cue read aloud via the Web Speech API.
        </p>

        {!speechSupported && (
          <div className="banner banner-warn">
            Web Speech API is unavailable in this browser — visual timed callouts remain active.
          </div>
        )}

        <div className="cta-row">
          <button type="button" className="btn btn-gold" onClick={handleStart} disabled={active}>
            {active ? "Raid In Progress…" : "Start"}
          </button>
          <button type="button" className="btn btn-wood" onClick={handleStop} disabled={!active}>
            Stop
          </button>
        </div>

        <ol className="callout-list">
          {cues.map((cue) => {
            const isCurrent = cue.index === spokenIdx;
            const isDone = spokenIdx > cue.index;
            return (
              <li
                key={cue.index}
                className={`callout-item ${isCurrent ? "callout-active" : isDone ? "callout-done" : ""}`}
              >
                <span className="cue-time">{cue.atSeconds}s</span>
                <span className="cue-text">{cue.raw}</span>
                <button
                  type="button"
                  className="btn btn-wood btn-sm"
                  onClick={() => speak(cue.raw)}
                  disabled={!speechSupported}
                >
                  Speak
                </button>
              </li>
            );
          })}
        </ol>
      </section>
    </div>
  );
}
