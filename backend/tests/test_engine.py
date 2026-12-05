"""Run with:  python -m pytest tests   (or: python tests/test_engine.py)"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from simengine import evaluate, load_json, load_stats, simulate, validate_plan  # noqa: E402

STATS = load_stats()
BASE = load_json(ROOT / "examples" / "base.json")


def tiny_base(**extra):
    b = {"buildings": [{"id": "th", "type": "town_hall", "x": 20, "y": 20},
                       {"id": "cannon", "type": "cannon", "x": 26, "y": 21}],
         "walls": []}
    b.update(extra)
    return b


def plan(troop, count, x=5, y=21, spells=None):
    return {"name": "t", "deployments": [{"troop": troop, "count": count, "x": x, "y": y}],
            "spells": spells or []}


def test_deterministic():
    p = load_json(ROOT / "examples" / "plan_b.json")
    a = simulate(BASE, p, STATS, seed=7)
    b = simulate(BASE, p, STATS, seed=7)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_result_is_json_serialisable():
    r = simulate(BASE, load_json(ROOT / "examples" / "plan_a.json"), STATS, seed=1, record=True)
    json.dumps(r)
    assert r["frames"] and r["frames"][0]["t"] == 0.0


def test_full_destruction_gives_three_stars():
    r = simulate(tiny_base(), plan("giant", 6), STATS, seed=0)
    assert r["destruction"] == 100.0 and r["stars"] == 3


def test_hogs_target_defenses_first():
    r = simulate(tiny_base(), plan("hog_rider", 4), STATS, seed=0)
    first = [e for e in r["events"] if e["type"] == "destroyed"][0]
    assert first["building"] == "cannon"


def test_ground_troops_break_walls_but_hogs_jump():
    ring = [[i, j] for i in range(18, 25) for j in (18, 24)] + \
           [[i, j] for j in range(19, 24) for i in (18, 24)]
    base = {"buildings": [{"id": "th", "type": "town_hall", "x": 20, "y": 20}], "walls": ring}
    g = simulate(base, plan("giant", 4), STATS, seed=0)
    h = simulate(base, {"deployments": [{"troop": "hog_rider", "count": 4, "x": 5, "y": 21}],
                        "spells": []}, STATS, seed=0)
    assert any(e["type"] == "wall_down" for e in g["events"])
    assert not any(e["type"] == "wall_down" for e in h["events"])


def test_freeze_reduces_damage_taken():
    base = tiny_base()
    no = simulate(base, plan("barbarian", 10), STATS, seed=0)
    fz = simulate(base, plan("barbarian", 10, spells=[
        {"spell": "freeze", "x": 27.5, "y": 22.5, "at": 0, "duration": 30}]), STATS, seed=0)
    assert fz["damage_by_defense"]["cannon"] < no["damage_by_defense"]["cannon"]


def test_known_trap_triggers():
    base = tiny_base(known_traps=[{"type": "giant_bomb", "x": 15, "y": 21}])
    r = simulate(base, plan("barbarian", 5), STATS, seed=0)
    assert r["traps"][0]["triggered_at"] is not None


def test_validation_catches_bad_plans():
    bad = {"deployments": [{"troop": "dragon_x", "count": 1, "x": 5, "y": 5},
                           {"troop": "giant", "count": 1, "x": 21, "y": 21}],
           "spells": [{"spell": "heal", "x": 99, "y": 1, "at": 0}]}
    errs = validate_plan(BASE, bad, STATS)
    assert any("unknown troop" in e for e in errs)
    assert any("no-deploy" in e for e in errs)
    assert any("off the grid" in e for e in errs)
    over = plan("giant", 40)
    assert any("housing" in e for e in validate_plan(BASE, over, STATS))


def test_evaluate_summary_fields():
    s = evaluate(BASE, load_json(ROOT / "examples" / "plan_b.json"), STATS, runs=20)
    for k in ("p_3star", "avg_destruction", "damage_share_by_defense",
              "top_death_tiles", "score", "replay"):
        assert k in s
    assert 0 <= s["p_3star"] <= 1


def test_invalid_plan_not_simulated():
    s = evaluate(BASE, plan("giant", 1, x=21, y=21), STATS, runs=5)
    assert s["valid"] is False and s["errors"]


def test_v2_replay_frames_shots_attacks_paths_and_defenders():
    base = {
        "buildings": [
            {"id": "th", "type": "town_hall", "x": 20, "y": 20},
            {"id": "cc", "type": "clan_castle", "x": 16, "y": 20},
            {"id": "inf_1", "type": "inferno_tower", "x": 14, "y": 20},
            {"id": "scat_1", "type": "scattershot", "x": 14, "y": 23},
            {"id": "can_1", "type": "cannon", "x": 12, "y": 21},
        ],
        "walls": [],
        "known_traps": [{"type": "giant_bomb", "x": 11, "y": 21}],
    }
    res = simulate(base, plan("hog_rider", 8, x=6, y=21), STATS, seed=0, record=True)
    frames = res["frames"]
    assert len(frames) >= 4
    assert frames[0]["t"] == 0.0
    assert frames[1]["t"] == 0.25
    assert frames[2]["t"] == 0.5

    all_shots = [pair for f in frames for pair in f.get("shots", [])]
    all_attacks = [pair for f in frames for pair in f.get("attacks", [])]
    all_defenders = [d for f in frames for d in f.get("defenders", [])]

    assert any(len(p) == 2 for p in all_shots), "Expected defense shots pairs"
    assert any(len(p) == 2 for p in all_attacks), "Expected troop/defender attack pairs"
    assert len(all_defenders) > 0, "Expected Clan Castle defenders to spawn and move"
    assert "paths" in res and any(len(pts) >= 2 for pts in res["paths"].values())
    assert any(f.get("paths") for f in frames)
    assert any(e["type"] == "trap" for e in res["events"])
    assert any(e["type"] == "cc_trigger" for e in res["events"])


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except AssertionError as e:
                fails += 1
                print("FAIL", name, e)
    sys.exit(1 if fails else 0)
