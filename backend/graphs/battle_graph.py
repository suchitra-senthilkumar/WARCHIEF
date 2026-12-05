"""LangGraph battle-planning pipeline: Scout -> Tactician -> Critic <-> Chief."""
from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.config import AGENT_MODELS, get_model, skill  # noqa: E402
from agents.schemas import (  # noqa: E402
    ChiefVerdict,
    CriticVerdict,
    Event,
    Plan,
    ScoutBriefing,
    TacticianOutput,
)
from services.coc_api import get_player  # noqa: E402
from services.rules import check_base_counts, check_base_levels, infer_town_hall  # noqa: E402
from simengine import evaluate, load_stats, validate_plan  # noqa: E402

THRESHOLD = 0.4
MAX_CRITIC_ROUNDS = 3
MAX_SIM_CALLS_PER_PLAN = 5
SIM_RUNS = 100


class BattleState(TypedDict):
    base: dict
    player: dict
    briefing: dict | None
    plans: list[dict]
    summaries: list[dict]
    critiques: list[dict]
    best: dict | None
    verdict: dict | None
    critic_findings: dict | None
    round: int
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
    round_num: int = 0,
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


def _compute_scout_intel(base: dict, stats: dict, fallback_th: int | None = None) -> dict:
    """Compute defense capabilities, air/ground coverage, trap candidates, and rule flags."""
    b_stats = stats.get("buildings", {})
    defenses = []
    air_defenses = []
    ground_defenses = []
    uncertain: list[str] = []

    for b in base.get("buildings", []):
        st = {**b_stats.get(b.get("type", ""), {}), **b}
        bid = b.get("id", b.get("type", "unknown"))
        conf = b.get("confidence", 1.0)
        if (conf < 0.8 or b.get("uncertain")) and bid not in uncertain:
            uncertain.append(bid)
        if st.get("is_defense"):
            hits = st.get("hits", "ground")
            info = {
                "id": bid,
                "type": b.get("type"),
                "x": b.get("x"),
                "y": b.get("y"),
                "size": st.get("size", 3),
                "range": st.get("range", 0),
                "min_range": st.get("min_range", 0),
                "hits": hits,
                "dps": st.get("dps", 0),
                "splash": st.get("splash", 0),
                "confidence": conf,
            }
            defenses.append(info)
            if hits in ("air", "both"):
                air_defenses.append(bid)
            if hits in ("ground", "both"):
                ground_defenses.append(bid)

    town_hall = infer_town_hall(base, fallback_th=fallback_th)
    count_violations = check_base_counts(base, town_hall=town_hall)
    for v in count_violations:
        for bid in v.get("ids", []):
            if bid not in uncertain:
                uncertain.append(bid)

    return {
        "town_hall": town_hall,
        "camp_capacity": base.get("camp_capacity"),
        "spell_capacity": base.get("spell_capacity"),
        "wall_count": len(base.get("walls", [])),
        "defenses": defenses,
        "air_defenses": air_defenses,
        "ground_defenses": ground_defenses,
        "trap_counts": base.get("trap_counts", {}),
        "trap_candidates": base.get("trap_candidates", {}),
        "known_traps": base.get("known_traps", []),
        "count_violations": count_violations,
        "uncertain_buildings": uncertain,
    }


def _compute_valid_deploy_points(
    base: dict,
    stats: dict,
    per_edge: int = 3,
) -> list[dict]:
    """Compute 8-12 valid deploy points spread across all four edges via validate_plan."""
    troop_name = min(stats["troops"], key=lambda t: stats["troops"][t]["housing"])
    probe_base = {**base, "camp_capacity": max(base.get("camp_capacity") or 10, 10)}

    def _is_valid(x: int, y: int) -> bool:
        probe_plan = {
            "name": "probe",
            "deployments": [{"troop": troop_name, "count": 1, "x": x, "y": y}],
            "spells": [],
        }
        return validate_plan(probe_base, probe_plan, stats) == []

    anchors = (11, 22, 33)
    inward_offsets = (3, 2, 4, 5, 6, 7, 8, 9, 10)
    lateral_nudges = (0, -2, 2, -4, 4, -6, 6)
    seen: set[tuple[int, int]] = set()
    points: list[dict] = []

    edge_specs = (
        ("top", lambda pos, off: (pos, off)),
        ("right", lambda pos, off: (43 - off, pos)),
        ("bottom", lambda pos, off: (pos, 43 - off)),
        ("left", lambda pos, off: (off, pos)),
    )

    for edge, to_xy in edge_specs:
        found_on_edge = 0
        for anchor in anchors:
            if found_on_edge >= per_edge:
                break
            placed = False
            for off in inward_offsets:
                for nudge in lateral_nudges:
                    pos = anchor + nudge
                    if not (1 <= pos <= 42):
                        continue
                    x, y = to_xy(pos, off)
                    if (x, y) not in seen and _is_valid(x, y):
                        seen.add((x, y))
                        points.append({"edge": edge, "x": x, "y": y})
                        found_on_edge += 1
                        placed = True
                        break
                if placed:
                    break

        if found_on_edge < per_edge:
            for off in inward_offsets:
                for pos in range(2, 42, 3):
                    if found_on_edge >= per_edge:
                        break
                    x, y = to_xy(pos, off)
                    if (x, y) not in seen and _is_valid(x, y):
                        seen.add((x, y))
                        points.append({"edge": edge, "x": x, "y": y})
                        found_on_edge += 1
                if found_on_edge >= per_edge:
                    break

    return points


