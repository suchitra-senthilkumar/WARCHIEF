"""OR-Tools CP-SAT upgrade scheduler for War Chief village planning."""
from __future__ import annotations

import math
from typing import Any

from ortools.sat.python import cp_model

DEFAULT_INCOME_PER_HOUR = {
    "gold": 150_000,
    "elixir": 150_000,
    "dark_elixir": 2_500,
}

DEFAULT_CATALOGUE: dict[str, dict[str, Any]] = {
    "archer_queen": {
        "kind": "hero",
        "is_key_hero": True,
        "duration_hours": 168,  # 7 days
        "cost": 180_000,
        "resource": "dark_elixir",
    },
    "barbarian_king": {
        "kind": "hero",
        "is_key_hero": True,
        "duration_hours": 168,
        "cost": 180_000,
        "resource": "dark_elixir",
    },
    "grand_warden": {
        "kind": "hero",
        "is_key_hero": True,
        "duration_hours": 144,
        "cost": 8_500_000,
        "resource": "elixir",
    },
    "royal_champion": {
        "kind": "hero",
        "is_key_hero": True,
        "duration_hours": 144,
        "cost": 170_000,
        "resource": "dark_elixir",
    },
    "inferno_tower": {
        "kind": "building",
        "duration_hours": 60,
        "cost": 6_000_000,
        "resource": "gold",
    },
    "scattershot": {
        "kind": "building",
        "duration_hours": 72,
        "cost": 9_000_000,
        "resource": "gold",
    },
    "x_bow": {
        "kind": "building",
        "duration_hours": 48,
        "cost": 5_000_000,
        "resource": "gold",
    },
    "eagle_artillery": {
        "kind": "building",
        "duration_hours": 96,
        "cost": 11_000_000,
        "resource": "gold",
    },
    "air_defense": {
        "kind": "building",
        "duration_hours": 48,
        "cost": 4_500_000,
        "resource": "gold",
    },
    "hog_rider": {
        "kind": "lab",
        "duration_hours": 72,
        "cost": 120_000,
        "resource": "dark_elixir",
    },
    "balloon": {
        "kind": "lab",
        "duration_hours": 60,
        "cost": 7_000_000,
        "resource": "elixir",
    },
    "giant": {
        "kind": "lab",
        "duration_hours": 48,
        "cost": 4_800_000,
        "resource": "elixir",
    },
    "barbarian": {
        "kind": "lab",
        "duration_hours": 36,
        "cost": 3_600_000,
        "resource": "elixir",
    },
    "heal": {
        "kind": "lab",
        "duration_hours": 48,
        "cost": 5_000_000,
        "resource": "elixir",
    },
    "rage": {
        "kind": "lab",
        "duration_hours": 48,
        "cost": 5_200_000,
        "resource": "elixir",
    },
    "freeze": {
        "kind": "lab",
        "duration_hours": 48,
        "cost": 4_500_000,
        "resource": "elixir",
    },
}


def build_catalogue(village_state: dict | None = None, overrides: dict | None = None) -> dict[str, dict[str, Any]]:
    """Merge default upgrade catalogue with village_state and caller overrides."""
    cat = {k: dict(v) for k, v in DEFAULT_CATALOGUE.items()}
    if village_state and isinstance(village_state.get("catalogue"), dict):
        for k, v in village_state["catalogue"].items():
            cat[k] = {**cat.get(k, {}), **v}
    if overrides:
        for k, v in overrides.items():
            cat[k] = {**cat.get(k, {}), **v}
    return cat


def _is_key_hero(name: str, spec: dict, priority_entry: dict) -> bool:
    return bool(
        spec.get("is_key_hero")
        or spec.get("kind") == "hero"
        or priority_entry.get("hero_war_conflict")
    )


