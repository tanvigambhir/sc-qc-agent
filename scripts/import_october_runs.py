"""Turn the saved runs in results/runs.jsonl into environment traces and rewards.

These are the real Claude and Qwen runs on the pbmc3k benchmark, RE-SCORED with the
environment's reward. The models were not playing inside the environment: they did not
know about the step cost, could make several calls per turn, and had no 15-call limit.

    python scripts/import_october_runs.py
    python scripts/summarize_env.py --traces results/env/october_traces.jsonl
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qcagent.env import STEP_COST, split_datasets  # noqa: E402


def to_trace(run, truth, split):
    policy = "rules" if run["model"] == "rules" else f"{run['model']}_{run['condition']}"
    header = {"episode": f"{policy}-{split}-{run['dataset']}-s0", "policy": policy,
              "split": split, "dataset": run["dataset"], "seed": 0}
    trace, total, seen = [], 0.0, run.get("context_shown", "")
    for call in run["tool_calls"]:
        total -= STEP_COST
        trace.append({**header, "step": len(trace) + 1, "observation": seen,
                      "action": call["name"], "args": json.dumps(call["args"]),
                      "raw_output": None, "reward": -STEP_COST, "total": round(total, 2),
                      "invalid": call["output"].startswith("ERROR"),
                      "done": False, "truncated": False})
        seen = call["output"]
    found = {b["type"] for b in run["bugs"]}
    reward = float(len(found & truth) - len(found - truth))
    trace.append({**header, "step": len(trace) + 1, "observation": seen, "action": "submit",
                  "args": json.dumps({"bugs": run["bugs"]}), "raw_output": run.get("raw_text"),
                  "reward": reward, "total": round(total + reward, 2), "invalid": False,
                  "done": True, "truncated": False, "found": sorted(found),
                  "truth": sorted(truth), "tokens": run["in_tokens"] + run["out_tokens"],
                  "seconds": run.get("seconds")})
    return trace


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="results/runs.jsonl")
    ap.add_argument("--out", default="results/env/october_traces.jsonl")
    args = ap.parse_args()

    # Same cleaning as evaluate.py: the last run wins, crashed runs are dropped.
    runs = {}
    for line in Path(args.runs).read_text().splitlines():
        r = json.loads(line)
        runs[(r["model"], r["condition"], r["dataset"])] = r
    runs = [r for r in runs.values() if not r["error"]]

    # The answer key is not in the repo, but the rule-based agent matched it exactly on
    # all 40 datasets (exact_match = 1 in results/summary.md), so its findings are the key.
    truth = {r["dataset"]: {b["type"] for b in r["bugs"]} for r in runs if r["model"] == "rules"}
    split = split_datasets({d: {"bugs": bugs} for d, bugs in truth.items()})
    where = {d: name for name, ids in split.items() for d in ids}

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        for r in runs:
            for step in to_trace(r, truth[r["dataset"]], where[r["dataset"]]):
                f.write(json.dumps(step) + "\n")
    print(f"{len(runs)} episodes written to {out}")
    for name, ids in split.items():
        print(f"{name}: {len(ids)} datasets, {sum(len(truth[d]) for d in ids)} bugs, "
              f"{sum(not truth[d] for d in ids)} clean")


if __name__ == "__main__":
    main()
