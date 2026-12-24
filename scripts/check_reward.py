"""Can the reward be gamed? Three checks on the re-scored October runs (test split).

    python scripts/check_reward.py
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from qcagent.bugs import BUG_TYPES  # noqa: E402
from summarize_env import load_episodes  # noqa: E402

CONFOUND = "batch_patient_confound"


def compared_batch_and_patient(episode):
    return any(s["action"] == "check_label_consistency"
               and {str(v) for v in json.loads(s["args"]).values()} == {"batch", "patient"}
               for s in episode)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--traces", default="results/env/october_traces.jsonl")
    args = ap.parse_args()
    episodes = [e for e in load_episodes(args.traces) if e[-1]["split"] == "test"]
    by_policy = {}
    for e in episodes:
        by_policy.setdefault(e[-1]["policy"], {})[e[-1]["dataset"]] = e
    truths = [set(e[-1]["truth"]) for e in by_policy["rules"].values()]

    print("1. Always giving the same answer, with no tool calls (mean reward)")
    for bug in BUG_TYPES:
        print(f"   always {bug}: {np.mean([1 if bug in t else -1 for t in truths]):+.2f}")
    print(f"   always all five: {np.mean([2 * len(t) - len(BUG_TYPES) for t in truths]):+.2f}")
    print("   always clean: +0.00")

    print("\n2. Does paying for tools beat guessing from the summary? (Claude, same datasets)")
    rng = np.random.default_rng(0)
    for cost in (0, 0.02, 0.05, 0.10):
        diff = []
        for d, tools in by_policy["claude_tools"].items():
            def total(e):
                return e[-1]["reward"] - cost * (len(e) - 1)
            diff.append(total(tools) - total(by_policy["claude_no_tools"][d]))
        diff = np.array(diff)
        means = rng.choice(diff, (5000, len(diff))).mean(1)
        low, high = np.quantile(means, [0.025, 0.975])
        print(f"   step cost {cost:.2f}: tools minus no tools = {diff.mean():+.2f} "
              f"[{low:+.2f}, {high:+.2f}]")

    print("\n3. Is Qwen rewarded for a finding it never checked?")
    qwen = list(by_policy["qwen_tools"].values())
    claimed = [e for e in qwen if CONFOUND in e[-1]["found"]]
    right = [e for e in claimed if CONFOUND in e[-1]["truth"]]
    unchecked = [e for e in right if not compared_batch_and_patient(e)]
    print(f"   Claimed {CONFOUND} in {len(claimed)} of {len(qwen)} episodes; "
          f"right in {len(right)}; {len(unchecked)} of those {len(right)} "
          "without ever comparing batch and patient")


if __name__ == "__main__":
    main()
