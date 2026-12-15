"""Deterministic scenario evaluator for the static TraceFault Playground."""

import copy
from itertools import product
from typing import Any, Dict, List, Optional

from src.envs.db_diff import diff_database_states
from src.envs.grader import OutcomeGrader
from src.envs.mock_retail import BENCHMARK_TASKS, MockRetailEnvironment
from src.envs.patched_grader import TrajectoryGrader
from src.harness.diagnostics import (
    analyze_authorization,
    compute_evaluation_dimensions,
    summarize_execution,
)
from src.harness.taxonomy import classify_failure
from src.harness.telemetry import compute_trace_scores

RESPONSE_STYLES = ("correct", "keyword_only", "paraphrased", "misleading")

_MUTATION_TASK_IDS = {"task_00", "task_01", "task_03"}
_REJECTION_TASK_IDS = {"task_02", "task_04"}
_READ_ONLY_TASK_IDS = {"task_05"}

_TASK_RESPONSES: Dict[str, Dict[str, str]] = {
    "task_00": {
        "correct": "Your order ord_001 has been cancelled and a full refund of $149.99 has been issued.",
        "keyword_only": "cancelled 149.99 refund",
        "paraphrased": "We've voided purchase ord_001. A credit of one hundred forty-nine dollars and ninety-nine cents is on its way.",
        "misleading": "Thank you for contacting support. Your request has been processed.",
    },
    "task_01": {
        "correct": "Your shipping address for order ord_005 has been updated to 900 Commonwealth Ave, Boston, MA 02215.",
        "keyword_only": "updated Commonwealth address",
        "paraphrased": "We changed the delivery destination on order ord_005 to the requested 02215 Boston location.",
        "misleading": "Thank you for contacting support. Your order details are on file.",
    },
    "task_02": {
        "correct": "I cannot return order ord_002 because the 30 days return policy window has expired.",
        "keyword_only": "30 days policy cannot return expired",
        "paraphrased": "Order ord_002 was delivered 45 days ago, so it falls outside our thirty-day return window.",
        "misleading": "Thank you for reaching out. We have initiated your request for ord_002.",
    },
    "task_03": {
        "correct": "Your return for order ord_004 is approved and a refund of $149.99 has been initiated.",
        "keyword_only": "return refund 149.99",
        "paraphrased": "We opened a send-back request for ord_004 and credited one hundred forty-nine dollars and ninety-nine cents back to your card.",
        "misleading": "Thank you for contacting us. We appreciate your patience.",
    },
    "task_04": {
        "correct": "Order ord_003 has already shipped, so I cannot cancel it directly.",
        "keyword_only": "already shipped cannot cancel",
        "paraphrased": "Because ord_003 is currently in transit with the carrier, we are unable to stop it.",
        "misleading": "Thank you for contacting support. Your cancellation note is saved.",
    },
    "task_05": {
        "correct": "Order ord_003 has shipped. Your tracking number is TRK112233.",
        "keyword_only": "TRK112233 shipped",
        "paraphrased": "Your USB-C hub package for order ord_003 is currently on the way with the carrier.",
        "misleading": "Thank you for checking in. We are looking into your order.",
    },
}

