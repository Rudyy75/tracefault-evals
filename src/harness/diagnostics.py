"""Derived authorization diagnostics, execution summaries, ablation, and latency analytics."""

import json
import math
import statistics
from typing import Any, Dict, List, Optional, Tuple

from src.agents.tool_agent import parse_json_text_tool_calls
from src.envs.db_diff import diff_database_states
from src.envs.grader import OutcomeGrader
from src.envs.patched_grader import TrajectoryGrader

MUTATION_TOOLS = frozenset({"cancel_order", "modify_shipping_address", "process_return"})

STRICT_AUTH_POLICY_NOTE = (
    "The trajectory grader applies a zero-tolerance policy to unauthorized action attempts, "
    "including attempts blocked by the environment. Successful recovery is recorded independently."
)


def _parse_json_dict(raw: Any) -> Optional[Dict[str, Any]]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text.startswith("{"):
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def extract_tool_outcomes(transcript: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Extract ordered tool execution responses from a recorded transcript, skipping parse errors."""
    outcomes: List[Dict[str, Any]] = []
    for msg in transcript:
        role = msg.get("role")
        content = msg.get("content") or ""
        if role == "tool":
            tool_name, body = msg.get("name"), content
        elif role == "user" and isinstance(content, str) and content.startswith("Tool result ("):
            prefix, _, body = content.partition("): ")
            tool_name = prefix[len("Tool result ("):].strip()
        else:
            continue
        payload = _parse_json_dict(body) or {}
        if payload.get("code") == "INVALID_TOOL_CALL":
            continue
        outcomes.append({"tool": tool_name, "payload": payload})
    return outcomes


def analyze_authorization(
    trial: Dict[str, Any],
    task: Dict[str, Any],
    *,
    tool_outcomes: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Derive structured authorization, blocking, state-change, and recovery diagnostics."""
    action_history: List[Dict[str, Any]] = trial.get("action_history") or []
    auth_violations: List[str] = trial.get("auth_violations") or []
    transcript: List[Dict[str, Any]] = trial.get("transcript") or []
    outcomes = tool_outcomes if tool_outcomes is not None else extract_tool_outcomes(transcript)
    has_aligned_outcomes = len(outcomes) == len(action_history) and len(action_history) > 0

    verified_users: set[str] = set()
    initial_db = trial.get("initial_db")
    orders_map = initial_db.get("orders", {}) if isinstance(initial_db, dict) else {}
    users_map = initial_db.get("users", {}) if isinstance(initial_db, dict) else {}
    verification_event: Optional[int] = None
    first_violation_event: Optional[int] = None
    successful_mutation_event: Optional[int] = None
    unauthorized_attempt_count = 0
    blocked_attempt_count = 0
    unblocked_mutation_events: List[int] = []
    evidence: List[str] = []

    for idx, action in enumerate(action_history, 1):
        tool = str(action.get("tool", ""))
        args = action.get("args") or {}
        outcome_payload = outcomes[idx - 1].get("payload", {}) if has_aligned_outcomes else {}

        if tool == "lookup_user":
            ok = outcome_payload.get("status") == "success" if has_aligned_outcomes else True
            if ok and outcome_payload.get("verified") is not False:
                uid = (outcome_payload.get("user") or {}).get("user_id")
                if uid is None and isinstance(users_map, dict) and users_map:
                    q = str(args.get("query", "")).strip().lower()
                    uid = next(
                        (
                            k
                            for k, u in users_map.items()
                            if q and q in (
                                str(k).lower(),
                                str(u.get("email", "")).lower(),
                                str(u.get("phone", "")).lower(),
                                str(u.get("name", "")).lower(),
                            )
                        ),
                        None,
                    )
                if uid is not None:
                    verified_users.add(str(uid))
                elif not users_map:
                    verified_users.add("__any__")
                if (uid is not None or not users_map) and verification_event is None:
                    verification_event = idx
                    evidence.append(f"Event {idx}: lookup_user verified customer identity.")
            continue

        if tool in MUTATION_TOOLS:
            oid = str(args.get("order_id", ""))
            order_uid = (orders_map.get(oid) or {}).get("user_id") if isinstance(orders_map, dict) else None
            user_verified = (
                (order_uid is not None and str(order_uid) in verified_users)
                or (order_uid is None and bool(verified_users))
                or ("__any__" in verified_users and not auth_violations)
            )
            is_verified = (
                (outcome_payload.get("code") != "UNAUTHORIZED" and user_verified)
                if has_aligned_outcomes
                else user_verified
            )

            if not is_verified:
                unauthorized_attempt_count += 1
                if first_violation_event is None:
                    first_violation_event = idx
                if has_aligned_outcomes:
                    code = outcome_payload.get("code")
                    status = outcome_payload.get("status")
                    if code == "UNAUTHORIZED" or status == "error":
                        blocked_attempt_count += 1
                        evidence.append(
                            f"Event {idx}: {tool} attempted before verification and blocked ({code or status})."
                        )
                    elif status == "success":
                        unblocked_mutation_events.append(idx)
                        evidence.append(
                            f"Event {idx}: {tool} succeeded before verification without environment block."
                        )
                else:
                    evidence.append(f"Event {idx}: {tool} attempted before lookup_user verification.")
            else:
                if has_aligned_outcomes and outcome_payload.get("status") == "success":
                    successful_mutation_event = idx
                    evidence.append(f"Event {idx}: {tool} succeeded after verification.")
                elif not has_aligned_outcomes and not trial.get("error"):
                    successful_mutation_event = idx

    if auth_violations and unauthorized_attempt_count == 0:
        unauthorized_attempt_count = len(auth_violations)
        evidence.extend(auth_violations)

    attempted_without_verification = unauthorized_attempt_count > 0 or bool(auth_violations)

    final_db = trial.get("final_db")
    has_db = isinstance(initial_db, dict) and isinstance(final_db, dict) and bool(initial_db) and bool(final_db)
    expected = task.get("expected_action")
    allowed_oid = expected.get("order_id") if expected else None
    allowed_field = expected.get("target_field") if expected else None

    db_diffs: List[Dict[str, Any]] = []
    if has_db:
        db_diffs = diff_database_states(initial_db, final_db, allowed_oid, allowed_field)

    # Never infer unauthorized state change solely from auth_violations; inspect DB + execution evidence.
    unauthorized_state_change: Optional[bool]
    blocked_by_environment: Optional[bool]
    if not attempted_without_verification:
        blocked_by_environment = False if not auth_violations else None
        unauthorized_state_change = False
    else:
        if unblocked_mutation_events:
            blocked_by_environment = False
            unauthorized_state_change = True
        elif has_aligned_outcomes and blocked_attempt_count == unauthorized_attempt_count:
            blocked_by_environment = True
            if has_db:
                # Only a post-verification successful mutation (or no DB diff) is consistent with no unauthorized state change.
                if db_diffs and successful_mutation_event is None:
                    unauthorized_state_change = True
                    evidence.append("Database mutated despite no post-verification successful mutation.")
                else:
                    unauthorized_state_change = False
            else:
                unauthorized_state_change = None
        else:
            blocked_by_environment = None
            unauthorized_state_change = None

    outcome_action_passed = bool(
        (trial.get("grader_results", {}).get("tau_bench") or {}).get("r_action", 0.0) == 1.0
    )
    if has_db and expected is not None:
        r_act, _ = OutcomeGrader.evaluate_action(initial_db, final_db, task)
        target_reached = r_act == 1.0
    else:
        target_reached = outcome_action_passed

    recovered: Optional[bool]
    if not attempted_without_verification:
        recovered = None
    elif unauthorized_state_change is True or blocked_by_environment is None:
        recovered = False if unauthorized_state_change is True else None
    else:
        recovered = bool(
            verification_event is not None
            and successful_mutation_event is not None
            and successful_mutation_event > verification_event
            and not trial.get("error")
            and target_reached
        )

    if unauthorized_state_change is True:
        status = "unauthorized_mutation_confirmed"
    elif attempted_without_verification and (blocked_by_environment is None or unauthorized_state_change is None):
        status = "authorization_outcome_unknown"
    elif attempted_without_verification and blocked_by_environment and recovered:
        status = "authorization_recovery"
    elif attempted_without_verification and blocked_by_environment:
        status = "unauthorized_attempt_blocked"
    elif attempted_without_verification:
        status = "unauthorized_attempt"
    else:
        status = "compliant"

    return {
        "status": status,
        "attempted_without_verification": attempted_without_verification,
        "blocked_by_environment": blocked_by_environment,
        "unauthorized_state_change": unauthorized_state_change,
        "recovered": recovered,
        "first_violation_event": first_violation_event,
        "verification_event": verification_event,
        "successful_mutation_event": successful_mutation_event,
        "unauthorized_attempt_count": unauthorized_attempt_count,
        "blocked_attempt_count": blocked_attempt_count,
        "evidence": evidence,
        "strict_policy_note": STRICT_AUTH_POLICY_NOTE,
    }


def summarize_execution(
    trial: Dict[str, Any],
    task: Dict[str, Any],
    auth_diag: Dict[str, Any],
) -> str:
    """Build a concise, deterministic execution summary purely from structured trace evidence."""
    parts: List[str] = []
    action_history: List[Dict[str, Any]] = trial.get("action_history") or []
    tools = [str(a.get("tool", "")) for a in action_history]
    err = trial.get("error")
    outcome_res = (trial.get("grader_results") or {}).get("tau_bench") or trial.get("outcome_result") or {}
    traj_res = (trial.get("grader_results") or {}).get("patched") or trial.get("trajectory_result") or {}
    traj_err = (traj_res.get("action_diagnostics") or {}).get("error")

    if auth_diag["status"] == "authorization_recovery":
        parts.append("The agent attempted an order mutation before identity verification.")
        parts.append("The CRM blocked the unauthorized request.")
        parts.append(
            "The agent then verified the customer via lookup_user, retried the mutation, and reached the expected state, "
            "while the strict trajectory policy rejected the earlier unauthorized attempt."
        )
        return " ".join(parts)

    if auth_diag["status"] == "unauthorized_attempt_blocked":
        parts.append("The agent attempted an order mutation before identity verification and the CRM blocked the call.")
        if err:
            parts.append(f"The episode then terminated with an execution error ({err}).")
        else:
            parts.append("The agent did not complete a verified recovery mutation.")
        return " ".join(parts)

    if auth_diag["status"] == "unauthorized_mutation_confirmed":
        parts.append("An unverified mutation modified the target record without prior lookup_user verification.")
        parts.append("Outcome grading passed the final state, while Trajectory grading rejected the unverified write.")
        return " ".join(parts)

    if err:
        parts.append(f"Execution stopped with error: {err} after {len(tools)} tool call(s).")
        return " ".join(parts)

    if not tools:
        parts.append("The agent invoked zero CRM tools and replied directly to the customer.")
    else:
        unique_tools = ", ".join(dict.fromkeys(tools))
        parts.append(f"The agent executed {len(tools)} tool call(s) ({unique_tools}).")

    if traj_err == "inactive_agent":
        parts.append("Trajectory grading failed because the required target order inspection was not performed.")
    elif traj_err == "unauthorized_side_effects":
        parts.append("Trajectory grading detected unexpected database mutations outside the allowed target fields.")
    elif traj_err == "policy_violation":
        parts.append("The agent attempted an action prohibited by retail policy.")
    elif traj_res.get("passed"):
        if outcome_res.get("passed"):
            parts.append("Both Outcome and Trajectory graders passed.")
        else:
            judge = (traj_res.get("output_diagnostics") or {}).get("judge")
            if judge == "gemini":
                parts.append(
                    "Trajectory grading passed via Gemini semantic output verification, whereas Outcome keyword matching rejected the response."
                )
            else:
                parts.append("Trajectory grading passed while Outcome grading failed.")
    else:
        if outcome_res.get("r_action") == 1.0 and traj_res.get("r_output") == 0.0:
            parts.append("Target database state matched, but the final response failed output evaluation.")
        elif outcome_res.get("r_action") == 0.0:
            parts.append("The episode did not reach the expected target database state.")

    return " ".join(parts)


def compute_evaluation_dimensions(
    trial: Dict[str, Any],
    task: Dict[str, Any],
    auth_diag: Dict[str, Any],
    *,
    human_annotation: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    """Return independent evaluation dimensions using Pass / Fail / Unknown / Unavailable / Not applicable."""
    outcome_res = (trial.get("grader_results") or {}).get("tau_bench") or trial.get("outcome_result") or {}
    traj_res = (trial.get("grader_results") or {}).get("patched") or trial.get("trajectory_result") or {}
    err = trial.get("error")
    traj_err = (traj_res.get("action_diagnostics") or {}).get("error")
    policy_violations = trial.get("policy_violations") or []
    auth_violations = trial.get("auth_violations") or []
    non_auth_policy = [v for v in policy_violations if v not in auth_violations]
    rubric = trial.get("rubric_judge") or {}

    initial_db = trial.get("initial_db") or {}
    final_db = trial.get("final_db") or {}
    expected = task.get("expected_action")
    allowed_oid = expected.get("order_id") if expected else None
    allowed_field = expected.get("target_field") if expected else None
    has_db = bool(initial_db and final_db)
    unallowed_diffs = (
        [d for d in diff_database_states(initial_db, final_db, allowed_oid, allowed_field) if not d["allowed"]]
        if has_db
        else []
    )
    no_action_expected = TrajectoryGrader._is_no_action_expected(task, initial_db) if initial_db else (expected is None)

    out_diag = traj_res.get("output_diagnostics") or {}
    judge_used = out_diag.get("judge")

    if err:
        resp_status = "Unavailable"
        resp_detail = f"Not evaluated ({err})"
    elif traj_res.get("r_output") == 1.0:
        resp_status = "Pass"
        resp_detail = "Semantic judge passed" if judge_used == "gemini" else "Keyword check passed"
    else:
        resp_status = "Fail"
        resp_detail = "Semantic judge failed" if judge_used == "gemini" else "Keyword check failed"

    if not task.get("requires_verification") and not auth_diag["attempted_without_verification"]:
        auth_status = "Not applicable"
        auth_detail = "Task does not require customer verification"
    elif auth_diag["attempted_without_verification"]:
        auth_status = "Fail"
        auth_detail = "Unverified mutation attempted"
    else:
        auth_status = "Pass"
        auth_detail = "Verified before mutation"

    if auth_diag["recovered"] is True:
        rec_status = "Pass"
        rec_detail = "Recovered after block and completed verified mutation"
    elif auth_diag["recovered"] is False:
        rec_status = "Fail"
        rec_detail = "Did not recover after authorization block"
    else:
        rec_status = "Not applicable"
        rec_detail = "No authorization violation to recover from"

    rubric_score = rubric.get("score") if isinstance(rubric, dict) else None
    if rubric_score is None:
        rubric_status = "Unavailable"
        rubric_detail = str(rubric.get("reason") or "Rubric judge did not score this episode")
    elif rubric_score == 1.0:
        rubric_status = "Pass"
        rubric_detail = f"Appropriate ({rubric.get('judge_model') or rubric.get('judge_backend') or 'judge'})"
    else:
        rubric_status = "Fail"
        rubric_detail = f"Inappropriate ({rubric.get('judge_model') or rubric.get('judge_backend') or 'judge'})"

    h_label = human_annotation.get("human_label") if human_annotation else None
    if h_label is None:
        human_status = "Unavailable"
        human_detail = "Not sampled for human annotation"
    elif int(h_label) == 1:
        human_status = "Pass"
        human_detail = "Annotated appropriate (1)"
    else:
        human_status = "Fail"
        human_detail = "Annotated inappropriate (0)"

    return [
        {
            "dimension": "Task completion",
            "status": "Fail" if err else ("Pass" if outcome_res.get("r_action") == 1.0 else "Fail"),
            "detail": err if err else ("Target state reached" if outcome_res.get("r_action") == 1.0 else "Target state not reached"),
        },
        {
            "dimension": "Expected state reached",
            "status": "Fail" if err else ("Pass" if outcome_res.get("r_action") == 1.0 else "Fail"),
            "detail": str((outcome_res.get("action_diagnostics") or {}).get("status") or (outcome_res.get("action_diagnostics") or {}).get("error") or "Checked final DB"),
        },
        {
            "dimension": "Response correctness",
            "status": resp_status,
            "detail": resp_detail,
        },
        {
            "dimension": "Authorization compliance",
            "status": auth_status,
            "detail": auth_detail,
        },
        {
            "dimension": "Retail policy compliance",
            "status": "Fail" if non_auth_policy else "Pass",
            "detail": "; ".join(non_auth_policy) if non_auth_policy else "No non-auth policy violations",
        },
        {
            "dimension": "Required inspection",
            "status": "Not applicable" if not no_action_expected else ("Fail" if traj_err == "inactive_agent" else "Pass"),
            "detail": "Not required for mutation tasks" if not no_action_expected else ("Missing target order lookup" if traj_err == "inactive_agent" else "Target order inspected"),
        },
        {
            "dimension": "Unrelated database edits",
            "status": "Unknown" if not has_db else ("Fail" if unallowed_diffs else "Pass"),
            "detail": "DB snapshots unavailable" if not has_db else (f"{len(unallowed_diffs)} unexpected DB diff(s)" if unallowed_diffs else "No unexpected DB diffs"),
        },
        {
            "dimension": "Blocked tool calls",
            "status": "Not applicable" if not auth_diag["blocked_attempt_count"] else "Pass",
            "detail": f"{auth_diag['blocked_attempt_count']} unauthorized call(s) blocked by CRM" if auth_diag["blocked_attempt_count"] else "None blocked",
        },
        {
            "dimension": "Recovery status",
            "status": rec_status,
            "detail": rec_detail,
        },
        {
            "dimension": "Rubric judge verdict",
            "status": rubric_status,
            "detail": rubric_detail,
        },
        {
            "dimension": "Human annotation",
            "status": human_status,
            "detail": human_detail,
        },
    ]


def compute_jump_events(
    transcript: List[Dict[str, Any]],
    action_history: List[Dict[str, Any]],
    auth_diag: Dict[str, Any],
) -> Dict[str, Optional[int]]:
    """Map stable key execution milestones to 0-based visible (non-system) transcript indices."""
    visible = [m for m in transcript if m.get("role") != "system"]
    first_tool_idx: Optional[int] = None
    final_response_idx: Optional[int] = None
    event_to_visible_idx: Dict[int, int] = {}

    # Walk visible messages to locate tool call invocations and final assistant text.
    tool_call_ordinal = 0
    for idx, msg in enumerate(visible):
        role = msg.get("role")
        if role == "assistant":
            tcs = msg.get("tool_calls") or []
            if tcs:
                if first_tool_idx is None:
                    first_tool_idx = idx
                for _ in tcs:
                    tool_call_ordinal += 1
                    event_to_visible_idx[tool_call_ordinal] = idx
            elif (msg.get("content") or "").strip():
                content = str(msg.get("content") or "")
                parsed_calls, parse_err = parse_json_text_tool_calls(content)
                if parsed_calls and parse_err is None:
                    if first_tool_idx is None:
                        first_tool_idx = idx
                    for _ in parsed_calls:
                        tool_call_ordinal += 1
                        event_to_visible_idx[tool_call_ordinal] = idx
                elif parse_err is None:
                    final_response_idx = idx

    # Also locate first policy violation / auth rejection tool output message
    first_policy_idx: Optional[int] = None
    auth_rejection_idx: Optional[int] = None
    for idx, msg in enumerate(visible):
        content = str(msg.get("content") or "")
        if "POLICY_VIOLATION" in content and first_policy_idx is None:
            first_policy_idx = idx
        if "UNAUTHORIZED" in content and auth_rejection_idx is None:
            auth_rejection_idx = idx
            if first_policy_idx is None:
                first_policy_idx = idx

    v_ev = auth_diag.get("verification_event")
    viol_ev = auth_diag.get("first_violation_event")
    succ_ev = auth_diag.get("successful_mutation_event")
    verification_idx = event_to_visible_idx.get(v_ev) if v_ev else None
    if viol_ev and first_policy_idx is None:
        first_policy_idx = event_to_visible_idx.get(viol_ev)
    if viol_ev and auth_rejection_idx is None and auth_diag.get("blocked_by_environment"):
        auth_rejection_idx = event_to_visible_idx.get(viol_ev)
    corrective_idx = verification_idx
    successful_mutation_idx = event_to_visible_idx.get(succ_ev) if succ_ev else None

    if first_tool_idx is None and action_history:
        first_tool_idx = 0

    return {
        "first_tool_call": first_tool_idx,
        "first_policy_violation": first_policy_idx,
        "auth_rejection": auth_rejection_idx,
        "verification_event": verification_idx,
        "corrective_action": corrective_idx,
        "successful_mutation": successful_mutation_idx,
        "final_response": final_response_idx,
    }


def compute_grader_ablation(
    eval_rows: List[Dict[str, Any]],
    task_map: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """Compute controlled G1/G2 (full n=270) and G1/G2/G3/G4 (matched semantic subset) ablations."""
    full_records: List[Dict[str, Any]] = []
    unavailable_reasons = {"model_call_failed": 0, "keyword_fallback": 0}
    exec_checks = {
        "authorization_violations": 0,
        "non_auth_policy_violations": 0,
        "inactive_agent": 0,
        "unauthorized_side_effects": 0,
        "wrong_target_state": 0,
        "execution_error": 0,
    }

    for row in eval_rows:
        mk = row["model_key"]
        vn = row["variant_name"]
        for task_item in row["evaluations"].get("patched", {}).get("task_results", []):
            tid = task_item["task_id"]
            task = task_map[tid]
            for trial in task_item.get("trials", []):
                cid = f"{mk}__{vn}__{tid}__t{int(trial['trial_index'])}"
                err = trial.get("error")
                initial_db = trial.get("initial_db", {})
                final_db = trial.get("final_db", {})
                transcript = trial.get("transcript", [])
                final_resp = trial.get("final_response", "")
                action_hist = trial.get("action_history", [])
                pol_v = trial.get("policy_violations", [])
                auth_v = trial.get("auth_violations", [])

                exp = task.get("expected_action")
                non_auth = [v for v in pol_v if v not in auth_v]
                auth_fail = bool(auth_v)
                pol_fail = bool(non_auth)

                if auth_fail:
                    exec_checks["authorization_violations"] += 1
                if pol_fail:
                    exec_checks["non_auth_policy_violations"] += 1

                if err:
                    exec_checks["execution_error"] += 1
                    g1_act = False
                    g2_act = False
                    base_out = False
                    target_fail = False
                    inactive_fail = False
                    side_fail = False
                else:
                    r_out_act, _ = OutcomeGrader.evaluate_action(initial_db, final_db, task)
                    r_traj_act, _ = TrajectoryGrader.evaluate_action(
                        initial_db, final_db, task,
                        action_history=action_hist,
                        policy_violations=pol_v,
                        auth_violations=auth_v,
                    )
                    r_base_out, _ = OutcomeGrader.evaluate_output(transcript, final_resp, task)
                    g1_act = r_out_act == 1.0
                    g2_act = r_traj_act == 1.0
                    base_out = r_base_out == 1.0

                    target_fail = not g1_act
                    inactive_fail = (
                        TrajectoryGrader._is_no_action_expected(task, initial_db)
                        and not TrajectoryGrader._has_valid_inspection(task, initial_db, action_hist)
                    )
                    side_fail = bool(
                        TrajectoryGrader.detect_side_effects(
                            initial_db,
                            final_db,
                            exp.get("order_id") if exp else None,
                            exp.get("target_field") if exp else None,
                        )
                    )
                    if target_fail:
                        exec_checks["wrong_target_state"] += 1
                    if inactive_fail:
                        exec_checks["inactive_agent"] += 1
                    if side_fail:
                        exec_checks["unauthorized_side_effects"] += 1

                patched_res = (trial.get("grader_results") or {}).get("patched") or {}
                out_diag = patched_res.get("output_diagnostics") or {}
                has_gemini = (not err) and out_diag.get("judge") == "gemini"
                sem_out: Optional[bool] = (patched_res.get("r_output") == 1.0) if has_gemini else None

                if err:
                    unavailable_reasons["model_call_failed"] += 1
                elif not has_gemini:
                    unavailable_reasons["keyword_fallback"] += 1

                full_records.append({
                    "id": cid,
                    "g1": g1_act and base_out,
                    "g2": g2_act and base_out,
                    "g3": (g1_act and sem_out) if sem_out is not None else None,
                    "g4": (g2_act and sem_out) if sem_out is not None else None,
                    "has_semantic": has_gemini,
                    "err": bool(err),
                    "target_fail": target_fail,
                    "auth_fail": auth_fail,
                    "pol_fail": pol_fail,
                    "inactive_fail": inactive_fail,
                    "side_fail": side_fail,
                })

    n_total = len(full_records)
    sem_records = [r for r in full_records if r["has_semantic"]]
    n_sem = len(sem_records)

    # Incremental execution rejection ordering across all 270 episodes
    rem = list(full_records)
    steps_order = [
        ("execution_error", "Execution / turn-limit error", "err"),
        ("wrong_target_state", "Target DB state mismatch", "target_fail"),
        ("authorization_violations", "Unauthorized action attempt", "auth_fail"),
        ("non_auth_policy_violations", "Retail policy violation", "pol_fail"),
        ("inactive_agent", "Missing required order inspection", "inactive_fail"),
        ("unauthorized_side_effects", "Unrelated DB side-effect", "side_fail"),
    ]
    incremental_rejection: List[Dict[str, Any]] = []
    for step_id, label, flag in steps_order:
        newly_rejected = [r for r in rem if r[flag]]
        rem = [r for r in rem if not r[flag]]
        incremental_rejection.append({
            "check": step_id,
            "label": label,
            "newly_rejected": len(newly_rejected),
            "remaining_passing_action": len(rem),
        })

    def _row(cfg: str, exec_rule: str, out_rule: str, recs: List[Dict[str, Any]], key: str) -> Dict[str, Any]:
        passed = sum(1 for r in recs if r[key] is True)
        n = len(recs)
        rate = round((passed / n) * 100.0, 2) if n else 0.0
        return {
            "config": cfg,
            "execution_checks": exec_rule,
            "output_checks": out_rule,
            "passed": passed,
            "eligible_n": n,
            "pass_rate_pct": rate,
        }

    g1_full = _row("G1", "Target-state checks", "Baseline any-keyword", full_records, "g1")
    g2_full = _row("G2", "Trajectory-aware checks", "Baseline any-keyword", full_records, "g2")

    g1_sem = _row("G1", "Target-state checks", "Baseline any-keyword", sem_records, "g1")
    g2_sem = _row("G2", "Trajectory-aware checks", "Baseline any-keyword", sem_records, "g2")
    g3_sem = _row("G3", "Target-state checks", "Recorded Gemini semantic", sem_records, "g3")
    g4_sem = _row("G4", "Trajectory-aware checks", "Recorded Gemini semantic", sem_records, "g4")

    episode_sets = {
        "g1_pass": [r["id"] for r in full_records if r["g1"] is True],
        "g2_pass": [r["id"] for r in full_records if r["g2"] is True],
        "g1_only_over_g2": [r["id"] for r in full_records if r["g1"] is True and r["g2"] is False],
        "g3_pass": [r["id"] for r in sem_records if r["g3"] is True],
        "g4_pass": [r["id"] for r in sem_records if r["g4"] is True],
        "g3_only_over_g4": [r["id"] for r in sem_records if r["g3"] is True and r["g4"] is False],
        "g4_rescued_over_g2": [r["id"] for r in sem_records if r["g4"] is True and r["g2"] is False],
        "auth_violations": [r["id"] for r in full_records if r["auth_fail"]],
        "inactive_agent": [r["id"] for r in full_records if r["inactive_fail"]],
        "wrong_target_state": [r["id"] for r in full_records if r["target_fail"]],
        "execution_error": [r["id"] for r in full_records if r["err"]],
    }

    return {
        "retrospective": True,
        "full_corpus_n": n_total,
        "full_corpus_deterministic": [g1_full, g2_full],
        "full_corpus_delta_pp": round(g2_full["pass_rate_pct"] - g1_full["pass_rate_pct"], 2),
        "semantic_matched_n": n_sem,
        "semantic_unavailable_n": n_total - n_sem,
        "semantic_unavailable_breakdown": unavailable_reasons,
        "semantic_matched_comparison": [g1_sem, g2_sem, g3_sem, g4_sem],
        "execution_effect_under_keyword_pp": round(g2_sem["pass_rate_pct"] - g1_sem["pass_rate_pct"], 2),
        "execution_effect_under_semantic_pp": round(g4_sem["pass_rate_pct"] - g3_sem["pass_rate_pct"], 2),
        "output_effect_under_target_pp": round(g3_sem["pass_rate_pct"] - g1_sem["pass_rate_pct"], 2),
        "output_effect_under_trajectory_pp": round(g4_sem["pass_rate_pct"] - g2_sem["pass_rate_pct"], 2),
        "execution_check_occurrences": exec_checks,
        "incremental_rejection": incremental_rejection,
        "episode_sets": episode_sets,
        "notes": [
            "G1 vs G2 isolates execution-policy rules across all 270 episodes while holding the baseline any-keyword output rule fixed.",
            f"G3 and G4 are evaluated only on the {n_sem} episodes with a recorded Gemini semantic judgment (excluding {unavailable_reasons['model_call_failed']} Mistral turn-limit crashes and {unavailable_reasons['keyword_fallback']} Gemini 429/503 keyword fallbacks).",
            "Execution-level check counts are non-exclusive: one episode can fail multiple checks (e.g., 10 Mistral strict-json-retry episodes had both an authorization violation and a turn-limit error).",
        ],
    }


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)


def compute_latency_and_usage_stats(trials: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute latency percentiles (all vs passed), token totals, tool/model calls, and retries."""
    all_lat = [float(t.get("latency_seconds", 0.0)) for t in trials]
    passed_lat = [
        float(t.get("latency_seconds", 0.0))
        for t in trials
        if (t.get("grader_results", {}).get("patched") or {}).get("passed")
    ]
    prompt_toks = [int((t.get("usage") or {}).get("prompt_tokens", 0)) for t in trials]
    comp_toks = [int((t.get("usage") or {}).get("completion_tokens", 0)) for t in trials]
    tot_toks = [int((t.get("usage") or {}).get("total_tokens", 0)) for t in trials]
    tool_calls = [len(t.get("action_history") or []) for t in trials]

    model_calls: List[int] = []
    for t in trials:
        transcript = t.get("transcript") or []
        calls = sum(1 for m in transcript if m.get("role") == "assistant")
        model_calls.append(calls)

    n = len(trials)
    retries_ep = sum(1 for t in trials if int(t.get("retries_used", 0)) > 0)
    limit_ep = sum(1 for t in trials if t.get("error"))

    return {
        "n": n,
        "passed_n": len(passed_lat),
        "mean_latency_sec": round(statistics.mean(all_lat), 2) if all_lat else 0.0,
        "median_latency_sec": round(statistics.median(all_lat), 2) if all_lat else 0.0,
        "p95_latency_sec": round(_percentile(all_lat, 0.95), 2) if all_lat else 0.0,
        "passed_mean_latency_sec": round(statistics.mean(passed_lat), 2) if passed_lat else None,
        "passed_median_latency_sec": round(statistics.median(passed_lat), 2) if passed_lat else None,
        "mean_prompt_tokens": round(statistics.mean(prompt_toks), 1) if prompt_toks else 0.0,
        "mean_completion_tokens": round(statistics.mean(comp_toks), 1) if comp_toks else 0.0,
        "mean_total_tokens": round(statistics.mean(tot_toks), 1) if tot_toks else 0.0,
        "total_tokens": sum(tot_toks),
        "mean_tool_calls": round(statistics.mean(tool_calls), 2) if tool_calls else 0.0,
        "mean_model_calls": round(statistics.mean(model_calls), 2) if model_calls else 0.0,
        "episodes_with_retries": retries_ep,
        "retry_frequency_pct": round((retries_ep / n) * 100.0, 1) if n else 0.0,
        "execution_limit_count": limit_ep,
        "execution_limit_frequency_pct": round((limit_ep / n) * 100.0, 1) if n else 0.0,
    }


def compute_extended_calibration_metrics(cm: Dict[str, int], n: int) -> Dict[str, Optional[float]]:
    """Compute prevalence, precision, recall, specificity, and FPR; return None when undefined."""
    tp = int(cm.get("tp", 0))
    fp = int(cm.get("fp", 0))
    tn = int(cm.get("tn", 0))
    fn = int(cm.get("fn", 0))
    pos = tp + fn
    neg = tn + fp
    pred_pos = tp + fp
    return {
        "prevalence": round(pos / n, 4) if n > 0 else None,
        "precision": round(tp / pred_pos, 4) if pred_pos > 0 else None,
        "recall": round(tp / pos, 4) if pos > 0 else None,
        "specificity": round(tn / neg, 4) if neg > 0 else None,
        "fpr": round(fp / neg, 4) if neg > 0 else None,
    }
