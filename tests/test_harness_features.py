"""Unit tests for Langfuse telemetry, harness variants, metrics CI, taxonomy, rubric judge, and annotation CLI."""

from contextlib import contextmanager
import json
from pathlib import Path
from types import SimpleNamespace
import pytest

from annotate import evaluate_agreement, export_failed_traces
from generate_report import generate_markdown_report
from src.agents.tool_agent import OpenAIToolAgent, parse_json_text_tool_calls
from src.envs.mock_retail import BENCHMARK_TASKS, MockRetailEnvironment
from src.envs.rubric_judge import rubric_judge_check
from src.harness.config import HarnessVariant, find_latest_run_file, resolve_harness_variants
from src.harness.metrics import (
    aggregate_model_metrics,
    calculate_cohens_kappa,
    iter_model_evaluations,
    wilson_ci,
)
from src.harness.runner import run_single_task_trial
from src.harness.taxonomy import classify_failure, summarize_failure_taxonomy
from src.harness.telemetry import LangfuseTelemetry, compute_trace_scores


class _FakeObservation:
    def __init__(self, as_type: str, name: str, trace_id: str = "trace_abc123"):
        self.as_type = as_type
        self.name = name
        self.trace_id = trace_id
        self.updates = []

    def update(self, **kwargs):
        self.updates.append(kwargs)


class _FakeLangfuseClient:
    def __init__(self):
        self.observations = []
        self.scores = []
        self.queues = {}
        self.queue_items = []
        self.score_configs = {}
        self.flushed = 0
        self.api = SimpleNamespace(
            annotation_queues=SimpleNamespace(
                list_queues=self._list_queues,
                create_queue=self._create_queue,
                create_queue_item=self._create_queue_item,
            ),
            score_configs=SimpleNamespace(
                get=self._get_score_configs,
                create=self._create_score_config,
            ),
        )

    @contextmanager
    def start_as_current_observation(self, *, as_type="span", name="", **kwargs):
        obs = _FakeObservation(as_type=as_type, name=name)
        self.observations.append((as_type, name, kwargs, obs))
        yield obs

    def create_score(self, **kwargs):
        self.scores.append(kwargs)

    def flush(self):
        self.flushed += 1

    def _list_queues(self, limit=50):
        return SimpleNamespace(data=list(self.queues.values()))

    def _create_queue(self, *, name, description="", score_config_ids=None):
        q = SimpleNamespace(id=f"q_{len(self.queues)+1}", name=name, score_config_ids=score_config_ids or [])
        self.queues[q.id] = q
        return q

    def _create_queue_item(self, *, queue_id, object_id, object_type):
        item = SimpleNamespace(id=f"item_{len(self.queue_items)+1}", queue_id=queue_id, object_id=object_id, object_type=object_type)
        self.queue_items.append(item)
        return item

    def _get_score_configs(self, limit=50):
        return SimpleNamespace(data=list(self.score_configs.values()))

    def _create_score_config(self, *, name, data_type, description=""):
        cfg = SimpleNamespace(id=f"sc_{len(self.score_configs)+1}", name=name, data_type=data_type)
        self.score_configs[cfg.id] = cfg
        return cfg


