"""LangGraph village upgrade pipeline: Economy -> CP-SAT Solver -> Chief."""
from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.config import AGENT_MODELS, get_model, skill  # noqa: E402
from agents.schemas import ChiefVerdict, EconomyOutput, Event  # noqa: E402
from services.coc_api import get_player, get_war_windows  # noqa: E402
from services.rules import max_count, max_level  # noqa: E402
from services.solver import (  # noqa: E402
    DEFAULT_INCOME_PER_HOUR,
    build_catalogue,
    solve_schedule,
)


class VillageState(TypedDict):
    village_state: dict
    player: dict
    catalogue: dict
    approved_plan: dict | None
    priorities: list[dict]
    schedule: dict | None
    blocked_upgrades: list[dict]
    verdict: dict | None
    events: list[Event]


def _get_queue(config: RunnableConfig | None, fallback: asyncio.Queue | None) -> asyncio.Queue | None:
    if config and isinstance(config, dict):
        q = config.get("configurable", {}).get("event_queue")
        if q is not None:
            return q
    return fallback


def _get_t0(config: RunnableConfig | None, fallback: float) -> float:
    if config and isinstance(config, dict):
        t0 = config.get("configurable", {}).get("started_at")
        if t0 is not None:
            return float(t0)
    return fallback


async def _emit(
    events: list[Event],
    queue: asyncio.Queue | None,
    t0: float,
    agent: str,
    kind: str,
    text: str,
    data: dict | None = None,
    to: str = "all",
    round_num: int = 1,
) -> None:
    ev = Event(
        t=round(max(0.0, time.monotonic() - t0), 2),
        agent=agent,  # type: ignore[arg-type]
        to=to,
        round=round_num,
        kind=kind,    # type: ignore[arg-type]
        text=text,
        data=data or {},
    )
    events.append(ev)
    if queue is not None:
        await queue.put(ev)


async def _call_structured(
    agent: str,
    schema: type,
    prompt: str,
    events: list[Event],
    queue: asyncio.Queue | None,
    t0: float,
    prompt_summary: str = "",
) -> tuple[Any, dict[str, Any]]:
    """Invoke an agent's structured-output model, retrying once on invalid output."""
    model = get_model(agent)
    cfg = AGENT_MODELS.get(agent, {})
    structured = model.with_structured_output(schema)
    system_prompt = skill(agent)
    last_err: Exception | None = None

    for attempt in range(2):
        user_text = prompt if attempt == 0 else (
            f"{prompt}\n\nPrevious output was invalid ({last_err}). "
            f"Return valid output matching {schema.__name__}."
        )
        messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_text)]
        try:
            if hasattr(structured, "ainvoke"):
                raw = await structured.ainvoke(messages)
            else:
                raw = structured.invoke(messages)
            if raw is None:
                raise ValueError(f"{agent} returned None")
            if isinstance(raw, schema):
                parsed = raw
            elif isinstance(raw, dict):
                parsed = schema.model_validate(raw)
            elif hasattr(raw, "model_dump"):
                parsed = schema.model_validate(raw.model_dump())
            else:
                raise TypeError(f"Unexpected output type from {agent}: {type(raw).__name__}")
            debug = {
                "provider": cfg.get("provider", "unknown"),
                "model": cfg.get("model", "unknown"),
                "prompt_summary": prompt_summary or prompt[:240],
                "raw_output": parsed.model_dump(),
            }
            return parsed, debug
        except Exception as exc:  # noqa: BLE001
            last_err = exc

    await _emit(
        events,
        queue,
        t0,
        agent,
        "error",
        f"{agent} failed structured output after retry: {last_err}",
    )
    raise RuntimeError(f"{agent} failed structured output after retry: {last_err}") from last_err


