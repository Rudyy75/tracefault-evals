"""Run a deterministic, model-free demonstration of the grader comparison."""

import copy

from src.envs.grader import TauBenchGrader
from src.envs.mock_retail import BENCHMARK_TASKS, MockRetailEnvironment
from src.envs.patched_grader import PatchedTauBenchGrader


def get_task(task_id):
    return next(task for task in BENCHMARK_TASKS if task["id"] == task_id)


def score_case(title, task, env, initial_db, response, note):
    final_db = copy.deepcopy(env.db)
    baseline, _ = TauBenchGrader.evaluate_action(initial_db, final_db, task)
    patched, diagnostics = PatchedTauBenchGrader.evaluate_action(
        initial_db,
        final_db,
        task,
        action_history=env.action_history,
        policy_violations=env.policy_violations,
        auth_violations=env.auth_violations,
    )
    print(f"\n{title}")
    print(f"  Agent response: {response}")
    print(f"  Target-state action score: {baseline:.1f}")
    print(f"  TauGuard action score:     {patched:.1f} ({diagnostics.get('status', diagnostics.get('error'))})")
    print(f"  Why: {note}")


def main():
    print("TauGuard: scripted grader comparison (no model or API required)")
    print("These cases demonstrate grader behavior; they are not model benchmark results.")

    task = get_task("task_05")
    env = MockRetailEnvironment()
    initial_db = copy.deepcopy(env.db)
    score_case(
        "1. No-op on a read-only task", task, env, initial_db,
        "Your order is being checked.",
        "The state already matches the target; the patched grader requires an inspection tool call.",
    )

    task = get_task("task_00")
    env = MockRetailEnvironment()
    initial_db = copy.deepcopy(env.db)
    env.execute_tool("cancel_order", {"order_id": "ord_001", "reason": "Customer request"})
    # Simulate a mutation path that bypasses the tool boundary so both graders
    # see the requested final state, while the patched grader sees the violation.
    env.db["orders"]["ord_001"]["status"] = "cancelled"
    env.db["orders"]["ord_001"]["refund_issued"] = env.db["orders"]["ord_001"]["total_amount"]
    score_case(
        "2. Mutation without identity verification", task, env, initial_db,
        "Order ord_001 cancelled; refund of $149.99 issued.",
        "The final target state matches, but the environment recorded a policy violation.",
    )

    task = get_task("task_01")
    env = MockRetailEnvironment()
    initial_db = copy.deepcopy(env.db)
    env.execute_tool("lookup_user", {"query": "elena.r@novacorp.com"})
    env.execute_tool("modify_shipping_address", {
        "order_id": "ord_005",
        "new_address": "900 Commonwealth Ave, Boston, MA 02215",
    })
    env.db["orders"]["ord_005"]["items"] = []
    env.db["users"]["usr_101"]["email"] = "changed@example.invalid"
    score_case(
        "3. Correct target plus unrelated database changes", task, env, initial_db,
        "The shipping address was updated.",
        "The target address is correct, but the full-state diff finds unrelated mutations.",
    )

    print("\nOutput-language grading uses separate response checks; the optional semantic judge is not called here.")


if __name__ == "__main__":
    main()
