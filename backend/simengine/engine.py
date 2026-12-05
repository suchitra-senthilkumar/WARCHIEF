"""
War Chief battle simulator engine.

A fast, headless, deterministic 2D tile simulator for Clash-style attacks.
Agents call it with plain dicts (JSON) and get plain dicts back.

Public API
----------
    load_stats(path=None)                     -> stats dict
    validate_plan(base, plan, stats)          -> list of error strings ([] = valid)
    simulate(base, plan, stats, seed, record) -> one battle result
    evaluate(base, plan, stats, runs, seed)   -> Monte Carlo summary + one replay
    compare(base, plans, stats, runs)         -> plans ranked by score

Model (simplified on purpose)
-----------------------------
- 44x44 tile grid. Buildings have a top-left tile (x, y) and a square size.
- Troops:   target preference ("defenses" or "any"), movement ("ground",
            "jump" = ignores walls, "air" = flies).
- Ground troops follow a distance field toward their target; walls cost
  extra, and a troop whose next tile is a live wall attacks the wall.
- Defenses: range, minimum range, air/ground, splash; stay on one target
  until it dies or leaves range.
- Traps:    hidden; placed per run from a weighted candidate list (the
            Scout's trap heatmap) unless the base lists known traps.
- Spells:   heal, rage, freeze (zones with a start time and duration).
- Score:    stars (50%, Town Hall, 100%) and destruction by building count.

All stats live in data/stats.json and are placeholders until replaced
with real game data.
"""

from __future__ import annotations

import heapq
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean, median, pstdev

GRID = 44
DT = 0.1
MAX_TIME = 180.0
FRAME_EVERY = 0.25
WALL_PENALTY = 6.0          # extra path cost for a tile with a live wall
DEPLOY_MARGIN = 1.0         # no-deploy border around every building, tiles
SQRT2 = math.sqrt(2.0)
NEIGHBOURS = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
              (-1, -1, SQRT2), (-1, 1, SQRT2), (1, -1, SQRT2), (1, 1, SQRT2)]

DATA_DIR = Path(__file__).parent / "data"


# =============================================================== loading
def load_stats(path: str | Path | None = None) -> dict:
    p = Path(path) if path else DATA_DIR / "stats.json"
    return json.loads(p.read_text())


def load_json(path: str | Path) -> dict:
    return json.loads(Path(path).read_text())


# ============================================================== entities
@dataclass
class Building:
    id: str
    type: str
    x: int
    y: int
    size: int
    hp: float
    is_defense: bool = False
    is_town_hall: bool = False
    dps: float = 0.0
    range: float = 0.0
    min_range: float = 0.0
    hits: str = "ground"          # "ground", "air" or "both"
    splash: float = 0.0
    max_hp: float = 0.0
    frozen_until: float = -1.0
    damage_dealt: float = 0.0
    destroyed_at: float | None = None
    current_target: "Troop | None" = None

    @property
    def cx(self) -> float:
        return self.x + self.size / 2

    @property
    def cy(self) -> float:
        return self.y + self.size / 2

    @property
    def alive(self) -> bool:
        return self.hp > 0

    def edge_dist(self, px: float, py: float) -> float:
        dx = max(abs(px - self.cx) - self.size / 2, 0.0)
        dy = max(abs(py - self.cy) - self.size / 2, 0.0)
        return math.hypot(dx, dy)

    def tiles(self):
        for i in range(self.x, self.x + self.size):
            for j in range(self.y, self.y + self.size):
                yield (i, j)

    def can_hit(self, troop: "Troop") -> bool:
        if self.hits == "both":
            return True
        return (self.hits == "air") == troop.is_air


@dataclass
class Trap:
    id: str
    type: str
    x: float
    y: float
    damage: float
    trigger_radius: float
    blast_radius: float
    hits: str
    triggered_at: float | None = None


