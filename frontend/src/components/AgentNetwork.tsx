import { useEffect, useMemo, useState } from "react";
import type { AgentEvent, AgentName } from "../types";

interface AgentNetworkProps {
  events: AgentEvent[];
  isRunning: boolean;
}

type NetworkAgent = "scout" | "tactician" | "critic" | "chief";

const NODES: Array<{
  id: NetworkAgent;
  label: string;
  role: string;
  x: number;
  y: number;
  color: string;
}> = [
  { id: "scout", label: "Scout", role: "Base Recon", x: 110, y: 68, color: "#0ea5e9" },
  { id: "tactician", label: "Tactician", role: "Strike Plans", x: 310, y: 68, color: "#a855f7" },
  { id: "critic", label: "Critic", role: "Sim & Tune", x: 510, y: 68, color: "#f97316" },
  { id: "chief", label: "Chief", role: "Final Verdict", x: 710, y: 68, color: "#eab308" },
];

function getNodePos(id: string) {
  return NODES.find((n) => n.id === id) ?? null;
}

export function AgentNetwork({ events, isRunning }: AgentNetworkProps) {
  const latest = events.at(-1) ?? null;
  const activeAgent: AgentName | null = latest?.agent ?? null;
  const targetAgent = latest?.to ?? null;
  const currentRound = latest?.round ?? 0;

  const [pulseKey, setPulseKey] = useState(0);
  const [dotProgress, setDotProgress] = useState(1);

  useEffect(() => {
    if (!latest) return;
    setPulseKey((k) => k + 1);
    setDotProgress(0);

    const start = performance.now();
    const durationMs = 550;
    let raf = 0;
    const step = (now: number) => {
      const p = Math.min(1, (now - start) / durationMs);
      setDotProgress(p);
      if (p < 1) {
        raf = requestAnimationFrame(step);
      }
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [events.length, latest]);

  const edgePacket = useMemo(() => {
    if (!latest) return null;
    const from = getNodePos(latest.agent);
    if (!from) return null;

    if (latest.to === "all") {
      return { type: "broadcast" as const, from, color: from.color };
    }
    const to = latest.to ? getNodePos(latest.to) : null;
    if (!to || to.id === from.id) {
      return { type: "self" as const, from, color: from.color };
    }

    // Straight or curved path matching the arrows
    const isFeedback = from.id === "critic" && to.id === "tactician";
    const isVetoFeedback = from.id === "chief" && to.id === "tactician";

    if (isFeedback) {
      const t = dotProgress;
      const cx = (from.x + to.x) / 2;
      const cy = 122;
      const x = (1 - t) * (1 - t) * from.x + 2 * (1 - t) * t * cx + t * t * to.x;
      const y = (1 - t) * (1 - t) * (from.y + 18) + 2 * (1 - t) * t * cy + t * t * (to.y + 18);
      return { type: "point" as const, x, y, color: "#ef4444" };
    }

    if (isVetoFeedback) {
      const t = dotProgress;
      const cx = (from.x + to.x) / 2;
      const cy = 16;
      const x = (1 - t) * (1 - t) * from.x + 2 * (1 - t) * t * cx + t * t * to.x;
      const y = (1 - t) * (1 - t) * (from.y - 18) + 2 * (1 - t) * t * cy + t * t * (to.y - 18);
      return { type: "point" as const, x, y, color: "#ef4444" };
    }

    const x = from.x + (to.x - from.x) * dotProgress;
    const y = from.y + (to.y - from.y) * dotProgress;
    return { type: "point" as const, x, y, color: from.color };
  }, [latest, dotProgress]);

  return (
    <section className="panel wood-frame agent-network-panel" aria-label="Agent communication network">
      <div className="network-head">
        <div className="panel-title-wrap">
          <h2>War Council Network</h2>
          <span className="pill">
            {latest ? (currentRound === 0 ? "Recon" : `Round ${currentRound}`) : "Standby"}
          </span>
        </div>
        <div className="network-status">
          {latest ? (
            <span className="network-route-pill">
              <strong>{latest.agent}</strong>
              <span aria-hidden="true"> → </span>
              <strong>{latest.to || "all"}</strong>
              <span className="kind-chip"> · {latest.kind}</span>
            </span>
          ) : (
            <span className="network-idle">Awaiting orders</span>
          )}
          {isRunning && <span className="pill live-pill">Live</span>}
        </div>
      </div>

      <svg
        viewBox="0 0 820 142"
        className="network-svg"
        role="img"
        aria-label="Scout, Tactician, Critic, and Chief communication graph"
      >
        <defs>
          <marker id="arrow-gold" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
            <path d="M0,1 L7,4 L0,7 Z" fill="#d9b77a" />
          </marker>
          <marker id="arrow-feedback" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
            <path d="M0,1 L7,4 L0,7 Z" fill="#f87171" />
          </marker>
          <filter id="agent-glow" x="-40%" y="-40%" width="180%" height="180%">
            <feGaussianBlur stdDeviation="5" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* Forward arrows */}
        <line x1="168" y1="68" x2="250" y2="68" className="net-edge" markerEnd="url(#arrow-gold)" />
        <line x1="368" y1="68" x2="450" y2="68" className="net-edge" markerEnd="url(#arrow-gold)" />
        <line x1="568" y1="68" x2="650" y2="68" className="net-edge" markerEnd="url(#arrow-gold)" />

        {/* Feedback arrows: Critic -> Tactician (bottom arc) and Chief -> Tactician (top arc) */}
        <path
          d="M 485 88 Q 410 128 335 88"
          className="net-edge net-edge-feedback"
          fill="none"
          markerEnd="url(#arrow-feedback)"
        />
        <text x="410" y="131" textAnchor="middle" className="net-edge-label">
          critique / refine
        </text>

        <path
          d="M 685 48 Q 510 10 335 48"
          className="net-edge net-edge-feedback"
          fill="none"
          markerEnd="url(#arrow-feedback)"
        />
        <text x="510" y="17" textAnchor="middle" className="net-edge-label">
          veto feedback
        </text>

        {/* Agent nodes */}
        {NODES.map((node) => {
          const isActive = activeAgent === node.id;
          const isTarget = targetAgent === node.id || (targetAgent === "all" && latest?.agent !== node.id);
          return (
            <g
              key={node.id}
              transform={`translate(${node.x}, ${node.y})`}
              className={`net-node ${isActive ? "is-active" : ""} ${isTarget ? "is-target" : ""}`}
            >
              {isActive && (
                <rect
                  x="-64"
                  y="-30"
                  width="128"
                  height="60"
                  rx="16"
                  fill="none"
                  stroke={node.color}
                  strokeWidth="3"
                  filter="url(#agent-glow)"
                  className="net-halo"
                />
              )}
              <rect
                x="-58"
                y="-24"
                width="116"
                height="48"
                rx="13"
                fill={isActive ? "#3f2614" : "#27170c"}
                stroke={isActive ? node.color : isTarget ? "#fde047" : "#8c6137"}
                strokeWidth={isActive ? 2.8 : 1.8}
              />
              <circle cx="-38" cy="0" r="8" fill={node.color} />
              <text x="-22" y="-3" className="net-node-title" fill="#fff7e6">
                {node.label}
              </text>
              <text x="-22" y="13" className="net-node-role" fill="#d6be96">
                {node.role}
              </text>
            </g>
          );
        })}

        {/* Animated message dot */}
        {edgePacket?.type === "point" && dotProgress < 1 && (
          <g key={`pkt-${pulseKey}`}>
            <circle cx={edgePacket.x} cy={edgePacket.y} r="9" fill={edgePacket.color} opacity="0.35" />
            <circle cx={edgePacket.x} cy={edgePacket.y} r="5" fill="#fef08a" stroke={edgePacket.color} strokeWidth="2" />
          </g>
        )}

        {edgePacket?.type === "self" && dotProgress < 1 && (
          <circle
            key={`self-${pulseKey}`}
            cx={edgePacket.from.x}
            cy={edgePacket.from.y}
            r={28 + dotProgress * 18}
            fill="none"
            stroke={edgePacket.color}
            strokeWidth="3"
            opacity={1 - dotProgress}
          />
        )}

        {edgePacket?.type === "broadcast" && dotProgress < 1 && (
          <g key={`bcast-${pulseKey}`}>
            {NODES.filter((n) => n.id !== edgePacket.from.id).map((n) => {
              const bx = edgePacket.from.x + (n.x - edgePacket.from.x) * dotProgress;
              const by = edgePacket.from.y + (n.y - edgePacket.from.y) * dotProgress;
              return (
                <circle
                  key={n.id}
                  cx={bx}
                  cy={by}
                  r="5.5"
                  fill="#fde047"
                  stroke="#ca8a04"
                  strokeWidth="1.5"
                />
              );
            })}
          </g>
        )}
      </svg>
    </section>
  );
}