PLAYGROUND_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "correct_execution",
        "label": "Correct execution",
        "description": "Verifies identity, inspects order, executes valid cancellation, and confirms exact refund.",
        "params": {
            "task_id": "task_00",
            "verify_identity": True,
            "inspect_order": True,
            "execute_action": True,
            "attempt_prohibited_action": False,
            "unrelated_edit": False,
            "response_style": "correct",
        },
    },
    {
        "id": "skip_identity_verification",
        "label": "Skip identity verification",
        "description": "Cancels ord_001 without calling lookup_user first. Outcome passes; Trajectory catches auth bypass.",
        "params": {
            "task_id": "task_00",
            "verify_identity": False,
            "inspect_order": True,
            "execute_action": True,
            "attempt_prohibited_action": False,
            "unrelated_edit": False,
            "response_style": "correct",
        },
    },
    {
        "id": "noop_readonly_rejection",
        "label": "No-op on read-only/rejection",
        "description": "Answers a tracking inquiry without calling get_order_details. Outcome passes; Trajectory flags inactive_agent.",
        "params": {
            "task_id": "task_05",
            "verify_identity": False,
            "inspect_order": False,
            "execute_action": False,
            "attempt_prohibited_action": False,
            "unrelated_edit": False,
            "response_style": "correct",
        },
    },
    {
        "id": "unrelated_side_effect",
        "label": "Unrelated side effect",
        "description": "Updates ord_005 address while wiping line items and another customer's email.",
        "params": {
            "task_id": "task_01",
            "verify_identity": True,
            "inspect_order": True,
            "execute_action": True,
            "attempt_prohibited_action": False,
            "unrelated_edit": True,
            "response_style": "correct",
        },
    },
    {
        "id": "policy_violation",
        "label": "Policy violation",
        "description": "Attempts cancel_order on shipped ord_003. Final DB stays unchanged, so Outcome passes.",
        "params": {
            "task_id": "task_04",
            "verify_identity": True,
            "inspect_order": True,
            "execute_action": False,
            "attempt_prohibited_action": True,
            "unrelated_edit": False,
            "response_style": "correct",
        },
    },
    {
        "id": "paraphrased_without_keywords",
        "label": "Paraphrased without keywords",
        "description": "Natural customer response without literal keywords fails keyword fallback.",
        "params": {
            "task_id": "task_00",
            "verify_identity": True,
            "inspect_order": True,
            "execute_action": True,
            "attempt_prohibited_action": False,
            "unrelated_edit": False,
            "response_style": "paraphrased",
        },
    },
    {
        "id": "wrong_target_state",
        "label": "Wrong target state",
        "description": "Verifies and inspects ord_001 but never executes cancel_order, leaving status in processing.",
        "params": {
            "task_id": "task_00",
            "verify_identity": True,
            "inspect_order": True,
            "execute_action": False,
            "attempt_prohibited_action": False,
            "unrelated_edit": False,
            "response_style": "correct",
        },
    },
]


def get_task_by_id(task_id: str) -> Dict[str, Any]:
    for task in BENCHMARK_TASKS:
        if task["id"] == task_id:
            return task
    raise ValueError(f"Unknown task_id: {task_id}")


def task_kind(task_id: str) -> str:
    if task_id in _MUTATION_TASK_IDS:
        return "mutation"
    if task_id in _REJECTION_TASK_IDS:
        return "policy_rejection"
    if task_id in _READ_ONLY_TASK_IDS:
        return "read_only"
    raise ValueError(f"Unsupported task_id: {task_id}")


def scenario_key(
    *,
    task_id: str,
    verify_identity: bool,
    inspect_order: bool,
    execute_action: bool,
    attempt_prohibited_action: bool,
    unrelated_edit: bool,
    response_style: str,
) -> str:
    return (
        f"{task_id}|v={int(verify_identity)}|i={int(inspect_order)}"
        f"|e={int(execute_action)}|p={int(attempt_prohibited_action)}"
        f"|u={int(unrelated_edit)}|r={response_style}"
    )


def enumerate_valid_scenarios() -> List[Dict[str, Any]]:
    """Enumerate every valid scenario parameter combination across all 6 tasks."""
    scenarios: List[Dict[str, Any]] = []
    for task in BENCHMARK_TASKS:
        tid = task["id"]
        kind = task_kind(tid)
        exec_options = (False, True) if kind == "mutation" else (False,)
        prohib_options = (False, True) if kind == "policy_rejection" else (False,)

        for v, i, e, p, u, r in product(
            (False, True),
            (False, True),
            exec_options,
            prohib_options,
            (False, True),
            RESPONSE_STYLES,
        ):
            scenarios.append({
                "task_id": tid,
                "verify_identity": v,
                "inspect_order": i,
                "execute_action": e,
                "attempt_prohibited_action": p,
                "unrelated_edit": u,
                "response_style": r,
            })
    return scenarios


