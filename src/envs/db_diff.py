"""Structured recursive database diffing for TrajectoryGrader and static web exports."""

from typing import Any, Dict, List, Optional, Tuple

_MISSING = object()


def _serialize_value(value: Any) -> Any:
    if value is _MISSING:
        return None
    return value


def _allowlist_reason(
    path: Tuple[str, ...],
    allowed_order_id: Optional[str],
    allowed_field: Optional[str],
) -> Optional[str]:
    if (
        path[:1] == ("orders",)
        and len(path) == 3
        and allowed_order_id is not None
        and path[1] == allowed_order_id
    ):
        if path[2] == allowed_field:
            return "Expected target field mutation"
        if path[2] == "refund_issued" and allowed_field == "status":
            return "Refund issued alongside status mutation"
    return None


def diff_database_states(
    initial_db: Dict[str, Any],
    final_db: Dict[str, Any],
    allowed_order_id: Optional[str] = None,
    allowed_field: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Compare initial_db and final_db recursively and return structured diff entries
    separating observed state mutations from the grader's allowlist decision.
    """
    diffs: List[Dict[str, Any]] = []

    def walk(before: Any, after: Any, path: Tuple[str, ...]) -> None:
        if path[:1] == ("users",) and len(path) == 3 and path[2] == "verified":
            return  # lookup metadata is not persistent customer data

        allow_reason = _allowlist_reason(path, allowed_order_id, allowed_field)
        if allow_reason is not None:
            if before != after:
                diffs.append({
                    "path": ".".join(path),
                    "before": _serialize_value(before),
                    "after": _serialize_value(after),
                    "allowed": True,
                    "reason": allow_reason,
                    "change_type": "value",
                })
            return

        if isinstance(before, dict) and isinstance(after, dict):
            for key in sorted(before.keys() | after.keys(), key=str):
                walk(
                    before.get(key, _MISSING),
                    after.get(key, _MISSING),
                    path + (str(key),),
                )
            return

        if isinstance(before, list) and isinstance(after, list):
            if len(before) != len(after):
                diffs.append({
                    "path": ".".join(path),
                    "before": before,
                    "after": after,
                    "allowed": False,
                    "reason": "Unexpected list length change",
                    "change_type": "list_length",
                })
                return
            for index, (left, right) in enumerate(zip(before, after)):
                walk(left, right, path + (str(index),))
            return

        if before != after:
            if before is _MISSING:
                reason = "Unexpected field added outside task target"
            elif after is _MISSING:
                reason = "Unexpected field removed outside task target"
            else:
                reason = "Unexpected mutation outside task target"
            diffs.append({
                "path": ".".join(path),
                "before": _serialize_value(before),
                "after": _serialize_value(after),
                "allowed": False,
                "reason": reason,
                "change_type": "value",
            })

    walk(initial_db, final_db, ())
    return diffs
