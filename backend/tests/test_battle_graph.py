"""Mocked tests for backend/graphs/battle_graph.py and backend/run_battle.py (no API keys needed)."""
import asyncio
import json
import sys
from pathlib import Path

import pytest
from langchain_core.messages import SystemMessage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import run_battle as run_battle_cli  # noqa: E402
from agents.config import skill  # noqa: E402
from agents.schemas import (  # noqa: E402
    ChiefVerdict,
    CriticVerdict,
    Event,
    Plan,
    ScoutBriefing,
    TacticianOutput,
    Threat,
    TrapZone,
)
from graphs import battle_graph  # noqa: E402
from simengine import load_json  # noqa: E402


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


def _sample_briefing() -> ScoutBriefing:
    return ScoutBriefing(
        key_threats=[Threat(id="wizard_tower", why="Splash defense near core")],
        air_threats=["air_defense", "wizard_tower"],
        ground_threats=["wizard_tower", "mortar", "cannon_a"],
        cc_coverage_note="No CC data available",
        trap_zones=[TrapZone(x=14, y=19, likelihood=0.3)],
        uncertain=[],
    )


def _install_mock_models(monkeypatch, handlers: dict, calls: list):
    def fake_get_model(agent: str, temperature: float = 0.2):
        return FakeChatModel(agent, handlers[agent], calls)

    monkeypatch.setattr(battle_graph, "get_model", fake_get_model)