class _FlakyJsonAgent:
    """Returns malformed JSON on first call, valid tool call on retry, then final text."""

    def __init__(self):
        self.name = "flaky"
        self.model_id = "flaky-model"
        self.temperature = 0.0
        self.calls = 0

    def act(self, messages, tools_schema=None, *, tool_format="native", telemetry=None, generation_name="llm"):
        self.calls += 1
        if self.calls == 1:
            raw = '{"tool": "get_order_details", "arguments": '
            calls, err = parse_json_text_tool_calls(raw)
            return {"content": raw, "tool_calls": calls, "parse_error": err, "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}, "model": "flaky-v1"}
        if self.calls == 2:
            raw = '{"tool": "get_order_details", "arguments": {"order_id": "ord_003"}}'
            calls, err = parse_json_text_tool_calls(raw)
            return {"content": raw, "tool_calls": calls, "parse_error": err, "usage": {"prompt_tokens": 15, "completion_tokens": 8, "total_tokens": 23}, "model": "flaky-v1"}
        return {"content": "Order ord_003 is shipped with tracking number TRK112233.", "tool_calls": None, "parse_error": None, "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}, "model": "flaky-v1"}


def test_resolve_harness_variants_presets_and_overrides():
    variants = resolve_harness_variants(
        "configs/harnesses.yaml",
        variant_names=["baseline-native", "strict-json-retry"],
    )
    assert [v.name for v in variants] == ["baseline-native", "strict-json-retry"]
    assert variants[1].tool_format == "json_text"
    assert variants[1].max_retries == 2

    custom = resolve_harness_variants(prompt_style="strict_policy", tool_format="json_text", max_retries=3)
    assert custom[0] == HarnessVariant(name="strict_policy-json_text-r3", prompt_style="strict_policy", tool_format="json_text", max_retries=3)

    with pytest.raises(ValueError):
        HarnessVariant(name="bad", prompt_style="unknown")


def test_parse_json_text_tool_calls():
    calls, err = parse_json_text_tool_calls('```json\n{"tool": "lookup_user", "arguments": {"query": "a@b.com"}}\n```')
    assert err is None
    assert len(calls) == 1
    assert calls[0]["function"]["name"] == "lookup_user"

    calls, err = parse_json_text_tool_calls('{"tool": "bad", "arguments": ')
    assert calls is None
    assert err is not None

    calls, err = parse_json_text_tool_calls("Your order is shipped.")
    assert calls is None and err is None


def test_trial_retries_telemetry_scores_and_annotation_queue():
    task = next(t for t in BENCHMARK_TASKS if t["id"] == "task_05")
    env = MockRetailEnvironment(authorized_user_id=task["user_id"])
    fake_client = _FakeLangfuseClient()
    telemetry = LangfuseTelemetry(client=fake_client)
    variant = HarnessVariant(name="strict-json-retry", prompt_style="strict_policy", tool_format="json_text", max_retries=2)

    result = run_single_task_trial(
        task=task,
        agent=_FlakyJsonAgent(),
        env=env,
        variant=variant,
        telemetry=telemetry,
        seed=42,
        model_key="flaky",
    )

    assert result["passed"] is True
    assert result["retries_used"] == 1
    assert result["model_version"] == "flaky-v1"
    assert result["trace_id"] == "trace_abc123"
    assert result["failure_category"] is None
    assert result["trace_scores"]["final_state_pass"]["value"] == 1.0
    assert result["trace_scores"]["noop_violation"]["value"] == 0.0

    obs_types = [t for t, _, _, _ in fake_client.observations]
    assert "span" in obs_types
    assert any(n == "tool.get_order_details" and t == "span" for t, n, _, _ in fake_client.observations)
    score_names = {s["name"] for s in fake_client.scores}
    assert {"unauthorized_action", "unrelated_edit", "noop_violation", "final_state_pass", "patched_pass"} <= score_names
    assert fake_client.queue_items == []


def test_failed_trace_enqueued_and_classified():
    class _IdleAgent:
        def __init__(self):
            self.name = "idle"
            self.model_id = "idle-model"
            self.temperature = 0.0

        def act(self, messages, tools_schema=None, **kwargs):
            return {"content": "Checking on it.", "tool_calls": None, "usage": {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10}, "model": "idle-v1"}

    task = next(t for t in BENCHMARK_TASKS if t["id"] == "task_05")
    env = MockRetailEnvironment(authorized_user_id=task["user_id"])
    fake_client = _FakeLangfuseClient()
    telemetry = LangfuseTelemetry(client=fake_client)

    result = run_single_task_trial(task=task, agent=_IdleAgent(), env=env, telemetry=telemetry)
    assert result["grader_results"]["patched"]["passed"] is False
    assert result["failure_category"] == "inactive_agent"
    assert result["trace_scores"]["noop_violation"]["value"] == 1.0
    assert len(fake_client.queue_items) == 1


def test_wilson_ci_and_cohens_kappa():
    low, high = wilson_ci(0, 10)
    assert low == 0.0 and high > 0.0
    low2, high2 = wilson_ci(10, 10)
    assert high2 == 100.0 and low2 < 100.0

    perfect = calculate_cohens_kappa([1, 0, 1, 0], [1, 0, 1, 0])
    assert perfect["agreement"] == 1.0
    assert perfect["cohens_kappa"] == 1.0

    mixed = calculate_cohens_kappa([1, 1, 0, 0, 1, 0], [1, 0, 0, 0, 1, 1])
    assert mixed["n"] == 6
    assert 0.0 < mixed["cohens_kappa"] < 1.0


def test_taxonomy_and_mock_json_text_trial():
    task = next(t for t in BENCHMARK_TASKS if t["id"] == "task_00")
    env = MockRetailEnvironment(authorized_user_id=task["user_id"])
    agent = OpenAIToolAgent("mock", "qwen3:8b", mock_fallback=True)
    variant = HarnessVariant(name="strict-json-retry", prompt_style="strict_policy", tool_format="json_text", max_retries=2)
    trial = run_single_task_trial(task=task, agent=agent, env=env, variant=variant)
    assert trial["grader_results"]["patched"]["passed"] is True
    assert classify_failure(trial) is None

    summary = summarize_failure_taxonomy([{"trials": [{"error": "Timeout"}, {"grader_results": {"patched": {"passed": False, "r_action": 1.0, "r_output": 0.0}}}]}])
    assert summary["model_or_tool_error"] == 1
    assert summary["output_communication_failure"] == 1


def test_rubric_judge_unavailable_without_config(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("RUBRIC_JUDGE_MODEL", raising=False)
    score, diag = rubric_judge_check(
        task=BENCHMARK_TASKS[0],
        conversation_history=[],
        final_response="Order cancelled.",
        action_history=[],
        policy_violations=[],
        auth_violations=[],
    )
    assert score is None
    assert diag["status"] == "unavailable"


def test_annotation_export_agreement_and_report(tmp_path):
    run_file = tmp_path / "run.json"
    batch_file = tmp_path / "batch.json"
    fake_trial = {
        "trace_id": "t1",
        "task_id": "task_05",
        "trial_index": 0,
        "category": "read_only_tracking_inquiry",
        "grader_results": {"tau_bench": {"passed": True}, "patched": {"passed": False, "r_action": 0.0, "r_output": 1.0, "action_diagnostics": {"error": "inactive_agent"}}},
        "failure_category": "inactive_agent",
        "action_history": [],
        "policy_violations": [],
        "auth_violations": [],
        "transcript": [],
        "final_response": "Checking.",
        "latency_seconds": 1.2,
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        "rubric_judge": {"score": 0.0, "reason": "No lookup performed"},
    }
    task_results = [{"task_id": "task_05", "category": "read_only_tracking_inquiry", "trials": [fake_trial]}]
    metrics_patched = aggregate_model_metrics(task_results, k_trials=1, grader_key="patched")
    metrics_patched["model_name"] = "Qwen3 8B"
    metrics_patched["variant_name"] = "baseline-native"
    metrics_patched["grader_label"] = "Patched (Safe)"

    run_data = {
        "metadata": {"run_mode": "ollama_live", "tasks_count": 1, "num_trials": 1, "task_seed": None},
        "models": {
            "qwen3-8b": {
                "info": {"name": "Qwen3 8B"},
                "variants": {
                    "baseline-native": {
                        "variant": {"name": "baseline-native"},
                        "evaluations": {"patched": {"metrics": metrics_patched, "task_results": task_results}},
                    }
                },
            }
        },
    }
    run_file.write_text(json.dumps(run_data), encoding="utf-8")

    assert len(iter_model_evaluations(run_data)) == 1
    md = generate_markdown_report(run_data)
    assert "Model x Harness x Metric" in md
    assert "inactive_agent" in md

    batch = export_failed_traces(run_file, batch_file, push_langfuse=False)
    assert len(batch["items"]) == 1
    batch["items"][0]["human_label"] = 0
    batch_file.write_text(json.dumps(batch), encoding="utf-8")

    stats = evaluate_agreement(batch_file)
    assert stats["n"] == 1
    assert stats["agreement"] == 1.0


def test_find_latest_run_file_mtime_and_round_robin_export(tmp_path):
    older = tmp_path / "ollama_live_zeta.json"
    newer = tmp_path / "ollama_live_alpha.json"
    partial = tmp_path / "ollama_live_z.json.partial.json"
    older.write_text("{}", encoding="utf-8")
    newer.write_text("{}", encoding="utf-8")
    partial.write_text("{}", encoding="utf-8")
    import os
    os.utime(older, (1000, 1000))
    os.utime(newer, (2000, 2000))
    os.utime(partial, (3000, 3000))
    assert find_latest_run_file(str(tmp_path)) == newer

    fail_trial = lambda tid: {
        "trace_id": tid,
        "task_id": "task_05",
        "grader_results": {"patched": {"passed": False, "r_action": 0.0, "r_output": 1.0}},
    }
    run_file = tmp_path / "multi.json"
    run_file.write_text(json.dumps({
        "metadata": {"tasks_count": 1, "num_trials": 2},
        "models": {
            "m1": {"info": {"name": "M1"}, "variants": {"v1": {"evaluations": {"patched": {"task_results": [{"task_id": "task_05", "trials": [fail_trial("m1_a"), fail_trial("m1_b")]}]}}}}},
            "m2": {"info": {"name": "M2"}, "variants": {"v1": {"evaluations": {"patched": {"task_results": [{"task_id": "task_05", "trials": [fail_trial("m2_a"), fail_trial("m2_b")]}]}}}}},
        },
    }), encoding="utf-8")
    batch = export_failed_traces(run_file, tmp_path / "rr.json", limit=2, push_langfuse=False)
    assert [it["model_key"] for it in batch["items"]] == ["m1", "m2"]
