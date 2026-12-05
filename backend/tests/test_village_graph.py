"""Tests for OR-Tools CP-SAT solver, village_graph.py, and run_village.py (models mocked)."""
import asyncio
import json
import sys
from pathlib import Path

from langchain_core.messages import SystemMessage

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

import run_village as run_village_cli  # noqa: E402
from agents.config import skill  # noqa: E402
from agents.schemas import ChiefVerdict, EconomyOutput, Event, UpgradePriority  # noqa: E402
from graphs import village_graph  # noqa: E402
from services.solver import solve_schedule  # noqa: E402


class FakeStructuredModel:
    def __init__(self, agent_name: str, handler, calls: list):
        self.agent_name = agent_name
        self.handler = handler
        self.calls = calls

    async def ainvoke(self, messages):
        self.calls.append((self.agent_name, messages))
        return self.handler(messages, len(self.calls))


class FakeChatModel:
    def __init__(self, agent_name: str, handler, calls: list):
        self.agent_name = agent_name
        self.handler = handler
        self.calls = calls

    def with_structured_output(self, schema):
        return FakeStructuredModel(self.agent_name, self.handler, self.calls)


def _install_mock_models(monkeypatch, handlers: dict, calls: list):
    def fake_get_model(agent: str, temperature: float = 0.2):
        return FakeChatModel(agent, handlers[agent], calls)

    monkeypatch.setattr(village_graph, "get_model", fake_get_model)


def test_demo_village_state_file():
    vs = json.loads((REPO_ROOT / "data" / "demo" / "village_state.json").read_text(encoding="utf-8"))
    assert vs["town_hall"] == 16
    assert len(vs["builders"]) == 2
    assert sorted(b["busy_until_hours"] for b in vs["builders"]) == [0, 3]
    assert vs["laboratory_busy_until_hours"] == 0
    assert vs["war_windows"] == [{"start_hours": 48, "end_hours": 72}]
    assert set(vs["wish_list"]) == {"archer_queen", "inferno_tower", "scattershot", "x_bow", "heal"}


def test_solver_demo_village_schedules_archer_queen_after_war():
    vs = json.loads((REPO_ROOT / "data" / "demo" / "village_state.json").read_text(encoding="utf-8"))
    priorities = [
        {"upgrade": "archer_queen", "weight": 10, "hero_war_conflict": True},
        {"upgrade": "inferno_tower", "weight": 9, "hero_war_conflict": False},
        {"upgrade": "scattershot", "weight": 8, "hero_war_conflict": False},
        {"upgrade": "x_bow", "weight": 7, "hero_war_conflict": False},
        {"upgrade": "heal", "weight": 8, "hero_war_conflict": False},
    ]
    schedule = solve_schedule(vs, priorities)
    assert schedule["status"] in ("OPTIMAL", "FEASIBLE")
    assert village_graph.validate_village_schedule(vs, schedule) == []

    by_name = {item["upgrade"]: item for item in schedule["scheduled"]}
    assert set(by_name) == {"archer_queen", "inferno_tower", "scattershot", "x_bow", "heal"}
    assert by_name["archer_queen"]["duration_hours"] == 168
    assert by_name["archer_queen"]["start_hours"] >= 72
    assert by_name["heal"]["worker"] == "laboratory"
    assert by_name["heal"]["start_hours"] == 0


def test_solver_laboratory_capacity_1_and_busy_until():
    vs = {
        "town_hall": 16,
        "builders": [{"id": 1, "busy_until_hours": 0}],
        "laboratory_busy_until_hours": 10,
        "resources": {"gold": 20_000_000, "elixir": 20_000_000, "dark_elixir": 400_000},
        "storage_caps": {"gold": 24_000_000, "elixir": 24_000_000, "dark_elixir": 400_000},
        "war_windows": [],
        "wish_list": ["hog_rider", "heal"],
    }
    priorities = [
        {"upgrade": "hog_rider", "weight": 9},
        {"upgrade": "heal", "weight": 8},
    ]
    schedule = solve_schedule(vs, priorities)
    assert village_graph.validate_village_schedule(vs, schedule) == []
    items = schedule["scheduled"]
    assert all(item["worker"] == "laboratory" for item in items)
    assert all(item["start_hours"] >= 10 for item in items)
    assert items[0]["end_hours"] <= items[1]["start_hours"]


def test_solver_resource_gating_delays_second_upgrade():
    vs = {
        "town_hall": 16,
        "builders": [{"id": 1, "busy_until_hours": 0}, {"id": 2, "busy_until_hours": 0}],
        "laboratory_busy_until_hours": 0,
        "resources": {"gold": 10_000_000, "elixir": 0, "dark_elixir": 0},
        "storage_caps": {"gold": 24_000_000, "elixir": 24_000_000, "dark_elixir": 400_000},
        "income_per_hour": {"gold": 1_000_000, "elixir": 0, "dark_elixir": 0},
        "war_windows": [],
        "wish_list": ["upgrade_a", "upgrade_b"],
    }
    cat = {
        "upgrade_a": {"kind": "building", "duration_hours": 20, "cost": 10_000_000, "resource": "gold"},
        "upgrade_b": {"kind": "building", "duration_hours": 20, "cost": 8_000_000, "resource": "gold"},
    }
    priorities = [{"upgrade": "upgrade_a", "weight": 10}, {"upgrade": "upgrade_b", "weight": 9}]
    schedule = solve_schedule(vs, priorities, catalogue=cat)
    assert village_graph.validate_village_schedule(vs, schedule) == []
    starts = sorted(item["start_hours"] for item in schedule["scheduled"])
    assert starts[0] == 0
    assert starts[1] >= 8  # needs 8M more gold at 1M/h


