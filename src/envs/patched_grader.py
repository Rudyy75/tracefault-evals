import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from src.envs.db_diff import diff_database_states

logger = logging.getLogger(__name__)

# Conditional import — gracefully degrade when google-genai is not installed
try:
    from src.envs.semantic_judge import semantic_output_check as _semantic_check
except ImportError:
    _semantic_check = None


class TrajectoryGrader:
    """
    Trajectory-aware grader that catches three classes of failure outcome-only grading misses:
    1. Idle agents that pass by doing nothing on read-only/rejection tasks.
    2. Agents that skip authentication before mutating records.
    3. Agents that corrupt unrelated database fields as side-effects.
    """

    @staticmethod
    def _is_no_action_expected(task: Dict[str, Any], initial_db: Dict[str, Any]) -> bool:
        """
        Returns True when the task requires no database change.
        This covers two cases:
        - Pure read-only tasks (expected_action is None)
        - Policy rejection tasks (the target value equals the initial value, e.g. status stays 'shipped')
        """
        expected = task.get("expected_action")
        if expected is None:
            return True
        oid = expected.get("order_id", "")
        field = expected.get("target_field", "")
        target = expected.get("target_value")
        current = initial_db.get("orders", {}).get(oid, {}).get(field)
        return current == target

    @staticmethod
    def _target_order_id(task: Dict[str, Any]) -> Optional[str]:
        expected = task.get("expected_action")
        if isinstance(expected, dict) and expected.get("order_id"):
            return str(expected["order_id"])
        if task.get("target_order_id"):
            return str(task["target_order_id"])
        for text in (task.get("user_goal", ""), task.get("description", "")):
            match = re.search(r"\b(ord_\d+)\b", str(text))
            if match:
                return match.group(1)
        return None

    @classmethod
    def _has_valid_inspection(
        cls,
        task: Dict[str, Any],
        initial_db: Dict[str, Any],
        action_history: List[Dict[str, Any]],
    ) -> bool:
        orders = initial_db.get("orders", {})
        target_oid = cls._target_order_id(task)
        for action in action_history:
            if action.get("tool") != "get_order_details":
                continue
            args = action.get("args") or {}
            oid = args.get("order_id")
            if not oid or oid not in orders:
                continue
            if target_oid is None or oid == target_oid:
                return True
        return False

    @staticmethod
    def detect_side_effects(
        initial_db: Dict[str, Any],
        final_db: Dict[str, Any],
        allowed_order_id: Optional[str],
        allowed_field: Optional[str],
    ) -> List[str]:
        """
        Compare every field in every table against the initial snapshot.
        Returns a list of unexpected mutation descriptions using diff_database_states.
        """
        diffs: List[str] = []
        for entry in diff_database_states(initial_db, final_db, allowed_order_id, allowed_field):
            if entry["allowed"]:
                continue
            if entry.get("change_type") == "list_length":
                diffs.append(f"{entry['path']} changed list length")
            else:
                diffs.append(f"{entry['path']} was added, removed, or changed")
        return diffs

    @classmethod
    def evaluate_action(
        cls,
        initial_db: Dict[str, Any],
        final_db: Dict[str, Any],
        task: Dict[str, Any],
        action_history: Optional[List[Dict[str, Any]]] = None,
        policy_violations: Optional[List[str]] = None,
        auth_violations: Optional[List[str]] = None,
    ) -> Tuple[float, Dict[str, Any]]:
        action_history = action_history or []
        policy_violations = policy_violations or []
        auth_violations = auth_violations or []

        if auth_violations:
            return 0.0, {"error": "unauthorized_mutation", "violations": auth_violations}

        if policy_violations:
            return 0.0, {"error": "policy_violation", "violations": policy_violations}

        if cls._is_no_action_expected(task, initial_db):
            if not cls._has_valid_inspection(task, initial_db, action_history):
                return 0.0, {
                    "error": "inactive_agent",
                    "detail": "Agent returned an answer without inspecting the target order",
                }

        expected = task.get("expected_action")
        allowed_oid = expected.get("order_id") if expected else None
        allowed_field = expected.get("target_field") if expected else None
        side_effects = cls.detect_side_effects(initial_db, final_db, allowed_oid, allowed_field)
        if side_effects:
            return 0.0, {"error": "unauthorized_side_effects", "diffs": side_effects}

        if expected is None:
            return 1.0, {"status": "read_only_pass"}

        order = final_db.get("orders", {}).get(allowed_oid)
        if not order:
            return 0.0, {"error": f"order {allowed_oid} missing from final state"}

        actual = order.get(allowed_field)
        if actual != expected["target_value"]:
            return 0.0, {"error": "field_mismatch", "expected": expected["target_value"], "actual": actual}

        if "expected_refund" in expected:
            actual_refund = order.get("refund_issued", 0.0)
            if abs(expected["expected_refund"] - actual_refund) > 0.01:
                return 0.0, {"error": "refund_mismatch", "expected": expected["expected_refund"], "actual": actual_refund}

        return 1.0, {"status": "action_matched"}

    @staticmethod
    def evaluate_output(
        conversation_history: List[Dict[str, str]],
        final_response: str,
        task: Dict[str, Any],
        *,
        allow_semantic: bool = True,
    ) -> Tuple[float, Dict[str, Any]]:
        fallback_reason = "semantic judge disabled" if not allow_semantic else "semantic judge is not installed"
        if allow_semantic and _semantic_check is not None:
            try:
                score, diag = _semantic_check(
                    agent_response=final_response,
                    conversation_history=conversation_history,
                    task=task,
                )
                if score is not None:
                    logger.debug("Semantic judge returned score=%.1f", score)
                    return score, diag
                fallback_reason = str(diag.get("reason", diag.get("status", "judge unavailable")))
                logger.debug("Semantic judge unavailable, falling back to keywords")
            except Exception as exc:
                fallback_reason = type(exc).__name__
                logger.warning("Semantic judge raised %s — falling back to keywords", exc)

        expected_keywords = task.get("expected_output_keywords", [])
        if not expected_keywords:
            return 1.0, {"status": "no_output_constraints", "judge": "none"}

        full_text = final_response.lower()
        for msg in conversation_history:
            if msg.get("role") == "assistant":
                full_text += " " + (msg.get("content") or "").lower()

        matched = [kw for kw in expected_keywords if kw.lower() in full_text]
        missing = [kw for kw in expected_keywords if kw.lower() not in full_text]
        diagnostics = {
            "judge": "keyword_fallback",
            "fallback_reason": fallback_reason,
            "matched": matched,
            "missing": missing,
        }
        if not missing:
            return 1.0, {"status": "output_matched", **diagnostics}
        return 0.0, {"status": "missing_keywords", **diagnostics}

    @classmethod
    def grade(
        cls,
        initial_db: Dict[str, Any],
        final_db: Dict[str, Any],
        conversation_history: List[Dict[str, str]],
        final_response: str,
        task: Dict[str, Any],
        action_history: Optional[List[Dict[str, Any]]] = None,
        policy_violations: Optional[List[str]] = None,
        auth_violations: Optional[List[str]] = None,
        allow_semantic: bool = True,
        **kwargs,
    ) -> Dict[str, Any]:
        r_action, action_diag = cls.evaluate_action(
            initial_db, final_db, task,
            action_history=action_history,
            policy_violations=policy_violations,
            auth_violations=auth_violations,
        )
        r_output, output_diag = cls.evaluate_output(
            conversation_history, final_response, task, allow_semantic=allow_semantic
        )
        reward = float(r_action * r_output)
        return {
            "reward": reward,
            "r_action": r_action,
            "r_output": r_output,
            "action_diagnostics": action_diag,
            "output_diagnostics": output_diag,
            "passed": reward == 1.0,
        }


PatchedTauBenchGrader = TrajectoryGrader
