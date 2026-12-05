import { useEffect, useMemo, useRef, useState } from "react";
import { BUILDING_RANGE_META, BUILDING_SIZES, SPELL_DEFAULTS } from "../data/demo";
import { projectPoint } from "../homography";
import type { BaseMap, CriticFindings, Plan, TransformData } from "../types";
import { CORNER_ORDER, type CornerName } from "./ScreenshotScoutCanvas";

interface WarRoomCanvasProps {
  imageUrl: string;
  transform: TransformData | null;
  base: BaseMap | null;
  findings: CriticFindings | null;
  finalPlan: Plan | null;
  approved: boolean;
  needsCorners: boolean;
  corners: Partial<Record<CornerName, [number, number]>>;
  onSetCorner: (name: CornerName, pt: [number, number]) => void;
  onImageLoaded?: (size: { width: number; height: number }) => void;
  stageLabel: string;
}

const KEY_SCOUT_TYPES = new Set([
  "inferno_tower",
  "scattershot",
  "air_defense",
  "clan_castle",
  "eagle_artillery",
  "wizard_tower",
  "x_bow",
]);

const SPELL_COLORS: Record<string, { stroke: string; fill: string }> = {
  heal: { stroke: "#facc15", fill: "rgba(250, 204, 21, 0.28)" },
  rage: { stroke: "#c084fc", fill: "rgba(192, 132, 252, 0.28)" },
  freeze: { stroke: "#38bdf8", fill: "rgba(56, 189, 248, 0.30)" },
};

function ellipsePath(
  inv: number[][],
  gx: number,
  gy: number,
  radius: number,
  steps = 36,
): string {
  const pts: string[] = [];
  for (let i = 0; i <= steps; i += 1) {
    const ang = (i / steps) * Math.PI * 2;
    const [px, py] = projectPoint(inv, gx + radius * Math.cos(ang), gy + radius * Math.sin(ang));
    pts.push(`${i === 0 ? "M" : "L"}${px.toFixed(1)},${py.toFixed(1)}`);
  }
  return `${pts.join(" ")} Z`;
}

