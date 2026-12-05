# War Chief — project context (every agent and teammate reads this first)

PROJECT: War Chief, an autonomous team of AI agents for Clash of Clans
(hackathon "Clash of Commits", AI track, problem statement 3).
Goal: specialized agents that analyze, debate and verify plans, so players get reliable
advice instead of a single chatbot's guesses.

## Two scenarios (from the problem statement)

1. **Battle.** The player uploads a screenshot of an enemy war base and their player tag.
   - Scout maps threats (Scattershots, Infernos, Air Defenses, Clan Castle range).
   - Tactician proposes army, funnel entry and spell timings.
   - Critic checks trap zones and pathing by running the simulator, and rejects or improves plans.
   - Chief verifies hard rules and signs off.
   - Output: annotated blueprint on the screenshot, timed voice callouts, army link.
2. **Village.** The Upgrade & Economy agent reads village state (idle Laboratory, builders
   finishing soon), checks the Clan War / CWL schedule so key heroes are never upgrading on war
   days, and proposes priorities. An OR-Tools CP-SAT solver sets exact times. Chief verifies and presents.

## Core principle

Agents propose, tools verify. No number may come from a model's memory:
- troop/hero/spell levels and war dates come from the official Clash of Clans API
- building positions come from the Scout (YOLO26)
- attack outcomes come from the simulator (`backend/simengine`)
- upgrade times come from the solver

## Hard rules

- Never interact with the real game: no overlays on the game, no taps, no bots, no automation.
  Supercell bans third-party software that touches the game.
- No official Supercell art, logos or names in the UI. Original stylized art only.
- Secrets only in `.env`, never committed.
- Every agent output is JSON validated with the Pydantic models in `backend/agents/schemas.py`;
  invalid output is retried once, then the run reports an error event.
- Loops are bounded: max 3 Critic rounds per run, max 5 simulator calls per plan.

## Agent models (each agent uses its own model)

| Agent | Model | Specialist tool |
|---|---|---|
| scout | vision model (Gemini 4 Carbon) for the briefing | YOLO26 detector does detection |
| tactician | Claude Opus 5.5 (deep reasoning) | retrieval over strategy notes |
| critic | a DIFFERENT provider from the tactician (Gemini 4 Carbon) | simulator does the testing |
| economy | fast model (Claude Haiku 5.5) | OR-Tools CP-SAT does the scheduling |
| chief | Claude Sonnet 5.5 | rule checks in code decide approve/veto |

- Model IDs live only in `backend/agents/config.py` (`AGENT_MODELS`), overridable by env vars.
  Check exact IDs in each provider's docs.
- Each agent loads its instructions from `backend/agents/skills/<agent>.md` as its system prompt.

## Memory

- Run memory: the LangGraph state for one run.
- Player memory: Postgres/Supabase table `player_memory` (levels, past plans, results, autopsy
  notes). Tactician reads it; Chief writes it.
- Knowledge memory: pgvector store of strategy transcripts and patch notes (`data/knowledge/`).
  Tactician retrieves the top 5 notes.

## Stack

Python 3.11, LangGraph, LangChain (`init_chat_model`), FastAPI + SSE (`sse-starlette`), coc.py,
OR-Tools, Ultralytics YOLO26, React + Vite + TypeScript.
Simulator API: `validate_plan`, `evaluate`, `compare`, `simulate` (see `backend/simengine/README.md`).
Shared formats: `docs/CONTRACTS.md` — do not change them without the integrator.