@dataclass
class Troop:
    id: str
    type: str
    x: float
    y: float
    hp: float
    dps: float
    speed: float
    range: float
    target_pref: str
    movement: str
    max_hp: float = 0.0
    target: Building | None = None
    died_at: float | None = None

    @property
    def alive(self) -> bool:
        return self.hp > 0

    @property
    def is_air(self) -> bool:
        return self.movement == "air"


# ============================================================ validation
def validate_plan(base: dict, plan: dict, stats: dict) -> list[str]:
    """Hard rules the Chief can rely on. Returns [] when the plan is valid."""
    errors: list[str] = []
    troops, spells = stats["troops"], stats["spells"]
    buildings = _make_buildings(base, stats)

    housing = 0
    for i, d in enumerate(plan.get("deployments", [])):
        t = d.get("troop")
        if t not in troops:
            errors.append(f"deployment {i}: unknown troop '{t}'")
            continue
        if d.get("count", 0) <= 0:
            errors.append(f"deployment {i}: count must be positive")
        housing += troops[t]["housing"] * d.get("count", 0)
        x, y = d.get("x", -1), d.get("y", -1)
        if not (0 <= x < GRID and 0 <= y < GRID):
            errors.append(f"deployment {i}: point ({x}, {y}) is off the grid")
            continue
        for b in buildings:
            if b.edge_dist(x, y) < DEPLOY_MARGIN:
                errors.append(f"deployment {i}: point ({x}, {y}) is inside the "
                              f"no-deploy zone of {b.id}")
                break
        if d.get("at", 0) < 0:
            errors.append(f"deployment {i}: 'at' must be >= 0")

    spell_space = 0
    for i, s in enumerate(plan.get("spells", [])):
        k = s.get("spell")
        if k not in spells:
            errors.append(f"spell {i}: unknown spell '{k}'")
            continue
        spell_space += spells[k]["housing"]
        if not (0 <= s.get("x", -1) < GRID and 0 <= s.get("y", -1) < GRID):
            errors.append(f"spell {i}: target is off the grid")
        if s.get("at", 0) < 0:
            errors.append(f"spell {i}: 'at' must be >= 0")

    cap = plan.get("camp_capacity") or base.get("camp_capacity")
    if cap is not None and housing > cap:
        errors.append(f"army uses {housing} housing space, capacity is {cap}")
    scap = plan.get("spell_capacity") or base.get("spell_capacity")
    if scap is not None and spell_space > scap:
        errors.append(f"spells use {spell_space} space, capacity is {scap}")
    if not plan.get("deployments"):
        errors.append("plan has no deployments")
    return errors


# ============================================================ base setup
def _make_buildings(base: dict, stats: dict) -> list[Building]:
    out = []
    for i, b in enumerate(base["buildings"]):
        st = {**stats["buildings"].get(b["type"], {}), **b}
        if "hp" not in st:
            raise ValueError(f"no hp for building type '{b['type']}'")
        out.append(Building(
            id=b.get("id", f"{b['type']}_{i}"),
            type=b["type"],
            x=int(b["x"]), y=int(b["y"]),
            size=int(st.get("size", 3)),
            hp=float(st["hp"]),
            max_hp=float(st["hp"]),
            is_defense=bool(st.get("is_defense", False)),
            is_town_hall=bool(st.get("is_town_hall", False)),
            dps=float(st.get("dps", 0)),
            range=float(st.get("range", 0)),
            min_range=float(st.get("min_range", 0)),
            hits=st.get("hits", "ground"),
            splash=float(st.get("splash", 0)),
        ))
    return out


def _place_traps(base: dict, stats: dict, rng: random.Random) -> list[Trap]:
    traps: list[Trap] = []
    for t in base.get("known_traps", []):
        traps.append(_trap(t["type"], t["x"], t["y"], stats, len(traps)))
    counts = base.get("trap_counts", {})
    cands = base.get("trap_candidates", {})
    for ttype, n in counts.items():
        pool = list(cands.get(ttype, []))
        for _ in range(min(n, len(pool))):
            weights = [c.get("w", 1.0) for c in pool]
            idx = rng.choices(range(len(pool)), weights=weights)[0]
            c = pool.pop(idx)
            traps.append(_trap(ttype, c["x"], c["y"], stats, len(traps)))
    return traps


