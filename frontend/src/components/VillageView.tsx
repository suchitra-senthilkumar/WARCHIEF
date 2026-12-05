import type { AgentEvent, Plan, VillageResult, VillageState } from "../types";
import { AgentLog } from "./AgentLog";

interface VillageViewProps {
  villageState: VillageState;
  events: AgentEvent[];
  result: VillageResult | null;
  approvedBattlePlan: Plan | null;
  isRunning: boolean;
  offlineMode: boolean;
  onPlanVillage: () => void;
}

function formatCost(cost: number, resource: string): string {
  const shortRes = resource === "dark_elixir" ? "DE" : resource === "elixir" ? "Elixir" : "Gold";
  if (cost >= 1_000_000) return `${(cost / 1_000_000).toFixed(1)}M ${shortRes}`;
  if (cost >= 1_000) return `${Math.round(cost / 1_000)}k ${shortRes}`;
  return `${cost} ${shortRes}`;
}

export function VillageView({
  villageState,
  events,
  result,
  approvedBattlePlan,
  isRunning,
  offlineMode,
  onPlanVillage,
}: VillageViewProps) {
  const schedule = result?.schedule ?? null;
  const scheduled = schedule?.scheduled ?? [];
  const horizon = Math.max(
    schedule?.makespan_hours ?? 0,
    ...(villageState.war_windows ?? []).map((w) => w.end_hours),
    240,
  );

  const workers = [
    ...villageState.builders.map((b) => ({
      id: `builder_${b.id}`,
      label: `Builder ${b.id}`,
      busyUntil: b.busy_until_hours,
    })),
    {
      id: "laboratory",
      label: "Laboratory",
      busyUntil: villageState.laboratory_busy_until_hours,
    },
  ];

  const blockedUpgrades = result?.blocked_upgrades ?? [];
  const fallbackConflicted =
    blockedUpgrades.length === 0
      ? (result?.priorities ?? [])
          .filter((p) => p.hero_war_conflict)
          .map((p) => {
            const sched = scheduled.find((s) => s.upgrade === p.upgrade);
            const war = villageState.war_windows[0];
            return {
              upgrade: p.upgrade,
              rule: `hero_war_conflict: ${p.upgrade} overlaps war window [${war?.start_hours ?? 48}h, ${war?.end_hours ?? 72}h)`,
              deferred_to_hours: sched?.start_hours ?? null,
              deferred_end_hours: sched?.end_hours ?? null,
            };
          })
      : [];

  const allBlocked = [...blockedUpgrades, ...fallbackConflicted];

  const firstWar = villageState.war_windows?.[0];
  const battleUnits = approvedBattlePlan
    ? Array.from(
        new Set([
          ...approvedBattlePlan.deployments.map((d) => d.troop),
          ...approvedBattlePlan.spells.map((s) => s.spell),
        ]),
      )
    : [];

  const ticks = [0, 48, 72, 144, horizon];

  return (
    <div className="village-layout">
      {/* Top action bar + Village Status Cards */}
      <div className="village-topbar wood-frame">
        <div>
          <h2 className="village-title">Village Upgrade Planner · TH{villageState.town_hall}</h2>
          <p className="village-sub">
            Wish list: {villageState.wish_list.map((w) => w.replace(/_/g, " ")).join(", ")}
            {battleUnits.length > 0 && (
              <span className="plan-priority-note">
                {" "}
                · Prioritising Lab for approved plan ({battleUnits.join(", ")})
              </span>
            )}
          </p>
        </div>

        <button
          type="button"
          className="btn btn-gold btn-analyse"
          disabled={isRunning}
          onClick={onPlanVillage}
        >
          {isRunning ? "Planning…" : "Plan my village"}
        </button>
      </div>

      <div className="village-status-grid">
        {villageState.builders.map((b) => (
          <div key={b.id} className="status-card wood-frame">
            <span className="status-label">Builder {b.id}</span>
            <strong className="status-value">
              {b.busy_until_hours > 0 ? `Finishing in ${b.busy_until_hours}h` : "Free now"}
            </strong>
          </div>
        ))}

        <div className="status-card wood-frame">
          <span className="status-label">Laboratory</span>
          <strong className="status-value">
            {villageState.laboratory_busy_until_hours > 0
              ? `Busy ${villageState.laboratory_busy_until_hours}h`
              : "Idle now"}
          </strong>
        </div>

        <div className="status-card wood-frame">
          <span className="status-label">Resources</span>
          <strong className="status-value status-value-sm">
            {formatCost(villageState.resources.gold ?? 0, "gold")} ·{" "}
            {formatCost(villageState.resources.elixir ?? 0, "elixir")} ·{" "}
            {formatCost(villageState.resources.dark_elixir ?? 0, "dark_elixir")}
          </strong>
        </div>

        <div className="status-card wood-frame status-card-war">
          <span className="status-label">War Countdown</span>
          <strong className="status-value">
            {firstWar ? `Starts in ${firstWar.start_hours}h (${firstWar.start_hours}h–${firstWar.end_hours}h)` : "No war scheduled"}
          </strong>
        </div>
      </div>

      {offlineMode && (
        <div className="banner banner-warn">
          Offline fallback active — displaying bundled scenario 2 CP-SAT upgrade schedule.
        </div>
      )}

      <div className="village-grid">
        <AgentLog events={events} isRunning={isRunning} title="Economy & Chief Chat" />

        <div className="village-right">
          {/* Chief Blocked Upgrades + Exact Rule */}
          {allBlocked.length > 0 && (
            <section className="panel wood-frame blocked-banner-card" aria-label="Chief War-Blocked Upgrades">
              <header className="panel-header">
                <div className="panel-title-wrap">
                  <h2>Chief Rule Block</h2>
                  <span className="pill pill-bad">BLOCKED FOR WAR</span>
                </div>
              </header>
              <ul className="advisory-list">
                {allBlocked.map((b) => (
                  <li key={b.upgrade} className="blocked-rule-box">
                    <div className="advisory-head">
                      <strong>{b.upgrade.replace(/_/g, " ").toUpperCase()}</strong>
                      {b.deferred_to_hours != null && (
                        <span className="pill pill-ok">
                          Moved after war: {b.deferred_to_hours}h–{b.deferred_end_hours ?? ""}h
                        </span>
                      )}
                    </div>
                    <p className="blocked-rule-text">
                      <strong>Rule:</strong> {b.rule}
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="panel wood-frame">
            <header className="panel-header">
              <div className="panel-title-wrap">
                <h2>Builder &amp; Laboratory Timeline</h2>
                {schedule && (
                  <span className="pill">
                    Makespan {schedule.makespan_hours}h · Idle {schedule.idle_builder_hours}h
                  </span>
                )}
              </div>
              {result?.verdict && (
                <span className={`pill ${result.verdict.verdict === "approve" ? "pill-ok" : "pill-bad"}`}>
                  Chief: {result.verdict.verdict}
                </span>
              )}
            </header>

            <div className="timeline-axis">
              <div className="timeline-label-spacer" />
              <div className="timeline-ticks">
                {ticks.map((h) => (
                  <span key={h} style={{ left: `${(h / horizon) * 100}%` }}>
                    {h}h
                  </span>
                ))}
              </div>
            </div>

            <div className="timeline-tracks">
              {workers.map((worker) => {
                const items = scheduled.filter((s) => s.worker === worker.id);
                return (
                  <div key={worker.id} className="timeline-row">
                    <div className="timeline-worker">{worker.label}</div>
                    <div className="timeline-lane">
                      {(villageState.war_windows ?? []).map((w, wi) => (
                        <div
                          key={wi}
                          className="war-shade"
                          style={{
                            left: `${(w.start_hours / horizon) * 100}%`,
                            width: `${((w.end_hours - w.start_hours) / horizon) * 100}%`,
                          }}
                          title={`War Window ${w.start_hours}h - ${w.end_hours}h`}
                        >
                          <span>War {w.start_hours}–{w.end_hours}h</span>
                        </div>
                      ))}

                      {worker.busyUntil > 0 && (
                        <div
                          className="busy-bar"
                          style={{
                            left: "0%",
                            width: `${Math.max(1.8, (worker.busyUntil / horizon) * 100)}%`,
                          }}
                          title={`Busy until ${worker.busyUntil}h`}
                        />
                      )}

                      {items.map((item) => (
                        <div
                          key={`${item.upgrade}-${item.start_hours}`}
                          className={`upgrade-bar ${item.is_key_hero || item.kind === "hero" ? "upgrade-hero" : item.kind === "lab" ? "upgrade-lab" : "upgrade-bldg"}`}
                          style={{
                            left: `${(item.start_hours / horizon) * 100}%`,
                            width: `${Math.max(6, ((item.end_hours - item.start_hours) / horizon) * 100)}%`,
                          }}
                          title={`${item.upgrade}: ${item.start_hours}h -> ${item.end_hours}h (${formatCost(item.cost, item.resource)})`}
                        >
                          <strong>{item.upgrade.replace(/_/g, " ")}</strong>
                          <span>
                            {item.start_hours}–{item.end_hours}h · {formatCost(item.cost, item.resource)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>

            {result?.verdict?.player_plan && (
              <div className="parchment-inset">
                <p>{result.verdict.player_plan}</p>
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
