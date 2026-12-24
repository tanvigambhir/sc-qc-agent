"""Run policies in the environment and log every step as one JSON line.

Resumable: finished episodes are skipped. A crashed episode is not saved, so it is
retried next time.

    python scripts/run_env.py --policies nothing,random,rules            # free
    python scripts/run_env.py --policies claude --split dev --limit 2    # cheap smoke test
    python scripts/run_env.py --policies claude,qwen                     # full test set
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qcagent.env import ACTIONS, INVALID, QCEnv, load_benchmark, split_datasets  # noqa: E402
from qcagent.policies import make_policy  # noqa: E402


def run_episode(env, policy, dataset, seed, header):
    """Play one episode and return its trace: a list with one dict per step."""
    trace, total, start = [], 0.0, time.time()
    policy.reset(seed)
    obs, _ = env.reset(seed=seed, options={"dataset": dataset})
    seen = obs["summary"]  # log only what is new at each step, not the whole history
    done = False
    while not done:
        action = policy.act(obs)
        obs, reward, terminated, truncated, info = env.step(action)
        done = terminated or truncated
        total += reward
        name = "invalid" if action["action"] == INVALID else ACTIONS[action["action"]]
        trace.append({**header, "dataset": dataset, "seed": seed, "step": len(trace) + 1,
                      "observation": seen, "action": name, "args": action["args"],
                      "raw_output": policy.raw, "reward": reward, "total": round(total, 2),
                      "invalid": info["invalid"], "done": done, "truncated": truncated})
        seen = obs["results"][-1]["output"] if obs["results"] else ""
    trace[-1].update(found=info["found"], truth=info["truth"], tokens=policy.tokens,
                     seconds=round(time.time() - start, 2))
    return trace


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--benchmark", default="benchmark")
    ap.add_argument("--policies", default="nothing,random,rules")
    ap.add_argument("--split", default="test", choices=["dev", "test"])
    ap.add_argument("--seeds", type=int, default=5, help="for policies with randomness")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out", default="results/env/traces.jsonl")
    args = ap.parse_args()

    datasets = load_benchmark(args.benchmark)
    ids = split_datasets(datasets)[args.split][: args.limit]
    env = QCEnv(datasets)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    finished = set()
    if out.exists():
        finished = {json.loads(line)["episode"] for line in out.read_text().splitlines()}

    for name in args.policies.split(","):
        policy = make_policy(name)
        # nothing and rules always act the same way; qwen runs at temperature 0
        seeds = range(args.seeds) if name in ("random", "claude") else [0]
        for seed in seeds:
            for dataset in ids:
                episode = f"{name}-{args.split}-{dataset}-s{seed}"
                if episode in finished:
                    continue
                try:
                    trace = run_episode(env, policy, dataset, seed,
                                        {"episode": episode, "policy": name, "split": args.split})
                except Exception as e:  # API or timeout error: skip, retry on the next run
                    print(f"{episode}  ERROR {type(e).__name__}: {e}", flush=True)
                    continue
                with out.open("a") as f:
                    f.writelines(json.dumps(step) + "\n" for step in trace)
                end = trace[-1]
                print(f"{episode}  reward={end['total']:+.2f}  found={end['found']}  "
                      f"truth={end['truth']}", flush=True)


if __name__ == "__main__":
    main()
