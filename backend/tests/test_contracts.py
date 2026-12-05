"""Contract tests: shared formats and the one-model-per-agent rule."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.config import AGENT_MODELS, skill  # noqa: E402
from agents.schemas import CriticVerdict, Event, Plan, TacticianOutput  # noqa: E402
from simengine import load_json, load_stats, validate_plan  # noqa: E402


def test_example_plans_match_schema_and_simulator():
    base = load_json(ROOT / "examples" / "base.json")
    stats = load_stats()
    for name in ("plan_a", "plan_b", "plan_c"):
        p = Plan.model_validate(load_json(ROOT / "examples" / f"{name}.json"))
        assert validate_plan(base, p.to_sim(), stats) == []


def test_tactician_output_round_trip():
    raw = {"plans": [load_json(ROOT / "examples" / "plan_b.json")]}
    out = TacticianOutput.model_validate(raw)
    assert json.loads(out.model_dump_json())["plans"][0]["name"]


def test_critic_verdict_and_event():
    v = CriticVerdict(verdict="reject", reason="Mortar did 40% of damage")
    assert v.tweak_plan is None
    e = Event(t=1.0, agent="critic", kind="verdict", text="rejected")
    assert e.model_dump()["agent"] == "critic"


def test_every_agent_has_its_own_entry_and_skill():
    for agent in ("scout", "tactician", "critic", "economy", "chief"):
        assert agent in AGENT_MODELS
        assert len(skill(agent)) > 100


def test_critic_uses_a_different_provider_from_tactician():
    assert AGENT_MODELS["critic"]["provider"] != AGENT_MODELS["tactician"]["provider"]
