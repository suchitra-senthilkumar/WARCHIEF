# War Chief — shared contracts

Everyone builds against these. Only the integrator changes them, and every change is announced
in the team chat. Pydantic versions of these live in `backend/agents/schemas.py`.

## 1. Base (Scout → everyone)

The simulator's base format (`backend/examples/base.json`).

```json
{
  "name": "Sample war base",
  "camp_capacity": 80,
  "spell_capacity": 6,
  "buildings": [{"id": "cannon_a", "type": "cannon", "x": 11, "y": 14, "confidence": 0.93}],
  "walls": [[16, 16], [17, 16]],
  "trap_counts": {"giant_bomb": 2, "air_bomb": 1},
  "trap_candidates": {"giant_bomb": [{"x": 14, "y": 19, "w": 0.3}]},
  "known_traps": []
}
```

- 44×44 tile grid; `x, y` = top-left tile; size comes from `stats.json` by `type`.
- `type` must be a key in `backend/simengine/data/stats.json` → the Scout's class names use the same keys.
- `confidence` is optional (Scout adds it; the simulator ignores it).

## 2. Plan (Tactician → Critic, Chief, frontend)

```json
{
  "name": "B: hog riders + heal + freeze",
  "rationale": "Hogs from the left; heal at the first cannon; freeze the Wizard Tower.",
  "deployments": [{"troop": "hog_rider", "count": 16, "x": 3, "y": 21, "at": 0, "spread": 1.0}],
  "spells": [{"spell": "heal", "x": 14, "y": 21, "at": 5}]
}
```

- `at` = seconds after battle start. Deploy points must be ≥ 1 tile outside every building.

## 3. Critic evidence (simulator → Critic, frontend)

`simengine.evaluate(base, plan, stats, runs)` returns: `valid`, `errors`, `p_3star`,
`p_2star_plus`, `avg_stars`, `avg_destruction`, `std_destruction`, `p_town_hall`,
`avg_troops_alive`, `avg_trap_damage`, `trap_trigger_rate`, `damage_share_by_defense`,
`top_death_tiles`, `score`, `replay`.
Remove `replay` before sending the summary to a model; keep it for the frontend.

## 4. Event (every agent → frontend)

```json
{"t": 3.2, "agent": "critic", "kind": "verdict",
 "text": "Plan A rejected: 7% three-star odds; Mortar and Wizard Tower did 77% of the damage.",
 "data": {"plan": "A", "p_3star": 0.07}}
```

- `agent`: scout | tactician | critic | chief | economy | system
- `kind`: thinking | proposal | simulation | verdict | final | error
- `t`: seconds since the run started.

## 5. Endpoints (backend → frontend)

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/scout` | multipart screenshot | `{base, confidence, transform}` |
| POST | `/api/battle/run` | `{base, player_tag}` | `{run_id}` |
| POST | `/api/village/run` | `{player_tag, village_state}` | `{run_id}` |
| GET | `/api/runs/{run_id}/events` | — | Server-Sent Events, one Event per message, ends with kind `final` |
| GET | `/api/runs/{run_id}` | — | `{status, result}` (battle: plans, summaries, replays, final plan; village: schedule) |

## 6. Village state (frontend / Scout → Economy agent)

```json
{
  "town_hall": 16,
  "builders": [{"id": 1, "busy_until_hours": 3}, {"id": 2, "busy_until_hours": 0}],
  "laboratory_busy_until_hours": 0,
  "resources": {"gold": 12000000, "elixir": 9000000, "dark_elixir": 180000},
  "storage_caps": {"gold": 24000000, "elixir": 24000000, "dark_elixir": 400000},
  "war_windows": [{"start_hours": 48, "end_hours": 72}],
  "wish_list": ["archer_queen", "inferno_tower"]
}
```
