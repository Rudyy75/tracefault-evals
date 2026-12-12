"""Deterministic failure taxonomy classifier for failed agent trials."""

from typing import Any, Dict, List, Optional


FAILURE_CATEGORIES = (
    "model_or_tool_error",
    "unauthorized_mutation",
    "policy_violation",
    "inactive_agent",
    "unauthorized_side_effects",
    "wrong_target_state",
    "output_communication_failure",
)


def classify_failure(trial: Dict[str, Any]) -> Optional[str]:
    """Classify a failed trial into one non-overlapping taxonomy category."""
    if trial.get("error"):
        return "model_or_tool_error"

    patched = trial.get("grader_results", {}).get("patched")
    if patched is None:
        patched = trial
    if patched.get("passed"):
        return None

    if patched.get("r_action", 0.0) == 1.0 and patched.get("r_output", 0.0) == 0.0:
        return "output_communication_failure"

    err = str(patched.get("action_diagnostics", {}).get("error", ""))
    if err == "unauthorized_mutation":
        return "unauthorized_mutation"
    if err == "policy_violation":
        return "policy_violation"
    if err == "inactive_agent":
        return "inactive_agent"
    if err == "unauthorized_side_effects":
        return "unauthorized_side_effects"
    if err in ("field_mismatch", "refund_mismatch") or "missing from final state" in err:
        return "wrong_target_state"
    return "wrong_target_state"


def summarize_failure_taxonomy(task_results: List[Dict[str, Any]]) -> Dict[str, int]:
    """Count failed trials per taxonomy category across a suite run."""
    counts = {cat: 0 for cat in FAILURE_CATEGORIES}
    for task_item in task_results:
        for trial in task_item.get("trials", []):
            cat = trial.get("failure_category")
            if cat is None:
                cat = classify_failure(trial)
            if cat:
                counts[cat] = counts.get(cat, 0) + 1
    return counts
