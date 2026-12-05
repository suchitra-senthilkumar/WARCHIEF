# War Chief simulator engine

A fast, headless, deterministic battle simulator for Clash-style attacks.
Your agents send it a **base** and a **plan** as JSON; it returns stars,
destruction, three-star odds, what killed the army, and a replay the viewer
can animate. Pure Python 3.10+, no dependencies.

> **All stats in `simengine/data/stats.json` are placeholders.** Replace them
> with real values for your Town Hall level before quoting any result.

## Quick start

```bash
python -m simengine.cli examples/base.json examples/plan_a.json examples/plan_b.json examples/plan_c.json \
    --runs 200 --replay-out replay.json
python tests/test_engine.py          # 10 tests
```

Sample output (placeholder stats, ~15 s for 3 plans × 200 runs):

```
plan                                3-star   avg %     TH   alive   score
B: hog riders + heal + freeze          70%    81.2    70%     6.1   0.742
C: giants + barbarians + rage          35%    76.4    48%     1.7   0.543
A: hog riders only                      7%    31.9     7%     0.5   0.170
```

## Use it from an agent

```python
from simengine import load_stats, validate_plan, evaluate, simulate, compare

stats = load_stats()                       # or load_stats("my_real_stats.json")

errors = validate_plan(base, plan, stats)  # Chief: hard rules, [] = valid
summary = evaluate(base, plan, stats, runs=100)   # Critic: Monte Carlo
ranked = compare(base, [plan_a, plan_b], stats)   # Critic: rank plans
one = simulate(base, plan, stats, seed=3, record=True)  # one replay
```

Wrap `evaluate` as the Critic's tool, e.g. `simulate_plan(plan_json) -> summary`.
Feed the model the summary **without** the big `replay` key (drop it before
sending; keep it for the viewer).

### What `evaluate` returns (the Critic's evidence)

| key | meaning |
|---|---|
| `valid`, `errors` | plan rejected before simulating if it breaks a rule |
| `p_3star`, `p_2star_plus`, `avg_stars` | odds over all runs |
| `avg_destruction`, `std_destruction` | % of buildings destroyed |
| `p_town_hall` | how often the Town Hall falls |
| `avg_troops_alive` | survivors at the end |
| `trap_trigger_rate` | share of each trap type that went off |
| `damage_share_by_defense` | which defenses did the most damage (what to freeze or avoid) |
| `top_death_tiles` | where troops die most (where to heal or change path) |
| `score` | simple ranking score (`plan_score`; tune the weights) |
| `replay` | one representative battle with `frames` and `events` for the viewer |

## JSON formats

**Base** (from the Scout) — `examples/base.json`

```json
{
  "camp_capacity": 80, "spell_capacity": 6,
  "buildings": [{"id": "cannon_a", "type": "cannon", "x": 11, "y": 14}],
  "walls": [[16, 16], [17, 16]],
  "trap_counts": {"giant_bomb": 2},
  "trap_candidates": {"giant_bomb": [{"x": 14, "y": 19, "w": 0.3}]},
  "known_traps": []
}
```
- `x, y` = top-left tile on the 44×44 grid; size comes from stats (override per building with `"size"`, `"hp"`, `"dps"`…).
- `trap_candidates` = the Scout's trap heatmap; each run draws `trap_counts` traps weighted by `w`.

**Plan** (from the Tactician) — `examples/plan_b.json`

```json
{
  "name": "B: hog riders + heal + freeze",
  "deployments": [{"troop": "hog_rider", "count": 16, "x": 3, "y": 21, "at": 0, "spread": 1.0}],
  "spells": [{"spell": "heal", "x": 14, "y": 21, "at": 5},
             {"spell": "freeze", "x": 19, "y": 21, "at": 9}]
}
```
- `at` = seconds after battle start. Spells can override `radius` and `duration`.

**Replay** (`summary["replay"]`, for the viewer)
- `frames`: every 0.5 s → `t`, `troops` `[[id, type, x, y, hp_fraction]]`, damaged `buildings` `{id: hp_fraction}`, `destroyed` ids, `walls_down`.
- `events`: `deploy`, `spell`, `trap`, `wall_down`, `destroyed`, `troop_down`, each with `t` and position.
- `traps`: where the hidden traps were placed in that run.

## What the model covers

- Troops: `hog_rider` (targets defenses, jumps walls), `giant` (defenses, breaks walls), `barbarian` (anything, breaks walls), `balloon` (air, defenses).
- Defenses: range, minimum range, air/ground, splash, stick to one target.
- Ground pathing: distance field toward the target; walls add cost, and a troop whose next step is a live wall attacks it.
- Traps: `giant_bomb` (ground), `air_bomb` (air). Spells: `heal`, `rage`, `freeze`.
- Stars: 50 %, Town Hall, 100 % (by building count).

**Add a troop or defense** by adding an entry to `stats.json` with the same fields; no code change needed unless it has a new behaviour.

## Problem-statement mechanics (v2)

- `inferno_tower`: damage ramps from `dps` to `dps_max` over `ramp_time` seconds while it stays on one target.
- `scattershot`: hits ground and air, splash, minimum range.
- `clan_castle`: when an attacker comes within `trigger_range`, spawns `count` defending `cc_troop`s that chase
  and attack the army; troops that target "any" fight them back within 3 tiles.
- Plans may include `"funnel": [[x, y], ...]` (the intended path) and `"funnel_width"`.
- `evaluate()` adds `pathing_traps` (share of troops that left the funnel + top exit tiles),
  `trap_zone_crossings` (likely-trap tiles the army crossed, with how often), `avg_cc_troops`.
- Replay frames (every 0.25 s) add `defenders`, `shots` [[defense_id, troop_id]] and
  `attacks` [[troop_id, target_id]]; the replay adds `paths` (each troop's track, 1 sample/s).
- Example: `examples/base_ps.json` (Infernos, Scattershots, Air Defenses, Clan Castle) with
  `plan_ps.json` (weak) and `plan_ps_b.json` (stronger).

## Known simplifications (say these openly to judges)

- Buildings don't block movement; only walls do.
- Targeting uses straight-line distance to the building edge, not path distance.
- No Clan Castle troops, heroes, hero abilities, or per-level stats yet.
- Damage is continuous (dps), not per-hit with attack speed.

Each is a clear next step if you have time.

## Speed

About 25–35 ms per battle on a laptop. Path fields are cached per base and
reused across Monte Carlo runs. For an agent loop, `runs=50–100` per check is
enough; use 200+ for the final number.
