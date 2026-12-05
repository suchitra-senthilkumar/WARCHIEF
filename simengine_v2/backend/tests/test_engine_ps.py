"""Tests for the problem-statement mechanics: Inferno ramp, Scattershot, Clan Castle,
shots/attacks in frames, pathing traps and trap-zone crossings."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from simengine import evaluate, load_json, load_stats, simulate, validate_plan  # noqa: E402

STATS = load_stats()
BASE = load_json(ROOT / "examples" / "base_ps.json")
PLAN = load_json(ROOT / "examples" / "plan_ps.json")


def _one(btype, troop="giant", count=1, extra=None):
    base = {"buildings": [{"id": "th", "type": "town_hall", "x": 30, "y": 30},
                          {"id": "d", "type": btype, "x": 20, "y": 20}], "walls": []}
    if extra:
        base["buildings"].append(extra)
    return base, {"deployments": [{"troop": troop, "count": count, "x": 12, "y": 21}], "spells": []}


def test_ps_base_and_plan_are_valid():
    assert validate_plan(BASE, PLAN, STATS) == []
    types = {b["type"] for b in BASE["buildings"]}
    assert {"inferno_tower", "scattershot", "air_defense", "clan_castle"} <= types


def test_inferno_damage_ramps_on_one_target():
    base, plan = _one("inferno_tower")
    r = simulate(base, plan, STATS, seed=0)
    st = STATS["buildings"]["inferno_tower"]
    assert st["dps_max"] > st["dps"]
    assert r["damage_by_defense"]["d"] > st["dps"] * 6   # more than flat dps over the ramp time


def test_scattershot_has_minimum_range_and_hits_air():
    st = STATS["buildings"]["scattershot"]
    assert st["min_range"] > 0 and st["hits"] == "both" and st["splash"] > 0
    base, plan = _one("scattershot", troop="balloon", count=3)
    r = simulate(base, plan, STATS, seed=0)
    assert r["damage_by_defense"]["d"] > 0


def test_clan_castle_spawns_defenders_that_fight():
    cc = {"id": "cc", "type": "clan_castle", "x": 16, "y": 20}
    base, plan = _one("cannon", troop="barbarian", count=6, extra=cc)
    r = simulate(base, plan, STATS, seed=0, record=True)
    spawn = [e for e in r["events"] if e["type"] == "cc_spawn"]
    assert spawn and r["cc_troops"] == STATS["buildings"]["clan_castle"]["spawn"]["count"]
    assert any(f["defenders"] for f in r["frames"])
    assert any(e["type"] == "troop_down" and e["side"] == "defender" for e in r["events"]) or \
        any(e["type"] == "troop_down" and e["side"] == "attacker" for e in r["events"])


def test_defending_units_cannot_be_deployed():
    bad = {"deployments": [{"troop": "cc_troop", "count": 1, "x": 3, "y": 21}], "spells": []}
    assert any("defending unit" in e for e in validate_plan(BASE, bad, STATS))


def test_frames_record_shots_attacks_and_paths():
    r = simulate(BASE, PLAN, STATS, seed=1, record=True)
    assert any(f["shots"] for f in r["frames"])
    assert any(f["attacks"] for f in r["frames"])
    assert r["paths"] and all(len(p) >= 1 for p in r["paths"].values())


def test_evaluate_reports_pathing_traps_and_trap_zones():
    s = evaluate(BASE, load_json(ROOT / "examples" / "plan_ps_b.json"), STATS, runs=10)
    assert s["pathing_traps"] is not None
    assert 0 <= s["pathing_traps"]["share_troops_leaving_funnel"] <= 1
    assert isinstance(s["trap_zone_crossings"], list)
    no_funnel = dict(PLAN)
    no_funnel.pop("funnel")
    assert evaluate(BASE, no_funnel, STATS, runs=3, with_replay=False)["pathing_traps"] is None


def test_better_plan_scores_higher():
    a = evaluate(BASE, PLAN, STATS, runs=30, with_replay=False)
    b = evaluate(BASE, load_json(ROOT / "examples" / "plan_ps_b.json"), STATS, runs=30, with_replay=False)
    assert b["avg_destruction"] > a["avg_destruction"]
