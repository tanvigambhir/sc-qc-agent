"""Summarize traces: metrics with 95% bootstrap intervals, and failure categories.

    python scripts/summarize_env.py --traces results/env/traces.jsonl
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import RELEVANT_TOOL  # noqa: E402


def load_episodes(path):
    episodes = defaultdict(list)
    for line in Path(path).read_text().splitlines():
        step = json.loads(line)
        episodes[step["episode"]].append(step)
    return list(episodes.values())


def score(episode):
    end = episode[-1]
    found, truth = set(end["found"]), set(end["truth"])
    return {"policy": end["policy"], "dataset": end["dataset"], "reward": end["total"],
            "tp": len(found & truth), "fp": len(found - truth), "bugs": len(truth),
            "steps": len(episode), "invalid": sum(s["invalid"] for s in episode),
            "tokens": end["tokens"]}


def metrics(df):
    reported = df.tp.sum() + df.fp.sum()
    return {"reward": df.reward.mean(), "recall": df.tp.sum() / max(df.bugs.sum(), 1),
            "precision": df.tp.sum() / reported if reported else np.nan}


def bootstrap(df, n=2000, seed=0):
    """Resample whole datasets, so repeated seeds on one dataset stay together."""
    rng = np.random.default_rng(seed)
    groups = [g for _, g in df.groupby("dataset")]
    draws = pd.DataFrame([
        metrics(pd.concat([groups[i] for i in rng.integers(len(groups), size=len(groups))]))
        for _ in range(n)])
    return draws.quantile([0.025, 0.975])


def normal(args):
    """Same arguments in a different order count as the same call."""
    try:
        return json.dumps(json.loads(args), sort_keys=True)
    except json.JSONDecodeError:
        return args


def failures(episode):
    """Which failure categories does this episode show? One episode can show several."""
    end = episode[-1]
    found, truth = set(end["found"]), set(end["truth"])
    calls = [(s["action"], normal(s["args"])) for s in episode if s["action"] != "submit"]
    tools = {name for name, _ in calls}
    # Did it ever compare batch with patient, and what did the tool say?
    checked = [i for i, (name, args) in enumerate(calls) if name == "check_label_consistency"
               and set(re.findall(r'": "(.*?)"', args)) == {"batch", "patient"}]
    # The output of call i is the observation logged at step i+1.
    outputs = [episode[i + 1]["observation"] for i in checked if i + 1 < len(episode)]
    confound = "batch_patient_confound"
    out = set()
    if any(RELEVANT_TOOL[b] not in tools for b in truth - found):
        out.add("missed: never called the tool that shows it")
    if any(RELEVANT_TOOL[b] in tools for b in truth - found):
        out.add("missed: called the tool but did not report it")
    if found - truth:
        out.add("false alarm")
    if confound in found - truth and any("one-to-one mapping: False" in o for o in outputs):
        out.add("false alarm contradicted by its own tool output")
    if confound in found and not checked:
        out.add("reported batch confound without comparing batch and patient")
    if max(Counter(calls).values(), default=0) >= 3:
        out.add("same call repeated 3+ times")
    if any(s["invalid"] for s in episode):
        out.add("invalid action or arguments")
    if end["truncated"]:
        out.add("ran out of steps without submitting")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--traces", default="results/env/traces.jsonl")
    ap.add_argument("--split", default="test")
    ap.add_argument("--out", default=None, help="default: next to the traces")
    args = ap.parse_args()

    episodes = [e for e in load_episodes(args.traces) if e[-1]["split"] == args.split]
    df = pd.DataFrame([score(e) for e in episodes])
    rows, table = [], {}
    for policy, g in df.groupby("policy"):
        point, ci = metrics(g), bootstrap(g)
        cell = {k: "n/a" if np.isnan(v) else
                f"{v:.2f} [{ci[k].iloc[0]:.2f}, {ci[k].iloc[1]:.2f}]" for k, v in point.items()}
        rows.append({"policy": policy, "datasets": g.dataset.nunique(), "episodes": len(g),
                     **cell, "steps": round(g.steps.mean(), 1),
                     "invalid actions": f"{g.invalid.sum() / g.steps.sum():.1%}",
                     "tokens": round(g.tokens.mean())})
        table[policy] = Counter(c for e in episodes if e[-1]["policy"] == policy
                                for c in failures(e))
    counts = pd.DataFrame(table).fillna(0).astype(int).sort_index()
    text = (f"# Environment results ({args.split} split)\n\nSource: `{args.traces}`. "
            "Brackets are 95% bootstrap intervals over datasets.\n\n"
            + pd.DataFrame(rows).to_markdown(index=False)
            + "\n\n## Failure categories (number of episodes)\n\n" + counts.to_markdown() + "\n")
    out = Path(args.out or Path(args.traces).with_name(Path(args.traces).stem + "_summary.md"))
    out.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
