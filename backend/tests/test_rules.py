"""Tests for third_party/base_validator rulesets, services/rules.py, and Scout/Chief integration."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

from agents.schemas import ChiefVerdict, CriticVerdict, Plan, ScoutBriefing, TacticianOutput, Threat  # noqa: E402
from graphs import battle_graph, village_graph  # noqa: E402
from services import rules  # noqa: E402
from simengine import load_json, load_stats  # noqa: E402


class FakeStructuredModel:
    def __init__(self, handler):
        self.handler = handler

    async def ainvoke(self, messages):
        return self.handler(messages)


class FakeChatModel:
    def __init__(self, handler):
        self.handler = handler

    def with_structured_output(self, schema):
        return FakeStructuredModel(self.handler)


def test_third_party_base_validator_has_rules_and_license_without_art():
    tp = REPO_ROOT / "third_party" / "base_validator"
    assert (tp / "LICENSE").exists()
    assert "MIT License" in (tp / "LICENSE").read_text(encoding="utf-8")
    assert (tp / "rulesets" / "current.json").exists()
    assert not any(tp.rglob("*manifest*.json"))
    assert not any(p.is_dir() and p.name == "art" for p in tp.rglob("*"))

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "clash-of-clans-base-validator" in readme
    assert "MIT" in readme


def test_rules_max_count_and_max_level_and_stats_mapping():
    assert rules.max_count(16, "town_hall") == 1
    assert rules.max_count(16, "cannon") == 7
    assert rules.max_count(16, "walls") == 325
    assert rules.max_count(10, "scattershot") == 0
    assert rules.max_level(16, "town_hall") == 16
    assert rules.max_level(16, "Wizard Tower") == rules.max_level(16, "wizard_tower")
    assert (rules.max_level(16, "wizard_tower") or 0) > 0

    stats = load_stats()
    for btype in stats["buildings"]:
        assert rules.max_count(16, btype) is not None
        assert rules.max_level(16, btype) is not None
    for ttype in stats["traps"]:
        assert rules.max_count(16, ttype) is not None
        assert rules.max_level(16, ttype) is not None


def test_scout_flags_over_limit_buildings_as_uncertain(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    monkeypatch.setattr(battle_graph, "SIM_RUNS", 20)
    base = load_json(ROOT / "examples" / "base.json")
    # Add a second town_hall (exceeds max_count=1 at TH16)
    over_base = {
        **base,
        "town_hall": 16,
        "buildings": [
            *base["buildings"],
            {"id": "town_hall_dup", "type": "town_hall", "x": 35, "y": 35, "confidence": 0.99},
        ],
    }
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    scout_prompts: list[str] = []

    def scout_handler(messages):
        scout_prompts.append(messages[1].content)
        # Intentionally omit over-limit IDs from model's uncertain list; code must still add them.
        return ScoutBriefing(
            key_threats=[Threat(id="wizard_tower", why="Splash")],
            air_threats=["air_defense"],
            ground_threats=["wizard_tower"],
            trap_zones=[],
            uncertain=[],
        )

    handlers = {
        "scout": scout_handler,
        "tactician": lambda m: TacticianOutput(plans=[plan_b]),
        "critic": lambda m: CriticVerdict(verdict="accept", reason="Good", tweak_plan=None),
        "chief": lambda m: ChiefVerdict(verdict="approve", failed_rules=[], player_plan="Go"),
    }
    monkeypatch.setattr(battle_graph, "get_model", lambda a, temperature=0.2: FakeChatModel(handlers[a]))

    state = asyncio.run(battle_graph.run_battle(base=over_base))
    assert '"count_violations"' in scout_prompts[0]
    assert "town_hall" in state["briefing"]["uncertain"]
    assert "town_hall_dup" in state["briefing"]["uncertain"]
    # Chief also vetoes because the base violates TH16 max_count=1 for town_hall.
    assert state["verdict"]["verdict"] == "veto"
    assert any("building_count_exceeds_max" in r for r in state["verdict"]["failed_rules"])


def test_chief_vetoes_over_limit_building_level_and_village_th_rules(monkeypatch):
    base = load_json(ROOT / "examples" / "base.json")
    over_lvl_base = {
        **base,
        "town_hall": 16,
        "buildings": [
            {**base["buildings"][0], "level": 99},
            *base["buildings"][1:],
        ],
    }
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json")).model_dump()
    player = {"tag": "#TEST", "town_hall": 16, "troops": {"hog_rider": 13}, "spells": {"heal": 10, "freeze": 7}}

    monkeypatch.setattr(
        battle_graph,
        "get_model",
        lambda a, temperature=0.2: FakeChatModel(
            lambda m: ChiefVerdict(verdict="approve", failed_rules=[], player_plan="Approved")
        ),
    )

    state: battle_graph.BattleState = {
        "base": over_lvl_base,
        "player": player,
        "briefing": None,
        "plans": [plan_b],
        "summaries": [{"plan": plan_b["name"], "valid": True, "p_3star": 0.9, "score": 0.9}],
        "critiques": [],
        "best": {"plan": plan_b, "summary": {"plan": plan_b["name"], "valid": True, "p_3star": 0.9, "score": 0.9}},
        "verdict": None,
        "round": 1,
        "events": [],
    }
    out = asyncio.run(battle_graph.chief_node(state))
    assert out["verdict"]["verdict"] == "veto"
    assert any("building_level_exceeds_max" in r for r in out["verdict"]["failed_rules"])

    # Village rule check catches scattershot at TH10 (max_count=0)
    vs_th10 = {
        "town_hall": 10,
        "builders": [{"id": 1, "busy_until_hours": 0}],
        "laboratory_busy_until_hours": 0,
        "resources": {"gold": 10_000_000},
        "war_windows": [],
    }
    bad_schedule = {
        "status": "OPTIMAL",
        "scheduled": [
            {
                "upgrade": "scattershot",
                "kind": "building",
                "worker": "builder_1",
                "builder_id": 1,
                "start_hours": 0,
                "end_hours": 72,
                "cost": 9_000_000,
                "resource": "gold",
            }
        ],
    }
    errs = village_graph.validate_village_schedule(vs_th10, bad_schedule)
    assert any("scattershot" in e and "TH10" in e for e in errs)
