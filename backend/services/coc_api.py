"""Clash of Clans API client with mock fallback for local/demo runs."""
from __future__ import annotations

import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
DEMO_DIR = REPO_ROOT / "data" / "demo"

load_dotenv(BACKEND_DIR / ".env")
load_dotenv()

_SPELL_ALIASES = {
    "healing_spell": "heal",
    "rage_spell": "rage",
    "freeze_spell": "freeze",
}


def _use_mock() -> bool:
    return os.getenv("USE_MOCK_COC", "false").strip().lower() in {"1", "true", "yes", "on"}


def _normalize_tag(tag: str) -> str:
    cleaned = tag.strip().upper()
    if not cleaned:
        return cleaned
    return cleaned if cleaned.startswith("#") else f"#{cleaned}"


def _snake_case(name: str) -> str:
    return name.strip().lower().replace(".", "").replace("-", "_").replace(" ", "_")


def _normalize_spell_name(name: str) -> str:
    key = _snake_case(name)
    if key in _SPELL_ALIASES:
        return _SPELL_ALIASES[key]
    return key[:-6] if key.endswith("_spell") else key


def _player_to_dict(player) -> dict:
    """Convert a coc.Player into the shared player dict shape."""
    troops = {
        _snake_case(t.name): int(t.level)
        for t in getattr(player, "home_troops", [])
        if getattr(t, "level", 0) > 0 and not getattr(t, "is_super_troop", False)
    }
    spells = {
        _normalize_spell_name(s.name): int(s.level)
        for s in getattr(player, "spells", [])
        if getattr(s, "level", 0) > 0
    }
    heroes = {
        _snake_case(h.name): int(h.level)
        for h in getattr(player, "heroes", [])
        if getattr(h, "level", 0) > 0 and getattr(h, "is_home_base", True)
    }
    clan = getattr(player, "clan", None)
    return {
        "tag": getattr(player, "tag", ""),
        "name": getattr(player, "name", ""),
        "town_hall": int(getattr(player, "town_hall", 0)),
        "clan_tag": getattr(clan, "tag", None) if clan is not None else None,
        "troops": troops,
        "spells": spells,
        "heroes": heroes,
    }


def _war_to_windows(war) -> list[dict]:
    """Convert a coc.ClanWar into [{start_hours, end_hours}]."""
    if war is None:
        return []
    state = getattr(getattr(war, "state", None), "value", getattr(war, "state", None))
    if state in ("notInWar", "warEnded"):
        return []
    start_time = getattr(war, "start_time", None)
    end_time = getattr(war, "end_time", None)
    if start_time is None or end_time is None:
        return []
    end_hours = round(end_time.seconds_until / 3600.0, 2)
    if end_hours <= 0:
        return []
    start_hours = max(0.0, round(start_time.seconds_until / 3600.0, 2))
    return [{"start_hours": start_hours, "end_hours": end_hours}]


async def _create_logged_in_client():
    import coc

    client = coc.Client()
    token = os.getenv("COC_API_TOKEN", "").strip()
    email = os.getenv("COC_EMAIL", "").strip()
    password = os.getenv("COC_PASSWORD", "").strip()
    try:
        if token:
            tokens = [t.strip() for t in token.split(",") if t.strip()]
            await client.login_with_tokens(*tokens)
        elif email and password:
            await client.login(email, password)
        else:
            raise RuntimeError(
                "Clash of Clans credentials missing: set USE_MOCK_COC=true "
                "or configure COC_EMAIL/COC_PASSWORD or COC_API_TOKEN."
            )
    except Exception:
        await client.close()
        raise
    return client


async def aget_player(tag: str) -> dict:
    """Async fetch of player troops, spells, heroes, and Town Hall level."""
    if _use_mock():
        data = json.loads((DEMO_DIR / "player.json").read_text(encoding="utf-8"))
        if tag:
            data["tag"] = _normalize_tag(tag)
        return data

    client = await _create_logged_in_client()
    try:
        player = await client.get_player(_normalize_tag(tag))
        return _player_to_dict(player)
    finally:
        await client.close()


async def aget_war_windows(clan_tag: str) -> list[dict]:
    """Async fetch of upcoming/active war windows as [{start_hours, end_hours}]."""
    if _use_mock():
        return json.loads((DEMO_DIR / "war_windows.json").read_text(encoding="utf-8"))

    import coc

    client = await _create_logged_in_client()
    try:
        try:
            war = await client.get_current_war(_normalize_tag(clan_tag))
        except coc.PrivateWarLog:
            return []
        return _war_to_windows(war)
    finally:
        await client.close()


def _run_async(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def get_player(tag: str) -> dict:
    """Fetch player troops, spells, heroes, and Town Hall level."""
    return _run_async(aget_player(tag))


def get_war_windows(clan_tag: str) -> list[dict]:
    """Fetch upcoming/active war windows as [{start_hours, end_hours}]."""
    return _run_async(aget_war_windows(clan_tag))