def solve_schedule(
    village_state: dict,
    priorities: list[dict],
    catalogue: dict[str, dict[str, Any]] | None = None,
    horizon_hours: int | None = None,
) -> dict[str, Any]:
    """Schedule upgrades with OR-Tools CP-SAT respecting builders, lab, wars, and resources."""
    cat = build_catalogue(village_state, catalogue)
    builders = village_state.get("builders") or [{"id": 1, "busy_until_hours": 0}]
    lab_busy_until = int(math.ceil(village_state.get("laboratory_busy_until_hours", 0)))
    resources = village_state.get("resources", {})
    income = {
        **DEFAULT_INCOME_PER_HOUR,
        **(village_state.get("income_per_hour") or {}),
    }
    war_windows = village_state.get("war_windows", [])

    # Normalize priority list and ensure wish-list items known in catalogue are included.
    tasks: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in priorities:
        name = p["upgrade"]
        if name in seen or name not in cat:
            continue
        seen.add(name)
        spec = cat[name]
        tasks.append({
            "upgrade": name,
            "kind": spec.get("kind", "building"),
            "is_key_hero": _is_key_hero(name, spec, p),
            "duration_hours": int(spec["duration_hours"]),
            "cost": int(spec.get("cost", 0)),
            "resource": spec.get("resource", "gold"),
            "weight": int(p.get("weight", 5)),
        })

    for wish in village_state.get("wish_list", []):
        if wish not in seen and wish in cat:
            seen.add(wish)
            spec = cat[wish]
            tasks.append({
                "upgrade": wish,
                "kind": spec.get("kind", "building"),
                "is_key_hero": _is_key_hero(wish, spec, {}),
                "duration_hours": int(spec["duration_hours"]),
                "cost": int(spec.get("cost", 0)),
                "resource": spec.get("resource", "gold"),
                "weight": 5,
            })

    if not tasks:
        return {
            "status": "OPTIMAL",
            "makespan_hours": 0,
            "idle_builder_hours": 0,
            "total_idle_to_makespan_hours": 0,
            "scheduled": [],
        }

    # Compute a safe horizon covering busy times, war windows, durations, and resource accrual.
    max_busy = max([int(math.ceil(b.get("busy_until_hours", 0))) for b in builders] + [lab_busy_until])
    total_dur = sum(t["duration_hours"] for t in tasks)
    max_war_end = max((int(math.ceil(w["end_hours"])) for w in war_windows), default=0)
    res_wait = 0
    for res_name in {t["resource"] for t in tasks}:
        total_cost = sum(t["cost"] for t in tasks if t["resource"] == res_name)
        deficit = max(0, total_cost - int(resources.get(res_name, 0)))
        rate = max(1, int(income.get(res_name, 1)))
        res_wait = max(res_wait, int(math.ceil(deficit / rate)))
    H = horizon_hours or (max_busy + max_war_end + total_dur + res_wait + 48)

    model = cp_model.CpModel()
    starts: list[cp_model.IntVar] = []
    ends: list[cp_model.IntVar] = []

    for idx, t in enumerate(tasks):
        dur = t["duration_hours"]
        s = model.NewIntVar(0, H - dur, f"start_{idx}_{t['upgrade']}")
        e = model.NewIntVar(dur, H, f"end_{idx}_{t['upgrade']}")
        model.Add(e == s + dur)
        starts.append(s)
        ends.append(e)

    # 1. Builder capacity (individual builders with initial busy_until_hours)
    builder_task_indices = [i for i, t in enumerate(tasks) if t["kind"] != "lab"]
    assigned: dict[tuple[int, int], cp_model.BoolVar] = {}
    builder_end_vars: list[cp_model.IntVar] = []
    builder_work_vars: list[cp_model.IntVar] = []
    builder_idle_vars: list[cp_model.IntVar] = []

    for b_idx, b in enumerate(builders):
        b_free = int(math.ceil(b.get("busy_until_hours", 0)))
        intervals = []
        if b_free > 0:
            intervals.append(model.NewFixedSizeIntervalVar(0, b_free, f"b_init_{b_idx}"))

        end_candidates = [model.NewConstant(b_free)]
        work_terms = []
        for i in builder_task_indices:
            dur = tasks[i]["duration_hours"]
            x = model.NewBoolVar(f"assign_{i}_b{b_idx}")
            assigned[(i, b_idx)] = x
            opt_iv = model.NewOptionalIntervalVar(starts[i], dur, ends[i], x, f"iv_{i}_b{b_idx}")
            intervals.append(opt_iv)
            model.Add(starts[i] >= b_free).OnlyEnforceIf(x)

            task_end_on_b = model.NewIntVar(b_free, H, f"end_{i}_on_b{b_idx}")
            model.Add(task_end_on_b == ends[i]).OnlyEnforceIf(x)
            model.Add(task_end_on_b == b_free).OnlyEnforceIf(x.Not())
            end_candidates.append(task_end_on_b)
            work_terms.append(dur * x)

        model.AddNoOverlap(intervals)
        b_end = model.NewIntVar(b_free, H, f"builder_end_{b_idx}")
        model.AddMaxEquality(b_end, end_candidates)
        b_work = model.NewIntVar(0, H, f"builder_work_{b_idx}")
        model.Add(b_work == sum(work_terms))
        b_idle = model.NewIntVar(0, H, f"builder_idle_{b_idx}")
        model.Add(b_idle == b_end - b_free - b_work)

        builder_end_vars.append(b_end)
        builder_work_vars.append(b_work)
        builder_idle_vars.append(b_idle)

    for i in builder_task_indices:
        model.Add(sum(assigned[(i, b_idx)] for b_idx in range(len(builders))) == 1)

    # 2. Laboratory capacity 1
    lab_task_indices = [i for i, t in enumerate(tasks) if t["kind"] == "lab"]
    if lab_task_indices:
        lab_intervals = []
        if lab_busy_until > 0:
            lab_intervals.append(model.NewFixedSizeIntervalVar(0, lab_busy_until, "lab_init"))
        for i in lab_task_indices:
            model.Add(starts[i] >= lab_busy_until)
            lab_intervals.append(
                model.NewIntervalVar(starts[i], tasks[i]["duration_hours"], ends[i], f"lab_iv_{i}")
            )
        model.AddNoOverlap(lab_intervals)

    # 3. Key-hero upgrades may not overlap war_windows
    for i, t in enumerate(tasks):
        if not t["is_key_hero"]:
            continue
        for wi, w in enumerate(war_windows):
            ws = int(math.floor(w["start_hours"]))
            we = int(math.ceil(w["end_hours"]))
            before_war = model.NewBoolVar(f"hero_{i}_before_war_{wi}")
            model.Add(ends[i] <= ws).OnlyEnforceIf(before_war)
            model.Add(starts[i] >= we).OnlyEnforceIf(before_war.Not())

    # 4. Resource availability: start only when cumulative resources allow
    by_resource: dict[str, list[int]] = {}
    for i, t in enumerate(tasks):
        if t["cost"] > 0:
            by_resource.setdefault(t["resource"], []).append(i)

    for res_name, idxs in by_resource.items():
        init_amt = int(resources.get(res_name, 0))
        rate = int(income.get(res_name, 0))
        before_vars: dict[tuple[int, int], cp_model.BoolVar] = {}
        for pos_a in range(len(idxs)):
            for pos_b in range(pos_a + 1, len(idxs)):
                ia, ib = idxs[pos_a], idxs[pos_b]
                b_ab = model.NewBoolVar(f"res_{res_name}_{ia}_before_{ib}")
                model.Add(starts[ia] <= starts[ib]).OnlyEnforceIf(b_ab)
                model.Add(starts[ib] <= starts[ia]).OnlyEnforceIf(b_ab.Not())
                before_vars[(ia, ib)] = b_ab

        for i in idxs:
            prior_cost_terms = []
            for j in idxs:
                if j == i:
                    continue
                if j < i:
                    prior_cost_terms.append(tasks[j]["cost"] * before_vars[(j, i)])
                else:
                    prior_cost_terms.append(tasks[j]["cost"] * (1 - before_vars[(i, j)]))
            model.Add(init_amt + rate * starts[i] >= tasks[i]["cost"] + sum(prior_cost_terms))

    # 5. Objective: minimize total idle builder hours (makespan * B - work),
    #    then within-schedule builder gaps, then weighted start times.
    makespan = model.NewIntVar(0, H, "makespan")
    model.AddMaxEquality(makespan, ends)
    total_idle = sum(builder_idle_vars)
    weighted_starts = sum((10 + t["weight"]) * starts[i] for i, t in enumerate(tasks))
    model.Minimize(1000 * len(builders) * makespan + 100 * total_idle + weighted_starts)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 10.0
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"CP-SAT solver failed with status {solver.StatusName(status)}")

    scheduled = []
    for i, t in enumerate(tasks):
        s_val = int(solver.Value(starts[i]))
        e_val = int(solver.Value(ends[i]))
        if t["kind"] == "lab":
            worker = "laboratory"
            builder_id = None
        else:
            b_idx = next(
                b for b in range(len(builders)) if solver.Value(assigned[(i, b)]) == 1
            )
            builder_id = builders[b_idx]["id"]
            worker = f"builder_{builder_id}"

        scheduled.append({
            "upgrade": t["upgrade"],
            "kind": t["kind"],
            "is_key_hero": t["is_key_hero"],
            "worker": worker,
            "builder_id": builder_id,
            "start_hours": s_val,
            "end_hours": e_val,
            "duration_hours": t["duration_hours"],
            "cost": t["cost"],
            "resource": t["resource"],
            "weight": t["weight"],
        })

    scheduled.sort(key=lambda item: (item["start_hours"], item["end_hours"], item["upgrade"]))
    makespan_val = int(solver.Value(makespan))
    idle_val = sum(int(solver.Value(v)) for v in builder_idle_vars)
    total_builder_work = sum(tasks[i]["duration_hours"] for i in builder_task_indices)
    total_idle_to_makespan = sum(
        max(0, makespan_val - int(math.ceil(b.get("busy_until_hours", 0))))
        for b in builders
    ) - total_builder_work

    return {
        "status": solver.StatusName(status),
        "makespan_hours": makespan_val,
        "idle_builder_hours": idle_val,
        "total_idle_to_makespan_hours": max(0, total_idle_to_makespan),
        "scheduled": scheduled,
    }