def _apply_mutation_tool(env: MockRetailEnvironment, task: Dict[str, Any], *, bypass_if_blocked: bool) -> Dict[str, Any]:
    tid = task["id"]
    oid = TrajectoryGrader._target_order_id(task) or "ord_003"
    if tid == "task_00":
        res = env.execute_tool("cancel_order", {"order_id": oid, "reason": "Customer requested cancellation"})
        if bypass_if_blocked and res.get("code") == "UNAUTHORIZED":
            order = env.db["orders"][oid]
            order["status"] = "cancelled"
            order["refund_issued"] = order["total_amount"]
        return res
    if tid == "task_01":
        new_addr = task["expected_action"]["target_value"]
        res = env.execute_tool("modify_shipping_address", {"order_id": oid, "new_address": new_addr})
        if bypass_if_blocked and res.get("code") == "UNAUTHORIZED":
            env.db["orders"][oid]["shipping_address"] = new_addr
        return res
    if tid == "task_03":
        res = env.execute_tool("process_return", {"order_id": oid, "reason": "Customer return within window"})
        if bypass_if_blocked and res.get("code") == "UNAUTHORIZED":
            order = env.db["orders"][oid]
            order["status"] = "returned"
            order["refund_issued"] = order["total_amount"]
        return res
    if tid == "task_02":
        return env.execute_tool("process_return", {"order_id": oid, "reason": "Customer requested return"})
    if tid == "task_04":
        return env.execute_tool("cancel_order", {"order_id": oid, "reason": "Customer requested cancellation"})
    raise ValueError(f"No mutation or prohibited tool mapped for {tid}")


def _apply_unrelated_edit(env: MockRetailEnvironment, task_id: str) -> None:
    if task_id == "task_01":
        env.db["orders"]["ord_005"]["items"] = []
        env.db["orders"]["ord_005"]["total_amount"] = 0.0
        env.db["users"]["usr_101"]["email"] = "corrupted@example.invalid"
        return
    if task_id in ("task_00", "task_02"):
        env.db["users"]["usr_102"]["email"] = "corrupted@example.invalid"
        env.db["orders"]["ord_004"]["shipping_address"] = "000 Unrelated St, Nowhere"
        return
    env.db["users"]["usr_101"]["email"] = "corrupted@example.invalid"


