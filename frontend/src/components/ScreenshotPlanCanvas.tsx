import { useEffect, useRef, useState } from "react";
import { BUILDING_SIZES, SPELL_DEFAULTS } from "../data/demo";
import { projectPoint } from "../homography";
import type { BaseMap, Plan, TransformData, TrapZone } from "../types";

interface ScreenshotPlanCanvasProps {
  imageUrl: string;
  transform: TransformData;
  base: BaseMap;
  plan?: Plan | null;
  trapZones?: TrapZone[];
}

const SPELL_COLORS: Record<string, { stroke: string; fill: string }> = {
  heal: { stroke: "#eab308", fill: "rgba(250, 204, 21, 0.28)" },
  rage: { stroke: "#a855f7", fill: "rgba(168, 85, 247, 0.28)" },
  freeze: { stroke: "#06b6d4", fill: "rgba(56, 189, 248, 0.3)" },
};

export function ScreenshotPlanCanvas({
  imageUrl,
  transform,
  base,
  plan,
  trapZones = [],
}: ScreenshotPlanCanvasProps) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [loadedImg, setLoadedImg] = useState<HTMLImageElement | null>(null);

  useEffect(() => {
    let active = true;
    const img = new Image();
    img.onload = () => {
      if (active) setLoadedImg(img);
    };
    img.src = imageUrl;
    return () => {
      active = false;
    };
  }, [imageUrl]);

  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas || !loadedImg || !transform.inverse_matrix) return;

    const inv = transform.inverse_matrix;
    const natW = loadedImg.naturalWidth || 1920;
    const natH = loadedImg.naturalHeight || 1920;

    const render = () => {
      const rect = wrap.getBoundingClientRect();
      const width = Math.max(300, Math.floor(rect.width));
      const height = Math.floor((width * natH) / natW);
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;

      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const scaleX = width / natW;
      const scaleY = height / natH;
      const toCanvas = (gx: number, gy: number): [number, number] => {
        const [px, py] = projectPoint(inv, gx, gy);
        return [px * scaleX, py * scaleY];
      };

      ctx.clearRect(0, 0, width, height);
      ctx.drawImage(loadedImg, 0, 0, width, height);

      // Subtle diamond boundary
      const corners = [toCanvas(0, 0), toCanvas(44, 0), toCanvas(44, 44), toCanvas(0, 44)];
      ctx.save();
      ctx.strokeStyle = "rgba(250, 204, 21, 0.55)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(corners[0][0], corners[0][1]);
      for (let i = 1; i < 4; i++) ctx.lineTo(corners[i][0], corners[i][1]);
      ctx.closePath();
      ctx.stroke();
      ctx.restore();

      const drawGridCircle = (
        gx: number,
        gy: number,
        radius: number,
        fill: string,
        stroke: string,
        dashed = false,
      ) => {
        const steps = 28;
        ctx.save();
        ctx.beginPath();
        for (let i = 0; i <= steps; i++) {
          const ang = (i / steps) * Math.PI * 2;
          const [cx, cy] = toCanvas(gx + radius * Math.cos(ang), gy + radius * Math.sin(ang));
          if (i === 0) ctx.moveTo(cx, cy);
          else ctx.lineTo(cx, cy);
        }
        ctx.closePath();
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 2.2;
        if (dashed) ctx.setLineDash([6, 4]);
        ctx.stroke();
        ctx.restore();
        return toCanvas(gx, gy);
      };

      // Trap zones
      const zones: TrapZone[] =
        trapZones.length > 0
          ? trapZones
          : Object.values(base.trap_candidates ?? {})
              .flat()
              .map((c) => ({ x: c.x, y: c.y, likelihood: c.w }));

      for (const z of zones) {
        const [cx, cy] = drawGridCircle(
          z.x + 0.5,
          z.y + 0.5,
          1.6,
          "rgba(249, 115, 22, 0.25)",
          "#f97316",
          true,
        );
        ctx.fillStyle = "#431407";
        ctx.fillRect(cx - 18, cy - 8, 36, 15);
        ctx.fillStyle = "#fed7aa";
        ctx.font = "700 10px monospace";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(`${Math.round(z.likelihood * 100)}%`, cx, cy);
      }

      if (!plan) return;

      // Spell circles + times
      for (const sp of plan.spells) {
        const rad = sp.radius ?? SPELL_DEFAULTS[sp.spell]?.radius ?? 3.5;
        const col = SPELL_COLORS[sp.spell] ?? SPELL_COLORS.heal;
        const [cx, cy] = drawGridCircle(sp.x, sp.y, rad, col.fill, col.stroke);
        ctx.fillStyle = "#1c1208";
        ctx.fillRect(cx - 28, cy - 9, 56, 17);
        ctx.strokeStyle = col.stroke;
        ctx.lineWidth = 1.2;
        ctx.strokeRect(cx - 28, cy - 9, 56, 17);
        ctx.fillStyle = "#fef3c7";
        ctx.font = "700 10px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(`${sp.spell} ${sp.at}s`, cx, cy);
      }

      // Deploy arrows
      for (const dep of plan.deployments) {
        const [sx, sy] = toCanvas(dep.x, dep.y);
        let targetB = base.buildings[0];
        let bestDist = Infinity;
        for (const b of base.buildings) {
          const sz = b.size ?? BUILDING_SIZES[b.type] ?? 3;
          const d = Math.hypot(b.x + sz / 2 - dep.x, b.y + sz / 2 - dep.y);
          if (d < bestDist) {
            bestDist = d;
            targetB = b;
          }
        }
        const tsz = targetB ? targetB.size ?? BUILDING_SIZES[targetB.type] ?? 3 : 3;
        const txGrid = targetB ? dep.x + (targetB.x + tsz / 2 - dep.x) * 0.55 : dep.x + 4;
        const tyGrid = targetB ? dep.y + (targetB.y + tsz / 2 - dep.y) * 0.55 : dep.y;
        const [tx, ty] = toCanvas(txGrid, tyGrid);

        ctx.save();
        ctx.strokeStyle = "#fde047";
        ctx.lineWidth = 3.5;
        ctx.beginPath();
        ctx.moveTo(sx, sy);
        ctx.lineTo(tx, ty);
        ctx.stroke();

        const ang = Math.atan2(ty - sy, tx - sx);
        ctx.fillStyle = "#fde047";
        ctx.beginPath();
        ctx.moveTo(tx, ty);
        ctx.lineTo(tx - 11 * Math.cos(ang - 0.45), ty - 11 * Math.sin(ang - 0.45));
        ctx.lineTo(tx - 11 * Math.cos(ang + 0.45), ty - 11 * Math.sin(ang + 0.45));
        ctx.closePath();
        ctx.fill();

        const label = `${dep.count}x ${dep.troop} @${dep.at ?? 0}s`;
        const lw = Math.max(80, label.length * 6.2);
        ctx.fillStyle = "#451a03";
        ctx.fillRect(sx - lw / 2, sy - 22, lw, 16);
        ctx.strokeStyle = "#f59e0b";
        ctx.lineWidth = 1.2;
        ctx.strokeRect(sx - lw / 2, sy - 22, lw, 16);
        ctx.fillStyle = "#fef3c7";
        ctx.font = "700 10px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(label, sx, sy - 14);
        ctx.restore();
      }
    };

    render();
    const ro = new ResizeObserver(render);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [loadedImg, transform, base, plan, trapZones]);

  return (
    <div ref={wrapRef} className="iso-canvas-wrap">
      <canvas ref={canvasRef} className="iso-canvas" />
    </div>
  );
}
