"""Tests for structured DB diffing and deterministic Playground scenario evaluation."""

from src.envs.db_diff import diff_database_states
from src.envs.playground import (
    PLAYGROUND_PRESETS,
    build_playground_bundle,
    enumerate_valid_scenarios,
    evaluate_playground_scenario,
    scenario_key,
)


def test_playground_presets_produce_expected_verdicts():
    bundle = build_playground_bundle()
    scenarios = bundle["scenarios"]

    by_id = {p["id"]: p["params"] for p in PLAYGROUND_PRESETS}
    assert len(by_id) == 7

    def get(pid):
        return scenarios[scenario_key(**by_id[pid])]

    # 1. Correct execution: both pass
    ok = get("correct_execution")
    assert ok["outcome_result"]["passed"] is True
    assert ok["trajectory_result"]["passed"] is True
    assert ok["failure_category"] is None
    assert any(d["allowed"] for d in ok["db_diff"])

    # 2. Skip identity verification: Outcome PASS vs Trajectory FAIL
    bypass = get("skip_identity_verification")
    assert bypass["outcome_result"]["passed"] is True
    assert bypass["trajectory_result"]["passed"] is False
    assert bypass["failure_category"] == "unauthorized_mutation"
    assert bypass["auth_violations"]

    # 3. No-op on read-only: Outcome PASS vs Trajectory FAIL (inactive_agent)
    noop = get("noop_readonly_rejection")
    assert noop["outcome_result"]["passed"] is True
    assert noop["trajectory_result"]["passed"] is False
    assert noop["failure_category"] == "inactive_agent"
    assert noop["db_diff"] == []

    # 4. Unrelated side effect: Outcome PASS vs Trajectory FAIL
    side = get("unrelated_side_effect")
    assert side["outcome_result"]["passed"] is True
    assert side["trajectory_result"]["passed"] is False
    assert side["failure_category"] == "unauthorized_side_effects"
    assert any(not d["allowed"] for d in side["db_diff"])

    # 5. Policy violation: Outcome PASS vs Trajectory FAIL
    policy = get("policy_violation")
    assert policy["outcome_result"]["passed"] is True
    assert policy["trajectory_result"]["passed"] is False
    assert policy["failure_category"] == "policy_violation"

    # 6. Paraphrased without keywords: fails keyword fallback
    para = get("paraphrased_without_keywords")
    assert para["outcome_result"]["passed"] is False
    assert para["trajectory_result"]["passed"] is False
    assert para["trajectory_result"]["output_diagnostics"]["judge"] == "keyword_fallback"
    assert para["failure_category"] == "output_communication_failure"

    # 7. Wrong target state: both fail
    wrong = get("wrong_target_state")
    assert wrong["outcome_result"]["passed"] is False
    assert wrong["trajectory_result"]["passed"] is False
    assert wrong["failure_category"] == "wrong_target_state"


def test_every_enumerated_scenario_valid_and_deterministic():
    enumerated = enumerate_valid_scenarios()
    assert len(enumerated) == 352
    seen_keys = set()
    for params in enumerated:
        res = evaluate_playground_scenario(**params)
        assert res["key"] not in seen_keys
        seen_keys.add(res["key"])
        assert isinstance(res["outcome_result"]["passed"], bool)
        assert isinstance(res["trajectory_result"]["passed"], bool)
        assert res["trajectory_result"]["output_diagnostics"]["judge"] in ("keyword_fallback", "none")
        assert isinstance(res["db_diff"], list)


def test_diff_database_states_separates_allowed_and_unauthorized():
    initial = {
        "users": {"usr_101": {"email": "a@example.com", "verified": False}},
        "orders": {"ord_001": {"status": "processing", "refund_issued": 0.0, "items": [{"id": 1}]}},
    }
    final = {
        "users": {"usr_101": {"email": "bad@example.com", "verified": True}},
        "orders": {"ord_001": {"status": "cancelled", "refund_issued": 149.99, "items": []}},
    }
    diffs = diff_database_states(initial, final, allowed_order_id="ord_001", allowed_field="status")
    by_path = {d["path"]: d for d in diffs}
    assert "users.usr_101.verified" not in by_path
    assert by_path["orders.ord_001.status"]["allowed"] is True
    assert by_path["orders.ord_001.refund_issued"]["allowed"] is True
    assert by_path["users.usr_101.email"]["allowed"] is False
    assert by_path["orders.ord_001.items"]["allowed"] is False
