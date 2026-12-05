import { useEffect, useMemo, useRef, useState } from "react";
import type { AgentDebugInfo, AgentEvent, AgentName } from "../types";

interface AgentMeta {
  label: string;
  colorClass: string;
  icon: string;
}

const AGENT_META: Record<AgentName, AgentMeta> = {
  scout: { label: "Scout", colorClass: "agent-scout", icon: "M12 4a8 8 0 1 0 5.3 14l3.3 3.3 1.4-1.4-3.3-3.3A8 8 0 0 0 12 4zm0 2a6 6 0 1 1 0 12 6 6 0 0 1 0-12z" },
  tactician: { label: "Tactician", colorClass: "agent-tactician", icon: "M12 2l3 7h7l-5.5 4.5 2 7L12 16l-6.5 4.5 2-7L2 9h7z" },
  critic: { label: "Critic", colorClass: "agent-critic", icon: "M12 3v18m-7-5l3-7 3 7H5zm10 0l3-7 3 7h-6zM5 19h14" },
  chief: { label: "Chief", colorClass: "agent-chief", icon: "M3 18h18v2H3v-2zm1-2L2 7l5.5 4L12 4l4.5 7L22 7l-2 9H4z" },
  economy: { label: "Steward", colorClass: "agent-economy", icon: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm1 5v2.1c1.7.3 3 1.5 3 3.1h-2c0-.8-.7-1.4-1.8-1.4s-1.8.5-1.8 1.2c0 .8.6 1.1 2.2 1.5 2 .5 3.4 1.3 3.4 3.2 0 1.6-1.2 2.8-3 3.2V20h-2v-1.1c-1.8-.3-3.2-1.5-3.2-3.3h2c0 .9.8 1.6 2.1 1.6 1.2 0 1.9-.5 1.9-1.3 0-.8-.6-1.2-2.2-1.6-1.9-.5-3.4-1.2-3.4-3.1 0-1.6 1.2-2.8 3-3.1V7h2z" },
  system: { label: "Ledger", colorClass: "agent-system", icon: "M4 4h16v16H4V4zm3 4v2h10V8H7zm0 4v2h10v-2H7zm0 4v2h6v-2H7z" },
};

function formatTargetLabel(to: string | undefined, agent: AgentName): string | null {
  if (!to || to === agent) return null;
  if (to === "all") return "All";
  const meta = AGENT_META[to as AgentName];
  return meta ? meta.label : to;
}

function getOutcomeTone(ev: AgentEvent): "reject" | "approve" | "neutral" {
  const verdict = typeof ev.data?.verdict === "string" ? ev.data.verdict : "";
  const lower = ev.text.toLowerCase();
  if (
    ev.kind === "error" ||
    verdict === "reject" ||
    verdict === "veto" ||
    verdict === "block" ||
    lower.includes("rejected:") ||
    lower.includes("vetoed") ||
    lower.includes("chief veto") ||
    lower.includes("hero_war_conflict:") ||
    lower.includes("overlaps war window")
  ) {
    return "reject";
  }
  if (
    ev.kind === "final" ||
    verdict === "accept" ||
    verdict === "approve" ||
    lower.includes("accepted:") ||
    lower.includes("approved")
  ) {
    return "approve";
  }
  return "neutral";
}

function isExperimentRow(ev: AgentEvent): boolean {
  return Boolean(
    ev.data?.is_experiment ||
      ev.data?.is_experiment_summary ||
      ev.text.startsWith("Experiment "),
  );
}

interface AgentLogProps {
  events: AgentEvent[];
  isRunning: boolean;
  title?: string;
}

export function AgentLog({ events, isRunning, title = "War Council Chronicle" }: AgentLogProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const [showRawIO, setShowRawIO] = useState(false);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) {
      el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    }
  }, [events.length]);

  const debugEvents = events.filter((ev) => Boolean(ev.data?.debug));

  const groupedRounds = useMemo(() => {
    const groups: Array<{ round: number; items: Array<{ ev: AgentEvent; idx: number }> }> = [];
    for (let i = 0; i < events.length; i += 1) {
      const ev = events[i];
      const round = ev.round ?? 0;
      const lastGroup = groups.at(-1);
      if (!lastGroup || lastGroup.round !== round) {
        groups.push({ round, items: [{ ev, idx: i }] });
      } else {
        lastGroup.items.push({ ev, idx: i });
      }
    }
    return groups;
  }, [events]);

  return (
    <section className="panel wood-frame agent-log-panel" aria-label={title}>
      <header className="panel-header">
        <div className="panel-title-wrap">
          <h2>{title}</h2>
          <span className="pill badge-count">{events.length} entries</span>
        </div>
        <div className="panel-actions">
          {isRunning && <span className="pill live-pill">Streaming…</span>}
          <button
            type="button"
            className={`btn btn-sm ${showRawIO ? "btn-gold" : "btn-wood"}`}
            aria-pressed={showRawIO}
            onClick={() => setShowRawIO((v) => !v)}
          >
            Show raw agent I/O
          </button>
        </div>
      </header>

      <div ref={scrollRef} className="agent-log-scroll">
        {events.length === 0 ? (
          <p className="empty-hint">Waiting for council dispatches…</p>
        ) : (
          groupedRounds.map((group) => (
            <div key={`round-${group.round}`} className="log-round-group">
              <div className="log-round-header">
                <span>{group.round === 0 ? "Round 0 · Scouting" : `Round ${group.round}`}</span>
              </div>
              {group.items.map(({ ev, idx }) => {
                const meta = AGENT_META[ev.agent] ?? AGENT_META.system;
                const toLabel = formatTargetLabel(ev.to, ev.agent);
                const tone = getOutcomeTone(ev);
                const debug = ev.data?.debug as AgentDebugInfo | undefined;

                if (isExperimentRow(ev)) {
                  const before =
                    typeof ev.data?.before_p_3star === "number"
                      ? Math.round(ev.data.before_p_3star * 100)
                      : null;
                  const after =
                    typeof ev.data?.after_p_3star === "number"
                      ? Math.round(ev.data.after_p_3star * 100)
                      : null;
                  const isSummary = Boolean(ev.data?.is_experiment_summary);

                  return (
                    <div
                      key={`${idx}-${ev.t}-${ev.agent}`}
                      className={`experiment-row ${isSummary ? "is-summary" : ""}`}
                    >
                      <div className="experiment-row-text">
                        <span className="experiment-badge">{isSummary ? "Summary" : "Tune"}</span>
                        <span>{ev.text}</span>
                      </div>
                      {before !== null && after !== null && (
                        <div className="experiment-bar-wrap" aria-label={`3-star ${before}% to ${after}%`}>
                          <div className="experiment-bar-track">
                            <div
                              className="experiment-bar-before"
                              style={{ width: `${Math.min(100, Math.max(0, before))}%` }}
                            />
                            <div
                              className="experiment-bar-after"
                              style={{ width: `${Math.min(100, Math.max(0, after))}%` }}
                            />
                          </div>
                          <span className="experiment-pcts">
                            {before}% → {after}%
                          </span>
                        </div>
                      )}
                    </div>
                  );
                }

                return (
                  <article
                    key={`${idx}-${ev.t}-${ev.agent}`}
                    className={`log-bubble ${meta.colorClass} tone-${tone} ${ev.kind === "thinking" ? "is-thinking" : ""}`}
                  >
                    <div className="log-bubble-head">
                      <span className="agent-tag">
                        <svg className="agent-icon" viewBox="0 0 24 24" aria-hidden="true">
                          <path fill="currentColor" d={meta.icon} />
                        </svg>
                        <strong>{meta.label}</strong>
                        {toLabel && (
                          <span className="route-arrow">
                            → <strong>{toLabel}</strong>
                          </span>
                        )}
                      </span>
                      <span className="log-meta">
                        <span className="kind-chip">{ev.kind}</span>
                        <time>{ev.t.toFixed(1)}s</time>
                      </span>
                    </div>
                    <p className="log-text">{ev.text}</p>
                    {showRawIO && debug && (
                      <div className="debug-io-box">
                        <div className="debug-io-meta">
                          <strong>Model:</strong> {debug.provider} / {debug.model}
                        </div>
                        <div className="debug-io-meta">
                          <strong>Prompt:</strong> {debug.prompt_summary}
                        </div>
                        <pre className="debug-io-json">
                          {JSON.stringify(debug.raw_output, null, 2)}
                        </pre>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          ))
        )}
      </div>

      {showRawIO && (
        <div className="debug-footer">
          Live model dispatches recorded: {debugEvents.length}
        </div>
      )}
    </section>
  );
}
