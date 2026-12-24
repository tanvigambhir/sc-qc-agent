"""Policies: each one looks at an observation and returns the next action.

policy.reset(seed) starts an episode; policy.act(observation) -> action.
`raw` holds the model's raw reply (LLM policies only) so it can be logged.
"""
from __future__ import annotations

import json
import re

import numpy as np

from .agent import SYSTEM, parse_report
from .bugs import BUG_TYPES
from .env import make_action
from .tools import TOOL_SPECS


class Policy:
    raw = None
    tokens = 0

    def reset(self, seed=0):
        self.tokens = 0


class NothingPolicy(Policy):
    """Always says "clean" straight away. Any useful policy must beat its reward of 0."""

    def act(self, obs):
        return make_action("submit", {"bugs": []})


class RandomPolicy(Policy):
    """1-6 random tool calls, then 0-2 random bug types. Never reads the observation."""

    CALLS = [("summarize_metadata", {}), ("check_qc_metrics", {}),
             ("compare_groups", {"column": "sample"}), ("compare_groups", {"column": "batch"}),
             ("check_label_consistency", {"col_a": "batch", "col_b": "patient"}),
             ("find_case_collisions", {}), ("run_marker_check", {})]

    def reset(self, seed=0):
        super().reset()
        self.rng = np.random.default_rng(seed)
        self.calls_left = int(self.rng.integers(1, 7))

    def act(self, obs):
        if self.calls_left > 0:
            self.calls_left -= 1
            return make_action(*self.CALLS[self.rng.integers(len(self.CALLS))])
        picks = self.rng.choice(list(BUG_TYPES), self.rng.integers(0, 3), replace=False)
        return make_action("submit", {"bugs": [{"type": str(t)} for t in picks]})


class RulesPolicy(Policy):
    """Same five calls and thresholds as agent.run_rules, but it reads only tool text.

    run_rules looks at the raw expression matrix for sample swaps. A policy may only use
    its observation, so here the same numbers come from compare_groups output.
    """

    CALLS = [("check_qc_metrics", {}), ("find_case_collisions", {}),
             ("check_label_consistency", {"col_a": "batch", "col_b": "patient"}),
             ("run_marker_check", {"cluster_col": "cell_type"}),
             ("compare_groups", {"column": "sample"})]

    def act(self, obs):
        done = len(obs["results"])
        if done < len(self.CALLS):
            return make_action(*self.CALLS[done])
        qc, collisions, labels, markers, samples = [r["output"] for r in obs["results"]]
        bugs = []

        def report(bug, evidence):
            bugs.append({"type": bug, "evidence": evidence})

        m = re.search(r"Flagged cells: (\d+) of (\d+)", qc)
        if int(m.group(1)) / int(m.group(2)) > 0.01:
            report("low_quality_cells", m.group(0))
        if "collision group" in collisions:
            report("case_collision", collisions.splitlines()[1])
        if "one-to-one mapping: True" in labels:
            report("batch_patient_confound", "batch is a one-to-one relabeling of patient")
        m = re.search(r"(\d+) of \d+ labels mismatch", markers)
        if int(m.group(1)) >= 2:
            report("celltype_mislabel", m.group(0))
        # Last three columns are: fraction XIST+, fraction RPS4Y1+, recorded sex
        for line in samples.splitlines()[3:]:
            sample, *_, xist, rps4y1, sex = line.split()
            wrong = float(rps4y1 if sex == "F" else xist)
            if wrong > 0.15:
                report("sample_swap", f"{sample}: {wrong:.0%} of cells express opposite-sex gene")
                break
        return make_action("submit", {"bugs": bugs})


SUBMIT_SPEC = {
    "name": "submit",
    "description": "Finish and report every data error found. Use an empty list if clean.",
    "parameters": {"type": "object", "required": ["bugs"], "properties": {"bugs": {
        "type": "array", "items": {"type": "object", "required": ["type", "evidence"],
                                   "properties": {
                                       "type": {"type": "string", "enum": list(BUG_TYPES)},
                                       "evidence": {"type": "string"}}}}}}}


class LLMPolicy(Policy):
    """Adapter: observation -> prompt -> model reply -> one action.

    `client` is any client from llm.py. The observation holds the full history, so each
    step is one fresh message. If the model asks for several tools, only the first runs.
    """

    def __init__(self, client):
        self.client = client

    def prompt(self, obs):
        parts = ["Dataset summary:", obs["summary"], "", "Tool results so far:"]
        parts += [f"{r['call']}\n{r['output']}\n" for r in obs["results"]] or ["(none yet)"]
        parts.append(f"You have {obs['steps_left']} steps left, including submit. Each tool "
                     "call costs a little. Call exactly ONE tool now. Call submit before you "
                     "run out of steps, or your findings do not count.")
        return "\n".join(parts)

    def act(self, obs):
        reply = self.client.chat(SYSTEM, [{"role": "user", "content": self.prompt(obs)}],
                                 TOOL_SPECS + [SUBMIT_SPEC])
        self.tokens += reply.in_tokens + reply.out_tokens
        self.raw = json.dumps({"text": reply.text, "tool_calls": reply.tool_calls}, default=str)
        if reply.tool_calls:
            return make_action(reply.tool_calls[0]["name"], reply.tool_calls[0]["args"])
        # Some models write the JSON report as text instead of calling submit.
        bugs, error = parse_report(reply.text)
        return make_action("invalid") if error else make_action("submit", {"bugs": bugs})


def make_policy(name: str) -> Policy:
    if name in ("claude", "qwen"):
        from .llm import make_client
        return LLMPolicy(make_client(name))
    return {"nothing": NothingPolicy, "random": RandomPolicy, "rules": RulesPolicy}[name]()
