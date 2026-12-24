# The QC agent as an RL-style environment

`QCEnv` wraps the QC task in the gymnasium interface, so any policy (random, rule-based or
LLM) can be run, scored and traced the same way. It is used here for **evaluation**. Nothing
has been trained on it.

## Design

| Part | Definition |
|---|---|
| Episode | One dataset to check |
| Observation | Metadata summary, every tool result so far, steps left |
| Actions | 7: the six QC tools, or `submit` a list of bugs |
| Reward | +1 per real bug and −1 per false alarm at `submit`; −0.05 per tool call or invalid action |
| Terminated | The agent submits |
| Truncated | 15 steps without submitting. Nothing was reported, so no bug reward |
| Hidden truth | In `info` only after the episode ends |

**Split.** 40 datasets: 12 dev (13 bugs, 3 clean) and 28 test (30 bugs, 7 clean), with the
same mix of 0-, 1- and 2-bug datasets. Prompts and settings should be changed only on dev, so
test scores are not tuned to the test data. The October experiment used all 40 datasets, so
the test set is not completely unseen for this project.

**Policies**

- `nothing`: always submits "clean". Scores 0, so a policy below 0 is worse than not checking.
- `random`: 1-6 random tool calls, then 0-2 random bug types.
- `rules`: the original rule-based agent's calls and thresholds, but reading only tool text.
  The original looked at the expression matrix for sample swaps, which a policy cannot do.
- `claude`, `qwen`: an adapter turns the observation into a prompt and the reply into one
  action. Unreadable replies become an invalid action, which costs a step.

## Results so far: the October runs, re-scored

**These models did not play inside the environment.** These are the saved Claude and Qwen
runs from `results/runs.jsonl` with the environment's reward applied afterwards. The models
did not know about the step cost and had no 15-step limit on individual calls (14 of 24 Qwen
`tools` runs made more than 14 calls). Test split, 95% bootstrap intervals:

| Policy | Datasets | Mean reward | Recall | Precision | Steps |
|---|---|---|---|---|---|
| rules (original agent) | 28 | 0.82 [0.57, 1.11] | 1.00 | 1.00 | 6.0 |
| Claude, tools | 28 | 0.74 [0.48, 1.03] | 1.00 | 1.00 | 7.6 |
| Claude, tools + verify | 28 | 0.65 [0.40, 0.91] | 1.00 | 1.00 | 9.5 |
| Claude, no tools | 28 | 0.64 [0.43, 0.86] | 0.60 | 1.00 | 1.0 |
| nothing (by definition) | 28 | 0.00 | 0.00 | n/a | 1.0 |
| Qwen2.5-7B, no tools | 28 | −0.21 [−0.57, 0.14] | 0.37 | 0.39 | 1.0 |
| Qwen2.5-7B, tools | 24 | −0.90 [−1.44, −0.34] | 0.50 | 0.48 | 18.2 |

Four Qwen `tools` test runs crashed in October and are left out. Qwen with verification has
only 6 completed test runs. Full table: `results/env/october_traces_summary.md`.

**Findings**

1. **Qwen with tools scored below doing nothing.** Its false alarms and repeated calls cost
   more than its correct findings earned.
2. **The step cost can hide the value of tools.** At −0.05, Claude's gain from tools is +0.10
   [−0.09, +0.28], which is not clearly above zero, although recall rose from 0.60 to 1.00.
   At −0.02 the gain is +0.30 [+0.12, +0.48]. At −0.10 tools look harmful.
3. **The reward can pay for a wrong reason.** Qwen reported `batch_patient_confound` in 17 of
   24 `tools` episodes and was right in 4. In all 4 it had compared `sample` with `patient`,
   never `batch` with `patient`, and still earned +1. Overall this habit loses reward, but
   the reward does not check evidence.
4. **Constant answers do not win.** Always reporting any one bug type scores −0.50 to −0.64,
   and always reporting all five scores −2.86.

## Failure categories

`summarize_env.py` assigns these from the traces. An episode can have several.

| Category | Related original failure mode |
|---|---|
| Missed: never called the tool that shows it | Invisible to the summary; wrong tool arguments |
| Missed: called the tool but did not report it | New |
| False alarm | Fixation on one hypothesis |
| False alarm contradicted by its own tool output | Faithful quotes, wrong conclusion |
| Reported batch confound without comparing batch and patient | Wrong tool arguments |
| Same call repeated 3+ times | Repetitive tool loops |
| Invalid action or arguments | New |
| Ran out of steps without submitting | New |

For `no_tools` runs, the "never called" and "without comparing" rows are true by design.

## Run it

```bash
pip install -r requirements.txt
python -m pytest -q                                   # 44 tests, 29 for the environment

# October runs, re-scored (no API key or benchmark needed)
python scripts/import_october_runs.py
python scripts/summarize_env.py --traces results/env/october_traces.jsonl
python scripts/check_reward.py
python scripts/replay_trace.py --list qwen_tools-test
python scripts/replay_trace.py --episode qwen_tools-test-ds009-s0

# New runs inside the environment
python scripts/make_benchmark.py --n 40               # skip if benchmark/ exists
python scripts/run_env.py --policies nothing,random,rules
export ANTHROPIC_API_KEY=...
python scripts/run_env.py --policies claude --split dev --limit 2 --seeds 1    # smoke test
python scripts/run_env.py --policies claude --seeds 1
python scripts/run_env.py --policies qwen             # needs Ollama running
python scripts/summarize_env.py --traces results/env/traces.jsonl
```

## Files

```
qcagent/env.py                   QCEnv, actions, dev/test split
qcagent/policies.py              the baselines and the LLM adapter
scripts/run_env.py               run policies, log every step (resumable)
scripts/import_october_runs.py   saved runs -> traces and rewards
scripts/summarize_env.py         metrics, intervals, failure categories
scripts/check_reward.py          can the reward be gamed?
scripts/replay_trace.py          read one episode step by step
tests/test_env.py                environment, reward, policy and trace tests
```

## Limitations

- Bugs are injected, the study design is simulated, and there are only 40 datasets.
- A policy is scored on bug types, not on which sample or label is wrong, or on evidence.
- The summary in the first observation already reveals some bug types without any tool.
- Unknown bug types in a report are ignored, as in the original scoring, not penalized.
- When a model asks for several tools at once, only the first runs. October runs allowed
  several per turn, so new results will not be directly comparable.
- Failure categories come from simple rules. Read traces before relying on one.