def _check_owned_units(plan_dict: dict, player: dict) -> list[str]:
    """Verify every deployed troop and spell is owned by the player."""
    errors: list[str] = []
    owned_troops = {k for k, lvl in player.get("troops", {}).items() if lvl > 0}
    owned_spells = {k for k, lvl in player.get("spells", {}).items() if lvl > 0}

    for i, dep in enumerate(plan_dict.get("deployments", [])):
        troop = dep.get("troop")
        if troop not in owned_troops:
            errors.append(f"deployment {i}: troop '{troop}' is not owned by player")

    for i, sp in enumerate(plan_dict.get("spells", [])):
        spell = sp.get("spell")
        if spell not in owned_spells:
            errors.append(f"spell {i}: spell '{spell}' is not owned by player")

    return errors


def _summary_rank_key(summary: dict) -> tuple[bool, float, float]:
    return (
        bool(summary.get("valid", False)),
        float(summary.get("p_3star", 0.0)),
        float(summary.get("score", -1.0)),
    )


def _strip_replay(summary: dict) -> dict:
    return {k: v for k, v in summary.items() if k != "replay"}


def _entry_side(x: float, y: float) -> str:
    dx, dy = x - 22.0, y - 22.0
    if abs(dx) >= abs(dy):
        return "west" if dx < 0 else "east"
    return "north" if dy < 0 else "south"


def _extract_tactician_evidence(plans: list[dict]) -> dict[str, Any]:
    """Summarize army composition, entry side(s), and spell timings from Tactician plan JSON."""
    if not plans:
        return {"plan": "", "army": {}, "entry_sides": [], "spell_timings": []}
    primary = plans[0]
    army: dict[str, int] = {}
    sides: list[str] = []
    for dep in primary.get("deployments", []):
        troop = str(dep.get("troop", ""))
        cnt = int(dep.get("count", 0))
        if troop:
            army[troop] = army.get(troop, 0) + cnt
        side = _entry_side(float(dep.get("x", 22.0)), float(dep.get("y", 22.0)))
        if side not in sides:
            sides.append(side)
    spells = [
        {
            "spell": str(sp.get("spell", "")),
            "at": float(sp.get("at", 0.0)),
            "x": float(sp.get("x", 22.0)),
            "y": float(sp.get("y", 22.0)),
        }
        for sp in primary.get("spells", [])
    ]
    spells.sort(key=lambda s: s["at"])
    return {
        "plan": str(primary.get("name", "")),
        "army": army,
        "entry_sides": sides,
        "spell_timings": spells,
    }


def _point_to_segment_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-6:
        return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return ((px - proj_x) ** 2 + (py - proj_y) ** 2) ** 0.5