def validate_village_schedule(village_state: dict, schedule: dict | None) -> list[str]:
    """Hard rule checks for the scheduled upgrades (builders, lab, war windows, resources)."""
    if not schedule or schedule.get("status") not in ("OPTIMAL", "FEASIBLE"):
        return ["solver did not produce a feasible schedule"]

    scheduled = schedule.get("scheduled", [])
    if not scheduled:
        return ["schedule contains no upgrades"]

    errors: list[str] = []
    builders = {b["id"]: float(b.get("busy_until_hours", 0)) for b in village_state.get("builders", [])}
    lab_free = float(village_state.get("laboratory_busy_until_hours", 0))
    war_windows = village_state.get("war_windows", [])
    resources = village_state.get("resources", {})
    income = {
        **DEFAULT_INCOME_PER_HOUR,
        **(village_state.get("income_per_hour") or {}),
    }

    by_builder: dict[Any, list[dict]] = {}
    lab_tasks: list[dict] = []

    for item in scheduled:
        name = item["upgrade"]
        s = float(item["start_hours"])
        e = float(item["end_hours"])
        if s < 0 or e <= s:
            errors.append(f"{name}: invalid interval [{s}, {e})")

        if item.get("kind") == "lab":
            if s < lab_free:
                errors.append(f"{name}: starts at {s}h before laboratory is free ({lab_free}h)")
            lab_tasks.append(item)
        else:
            bid = item.get("builder_id")
            if bid not in builders:
                errors.append(f"{name}: unknown builder_id {bid}")
            else:
                if s < builders[bid]:
                    errors.append(f"{name}: starts at {s}h before builder {bid} is free ({builders[bid]}h)")
                by_builder.setdefault(bid, []).append(item)

        if item.get("is_key_hero") or item.get("kind") == "hero":
            for w in war_windows:
                ws, we = float(w["start_hours"]), float(w["end_hours"])
                if s < we and e > ws:
                    errors.append(
                        f"{name}: key-hero upgrade [{s}h, {e}h) overlaps war window [{ws}h, {we}h)"
                    )

    for bid, items in by_builder.items():
        ordered = sorted(items, key=lambda x: (x["start_hours"], x["end_hours"]))
        for a, b in zip(ordered, ordered[1:]):
            if a["end_hours"] > b["start_hours"]:
                errors.append(
                    f"builder {bid} overlap: {a['upgrade']} [{a['start_hours']}, {a['end_hours']}) "
                    f"and {b['upgrade']} [{b['start_hours']}, {b['end_hours']})"
                )

    lab_ordered = sorted(lab_tasks, key=lambda x: (x["start_hours"], x["end_hours"]))
    for a, b in zip(lab_ordered, lab_ordered[1:]):
        if a["end_hours"] > b["start_hours"]:
            errors.append(
                f"laboratory overlap: {a['upgrade']} [{a['start_hours']}, {a['end_hours']}) "
                f"and {b['upgrade']} [{b['start_hours']}, {b['end_hours']})"
            )

    # Check cumulative resource feasibility at every start time.
    by_res: dict[str, list[dict]] = {}
    for item in scheduled:
        if item.get("cost", 0) > 0:
            by_res.setdefault(item.get("resource", "gold"), []).append(item)
    for res, items in by_res.items():
        init_amt = float(resources.get(res, 0))
        rate = float(income.get(res, 0))
        for item in items:
            t_start = float(item["start_hours"])
            spent = sum(
                float(other["cost"])
                for other in items
                if float(other["start_hours"]) <= t_start
            )
            available = init_amt + rate * t_start
            if spent > available + 1e-6:
                errors.append(
                    f"{item['upgrade']}: insufficient {res} at {t_start}h "
                    f"(need {math.ceil(spent)}, have {math.floor(available)})"
                )

    th = village_state.get("town_hall")
    if th is not None:
        for item in scheduled:
            name = item["upgrade"]
            limit_cnt = max_count(int(th), name)
            if limit_cnt is not None and limit_cnt <= 0:
                errors.append(f"{name}: not available at TH{th} (max_count={limit_cnt})")
            target_lvl = item.get("target_level")
            if target_lvl is not None:
                limit_lvl = max_level(int(th), name)
                if limit_lvl is not None and int(target_lvl) > limit_lvl:
                    errors.append(f"{name}: target level {target_lvl} exceeds TH{th} max_level {limit_lvl}")

        for btype, cnt in (village_state.get("building_counts") or {}).items():
            limit_cnt = max_count(int(th), btype)
            if limit_cnt is not None and int(cnt) > limit_cnt:
                errors.append(f"{btype}: count {cnt} exceeds TH{th} max_count {limit_cnt}")

        for btype, lvl in (village_state.get("building_levels") or {}).items():
            limit_lvl = max_level(int(th), btype)
            if limit_lvl is not None and int(lvl) > limit_lvl:
                errors.append(f"{btype}: level {lvl} exceeds TH{th} max_level {limit_lvl}")

    return errors