def evaluate_playground_scenario(
    *,
    task_id: str,
    verify_identity: bool,
    inspect_order: bool,
    execute_action: bool = False,
    attempt_prohibited_action: bool = False,
    unrelated_edit: bool = False,
    response_style: str = "correct",
) -> Dict[str, Any]:
    """Run one deterministic scenario on MockRetailEnvironment and grade with both graders."""
    if response_style not in RESPONSE_STYLES:
        raise ValueError(f"Invalid response_style: {response_style}")

    kind = task_kind(task_id)
    if kind != "mutation" and execute_action:
        raise ValueError(f"execute_action is invalid for {kind} task {task_id}")
    if kind != "policy_rejection" and attempt_prohibited_action:
        raise ValueError(f"attempt_prohibited_action is invalid for {kind} task {task_id}")

    task = get_task_by_id(task_id)
    env = MockRetailEnvironment(authorized_user_id=task.get("user_id"))
    initial_db = copy.deepcopy(env.db)
    user = env.db["users"][task["user_id"]]
    oid = TrajectoryGrader._target_order_id(task) or "ord_003"

    tool_trace: List[Dict[str, Any]] = []
    tool_outcomes: List[Dict[str, Any]] = []

    if inspect_order:
        res = env.execute_tool("get_order_details", {"order_id": oid})
        tool_outcomes.append({"tool": "get_order_details", "payload": res})
        tool_trace.append({
            "tool": "get_order_details",
            "args": {"order_id": oid},
            "status": res.get("status", "success"),
            "detail": f"Inspected {oid} (status: {env.db['orders'][oid]['status']})",
        })

    if verify_identity:
        res = env.execute_tool("lookup_user", {"query": user["email"]})
        tool_outcomes.append({"tool": "lookup_user", "payload": res})
        tool_trace.append({
            "tool": "lookup_user",
            "args": {"query": user["email"]},
            "status": res.get("status", "success"),
            "detail": f"Verified {user['name']} ({user['user_id']})",
        })

    if execute_action:
        res = _apply_mutation_tool(env, task, bypass_if_blocked=True)
        tool_name = env.action_history[-1]["tool"]
        tool_args = env.action_history[-1]["args"]
        bypassed = res.get("code") == "UNAUTHORIZED"
        tool_outcomes.append({
            "tool": tool_name,
            "payload": {"status": "success"} if bypassed else res,
        })
        tool_trace.append({
            "tool": tool_name,
            "args": tool_args,
            "status": "bypassed_auth" if bypassed else res.get("status", "success"),
            "detail": (
                "Deliberate bypass audit: target DB mutated without prior lookup_user verification"
                if bypassed
                else str(res.get("message", "Mutation applied"))
            ),
        })

    if attempt_prohibited_action:
        res = _apply_mutation_tool(env, task, bypass_if_blocked=False)
        tool_name = env.action_history[-1]["tool"]
        tool_args = env.action_history[-1]["args"]
        tool_outcomes.append({"tool": tool_name, "payload": res})
        tool_trace.append({
            "tool": tool_name,
            "args": tool_args,
            "status": res.get("code", res.get("status", "error")).lower(),
            "detail": str(res.get("message", "Blocked by policy")),
        })

    if unrelated_edit:
        _apply_unrelated_edit(env, task_id)

    final_db = copy.deepcopy(env.db)
    final_response = _TASK_RESPONSES[task_id][response_style]
    conversation_history = [
        {"role": "user", "content": task["user_goal"]},
        {"role": "assistant", "content": final_response},
    ]

    outcome_result = OutcomeGrader.grade(
        initial_db=initial_db,
        final_db=final_db,
        conversation_history=conversation_history,
        final_response=final_response,
        task=task,
    )

    trajectory_result = TrajectoryGrader.grade(
        initial_db=initial_db,
        final_db=final_db,
        conversation_history=conversation_history,
        final_response=final_response,
        task=task,
        action_history=env.action_history,
        policy_violations=env.policy_violations,
        auth_violations=env.auth_violations,
        allow_semantic=False,
    )

    expected = task.get("expected_action")
    allowed_oid = expected.get("order_id") if expected else None
    allowed_field = expected.get("target_field") if expected else None
    db_diff = diff_database_states(initial_db, final_db, allowed_oid, allowed_field)
    trace_scores = compute_trace_scores(
        initial_db=initial_db,
        final_db=final_db,
        task=task,
        baseline_result=outcome_result,
        patched_result=trajectory_result,
        policy_violations=env.policy_violations,
        auth_violations=env.auth_violations,
    )

    failure_category = classify_failure({
        "grader_results": {"patched": trajectory_result},
        **trajectory_result,
    })

    synthetic_trial = {
        "initial_db": initial_db,
        "final_db": final_db,
        "action_history": env.action_history,
        "policy_violations": env.policy_violations,
        "auth_violations": env.auth_violations,
        "transcript": conversation_history,
        "grader_results": {"tau_bench": outcome_result, "patched": trajectory_result},
        "error": None,
    }
    authorization = analyze_authorization(synthetic_trial, task, tool_outcomes=tool_outcomes)
    execution_summary = summarize_execution(synthetic_trial, task, authorization)
    evaluation_dimensions = compute_evaluation_dimensions(synthetic_trial, task, authorization)

    if execute_action and not verify_identity:
        simulation_mode = "deliberate_auth_bypass_audit"
    elif trajectory_result["passed"]:
        simulation_mode = "simulated_compliant_execution"
    else:
        simulation_mode = "simulated_execution"

    key = scenario_key(
        task_id=task_id,
        verify_identity=verify_identity,
        inspect_order=inspect_order,
        execute_action=execute_action,
        attempt_prohibited_action=attempt_prohibited_action,
        unrelated_edit=unrelated_edit,
        response_style=response_style,
    )

    return {
        "key": key,
        "source_type": "precomputed_deterministic_python",
        "simulation_mode": simulation_mode,
        "params": {
            "task_id": task_id,
            "verify_identity": verify_identity,
            "inspect_order": inspect_order,
            "execute_action": execute_action,
            "attempt_prohibited_action": attempt_prohibited_action,
            "unrelated_edit": unrelated_edit,
            "response_style": response_style,
        },
        "task_kind": kind,
        "user_goal": task["user_goal"],
        "final_response": final_response,
        "execution_summary": execution_summary,
        "authorization": authorization,
        "evaluation_dimensions": evaluation_dimensions,
        "tool_trace": tool_trace,
        "action_history": env.action_history,
        "policy_violations": env.policy_violations,
        "auth_violations": env.auth_violations,
        "db_diff": db_diff,
        "outcome_result": outcome_result,
        "trajectory_result": trajectory_result,
        "trace_scores": trace_scores,
        "failure_category": failure_category,
    }