def _trap(ttype, x, y, stats, n) -> Trap:
    s = stats["traps"][ttype]
    return Trap(id=f"{ttype}_{n}", type=ttype, x=x + 0.5, y=y + 0.5,
                damage=s["damage"], trigger_radius=s["trigger_radius"],
                blast_radius=s["blast_radius"], hits=s["hits"])


# ========================================================= path fields
class FieldCache:
    """Distance fields per (target building, set of live walls).
    Shared across Monte Carlo runs of the same base, which keeps it fast."""

    def __init__(self):
        self._cache: dict = {}

    def get(self, target: Building, walls: dict) -> list[list[float]]:
        key = (target.id, frozenset(walls))
        f = self._cache.get(key)
        if f is None:
            f = _dijkstra(target, walls)
            self._cache[key] = f
        return f


def _dijkstra(target: Building, walls: dict) -> list[list[float]]:
    inf = float("inf")
    dist = [[inf] * GRID for _ in range(GRID)]
    heap = []
    for (i, j) in target.tiles():
        if 0 <= i < GRID and 0 <= j < GRID:
            dist[i][j] = 0.0
            heap.append((0.0, i, j))
    heapq.heapify(heap)
    while heap:
        d, i, j = heapq.heappop(heap)
        if d > dist[i][j]:
            continue
        for di, dj, step in NEIGHBOURS:
            ni, nj = i + di, j + dj
            if not (0 <= ni < GRID and 0 <= nj < GRID):
                continue
            cost = step + (WALL_PENALTY if (ni, nj) in walls else 0.0)
            nd = d + cost
            if nd < dist[ni][nj]:
                dist[ni][nj] = nd
                heapq.heappush(heap, (nd, ni, nj))
    return dist