export function WarRoomCanvas({
  imageUrl,
  transform,
  base,
  findings,
  finalPlan,
  approved,
  needsCorners,
  corners,
  onSetCorner,
  onImageLoaded,
  stageLabel,
}: WarRoomCanvasProps) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [natSize, setNatSize] = useState<{ width: number; height: number }>({
    width: 1920,
    height: 1920,
  });
  const [blueprintProgress, setBlueprintProgress] = useState(0);

  useEffect(() => {
    if (!approved || !finalPlan) {
      setBlueprintProgress(0);
      return;
    }
    let raf = 0;
    const start = performance.now();
    const durMs = 1500;
    const tick = (now: number) => {
      const p = Math.min(1, (now - start) / durMs);
      setBlueprintProgress(p);
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [approved, finalPlan]);

  const nextCorner = needsCorners ? CORNER_ORDER.find((c) => !corners[c]) : undefined;

  const toNaturalPx = (clientX: number, clientY: number): [number, number] | null => {
    const svg = svgRef.current;
    if (!svg) return null;
    const rect = svg.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const x = ((clientX - rect.left) / rect.width) * natSize.width;
    const y = ((clientY - rect.top) / rect.height) * natSize.height;
    return [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
  };

  const handlePointerDown = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!nextCorner) return;
    const pt = toNaturalPx(e.clientX, e.clientY);
    if (pt) onSetCorner(nextCorner, pt);
  };

  const inv = transform?.inverse_matrix ?? null;
  const fontScale = Math.max(16, Math.round(natSize.width / 68));

  const targetCore = useMemo<[number, number]>(() => {
    const bldgs = base?.buildings ?? [];
    const th = bldgs.find((b) => b.type === "town_hall");
    if (th) {
      const sz = th.size ?? BUILDING_SIZES.town_hall ?? 4;
      return [th.x + sz / 2, th.y + sz / 2];
    }
    if (bldgs.length > 0) {
      const sx = bldgs.reduce((acc, b) => acc + b.x + (b.size ?? 3) / 2, 0);
      const sy = bldgs.reduce((acc, b) => acc + b.y + (b.size ?? 3) / 2, 0);
      return [sx / bldgs.length, sy / bldgs.length];
    }
    return [22, 22];
  }, [base]);

  const orderedCornerPts = CORNER_ORDER.map((c) => corners[c]).filter(
    (p): p is [number, number] => Boolean(p),
  );

  return (
    <section className="panel wood-frame warroom-canvas-panel" aria-label="Tactical Screenshot Canvas">
      <div className="canvas-stage-header">
        <span className="stage-status-badge">{stageLabel}</span>
        {nextCorner && (
          <span className="corner-fallback-banner">
            Auto-detect missed diamond — click corner: <strong>{nextCorner.toUpperCase()}</strong>
          </span>
        )}
      </div>

      <div className="warroom-stage">
        {imageUrl ? (
          <img
            src={imageUrl}
            alt="Clash base screenshot with tactical overlay"
            className="warroom-img"
            onLoad={(e) => {
              const img = e.currentTarget;
              const sz = {
                width: img.naturalWidth || 1920,
                height: img.naturalHeight || 1920,
              };
              setNatSize(sz);
              onImageLoaded?.(sz);
            }}
          />
        ) : (
          <div className="empty-screenshot">Select or upload a screenshot to analyse.</div>
        )}

        <svg
          ref={svgRef}
          className={`warroom-svg ${nextCorner ? "is-crosshair" : ""}`}
          viewBox={`0 0 ${natSize.width} ${natSize.height}`}
          onPointerDown={handlePointerDown}
        >
          <defs>
            <marker
              id="blueprint-arrow-head"
              markerWidth="9"
              markerHeight="9"
              refX="6"
              refY="4.5"
              orient="auto"
            >
              <path d="M0,1 L8,4.5 L0,8 Z" fill="#fde047" stroke="#451a03" strokeWidth="1" />
            </marker>
            <marker
              id="critic-path-arrow"
              markerWidth="7"
              markerHeight="7"
              refX="5"
              refY="3.5"
              orient="auto"
            >
              <path d="M0,1 L6,3.5 L0,6 Z" fill="#ef4444" />
            </marker>
          </defs>

          {/* Subtle diamond outline */}
          {inv && (
            <polygon
              points={[
                projectPoint(inv, 0, 0),
                projectPoint(inv, 44, 0),
                projectPoint(inv, 44, 44),
                projectPoint(inv, 0, 44),
              ]
                .map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`)
                .join(" ")}
              fill="none"
              stroke="rgba(250, 204, 21, 0.4)"
              strokeWidth={3}
              strokeDasharray="12 8"
            />
          )}

          {/* Stage 1: Scout detections with range circles & labels */}
          {inv &&
            base?.buildings.map((b) => {
              const sz = b.size ?? BUILDING_SIZES[b.type] ?? 3;
              const cx = b.x + sz / 2;
              const cy = b.y + sz / 2;
              const [px, py] = projectPoint(inv, cx, cy);

              const meta = BUILDING_RANGE_META[b.type];
              const range = b.range ?? meta?.range ?? 0;
              const hits = b.hits ?? meta?.hits ?? (b.type === "clan_castle" ? "cc" : "");
              const isKey = KEY_SCOUT_TYPES.has(b.type);

              let ringStroke = "rgba(239, 68, 68, 0.72)";
              let ringFill = "rgba(239, 68, 68, 0.06)";
              let dash: string | undefined;

              if (b.type === "clan_castle" || hits === "cc") {
                ringStroke = "#c084fc";
                ringFill = "rgba(168, 85, 247, 0.08)";
                dash = "16 10";
              } else if (hits === "air") {
                ringStroke = "#38bdf8";
                ringFill = "rgba(56, 189, 248, 0.08)";
              } else if (hits === "both" || hits === "ground") {
                ringStroke = "#ef4444";
                ringFill = "rgba(239, 68, 68, 0.07)";
              }

              const footprintPts = [
                projectPoint(inv, b.x, b.y),
                projectPoint(inv, b.x + sz, b.y),
                projectPoint(inv, b.x + sz, b.y + sz),
                projectPoint(inv, b.x, b.y + sz),
              ]
                .map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`)
                .join(" ");

              const labelText = meta?.label ?? b.type.replace(/_/g, " ");
              const showRing = range > 0 && (isKey || b.type === "mortar" || b.type === "cannon");

              return (
                <g key={b.id}>
                  {showRing && (
                    <path
                      d={ellipsePath(inv, cx, cy, range)}
                      fill={isKey ? ringFill : "none"}
                      stroke={ringStroke}
                      strokeWidth={isKey ? 4 : 2}
                      strokeOpacity={isKey ? 0.92 : 0.45}
                      strokeDasharray={dash}
                    />
                  )}
                  <polygon
                    points={footprintPts}
                    fill={b.uncertain ? "rgba(249, 115, 22, 0.26)" : "rgba(255, 255, 255, 0.06)"}
                    stroke={b.uncertain ? "#fb923c" : isKey ? ringStroke : "rgba(226, 232, 240, 0.5)"}
                    strokeWidth={isKey ? 3.5 : 2}
                  />
                  {isKey && (
                    <g transform={`translate(${px}, ${py})`}>
                      <rect
                        x={-fontScale * 3.1}
                        y={-fontScale * 0.72}
                        width={fontScale * 6.2}
                        height={fontScale * 1.44}
                        rx={8}
                        fill="rgba(22, 12, 5, 0.88)"
                        stroke={ringStroke}
                        strokeWidth={2.5}
                      />
                      <text
                        x={0}
                        y={2}
                        textAnchor="middle"
                        dominantBaseline="middle"
                        fill="#fff8e7"
                        fontSize={fontScale * 0.78}
                        fontWeight={800}
                      >
                        {labelText}
                      </text>
                    </g>
                  )}
                </g>
              );
            })}

          {/* Stage 2: Critic findings in RED (troop paths, pathing traps, trap zones) */}
          {inv && findings && (
            <g>
              {findings.trap_zones.map((tz, i) => {
                const [tx, ty] = projectPoint(inv, tz.x + 0.5, tz.y + 0.5);
                return (
                  <g key={`tz-${i}`}>
                    <path
                      d={ellipsePath(inv, tz.x + 0.5, tz.y + 0.5, 2.1)}
                      fill="rgba(220, 38, 38, 0.22)"
                      stroke="#ef4444"
                      strokeWidth={4}
                      strokeDasharray="10 7"
                    />
                    <g transform={`translate(${tx}, ${ty - fontScale * 1.25})`}>
                      <rect
                        x={-fontScale * 3.3}
                        y={-fontScale * 0.7}
                        width={fontScale * 6.6}
                        height={fontScale * 1.4}
                        rx={8}
                        fill="#7f1d1d"
                        stroke="#fecaca"
                        strokeWidth={2}
                      />
                      <text
                        x={0}
                        y={2}
                        textAnchor="middle"
                        dominantBaseline="middle"
                        fill="#fef2f2"
                        fontSize={fontScale * 0.76}
                        fontWeight={800}
                      >
                        {tz.label} ({Math.round(tz.likelihood * 100)}%)
                      </text>
                    </g>
                  </g>
                );
              })}

              {findings.paths.map((p) => {
                if (p.points.length < 2) return null;
                const dStr = p.points
                  .map(([gx, gy], idx) => {
                    const [px, py] = projectPoint(inv, gx, gy);
                    return `${idx === 0 ? "M" : "L"}${px.toFixed(1)},${py.toFixed(1)}`;
                  })
                  .join(" ");
                return (
                  <path
                    key={p.id}
                    d={dStr}
                    fill="none"
                    stroke="#ef4444"
                    strokeWidth={5.5}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeOpacity={0.92}
                    markerEnd="url(#critic-path-arrow)"
                  />
                );
              })}

              {findings.pathing_traps.map((pt, i) => {
                const [px, py] = projectPoint(inv, pt.x, pt.y);
                return (
                  <g key={`ptrap-${i}`} transform={`translate(${px}, ${py})`}>
                    <polygon
                      points={`0,${-fontScale * 0.85} ${fontScale * 0.85},0 0,${fontScale * 0.85} ${-fontScale * 0.85},0`}
                      fill="#dc2626"
                      stroke="#fef2f2"
                      strokeWidth={3}
                    />
                    <rect
                      x={-fontScale * 3.1}
                      y={fontScale * 0.95}
                      width={fontScale * 6.2}
                      height={fontScale * 1.35}
                      rx={8}
                      fill="#991b1b"
                      stroke="#fca5a5"
                      strokeWidth={2}
                    />
                    <text
                      x={0}
                      y={fontScale * 1.65}
                      textAnchor="middle"
                      dominantBaseline="middle"
                      fill="#ffffff"
                      fontSize={fontScale * 0.76}
                      fontWeight={800}
                    >
                      {pt.label}
                    </text>
                  </g>
                );
              })}
            </g>
          )}

          {/* Stage 3: Chief approved blueprint animation (numbered funnel arrows + timed spell circles) */}
          {inv && approved && finalPlan && (
            <g>
              {finalPlan.spells.map((sp, i) => {
                const revealAt = Math.min(0.85, i * 0.2 + 0.15);
                const localScale = Math.max(0, Math.min(1, (blueprintProgress - revealAt) / 0.25));
                if (localScale <= 0) return null;
                const rad = (sp.radius ?? SPELL_DEFAULTS[sp.spell]?.radius ?? 3.5) * localScale;
                const col = SPELL_COLORS[sp.spell] ?? SPELL_COLORS.heal;
                const [sx, sy] = projectPoint(inv, sp.x, sp.y);
                return (
                  <g key={`sp-${i}`} opacity={localScale}>
                    <path
                      d={ellipsePath(inv, sp.x, sp.y, rad)}
                      fill={col.fill}
                      stroke={col.stroke}
                      strokeWidth={5}
                    />
                    <rect
                      x={sx - fontScale * 3.0}
                      y={sy - fontScale * 0.75}
                      width={fontScale * 6.0}
                      height={fontScale * 1.5}
                      rx={9}
                      fill="rgba(22, 13, 5, 0.94)"
                      stroke={col.stroke}
                      strokeWidth={2.5}
                    />
                    <text
                      x={sx}
                      y={sy + 2}
                      textAnchor="middle"
                      dominantBaseline="middle"
                      fill="#fef9c3"
                      fontSize={fontScale * 0.8}
                      fontWeight={900}
                    >
                      {sp.spell.toUpperCase()} {sp.at}s
                    </text>
                  </g>
                );
              })}

              {finalPlan.deployments.map((dep, i) => {
                const segProgress = Math.max(0.05, Math.min(1, blueprintProgress * 1.35 - i * 0.12));
                const [startPx, startPy] = projectPoint(inv, dep.x, dep.y);
                const dirX = targetCore[0] - dep.x;
                const dirY = targetCore[1] - dep.y;
                const len = Math.max(1, Math.hypot(dirX, dirY));
                const travel = Math.min(len * 0.68, 9.5) * segProgress;
                const endGx = dep.x + (dirX / len) * travel;
                const endGy = dep.y + (dirY / len) * travel;
                const [endPx, endPy] = projectPoint(inv, endGx, endGy);

                return (
                  <g key={`dep-${i}`}>
                    <line
                      x1={startPx}
                      y1={startPy}
                      x2={endPx}
                      y2={endPy}
                      stroke="#fde047"
                      strokeWidth={8}
                      strokeLinecap="round"
                      markerEnd="url(#blueprint-arrow-head)"
                    />
                    <circle
                      cx={startPx}
                      cy={startPy}
                      r={fontScale * 1.05}
                      fill="#ca8a04"
                      stroke="#fef9c3"
                      strokeWidth={3.5}
                    />
                    <text
                      x={startPx}
                      y={startPy + 2}
                      textAnchor="middle"
                      dominantBaseline="middle"
                      fill="#1c1108"
                      fontSize={fontScale * 0.95}
                      fontWeight={900}
                    >
                      {i + 1}
                    </text>
                    <g transform={`translate(${startPx}, ${startPy - fontScale * 1.7})`}>
                      <rect
                        x={-fontScale * 3.4}
                        y={-fontScale * 0.65}
                        width={fontScale * 6.8}
                        height={fontScale * 1.3}
                        rx={8}
                        fill="rgba(26, 15, 6, 0.92)"
                        stroke="#fde047"
                        strokeWidth={2}
                      />
                      <text
                        x={0}
                        y={2}
                        textAnchor="middle"
                        dominantBaseline="middle"
                        fill="#fef08a"
                        fontSize={fontScale * 0.72}
                        fontWeight={800}
                      >
                        {dep.count}x {dep.troop.replace("_", " ")}
                      </text>
                    </g>
                  </g>
                );
              })}
            </g>
          )}

          {/* Conditional fallback 4-corner markers */}
          {needsCorners && orderedCornerPts.length >= 2 && (
            <polygon
              points={orderedCornerPts.map(([x, y]) => `${x},${y}`).join(" ")}
              fill="rgba(250, 204, 21, 0.14)"
              stroke="#fde047"
              strokeWidth={4}
              strokeDasharray="12 8"
            />
          )}
          {needsCorners &&
            CORNER_ORDER.map((c) => {
              const pt = corners[c];
              if (!pt) return null;
              return (
                <g key={c} transform={`translate(${pt[0]}, ${pt[1]})`}>
                  <circle r={fontScale * 0.9} fill="#eab308" stroke="#1c1108" strokeWidth={4} />
                  <text
                    y={-fontScale * 1.25}
                    textAnchor="middle"
                    fill="#fef08a"
                    fontSize={fontScale * 0.85}
                    fontWeight={800}
                  >
                    {c.toUpperCase()}
                  </text>
                </g>
              );
            })}
        </svg>
      </div>

      <div className="canvas-legend-bar">
        <span className="legend-item">
          <i className="swatch swatch-red-ring" /> Ground+Air / Critic Paths
        </span>
        <span className="legend-item">
          <i className="swatch swatch-blue-ring" /> Air-Only Range
        </span>
        <span className="legend-item">
          <i className="swatch swatch-purple-ring" /> Clan Castle (dashed)
        </span>
        <span className="legend-item">
          <i className="swatch swatch-arrow" /> Approved Blueprint
        </span>
      </div>
    </section>
  );
}
