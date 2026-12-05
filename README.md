## Chosen vertical

Clash of Commits, AI track, PS-3: **Autonomous Team of AI Problem-Solvers (Clash of Clans AI War Room)**.

## Approach and logic

War Chief replaces one guessing chatbot with a council of specialist agents. The rule is **agents propose, tools verify**: language models suggest and explain, but every decision is checked by a tool or by rules in code.

| Agent | Model | What it does | Checked by |
|---|---|---|---|
| Scout | YOLO26-nano (trained by us), Gemini vision fallback | Finds Inferno Towers, Scattershots, Air Defenses, Clan Castle and 8 more building types on a war-base screenshot and maps them onto the 44x44 grid | TH1-19 ruleset (max building counts and levels) |
| Tactician | Gemini 3.5 Flash-Lite | Picks the army, funnel entry and spell timings from the player's own troop levels | Simulator and Chief |
| Critic | Groq gpt-oss-120b (different provider on purpose) | Runs each plan in the Monte Carlo simulator; finds trap zones and pathing traps; rejects weak plans | Simulator numbers decide the verdict in code |
| Upgrade & Economy | Groq gpt-oss-20b | Suggests upgrades for free builders and the idle Laboratory | OR-Tools CP-SAT schedule solver |
| Chief Reviewer | Gemini 3.5 Flash-Lite | Final approve or reject, explained in plain words | Rule checks in code (owned levels only, simulator thresholds, no hero upgrade overlapping war) |

## How it works

1. The player uploads an enemy war-base screenshot (`POST /api/scout`).
2. LangGraph runs the battle council: Scout -> Tactician -> Critic -> Chief. If the Critic rejects, the plan goes back to the Tactician (max 3 rounds, max 5 simulator experiments per plan).
3. Every agent message is streamed live to the web app over Server-Sent Events (`GET /api/runs/{id}/events`).
4. The approved plan is drawn on the base as a blueprint with a timed raid callout script.
5. Village mode (`POST /api/village/run`): Economy -> CP-SAT solver -> Chief builds an upgrade schedule that keeps heroes available on war day.

### Scout training

- Dataset: Find This Base Clash of Clans dataset (Roboflow Universe, CC BY 4.0), downloaded via Hugging Face `keremberke/clash-of-clans-object-detection`.
- 125 labelled images: 88 train, 24 validation, 13 test. 16 source classes mapped to our building types.
- YOLO26-nano, 640 px, 40 epochs on CPU. **mAP50 = 0.85, precision 0.75, recall 0.79** on the 24 validation images.
- Weights (`backend/models/scout.pt`) and the dataset are not committed, to keep the repo small.

## Assumptions

- Player troop levels, builders, Laboratory and war schedule come from a **mock player profile** in the official game API format (`USE_MOCK_COC=true`). The real API can be swapped in.
- The simulator is simplified (placeholder defense stats). It is used to **rank** plans, not to predict exact stars.
- The detector was trained on a small, mostly Town Hall 13 dataset; accuracy on other Town Hall levels may be lower.
- War Chief **never interacts with the game**: no bots, taps or overlays. Screenshots in, plan out.
- API keys are read from `backend/.env` (not committed). See `backend/.env.example`.

## Security

- No secrets in the repository; `.env`, model weights and datasets are git-ignored.
- Verdicts are computed in code, so a model cannot approve an invalid plan.
- Uploaded images are parsed in memory; saved base files use a sanitised file name.

## Testing

`cd backend && python -m pytest tests` runs the simulator, contract, rule and graph tests.

## Team
-YASHWINI PRIYA: training agents
-BHARATH KRISHNAA: simulator,rulechecks
-SUCHITRA SENTHILKUMAR: integration, Scout (YOLO training)

