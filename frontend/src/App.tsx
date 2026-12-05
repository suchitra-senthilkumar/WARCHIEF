import { useEffect, useMemo, useRef, useState } from "react";
import {
  getRunResult,
  playTimedEvents,
  scoutScreenshot,
  startBattleRun,
  startVillageRun,
  subscribeRunEvents,
} from "./api";
import { AgentLog } from "./components/AgentLog";
import { ReplayView } from "./components/ReplayView";
import type { CornerName } from "./components/ScreenshotScoutCanvas";
import { CORNER_ORDER } from "./components/ScreenshotScoutCanvas";
import { VillageView } from "./components/VillageView";
import { WarRoomBottomBar } from "./components/WarRoomBottomBar";
import { WarRoomCanvas } from "./components/WarRoomCanvas";
import {
  SAMPLE_BASE,
  SAMPLE_BATTLE_EVENTS,
  SAMPLE_BATTLE_RESULT,
  SAMPLE_VILLAGE_EVENTS,
  SAMPLE_VILLAGE_RESULT,
  SAMPLE_VILLAGE_STATE,
  getBasePresets,
  getScreenshotPresets,
} from "./data/demo";
import { buildTransformFromCorners } from "./homography";
import type {
  AgentEvent,
  BaseMap,
  BattleResult,
  CriticFindings,
  Screen,
  TransformData,
  VillageResult,
} from "./types";

const LAST_RUN_STORAGE_KEY = "warchief:last_battle_run";

const DEFAULT_FALLBACK_TRANSFORM: TransformData = buildTransformFromCorners(
  {
    top: [960, 290],
    right: [1730, 955],
    bottom: [960, 1615],
    left: [190, 955],
  },
  { width: 1920, height: 1920 },
);

interface SavedBattleRun {
  base?: BaseMap;
  events: AgentEvent[];
  result: BattleResult;
}

