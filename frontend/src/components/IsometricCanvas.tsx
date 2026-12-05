import { useEffect, useRef } from "react";
import { BUILDING_SIZES, SPELL_DEFAULTS } from "../data/demo";
import type {
  BaseBuilding,
  BaseMap,
  CriticFindings,
  Plan,
  ReplayData,
  ReplayFrame,
  TrapZone,
} from "../types";

interface IsometricCanvasProps {
  base: BaseMap;
  mode: "blueprint" | "replay";
  plan?: Plan | null;
  trapZones?: TrapZone[];
  findings?: CriticFindings | null;
  replay?: ReplayData | null;
  currentTime?: number;
}

const GRID = 44;

const BUILDING_PALETTE: Record<string, { top: string; left: string; right: string; label: string }> = {
  town_hall: { top: "#f5c542", left: "#b91c1c", right: "#7f1d1d", label: "TH" },
  wizard_tower: { top: "#c084fc", left: "#7e22ce", right: "#581c87", label: "WT" },
  air_defense: { top: "#fb923c", left: "#c2410c", right: "#7c2d12", label: "AD" },
  inferno_tower: { top: "#ef4444", left: "#991b1b", right: "#450a0a", label: "IT" },
  scattershot: { top: "#f97316", left: "#9a3412", right: "#431407", label: "SC" },
  x_bow: { top: "#a855f7", left: "#6b21a8", right: "#3b0764", label: "XB" },
  air_sweeper: { top: "#22d3ee", left: "#0e7490", right: "#164e63", label: "AS" },
  bomb_tower: { top: "#fca5a5", left: "#b91c1c", right: "#7f1d1d", label: "BT" },
  eagle_artillery: { top: "#fef08a", left: "#b45309", right: "#78350f", label: "EA" },
  clan_castle: { top: "#e2e8f0", left: "#64748b", right: "#334155", label: "CC" },
  mortar: { top: "#94a3b8", left: "#475569", right: "#334155", label: "MT" },
  cannon: { top: "#64748b", left: "#334155", right: "#1e293b", label: "CN" },
  archer_tower: { top: "#4ade80", left: "#15803d", right: "#14532d", label: "AT" },
  gold_storage: { top: "#fde047", left: "#ca8a04", right: "#854d0e", label: "GS" },
  elixir_storage: { top: "#f472b6", left: "#be185d", right: "#831843", label: "ES" },
  barracks: { top: "#fb7185", left: "#9f1239", right: "#6b0f2a", label: "BK" },
  laboratory: { top: "#38bdf8", left: "#0369a1", right: "#0c4a6e", label: "LB" },
  army_camp: { top: "#d97706", left: "#92400e", right: "#5c2808", label: "AC" },
};

const TROOP_COLORS: Record<string, string> = {
  hog_rider: "#ef4444",
  giant: "#d97706",
  barbarian: "#facc15",
  balloon: "#38bdf8",
};

const SPELL_COLORS: Record<string, { stroke: string; fill: string }> = {
  heal: { stroke: "#eab308", fill: "rgba(250, 204, 21, 0.25)" },
  rage: { stroke: "#a855f7", fill: "rgba(168, 85, 247, 0.25)" },
  freeze: { stroke: "#06b6d4", fill: "rgba(56, 189, 248, 0.28)" },
};

function buildingSize(b: BaseBuilding): number {
  return b.size ?? BUILDING_SIZES[b.type] ?? 3;
}

interface InterpolatedReplayState {
  frame: ReplayFrame;
  subPhase: number;
  shots: [string, string][];
  attacks: [string, string][];
  shotRamp: Map<string, number>;
}

function interpolateList(
  list0: [string, string, number, number, number][],
  list1: [string, string, number, number, number][],
  alpha: number,
): [string, string, number, number, number][] {
  const map1 = new Map<string, [string, string, number, number, number]>();
  for (const item of list1) map1.set(item[0], item);
  return list0.map(([id, kind, x0, y0, hp0]) => {
    const next = map1.get(id);
    if (!next) return [id, kind, x0, y0, hp0];
    return [
      id,
      kind,
      x0 + (next[2] - x0) * alpha,
      y0 + (next[3] - y0) * alpha,
      hp0 + (next[4] - hp0) * alpha,
    ];
  });
}

