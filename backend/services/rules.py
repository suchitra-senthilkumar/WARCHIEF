"""Town Hall building count and level rules from third_party/base_validator."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
RULESETS_DIR = REPO_ROOT / "third_party" / "base_validator" / "rulesets"

_ALIASES: dict[str, str] = {
    "walls": "wall",
    "builder_hut": "builders_hut",
    "bob_hut": "bobs_hut",
    "xbow": "x_bow",
}


def _normalize_key(name: str) -> str:
    return (
        name.strip()
        .lower()
        .replace("'", "")
        .replace(".", "")
        .replace("-", "_")
        .replace(" ", "_")
    )


@lru_cache(maxsize=1)
def load_ruleset() -> dict[str, Any]:
    """Load the active ruleset referenced by rulesets/current.json."""
    current = json.loads((RULESETS_DIR / "current.json").read_text(encoding="utf-8"))
    ruleset_path = RULESETS_DIR / current["ruleset"]
    return json.loads(ruleset_path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _name_lookup() -> dict[str, str]:
    ruleset = load_ruleset()
    table: dict[str, str] = dict(_ALIASES)
    for key, obj in ruleset.get("objects", {}).items():
        table[_normalize_key(key)] = key
        display = obj.get("name")
        if display:
            table[_normalize_key(display)] = key
    return table


def resolve_building_key(building_type: str) -> str | None:
    """Map a stats.json key or display name to its ruleset object key."""
    if not building_type:
        return None
    norm = _normalize_key(building_type)
    return _name_lookup().get(norm)


def max_count(town_hall: int, building_type: str) -> int | None:
    """Maximum allowed count of `building_type` at `town_hall`, or None if unknown."""
    key = resolve_building_key(building_type)
    if key is None:
        return None
    ruleset = load_ruleset()
    th_entry = ruleset.get("town_halls", {}).get(str(int(town_hall)))
    if not th_entry:
        return None
    limits = th_entry.get("limits", {})
    return limits.get(key)


def max_level(town_hall: int, building_type: str) -> int | None:
    """Maximum allowed level of `building_type` at `town_hall`, or None if unknown."""
    key = resolve_building_key(building_type)
    if key is None:
        return None
    ruleset = load_ruleset()
    obj = ruleset.get("objects", {}).get(key)
    if not obj:
        return None
    return obj.get("max_levels", {}).get(str(int(town_hall)))


def infer_town_hall(base: dict, fallback_th: int | None = None) -> int:
    """Determine Town Hall level from base metadata, town_hall building level, or fallback."""
    if base.get("town_hall") is not None:
        return int(base["town_hall"])
    for b in base.get("buildings", []):
        if resolve_building_key(b.get("type", "")) == "town_hall" and b.get("level") is not None:
            return int(b["level"])
    if fallback_th is not None:
        return int(fallback_th)
    ruleset = load_ruleset()
    th_keys = [int(k) for k in ruleset.get("town_halls", {})]
    return max(th_keys) if th_keys else 16


def check_base_counts(base: dict, town_hall: int | None = None) -> list[dict[str, Any]]:
    """Return violations for any building/wall/trap type whose count exceeds max_count."""
    th = infer_town_hall(base, fallback_th=town_hall)
    by_type: dict[str, list[str]] = {}
    for b in base.get("buildings", []):
        btype = b.get("type", "")
        bid = b.get("id", btype or "unknown")
        key = resolve_building_key(btype) or _normalize_key(btype)
        by_type.setdefault(key, []).append(bid)

    violations: list[dict[str, Any]] = []
    for key, ids in by_type.items():
        limit = max_count(th, key)
        if limit is not None and len(ids) > limit:
            violations.append({
                "type": key,
                "town_hall": th,
                "count": len(ids),
                "max_count": limit,
                "ids": ids,
            })

    walls = base.get("walls", [])
    if walls:
        wall_limit = max_count(th, "wall")
        if wall_limit is not None and len(walls) > wall_limit:
            violations.append({
                "type": "wall",
                "town_hall": th,
                "count": len(walls),
                "max_count": wall_limit,
                "ids": [],
            })

    for trap_type, cnt in (base.get("trap_counts") or {}).items():
        limit = max_count(th, trap_type)
        if limit is not None and int(cnt) > limit:
            violations.append({
                "type": resolve_building_key(trap_type) or trap_type,
                "town_hall": th,
                "count": int(cnt),
                "max_count": limit,
                "ids": [],
            })

    return violations


def check_base_levels(base: dict, town_hall: int | None = None) -> list[dict[str, Any]]:
    """Return violations for any building whose declared level exceeds max_level."""
    th = infer_town_hall(base, fallback_th=town_hall)
    violations: list[dict[str, Any]] = []
    for b in base.get("buildings", []):
        lvl = b.get("level")
        if lvl is None:
            continue
        btype = b.get("type", "")
        limit = max_level(th, btype)
        if limit is not None and int(lvl) > limit:
            violations.append({
                "id": b.get("id", btype),
                "type": resolve_building_key(btype) or btype,
                "town_hall": th,
                "level": int(lvl),
                "max_level": limit,
            })
    return violations