function loadSavedBattleRun(): SavedBattleRun | null {
  try {
    const raw = window.localStorage.getItem(LAST_RUN_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SavedBattleRun>;
    if (Array.isArray(parsed.events) && parsed.events.length > 0 && parsed.result) {
      return { base: parsed.base, events: parsed.events, result: parsed.result };
    }
  } catch {
    // Ignore storage errors
  }
  return null;
}

export function App() {
  const presets = useMemo(() => getBasePresets(), []);
  const screenshots = useMemo(() => getScreenshotPresets(), []);
  const preferredBase = useMemo(
    () =>
      presets.find((p) => p.id.endsWith("real_base_1.json"))?.base ??
      presets[0]?.base ??
      SAMPLE_BASE,
    [presets],
  );

  const [screen, setScreen] = useState<Screen>("war_room");
  const [activeBase, setActiveBase] = useState<BaseMap>(preferredBase);
  const [scoutedBase, setScoutedBase] = useState<BaseMap | null>(null);
  const [screenshotUrl, setScreenshotUrl] = useState<string>(screenshots[0]?.url ?? "");
  const [screenshotName, setScreenshotName] = useState<string>(screenshots[0]?.id ?? "real_base_1.png");
  const [uploadedBlob, setUploadedBlob] = useState<Blob | null>(null);
  const [imgSize, setImgSize] = useState<{ width: number; height: number }>({ width: 1920, height: 1920 });
  const [transform, setTransform] = useState<TransformData | null>(null);

  const [needsCorners, setNeedsCorners] = useState(false);
  const [corners, setCorners] = useState<Partial<Record<CornerName, [number, number]>>>({});

  const [battleEvents, setBattleEvents] = useState<AgentEvent[]>([]);
  const [battleResult, setBattleResult] = useState<BattleResult | null>(null);
  const [battleRunning, setBattleRunning] = useState(false);
  const [battleOffline, setBattleOffline] = useState(false);
  const [hasSavedRun, setHasSavedRun] = useState<boolean>(() => Boolean(loadSavedBattleRun()));
  const [stageLabel, setStageLabel] = useState<string>("Ready — select or upload a screenshot and press Analyse");
  const [runKey, setRunKey] = useState(0);

  const [villageEvents, setVillageEvents] = useState<AgentEvent[]>([]);
  const [villageResult, setVillageResult] = useState<VillageResult | null>(null);
  const [villageRunning, setVillageRunning] = useState(false);
  const [villageOffline, setVillageOffline] = useState(false);

  const battleCleanupRef = useRef<(() => void) | null>(null);
  const villageCleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    return () => {
      battleCleanupRef.current?.();
      villageCleanupRef.current?.();
    };
  }, []);

  const approvedVerdict = battleResult?.verdict?.verdict === "approve" ? battleResult.verdict : null;
  const approvedPlan = battleResult?.final_plan ?? battleResult?.best?.plan ?? null;

  const handlePlanVillage = async () => {
    villageCleanupRef.current?.();
    setVillageEvents([]);
    setVillageResult(null);
    setVillageOffline(false);
    setVillageRunning(true);

    const startOfflineVillage = () => {
      setVillageOffline(true);
      setVillageEvents([]);
      const unitList = approvedPlan
        ? Array.from(
            new Set([
              ...approvedPlan.deployments.map((d) => d.troop),
              ...approvedPlan.spells.map((s) => s.spell),
            ]),
          )
        : [];
      const tailoredEvents: AgentEvent[] =
        approvedPlan && unitList.length > 0
          ? SAMPLE_VILLAGE_EVENTS.map((ev) =>
              ev.agent === "economy" && ev.kind === "proposal"
                ? {
                    ...ev,
                    text: `Prioritised Lab upgrade for ${unitList.join(", ")} used in '${approvedPlan.name}'. | ${ev.text}`,
                  }
                : ev,
            )
          : SAMPLE_VILLAGE_EVENTS;

      villageCleanupRef.current = playTimedEvents(
        tailoredEvents,
        (ev) => setVillageEvents((prev) => [...prev, ev]),
        () => {
          setVillageResult(SAMPLE_VILLAGE_RESULT);
          setVillageRunning(false);
        },
      );
    };

    try {
      const runId = await startVillageRun(SAMPLE_VILLAGE_STATE, "#DEMO0001", approvedPlan);
      villageCleanupRef.current = subscribeRunEvents(
        runId,
        (ev) => setVillageEvents((prev) => [...prev, ev]),
        async () => {
          try {
            const payload = await getRunResult<VillageResult>(runId);
            setVillageResult(payload.result ?? SAMPLE_VILLAGE_RESULT);
          } catch {
            setVillageResult(SAMPLE_VILLAGE_RESULT);
            setVillageOffline(true);
          } finally {
            setVillageRunning(false);
          }
        },
        () => startOfflineVillage(),
      );
    } catch {
      startOfflineVillage();
    }
  };

  const startBattleCouncil = async (baseMap: BaseMap) => {
    const collectedEvents: AgentEvent[] = [];
    setBattleEvents([]);
    setBattleResult(null);
    setBattleOffline(false);
    setBattleRunning(true);
    setStageLabel("Stage 1 · Scout briefing & defense ranges");

    const startOfflineBattle = (fallbackBase: BaseMap) => {
      setBattleOffline(true);
      setScoutedBase(fallbackBase);
      setTransform((t) => t ?? DEFAULT_FALLBACK_TRANSFORM);
      setBattleEvents([]);
      battleCleanupRef.current = playTimedEvents(
        SAMPLE_BATTLE_EVENTS,
        (ev) => {
          setBattleEvents((prev) => [...prev, ev]);
          if (ev.agent === "critic" && ev.data?.findings) {
            setStageLabel("Stage 2 · Critic simulation & trap paths");
          } else if (ev.agent === "chief" && (ev.kind === "final" || ev.data?.verdict === "approve")) {
            setStageLabel("Stage 3 · Chief Approved Blueprint & Live Callouts");
          }
        },
        () => {
          setBattleResult(SAMPLE_BATTLE_RESULT);
          setBattleRunning(false);
          setStageLabel("Stage 3 · Chief Approved Blueprint & Live Callouts");
        },
      );
    };

    try {
      const runId = await startBattleRun(baseMap, "#DEMO0001");
      battleCleanupRef.current = subscribeRunEvents(
        runId,
        (ev) => {
          collectedEvents.push(ev);
          setBattleEvents((prev) => [...prev, ev]);
          if (ev.agent === "critic" && ev.data?.findings) {
            setStageLabel("Stage 2 · Critic simulation paths & trap risks");
          } else if (ev.agent === "chief" && (ev.kind === "final" || ev.data?.verdict === "approve")) {
            setStageLabel("Stage 3 · Chief Approved Blueprint & Live Callouts");
          }
        },
        async () => {
          try {
            const payload = await getRunResult<BattleResult>(runId);
            const finalRes = payload.result ?? SAMPLE_BATTLE_RESULT;
            setBattleResult(finalRes);
            if (payload.result && collectedEvents.length > 0) {
              try {
                window.localStorage.setItem(
                  LAST_RUN_STORAGE_KEY,
                  JSON.stringify({ base: baseMap, events: collectedEvents, result: payload.result }),
                );
                setHasSavedRun(true);
              } catch {
                // Ignore quota errors
              }
            }
          } catch {
            setBattleResult(SAMPLE_BATTLE_RESULT);
            setBattleOffline(true);
          } finally {
            setBattleRunning(false);
          }
        },
        () => startOfflineBattle(baseMap),
      );
    } catch {
      startOfflineBattle(baseMap);
    }
  };

  const runAnalyseFlow = async (manualCorners?: {
    top: [number, number];
    right: [number, number];
    bottom: [number, number];
    left: [number, number];
  }) => {
    battleCleanupRef.current?.();
    setRunKey((k) => k + 1);
    setBattleEvents([]);
    setBattleResult(null);
    setBattleOffline(false);
    setBattleRunning(true);
    setNeedsCorners(false);
    setStageLabel("Stage 1 · Detecting base diamond & defenses…");

    try {
      let blob = uploadedBlob;
      if (!blob) {
        const resp = await fetch(screenshotUrl);
        blob = await resp.blob();
      }
      const scoutRes = await scoutScreenshot(blob, screenshotName, manualCorners);

      if (scoutRes.needs_corners) {
        setBattleRunning(false);
        setNeedsCorners(true);
        setCorners({});
        setTransform(null);
        setScoutedBase(null);
        setStageLabel("Auto-detect missed the base diamond — click the 4 corners (Top, Right, Bottom, Left)");
        return;
      }

      if (scoutRes.base && scoutRes.transform) {
        setActiveBase(scoutRes.base);
        setScoutedBase(scoutRes.base);
        setTransform(scoutRes.transform);
        await startBattleCouncil(scoutRes.base);
        return;
      }
      throw new Error("Incomplete scout response");
    } catch {
      // Backend unreachable -> smooth offline showcase with demo base + transform + sample council
      const fallbackTransform = manualCorners
        ? buildTransformFromCorners(manualCorners, imgSize)
        : DEFAULT_FALLBACK_TRANSFORM;
      setTransform(fallbackTransform);
      setActiveBase(preferredBase);
      setScoutedBase(preferredBase);
      await startBattleCouncil(preferredBase);
    }
  };

  const handleSetCorner = (name: CornerName, pt: [number, number]) => {
    const updated = { ...corners, [name]: pt };
    setCorners(updated);
    if (CORNER_ORDER.every((c) => Boolean(updated[c]))) {
      const fullCorners = {
        top: updated.top!,
        right: updated.right!,
        bottom: updated.bottom!,
        left: updated.left!,
      };
      setNeedsCorners(false);
      void runAnalyseFlow(fullCorners);
    }
  };

  const handleUploadScreenshot = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const url = URL.createObjectURL(file);
    setScreenshotUrl(url);
    setScreenshotName(file.name);
    setUploadedBlob(file);
    setNeedsCorners(false);
    setCorners({});
    setScoutedBase(null);
    setBattleEvents([]);
    setBattleResult(null);
    setStageLabel(`Loaded ${file.name} — press Analyse`);
  };

  const handleSelectPresetScreenshot = (id: string) => {
    const found = screenshots.find((s) => s.id === id);
    if (!found) return;
    setScreenshotUrl(found.url);
    setScreenshotName(found.id);
    setUploadedBlob(null);
    setNeedsCorners(false);
    setCorners({});
    setScoutedBase(null);
    setBattleEvents([]);
    setBattleResult(null);
    setStageLabel(`Loaded ${found.id} — press Analyse`);
  };

  const handleReplayDemo = () => {
    battleCleanupRef.current?.();
    const saved = loadSavedBattleRun();
    const eventsToPlay = saved?.events ?? SAMPLE_BATTLE_EVENTS;
    const resultToShow = saved?.result ?? SAMPLE_BATTLE_RESULT;
    const baseToUse = saved?.base ?? preferredBase;
    setActiveBase(baseToUse);
    setScoutedBase(baseToUse);
    setTransform((t) => t ?? DEFAULT_FALLBACK_TRANSFORM);
    setBattleEvents([]);
    setBattleResult(null);
    setBattleOffline(!saved);
    setBattleRunning(true);
    setRunKey((k) => k + 1);

    battleCleanupRef.current = playTimedEvents(
      eventsToPlay,
      (ev) => setBattleEvents((prev) => [...prev, ev]),
      () => {
        setBattleResult(resultToShow);
        setBattleRunning(false);
      },
    );
  };

  // Live Critic findings from most recent critic simulation event, else final result findings
  const latestCriticFindings = useMemo<CriticFindings | null>(() => {
    for (let i = battleEvents.length - 1; i >= 0; i -= 1) {
      const f = battleEvents[i].data?.findings;
      if (f) return f;
    }
    return battleResult?.critic_findings ?? null;
  }, [battleEvents, battleResult]);

  return (
    <div className="app-shell">
      <header className="topbar wood-frame">
        <div className="brand">
          <div className="crest" aria-hidden="true">
            <svg viewBox="0 0 32 32">
              <path fill="#eab308" d="M16 2L4 7v8c0 7.7 5.1 14.3 12 16 6.9-1.7 12-8.3 12-16V7L16 2z" />
              <path fill="#3b2212" d="M16 5.4l8.5 3.6v6c0 5.8-3.6 10.9-8.5 12.6-4.9-1.7-8.5-6.8-8.5-12.6V9L16 5.4z" />
              <path fill="#fde047" d="M16 9l2 4.4 4.8.6-3.5 3.4.9 4.7-4.2-2.3-4.2 2.3.9-4.7-3.5-3.4 4.8-.6z" />
            </svg>
          </div>
          <div>
            <div className="brand-title">War Chief</div>
            <div className="brand-sub">Autonomous Attack Council</div>
          </div>
        </div>

        <nav className="nav-tabs small-tabs" aria-label="Views">
          <button
            type="button"
            className={`nav-tab ${screen === "war_room" ? "is-active" : ""}`}
            aria-current={screen === "war_room" ? "page" : undefined}
            onClick={() => setScreen("war_room")}
          >
            War Room
          </button>
          <button
            type="button"
            className={`nav-tab nav-tab-sm ${screen === "replay" ? "is-active" : ""}`}
            aria-current={screen === "replay" ? "page" : undefined}
            onClick={() => setScreen("replay")}
          >
            Replay
          </button>
          <button
            type="button"
            className={`nav-tab nav-tab-sm ${screen === "village" ? "is-active" : ""}`}
            aria-current={screen === "village" ? "page" : undefined}
            onClick={() => setScreen("village")}
          >
            Village
          </button>
        </nav>
      </header>

      <main className="main-stage">
        {screen === "war_room" && (
          <div className="warroom-screen">
            <div className="warroom-topbar wood-frame">
              <div className="warroom-inputs">
                <label className="btn btn-wood upload-label">
                  Upload screenshot
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    onChange={handleUploadScreenshot}
                    hidden
                  />
                </label>

                {screenshots.length > 0 && (
                  <select
                    aria-label="Choose demo screenshot"
                    className="screenshot-select"
                    value={screenshots.some((s) => s.id === screenshotName) ? screenshotName : ""}
                    onChange={(e) => handleSelectPresetScreenshot(e.target.value)}
                  >
                    {!screenshots.some((s) => s.id === screenshotName) && (
                      <option value="">{screenshotName}</option>
                    )}
                    {screenshots.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                )}
              </div>

              <button
                type="button"
                className="btn btn-gold btn-analyse"
                disabled={battleRunning || !screenshotUrl}
                onClick={() => void runAnalyseFlow()}
              >
                {battleRunning ? "Analysing…" : "Analyse"}
              </button>
            </div>

            {battleOffline && (
              <div className="banner banner-warn">
                Offline fallback active — displaying bundled council progression &amp; sample plan.
              </div>
            )}

            <div className="warroom-split">
              <WarRoomCanvas
                imageUrl={screenshotUrl}
                transform={transform}
                base={scoutedBase}
                findings={latestCriticFindings}
                finalPlan={approvedPlan}
                approved={Boolean(approvedVerdict)}
                needsCorners={needsCorners}
                corners={corners}
                onSetCorner={handleSetCorner}
                onImageLoaded={setImgSize}
                stageLabel={stageLabel}
              />

              <AgentLog events={battleEvents} isRunning={battleRunning} title="Live Agent Chat" />
            </div>

            {approvedVerdict && approvedPlan && (
              <>
                <WarRoomBottomBar plan={approvedPlan} verdict={approvedVerdict} runKey={runKey} />
                <ReplayView
                  base={activeBase}
                  result={battleResult}
                  findings={latestCriticFindings}
                  offlineMode={battleOffline}
                  hasSavedRun={hasSavedRun}
                  onReplayDemo={handleReplayDemo}
                />
              </>
            )}
          </div>
        )}

        {screen === "replay" && (
          <ReplayView
            base={activeBase}
            result={battleResult}
            findings={latestCriticFindings}
            offlineMode={battleOffline}
            hasSavedRun={hasSavedRun}
            onReplayDemo={handleReplayDemo}
          />
        )}

        {screen === "village" && (
          <VillageView
            villageState={SAMPLE_VILLAGE_STATE}
            events={villageEvents}
            result={villageResult}
            approvedBattlePlan={approvedPlan}
            isRunning={villageRunning}
            offlineMode={villageOffline}
            onPlanVillage={() => void handlePlanVillage()}
          />
        )}
      </main>
    </div>
  );
}

export default App;