# ============================================================ simulate
def simulate(base: dict, plan: dict, stats: dict | None = None,
             seed: int = 0, record: bool = False,
             field_cache: FieldCache | None = None) -> dict:
    """Run one battle. Returns a JSON-serialisable result dict."""
    stats = stats or load_stats()
    rng = random.Random(seed)
    fields = field_cache or FieldCache()

    buildings = _make_buildings(base, stats)
    by_id = {b.id: b for b in buildings}
    wall_hp = float(base.get("wall_hp", stats["walls"]["hp"]))
    walls: dict[tuple[int, int], float] = {
        (int(w[0]), int(w[1])): wall_hp for w in base.get("walls", [])}
    traps = _place_traps(base, stats, rng)

    pending = []                      # troops waiting for their deploy time
    for d in plan.get("deployments", []):
        ts = stats["troops"][d["troop"]]
        spread = d.get("spread", 1.0)
        for k in range(d["count"]):
            pending.append((d.get("at", 0.0), Troop(
                id=f"{d['troop']}_{len(pending)}", type=d["troop"],
                x=d["x"] + rng.uniform(-spread, spread),
                y=d["y"] + rng.uniform(-spread, spread),
                hp=ts["hp"], max_hp=ts["hp"], dps=ts["dps"],
                speed=ts["speed"], range=ts["range"],
                target_pref=ts["target"], movement=ts["movement"])))
    pending.sort(key=lambda p: p[0])

    spells = []
    for s in plan.get("spells", []):
        ss = stats["spells"][s["spell"]]
        spells.append({**ss, **s, "radius": s.get("radius", ss["radius"]),
                       "duration": s.get("duration", ss["duration"])})

    troops: list[Troop] = []
    defenders: list[Troop] = []
    cc_building = next((b for b in buildings if b.type == "clan_castle"), None)
    cc_triggered = False
    cc_trigger_radius = float(cc_building.range) if (cc_building and cc_building.range > 0) else 12.0

    events: list[dict] = []
    frames: list[dict] = []
    deaths: list[tuple[float, float]] = []
    trap_damage = 0.0
    cast_logged: set[int] = set()
    walls_version = 0
    local_fields: dict = {}
    troop_paths: dict[str, list[list[float]]] = {}
    window_shots: dict[tuple[str, str], None] = {}
    window_attacks: dict[tuple[str, str], None] = {}
    next_frame = 0.0
    t = 0.0

    def live_buildings():
        return [b for b in buildings if b.alive]

    while t <= MAX_TIME:
        # ---- deploy
        while pending and pending[0][0] <= t + 1e-9:
            _, tr = pending.pop(0)
            tr.x = min(max(tr.x, 0.0), GRID - 0.01)
            tr.y = min(max(tr.y, 0.0), GRID - 0.01)
            troops.append(tr)
            events.append({"t": round(t, 1), "type": "deploy", "troop": tr.id,
                           "x": round(tr.x, 2), "y": round(tr.y, 2)})

        alive_troops = [tr for tr in troops if tr.alive]
        if not live_buildings():
            break
        if not alive_troops and not pending:
            break

        # ---- spells: compute per-troop multipliers for this step
        rage_mult: dict[str, tuple[float, float]] = {}
        for idx, s in enumerate(spells):
            active = s["at"] <= t < s["at"] + s["duration"]
            if not active:
                continue
            if idx not in cast_logged:
                cast_logged.add(idx)
                events.append({"t": round(t, 1), "type": "spell",
                               "spell": s["spell"], "x": s["x"], "y": s["y"],
                               "radius": s["radius"], "duration": s["duration"]})
            for tr in alive_troops:
                if math.hypot(tr.x - s["x"], tr.y - s["y"]) > s["radius"]:
                    continue
                if s["spell"] == "heal":
                    tr.hp = min(tr.max_hp, tr.hp + s["heal_per_sec"] * DT)
                elif s["spell"] == "rage":
                    rage_mult[tr.id] = (s["dps_mult"], s["speed_mult"])
            if s["spell"] == "freeze":
                for b in buildings:
                    if b.is_defense and math.hypot(b.cx - s["x"], b.cy - s["y"]) <= s["radius"]:
                        b.frozen_until = max(b.frozen_until, s["at"] + s["duration"])

        # ---- troops act
        for tr in alive_troops:
            dmult, smult = rage_mult.get(tr.id, (1.0, 1.0))
            if tr.target is None or not tr.target.alive:
                tr.target = _pick_target(tr, live_buildings())
                if tr.target is None:
                    continue
            tgt = tr.target
            if tgt.edge_dist(tr.x, tr.y) <= tr.range:
                window_attacks[(tr.id, tgt.id)] = None
                _damage_building(tgt, tr.dps * dmult * DT, t, events)
                continue

            step = tr.speed * smult * DT
            if tr.movement in ("air", "jump"):
                _move_towards(tr, tgt.cx, tgt.cy, step)
            else:
                fkey = (tgt.id, walls_version)
                field_ = local_fields.get(fkey)
                if field_ is None:
                    field_ = local_fields[fkey] = fields.get(tgt, walls)
                ci, cj = int(tr.x), int(tr.y)
                best, bi, bj = field_[ci][cj], ci, cj
                for di, dj, _ in NEIGHBOURS:
                    ni, nj = ci + di, cj + dj
                    if 0 <= ni < GRID and 0 <= nj < GRID and field_[ni][nj] < best:
                        best, bi, bj = field_[ni][nj], ni, nj
                if (bi, bj) in walls:                      # wall in the way
                    walls[(bi, bj)] -= tr.dps * dmult * DT
                    if walls[(bi, bj)] <= 0:
                        del walls[(bi, bj)]
                        walls_version += 1
                        events.append({"t": round(t, 1), "type": "wall_down",
                                       "x": bi, "y": bj})
                else:
                    _move_towards(tr, bi + 0.5, bj + 0.5, step)

            # traps
            for trap in traps:
                if trap.triggered_at is not None:
                    continue
                if (trap.hits == "air") != tr.is_air:
                    continue
                if math.hypot(tr.x - trap.x, tr.y - trap.y) <= trap.trigger_radius:
                    trap.triggered_at = t
                    hit = 0
                    for other in alive_troops:
                        if other.alive and (trap.hits == "air") == other.is_air and \
                                math.hypot(other.x - trap.x, other.y - trap.y) <= trap.blast_radius:
                            other.hp -= trap.damage
                            trap_damage += trap.damage
                            hit += 1
                    events.append({"t": round(t, 2), "type": "trap",
                                   "trap": trap.type, "x": trap.x, "y": trap.y,
                                   "troops_hit": hit})

        # ---- Clan Castle defenders spawn & act
        if cc_building is not None and not cc_triggered and cc_building.alive:
            if any(math.hypot(tr.x - cc_building.cx, tr.y - cc_building.cy) <= cc_trigger_radius for tr in alive_troops):
                cc_triggered = True
                cc_specs = base.get("cc_troops") or [{"troop": "cc_guard", "count": 3}]
                for spec in cc_specs:
                    dkind = spec.get("troop", "cc_guard")
                    dcount = int(spec.get("count", 1))
                    tstat = stats["troops"].get(dkind, {})
                    for k in range(dcount):
                        angle = (2.0 * math.pi * k) / max(1, dcount)
                        defenders.append(
                            Troop(
                                id=f"cc_{dkind}_{len(defenders)}",
                                type=dkind,
                                x=cc_building.cx + 0.6 * math.cos(angle),
                                y=cc_building.cy + 0.6 * math.sin(angle),
                                hp=float(tstat.get("hp", 350)),
                                max_hp=float(tstat.get("hp", 350)),
                                dps=float(tstat.get("dps", 65)),
                                speed=float(tstat.get("speed", 2.0)),
                                range=float(tstat.get("range", 2.5)),
                                target_pref="any",
                                movement=str(tstat.get("movement", "ground")),
                            )
                        )
                events.append({
                    "t": round(t, 2),
                    "type": "cc_trigger",
                    "x": round(cc_building.cx, 2),
                    "y": round(cc_building.cy, 2),
                    "count": len(defenders),
                })

        for df in defenders:
            if not df.alive:
                continue
            live_attackers = [tr for tr in troops if tr.alive]
            if not live_attackers:
                break
            closest = min(live_attackers, key=lambda tr: math.hypot(tr.x - df.x, tr.y - df.y))
            dist = math.hypot(closest.x - df.x, closest.y - df.y)
            if dist <= df.range:
                window_attacks[(df.id, closest.id)] = None
                closest.hp -= df.dps * DT
            else:
                _move_towards(df, closest.x, closest.y, df.speed * DT)

        # ---- defenses act
        for b in buildings:
            if not (b.alive and b.is_defense) or t < b.frozen_until:
                continue
            cur = b.current_target
            if cur is None or not cur.alive or not _in_band(b, cur):
                cands = [tr for tr in troops if tr.alive and b.can_hit(tr)
                         and _in_band(b, tr)]
                b.current_target = cur = (
                    min(cands, key=lambda tr: b.edge_dist(tr.x, tr.y)) if cands else None)
            if cur is None:
                continue
            window_shots[(b.id, cur.id)] = None
            dmg = b.dps * DT
            if b.splash > 0:
                for tr in troops:
                    if tr.alive and b.can_hit(tr) and \
                            math.hypot(tr.x - cur.x, tr.y - cur.y) <= b.splash:
                        tr.hp -= dmg
                        b.damage_dealt += dmg
            else:
                cur.hp -= dmg
                b.damage_dealt += dmg

        # ---- deaths
        for tr in troops:
            if tr.hp <= 0 and tr.died_at is None:
                tr.died_at = t
                deaths.append((round(tr.x, 1), round(tr.y, 1)))
                events.append({"t": round(t, 1), "type": "troop_down",
                               "troop": tr.id, "x": round(tr.x, 2), "y": round(tr.y, 2)})

        # ---- track paths & frames for the viewer (every 0.25 s)
        if record:
            for tr in troops:
                if tr.alive:
                    pts = troop_paths.setdefault(tr.id, [])
                    px, py = round(tr.x, 2), round(tr.y, 2)
                    if not pts or abs(pts[-1][0] - px) + abs(pts[-1][1] - py) >= 0.3:
                        pts.append([px, py])

        if record and t + 1e-9 >= next_frame:
            frames.append({
                "t": round(next_frame, 2),
                "troops": [[tr.id, tr.type, round(tr.x, 2), round(tr.y, 2),
                            round(max(tr.hp, 0) / tr.max_hp, 2)]
                           for tr in troops if tr.alive],
                "defenders": [[df.id, df.type, round(df.x, 2), round(df.y, 2),
                               round(max(df.hp, 0) / df.max_hp, 2)]
                              for df in defenders if df.alive],
                "shots": [[bid, tid] for bid, tid in window_shots],
                "attacks": [[aid, tid] for aid, tid in window_attacks],
                "paths": {tr.id: troop_paths[tr.id][-12:]
                          for tr in troops if tr.alive and tr.id in troop_paths},
                "buildings": {b.id: round(b.hp / b.max_hp, 2)
                              for b in buildings if b.alive and b.hp < b.max_hp},
                "destroyed": [b.id for b in buildings if not b.alive],
                "walls_down": len(base.get("walls", [])) - len(walls),
            })
            window_shots.clear()
            window_attacks.clear()
            next_frame += FRAME_EVERY
        t += DT

    destroyed = sum(1 for b in buildings if not b.alive)
    pct = 100.0 * destroyed / len(buildings)
    th_down = any(b.is_town_hall and not b.alive for b in buildings)
    stars = int(pct >= 50) + int(th_down) + int(destroyed == len(buildings))
    result = {
        "plan": plan.get("name", "plan"),
        "seed": seed,
        "stars": stars,
        "destruction": round(pct, 1),
        "town_hall_destroyed": th_down,
        "duration": round(min(t, MAX_TIME), 1),
        "troops_deployed": len(troops),
        "troops_alive": sum(1 for tr in troops if tr.alive),
        "traps": [{"id": tp.id, "type": tp.type, "x": tp.x, "y": tp.y,
                   "triggered_at": None if tp.triggered_at is None else round(tp.triggered_at, 1)}
                  for tp in traps],
        "trap_damage": round(trap_damage),
        "damage_by_defense": {b.id: round(b.damage_dealt) for b in buildings if b.is_defense},
        "destroyed_at": {b.id: round(b.destroyed_at, 1) for b in buildings if b.destroyed_at is not None},
        "deaths": deaths,
        "events": events,
    }
    if record:
        result["frames"] = frames
        result["paths"] = troop_paths
    return result