def _extract_battle_plan_units(approved_plan: dict | None) -> list[str]:
    """Return ordered unique troops and spells used by a previously approved battle plan."""
    if not approved_plan:
        return []
    units: list[str] = []
    for dep in approved_plan.get("deployments", []):
        tr = dep.get("troop")
        if tr and tr not in units:
            units.append(tr)
    for sp in approved_plan.get("spells", []):
        sname = sp.get("spell")
        if sname and sname not in units:
            units.append(sname)
    return units


def _find_war_blocked_upgrades(
    village_state: dict,
    priorities: list[dict],
    catalogue: dict,
    schedule: dict,
) -> list[dict[str, Any]]:
    """Detect hero upgrades that an immediate start would collide with a war window."""
    builders = village_state.get("builders") or [{"id": 1, "busy_until_hours": 0}]
    earliest_builder = min(float(b.get("busy_until_hours", 0)) for b in builders)
    war_windows = village_state.get("war_windows") or []
    if not war_windows:
        return []

    scheduled_by_name = {
        item["upgrade"]: item for item in (schedule or {}).get("scheduled", [])
    }
    prio_by_name = {p["upgrade"]: p for p in priorities}

    candidates = list(dict.fromkeys([*(village_state.get("wish_list") or []), *prio_by_name.keys()]))
    blocked: list[dict[str, Any]] = []
    for name in candidates:
        spec = catalogue.get(name, {})
        prio = prio_by_name.get(name, {})
        is_hero = bool(spec.get("is_key_hero") or spec.get("kind") == "hero" or prio.get("hero_war_conflict"))
        if not is_hero:
            continue
        dur = float(spec.get("duration_hours", 0))
        if dur <= 0:
            continue
        attempt_start = earliest_builder
        attempt_end = attempt_start + dur
        for w in war_windows:
            ws, we = float(w["start_hours"]), float(w["end_hours"])
            if attempt_start < we and attempt_end > ws:
                sched_item = scheduled_by_name.get(name)
                blocked.append({
                    "upgrade": name,
                    "rule": (
                        f"hero_war_conflict: {name} immediate start [{attempt_start:g}h, {attempt_end:g}h) "
                        f"overlaps war window [{ws:g}h, {we:g}h)"
                    ),
                    "attempted_window": [attempt_start, attempt_end],
                    "war_window": [ws, we],
                    "deferred_to_hours": sched_item["start_hours"] if sched_item else None,
                    "deferred_end_hours": sched_item["end_hours"] if sched_item else None,
                })
                break
    return blocked