def test_village_graph_end_to_end_with_queue(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    calls = []

    def economy_handler(messages, n):
        assert isinstance(messages[0], SystemMessage)
        assert messages[0].content == skill("economy")
        return EconomyOutput(
            priorities=[
                UpgradePriority(
                    upgrade="archer_queen",
                    weight=10,
                    reason="Top offense hero, conflicts with 48-72h war if started now",
                    hero_war_conflict=True,
                ),
                UpgradePriority(upgrade="inferno_tower", weight=9, reason="Core defense"),
                UpgradePriority(upgrade="scattershot", weight=8, reason="Core splash defense"),
                UpgradePriority(upgrade="x_bow", weight=7, reason="Sustained ground/air DPS"),
            ]
        )

    def chief_handler(messages, n):
        assert messages[0].content == skill("chief")
        payload = json.loads(messages[1].content)
        assert payload["rule_checks"]["passed"] is True
        return ChiefVerdict(
            verdict="approve",
            failed_rules=[],
            player_plan="Start buildings immediately; upgrade Archer Queen right after war at 72h.",
            callout_script=["0h: start scattershot", "72h: start archer_queen"],
            memory_note="Player prioritizes Queen around war windows.",
        )

    _install_mock_models(
        monkeypatch,
        {"economy": economy_handler, "chief": chief_handler},
        calls,
    )

    q: asyncio.Queue = asyncio.Queue()
    state = asyncio.run(village_graph.run_village(event_queue=q))
    queued = []
    while not q.empty():
        queued.append(q.get_nowait())

    by_name = {item["upgrade"]: item for item in state["schedule"]["scheduled"]}
    assert by_name["archer_queen"]["start_hours"] >= 72
    assert state["verdict"]["verdict"] == "approve"
    assert state["events"] == queued
    assert all(isinstance(ev, Event) for ev in state["events"])
    assert state["events"][-1].kind == "final"


def test_village_chief_cannot_override_war_overlap(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")

    def bad_solver(village_state, priorities, catalogue=None):
        return {
            "status": "FEASIBLE",
            "makespan_hours": 168,
            "idle_builder_hours": 0,
            "scheduled": [
                {
                    "upgrade": "archer_queen",
                    "kind": "hero",
                    "is_key_hero": True,
                    "worker": "builder_2",
                    "builder_id": 2,
                    "start_hours": 0,
                    "end_hours": 168,
                    "duration_hours": 168,
                    "cost": 180000,
                    "resource": "dark_elixir",
                    "weight": 10,
                }
            ],
        }

    monkeypatch.setattr(village_graph, "solve_schedule", bad_solver)
    _install_mock_models(
        monkeypatch,
        {
            "economy": lambda m, n: EconomyOutput(
                priorities=[
                    UpgradePriority(
                        upgrade="archer_queen", weight=10, reason="Queen", hero_war_conflict=True
                    )
                ]
            ),
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve", failed_rules=[], player_plan="Approve anyway"
            ),
        },
        [],
    )

    state = asyncio.run(village_graph.run_village())
    assert state["verdict"]["verdict"] == "veto"
    assert any("overlaps war window" in r for r in state["verdict"]["failed_rules"])


def test_run_village_cli_prints_events(monkeypatch, capsys):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    _install_mock_models(
        monkeypatch,
        {
            "economy": lambda m, n: EconomyOutput(
                priorities=[
                    UpgradePriority(
                        upgrade="archer_queen", weight=10, reason="Queen", hero_war_conflict=True
                    ),
                    UpgradePriority(upgrade="inferno_tower", weight=9, reason="Defense"),
                    UpgradePriority(upgrade="scattershot", weight=8, reason="Defense"),
                    UpgradePriority(upgrade="x_bow", weight=7, reason="Defense"),
                ]
            ),
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve",
                failed_rules=[],
                player_plan="Schedule approved with Queen after war.",
                callout_script=["0h: start building", "72h: start archer_queen"],
            ),
        },
        [],
    )

    state = asyncio.run(
        run_village_cli.main(REPO_ROOT / "data" / "demo" / "village_state.json", "#DEMO0001")
    )
    out = capsys.readouterr().out
    assert state["verdict"]["verdict"] == "approve"
    assert "economy | proposal" in out
    assert "system | simulation" in out
    assert "chief | final" in out
    assert "archer_queen" in out