def _extract_critic_findings(base: dict, plan_dict: dict, summary: dict) -> dict[str, Any]:
    """Extract troop trajectories, pathing traps, and crossed trap zones from simulation replay."""
    replay = summary.get("replay") or {}
    frames = replay.get("frames") or []

    # Reconstruct per-troop trajectories from sampled replay frames
    by_troop: dict[str, dict[str, Any]] = {}
    for frame in frames:
        for entry in frame.get("troops", []):
            if len(entry) < 4:
                continue
            tid, ttype, tx, ty = entry[0], entry[1], float(entry[2]), float(entry[3])
            rec = by_troop.setdefault(str(tid), {"id": str(tid), "troop": str(ttype), "points": []})
            pts = rec["points"]
            if not pts or abs(pts[-1][0] - tx) + abs(pts[-1][1] - ty) >= 0.4:
                pts.append([round(tx, 2), round(ty, 2)])

    # Keep up to 8 longest representative troop paths
    sorted_paths = sorted(by_troop.values(), key=lambda r: -len(r["points"]))[:8]

    # Define funnel corridor: average deployment -> Town Hall (or building centroid)
    deps = plan_dict.get("deployments") or []
    if deps:
        dep_x = sum(float(d.get("x", 22.0)) for d in deps) / len(deps)
        dep_y = sum(float(d.get("y", 22.0)) for d in deps) / len(deps)
    else:
        dep_x, dep_y = 6.0, 22.0

    bldgs = base.get("buildings") or []
    th = next((b for b in bldgs if b.get("type") == "town_hall"), None)
    if th is not None:
        sz = float(th.get("size", 4))
        core_x = float(th.get("x", 20)) + sz / 2.0
        core_y = float(th.get("y", 20)) + sz / 2.0
    elif bldgs:
        core_x = sum(float(b.get("x", 20)) + float(b.get("size", 3)) / 2.0 for b in bldgs) / len(bldgs)
        core_y = sum(float(b.get("y", 20)) + float(b.get("size", 3)) / 2.0 for b in bldgs) / len(bldgs)
    else:
        core_x, core_y = 22.0, 22.0

    # "pathing trap": points where simulated troop paths veer outside the funnel corridor
    pathing_traps: list[dict[str, Any]] = []
    for path in sorted_paths:
        pts = path["points"]
        if len(pts) < 3:
            continue
        best_pt = None
        best_dev = 0.0
        for px, py in pts[1:]:
            dev = _point_to_segment_dist(px, py, dep_x, dep_y, core_x, core_y)
            if dev > best_dev:
                best_dev = dev
                best_pt = (px, py)
        if best_pt is not None and best_dev >= 5.5:
            too_close = any(
                ((pt["x"] - best_pt[0]) ** 2 + (pt["y"] - best_pt[1]) ** 2) ** 0.5 < 4.0
                for pt in pathing_traps
            )
            if not too_close:
                pathing_traps.append({
                    "x": best_pt[0],
                    "y": best_pt[1],
                    "troop": path["troop"],
                    "deviation": round(best_dev, 2),
                    "label": "pathing trap",
                })
        if len(pathing_traps) >= 3:
            break

    # "trap zone": high-likelihood trap_candidates (or triggered traps) crossed by troop paths
    all_pts = [pt for path in sorted_paths for pt in path["points"]]
    trap_zones: list[dict[str, Any]] = []
    seen_traps: set[tuple[int, int]] = set()

    for tr in replay.get("traps", []):
        if tr.get("triggered_at") is None:
            continue
        tx, ty = float(tr["x"]), float(tr["y"])
        key = (round(tx), round(ty))
        if key not in seen_traps:
            seen_traps.add(key)
            trap_zones.append({
                "x": round(tx, 2),
                "y": round(ty, 2),
                "likelihood": 1.0,
                "trap_type": tr.get("type", "trap"),
                "label": "trap zone",
            })

    for trap_type, cand_list in (base.get("trap_candidates") or {}).items():
        for cand in cand_list:
            tx, ty = float(cand.get("x", 0)), float(cand.get("y", 0))
            w = float(cand.get("w", 0.0))
            key = (round(tx), round(ty))
            if key in seen_traps or w < 0.2:
                continue
            crossed = any(((px - tx) ** 2 + (py - ty) ** 2) ** 0.5 <= 2.5 for px, py in all_pts)
            if crossed or not trap_zones:
                seen_traps.add(key)
                trap_zones.append({
                    "x": round(tx, 2),
                    "y": round(ty, 2),
                    "likelihood": round(w, 2),
                    "trap_type": trap_type,
                    "label": "trap zone",
                })

    return {
        "plan": plan_dict.get("name", ""),
        "paths": sorted_paths,
        "pathing_traps": pathing_traps[:3],
        "trap_zones": trap_zones[:5],
    }


_STAR_LABEL_RE = re.compile(r"\b[123](?:-|\s+)stars?\b", re.IGNORECASE)
_NUM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d+(?:\.\d+)?%?(?![A-Za-z0-9_])")
_FIELD_NUM_PATTERNS: list[tuple[str, re.Pattern[str], bool]] = [
    ("p_3star", re.compile(r"\bp_3star\b\s*(?:=|is|:)?\s*([-+]?\d+(?:\.\d+)?%?)", re.IGNORECASE), True),
    ("p_2star_plus", re.compile(r"\bp_2star_plus\b\s*(?:=|is|:)?\s*([-+]?\d+(?:\.\d+)?%?)", re.IGNORECASE), True),
    ("p_town_hall", re.compile(r"\bp_town_hall\b\s*(?:=|is|:)?\s*([-+]?\d+(?:\.\d+)?%?)", re.IGNORECASE), True),
    ("avg_destruction", re.compile(r"\bavg_destruction\b\s*(?:=|is|:)?\s*([-+]?\d+(?:\.\d+)?%?)", re.IGNORECASE), False),
    ("avg_troops_alive", re.compile(r"\bavg_troops_alive\b\s*(?:=|is|:)?\s*([-+]?\d+(?:\.\d+)?)", re.IGNORECASE), False),
    ("score", re.compile(r"\bscore\b\s*(?:=|is|:)?\s*([-+]?\d+(?:\.\d+)?)", re.IGNORECASE), False),
]