def build_village_graph(
    event_queue: asyncio.Queue | None = None,
    started_at: float | None = None,
):
    """Build and compile the Village LangGraph workflow."""
    default_t0 = started_at if started_at is not None else time.monotonic()

    async def economy_node(state: VillageState, config: RunnableConfig) -> dict:
        queue = _get_queue(config, event_queue)
        t0 = _get_t0(config, default_t0)
        events = list(state.get("events", []))
        vs = state["village_state"]
        cat = state["catalogue"]
        approved_plan = state.get("approved_plan")
        plan_units = _extract_battle_plan_units(approved_plan)

        await _emit(
            events, queue, t0, "economy", "thinking",
            f"Economy is ranking {len(vs.get('wish_list', []))} upgrades for TH{vs.get('town_hall', '?')}.",
            to="chief", round_num=1,
        )

        relevant_names = list(dict.fromkeys([*vs.get("wish_list", []), *plan_units, *cat.keys()]))
        catalogue_view = {k: cat[k] for k in relevant_names if k in cat}
        instruction = (
            "Rank the wish_list upgrades with weights 1-10. "
            "Do NOT set start times; set hero_war_conflict=true if a hero upgrade started now "
            "would overlap war_windows."
        )
        if approved_plan and plan_units:
            instruction += (
                f" An attack plan '{approved_plan.get('name', 'approved')}' was approved earlier in this session "
                f"using {plan_units}; include and prioritise laboratory upgrades for those troops/spells "
                "and state in your reason which plan troops/spells you are prioritising."
            )

        prompt_payload: dict[str, Any] = {
            "village_state": vs,
            "player": state.get("player", {}),
            "catalogue": catalogue_view,
            "instruction": instruction,
        }
        if approved_plan:
            prompt_payload["approved_battle_plan"] = approved_plan
            prompt_payload["battle_plan_units"] = plan_units

        econ_summary = (
            f"TH{vs.get('town_hall', '?')}, builders={len(vs.get('builders', []))}, "
            f"war_windows={len(vs.get('war_windows', []))}, wish_list={len(vs.get('wish_list', []))}"
            + (f", approved_plan_units={plan_units}" if plan_units else "")
        )

        out, econ_debug = await _call_structured(
            "economy", EconomyOutput, json.dumps(prompt_payload), events, queue, t0, prompt_summary=econ_summary
        )
        priorities = [p.model_dump() for p in out.priorities]
        if plan_units:
            unit_set = set(plan_units)
            for p in priorities:
                if p["upgrade"] in unit_set and cat.get(p["upgrade"], {}).get("kind") == "lab":
                    p["weight"] = max(int(p.get("weight", 1)), 10)
            priorities.sort(key=lambda p: -int(p.get("weight", 0)))

        econ_text = " | ".join(f"{p['upgrade']} ({p['weight']}): {p['reason']}" for p in priorities)

        econ_evidence = {
            "proposed_upgrades": [
                {
                    "upgrade": p["upgrade"],
                    "weight": p["weight"],
                    "hero_war_conflict": p.get("hero_war_conflict", False),
                    "reason": p["reason"],
                }
                for p in priorities
            ],
            "battle_plan_units": plan_units,
        }

        await _emit(
            events, queue, t0, "economy", "proposal",
            econ_text,
            data={
                "priorities": priorities,
                "battle_plan_units": plan_units,
                "evidence": econ_evidence,
                "debug": econ_debug,
            },
            to="system", round_num=1,
        )
        return {"priorities": priorities, "events": events}

    async def solver_node(state: VillageState, config: RunnableConfig) -> dict:
        queue = _get_queue(config, event_queue)
        t0 = _get_t0(config, default_t0)
        events = list(state.get("events", []))

        await _emit(
            events, queue, t0, "system", "thinking",
            f"Solver is scheduling {len(state['priorities'])} upgrades with OR-Tools CP-SAT.",
            to="chief", round_num=1,
        )

        schedule = await asyncio.to_thread(
            solve_schedule,
            state["village_state"],
            state["priorities"],
            state["catalogue"],
        )

        war_blocked_map = {
            b["upgrade"]: b
            for b in _find_war_blocked_upgrades(
                state["village_state"],
                state["priorities"],
                state["catalogue"],
                schedule,
            )
        }
        solver_evidence = {
            "schedule": [
                {
                    "upgrade": item["upgrade"],
                    "worker": item["worker"],
                    "start_hours": item["start_hours"],
                    "end_hours": item["end_hours"],
                    "moved_after_war": item["upgrade"] in war_blocked_map,
                    "status_note": "moved after war" if item["upgrade"] in war_blocked_map else "",
                }
                for item in schedule.get("scheduled", [])
            ],
            "makespan_hours": schedule.get("makespan_hours", 0),
            "idle_builder_hours": schedule.get("idle_builder_hours", 0),
        }

        await _emit(
            events, queue, t0, "system", "simulation",
            f"Scheduled {len(schedule['scheduled'])} upgrades "
            f"(makespan={schedule['makespan_hours']}h, idle={schedule['idle_builder_hours']}h)",
            data={**schedule, "evidence": solver_evidence},
            to="chief", round_num=1,
        )
        return {"schedule": schedule, "events": events}

    async def chief_node(state: VillageState, config: RunnableConfig) -> dict:
        queue = _get_queue(config, event_queue)
        t0 = _get_t0(config, default_t0)
        events = list(state.get("events", []))
        schedule = state.get("schedule") or {}

        await _emit(
            events, queue, t0, "chief", "thinking",
            f"Chief is checking {len(schedule.get('scheduled', []))} scheduled upgrades against rules.",
            to="all", round_num=1,
        )

        blocked_upgrades = _find_war_blocked_upgrades(
            state["village_state"],
            state.get("priorities", []),
            state.get("catalogue", {}),
            schedule,
        )
        for blocked in blocked_upgrades:
            await _emit(
                events,
                queue,
                t0,
                "chief",
                "verdict",
                blocked["rule"],
                data={"verdict": "block", "blocked": blocked, "failed_rules": [blocked["rule"]]},
                to="economy",
                round_num=1,
            )

        failed_rules = validate_village_schedule(state["village_state"], schedule)
        rule_checks = {
            "passed": len(failed_rules) == 0,
            "failed_rules": failed_rules,
            "blocked_immediate_upgrades": blocked_upgrades,
        }

        prompt_payload = {
            "village_state": state["village_state"],
            "schedule": schedule,
            "rule_checks": rule_checks,
        }
        chief_summary = (
            f"scheduled={len(schedule.get('scheduled', []))}, "
            f"makespan={schedule.get('makespan_hours', 0)}h, "
            f"rule_checks_passed={rule_checks['passed']}, failed={len(failed_rules)}, "
            f"war_blocked={len(blocked_upgrades)}"
        )
        verdict, chief_debug = await _call_structured(
            "chief", ChiefVerdict, json.dumps(prompt_payload), events, queue, t0, prompt_summary=chief_summary
        )

        code_verdict = "veto" if failed_rules else "approve"
        if verdict.verdict != code_verdict or verdict.failed_rules != failed_rules:
            verdict = verdict.model_copy(
                update={
                    "verdict": code_verdict,
                    "failed_rules": list(failed_rules),
                }
            )

        verdict_dict = verdict.model_dump()
        rule_check_list = [
            {
                "rule": "Feasible CP-SAT schedule",
                "passed": schedule.get("status") in ("OPTIMAL", "FEASIBLE"),
            },
            {
                "rule": "Builder & Lab availability windows",
                "passed": not any("before " in r or "overlap:" in r or "unknown builder" in r for r in failed_rules),
            },
            {
                "rule": "No hero overlaps war window",
                "passed": not any("overlaps war window" in r for r in failed_rules),
                "detail": blocked_upgrades[0]["rule"] if blocked_upgrades else "ok",
            },
            {
                "rule": "Resources & income sufficient",
                "passed": not any("insufficient " in r for r in failed_rules),
            },
            {
                "rule": "Town Hall count & level limits",
                "passed": not any("exceeds TH" in r or "not available at TH" in r for r in failed_rules),
            },
        ]
        chief_evidence = {
            "rule_checks": rule_check_list,
            "final_status": "APPROVED" if verdict.verdict == "approve" else "REJECTED",
        }
        chief_text = (
            "; ".join(verdict.failed_rules)
            if verdict.verdict == "veto"
            else (verdict.player_plan.strip() or verdict.memory_note.strip() or f"{len(schedule.get('scheduled', []))} upgrades")
        )
        await _emit(
            events, queue, t0, "chief", "verdict",
            chief_text,
            data={
                "verdict": verdict.verdict,
                "failed_rules": verdict.failed_rules,
                "evidence": chief_evidence,
                "debug": chief_debug,
            },
            to="all", round_num=1,
        )
        await _emit(
            events, queue, t0, "chief", "final",
            chief_text,
            data={
                "verdict": verdict_dict,
                "schedule": schedule,
                "blocked_upgrades": blocked_upgrades,
                "evidence": chief_evidence,
                "debug": chief_debug,
            },
            to="all", round_num=1,
        )
        return {"verdict": verdict_dict, "blocked_upgrades": blocked_upgrades, "events": events}

    builder = StateGraph(VillageState)
    builder.add_node("economy", economy_node)
    builder.add_node("solver", solver_node)
    builder.add_node("chief", chief_node)

    builder.add_edge(START, "economy")
    builder.add_edge("economy", "solver")
    builder.add_edge("solver", "chief")
    builder.add_edge("chief", END)

    return builder.compile()


async def run_village(
    village_state: dict | None = None,
    player: dict | None = None,
    player_tag: str = "#DEMO0001",
    clan_tag: str = "#DEMO_CLAN",
    catalogue: dict | None = None,
    approved_plan: dict | None = None,
    event_queue: asyncio.Queue | None = None,
) -> VillageState:
    """Run the village upgrade-planning graph and return the final VillageState."""
    if village_state is None:
        village_state = json.loads((REPO_ROOT / "data" / "demo" / "village_state.json").read_text(encoding="utf-8"))
    if player is None:
        player = get_player(player_tag)
    if village_state.get("war_windows") is None:
        village_state = {**village_state, "war_windows": get_war_windows(player.get("clan_tag") or clan_tag)}

    merged_catalogue = build_catalogue(village_state, catalogue)
    initial_state: VillageState = {
        "village_state": village_state,
        "player": player,
        "catalogue": merged_catalogue,
        "approved_plan": approved_plan,
        "priorities": [],
        "schedule": None,
        "blocked_upgrades": [],
        "verdict": None,
        "events": [],
    }
    graph = build_village_graph(event_queue=event_queue, started_at=time.monotonic())
    return await graph.ainvoke(initial_state)