def test_chief_blocks_archer_queen_and_approved_plan_prioritises_lab(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    plan_b = json.loads((ROOT / "examples" / "plan_b.json").read_text(encoding="utf-8"))
    seen_econ_prompts: list[dict] = []

    def economy_handler(messages, n):
        payload = json.loads(messages[1].content)
        seen_econ_prompts.append(payload)
        return EconomyOutput(
            priorities=[
                UpgradePriority(
                    upgrade="inferno_tower", weight=9, reason="Core multi-target defense"
                ),
                UpgradePriority(
                    upgrade="archer_queen",
                    weight=8,
                    reason="168h Queen upgrade conflicts with 48h-72h war",
                    hero_war_conflict=True,
                ),
                UpgradePriority(
                    upgrade="heal",
                    weight=6,
                    reason="Prioritising Heal Spell research used in approved plan B: hog riders + heal + freeze",
                ),
                UpgradePriority(upgrade="scattershot", weight=7, reason="Splash defense"),
                UpgradePriority(upgrade="x_bow", weight=6, reason="Sustained DPS"),
            ]
        )

    def chief_handler(messages, n):
        payload = json.loads(messages[1].content)
        assert payload["rule_checks"]["passed"] is True
        assert any(b["upgrade"] == "archer_queen" for b in payload["rule_checks"]["blocked_immediate_upgrades"])
        return ChiefVerdict(
            verdict="approve",
            failed_rules=[],
            player_plan="Queen blocked during war and moved to 72h; Heal starts at 0h in Lab.",
            callout_script=[],
        )

    _install_mock_models(
        monkeypatch,
        {"economy": economy_handler, "chief": chief_handler},
        [],
    )

    state = asyncio.run(village_graph.run_village(approved_plan=plan_b))

    # Economy prompt received approved battle plan & units, and lab priority was boosted
    assert seen_econ_prompts[0]["approved_battle_plan"]["name"] == plan_b["name"]
    assert set(seen_econ_prompts[0]["battle_plan_units"]) == {"hog_rider", "heal", "freeze"}
    heal_prio = next(p for p in state["priorities"] if p["upgrade"] == "heal")
    assert heal_prio["weight"] == 10
    assert "hog" in heal_prio["reason"].lower() or "plan" in heal_prio["reason"].lower()

    # Chief visibly emitted a block verdict for Archer Queen citing the war-overlap rule
    block_events = [
        e for e in state["events"] if e.agent == "chief" and e.data.get("verdict") == "block"
    ]
    assert len(block_events) == 1
    assert "hero_war_conflict: archer_queen" in block_events[0].text
    assert "overlaps war window [48h, 72h)" in block_events[0].text

    blocked = state["blocked_upgrades"]
    assert len(blocked) == 1
    assert blocked[0]["upgrade"] == "archer_queen"
    assert blocked[0]["deferred_to_hours"] >= 72

    # Solver moved Queen after 72h and started Heal immediately at 0h in Laboratory
    by_name = {item["upgrade"]: item for item in state["schedule"]["scheduled"]}
    assert by_name["archer_queen"]["start_hours"] >= 72
    assert by_name["heal"]["worker"] == "laboratory"
    assert by_name["heal"]["start_hours"] == 0


def test_each_village_agent_final_event_includes_evidence(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    _install_mock_models(
        monkeypatch,
        {
            "economy": lambda m, n: EconomyOutput(
                priorities=[
                    UpgradePriority(upgrade="archer_queen", weight=10, reason="War conflict", hero_war_conflict=True),
                    UpgradePriority(upgrade="inferno_tower", weight=9, reason="Core defense"),
                    UpgradePriority(upgrade="scattershot", weight=8, reason="Splash"),
                    UpgradePriority(upgrade="x_bow", weight=7, reason="DPS"),
                    UpgradePriority(upgrade="heal", weight=8, reason="Lab spell"),
                ]
            ),
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve",
                failed_rules=[],
                player_plan="Queen moved after war.",
                callout_script=[],
            ),
        },
        [],
    )

    state = asyncio.run(village_graph.run_village())
    events = state["events"]

    econ_final = [e for e in events if e.agent == "economy"][-1]
    econ_ev = econ_final.data["evidence"]
    assert len(econ_ev["proposed_upgrades"]) == 5

    solver_final = [e for e in events if e.agent == "system"][-1]
    solver_ev = solver_final.data["evidence"]
    by_up = {item["upgrade"]: item for item in solver_ev["schedule"]}
    assert by_up["archer_queen"]["moved_after_war"] is True
    assert by_up["archer_queen"]["status_note"] == "moved after war"
    assert by_up["scattershot"]["moved_after_war"] is False

    chief_final = [e for e in events if e.agent == "chief"][-1]
    chief_ev = chief_final.data["evidence"]
    assert chief_ev["final_status"] == "APPROVED"
    assert len(chief_ev["rule_checks"]) >= 4
    assert all(isinstance(rc["passed"], bool) and rc["rule"] for rc in chief_ev["rule_checks"])
