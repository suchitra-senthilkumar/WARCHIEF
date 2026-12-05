import type {
  AgentEvent,
  BaseMap,
  BattleResult,
  Plan,
  ScoutResponse,
  VillageResult,
  VillageState,
} from "./types";

export const API = import.meta.env.VITE_API_URL || "http://localhost:8000";

export async function scoutScreenshot(
  imageBlob: Blob,
  filename: string,
  corners?: {
    top: [number, number];
    right: [number, number];
    bottom: [number, number];
    left: [number, number];
  },
): Promise<ScoutResponse> {
  const form = new FormData();
  form.append("screenshot", imageBlob, filename);
  if (corners) {
    form.append("corners", JSON.stringify(corners));
  }

  const res = await fetch(`${API}/api/scout`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    throw new Error(`Scout failed (${res.status})`);
  }
  return (await res.json()) as ScoutResponse;
}

export async function saveConfirmedBase(
  base: BaseMap,
  filename = "real_base_1.json",
): Promise<{ saved: string; base: BaseMap }> {
  const res = await fetch(`${API}/api/bases/save`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename, base }),
  });
  if (!res.ok) {
    throw new Error(`Save base failed (${res.status})`);
  }
  return (await res.json()) as { saved: string; base: BaseMap };
}

export async function startBattleRun(base: BaseMap, playerTag: string): Promise<string> {
  const res = await fetch(`${API}/api/battle/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ base, player_tag: playerTag || "#DEMO0001" }),
  });
  if (!res.ok) {
    throw new Error(`Battle run failed (${res.status})`);
  }
  const data = (await res.json()) as { run_id: string };
  return data.run_id;
}

export async function startVillageRun(
  villageState: VillageState,
  playerTag: string,
  approvedPlan?: Plan | null,
): Promise<string> {
  const res = await fetch(`${API}/api/village/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      player_tag: playerTag || "#DEMO0001",
      village_state: villageState,
      approved_plan: approvedPlan ?? null,
    }),
  });
  if (!res.ok) {
    throw new Error(`Village run failed (${res.status})`);
  }
  const data = (await res.json()) as { run_id: string };
  return data.run_id;
}

export async function getRunResult<T>(runId: string): Promise<{ status: string; result: T | null }> {
  const res = await fetch(`${API}/api/runs/${encodeURIComponent(runId)}`);
  if (!res.ok) {
    throw new Error(`Run fetch failed (${res.status})`);
  }
  return (await res.json()) as { status: string; result: T | null };
}

export function subscribeRunEvents(
  runId: string,
  onEvent: (ev: AgentEvent) => void,
  onDone: () => void,
  onError: (err: Error) => void,
): () => void {
  const es = new EventSource(`${API}/api/runs/${encodeURIComponent(runId)}/events`);
  let closed = false;

  es.onmessage = (msg) => {
    try {
      const ev = JSON.parse(msg.data) as AgentEvent;
      onEvent(ev);
      if (ev.kind === "final") {
        closed = true;
        es.close();
        onDone();
      }
    } catch (err) {
      if (!closed) {
        closed = true;
        es.close();
        onError(err instanceof Error ? err : new Error(String(err)));
      }
    }
  };

  es.onerror = () => {
    if (!closed) {
      closed = true;
      es.close();
      onError(new Error("SSE connection lost"));
    }
  };

  return () => {
    closed = true;
    es.close();
  };
}

export function playOfflineEvents(
  sampleEvents: AgentEvent[],
  onEvent: (ev: AgentEvent) => void,
  onDone: () => void,
): () => void {
  let cancelled = false;
  const timers: number[] = [];

  sampleEvents.forEach((ev, idx) => {
    const id = window.setTimeout(() => {
      if (cancelled) return;
      onEvent(ev);
      if (idx === sampleEvents.length - 1) {
        onDone();
      }
    }, idx * 240);
    timers.push(id);
  });

  return () => {
    cancelled = true;
    timers.forEach((id) => window.clearTimeout(id));
  };
}

export function playTimedEvents(
  recordedEvents: AgentEvent[],
  onEvent: (ev: AgentEvent) => void,
  onDone: () => void,
): () => void {
  if (recordedEvents.length === 0) {
    onDone();
    return () => {};
  }
  let cancelled = false;
  const timers: number[] = [];
  const baseT = recordedEvents[0]?.t ?? 0;

  recordedEvents.forEach((ev, idx) => {
    const delayMs = Math.max(0, Math.round((ev.t - baseT) * 1000));
    const id = window.setTimeout(() => {
      if (cancelled) return;
      onEvent(ev);
      if (idx === recordedEvents.length - 1) {
        onDone();
      }
    }, delayMs);
    timers.push(id);
  });

  return () => {
    cancelled = true;
    timers.forEach((id) => window.clearTimeout(id));
  };
}

export function extractBestReplay(result: BattleResult | null) {
  if (!result) return null;
  if (result.replay && result.replay.frames) return result.replay;
  if (result.best?.summary?.replay) return result.best.summary.replay;
  if (result.replays && result.replays.length > 0) return result.replays[0];
  return result.summaries?.find((s) => s.replay)?.replay ?? null;
}

export type { BattleResult, VillageResult };
