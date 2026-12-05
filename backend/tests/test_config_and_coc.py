"""Tests for agent model config, dependencies, demo data, and CoC API service."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

from agents import config as agent_config  # noqa: E402
from services import coc_api  # noqa: E402


def test_agent_model_defaults():
    assert agent_config.DEFAULTS == {
        "scout": {"provider": "google_genai", "model": "gemini-3.5-flash-lite"},
        "tactician": {"provider": "google_genai", "model": "gemini-3.5-flash-lite"},
        "critic": {"provider": "groq", "model": "openai/gpt-oss-120b"},
        "economy": {"provider": "groq", "model": "openai/gpt-oss-20b"},
        "chief": {"provider": "google_genai", "model": "gemini-3.5-flash-lite"},
    }


def test_agent_model_env_overrides(monkeypatch):
    monkeypatch.setenv("CRITIC_PROVIDER", "google_genai")
    monkeypatch.setenv("CRITIC_MODEL", "gemini-3.5-flash-lite")
    models = agent_config.agent_models()
    assert models["critic"] == {"provider": "google_genai", "model": "gemini-3.5-flash-lite"}


def test_get_model_instantiates_google_and_groq(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-google-key")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setitem(agent_config.AGENT_MODELS, "scout", agent_config.DEFAULTS["scout"])
    monkeypatch.setitem(agent_config.AGENT_MODELS, "critic", agent_config.DEFAULTS["critic"])
    agent_config.get_model.cache_clear()

    scout_model = agent_config.get_model("scout")
    critic_model = agent_config.get_model("critic")
    assert type(scout_model).__name__ == "ChatGoogleGenerativeAI"
    assert type(critic_model).__name__ == "ChatGroq"


def test_requirements_and_env_example():
    reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    req_names = {line.strip().split(">=")[0] for line in reqs if line.strip() and not line.strip().startswith("#")}
    assert "langchain-groq" in req_names
    assert "langchain-google-genai" in req_names
    assert "python-dotenv" in req_names
    assert "langchain-anthropic" not in req_names

    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "USE_MOCK_COC=true" in env_example
    assert "USE_YOLO=true" in env_example


def test_demo_data_files():
    player = json.loads((REPO_ROOT / "data" / "demo" / "player.json").read_text(encoding="utf-8"))
    assert player["town_hall"] == 16
    for troop in ("hog_rider", "giant", "barbarian", "balloon"):
        assert isinstance(player["troops"][troop], int) and player["troops"][troop] > 0
    for spell in ("heal", "rage", "freeze"):
        assert isinstance(player["spells"][spell], int) and player["spells"][spell] > 0

    war_windows = json.loads((REPO_ROOT / "data" / "demo" / "war_windows.json").read_text(encoding="utf-8"))
    assert war_windows == [{"start_hours": 48, "end_hours": 72}]


def test_coc_api_mock_mode(monkeypatch):
    monkeypatch.setenv("USE_MOCK_COC", "true")
    player = coc_api.get_player("abc123")
    assert player["tag"] == "#ABC123"
    assert player["town_hall"] == 16
    assert set(player["troops"]) >= {"hog_rider", "giant", "barbarian", "balloon"}
    assert set(player["spells"]) >= {"heal", "rage", "freeze"}

    windows = coc_api.get_war_windows("#CLAN")
    assert windows == [{"start_hours": 48, "end_hours": 72}]


def test_coc_api_live_mode_matches_mock_shape(monkeypatch):
    import coc

    monkeypatch.setenv("USE_MOCK_COC", "true")
    mock_player = coc_api.get_player("#2PP")
    mock_windows = coc_api.get_war_windows("#CLAN")

    fake_player = SimpleNamespace(
        tag="#2PP",
        name="Live Chief",
        town_hall=16,
        clan=SimpleNamespace(tag="#CLAN"),
        home_troops=[
            SimpleNamespace(name="Hog Rider", level=13, is_super_troop=False),
            SimpleNamespace(name="Giant", level=12, is_super_troop=False),
            SimpleNamespace(name="Barbarian", level=12, is_super_troop=False),
            SimpleNamespace(name="Balloon", level=11, is_super_troop=False),
            SimpleNamespace(name="Super Barbarian", level=12, is_super_troop=True),
        ],
        spells=[
            SimpleNamespace(name="Healing Spell", level=10),
            SimpleNamespace(name="Rage Spell", level=6),
            SimpleNamespace(name="Freeze Spell", level=7),
        ],
        heroes=[
            SimpleNamespace(name="Archer Queen", level=95, is_home_base=True),
            SimpleNamespace(name="Battle Machine", level=35, is_home_base=False),
        ],
    )
    fake_war = SimpleNamespace(
        state=coc.WarState.preparation,
        start_time=SimpleNamespace(seconds_until=48 * 3600),
        end_time=SimpleNamespace(seconds_until=72 * 3600),
    )

    class FakeClient:
        async def login_with_tokens(self, *tokens):
            self.tokens = tokens

        async def get_player(self, tag):
            assert tag == "#2PP"
            return fake_player

        async def get_current_war(self, clan_tag):
            assert clan_tag == "#CLAN"
            return fake_war

        async def close(self):
            return None

    monkeypatch.setattr(coc, "Client", FakeClient)
    monkeypatch.setenv("USE_MOCK_COC", "false")
    monkeypatch.setenv("COC_API_TOKEN", "dummy-token")

    live_player = coc_api.get_player("2pp")
    live_windows = coc_api.get_war_windows("clan")

    assert set(live_player.keys()) == set(mock_player.keys())
    assert live_player["tag"] == "#2PP"
    assert live_player["town_hall"] == 16
    assert live_player["troops"] == mock_player["troops"]
    assert live_player["spells"] == mock_player["spells"]
    assert live_player["heroes"] == {"archer_queen": 95}
    assert live_windows == mock_windows
    assert set(live_windows[0].keys()) == set(mock_windows[0].keys())


def test_coc_api_war_edge_cases(monkeypatch):
    import coc

    class NoWarClient:
        async def login_with_tokens(self, *tokens):
            return None

        async def get_current_war(self, clan_tag):
            return SimpleNamespace(state=coc.WarState.not_in_war)

        async def close(self):
            return None

    monkeypatch.setattr(coc, "Client", NoWarClient)
    monkeypatch.setenv("USE_MOCK_COC", "false")
    monkeypatch.setenv("COC_API_TOKEN", "dummy-token")
    assert coc_api.get_war_windows("#CLAN") == []

    class PrivateLogClient(NoWarClient):
        async def get_current_war(self, clan_tag):
            raise coc.PrivateWarLog(SimpleNamespace(status=403), "private")

    monkeypatch.setattr(coc, "Client", PrivateLogClient)
    assert coc_api.get_war_windows("#CLAN") == []