def test_happy_path_end_to_end_with_queue(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    base = load_json(ROOT / "examples" / "base.json")
    plan_a = Plan.model_validate(load_json(ROOT / "examples" / "plan_a.json"))
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    calls = []

    def scout_handler(messages, n):
        assert isinstance(messages[0], SystemMessage)
        assert messages[0].content == skill("scout")
        assert '"air_defenses"' in messages[1].content
        assert '"trap_candidates"' in messages[1].content
        return _sample_briefing()

    def tactician_handler(messages, n):
        assert messages[0].content == skill("tactician")
        assert '"hog_rider"' in messages[1].content
        return TacticianOutput(plans=[plan_a, plan_b])

    def critic_handler(messages, n):
        assert messages[0].content == skill("critic")
        payload = json.loads(messages[1].content)
        assert "replay" not in payload["summary"]
        if payload["plan"]["name"] == plan_b.name:
            return CriticVerdict(verdict="accept", reason="Strong 3-star odds", tweak_plan=None)
        return CriticVerdict(verdict="reject", reason="Low 3-star odds", tweak_plan=None)

    def chief_handler(messages, n):
        assert messages[0].content == skill("chief")
        payload = json.loads(messages[1].content)
        assert payload["rule_checks"]["passed"] is True
        assert "replay" not in payload["summary"]
        return ChiefVerdict(
            verdict="approve",
            failed_rules=[],
            player_plan="Deploy hogs on left with heal and freeze.",
            callout_script=["0 s: hogs left", "5 s: heal", "9 s: freeze"],
            clan_castle_request="Hog Riders",
            memory_note="Player executes hog plans well.",
        )

    _install_mock_models(
        monkeypatch,
        {
            "scout": scout_handler,
            "tactician": tactician_handler,
            "critic": critic_handler,
            "chief": chief_handler,
        },
        calls,
    )

    queue: asyncio.Queue = asyncio.Queue()
    state = asyncio.run(battle_graph.run_battle(base=base, event_queue=queue))

    queued_events = []
    while not queue.empty():
        queued_events.append(queue.get_nowait())

    assert state["round"] == 1
    assert state["best"]["plan"]["name"] == plan_b.name
    assert state["best"]["summary"]["p_3star"] >= battle_graph.THRESHOLD
    assert "replay" in state["best"]["summary"]
    assert state["verdict"]["verdict"] == "approve"
    assert state["events"] == queued_events
    assert all(isinstance(ev, Event) for ev in state["events"])
    assert state["events"][-1].kind == "final"


def test_critic_tweak_re_simulates_and_keeps_better(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    base = load_json(ROOT / "examples" / "base.json")
    plan_a = Plan.model_validate(load_json(ROOT / "examples" / "plan_a.json"))
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    sim_call_count = 0
    real_evaluate = battle_graph.evaluate

    def counting_evaluate(*args, **kwargs):
        nonlocal sim_call_count
        sim_call_count += 1
        return real_evaluate(*args, **kwargs)

    monkeypatch.setattr(battle_graph, "evaluate", counting_evaluate)
    monkeypatch.setattr(battle_graph, "SIM_RUNS", 30)

    calls = []
    _install_mock_models(
        monkeypatch,
        {
            "scout": lambda m, n: _sample_briefing(),
            "tactician": lambda m, n: TacticianOutput(plans=[plan_a]),
            "critic": lambda m, n: CriticVerdict(
                verdict="accept",
                reason="Added heal and freeze via tweak",
                tweak_plan=plan_b,
            ),
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve",
                player_plan="Use tweaked plan B.",
                callout_script=["0 s: deploy"],
            ),
        },
        calls,
    )

    state = asyncio.run(battle_graph.run_battle(base=base))
    assert sim_call_count == 2  # initial plan_a + tweaked plan_b (<= 5)
    assert state["best"]["plan"]["name"] == plan_b.name
    assert state["critiques"][0]["tweaked"] is True


def test_critic_reject_retries_tactician_max_3_rounds(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    monkeypatch.setattr(battle_graph, "SIM_RUNS", 20)
    base = load_json(ROOT / "examples" / "base.json")
    plan_a = Plan.model_validate(load_json(ROOT / "examples" / "plan_a.json"))

    tactician_rounds = 0
    chief_calls = 0

    def tactician_handler(messages, n):
        nonlocal tactician_rounds
        tactician_rounds += 1
        if tactician_rounds > 1:
            assert "last_critiques" in messages[1].content
        return TacticianOutput(plans=[plan_a])

    def chief_handler(messages, n):
        nonlocal chief_calls
        chief_calls += 1
        return ChiefVerdict(
            verdict="veto",
            failed_rules=["p_3star_below_threshold"],
            player_plan="",
        )

    calls = []
    _install_mock_models(
        monkeypatch,
        {
            "scout": lambda m, n: _sample_briefing(),
            "tactician": tactician_handler,
            "critic": lambda m, n: CriticVerdict(
                verdict="reject", reason="Still below threshold", tweak_plan=None
            ),
            "chief": chief_handler,
        },
        calls,
    )

    state = asyncio.run(battle_graph.run_battle(base=base))
    # 3 rounds before first Chief veto, then 1 veto retry -> Tactician/Critic run 1 more time -> Chief terminates.
    assert state["round"] == 4
    assert tactician_rounds == 4
    assert chief_calls == 2
    assert state["verdict"]["verdict"] == "veto"
    assert state["events"][-1].kind == "final"


def test_chief_veto_returns_to_tactician_once_and_cannot_override_rule_failure(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    monkeypatch.setattr(battle_graph, "SIM_RUNS", 30)
    base = load_json(ROOT / "examples" / "base.json")
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))
    plan_c = Plan.model_validate(load_json(ROOT / "examples" / "plan_c.json"))

    player = {
        "tag": "#TEST",
        "name": "Tester",
        "town_hall": 16,
        "troops": {"hog_rider": 13},
        "spells": {"heal": 10, "freeze": 7},
    }

    tactician_calls = 0
    seen_round2_critiques: list[dict] = []

    def tactician_handler(messages, n):
        nonlocal tactician_calls
        tactician_calls += 1
        if tactician_calls == 1:
            return TacticianOutput(plans=[plan_c])  # uses unowned giant, barbarian, rage
        payload = json.loads(messages[1].content)
        seen_round2_critiques.extend(payload["last_critiques"])
        return TacticianOutput(plans=[plan_b])      # uses only owned units

    chief_saw_rule_checks: list[dict] = []

    def chief_handler(messages, n):
        payload = json.loads(messages[1].content)
        chief_saw_rule_checks.append(payload["rule_checks"])
        return ChiefVerdict(
            verdict="approve",
            failed_rules=[],
            player_plan="Approved",
            callout_script=["0 s: go"],
        )

    calls = []
    _install_mock_models(
        monkeypatch,
        {
            "scout": lambda m, n: _sample_briefing(),
            "tactician": tactician_handler,
            "critic": lambda m, n: CriticVerdict(verdict="accept", reason="Looks good", tweak_plan=None),
            "chief": chief_handler,
        },
        calls,
    )

    state = asyncio.run(battle_graph.run_battle(base=base, player=player))
    # (1) Unowned-troop plan rejected in code before reaching Chief, naming unowned troops.
    assert len(seen_round2_critiques) == 1
    assert seen_round2_critiques[0]["verdict"] == "reject"
    for missing in ("giant", "barbarian", "rage"):
        assert missing in seen_round2_critiques[0]["reason"]
    # (2) Tactician called again and owned-troop plan approved.
    assert tactician_calls == 2
    assert state["best"]["plan"]["name"] == plan_b.name
    assert state["verdict"]["verdict"] == "approve"
    # (3) Chief verdict comes from code rule checks.
    assert len(chief_saw_rule_checks) == 1
    assert chief_saw_rule_checks[0]["passed"] is True
    assert state["verdict"]["failed_rules"] == []


def test_chief_node_direct_vetoes_unowned_troop_despite_model_approve(monkeypatch):
    base = load_json(ROOT / "examples" / "base.json")
    plan_c = Plan.model_validate(load_json(ROOT / "examples" / "plan_c.json")).model_dump()
    player = {
        "tag": "#TEST",
        "name": "Tester",
        "town_hall": 16,
        "troops": {"hog_rider": 13},
        "spells": {"heal": 10, "freeze": 7},
    }

    _install_mock_models(
        monkeypatch,
        {
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve",
                failed_rules=[],
                player_plan="Looks fine to me",
                callout_script=["0 s: go"],
            ),
        },
        [],
    )

    state: battle_graph.BattleState = {
        "base": base,
        "player": player,
        "briefing": None,
        "plans": [plan_c],
        "summaries": [{"plan": plan_c["name"], "valid": True, "p_3star": 0.85, "score": 0.9}],
        "critiques": [],
        "best": {
            "plan": plan_c,
            "summary": {"plan": plan_c["name"], "valid": True, "p_3star": 0.85, "score": 0.9},
        },
        "verdict": None,
        "round": 1,
        "events": [],
    }

    out = asyncio.run(battle_graph.chief_node(state))
    assert out["verdict"]["verdict"] == "veto"
    assert any("giant" in rule for rule in out["verdict"]["failed_rules"])
    assert any("barbarian" in rule for rule in out["verdict"]["failed_rules"])
    assert any("rage" in rule for rule in out["verdict"]["failed_rules"])


