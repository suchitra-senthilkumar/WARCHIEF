"""CLI runner for the War Chief village upgrade-planning LangGraph workflow."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from graphs.village_graph import run_village  # noqa: E402
from services.coc_api import get_player  # noqa: E402


async def main(village_path: Path, player_tag: str) -> dict:
    village_state = json.loads(village_path.read_text(encoding="utf-8"))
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
        final_state = await run_village(village_state=village_state, player=player, event_queue=queue)
    finally:
        await queue.put(None)
        await printer

    schedule = final_state.get("schedule") or {}
    verdict = final_state.get("verdict") or {}
    print("\nSchedule:")
    for item in schedule.get("scheduled", []):
        print(
            f"  - {item['upgrade']:15s} ({item['worker']}): "
            f"{item['start_hours']}h -> {item['end_hours']}h "
            f"[{item['cost']} {item['resource']}]"
        )
    print(f"Verdict: {verdict.get('verdict', 'unknown')} | Makespan: {schedule.get('makespan_hours')}h")
    return final_state


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run War Chief village planning on a village_state JSON.")
    parser.add_argument("--village", type=Path, default=REPO_ROOT / "data" / "demo" / "village_state.json")
    parser.add_argument("--tag", type=str, default="#DEMO0001")
    args = parser.parse_args()
    asyncio.run(main(args.village, args.tag))
