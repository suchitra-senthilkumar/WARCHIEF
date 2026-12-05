"""
Command line:  python -m simengine.cli BASE.json PLAN.json [PLAN.json ...]
                    [--runs 200] [--seed 0] [--stats stats.json] [--replay-out replay.json]

Evaluates each plan, prints a ranked table, and optionally saves the best
plan's replay (frames + events) for the viewer.
"""
import argparse
import json
import time

from .engine import evaluate, load_json, load_stats


def main() -> None:
    ap = argparse.ArgumentParser(description="War Chief battle simulator")
    ap.add_argument("base")
    ap.add_argument("plans", nargs="+")
    ap.add_argument("--runs", type=int, default=200)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--stats", default=None)
    ap.add_argument("--replay-out", default=None)
    a = ap.parse_args()

    stats = load_stats(a.stats)
    base = load_json(a.base)
    t0 = time.time()
    summaries = [evaluate(base, load_json(p), stats, runs=a.runs, seed=a.seed)
                 for p in a.plans]
    elapsed = time.time() - t0

    valid = [s for s in summaries if s["valid"]]
    for s in summaries:
        if not s["valid"]:
            print(f"INVALID  {s['plan']}")
            for e in s["errors"]:
                print(f"   - {e}")
    valid.sort(key=lambda s: -s["score"])
    print(f"\n{'plan':<34}{'3-star':>8}{'avg %':>8}{'TH':>7}{'alive':>8}{'score':>8}")
    for s in valid:
        print(f"{s['plan']:<34}{s['p_3star']:>8.0%}{s['avg_destruction']:>8.1f}"
              f"{s['p_town_hall']:>7.0%}{s['avg_troops_alive']:>8.1f}{s['score']:>8.3f}")
    if valid:
        top = valid[0]
        print(f"\nBest: {top['plan']}")
        print("  most damaging defenses:",
              ", ".join(f"{k} {v:.0%}" for k, v in list(top['damage_share_by_defense'].items())[:3]))
        print("  trap trigger rate:", top["trap_trigger_rate"])
        if a.replay_out:
            with open(a.replay_out, "w") as f:
                json.dump({"base": base, "plan": top["plan"], "replay": top["replay"]}, f)
            print(f"  replay saved to {a.replay_out}")
    print(f"\n{len(summaries)} plan(s) x {a.runs} runs in {elapsed:.1f}s")


if __name__ == "__main__":
    main()