def _collect_summary_numbers(obj: Any, ratio_values: set[float], all_values: set[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        all_values.add(float(obj))
        return
    if isinstance(obj, str):
        for tok in _NUM_TOKEN_RE.findall(_STAR_LABEL_RE.sub(" ", obj)):
            try:
                all_values.add(float(tok.rstrip("%")))
            except ValueError:
                pass
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("p_3star", "p_2star_plus", "p_town_hall") and isinstance(v, (int, float)) and not isinstance(v, bool):
                ratio_values.add(float(v))
            if k in ("trap_trigger_rate", "damage_share_by_defense") and isinstance(v, dict):
                for sub_v in v.values():
                    if isinstance(sub_v, (int, float)) and not isinstance(sub_v, bool):
                        ratio_values.add(float(sub_v))
            _collect_summary_numbers(v, ratio_values, all_values)
    elif isinstance(obj, list):
        for item in obj:
            _collect_summary_numbers(item, ratio_values, all_values)


def _token_matches_value(token: str, target: float, is_ratio: bool) -> bool:
    if token.endswith("%"):
        val = float(token[:-1])
        return abs((val / 100.0) - target) <= 0.005 if is_ratio else abs(val - target) <= 0.1
    val = float(token)
    return abs(val - target) <= 1e-3


def _reason_matches_summary(reason: str, summary: dict, threshold: float = THRESHOLD) -> bool:
    """Verify every number quoted in Critic's reason is consistent with summary."""
    if not reason or not reason.strip():
        return False

    # Catch invalid/housing hallucinations when summary says the plan is valid.
    if summary.get("valid", False):
        if re.search(r"(?<!not\s)(?<!no\s)\binvalid\b", reason, re.IGNORECASE):
            return False

    # Check explicit field-level numeric claims first (e.g. "p_3star = 0.0" when p_3star is 0.95).
    for field, pat, is_ratio in _FIELD_NUM_PATTERNS:
        if field not in summary:
            continue
        target = float(summary[field])
        for tok in pat.findall(reason):
            if not _token_matches_value(tok, target, is_ratio=is_ratio):
                return False

    ratio_values: set[float] = {float(threshold)}
    all_values: set[float] = {float(threshold)}
    _collect_summary_numbers(_strip_replay(summary), ratio_values, all_values)

    cleaned = _STAR_LABEL_RE.sub(" ", reason)
    for tok in _NUM_TOKEN_RE.findall(cleaned):
        if tok.endswith("%"):
            pct_val = float(tok[:-1])
            ratio_val = pct_val / 100.0
            if any(abs(ratio_val - r) <= 0.005 for r in ratio_values):
                continue
            if any(abs(pct_val - v) <= 0.1 for v in all_values):
                continue
            return False
        else:
            num_val = float(tok)
            if any(abs(num_val - v) <= 1e-3 for v in all_values):
                continue
            return False

    return True


def _build_critic_reason(summary: dict, threshold: float = THRESHOLD) -> str:
    """Build a deterministic Critic reason directly from simulator summary numbers."""
    if not summary.get("valid", False):
        errs = "; ".join(summary.get("errors", [])) or "validation failed"
        return f"Plan is invalid ({errs}); p_3star={summary.get('p_3star', 0.0)}."

    p3 = summary.get("p_3star", 0.0)
    cmp_word = "meets" if float(p3) >= threshold else "is below"
    parts = [
        f"p_3star={p3} ({cmp_word} threshold {threshold})",
        f"avg_destruction={summary.get('avg_destruction', 0.0)}%",
        f"p_town_hall={summary.get('p_town_hall', 0.0)}",
        f"avg_troops_alive={summary.get('avg_troops_alive', 0.0)}",
    ]
    dmg_shares = list((summary.get("damage_share_by_defense") or {}).items())[:2]
    if dmg_shares:
        parts.append("top damage: " + ", ".join(f"{k}={v}" for k, v in dmg_shares))
    death_tiles = summary.get("top_death_tiles") or []
    if death_tiles:
        top = death_tiles[0]
        parts.append(f"top death tile: ({top['x']}, {top['y']}) with {top['deaths']} deaths")
    return "; ".join(parts) + "."


async def chief_node(
    state: BattleState,
    config: RunnableConfig | None = None,
    event_queue: asyncio.Queue | None = None,
    started_at: float | None = None,
) -> dict:
    """Run hard rule checks on best plan and get ChiefVerdict (verdict comes from code checks)."""
    default_t0 = started_at if started_at is not None else time.monotonic()
    queue = _get_queue(config, event_queue)
    t0 = _get_t0(config, default_t0)
    events = list(state.get("events", []))
    stats = load_stats()

    best = state.get("best") or {
        "plan": state["plans"][0],
        "summary": state["summaries"][0] if state.get("summaries") else {},
    }
    best_plan = best["plan"]
    best_summary = best.get("summary", {})
    already_vetoed = any(
        e.agent == "chief" and e.kind == "verdict" and e.data.get("verdict") == "veto"
        for e in events
    )

    current_round = int(state.get("round", 0))
    await _emit(
        events, queue, t0, "chief", "thinking",
        f"Chief is running rule checks on {best_plan.get('name', 'plan')}.",
        to="all", round_num=current_round,
    )

    failed_rules: list[str] = []
    plan_errors = validate_plan(state["base"], Plan.model_validate(best_plan).to_sim(), stats)
    if plan_errors:
        failed_rules.append("invalid_plan: " + "; ".join(plan_errors))

    owned_errors = _check_owned_units(best_plan, state["player"])
    failed_rules.extend(owned_errors)

    fallback_th = state["player"].get("town_hall")
    count_violations = check_base_counts(state["base"], town_hall=fallback_th)
    for v in count_violations:
        failed_rules.append(
            f"building_count_exceeds_max: {v['type']} count {v['count']} > {v['max_count']} at TH{v['town_hall']}"
        )
    level_violations = check_base_levels(state["base"], town_hall=fallback_th)
    for v in level_violations:
        failed_rules.append(
            f"building_level_exceeds_max: {v['id']} level {v['level']} > {v['max_level']} at TH{v['town_hall']}"
        )

    p3 = float(best_summary.get("p_3star", 0.0))
    if p3 < THRESHOLD:
        failed_rules.append(f"p_3star_below_threshold: {p3:.3f} < {THRESHOLD}")

    rule_check_list = [
        {
            "rule": "Valid plan geometry & capacities",
            "passed": len(plan_errors) == 0,
            "detail": "; ".join(plan_errors) if plan_errors else "ok",
        },
        {
            "rule": "Owned troops & spells",
            "passed": len(owned_errors) == 0,
            "detail": "; ".join(owned_errors) if owned_errors else "ok",
        },
        {
            "rule": "TH building counts within max",
            "passed": len(count_violations) == 0,
            "detail": f"{len(count_violations)} violation(s)" if count_violations else "ok",
        },
        {
            "rule": "TH building levels within max",
            "passed": len(level_violations) == 0,
            "detail": f"{len(level_violations)} violation(s)" if level_violations else "ok",
        },
        {
            "rule": f"3-star odds >= {int(THRESHOLD * 100)}%",
            "passed": p3 >= THRESHOLD,
            "detail": f"{round(p3 * 100, 1)}%",
        },
    ]

    rule_checks = {
        "passed": len(failed_rules) == 0,
        "failed_rules": failed_rules,
        "threshold": THRESHOLD,
    }

    prompt_payload = {
        "candidate_plan": best_plan,
        "summary": _strip_replay(best_summary),
        "rule_checks": rule_checks,
    }
    prompt_summary = (
        f"plan={best_plan.get('name', 'plan')}, p_3star={p3}, "
        f"rule_checks_passed={rule_checks['passed']}, failed={len(failed_rules)}"
    )
    verdict, chief_debug = await _call_structured(
        "chief", ChiefVerdict, json.dumps(prompt_payload), events, queue, t0, prompt_summary=prompt_summary
    )

    # Verdict comes strictly from code rule checks; model cannot override either way.
    code_verdict = "veto" if failed_rules else "approve"
    if verdict.verdict != code_verdict or verdict.failed_rules != failed_rules:
        verdict = verdict.model_copy(
            update={
                "verdict": code_verdict,
                "failed_rules": list(failed_rules),
            }
        )

    verdict_dict = verdict.model_dump()
    final_status = "APPROVED" if verdict.verdict == "approve" else "REJECTED"
    chief_evidence = {
        "rule_checks": rule_check_list,
        "final_status": final_status,
    }
    chief_text = (
        "; ".join(verdict.failed_rules)
        if verdict.verdict == "veto"
        else (verdict.player_plan.strip() or verdict.memory_note.strip() or best_plan.get("name", ""))
    )
    await _emit(
        events, queue, t0, "chief", "verdict",
        chief_text,
        data={
            "verdict": verdict.verdict,
            "failed_rules": verdict.failed_rules,
            "already_vetoed": already_vetoed,
            "evidence": chief_evidence,
            "debug": chief_debug,
        },
        to="tactician" if (verdict.verdict == "veto" and not already_vetoed) else "all",
        round_num=current_round,
    )

    critiques = list(state.get("critiques", []))
    if verdict.verdict == "veto" and not already_vetoed:
        critiques.append({
            "plan": best_plan.get("name", "plan"),
            "verdict": "veto",
            "reason": "; ".join(verdict.failed_rules),
        })
    else:
        await _emit(
            events, queue, t0, "chief", "final",
            chief_text,
            data={
                "verdict": verdict_dict,
                "best_plan": best_plan.get("name"),
                "evidence": chief_evidence,
                "debug": chief_debug,
            },
            to="all",
            round_num=current_round,
        )

    return {"verdict": verdict_dict, "critiques": critiques, "events": events}


def build_battle_graph(
    event_queue: asyncio.Queue | None = None,
    started_at: float | None = None,
):
    """Build and compile the Battle LangGraph workflow."""
    default_t0 = started_at if started_at is not None else time.monotonic()

    async def scout_node(state: BattleState, config: RunnableConfig) -> dict:
        queue = _get_queue(config, event_queue)
        t0 = _get_t0(config, default_t0)
        events = list(state.get("events", []))
        stats = load_stats()
        fallback_th = state["player"].get("town_hall")
        intel = _compute_scout_intel(state["base"], stats, fallback_th=fallback_th)

        await _emit(
            events, queue, t0, "scout", "thinking",
            f"Scout is analyzing {len(state['base'].get('buildings', []))} buildings and {len(intel['defenses'])} defenses.",
            to="tactician", round_num=0,
        )

        prompt = (
            "Base map JSON:\n"
            f"{json.dumps(state['base'])}\n\n"
            "Computed threat & coverage intel:\n"
            f"{json.dumps(intel)}"
        )
        scout_summary = (
            f"base({len(state['base'].get('buildings', []))} buildings, TH{intel['town_hall']}), "
            f"defenses={len(intel['defenses'])}, count_violations={len(intel['count_violations'])}"
        )
        briefing, scout_debug = await _call_structured(
            "scout", ScoutBriefing, prompt, events, queue, t0, prompt_summary=scout_summary
        )
        # Always preserve low-confidence and over-limit building IDs in uncertain.
        merged_uncertain = list(dict.fromkeys([*briefing.uncertain, *intel["uncertain_buildings"]]))
        if merged_uncertain != briefing.uncertain:
            briefing = briefing.model_copy(update={"uncertain": merged_uncertain})
        briefing_dict = briefing.model_dump()

        threat_notes = "; ".join(f"{t.id}: {t.why}" for t in briefing.key_threats)
        cc_note = briefing.cc_coverage_note.strip()
        scout_text = (
            f"{threat_notes} | {cc_note}"
            if threat_notes and cc_note
            else (cc_note or threat_notes)
        )
        defense_counts: dict[str, int] = {}
        for d in intel["defenses"]:
            dtype = str(d.get("type", "unknown"))
            defense_counts[dtype] = defense_counts.get(dtype, 0) + 1
        detector = "YOLO" if str(state["base"].get("source", "")).strip().lower() == "yolo" else "Gemini fallback"
        scout_evidence = {
            "defense_counts": defense_counts,
            "total_defenses": sum(defense_counts.values()),
            "detector": detector,
        }

        await _emit(
            events, queue, t0, "scout", "proposal",
            scout_text,
            data={"briefing": briefing_dict, "evidence": scout_evidence, "debug": scout_debug},
            to="tactician", round_num=0,
        )
        return {"briefing": briefing_dict, "events": events}

    async def tactician_node(state: BattleState, config: RunnableConfig) -> dict:
        queue = _get_queue(config, event_queue)
        t0 = _get_t0(config, default_t0)
        events = list(state.get("events", []))
        player = state["player"]
        critiques = state.get("critiques", [])
        rnd = state.get("round", 0) + 1
        stats = load_stats()
        valid_deploy_points = _compute_valid_deploy_points(state["base"], stats)

        await _emit(
            events, queue, t0, "tactician", "thinking",
            f"Tactician is generating plans for round {rnd}.",
            to="critic", round_num=rnd,
        )

        prompt_payload: dict[str, Any] = {
            "base": state["base"],
            "briefing": state.get("briefing"),
            "player": player,
            "valid_deploy_points": valid_deploy_points,
            "instruction": (
                "Propose 2 to 3 DIFFERENT plans using ONLY owned troops and spells from player, "
                "staying within camp_capacity and spell_capacity. "
                "Deploy troops ONLY at coordinates from valid_deploy_points. "
                "Write response_to_critic addressing Critic by name."
            ),
        }
        if critiques:
            prompt_payload["last_critiques"] = critiques

        tac_summary = (
            f"round={rnd}, TH{player.get('town_hall', '?')}, "
            f"valid_deploy_points={len(valid_deploy_points)}, critiques={len(critiques)}"
        )
        output, tac_debug = await _call_structured(
            "tactician", TacticianOutput, json.dumps(prompt_payload), events, queue, t0, prompt_summary=tac_summary
        )
        plans = [p.model_dump() for p in output.plans]
        tactician_text = (
            output.response_to_critic.strip()
            or " | ".join(
                f"{p.name}: {p.rationale}" if p.rationale else p.name
                for p in output.plans
            )
        )

        tac_evidence = _extract_tactician_evidence(plans)
        await _emit(
            events, queue, t0, "tactician", "proposal",
            tactician_text,
            data={
                "round": rnd,
                "plans": [p["name"] for p in plans],
                "response_to_critic": output.response_to_critic,
                "evidence": tac_evidence,
                "debug": tac_debug,
            },
            to="critic", round_num=rnd,
        )
        return {"plans": plans, "events": events}

    async def critic_node(state: BattleState, config: RunnableConfig) -> dict:
        queue = _get_queue(config, event_queue)
        t0 = _get_t0(config, default_t0)
        events = list(state.get("events", []))
        base = state["base"]
        stats = load_stats()
        new_round = state.get("round", 0) + 1

        await _emit(
            events, queue, t0, "critic", "thinking",
            f"Critic is evaluating {len(state['plans'])} plans (round {new_round}).",
            to="tactician", round_num=new_round,
        )

        kept_plans: list[dict] = []
        kept_summaries: list[dict] = []
        critiques: list[dict] = []

        for plan_dict in state["plans"]:
            sim_calls = 0
            plan_obj = Plan.model_validate(plan_dict)
            sim_plan = plan_obj.to_sim()
            errors = validate_plan(base, sim_plan, stats) + _check_owned_units(plan_dict, state["player"])

            if errors:
                summary: dict[str, Any] = {
                    "plan": plan_obj.name,
                    "valid": False,
                    "errors": errors,
                    "p_3star": 0.0,
                    "score": -1.0,
                }
            else:
                await _emit(
                    events, queue, t0, "critic", "thinking",
                    f"Critic is simulating {plan_obj.name}, {SIM_RUNS} runs.",
                    to="critic", round_num=new_round,
                )
                sim_calls += 1
                summary = await asyncio.to_thread(evaluate, base, sim_plan, stats, runs=SIM_RUNS)
                sim_findings = _extract_critic_findings(base, plan_dict, summary)
                await _emit(
                    events, queue, t0, "critic", "simulation",
                    f"{plan_obj.name}: p_3star={summary['p_3star']}, avg_destruction={summary['avg_destruction']}%",
                    data={**_strip_replay(summary), "findings": sim_findings},
                    to="critic", round_num=new_round,
                )

            prompt_payload = {
                "plan": plan_dict,
                "summary": _strip_replay(summary),
                "accept_threshold": THRESHOLD,
            }
            critic_summary_prompt = (
                f"plan={plan_obj.name}, valid={summary.get('valid')}, "
                f"p_3star={summary.get('p_3star', 0.0)}, avg_destruction={summary.get('avg_destruction', 0.0)}%"
            )
            await _emit(
                events, queue, t0, "critic", "thinking",
                f"Critic is reviewing {plan_obj.name} results.",
                to="tactician", round_num=new_round,
            )
            verdict, critic_debug = await _call_structured(
                "critic", CriticVerdict, json.dumps(prompt_payload), events, queue, t0, prompt_summary=critic_summary_prompt
            )

            chosen_plan = plan_dict
            chosen_summary = summary
            tweak_errors: list[str] = []

            if verdict.tweak_plan is not None and sim_calls < MAX_SIM_CALLS_PER_PLAN:
                tweak_dict = verdict.tweak_plan.model_dump()
                tweak_sim = verdict.tweak_plan.to_sim()
                tweak_errors = validate_plan(base, tweak_sim, stats) + _check_owned_units(tweak_dict, state["player"])
                if not tweak_errors:
                    exp_num = sim_calls + 1
                    await _emit(
                        events, queue, t0, "critic", "thinking",
                        f"Critic is running experiment {exp_num}/{MAX_SIM_CALLS_PER_PLAN} for {verdict.tweak_plan.name}, {SIM_RUNS} runs.",
                        to="critic", round_num=new_round,
                    )
                    sim_calls += 1
                    tweak_summary = await asyncio.to_thread(
                        evaluate, base, tweak_sim, stats, runs=SIM_RUNS
                    )
                    tweak_findings = _extract_critic_findings(base, tweak_dict, tweak_summary)
                    before_pct = round(float(chosen_summary.get("p_3star", 0.0)) * 100)
                    after_pct = round(float(tweak_summary.get("p_3star", 0.0)) * 100)
                    await _emit(
                        events, queue, t0, "critic", "simulation",
                        f"Experiment {exp_num}/{MAX_SIM_CALLS_PER_PLAN}: {verdict.tweak_plan.name} -> 3-star {before_pct}% -> {after_pct}%",
                        data={
                            **_strip_replay(tweak_summary),
                            "findings": tweak_findings,
                            "is_experiment": True,
                            "experiment_index": exp_num,
                            "experiment_max": MAX_SIM_CALLS_PER_PLAN,
                            "before_p_3star": chosen_summary.get("p_3star", 0.0),
                            "after_p_3star": tweak_summary.get("p_3star", 0.0),
                        },
                        to="critic", round_num=new_round,
                    )
                    if _summary_rank_key(tweak_summary) > _summary_rank_key(chosen_summary):
                        chosen_plan = tweak_dict
                        chosen_summary = tweak_summary

                    orig_pct = round(float(summary.get("p_3star", 0.0)) * 100)
                    final_pct = round(float(chosen_summary.get("p_3star", 0.0)) * 100)
                    delta_pct = final_pct - orig_pct
                    await _emit(
                        events, queue, t0, "critic", "simulation",
                        f"Experiment summary for {plan_obj.name}: 3-star {orig_pct}% -> {final_pct}% ({delta_pct:+d}%)",
                        data={
                            "is_experiment_summary": True,
                            "plan": chosen_plan["name"],
                            "before_p_3star": summary.get("p_3star", 0.0),
                            "after_p_3star": chosen_summary.get("p_3star", 0.0),
                            "delta_pct": delta_pct,
                        },
                        to="critic", round_num=new_round,
                    )

            is_valid = bool(chosen_summary.get("valid", False))
            p_3star = float(chosen_summary.get("p_3star", 0.0))
            effective_verdict = "accept" if (is_valid and p_3star >= THRESHOLD) else "reject"
            validation_errors = list(chosen_summary.get("errors", []))

            candidate_msg = verdict.message_to_tactician.strip() or verdict.reason.strip()
            if not is_valid:
                critic_text = _build_critic_reason(chosen_summary, THRESHOLD)
            elif _reason_matches_summary(candidate_msg, chosen_summary, THRESHOLD):
                critic_text = candidate_msg
            elif verdict.message_to_tactician.strip() and _reason_matches_summary(verdict.reason, chosen_summary, THRESHOLD):
                critic_text = verdict.reason.strip()
            else:
                critic_text = _build_critic_reason(chosen_summary, THRESHOLD)

            kept_plans.append(chosen_plan)
            kept_summaries.append(chosen_summary)
            critique_entry: dict[str, Any] = {
                "plan": chosen_plan["name"],
                "verdict": effective_verdict,
                "reason": critic_text,
                "message_to_tactician": critic_text,
                "errors": validation_errors,
                "p_3star": chosen_summary.get("p_3star", 0.0),
                "score": chosen_summary.get("score", -1.0),
                "tweaked": chosen_plan is not plan_dict,
                "round": new_round,
            }
            if tweak_errors:
                critique_entry["tweak_errors"] = tweak_errors
            critiques.append(critique_entry)

            chosen_findings = _extract_critic_findings(base, chosen_plan, chosen_summary)
            avg_dest = float(chosen_summary.get("avg_destruction", 0.0))
            critic_evidence = {
                "plan": chosen_plan["name"],
                "avg_destruction": avg_dest,
                "p_3star": chosen_summary.get("p_3star", 0.0),
                "pathing_traps": len(chosen_findings.get("pathing_traps", [])),
                "trap_zones_crossed": len(chosen_findings.get("trap_zones", [])),
                "verdict": effective_verdict,
            }

            await _emit(
                events, queue, t0, "critic", "verdict",
                critic_text,
                data={
                    "plan": chosen_plan["name"],
                    "verdict": effective_verdict,
                    "errors": validation_errors,
                    "p_3star": chosen_summary.get("p_3star", 0.0),
                    "avg_destruction": avg_dest,
                    "score": chosen_summary.get("score", -1.0),
                    "findings": chosen_findings,
                    "evidence": critic_evidence,
                    "debug": critic_debug,
                },
                to="chief" if effective_verdict == "accept" else "tactician",
                round_num=new_round,
            )

        best_idx = max(range(len(kept_plans)), key=lambda i: _summary_rank_key(kept_summaries[i]))
        best = {"plan": kept_plans[best_idx], "summary": kept_summaries[best_idx]}
        best_findings = _extract_critic_findings(base, kept_plans[best_idx], kept_summaries[best_idx])

        return {
            "plans": kept_plans,
            "summaries": kept_summaries,
            "critiques": critiques,
            "best": best,
            "critic_findings": best_findings,
            "round": new_round,
            "events": events,
        }

    async def _chief_node(state: BattleState, config: RunnableConfig) -> dict:
        return await chief_node(state, config=config, event_queue=event_queue, started_at=default_t0)

    def route_after_critic(state: BattleState) -> str:
        if any(c.get("verdict") == "accept" for c in state.get("critiques", [])):
            return "chief"
        if state.get("round", 0) < MAX_CRITIC_ROUNDS:
            return "tactician"
        return "chief"

    def route_after_chief(state: BattleState) -> str:
        verdict = state.get("verdict") or {}
        if verdict.get("verdict") != "veto":
            return END
        veto_count = sum(
            1 for e in state.get("events", [])
            if e.agent == "chief" and e.kind == "verdict" and e.data.get("verdict") == "veto"
        )
        return "tactician" if veto_count == 1 else END

    builder = StateGraph(BattleState)
    builder.add_node("scout", scout_node)
    builder.add_node("tactician", tactician_node)
    builder.add_node("critic", critic_node)
    builder.add_node("chief", _chief_node)

    builder.add_edge(START, "scout")
    builder.add_edge("scout", "tactician")
    builder.add_edge("tactician", "critic")
    builder.add_conditional_edges("critic", route_after_critic, {"chief": "chief", "tactician": "tactician"})
    builder.add_conditional_edges("chief", route_after_chief, {"tactician": "tactician", END: END})

    return builder.compile()


async def run_battle(
    base: dict,
    player: dict | None = None,
    player_tag: str = "#DEMO0001",
    event_queue: asyncio.Queue | None = None,
) -> BattleState:
    """Run the full battle-planning graph and return the final BattleState."""
    if player is None:
        player = get_player(player_tag)

    initial_state: BattleState = {
        "base": base,
        "player": player,
        "briefing": None,
        "plans": [],
        "summaries": [],
        "critiques": [],
        "best": None,
        "verdict": None,
        "critic_findings": None,
        "round": 0,
        "events": [],
    }
    graph = build_battle_graph(event_queue=event_queue, started_at=time.monotonic())
    return await graph.ainvoke(initial_state)
