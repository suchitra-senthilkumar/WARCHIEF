"""CLI runner for the War Chief battle-planning LangGraph workflow."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from graphs.battle_graph import run_battle  # noqa: E402
from services.coc_api import get_player  # noqa: E402


async def main(base_path: Path, player_tag: str) -> dict:
    base = json.loads(base_path.read_text(encoding="utf-8"))
    player = get_player(player_tag)
    queue: asyncio.Queue = asyncio.Queue()

    async def _print_events() -> None:
        while True:
            ev = await queue.get()
            if ev is None:
                queue.task_done()
                break
            print(f"[{ev.t:5.2f}s] {ev.agent} | {ev.kind} | {ev.text}", flush=True)
            queue.task_done()

    printer = asyncio.create_task(_print_events())
    try:
        final_state = await run_battle(base=base, player=player, event_queue=queue)
    finally:
        await queue.put(None)
        await printer

    verdict = final_state.get("verdict") or {}
    best = (final_state.get("best") or {}).get("plan") or {}
    print(f"\nBest plan: {best.get('name', 'none')} | Verdict: {verdict.get('verdict', 'unknown')}")
    return final_state


def default_base_path() -> Path:
    real_base = BACKEND_DIR.parent / "data" / "demo" / "real_base_1.json"
    return real_base if real_base.exists() else (BACKEND_DIR / "examples" / "base.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run War Chief battle planning on a base JSON.")
    parser.add_argument("--base", type=Path, default=default_base_path())
    parser.add_argument("--tag", type=str, default="#DEMO0001")
    args = parser.parse_args()
    asyncio.run(main(args.base, args.tag))
