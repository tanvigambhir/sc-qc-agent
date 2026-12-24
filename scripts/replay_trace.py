"""Print one episode step by step, to see where an agent went wrong.

    python scripts/replay_trace.py --list qwen
    python scripts/replay_trace.py --episode qwen_tools-test-ds000-s0
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from summarize_env import load_episodes  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--traces", default="results/env/october_traces.jsonl")
    ap.add_argument("--list", help="list episodes whose ID contains this text")
    ap.add_argument("--episode")
    ap.add_argument("--chars", type=int, default=400, help="how much of each text to show")
    args = ap.parse_args()

    for steps in load_episodes(args.traces):
        end = steps[-1]
        if args.list is not None and args.list in end["episode"]:
            print(f"{end['episode']}  reward={end['total']:+.2f}  found={end['found']}  "
                  f"truth={end['truth']}")
        if args.episode == end["episode"]:
            for s in steps:
                print(f"\n--- step {s['step']} ---\nSAW: {s['observation'][:args.chars]}")
                print(f"DID: {s['action']} {s['args'][:args.chars]}")
                print(f"REWARD: {s['reward']:+.2f}  (total {s['total']:+.2f})")
            print(f"\nReported: {end['found']}\nTruth:    {end['truth']}")


if __name__ == "__main__":
    main()
