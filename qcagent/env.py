"""The QC task as a gymnasium environment.

  Episode      one dataset to check
  Observation  metadata summary + every tool result so far + steps left
  Action       call one of the 6 tools, or submit the list of bugs found
  Reward       -0.05 per tool call or invalid action; at submit, +1 per real bug
               and -1 per false alarm
  End          submit (terminated) or MAX_STEPS actions (truncated, no bug reward)

The true bugs never appear in the observation. They are in `info` only after the
episode has ended, for scoring.
"""
from __future__ import annotations

import json
import string
from pathlib import Path

import anndata as ad
import gymnasium as gym
import numpy as np
from gymnasium import spaces

from .agent import MAX_STEPS, _dedupe
from .tools import MAX_CHARS, TOOLS, call_tool, summarize_metadata

STEP_COST = 0.05
ACTIONS = list(TOOLS) + ["submit"]  # 7 actions
INVALID = -1  # what an LLM adapter sends when it cannot read the model's reply


def make_action(name: str, args: dict | None = None) -> dict:
    """Build an action from a tool name. Unknown names become INVALID."""
    index = ACTIONS.index(name) if name in ACTIONS else INVALID
    return {"action": index, "args": json.dumps(args or {})}


def load_benchmark(folder) -> dict:
    """{dataset id: {"adata": path, "bugs": [bug types]}} from make_benchmark.py output."""
    folder = Path(folder)
    key = json.loads((folder / "answer_key.json").read_text())["datasets"]
    return {d: {"adata": folder / f"{d}.h5ad", "bugs": [b["type"] for b in v["bugs"]]}
            for d, v in key.items()}


def split_datasets(datasets: dict, dev_fraction: float = 0.3, seed: int = 0) -> dict:
    """Split IDs into dev and test, with the same mix of 0-, 1- and 2-bug datasets in each."""
    rng = np.random.default_rng(seed)
    split = {"dev": [], "test": []}
    for n_bugs in (0, 1, 2):
        ids = sorted(d for d, v in datasets.items() if len(v["bugs"]) == n_bugs)
        ids = [str(d) for d in rng.permutation(ids)]
        n_dev = round(dev_fraction * len(ids))
        split["dev"] += ids[:n_dev]
        split["test"] += ids[n_dev:]
    return {name: sorted(ids) for name, ids in split.items()}


class QCEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(self, datasets: dict, max_steps: int = MAX_STEPS):
        self.datasets = datasets
        self.max_steps = max_steps
        text = lambda n: spaces.Text(max_length=n, charset=string.printable)
        self.action_space = spaces.Dict({"action": spaces.Discrete(len(ACTIONS)),
                                         "args": text(4000)})
        self.observation_space = spaces.Dict({
            "summary": text(MAX_CHARS),
            "results": spaces.Sequence(spaces.Dict({"call": text(5000), "output": text(5000)})),
            "steps_left": spaces.Discrete(max_steps + 1),
        })

    def _observation(self) -> dict:
        # Copy each result so a policy cannot change the environment's own history.
        return {"summary": self.summary, "results": tuple(dict(r) for r in self.results),
                "steps_left": self.max_steps - self.steps}

    def reset(self, *, seed=None, options=None):
        """Start an episode. options={"dataset": id} picks one; otherwise it is random."""
        super().reset(seed=seed)
        self.dataset = (options or {}).get("dataset") or str(
            self.np_random.choice(sorted(self.datasets)))
        adata = self.datasets[self.dataset]["adata"]
        self.adata = adata if isinstance(adata, ad.AnnData) else ad.read_h5ad(adata)
        self.summary = summarize_metadata(self.adata)
        self.results = []
        self.steps = 0
        self.done = False
        return self._observation(), {"dataset": self.dataset}

    def step(self, action):
        if self.done:
            raise RuntimeError("Episode is over. Call reset().")
        self.steps += 1
        name = ACTIONS[action["action"]] if action["action"] != INVALID else "invalid"
        info = {"dataset": self.dataset, "invalid": False}

        args, problem = self._read_args(name, action["args"])
        if name == "submit" and not problem:
            self.done = True
            found = {b["type"] for b in _dedupe(args["bugs"])}
            truth = set(self.datasets[self.dataset]["bugs"])
            reward = float(len(found & truth) - len(found - truth))
            info.update(found=sorted(found), truth=sorted(truth))
            return self._observation(), reward, True, False, info

        output = problem or call_tool(self.adata, name, args)
        info["invalid"] = output.startswith("ERROR")
        self.results.append({"call": f"{name}({action['args']})"[:5000],
                             "output": output[:5000]})
        truncated = self.steps >= self.max_steps
        if truncated:
            self.done = True
            info.update(found=[], truth=sorted(self.datasets[self.dataset]["bugs"]))
        return self._observation(), -STEP_COST, False, truncated, info

    @staticmethod
    def _read_args(name, text):
        """Return (args, problem). A problem is an error message the agent can read."""
        if name == "invalid":
            return {}, f"ERROR: could not read an action. Choose one of {ACTIONS}."
        try:
            args = json.loads(text)
        except json.JSONDecodeError:
            return {}, "ERROR: args must be valid JSON."
        if not isinstance(args, dict):
            return {}, "ERROR: args must be a JSON object."
        bugs = args.get("bugs")
        if name == "submit" and not (isinstance(bugs, list)
                                     and all(isinstance(b, dict) for b in bugs)):
            return {}, 'ERROR: submit needs {"bugs": [{"type": ...}]}.'
        return args, None
