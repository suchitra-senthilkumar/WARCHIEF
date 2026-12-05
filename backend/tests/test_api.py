"""httpx tests for backend/api/main.py endpoints, SSE streaming, and CORS."""
import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest
from sse_starlette.sse import AppStatus

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

from api import main as api_main  # noqa: E402
from agents.schemas import (  # noqa: E402
    ChiefVerdict,
    CriticVerdict,
    EconomyOutput,
    Event,
    Plan,
    ScoutBriefing,
    TacticianOutput,
    Threat,
    TrapZone,
    UpgradePriority,
)
from graphs import battle_graph, village_graph  # noqa: E402
from simengine import load_json  # noqa: E402


class FakeStructuredModel:
    def __init__(self, agent_name: str, handler):
        self.agent_name = agent_name
        self.handler = handler

    async def ainvoke(self, messages):
        return self.handler(messages)


class FakeChatModel:
    def __init__(self, agent_name: str, handler):
        self.agent_name = agent_name
        self.handler = handler

    def with_structured_output(self, schema):
        return FakeStructuredModel(self.agent_name, self.handler)


def _parse_sse_events(raw_text: str) -> list[Event]:
    events = []
    for line in raw_text.splitlines():
        if line.startswith("data:"):
            payload = line[len("data:"):].strip()
            if payload:
                events.append(Event.model_validate_json(payload))
    return events


@pytest.fixture(autouse=True)
def _reset_runs_and_sse():
    api_main.RUNS.clear()
    api_main.LATEST_APPROVED_PLAN = None
    AppStatus.should_exit = False
    AppStatus.should_exit_event = None
    yield
    api_main.RUNS.clear()
    api_main.LATEST_APPROVED_PLAN = None
    AppStatus.should_exit_event = None


def test_scout_endpoint_and_cors():
    expected_base = load_json(ROOT / "examples" / "base.json")

    async def _run():
        transport = httpx.ASGITransport(app=api_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            preflight = await client.options(
                "/api/scout",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "POST",
                },
            )
            assert preflight.status_code == 200
            assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"

            resp = await client.post(
                "/api/scout",
                files={"screenshot": ("base.png", b"\x89PNG\r\n\x1a\nfakepng", "image/png")},
                headers={"Origin": "http://localhost:5173"},
            )
            assert resp.status_code == 200
            assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
            body = resp.json()
            assert body["base"] == expected_base
            assert isinstance(body["confidence"], float)
            assert isinstance(body["transform"], dict)

    asyncio.run(_run())


def test_battle_run_sse_and_result(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    monkeypatch.setattr(battle_graph, "SIM_RUNS", 20)
    base = load_json(ROOT / "examples" / "base.json")
    plan_b = Plan.model_validate(load_json(ROOT / "examples" / "plan_b.json"))

    handlers = {
        "scout": lambda m: ScoutBriefing(
            key_threats=[Threat(id="wizard_tower", why="Splash defense")],
            air_threats=["air_defense"],
            ground_threats=["wizard_tower"],
            trap_zones=[TrapZone(x=14, y=19, likelihood=0.3)],
        ),
        "tactician": lambda m: TacticianOutput(plans=[plan_b]),
        "critic": lambda m: CriticVerdict(verdict="accept", reason="Strong", tweak_plan=None),
        "chief": lambda m: ChiefVerdict(
            verdict="approve",
            failed_rules=[],
            player_plan="Deploy hogs on left.",
            callout_script=["0s: deploy hogs"],
        ),
    }
    monkeypatch.setattr(battle_graph, "get_model", lambda a, temperature=0.2: FakeChatModel(a, handlers[a]))

    async def _run():
        transport = httpx.ASGITransport(app=api_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            start_resp = await client.post(
                "/api/battle/run",
                json={"base": base, "player_tag": "#DEMO0001"},
            )
            assert start_resp.status_code == 200
            run_id = start_resp.json()["run_id"]

            async with client.stream("GET", f"/api/runs/{run_id}/events") as sse_resp:
                assert sse_resp.status_code == 200
                raw_sse = (await sse_resp.aread()).decode("utf-8")

            events = _parse_sse_events(raw_sse)
            assert len(events) >= 4
            assert events[-1].kind == "final"

            await api_main.RUNS[run_id]["task"]
            status_resp = await client.get(f"/api/runs/{run_id}")
            assert status_resp.status_code == 200
            payload = status_resp.json()
            assert payload["status"] == "done"
            result = payload["result"]
            assert result["final_plan"]["name"] == plan_b.name
            assert len(result["plans"]) == 1
            assert len(result["summaries"]) == 1
            assert len(result["replays"]) == 1
            assert result["replay"]["frames"]
            assert result["replay"]["events"]

    asyncio.run(_run())


def test_village_run_sse_and_result(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    vs = json.loads((REPO_ROOT / "data" / "demo" / "village_state.json").read_text(encoding="utf-8"))

    handlers = {
        "economy": lambda m: EconomyOutput(
            priorities=[
                UpgradePriority(
                    upgrade="archer_queen", weight=10, reason="Queen", hero_war_conflict=True
                ),
                UpgradePriority(upgrade="inferno_tower", weight=9, reason="Defense"),
                UpgradePriority(upgrade="scattershot", weight=8, reason="Defense"),
                UpgradePriority(upgrade="x_bow", weight=7, reason="Defense"),
            ]
        ),
        "chief": lambda m: ChiefVerdict(
            verdict="approve",
            failed_rules=[],
            player_plan="Queen scheduled after war.",
            callout_script=["0h: start building", "72h: start archer_queen"],
        ),
    }
    monkeypatch.setattr(village_graph, "get_model", lambda a, temperature=0.2: FakeChatModel(a, handlers[a]))

    async def _run():
        transport = httpx.ASGITransport(app=api_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            start_resp = await client.post(
                "/api/village/run",
                json={"player_tag": "#DEMO0001", "village_state": vs},
            )
            assert start_resp.status_code == 200
            run_id = start_resp.json()["run_id"]

            async with client.stream("GET", f"/api/runs/{run_id}/events") as sse_resp:
                assert sse_resp.status_code == 200
                raw_sse = (await sse_resp.aread()).decode("utf-8")

            events = _parse_sse_events(raw_sse)
            assert len(events) >= 4
            assert events[-1].kind == "final"

            await api_main.RUNS[run_id]["task"]
            status_resp = await client.get(f"/api/runs/{run_id}")
            assert status_resp.status_code == 200
            payload = status_resp.json()
            assert payload["status"] == "done"
            schedule = payload["result"]["schedule"]
            by_name = {item["upgrade"]: item for item in schedule["scheduled"]}
            assert by_name["archer_queen"]["start_hours"] >= 72

    asyncio.run(_run())


def test_unknown_run_id_returns_404():
    async def _run():
        transport = httpx.ASGITransport(app=api_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r1 = await client.get("/api/runs/missing/events")
            r2 = await client.get("/api/runs/missing")
            assert r1.status_code == 404
            assert r2.status_code == 404

    asyncio.run(_run())