def _pick_target(tr: Troop, live: list[Building]) -> Building | None:
    if not live:
        return None
    pool = live
    if tr.target_pref == "defenses":
        defs = [b for b in live if b.is_defense]
        pool = defs or live
    return min(pool, key=lambda b: b.edge_dist(tr.x, tr.y))


def _in_band(b: Building, tr: Troop) -> bool:
    d = b.edge_dist(tr.x, tr.y)
    return b.min_range <= d <= b.range


def _move_towards(tr: Troop, tx: float, ty: float, step: float) -> None:
    dx, dy = tx - tr.x, ty - tr.y
    d = math.hypot(dx, dy)
    if d <= 1e-9:
        return
    s = min(step, d)
    tr.x += dx / d * s
    tr.y += dy / d * s


def _damage_building(b: Building, dmg: float, t: float, events: list) -> None:
    if not b.alive:
        return
    b.hp -= dmg
    if b.hp <= 0:
        b.destroyed_at = t
        events.append({"t": round(t, 1), "type": "destroyed", "building": b.id})


# ========================================================== Monte Carlo
def evaluate(base: dict, plan: dict, stats: dict | None = None,
             runs: int = 200, seed: int = 0, with_replay: bool = True) -> dict:
    """Run many battles with different hidden-trap placements.
    Returns the numbers the Critic agent reasons about."""
    stats = stats or load_stats()
    errors = validate_plan(base, plan, stats)
    if errors:
        return {"plan": plan.get("name", "plan"), "valid": False, "errors": errors}

    cache = FieldCache()
    results = [simulate(base, plan, stats, seed=seed + i, field_cache=cache)
               for i in range(runs)]

    pcts = [r["destruction"] for r in results]
    dmg_total: dict[str, float] = {}
    for r in results:
        for k, v in r["damage_by_defense"].items():
            dmg_total[k] = dmg_total.get(k, 0) + v
    all_dmg = sum(dmg_total.values()) or 1.0
    trap_placed: dict[str, int] = {}
    trap_trigger: dict[str, int] = {}
    for r in results:
        for tp in r["traps"]:
            trap_placed[tp["type"]] = trap_placed.get(tp["type"], 0) + 1
            if tp["triggered_at"] is not None:
                trap_trigger[tp["type"]] = trap_trigger.get(tp["type"], 0) + 1

    death_tiles: dict[tuple[int, int], int] = {}
    for r in results:
        for (x, y) in r["deaths"]:
            k = (int(x), int(y))
            death_tiles[k] = death_tiles.get(k, 0) + 1

    summary = {
        "plan": plan.get("name", "plan"),
        "valid": True,
        "runs": runs,
        "p_3star": round(sum(r["stars"] == 3 for r in results) / runs, 3),
        "p_2star_plus": round(sum(r["stars"] >= 2 for r in results) / runs, 3),
        "avg_stars": round(mean(r["stars"] for r in results), 2),
        "avg_destruction": round(mean(pcts), 1),
        "std_destruction": round(pstdev(pcts), 1),
        "p_town_hall": round(sum(r["town_hall_destroyed"] for r in results) / runs, 3),
        "avg_troops_alive": round(mean(r["troops_alive"] for r in results), 2),
        "avg_trap_damage": round(mean(r["trap_damage"] for r in results)),
        "trap_trigger_rate": {k: round(trap_trigger.get(k, 0) / n, 3)
                              for k, n in trap_placed.items()},
        "damage_share_by_defense": dict(sorted(
            ((k, round(v / all_dmg, 3)) for k, v in dmg_total.items()),
            key=lambda kv: -kv[1])),
        "top_death_tiles": [{"x": k[0], "y": k[1], "deaths": v} for k, v in
                            sorted(death_tiles.items(), key=lambda kv: -kv[1])[:5]],
    }
    summary["score"] = plan_score(summary)

    if with_replay:
        med = median(pcts)
        rep_seed = min(results, key=lambda r: abs(r["destruction"] - med))["seed"]
        summary["replay"] = simulate(base, plan, stats, seed=rep_seed,
                                     record=True, field_cache=cache)
    return summary


def plan_score(s: dict, w=(0.4, 0.4, 0.2)) -> float:
    """Simple score the Critic can rank by: destruction, 3-star odds, survivors.
    Tune the weights on your labelled bases."""
    return round(w[0] * s["avg_destruction"] / 100 + w[1] * s["p_3star"]
                 + w[2] * min(1.0, s["p_town_hall"]), 4)


def compare(base: dict, plans: list[dict], stats: dict | None = None,
            runs: int = 200, seed: int = 0) -> list[dict]:
    """Evaluate several plans on the same trap draws and rank them."""
    stats = stats or load_stats()
    out = [evaluate(base, p, stats, runs=runs, seed=seed, with_replay=False)
           for p in plans]
    return sorted(out, key=lambda s: -(s.get("score") or -1))