function interpolateFrame(replay: ReplayData, t: number): InterpolatedReplayState | null {
  const frames = replay.frames;
  if (!frames || frames.length === 0) return null;

  let lo = 0;
  let hi = frames.length - 1;
  let alpha = 0;

  if (t <= frames[0].t) {
    lo = 0;
    hi = 0;
  } else if (t >= frames[frames.length - 1].t) {
    lo = frames.length - 1;
    hi = frames.length - 1;
    alpha = 1;
  } else {
    while (lo + 1 < hi) {
      const mid = (lo + hi) >> 1;
      if (frames[mid].t <= t) lo = mid;
      else hi = mid;
    }
    const span = Math.max(1e-6, frames[hi].t - frames[lo].t);
    alpha = Math.min(1, Math.max(0, (t - frames[lo].t) / span));
  }

  const f0 = frames[lo];
  const f1 = frames[hi];

  const shots = f0.shots ?? [];
  const attacks = f0.attacks ?? [];
  const shotRamp = new Map<string, number>();
  for (const [defId, trId] of shots) {
    let streak = 1;
    for (let k = lo - 1; k >= Math.max(0, lo - 7); k -= 1) {
      const prevShots = frames[k].shots ?? [];
      if (prevShots.some(([d, target]) => d === defId && target === trId)) {
        streak += 1;
      } else {
        break;
      }
    }
    shotRamp.set(`${defId}:${trId}`, streak);
  }

  return {
    frame: {
      t,
      troops: interpolateList(f0.troops ?? [], f1.troops ?? [], alpha),
      defenders: interpolateList(f0.defenders ?? [], f1.defenders ?? [], alpha),
      shots,
      attacks,
      paths: f0.paths,
      buildings: f0.buildings,
      destroyed: f0.destroyed,
      walls_down: f0.walls_down,
    },
    subPhase: alpha,
    shots,
    attacks,
    shotRamp,
  };
}

