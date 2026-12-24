"""Offline tests for the environment, policies and traces. No network, no API key."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from gymnasium.utils.env_checker import check_env

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from evaluate import score_run  # noqa: E402
from qcagent.bugs import BUG_TYPES, INJECTORS  # noqa: E402
from qcagent.data import load_clean  # noqa: E402
from qcagent.env import ACTIONS, STEP_COST, QCEnv, make_action, split_datasets  # noqa: E402
from qcagent.llm import Reply, ScriptedClient  # noqa: E402
from qcagent.policies import LLMPolicy, NothingPolicy, RandomPolicy, RulesPolicy  # noqa: E402
from run_env import run_episode  # noqa: E402
from summarize_env import failures  # noqa: E402

HEADER = {"episode": "e", "policy": "p", "split": "test"}


@pytest.fixture(scope="module")
def datasets():
    clean = load_clean("synthetic", seed=0)
    out = {"clean": {"adata": clean, "bugs": []}}
    for bug, inject in INJECTORS.items():
        out[bug] = {"adata": inject(clean, np.random.default_rng(7))[0], "bugs": [bug]}
    return out


@pytest.fixture
def env(datasets):
    return QCEnv(datasets)


def submit(*types):
    return make_action("submit", {"bugs": [{"type": t} for t in types]})


def test_gymnasium_accepts_the_environment(env):
    check_env(env, skip_render_check=True)


def test_reset_starts_a_fresh_episode(env):
    env.reset(options={"dataset": "clean"})
    env.step(make_action("find_case_collisions"))
    obs, info = env.reset(options={"dataset": "case_collision"})
    assert obs["results"] == () and obs["steps_left"] == 15
    assert info == {"dataset": "case_collision"}


@pytest.mark.parametrize("name,args", [
    ("summarize_metadata", {}), ("check_qc_metrics", {}), ("compare_groups", {"column": "sample"}),
    ("check_label_consistency", {"col_a": "batch", "col_b": "patient"}),
    ("find_case_collisions", {}), ("run_marker_check", {}), ("submit", {"bugs": []})])
def test_every_action_returns_a_valid_observation(env, name, args):
    env.reset(options={"dataset": "clean"})
    obs, _, _, _, info = env.step(make_action(name, args))
    assert env.observation_space.contains(obs) and not info["invalid"]


@pytest.mark.parametrize("found,expected", [
    ([], 0), (["sample_swap"], 1), (["case_collision"], -1),
    (["sample_swap", "case_collision"], 0), (["sample_swap", "sample_swap"], 1)])
def test_submit_reward(env, found, expected):
    env.reset(options={"dataset": "sample_swap"})
    _, reward, terminated, truncated, info = env.step(submit(*found))
    assert reward == expected and terminated and not truncated
    # agrees with the scoring in evaluate.py
    s = score_run({"bugs": [{"type": t} for t in info["found"]], "tool_calls": []}, info["truth"])
    assert reward == s["tp"] - s["fp"]


def test_step_limit_truncates_without_bug_reward(env):
    env.reset(options={"dataset": "sample_swap"})
    rewards = []
    truncated = False
    while not truncated:
        _, reward, terminated, truncated, _ = env.step(make_action("find_case_collisions"))
        rewards.append(reward)
    assert rewards == [-STEP_COST] * 15 and not terminated
    with pytest.raises(RuntimeError):
        env.step(submit())


@pytest.mark.parametrize("action", [
    make_action("no_such_tool"), make_action("compare_groups", {"column": "nope"}),
    make_action("submit", {"bugs": "all"}), {"action": 0, "args": "not json"},
    {"action": 0, "args": "[1]"}])
def test_invalid_actions_cost_a_step_but_do_not_crash(env, action):
    env.reset(options={"dataset": "clean"})
    obs, reward, terminated, _, info = env.step(action)
    assert info["invalid"] and reward == -STEP_COST and not terminated
    assert obs["results"][-1]["output"].startswith("ERROR")


def test_truth_is_hidden_until_the_end(env):
    _, info = env.reset(options={"dataset": "sample_swap"})
    obs, _, _, _, step_info = env.step(make_action("find_case_collisions"))
    assert "truth" not in info and "truth" not in step_info
    assert "sample_swap" not in json.dumps(obs)
    assert env.step(submit())[4]["truth"] == ["sample_swap"]


def test_same_seed_gives_the_same_episode(env):
    first = [env.reset(seed=s)[1]["dataset"] for s in range(10)]
    assert first == [env.reset(seed=s)[1]["dataset"] for s in range(10)]
    assert len(set(first)) > 1
    a, b = [run_episode(env, RandomPolicy(), "clean", 3, HEADER) for _ in range(2)]
    assert [(s["action"], s["args"]) for s in a] == [(s["action"], s["args"]) for s in b]


def test_split_has_no_overlap_and_the_same_mix():
    fake = {f"ds{i:03d}": {"bugs": list(BUG_TYPES)[: i % 3]} for i in range(30)}
    split = split_datasets(fake)
    assert not set(split["dev"]) & set(split["test"])
    assert sorted(split["dev"] + split["test"]) == sorted(fake)
    assert [sum(len(fake[d]["bugs"]) == n for d in split["dev"]) for n in (0, 1, 2)] == [3, 3, 3]


def test_rules_policy_solves_every_dataset(env, datasets):
    for name, d in datasets.items():
        end = run_episode(env, RulesPolicy(), name, 0, HEADER)[-1]
        assert end["found"] == d["bugs"]
        assert end["total"] == pytest.approx(len(d["bugs"]) - 5 * STEP_COST)


def test_nothing_policy_scores_zero(env):
    assert run_episode(env, NothingPolicy(), "sample_swap", 0, HEADER)[-1]["total"] == 0


def test_llm_adapter_handles_tools_text_and_nonsense(env):
    call = {"id": "1", "name": "find_case_collisions", "args": {}}
    policy = LLMPolicy(ScriptedClient([
        Reply("", [call, call], 10, 5),                    # two calls: only the first runs
        Reply("I am not sure what to do.", [], 10, 5),     # no action: invalid
        Reply('Done. {"bugs": [{"type": "case_collision"}]}', [], 10, 5)]))  # report as text
    trace = run_episode(env, policy, "case_collision", 0, HEADER)
    assert [s["action"] for s in trace] == ["find_case_collisions", "invalid", "submit"]
    assert trace[-1]["total"] == pytest.approx(1 - 2 * STEP_COST)
    assert trace[-1]["tokens"] == 45 and "not sure" in trace[1]["raw_output"]


def test_prompt_shows_history_but_not_the_answer(env):
    env.reset(options={"dataset": "sample_swap"})
    obs, *_ = env.step(make_action("compare_groups", {"column": "sample"}))
    prompt = LLMPolicy(None).prompt(obs)
    assert "12 groups" in prompt and "14 steps left" in prompt
    assert "sample_swap" not in prompt


def test_failure_categories(env):
    ask = {"id": "1", "name": "check_label_consistency",
           "args": {"col_a": "batch", "col_b": "patient"}}
    wrong = {"id": "2", "name": "submit", "args": {"bugs": [{"type": "batch_patient_confound"}]}}
    policy = LLMPolicy(ScriptedClient([Reply("", [ask])] * 3 + [Reply("", [wrong])]))
    found = failures(run_episode(env, policy, "sample_swap", 0, HEADER))
    assert found == {"missed: never called the tool that shows it", "false alarm",
                     "false alarm contradicted by its own tool output",
                     "same call repeated 3+ times"}


def test_action_count():
    assert len(ACTIONS) == 7
