import { useRef, useState } from "react";
import { BUILDING_SIZES } from "../data/demo";
import { projectPoint } from "../homography";
import type { BaseBuilding, TransformData } from "../types";

export type CornerName = "top" | "right" | "bottom" | "left";
export const CORNER_ORDER: CornerName[] = ["top", "right", "bottom", "left"];

interface ScreenshotScoutCanvasProps {
  imageUrl: string;
  corners: Partial<Record<CornerName, [number, number]>>;
  onSetCorner: (name: CornerName, pt: [number, number]) => void;
  onImageLoaded?: (size: { width: number; height: number }) => void;
  transform: TransformData | null;
  buildings: BaseBuilding[];
  selectedId: string | null;
  onSelectBuilding: (id: string | null) => void;
  onMoveBuilding: (id: string, x: number, y: number) => void;
  addMode: boolean;
  onAddAtGrid: (x: number, y: number) => void;
}

export function ScreenshotScoutCanvas({
  imageUrl,
  corners,
  onSetCorner,
  onImageLoaded,
  transform,
  buildings,
  selectedId,
  onSelectBuilding,
  onMoveBuilding,
  addMode,
  onAddAtGrid,
}: ScreenshotScoutCanvasProps) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [natSize, setNatSize] = useState<{ width: number; height: number }>({
    width: 1920,
    height: 1920,
  });
  const [draggingId, setDraggingId] = useState<string | null>(null);

  const nextCorner = CORNER_ORDER.find((c) => !corners[c]);

  const toNaturalPx = (clientX: number, clientY: number): [number, number] | null => {
    const svg = svgRef.current;
    if (!svg) return null;
    const rect = svg.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const x = ((clientX - rect.left) / rect.width) * natSize.width;
    const y = ((clientY - rect.top) / rect.height) * natSize.height;
    return [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
  };

  const handleSvgPointerDown = (e: React.PointerEvent<SVGSVGElement>) => {
    const pt = toNaturalPx(e.clientX, e.clientY);
    if (!pt) return;

    if (nextCorner) {
      onSetCorner(nextCorner, pt);
      return;
    }

    if (addMode && transform?.matrix) {
      const [gx, gy] = projectPoint(transform.matrix, pt[0], pt[1]);
      onAddAtGrid(Math.max(0, Math.min(40, Math.round(gx))), Math.max(0, Math.min(40, Math.round(gy))));
    }
  };

  const handleSvgPointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!draggingId || !transform?.matrix) return;
    const pt = toNaturalPx(e.clientX, e.clientY);
    if (!pt) return;
    const b = buildings.find((item) => item.id === draggingId);
    if (!b) return;
    const sz = b.size ?? BUILDING_SIZES[b.type] ?? 3;
    const [gx, gy] = projectPoint(transform.matrix, pt[0], pt[1]);
    const tx = Math.max(0, Math.min(44 - sz, Math.round(gx - sz / 2)));
    const ty = Math.max(0, Math.min(44 - sz, Math.round(gy - sz / 2)));
    if (tx !== b.x || ty !== b.y) {
      onMoveBuilding(draggingId, tx, ty);
    }
  };

  const handleSvgPointerUp = () => {
    setDraggingId(null);
  };

  const orderedCornerPts = CORNER_ORDER.map((c) => corners[c]).filter(
    (p): p is [number, number] => Boolean(p),
  );

  const fontScale = Math.max(14, Math.round(natSize.width / 82));

  return (
    <div className="scout-stage">
      <img
        src={imageUrl}
        alt="Base screenshot for corner selection and building verification"
        className="scout-img"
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

      <svg
        ref={svgRef}
        className={`scout-svg ${nextCorner || addMode ? "is-crosshair" : ""}`}
        viewBox={`0 0 ${natSize.width} ${natSize.height}`}
        onPointerDown={handleSvgPointerDown}
        onPointerMove={handleSvgPointerMove}
        onPointerUp={handleSvgPointerUp}
        onPointerLeave={handleSvgPointerUp}
      >
        {/* Diamond outline */}
        {orderedCornerPts.length >= 2 && (
          <polygon
            points={orderedCornerPts.map((p) => `${p[0]},${p[1]}`).join(" ")}
            fill={orderedCornerPts.length === 4 ? "rgba(234, 179, 8, 0.08)" : "none"}
            stroke="#facc15"
            strokeWidth={Math.max(3, natSize.width / 320)}
            strokeDasharray={orderedCornerPts.length === 4 ? undefined : "14 10"}
          />
        )}

        {/* Corner pins */}
        {CORNER_ORDER.map((name, idx) => {
          const pt = corners[name];
          if (!pt) return null;
          const r = Math.max(14, natSize.width / 75);
          return (
            <g key={name}>
              <circle
                cx={pt[0]}
                cy={pt[1]}
                r={r}
                fill="#eab308"
                stroke="#231409"
                strokeWidth={Math.max(3, r / 4)}
              />
              <text
                x={pt[0]}
                y={pt[1] + fontScale * 0.35}
                textAnchor="middle"
                fill="#231409"
                fontSize={fontScale}
                fontWeight={800}
              >
                {idx + 1}
              </text>
            </g>
          );
        })}

        {/* Detected buildings projected via inverse transform */}
        {transform?.inverse_matrix &&
          buildings.map((b) => {
            const sz = b.size ?? BUILDING_SIZES[b.type] ?? 3;
            const inv = transform.inverse_matrix!;
            const p0 = projectPoint(inv, b.x, b.y);
            const p1 = projectPoint(inv, b.x + sz, b.y);
            const p2 = projectPoint(inv, b.x + sz, b.y + sz);
            const p3 = projectPoint(inv, b.x, b.y + sz);
            const center = projectPoint(inv, b.x + sz / 2, b.y + sz / 2);

            const isUncertain = Boolean(b.uncertain || (b.confidence ?? 1) < 0.8);
            const isSelected = b.id === selectedId;
            const stroke = isUncertain ? "#f97316" : isSelected ? "#facc15" : "#22c55e";
            const fill = isUncertain
              ? "rgba(249, 115, 22, 0.28)"
              : isSelected
                ? "rgba(250, 204, 21, 0.28)"
                : "rgba(34, 197, 94, 0.2)";

            const labelText = `${b.type}${b.confidence !== undefined ? ` ${Math.round(b.confidence * 100)}%` : ""}`;
            const pillW = Math.max(90, labelText.length * fontScale * 0.62);
            const pillH = fontScale * 1.45;

            return (
              <g
                key={b.id}
                className="scout-building-box"
                onPointerDown={(ev) => {
                  if (nextCorner || addMode) return;
                  ev.stopPropagation();
                  onSelectBuilding(b.id);
                  setDraggingId(b.id);
                }}
              >
                <polygon
                  points={`${p0[0]},${p0[1]} ${p1[0]},${p1[1]} ${p2[0]},${p2[1]} ${p3[0]},${p3[1]}`}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isSelected ? Math.max(5, natSize.width / 220) : Math.max(3, natSize.width / 340)}
                />
                <rect
                  x={center[0] - pillW / 2}
                  y={center[1] - pillH / 2}
                  width={pillW}
                  height={pillH}
                  rx={6}
                  fill={isUncertain ? "#9a3412" : "#1c1209"}
                  stroke={stroke}
                  strokeWidth={2}
                />
                <text
                  x={center[0]}
                  y={center[1] + fontScale * 0.34}
                  textAnchor="middle"
                  fill="#fef3c7"
                  fontSize={fontScale * 0.88}
                  fontWeight={700}
                >
                  {labelText}
                </text>
              </g>
            );
          })}
      </svg>
    </div>
  );
}