export function IsometricCanvas({
  base,
  mode,
  plan,
  trapZones = [],
  findings = null,
  replay,
  currentTime = 0,
}: IsometricCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap) return;

    const render = () => {
      const rect = wrap.getBoundingClientRect();
      const width = Math.max(300, Math.floor(rect.width));
      const height = Math.floor(width * 0.68);
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;

      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      // Isometric projection constants
      const tileW = (width * 0.9) / GRID;
      const tileH = tileW * 0.52;
      const originX = width / 2;
      const originY = Math.max(24, (height - GRID * tileH) / 2 + 10);

      const toIso = (gx: number, gy: number): [number, number] => [
        originX + (gx - gy) * (tileW / 2),
        originY + (gx + gy) * (tileH / 2),
      ];

      // Background parchment/wood backdrop
      ctx.clearRect(0, 0, width, height);
      const bgGrad = ctx.createLinearGradient(0, 0, 0, height);
      bgGrad.addColorStop(0, "#2b1d12");
      bgGrad.addColorStop(1, "#1e130b");
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, width, height);

      // Isometric 44x44 grass plateau
      const [topX, topY] = toIso(0, 0);
      const [rightX, rightY] = toIso(GRID, 0);
      const [botX, botY] = toIso(GRID, GRID);
      const [leftX, leftY] = toIso(0, GRID);

      // Plateau thickness skirt
      ctx.fillStyle = "#5c3b1e";
      ctx.beginPath();
      ctx.moveTo(leftX, leftY);
      ctx.lineTo(botX, botY);
      ctx.lineTo(botX, botY + 10);
      ctx.lineTo(leftX, leftY + 10);
      ctx.closePath();
      ctx.fill();

      ctx.fillStyle = "#3f2612";
      ctx.beginPath();
      ctx.moveTo(botX, botY);
      ctx.lineTo(rightX, rightY);
      ctx.lineTo(rightX, rightY + 10);
      ctx.lineTo(botX, botY + 10);
      ctx.closePath();
      ctx.fill();

      // Turf diamond
      const turfGrad = ctx.createLinearGradient(topX, topY, botX, botY);
      turfGrad.addColorStop(0, "#6d8c3e");
      turfGrad.addColorStop(1, "#4f6b29");
      ctx.fillStyle = turfGrad;
      ctx.beginPath();
      ctx.moveTo(topX, topY);
      ctx.lineTo(rightX, rightY);
      ctx.lineTo(botX, botY);
      ctx.lineTo(leftX, leftY);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "#caa35c";
      ctx.lineWidth = 2;
      ctx.stroke();

      // Subtle 4-tile grid lines
      ctx.strokeStyle = "rgba(255, 248, 220, 0.08)";
      ctx.lineWidth = 1;
      for (let i = 4; i < GRID; i += 4) {
        const [a1, b1] = toIso(i, 0);
        const [a2, b2] = toIso(i, GRID);
        ctx.beginPath();
        ctx.moveTo(a1, b1);
        ctx.lineTo(a2, b2);
        ctx.stroke();

        const [c1, d1] = toIso(0, i);
        const [c2, d2] = toIso(GRID, i);
        ctx.beginPath();
        ctx.moveTo(c1, d1);
        ctx.lineTo(c2, d2);
        ctx.stroke();
      }

      const interp = mode === "replay" && replay ? interpolateFrame(replay, currentTime) : null;
      const frame = interp?.frame ?? null;
      const destroyedSet = new Set(frame?.destroyed ?? []);
      const wallsDown = frame?.walls_down ?? 0;
      const activeAttacks = interp?.attacks ?? [];
      const activeShots = interp?.shots ?? [];
      const shotRamp = interp?.shotRamp ?? new Map<string, number>();
      const subPhase = interp?.subPhase ?? 0.5;
      const attackedBuildingIds = new Set(activeAttacks.map(([, tgtId]) => tgtId));
      const buildingById = new Map<string, BaseBuilding>();
      for (const b of base.buildings) buildingById.set(b.id, b);

      // Draw walls & buildings sorted back-to-front by (gx + gy)
      interface DrawItem {
        depth: number;
        kind: "wall" | "building";
        wall?: [number, number];
        wallBroken?: boolean;
        building?: BaseBuilding;
      }
      const items: DrawItem[] = [];
      (base.walls ?? []).forEach((w, idx) => {
        items.push({
          depth: w[0] + w[1] + 0.5,
          kind: "wall",
          wall: w,
          wallBroken: idx < wallsDown,
        });
      });
      for (const b of base.buildings) {
        const sz = buildingSize(b);
        items.push({
          depth: b.x + b.y + sz,
          kind: "building",
          building: b,
        });
      }
      items.sort((a, b) => a.depth - b.depth);

      const drawPrism = (
        gx: number,
        gy: number,
        size: number,
        h: number,
        topCol: string,
        leftCol: string,
        rightCol: string,
        strokeCol = "rgba(24, 15, 8, 0.65)",
      ) => {
        const [p0x, p0y] = toIso(gx, gy);
        const [p1x, p1y] = toIso(gx + size, gy);
        const [p2x, p2y] = toIso(gx + size, gy + size);
        const [p3x, p3y] = toIso(gx, gy + size);

        // Left face
        ctx.fillStyle = leftCol;
        ctx.beginPath();
        ctx.moveTo(p3x, p3y);
        ctx.lineTo(p2x, p2y);
        ctx.lineTo(p2x, p2y - h);
        ctx.lineTo(p3x, p3y - h);
        ctx.closePath();
        ctx.fill();
        ctx.strokeStyle = strokeCol;
        ctx.lineWidth = 1;
        ctx.stroke();

        // Right face
        ctx.fillStyle = rightCol;
        ctx.beginPath();
        ctx.moveTo(p2x, p2y);
        ctx.lineTo(p1x, p1y);
        ctx.lineTo(p1x, p1y - h);
        ctx.lineTo(p2x, p2y - h);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();

        // Top face
        ctx.fillStyle = topCol;
        ctx.beginPath();
        ctx.moveTo(p0x, p0y - h);
        ctx.lineTo(p1x, p1y - h);
        ctx.lineTo(p2x, p2y - h);
        ctx.lineTo(p3x, p3y - h);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      };

      for (const item of items) {
        if (item.kind === "wall" && item.wall) {
          const [wx, wy] = item.wall;
          if (item.wallBroken) {
            const [cx, cy] = toIso(wx + 0.5, wy + 0.5);
            ctx.fillStyle = "rgba(68, 64, 60, 0.7)";
            ctx.beginPath();
            ctx.arc(cx, cy, Math.max(2, tileW * 0.22), 0, Math.PI * 2);
            ctx.fill();
          } else {
            drawPrism(wx, wy, 1, Math.max(4, tileH * 0.65), "#d6d3d1", "#a8a29e", "#78716c");
          }
          continue;
        }

        const b = item.building!;
        const sz = buildingSize(b);
        if (destroyedSet.has(b.id)) {
          // Charred rubble pile
          const [r0x, r0y] = toIso(b.x + 0.2, b.y + 0.2);
          const [r1x, r1y] = toIso(b.x + sz - 0.2, b.y + 0.2);
          const [r2x, r2y] = toIso(b.x + sz - 0.2, b.y + sz - 0.2);
          const [r3x, r3y] = toIso(b.x + 0.2, b.y + sz - 0.2);
          ctx.fillStyle = "#3f3832";
          ctx.beginPath();
          ctx.moveTo(r0x, r0y);
          ctx.lineTo(r1x, r1y);
          ctx.lineTo(r2x, r2y);
          ctx.lineTo(r3x, r3y);
          ctx.closePath();
          ctx.fill();
          ctx.strokeStyle = "#1c1917";
          ctx.stroke();

          const [rcx, rcy] = toIso(b.x + sz / 2, b.y + sz / 2);
          ctx.fillStyle = "#78716c";
          for (const [dx, dy] of [
            [-4, -1],
            [3, 1],
            [0, -3],
          ]) {
            ctx.beginPath();
            ctx.arc(rcx + dx, rcy + dy, Math.max(2, tileW * 0.16), 0, Math.PI * 2);
            ctx.fill();
          }
          continue;
        }

        const pal = BUILDING_PALETTE[b.type] ?? {
          top: "#e2e8f0",
          left: "#94a3b8",
          right: "#64748b",
          label: b.type.slice(0, 2).toUpperCase(),
        };
        const heightPx = Math.max(7, (b.type === "town_hall" ? 1.8 : 1.15) * tileH);
        const isHit = attackedBuildingIds.has(b.id);
        const shakeX = isHit ? Math.sin(currentTime * 64 + b.x * 3) * 0.14 : 0;
        const shakeY = isHit ? Math.cos(currentTime * 58 + b.y * 3) * 0.14 : 0;
        const drawTop = isHit ? "#fef08a" : pal.top;
        const drawLeft = isHit ? "#f59e0b" : pal.left;
        const drawRight = isHit ? "#d97706" : pal.right;

        drawPrism(
          b.x + shakeX,
          b.y + shakeY,
          sz,
          heightPx,
          drawTop,
          drawLeft,
          drawRight,
          isHit ? "#ffffff" : "rgba(24, 15, 8, 0.65)",
        );

        const [cx, cy] = toIso(b.x + shakeX + sz / 2, b.y + shakeY + sz / 2);
        ctx.fillStyle = "#1a1109";
        ctx.font = `700 ${Math.max(8, Math.round(tileW * 0.52))}px system-ui, sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(pal.label, cx, cy - heightPx);

        // Damaged HP bar in replay mode
        const hpFrac = frame?.buildings?.[b.id];
        if (hpFrac !== undefined && hpFrac < 1) {
          const barW = tileW * 1.8;
          const barH = 4;
          const bx = cx - barW / 2;
          const by = cy - heightPx - 10;
          ctx.fillStyle = "rgba(0,0,0,0.7)";
          ctx.fillRect(bx, by, barW, barH);
          ctx.fillStyle = hpFrac > 0.5 ? "#22c55e" : hpFrac > 0.25 ? "#f59e0b" : "#ef4444";
          ctx.fillRect(bx, by, barW * Math.max(0, hpFrac), barH);
        }
      }

      // Helper for isometric ellipse centered at (gx, gy) with radius in tiles
      const drawIsoCircle = (
        gx: number,
        gy: number,
        radiusTiles: number,
        fill: string,
        stroke: string,
        dashed = false,
      ) => {
        const [cx, cy] = toIso(gx, gy);
        const rx = radiusTiles * tileW * 0.72;
        const ry = radiusTiles * tileH * 0.72;
        ctx.save();
        ctx.beginPath();
        ctx.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 2;
        if (dashed) ctx.setLineDash([5, 4]);
        ctx.stroke();
        ctx.restore();
        return [cx, cy] as const;
      };

      // Blueprint overlays
      if (mode === "blueprint") {
        // Trap likelihood zones
        const zones: TrapZone[] =
          trapZones.length > 0
            ? trapZones
            : Object.values(base.trap_candidates ?? {})
                .flat()
                .map((c) => ({ x: c.x, y: c.y, likelihood: c.w }));

        for (const z of zones) {
          const [cx, cy] = drawIsoCircle(
            z.x + 0.5,
            z.y + 0.5,
            1.6,
            "rgba(239, 68, 68, 0.22)",
            "#f97316",
            true,
          );
          ctx.fillStyle = "#fef3c7";
          ctx.font = "700 9px monospace";
          ctx.textAlign = "center";
          ctx.fillText(`${Math.round(z.likelihood * 100)}%`, cx, cy - 8);
        }

        if (plan) {
          // Spell circles with times
          for (const sp of plan.spells) {
            const rad = sp.radius ?? SPELL_DEFAULTS[sp.spell]?.radius ?? 3.5;
            const col = SPELL_COLORS[sp.spell] ?? {
              stroke: "#eab308",
              fill: "rgba(234, 179, 8, 0.22)",
            };
            const [cx, cy] = drawIsoCircle(sp.x, sp.y, rad, col.fill, col.stroke);
            ctx.fillStyle = "#1c1208";
            ctx.fillRect(cx - 26, cy - 8, 52, 16);
            ctx.strokeStyle = col.stroke;
            ctx.lineWidth = 1;
            ctx.strokeRect(cx - 26, cy - 8, 52, 16);
            ctx.fillStyle = "#fef3c7";
            ctx.font = "700 9px system-ui, sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(`${sp.spell} ${sp.at}s`, cx, cy);
          }

          // Deploy arrows toward nearest building
          for (const dep of plan.deployments) {
            const [sx, sy] = toIso(dep.x, dep.y);
            let targetB = base.buildings[0];
            let bestDist = Infinity;
            for (const b of base.buildings) {
              const sz = buildingSize(b);
              const d = Math.hypot(b.x + sz / 2 - dep.x, b.y + sz / 2 - dep.y);
              if (d < bestDist) {
                bestDist = d;
                targetB = b;
              }
            }
            const tsz = targetB ? buildingSize(targetB) : 3;
            const txGrid = targetB ? dep.x + (targetB.x + tsz / 2 - dep.x) * 0.55 : dep.x + 4;
            const tyGrid = targetB ? dep.y + (targetB.y + tsz / 2 - dep.y) * 0.55 : dep.y;
            const [tx, ty] = toIso(txGrid, tyGrid);

            ctx.save();
            ctx.strokeStyle = "#fde047";
            ctx.lineWidth = 3;
            ctx.beginPath();
            ctx.moveTo(sx, sy);
            ctx.lineTo(tx, ty);
            ctx.stroke();

            const angle = Math.atan2(ty - sy, tx - sx);
            ctx.fillStyle = "#fde047";
            ctx.beginPath();
            ctx.moveTo(tx, ty);
            ctx.lineTo(tx - 10 * Math.cos(angle - 0.45), ty - 10 * Math.sin(angle - 0.45));
            ctx.lineTo(tx - 10 * Math.cos(angle + 0.45), ty - 10 * Math.sin(angle + 0.45));
            ctx.closePath();
            ctx.fill();

            ctx.fillStyle = "#451a03";
            ctx.fillRect(sx - 38, sy - 20, 76, 15);
            ctx.strokeStyle = "#f59e0b";
            ctx.lineWidth = 1;
            ctx.strokeRect(sx - 38, sy - 20, 76, 15);
            ctx.fillStyle = "#fef3c7";
            ctx.font = "700 9px system-ui, sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(`${dep.count}x ${dep.troop} @${dep.at ?? 0}s`, sx, sy - 12);
            ctx.restore();
          }
        }
      }

      // Replay overlays (v2 alive rendering)
      if (mode === "replay" && replay) {
        // Critic's pathing-trap exit tiles and crossed trap zones in red
        if (findings) {
          for (const tz of findings.trap_zones ?? []) {
            const [cx, cy] = drawIsoCircle(
              tz.x + 0.5,
              tz.y + 0.5,
              1.9,
              "rgba(220, 38, 38, 0.16)",
              "#ef4444",
              true,
            );
            ctx.fillStyle = "#7f1d1d";
            ctx.fillRect(cx - 32, cy - 19, 64, 13);
            ctx.fillStyle = "#fecaca";
            ctx.font = "700 8px system-ui, sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText("trap zone", cx, cy - 12);
          }

          for (const pt of findings.pathing_traps ?? []) {
            const [px, py] = toIso(pt.x, pt.y);
            ctx.save();
            ctx.fillStyle = "#dc2626";
            ctx.strokeStyle = "#fef2f2";
            ctx.lineWidth = 1.6;
            ctx.beginPath();
            ctx.moveTo(px, py - 7);
            ctx.lineTo(px + 7, py);
            ctx.lineTo(px, py + 7);
            ctx.lineTo(px - 7, py);
            ctx.closePath();
            ctx.fill();
            ctx.stroke();

            ctx.fillStyle = "#991b1b";
            ctx.fillRect(px - 32, py + 9, 64, 13);
            ctx.fillStyle = "#ffffff";
            ctx.font = "700 8px system-ui, sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText("pathing trap", px, py + 15);
            ctx.restore();
          }
        }

        // Active spell glows
        for (const ev of replay.events) {
          if (ev.type !== "spell" || ev.x === undefined || ev.y === undefined) continue;
          const dur = ev.duration ?? SPELL_DEFAULTS[ev.spell ?? "heal"]?.duration ?? 8;
          if (currentTime >= ev.t && currentTime <= ev.t + dur) {
            const rad = ev.radius ?? SPELL_DEFAULTS[ev.spell ?? "heal"]?.radius ?? 3.5;
            const col = SPELL_COLORS[ev.spell ?? "heal"] ?? SPELL_COLORS.heal;
            drawIsoCircle(ev.x, ev.y, rad, col.fill, col.stroke);
          }
        }

        // Trap events = multi-ring explosion burst
        const trapBursts: Array<{ x: number; y: number; at: number }> = [];
        for (const tp of replay.traps) {
          if (tp.triggered_at !== null) trapBursts.push({ x: tp.x, y: tp.y, at: tp.triggered_at });
        }
        for (const ev of replay.events) {
          if (ev.type === "trap" && ev.x !== undefined && ev.y !== undefined) {
            if (!trapBursts.some((b) => Math.hypot(b.x - ev.x!, b.y - ev.y!) < 0.6)) {
              trapBursts.push({ x: ev.x, y: ev.y, at: ev.t });
            }
          }
        }
        for (const burst of trapBursts) {
          const age = currentTime - burst.at;
          if (age >= 0 && age <= 1.8) {
            const prog = age / 1.8;
            const alpha = Math.max(0.08, 1 - prog);
            const [bx, by] = drawIsoCircle(
              burst.x,
              burst.y,
              0.8 + prog * 2.2,
              `rgba(249, 115, 22, ${0.46 * alpha})`,
              `rgba(254, 240, 138, ${alpha})`,
            );
            ctx.save();
            ctx.strokeStyle = `rgba(251, 191, 36, ${alpha})`;
            ctx.lineWidth = 2;
            for (let k = 0; k < 8; k += 1) {
              const ang = (k / 8) * Math.PI * 2 + prog * 0.8;
              const r0 = 3 + prog * 6;
              const r1 = 11 + prog * 18;
              ctx.beginPath();
              ctx.moveTo(bx + Math.cos(ang) * r0, by + Math.sin(ang) * r0 * 0.6);
              ctx.lineTo(bx + Math.cos(ang) * r1, by + Math.sin(ang) * r1 * 0.6);
              ctx.stroke();
            }
            ctx.restore();
          }
        }

        // Troop fading trails from "paths"
        const livePathSource = frame?.paths ?? replay.paths ?? {};
        for (const [tid, , gx, gy] of frame?.troops ?? []) {
          const pts = livePathSource[tid];
          if (!pts || pts.length < 2) continue;
          const fullPts: [number, number][] = [...pts, [gx, gy]];
          for (let i = 1; i < fullPts.length; i += 1) {
            const frac = i / (fullPts.length - 1);
            const [x0, y0] = toIso(fullPts[i - 1][0], fullPts[i - 1][1]);
            const [x1, y1] = toIso(fullPts[i][0], fullPts[i][1]);
            ctx.strokeStyle = `rgba(253, 224, 71, ${(0.08 + 0.55 * frac).toFixed(2)})`;
            ctx.lineWidth = 1.2 + frac * 1.4;
            ctx.beginPath();
            ctx.moveTo(x0, y0 - 2);
            ctx.lineTo(x1, y1 - 2);
            ctx.stroke();
          }
        }

        const troopPosMap = new Map<string, [number, number]>();
        for (const [tid, , gx, gy] of frame?.troops ?? []) {
          troopPosMap.set(tid, toIso(gx, gy));
        }

        // Clan Castle defenders in distinct violet/purple colour
        for (const [, kind, gx, gy, hp] of frame?.defenders ?? []) {
          const [px, py] = toIso(gx, gy);
          const r = Math.max(4, tileW * 0.3);
          ctx.fillStyle = "#9333ea";
          ctx.beginPath();
          ctx.arc(px, py - 4, r, 0, Math.PI * 2);
          ctx.fill();
          ctx.strokeStyle = "#f3e8ff";
          ctx.lineWidth = 1.8;
          ctx.stroke();

          ctx.fillStyle = "#faf5ff";
          ctx.font = "700 7px system-ui, sans-serif";
          ctx.textAlign = "center";
          ctx.fillText(kind.startsWith("cc_") ? "CC" : "CC", px, py - 4);

          const bw = r * 2.4;
          ctx.fillStyle = "rgba(0,0,0,0.65)";
          ctx.fillRect(px - bw / 2, py - r - 9, bw, 3);
          ctx.fillStyle = "#c084fc";
          ctx.fillRect(px - bw / 2, py - r - 9, bw * Math.max(0, Math.min(1, hp)), 3);
        }

        // Interpolated attacker troops + HP bars
        if (frame) {
          for (const [, kind, gx, gy, hp] of frame.troops) {
            const [px, py] = toIso(gx, gy);
            const r = Math.max(3.5, tileW * 0.28);
            ctx.fillStyle = TROOP_COLORS[kind] ?? "#f8fafc";
            ctx.beginPath();
            ctx.arc(px, py - 4, r, 0, Math.PI * 2);
            ctx.fill();
            ctx.strokeStyle = "#1c1917";
            ctx.lineWidth = 1.5;
            ctx.stroke();

            const bw = r * 2.4;
            ctx.fillStyle = "rgba(0,0,0,0.65)";
            ctx.fillRect(px - bw / 2, py - r - 9, bw, 3);
            ctx.fillStyle = hp > 0.5 ? "#4ade80" : hp > 0.25 ? "#fbbf24" : "#f87171";
            ctx.fillRect(px - bw / 2, py - r - 9, bw * Math.max(0, Math.min(1, hp)), 3);
          }
        }

        // Defense "shots" pairs: projectiles (inferno beam, scattershot burst, arrow, cannonball)
        for (const [defId, trId] of activeShots) {
          const defBldg = buildingById.get(defId);
          const trPt = troopPosMap.get(trId);
          if (!defBldg || !trPt) continue;
          const sz = buildingSize(defBldg);
          const defH = Math.max(7, (defBldg.type === "town_hall" ? 1.8 : 1.15) * tileH);
          const [sx, sy0] = toIso(defBldg.x + sz / 2, defBldg.y + sz / 2);
          const sy = sy0 - defH * 0.72;
          const [tx, ty0] = trPt;
          const ty = ty0 - 4;
          const ramp = shotRamp.get(`${defId}:${trId}`) ?? 1;

          if (defBldg.type === "inferno_tower") {
            const beamW = Math.min(8, 1.8 + ramp * 0.9);
            ctx.save();
            ctx.strokeStyle = "rgba(249, 115, 22, 0.5)";
            ctx.lineWidth = beamW + 4;
            ctx.beginPath();
            ctx.moveTo(sx, sy);
            ctx.lineTo(tx, ty);
            ctx.stroke();

            ctx.strokeStyle = ramp >= 4 ? "#fef08a" : "#fb923c";
            ctx.lineWidth = beamW;
            ctx.beginPath();
            ctx.moveTo(sx, sy);
            ctx.lineTo(tx, ty);
            ctx.stroke();
            ctx.restore();
          } else if (defBldg.type === "scattershot") {
            const px = sx + (tx - sx) * subPhase;
            const py = sy + (ty - sy) * subPhase - Math.sin(subPhase * Math.PI) * 14;
            ctx.fillStyle = "#f97316";
            ctx.beginPath();
            ctx.arc(px, py, 4.5, 0, Math.PI * 2);
            ctx.fill();
            // Splash ring around target troop
            ctx.save();
            ctx.strokeStyle = "rgba(251, 146, 60, 0.85)";
            ctx.lineWidth = 1.8;
            ctx.beginPath();
            ctx.ellipse(tx, ty, tileW * 1.4, tileH * 1.4, 0, 0, Math.PI * 2);
            ctx.stroke();
            ctx.restore();
          } else if (
            defBldg.type === "archer_tower" ||
            defBldg.type === "x_bow" ||
            defBldg.type === "air_defense"
          ) {
            const px = sx + (tx - sx) * subPhase;
            const py = sy + (ty - sy) * subPhase;
            const ang = Math.atan2(ty - sy, tx - sx);
            ctx.save();
            ctx.strokeStyle = defBldg.type === "air_defense" ? "#38bdf8" : "#fde047";
            ctx.lineWidth = 2.2;
            ctx.beginPath();
            ctx.moveTo(px - Math.cos(ang) * 9, py - Math.sin(ang) * 9);
            ctx.lineTo(px + Math.cos(ang) * 4, py + Math.sin(ang) * 4);
            ctx.stroke();
            ctx.restore();
          } else {
            // Cannonball / Mortar shell / Wizard orb
            const px = sx + (tx - sx) * subPhase;
            const py = sy + (ty - sy) * subPhase - Math.sin(subPhase * Math.PI) * 16;
            ctx.fillStyle = defBldg.type === "wizard_tower" ? "#c084fc" : "#1c1917";
            ctx.beginPath();
            ctx.arc(px, py, 3.8, 0, Math.PI * 2);
            ctx.fill();
            ctx.strokeStyle = "#fbbf24";
            ctx.lineWidth = 1.2;
            ctx.stroke();
          }
        }

        // Troop/Defender "attacks" pairs: impact sparks on target
        for (const [, targetId] of activeAttacks) {
          let sparkX: number | null = null;
          let sparkY: number | null = null;
          const bTgt = buildingById.get(targetId);
          if (bTgt) {
            const sz = buildingSize(bTgt);
            const h = Math.max(7, (bTgt.type === "town_hall" ? 1.8 : 1.15) * tileH);
            const [bx, by] = toIso(bTgt.x + sz / 2, bTgt.y + sz / 2);
            sparkX = bx;
            sparkY = by - h * 0.55;
          } else if (troopPosMap.has(targetId)) {
            const [tx, ty] = troopPosMap.get(targetId)!;
            sparkX = tx;
            sparkY = ty - 5;
          }
          if (sparkX !== null && sparkY !== null) {
            ctx.save();
            ctx.strokeStyle = "#fef08a";
            ctx.lineWidth = 1.8;
            const phaseAng = currentTime * 12;
            for (let k = 0; k < 5; k += 1) {
              const a = phaseAng + (k / 5) * Math.PI * 2;
              ctx.beginPath();
              ctx.moveTo(sparkX + Math.cos(a) * 2, sparkY + Math.sin(a) * 2);
              ctx.lineTo(sparkX + Math.cos(a) * 8, sparkY + Math.sin(a) * 8);
              ctx.stroke();
            }
            ctx.restore();
          }
        }
      }
    };

    render();
    const ro = new ResizeObserver(render);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [base, mode, plan, trapZones, findings, replay, currentTime]);

  return (
    <div ref={wrapRef} className="iso-canvas-wrap">
      <canvas ref={canvasRef} className="iso-canvas" />
    </div>
  );
}