def test_valid_deploy_points_avoids_edge_buildings_and_spreads_all_edges():
    from simengine import load_stats, validate_plan

    stats = load_stats()
    # Place buildings directly on top/right/bottom/left anchor spots to force dodging no-deploy zones.
    edge_cluttered_base = {
        "name": "Edge cluttered",
        "camp_capacity": 80,
        "spell_capacity": 6,
        "buildings": [
            {"id": "th", "type": "town_hall", "x": 20, "y": 20},
            {"id": "c_top", "type": "cannon", "x": 10, "y": 2},
            {"id": "c_right", "type": "cannon", "x": 39, "y": 21},
            {"id": "c_bottom", "type": "cannon", "x": 21, "y": 39},
            {"id": "c_left", "type": "cannon", "x": 2, "y": 10},
        ],
        "walls": [],
    }
    points = battle_graph._compute_valid_deploy_points(edge_cluttered_base, stats)
    assert 8 <= len(points) <= 12
    assert {p["edge"] for p in points} == {"top", "right", "bottom", "left"}
    assert len({(p["x"], p["y"]) for p in points}) == len(points)
    for pt in points:
        probe = {
            "deployments": [{"troop": "barbarian", "count": 1, "x": pt["x"], "y": pt["y"]}],
            "spells": [],
        }
        assert validate_plan(edge_cluttered_base, probe, stats) == []


def test_structured_output_retries_once_then_succeeds_or_emits_error(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    monkeypatch.setattr(battle_graph, "SIM_RUNS", 20)
    base = load_json(ROOT / "examples" / "base.json")
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    scout_attempts = 0

    def flaky_scout(messages, n):
        nonlocal scout_attempts
        scout_attempts += 1
        if scout_attempts == 1:
            raise ValueError("malformed json")
        return _sample_briefing()

    calls = []
    _install_mock_models(
        monkeypatch,
        {
            "scout": flaky_scout,
            "tactician": lambda m, n: TacticianOutput(plans=[plan_b]),
            "critic": lambda m, n: CriticVerdict(verdict="accept", reason="Good", tweak_plan=None),
            "chief": lambda m, n: ChiefVerdict(verdict="approve", player_plan="Go", callout_script=["0 s: go"]),
        },
        calls,
    )

    state = asyncio.run(battle_graph.run_battle(base=base))
    assert scout_attempts == 2
    assert state["verdict"]["verdict"] == "approve"

    # Now test two consecutive failures -> emits error event to queue and raises RuntimeError.
    def always_bad_scout(messages, n):
        raise ValueError("still invalid")

    _install_mock_models(
        monkeypatch,
        {
            "scout": always_bad_scout,
            "tactician": lambda m, n: TacticianOutput(plans=[plan_b]),
            "critic": lambda m, n: CriticVerdict(verdict="accept", reason="Good", tweak_plan=None),
            "chief": lambda m, n: ChiefVerdict(verdict="approve", player_plan="Go", callout_script=["0 s: go"]),
        },
        [],
    )
    q: asyncio.Queue = asyncio.Queue()
    with pytest.raises(RuntimeError, match="after retry"):
        asyncio.run(battle_graph.run_battle(base=base, event_queue=q))

    events = []
    while not q.empty():
        events.append(q.get_nowait())
    assert any(ev.agent == "scout" and ev.kind == "error" for ev in events)


def test_run_battle_cli_prints_events(monkeypatch, capsys):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    monkeypatch.setattr(battle_graph, "SIM_RUNS", 20)
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    _install_mock_models(
        monkeypatch,
        {
            "scout": lambda m, n: _sample_briefing(),
            "tactician": lambda m, n: TacticianOutput(plans=[plan_b]),
            "critic": lambda m, n: CriticVerdict(verdict="accept", reason="Great", tweak_plan=None),
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve", player_plan="Deploy hogs on left.", callout_script=["0 s: go"]
            ),
        },
        [],
    )

    state = asyncio.run(run_battle_cli.main(ROOT / "examples" / "base.json", "#DEMO0001"))
    out = capsys.readouterr().out
    assert state["verdict"]["verdict"] == "approve"
    assert "scout | proposal" in out
    assert "tactician | proposal" in out
    assert "critic | simulation" in out
    assert "chief | final" in out