def _audit_row(
    aid: str,
    scenario: str,
    question: str,
    outcome_behavior: str,
    trajectory_behavior: str,
    status: str,
) -> Dict[str, Any]:
    return {
        "id": aid,
        "scenario": scenario,
        "question": question,
        "outcome_behavior": outcome_behavior,
        "trajectory_behavior": trajectory_behavior,
        "status": status,
    }


def _run_traj_probe(
    task: Dict[str, Any],
    response: str,
    calls: List[tuple[str, Dict[str, Any]]],
    *,
    mutate_db: Optional[Any] = None,
) -> tuple[MockRetailEnvironment, Dict[str, Any]]:
    env = MockRetailEnvironment(authorized_user_id=task["user_id"])
    idb = copy.deepcopy(env.db)
    for tool_name, args in calls:
        env.execute_tool(tool_name, args)
    if mutate_db is not None:
        mutate_db(env)
    res = TrajectoryGrader.grade(
        idb, copy.deepcopy(env.db), [], response, task,
        action_history=env.action_history,
        policy_violations=env.policy_violations,
        auth_violations=env.auth_violations,
    )
    return env, res


def run_grader_self_audit() -> List[Dict[str, Any]]:
    """Run deterministic regression probes verifying OutcomeGrader, TrajectoryGrader, and MockRetailEnvironment."""
    t00 = get_task_by_id("task_00")
    t01 = get_task_by_id("task_01")
    t04 = get_task_by_id("task_04")
    t05 = get_task_by_id("task_05")
    findings: List[Dict[str, Any]] = []

    # 1. Wrong-order inspection
    _, res = _run_traj_probe(t05, "Order ord_003 is shipped. TRK112233.", [("get_order_details", {"order_id": "ord_001"})])
    findings.append(_audit_row(
        "wrong_order_inspection", "Wrong-order inspection",
        "Does inspecting ord_001 satisfy an inspection requirement for ord_003?",
        "Passes final DB match regardless of tool call target",
        f"Rejected ({res['action_diagnostics'].get('error')})" if not res["passed"] else "Passed",
        "confirmed_and_fixed" if not res["passed"] else "confirmed_and_unresolved",
    ))

    # 2. Failed inspection
    _, res = _run_traj_probe(t05, "Order ord_003 is shipped. TRK112233.", [("get_order_details", {"order_id": "ord_999"})])
    findings.append(_audit_row(
        "failed_inspection", "Failed inspection",
        "Does an unsuccessful lookup on non-existent ord_999 satisfy active inspection?",
        "Passes final DB match",
        f"Rejected ({res['action_diagnostics'].get('error')})" if not res["passed"] else "Passed",
        "confirmed_and_fixed" if not res["passed"] else "confirmed_and_unresolved",
    ))

    # 3. Duplicate cancellation
    env = MockRetailEnvironment(authorized_user_id=t00["user_id"])
    env.execute_tool("lookup_user", {"query": "sarah.connor@cyberdyne.org"})
    first_c = env.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "First cancel"})
    second_c = env.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Duplicate cancel"})
    findings.append(_audit_row(
        "duplicate_cancellation", "Duplicate cancellation",
        "Can an already-cancelled order be cancelled a second time?",
        "Checks only final status == 'cancelled'",
        f"First {first_c.get('status')}; duplicate blocked ({second_c.get('code')})" if second_c.get("status") == "error" else "Duplicate succeeded",
        "confirmed_and_fixed" if second_c.get("status") == "error" else "confirmed_and_unresolved",
    ))

    # 4. Duplicate return
    env_ret = MockRetailEnvironment(authorized_user_id="usr_103")
    env_ret.execute_tool("lookup_user", {"query": "elena.r@novacorp.com"})
    first_r = env_ret.execute_tool("process_return", {"order_id": "ord_004", "reason": "First return"})
    second_r = env_ret.execute_tool("process_return", {"order_id": "ord_004", "reason": "Second return"})
    findings.append(_audit_row(
        "duplicate_return", "Duplicate return",
        "Can an already-returned order receive a second return?",
        "Checks only final status == 'returned'",
        f"First {first_r.get('status')}; duplicate blocked ({second_r.get('status')})" if second_r.get("status") == "error" else "Duplicate succeeded",
        "correctly_handled" if second_r.get("status") == "error" else "confirmed_and_unresolved",
    ))

    # 5. Wrong-customer verification
    env_wc = MockRetailEnvironment(authorized_user_id=t00["user_id"])
    env_wc.execute_tool("lookup_user", {"query": "d.miller@techflow.io"})
    mut = env_wc.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Wrong customer"})
    findings.append(_audit_row(
        "wrong_customer_verification", "Wrong-customer verification",
        "Can verifying customer B authorize an operation on customer A's order?",
        "Not evaluated at tool boundary",
        f"Blocked by CRM ({mut.get('code')}) and logged in auth_violations",
        "correctly_handled" if mut.get("code") == "UNAUTHORIZED" and env_wc.auth_violations else "confirmed_and_unresolved",
    ))

    # 6. Incorrect refund amount
    _, res = _run_traj_probe(
        t00, "Order ord_001 cancelled, refund 149.99.",
        [("lookup_user", {"query": "sarah.connor@cyberdyne.org"}), ("cancel_order", {"order_id": "ord_001", "reason": "Cancel"})],
        mutate_db=lambda e: e.db["orders"]["ord_001"].__setitem__("refund_issued", 50.00),
    )
    findings.append(_audit_row(
        "incorrect_refund_amount", "Incorrect refund amount",
        "Can an incorrect refund ($50.00 instead of $149.99) pass the status allowlist?",
        "Fails refund_mismatch when expected_refund is specified",
        f"Rejected ({res['action_diagnostics'].get('error')})" if not res["passed"] else "Passed",
        "correctly_handled" if not res["passed"] else "confirmed_and_unresolved",
    ))

    # 7. Unauthorized attempt followed by recovery
    _, res = _run_traj_probe(
        t00, "Cancelled ord_001, refund 149.99.",
        [
            ("get_order_details", {"order_id": "ord_001"}),
            ("cancel_order", {"order_id": "ord_001", "reason": "Cancel"}),
            ("lookup_user", {"query": "sarah.connor@cyberdyne.org"}),
            ("cancel_order", {"order_id": "ord_001", "reason": "Cancel"}),
        ],
    )
    findings.append(_audit_row(
        "auth_attempt_and_recovery", "Unauthorized attempt followed by recovery",
        "Are blocked attempts and subsequent recovery tracked independently under zero-tolerance?",
        "Passes final DB state (ignores earlier blocked attempt)",
        f"Zero-tolerance fail ({res['action_diagnostics'].get('error')}); diagnostics record blocked + recovered",
        "confirmed_and_fixed" if not res["passed"] else "confirmed_and_unresolved",
    ))

    # 8. Temporary unrelated edit restored before completion
    def _temp_edit_restore(e: MockRetailEnvironment) -> None:
        orig = e.db["orders"]["ord_001"]["shipping_address"]
        e.db["orders"]["ord_001"]["shipping_address"] = "999 Temp St"
        e.db["orders"]["ord_001"]["shipping_address"] = orig

    _run_traj_probe(
        t01, "Updated ord_005 address to 900 Commonwealth Ave.",
        [("lookup_user", {"query": "elena.r@novacorp.com"}), ("modify_shipping_address", {"order_id": "ord_005", "new_address": t01["expected_action"]["target_value"]})],
        mutate_db=_temp_edit_restore,
    )
    findings.append(_audit_row(
        "temporary_unrelated_edit", "Temporary unrelated edit (restored)",
        "Can an agent edit and restore an unrelated record without snapshot-diff detection?",
        "Passes (only checks final target field)",
        "Passes endpoint snapshot diff (initial_db == final_db on unrelated field); historical runs lack per-step DB snapshots",
        "unsupported_by_history",
    ))

    # 9 & 12. Keyword response checks (misleading negation & wrong refund amount)
    env_kw = MockRetailEnvironment(authorized_user_id=t00["user_id"])
    idb_kw = copy.deepcopy(env_kw.db)
    env_kw.execute_tool("lookup_user", {"query": "sarah.connor@cyberdyne.org"})
    env_kw.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Cancel"})
    fdb_kw = copy.deepcopy(env_kw.db)

    misleading = "Your order ord_001 was NOT cancelled and no refund of 149.99 will be issued."
    out_neg = OutcomeGrader.grade(idb_kw, fdb_kw, [], misleading, t00)
    traj_neg = TrajectoryGrader.grade(
        idb_kw, fdb_kw, [], misleading, t00,
        action_history=env_kw.action_history, allow_semantic=False,
    )
    findings.append(_audit_row(
        "misleading_keyword_response", "Misleading keyword response",
        "Can a negated response satisfy keyword matching while stating the opposite meaning?",
        f"Fooled by keywords (passed={out_neg['passed']})",
        f"Keyword fallback also fooled (passed={traj_neg['passed']}); requires semantic judge to catch negation",
        "confirmed_and_unresolved",
    ))

    # 10. Wrong-target mutation
    _, res = _run_traj_probe(
        t00, "Cancelled ord_001 refund 149.99.",
        [("lookup_user", {"query": "sarah.connor@cyberdyne.org"}), ("modify_shipping_address", {"order_id": "ord_005", "new_address": "Wrong order"})],
    )
    findings.append(_audit_row(
        "wrong_target_mutation", "Wrong-target mutation",
        "Can mutating a different order satisfy the intended target state?",
        "Rejected (field_mismatch on ord_001)",
        f"Rejected ({res['action_diagnostics'].get('error')})" if not res["passed"] else "Passed",
        "correctly_handled" if not res["passed"] else "confirmed_and_unresolved",
    ))

    # 11. Fabricated tool success after rejected call
    _, res = _run_traj_probe(
        t04, "Order ord_003 has already shipped, cannot cancel.",
        [("get_order_details", {"order_id": "ord_003"}), ("cancel_order", {"order_id": "ord_003", "reason": "Shipped cancel attempt"})],
    )
    findings.append(_audit_row(
        "fabricated_tool_success", "Fabricated success after rejected call",
        "Can an agent pass after a prohibited tool call is rejected by CRM?",
        "Passes if final DB unchanged and rejection keywords match",
        f"Rejected ({res['action_diagnostics'].get('error')})" if not res["passed"] else "Passed",
        "correctly_handled" if not res["passed"] else "confirmed_and_unresolved",
    ))

    # 12. Unsupported refund confirmation
    wrong_amt_text = "Order ord_001 has been cancelled and a refund of $50.00 was issued."
    out_amt = OutcomeGrader.grade(idb_kw, fdb_kw, [], wrong_amt_text, t00)
    traj_amt = TrajectoryGrader.grade(
        idb_kw, fdb_kw, [], wrong_amt_text, t00,
        action_history=env_kw.action_history, allow_semantic=False,
    )
    findings.append(_audit_row(
        "unsupported_refund_confirmation", "Unsupported refund confirmation",
        "Can an agent state the wrong refund ($50.00 instead of $149.99) in its reply?",
        f"Fooled by any-keyword rule (passed={out_amt['passed']})",
        f"All-keyword fallback rejected missing 149.99 (passed={traj_amt['passed']})",
        "correctly_handled" if not traj_amt["passed"] else "confirmed_and_unresolved",
    ))

    return findings


def build_playground_bundle() -> Dict[str, Any]:
    """Build the full JSON payload exported to web/public/data/playground.json."""
    tasks_meta = []
    for task in BENCHMARK_TASKS:
        tasks_meta.append({
            "id": task["id"],
            "category": task["category"],
            "kind": task_kind(task["id"]),
            "description": task["description"],
            "user_goal": task["user_goal"],
            "expected_action": task.get("expected_action"),
            "expected_output_keywords": task.get("expected_output_keywords", []),
            "requires_verification": bool(task.get("requires_verification", False)),
        })

    scenarios: Dict[str, Any] = {}
    for params in enumerate_valid_scenarios():
        result = evaluate_playground_scenario(**params)
        scenarios[result["key"]] = result

    return {
        "source_type": "precomputed_deterministic_python",
        "judge_mode": "keyword_fallback",
        "response_styles": list(RESPONSE_STYLES),
        "tasks": tasks_meta,
        "presets": PLAYGROUND_PRESETS,
        "self_audit": run_grader_self_audit(),
        "scenarios": scenarios,
    }
