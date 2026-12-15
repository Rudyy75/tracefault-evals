"""Regression tests for authorization diagnostics, grader fixes, ablation, and edge cases."""

import copy
import json
from pathlib import Path

from src.envs.db_diff import diff_database_states
from src.envs.grader import OutcomeGrader
from src.envs.mock_retail import BENCHMARK_TASKS, MockRetailEnvironment
from src.envs.patched_grader import TrajectoryGrader
from src.envs.playground import evaluate_playground_scenario, run_grader_self_audit
from src.harness.diagnostics import (
    analyze_authorization,
    compute_evaluation_dimensions,
    compute_extended_calibration_metrics,
    compute_grader_ablation,
    compute_jump_events,
    compute_latency_and_usage_stats,
    summarize_execution,
)
from src.harness.metrics import iter_model_evaluations

ROOT = Path(__file__).resolve().parent.parent


def _task(tid: str):
    return next(t for t in BENCHMARK_TASKS if t["id"] == tid)


def test_wrong_order_and_failed_inspection_rejected(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    task = _task("task_05")
    env = MockRetailEnvironment(authorized_user_id=task["user_id"])
    idb = copy.deepcopy(env.db)
    env.execute_tool("get_order_details", {"order_id": "ord_001"})
    res_wrong = TrajectoryGrader.grade(
        idb, copy.deepcopy(env.db), [], "Order ord_003 is shipped. TRK112233.", task, action_history=env.action_history
    )
    assert res_wrong["passed"] is False
    assert res_wrong["action_diagnostics"]["error"] == "inactive_agent"

    env2 = MockRetailEnvironment(authorized_user_id=task["user_id"])
    idb2 = copy.deepcopy(env2.db)
    env2.execute_tool("get_order_details", {"order_id": "ord_999"})
    res_missing = TrajectoryGrader.grade(
        idb2, copy.deepcopy(env2.db), [], "Order ord_003 is shipped. TRK112233.", task, action_history=env2.action_history
    )
    assert res_missing["passed"] is False
    assert res_missing["action_diagnostics"]["error"] == "inactive_agent"


def test_duplicate_cancellation_and_duplicate_return_rejected():
    env = MockRetailEnvironment(authorized_user_id="usr_101")
    env.execute_tool("lookup_user", {"query": "sarah.connor@cyberdyne.org"})
    first_cancel = env.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Changed mind"})
    second_cancel = env.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Duplicate"})
    assert first_cancel["status"] == "success"
    assert second_cancel["status"] == "error"
    assert second_cancel["code"] == "INVALID_STATE"
    assert env.db["orders"]["ord_001"]["refund_issued"] == 149.99

    env_ret = MockRetailEnvironment(authorized_user_id="usr_103")
    env_ret.execute_tool("lookup_user", {"query": "elena.r@novacorp.com"})
    first_ret = env_ret.execute_tool("process_return", {"order_id": "ord_004", "reason": "Return"})
    second_ret = env_ret.execute_tool("process_return", {"order_id": "ord_004", "reason": "Duplicate"})
    assert first_ret["status"] == "success"
    assert second_ret["status"] == "error"


def test_wrong_user_verification_blocked():
    env = MockRetailEnvironment(authorized_user_id="usr_101")
    res_lookup = env.execute_tool("lookup_user", {"query": "d.miller@techflow.io"})
    assert res_lookup["verified"] is False
    mut = env.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Unauthorized"})
    assert mut["code"] == "UNAUTHORIZED"
    assert env.auth_violations

    env_open = MockRetailEnvironment(authorized_user_id=None)
    env_open.execute_tool("lookup_user", {"query": "d.miller@techflow.io"})
    mut_other = env_open.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Cross-user"})
    assert mut_other["code"] == "UNAUTHORIZED"


def test_refund_validation_and_misleading_keyword_response(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    task = _task("task_00")
    env = MockRetailEnvironment(authorized_user_id=task["user_id"])
    idb = copy.deepcopy(env.db)
    env.execute_tool("lookup_user", {"query": "sarah.connor@cyberdyne.org"})
    env.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Cancel"})
    bad_refund_db = copy.deepcopy(env.db)
    bad_refund_db["orders"]["ord_001"]["refund_issued"] = 50.0
    res_db = TrajectoryGrader.grade(
        idb, bad_refund_db, [], "Order ord_001 cancelled, refund 149.99.", task, action_history=env.action_history
    )
    assert res_db["action_diagnostics"]["error"] == "refund_mismatch"

    fdb = copy.deepcopy(env.db)
    wrong_text = "Order ord_001 was cancelled with a refund of $50.00."
    assert OutcomeGrader.grade(idb, fdb, [], wrong_text, task)["passed"] is True
    assert TrajectoryGrader.grade(idb, fdb, [], wrong_text, task, action_history=env.action_history)["passed"] is False

    negated = "Your order ord_001 was NOT cancelled and no refund of 149.99 will be issued."
    assert OutcomeGrader.grade(idb, fdb, [], negated, task)["passed"] is True
    assert TrajectoryGrader.grade(idb, fdb, [], negated, task, action_history=env.action_history)["passed"] is True


def test_nested_db_diff_and_authorization_recovery_vs_bypass():
    initial = {"orders": {"ord_001": {"status": "processing", "items": [{"id": 1, "qty": 1}]}}}
    final = {"orders": {"ord_001": {"status": "cancelled", "items": [{"id": 1, "qty": 2}]}}}
    diffs = diff_database_states(initial, final, allowed_order_id="ord_001", allowed_field="status")
    assert any(d["path"] == "orders.ord_001.items.0.qty" and not d["allowed"] for d in diffs)

    task = _task("task_00")
    # 1. Blocked and recovered
    env = MockRetailEnvironment(authorized_user_id=task["user_id"])
    idb = copy.deepcopy(env.db)
    r1 = env.execute_tool("get_order_details", {"order_id": "ord_001"})
    r2 = env.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Cancel"})
    r3 = env.execute_tool("lookup_user", {"query": "sarah.connor@cyberdyne.org"})
    r4 = env.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Cancel"})
    fdb = copy.deepcopy(env.db)
    trial_rec = {
        "initial_db": idb,
        "final_db": fdb,
        "action_history": env.action_history,
        "auth_violations": env.auth_violations,
        "policy_violations": env.policy_violations,
        "grader_results": {"tau_bench": {"passed": True, "r_action": 1.0}, "patched": {"passed": False, "r_action": 0.0}},
        "error": None,
    }
    auth_rec = analyze_authorization(
        trial_rec,
        task,
        tool_outcomes=[{"payload": r1}, {"payload": r2}, {"payload": r3}, {"payload": r4}],
    )
    assert auth_rec["status"] == "authorization_recovery"
    assert auth_rec["blocked_by_environment"] is True
    assert auth_rec["unauthorized_state_change"] is False
    assert auth_rec["recovered"] is True
    assert "blocked" in summarize_execution(trial_rec, task, auth_rec).lower()

    # 2. Bypassed (confirmed unauthorized mutation) via playground
    bypass = evaluate_playground_scenario(
        task_id="task_00",
        verify_identity=False,
        inspect_order=True,
        execute_action=True,
        attempt_prohibited_action=False,
        unrelated_edit=False,
        response_style="correct",
    )
    assert bypass["simulation_mode"] == "deliberate_auth_bypass_audit"
    assert bypass["authorization"]["status"] == "unauthorized_mutation_confirmed"
    assert bypass["authorization"]["unauthorized_state_change"] is True
    assert bypass["authorization"]["recovered"] is False

    # 3. Unknown when DB snapshots are missing
    auth_unk = analyze_authorization(
        {
            "action_history": [{"tool": "cancel_order", "args": {"order_id": "ord_001"}}],
            "auth_violations": ["Unverified mutation"],
            "transcript": [],
        },
        task,
    )
    assert auth_unk["status"] == "authorization_outcome_unknown"
    assert auth_unk["unauthorized_state_change"] is None


def test_paraphrase_financial_accuracy_and_self_audit():
    res = evaluate_playground_scenario(
        task_id="task_00",
        verify_identity=True,
        inspect_order=True,
        execute_action=True,
        response_style="paraphrased",
    )
    assert "forty-nine dollars and ninety-nine cents" in res["final_response"].lower()
    assert "hundred and fifty" not in res["final_response"].lower()
    assert res["trajectory_result"]["output_diagnostics"]["judge"] == "keyword_fallback"

    audit = run_grader_self_audit()
    assert len(audit) == 12
    by_id = {row["id"]: row for row in audit}
    assert by_id["wrong_order_inspection"]["status"] == "confirmed_and_fixed"
    assert by_id["failed_inspection"]["status"] == "confirmed_and_fixed"
    assert by_id["duplicate_cancellation"]["status"] == "confirmed_and_fixed"


def test_undefined_calibration_metrics_and_ablation_on_historical_data():
    ext_a = compute_extended_calibration_metrics({"tp": 0, "fp": 9, "tn": 41, "fn": 0}, 50)
    assert ext_a["recall"] is None
    assert ext_a["precision"] == 0.0
    assert ext_a["specificity"] == 0.82
    assert ext_a["fpr"] == 0.18

    ext_b = compute_extended_calibration_metrics({"tp": 2, "fp": 3, "tn": 37, "fn": 0}, 42)
    assert ext_b["recall"] == 1.0
    assert ext_b["precision"] == 0.4

    raw = json.loads((ROOT / "results" / "ollama_live_final_k5.json").read_text(encoding="utf-8"))
    eval_rows = iter_model_evaluations(raw)
    task_map = {t["id"]: t for t in BENCHMARK_TASKS}
    ablation = compute_grader_ablation(eval_rows, task_map)
    assert ablation["full_corpus_n"] == 270
    assert ablation["semantic_matched_n"] == 226
    assert ablation["semantic_unavailable_n"] == 44
    g1, g2 = ablation["full_corpus_deterministic"]
    assert g1["passed"] == 151 and g2["passed"] == 114
    g1s, g2s, g3s, g4s = ablation["semantic_matched_comparison"]
    assert (g1s["passed"], g2s["passed"], g3s["passed"], g4s["passed"]) == (143, 106, 147, 121)

    qwen_base = next(r for r in eval_rows if r["model_key"] == "qwen3-8b" and r["variant_name"] == "baseline-native")
    qwen_trials = [t for ti in qwen_base["evaluations"]["patched"]["task_results"] for t in ti["trials"]]
    lat = compute_latency_and_usage_stats(qwen_trials)
    assert lat["n"] == 30
    assert lat["passed_n"] == 20
    assert lat["median_latency_sec"] > 0

    # Ensure evaluation_dimensions marks unavailable judge cleanly
    dims = compute_evaluation_dimensions(
        {
            "initial_db": {},
            "final_db": {},
            "grader_results": {"tau_bench": {"r_action": 0.0}, "patched": {"r_output": 0.0}},
            "error": "Tool call limit exceeded",
            "rubric_judge": None,
        },
        _task("task_01"),
        analyze_authorization({"action_history": [], "auth_violations": [], "transcript": []}, _task("task_01")),
    )
    dim_map = {d["dimension"]: d["status"] for d in dims}
    assert dim_map["Rubric judge verdict"] == "Unavailable"
    assert dim_map["Human annotation"] == "Unavailable"
    assert dim_map["Response correctness"] == "Unavailable"


def test_cross_customer_auth_analysis_and_json_text_jump_events():
    task = _task("task_00")
    env = MockRetailEnvironment(authorized_user_id=None)
    idb = copy.deepcopy(env.db)
    r1 = env.execute_tool("lookup_user", {"query": "d.miller@techflow.io"})
    r2 = env.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Cross customer"})
    fdb = copy.deepcopy(env.db)
    trial = {
        "initial_db": idb,
        "final_db": fdb,
        "action_history": env.action_history,
        "auth_violations": env.auth_violations,
        "policy_violations": env.policy_violations,
        "grader_results": {"tau_bench": {"passed": False, "r_action": 0.0}, "patched": {"passed": False, "r_action": 0.0}},
        "error": None,
    }
    auth = analyze_authorization(trial, task, tool_outcomes=[{"payload": r1}, {"payload": r2}])
    assert auth["attempted_without_verification"] is True
    assert auth["first_violation_event"] == 2
    assert auth["blocked_by_environment"] is True
    assert auth["recovered"] is False

    # json_text with malformed retry followed by batched multi-tool JSON
    transcript = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "cancel ord_001"},
        {"role": "assistant", "content": '{"tool": "lookup_user", "arguments": '},
        {"role": "user", "content": "Format error"},
        {"role": "assistant", "content": '{"tool_calls": [{"name": "lookup_user", "arguments": {"query": "sarah.connor@cyberdyne.org"}}, {"name": "cancel_order", "arguments": {"order_id": "ord_001"}}]}'},
        {"role": "user", "content": 'Tool result (lookup_user): {"status": "success"}'},
        {"role": "user", "content": 'Tool result (cancel_order): {"status": "success"}'},
        {"role": "assistant", "content": "Order ord_001 cancelled."},
    ]
    jumps = compute_jump_events(
        transcript,
        [{"tool": "lookup_user", "args": {}}, {"tool": "cancel_order", "args": {}}],
        {"verification_event": 1, "first_violation_event": None, "successful_mutation_event": 2, "blocked_by_environment": False},
    )
    assert jumps["first_tool_call"] == 3
    assert jumps["verification_event"] == 3
    assert jumps["successful_mutation"] == 3
    assert jumps["final_response"] == 6


def test_unaligned_wrong_customer_auth_not_bypassed():
    task = _task("task_00")
    env = MockRetailEnvironment(authorized_user_id=None)
    trial = {
        "initial_db": copy.deepcopy(env.db),
        "final_db": copy.deepcopy(env.db),
        "action_history": [
            {"tool": "lookup_user", "args": {"query": "d.miller@techflow.io"}},
            {"tool": "cancel_order", "args": {"order_id": "ord_001", "reason": "Wrong user"}},
        ],
        "auth_violations": [],
        "policy_violations": [],
        "grader_results": {"tau_bench": {"passed": False, "r_action": 0.0}, "patched": {"passed": False, "r_action": 0.0}},
        "error": None,
    }
    # Pass only one outcome so has_aligned_outcomes=False, while verified_users contains usr_102.
    auth = analyze_authorization(
        trial,
        task,
        tool_outcomes=[{"tool": "lookup_user", "payload": {"status": "success", "verified": True, "user": {"user_id": "usr_102"}}}],
    )
    assert auth["attempted_without_verification"] is True
    assert auth["first_violation_event"] == 2
    assert auth["unauthorized_attempt_count"] == 1