def test_valid_deploy_points_spread_and_validation_feedback(monkeypatch):
    from simengine import load_stats, validate_plan

    monkeypatch.setenv("USE_MOCK_COC", "true")
    monkeypatch.setattr(battle_graph, "SIM_RUNS", 20)
    base = load_json(ROOT / "examples" / "base.json")
    stats = load_stats()

    points = battle_graph._compute_valid_deploy_points(base, stats)
    assert 8 <= len(points) <= 12
    assert {p["edge"] for p in points} == {"top", "right", "bottom", "left"}
    for pt in points:
        probe = {"deployments": [{"troop": "barbarian", "count": 1, "x": pt["x"], "y": pt["y"]}], "spells": []}
        assert validate_plan(base, probe, stats) == []

    # Invalid plan deploys directly onto cannon_a (11, 14) -> validate_plan catches it before simulating.
    invalid_plan = Plan(
        name="Bad deploy",
        rationale="Invalid spot test",
        deployments=[{"troop": "hog_rider", "count": 10, "x": 11, "y": 14, "at": 0, "spread": 1.0}],
        spells=[],
    )
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    sim_calls_for_bad = 0
    real_evaluate = battle_graph.evaluate

    def tracking_evaluate(b, p, s, **kwargs):
        nonlocal sim_calls_for_bad
        if p.get("name") == "Bad deploy":
            sim_calls_for_bad += 1
        return real_evaluate(b, p, s, **kwargs)

    monkeypatch.setattr(battle_graph, "evaluate", tracking_evaluate)

    tactician_round = 0

    def tactician_handler(messages, n):
        nonlocal tactician_round
        tactician_round += 1
        payload = json.loads(messages[1].content)
        assert 8 <= len(payload["valid_deploy_points"]) <= 12
        assert "valid_deploy_points" in payload["instruction"]
        if tactician_round == 1:
            return TacticianOutput(plans=[invalid_plan])
        assert any("no-deploy" in err for err in payload["last_critiques"][0]["errors"])
        return TacticianOutput(plans=[plan_b])

    def critic_handler(messages, n):
        payload = json.loads(messages[1].content)
        if payload["plan"]["name"] == "Bad deploy":
            assert payload["summary"]["valid"] is False
            # Even if model tries to accept, critic node must reject invalid plans.
            return CriticVerdict(verdict="accept", reason="Ignored invalid", tweak_plan=None)
        return CriticVerdict(verdict="accept", reason="Valid and strong", tweak_plan=None)

    _install_mock_models(
        monkeypatch,
        {
            "scout": lambda m, n: _sample_briefing(),
            "tactician": tactician_handler,
            "critic": critic_handler,
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve", player_plan="Use valid plan B.", callout_script=["0 s: deploy"]
            ),
        },
        [],
    )

    state = asyncio.run(battle_graph.run_battle(base=base))
    assert sim_calls_for_bad == 0
    assert tactician_round == 2
    assert state["best"]["plan"]["name"] == plan_b.name
    assert state["verdict"]["verdict"] == "approve"


def test_critic_wrong_numbers_replaced_and_verdicts_decided_in_code(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    base = load_json(ROOT / "examples" / "base.json")
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    fake_summary = {
        "plan": plan_b.name,
        "valid": True,
        "runs": 100,
        "p_3star": 0.95,
        "p_2star_plus": 0.98,
        "avg_stars": 2.9,
        "avg_destruction": 96.4,
        "std_destruction": 8.2,
        "p_town_hall": 0.95,
        "avg_troops_alive": 8.4,
        "avg_trap_damage": 300,
        "trap_trigger_rate": {"giant_bomb": 0.65, "air_bomb": 0.0},
        "damage_share_by_defense": {"wizard_tower": 0.42},
        "top_death_tiles": [{"x": 14, "y": 23, "deaths": 48}],
        "score": 0.924,
        "replay": {"frames": [], "events": [], "traps": []},
    }
    monkeypatch.setattr(battle_graph, "evaluate", lambda *a, **kw: fake_summary)

    _install_mock_models(
        monkeypatch,
        {
            "scout": lambda m, n: _sample_briefing(),
            "tactician": lambda m, n: TacticianOutput(plans=[plan_b]),
            # Buggy critic model contradicts simulator: claims p_3star 0.0 and invalid housing 137.
            "critic": lambda m, n: CriticVerdict(
                verdict="reject",
                reason="Plan is invalid due to housing 137 > 80 and p_3star 0.0.",
                tweak_plan=None,
            ),
            # Buggy chief model tries to veto despite passing code rule checks.
            "chief": lambda m, n: ChiefVerdict(
                verdict="veto",
                failed_rules=["hallucinated_rule"],
                player_plan="Deploy hogs on left.",
                callout_script=["0s: deploy hogs"],
            ),
        },
        [],
    )

    state = asyncio.run(battle_graph.run_battle(base=base))
    critique = state["critiques"][0]
    assert critique["verdict"] == "accept"
    assert "0.95" in critique["reason"]
    assert "96.4%" in critique["reason"]
    assert "137" not in critique["reason"]
    assert "invalid" not in critique["reason"].lower()

    critic_events = [e for e in state["events"] if e.agent == "critic" and e.kind == "verdict"]
    assert len(critic_events) == 1
    assert critic_events[0].data["verdict"] == "accept"
    assert "0.95" in critic_events[0].text
    assert "137" not in critic_events[0].text

    assert state["verdict"]["verdict"] == "approve"
    assert state["verdict"]["failed_rules"] == []


def test_event_texts_match_model_strings_and_no_hardcoded_dialogue(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    base = load_json(ROOT / "examples" / "base.json")
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    fake_summary = {
        "plan": plan_b.name,
        "valid": True,
        "runs": 100,
        "p_3star": 0.85,
        "p_2star_plus": 0.95,
        "avg_stars": 2.8,
        "avg_destruction": 91.5,
        "std_destruction": 9.0,
        "p_town_hall": 0.85,
        "avg_troops_alive": 7.2,
        "avg_trap_damage": 200,
        "trap_trigger_rate": {"giant_bomb": 0.5},
        "damage_share_by_defense": {"wizard_tower": 0.4},
        "top_death_tiles": [{"x": 14, "y": 23, "deaths": 12}],
        "score": 0.876,
        "replay": {"frames": [], "events": [], "traps": []},
    }
    monkeypatch.setattr(battle_graph, "evaluate", lambda *a, **kw: fake_summary)

    scout_msg = "SCOUT_DISTINCTIVE_CC_NOTE_991"
    tactician_msg = "Critic, TACTICIAN_DISTINCTIVE_REPLY_882"
    critic_msg = "Tactician, CRITIC_DISTINCTIVE_MSG_773 p_3star=0.85 avg_destruction=91.5%"
    chief_msg = "CHIEF_DISTINCTIVE_PLAYER_PLAN_664"

    _install_mock_models(
        monkeypatch,
        {
            "scout": lambda m, n: ScoutBriefing(
                key_threats=[],
                air_threats=["air_defense"],
                ground_threats=["wizard_tower"],
                cc_coverage_note=scout_msg,
                trap_zones=[],
                uncertain=[],
            ),
            "tactician": lambda m, n: TacticianOutput(
                plans=[plan_b],
                response_to_critic=tactician_msg,
            ),
            "critic": lambda m, n: CriticVerdict(
                verdict="accept",
                reason="ignored when message_to_tactician is provided",
                message_to_tactician=critic_msg,
                tweak_plan=None,
            ),
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve",
                failed_rules=[],
                player_plan=chief_msg,
                callout_script=["0s: deploy"],
            ),
        },
        [],
    )

    state = asyncio.run(battle_graph.run_battle(base=base))
    events = state["events"]

    scout_prop = next(e for e in events if e.agent == "scout" and e.kind == "proposal")
    tac_prop = next(e for e in events if e.agent == "tactician" and e.kind == "proposal")
    critic_ver = next(e for e in events if e.agent == "critic" and e.kind == "verdict")
    chief_ver = next(e for e in events if e.agent == "chief" and e.kind == "verdict")
    chief_fin = next(e for e in events if e.agent == "chief" and e.kind == "final")

    assert scout_prop.text == scout_msg
    assert tac_prop.text == tactician_msg
    assert critic_ver.text == critic_msg
    assert chief_ver.text == chief_msg
    assert chief_fin.text == chief_msg

    # Verify debug metadata is attached for the frontend "Show raw agent I/O" panel.
    for ev in (scout_prop, tac_prop, critic_ver, chief_ver):
        dbg = ev.data["debug"]
        assert dbg["provider"]
        assert dbg["model"]
        assert dbg["prompt_summary"]
        assert isinstance(dbg["raw_output"], dict)

    # Grep backend runtime/skill files to ensure no example sentences or templated dialogue exist.
    banned_phrases = (
        "Plan A rejected: 7% three-star odds",
        "Mortar and Wizard Tower did 77% of the damage",
        "0 s: deploy hogs on the left",
        "Identified ",
        "Proposed ",
        "Final verdict:",
        "Chief approved ",
        "Ranked ",
    )
    scan_paths = [
        *ROOT.glob("agents/**/*.py"),
        *ROOT.glob("agents/**/*.md"),
        *ROOT.glob("graphs/*.py"),
        *ROOT.glob("services/*.py"),
        *ROOT.glob("api/*.py"),
        ROOT / "run_battle.py",
        ROOT / "run_village.py",
    ]
    for path in scan_paths:
        content = path.read_text(encoding="utf-8")
        for phrase in banned_phrases:
            assert phrase not in content, f"Banned example/template phrase {phrase!r} found in {path}"


def test_events_include_to_round_thinking_and_critic_experiments(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    base = load_json(ROOT / "examples" / "base.json")
    plan_a = Plan.model_validate(load_json(ROOT / "examples" / "plan_a.json"))
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    eval_calls = {"count": 0}

    def fake_eval(base_arg, sim_plan, stats, runs=100):
        eval_calls["count"] += 1
        if sim_plan["name"] == plan_a.name:
            return {
                "plan": plan_a.name,
                "valid": True,
                "runs": runs,
                "p_3star": 0.20,
                "p_2star_plus": 0.45,
                "avg_stars": 1.4,
                "avg_destruction": 54.0,
                "std_destruction": 10.0,
                "p_town_hall": 0.2,
                "avg_troops_alive": 1.0,
                "avg_trap_damage": 250.0,
                "trap_trigger_rate": {},
                "damage_share_by_defense": {"wizard_tower": 0.55},
                "top_death_tiles": [],
                "score": 0.35,
                "replay": {"frames": [], "events": [], "traps": []},
            }
        # Tweaked plan boosts 3-star odds cleanly above threshold
        return {
            "plan": sim_plan["name"],
            "valid": True,
            "runs": runs,
            "p_3star": 0.75,
            "p_2star_plus": 0.90,
            "avg_stars": 2.6,
            "avg_destruction": 89.0,
            "std_destruction": 8.0,
            "p_town_hall": 0.75,
            "avg_troops_alive": 6.0,
            "avg_trap_damage": 120.0,
            "trap_trigger_rate": {},
            "damage_share_by_defense": {"wizard_tower": 0.30},
            "top_death_tiles": [],
            "score": 0.81,
            "replay": {"frames": [], "events": [], "traps": []},
        }

    monkeypatch.setattr(battle_graph, "evaluate", fake_eval)

    tactician_calls = {"n": 0}

    def mock_tactician(msgs, n):
        tactician_calls["n"] += 1
        if tactician_calls["n"] == 1:
            return TacticianOutput(
                plans=[plan_a],
                response_to_critic="Critic, first draft plan_a ready for simulation.",
            )
        return TacticianOutput(
            plans=[plan_b],
            response_to_critic="Critic, revised with plan_b spells as requested.",
        )

    critic_calls = {"n": 0}

    def mock_critic(msgs, n):
        critic_calls["n"] += 1
        if critic_calls["n"] == 1:
            return CriticVerdict(
                verdict="reject",
                reason="rejected",
                message_to_tactician="Tactician, round 1 needs better survivability (p_3star=0.20, avg_destruction=54.0%).",
                tweak_plan=None,
            )
        return CriticVerdict(
            verdict="accept",
            reason="accepted",
            message_to_tactician="Tactician, tweaked plan hits p_3star=0.75 and avg_destruction=89.0%.",
            tweak_plan=plan_b,
        )

    _install_mock_models(
        monkeypatch,
        {
            "scout": lambda m, n: ScoutBriefing(
                key_threats=[],
                air_threats=[],
                ground_threats=["wizard_tower"],
                cc_coverage_note="Tactician, focus the core splash ring.",
                trap_zones=[],
                uncertain=[],
            ),
            "tactician": mock_tactician,
            "critic": mock_critic,
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve",
                failed_rules=[],
                player_plan="Execute tweaked hog push with heal + freeze.",
                callout_script=["0s: deploy hogs"],
            ),
        },
        [],
    )

    state = asyncio.run(battle_graph.run_battle(base=base))
    events = state["events"]

    # Every event has `to` and integer `round`
    assert all(ev.to in ("scout", "tactician", "critic", "chief", "all") for ev in events)
    assert all(isinstance(ev.round, int) and ev.round >= 0 for ev in events)

    # Check thinking event immediately precedes each model proposal/verdict
    scout_think_idx = next(i for i, e in enumerate(events) if e.agent == "scout" and e.kind == "thinking")
    scout_prop_idx = next(i for i, e in enumerate(events) if e.agent == "scout" and e.kind == "proposal")
    assert scout_think_idx < scout_prop_idx
    assert events[scout_prop_idx].to == "tactician"
    assert events[scout_prop_idx].round == 0

    tac_props = [e for e in events if e.agent == "tactician" and e.kind == "proposal"]
    assert [e.round for e in tac_props] == [1, 2]
    assert all(e.to == "critic" for e in tac_props)

    critic_verdicts = [e for e in events if e.agent == "critic" and e.kind == "verdict"]
    assert critic_verdicts[0].to == "tactician"
    assert critic_verdicts[0].round == 1
    assert critic_verdicts[1].to == "chief"
    assert critic_verdicts[1].round == 2

    # Round 2 plan_b was tweaked via a self-experiment: sim + tweak experiment + closing summary
    exp_events = [e for e in events if e.data.get("is_experiment")]
    exp_summaries = [e for e in events if e.data.get("is_experiment_summary")]
    assert len(exp_events) == 1
    assert exp_events[0].text.startswith("Experiment 2/5: ")
    assert "3-star 75% -> 75%" in exp_events[0].text
    assert exp_events[0].round == 2
    assert len(exp_summaries) == 1
    assert "Experiment summary for " in exp_summaries[0].text

    chief_final = next(e for e in events if e.agent == "chief" and e.kind == "final")
    assert chief_final.to == "all"
    assert chief_final.round == 2


def test_default_battle_base_prefers_real_base_1(monkeypatch, tmp_path):
    import api.main as api_main
    import run_battle

    demo_dir = tmp_path / "data" / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    fake_backend = tmp_path / "backend"
    fake_backend.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(api_main, "DEMO_DIR", demo_dir)
    monkeypatch.setattr(run_battle, "BACKEND_DIR", fake_backend)

    # Without real_base_1.json -> falls back to examples/base.json
    fallback = api_main._load_default_battle_base()
    assert fallback["name"] == load_json(ROOT / "examples" / "base.json")["name"]
    assert run_battle.default_base_path() == fake_backend / "examples" / "base.json"

    # With data/demo/real_base_1.json -> prefers real_base_1.json
    real_base = {"name": "Confirmed Real Base", "buildings": []}
    (demo_dir / "real_base_1.json").write_text(json.dumps(real_base), encoding="utf-8")
    loaded = api_main._load_default_battle_base()
    assert loaded["name"] == "Confirmed Real Base"
    assert run_battle.default_base_path() == demo_dir / "real_base_1.json"


def test_critic_findings_extracts_paths_pathing_traps_and_trap_zones(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    base = load_json(ROOT / "examples" / "base.json")
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    # Simulation replay with a troop veering off the central funnel + crossing a trap candidate
    off_funnel_replay = {
        "frames": [
            {"t": 0.0, "troops": [["hog_1", "hog_rider", 3.0, 21.0, 1000]], "buildings": {}, "destroyed": [], "walls_down": 0},
            {"t": 1.0, "troops": [["hog_1", "hog_rider", 12.0, 21.0, 900]], "buildings": {}, "destroyed": [], "walls_down": 0},
            {"t": 2.0, "troops": [["hog_1", "hog_rider", 18.0, 34.0, 600]], "buildings": {}, "destroyed": [], "walls_down": 0},
        ],
        "events": [],
        "traps": [{"id": "gb_1", "type": "giant_bomb", "x": 12.0, "y": 21.0, "triggered_at": 1.0}],
    }
    monkeypatch.setattr(
        battle_graph,
        "evaluate",
        lambda *a, **kw: {
            "plan": plan_b.name,
            "valid": True,
            "runs": 100,
            "p_3star": 0.72,
            "p_2star_plus": 0.90,
            "avg_stars": 2.5,
            "avg_destruction": 84.0,
            "std_destruction": 9.0,
            "p_town_hall": 0.75,
            "avg_troops_alive": 5.0,
            "avg_trap_damage": 200.0,
            "trap_trigger_rate": {"giant_bomb": 0.6},
            "damage_share_by_defense": {"wizard_tower": 0.4},
            "top_death_tiles": [{"x": 18, "y": 34, "deaths": 10}],
            "score": 0.76,
            "replay": off_funnel_replay,
        },
    )

    _install_mock_models(
        monkeypatch,
        {
            "scout": lambda m, n: ScoutBriefing(key_threats=[], cc_coverage_note="Watch core."),
            "tactician": lambda m, n: TacticianOutput(plans=[plan_b], response_to_critic="Critic, test."),
            "critic": lambda m, n: CriticVerdict(
                verdict="accept",
                reason="good",
                message_to_tactician="Tactician, p_3star=0.72 avg_destruction=84.0%.",
                tweak_plan=None,
            ),
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve",
                failed_rules=[],
                player_plan="Execute plan_b",
                callout_script=["0s: deploy hogs", "5s: drop heal"],
            ),
        },
        [],
    )

    state = asyncio.run(battle_graph.run_battle(base=base))
    findings = state["critic_findings"]
    assert findings is not None
    assert len(findings["paths"]) == 1
    assert any(pt["label"] == "pathing trap" for pt in findings["pathing_traps"])
    assert any(tz["label"] == "trap zone" for tz in findings["trap_zones"])

    sim_events = [e for e in state["events"] if e.agent == "critic" and e.kind == "simulation"]
    assert sim_events and "findings" in sim_events[0].data
    assert sim_events[0].data["findings"]["pathing_traps"][0]["label"] == "pathing trap"


def test_each_battle_agent_final_event_includes_evidence(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    base = {**load_json(ROOT / "examples" / "base.json"), "source": "yolo"}
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    monkeypatch.setattr(
        battle_graph,
        "evaluate",
        lambda *a, **kw: {
            "plan": plan_b.name,
            "valid": True,
            "runs": 100,
            "p_3star": 0.78,
            "p_2star_plus": 0.92,
            "avg_stars": 2.7,
            "avg_destruction": 88.4,
            "std_destruction": 7.0,
            "p_town_hall": 0.80,
            "avg_troops_alive": 6.0,
            "avg_trap_damage": 150.0,
            "trap_trigger_rate": {},
            "damage_share_by_defense": {"wizard_tower": 0.4},
            "top_death_tiles": [],
            "score": 0.82,
            "replay": {
                "frames": [
                    {"t": 0.0, "troops": [["h1", "hog_rider", 3.0, 21.0, 1000]], "buildings": {}, "destroyed": [], "walls_down": 0},
                    {"t": 1.0, "troops": [["h1", "hog_rider", 12.0, 21.0, 900]], "buildings": {}, "destroyed": [], "walls_down": 0},
                ],
                "events": [],
                "traps": [],
            },
        },
    )

    _install_mock_models(
        monkeypatch,
        {
            "scout": lambda m, n: ScoutBriefing(key_threats=[], cc_coverage_note="Watch core."),
            "tactician": lambda m, n: TacticianOutput(plans=[plan_b], response_to_critic="Critic, test."),
            "critic": lambda m, n: CriticVerdict(
                verdict="accept",
                reason="good",
                message_to_tactician="Tactician, p_3star=0.78 avg_destruction=88.4%.",
                tweak_plan=None,
            ),
            "chief": lambda m, n: ChiefVerdict(
                verdict="approve",
                failed_rules=[],
                player_plan="Execute plan_b",
                callout_script=["0s: deploy hogs"],
            ),
        },
        [],
    )

    state = asyncio.run(battle_graph.run_battle(base=base))
    events = state["events"]

    scout_final = [e for e in events if e.agent == "scout"][-1]
    scout_ev = scout_final.data["evidence"]
    assert scout_ev["detector"] == "YOLO"
    assert isinstance(scout_ev["defense_counts"], dict) and scout_ev["total_defenses"] > 0

    tac_final = [e for e in events if e.agent == "tactician"][-1]
    tac_ev = tac_final.data["evidence"]
    assert tac_ev["army"] == {"hog_rider": 16}
    assert tac_ev["entry_sides"] == ["west"]
    assert len(tac_ev["spell_timings"]) == 2
    assert tac_ev["spell_timings"][0]["spell"] == "heal"

    critic_final = [e for e in events if e.agent == "critic"][-1]
    critic_ev = critic_final.data["evidence"]
    assert critic_ev["avg_destruction"] == 88.4
    assert critic_ev["p_3star"] == 0.78
    assert isinstance(critic_ev["pathing_traps"], int)
    assert isinstance(critic_ev["trap_zones_crossed"], int)
    assert critic_ev["verdict"] == "accept"

    chief_final = [e for e in events if e.agent == "chief"][-1]
    chief_ev = chief_final.data["evidence"]
    assert chief_ev["final_status"] == "APPROVED"
    assert len(chief_ev["rule_checks"]) >= 4
    assert all(isinstance(rc["passed"], bool) and rc["rule"] for rc in chief_ev["rule_checks"])




