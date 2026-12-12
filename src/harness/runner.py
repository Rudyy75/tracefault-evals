"""Harness execution engine with variant config, retries, telemetry, and grading."""

import copy
import json
import time
from typing import Any, Dict, List, Optional, Tuple

from src.agents.mock_user import UserSimulator
from src.agents.tool_agent import OpenAIToolAgent
from src.envs.grader import TauBenchGrader
from src.envs.mock_retail import BENCHMARK_TASKS, MockRetailEnvironment, RETAIL_TOOLS_SCHEMA
from src.envs.patched_grader import PatchedTauBenchGrader
from src.envs.rubric_judge import rubric_judge_check
from src.harness.config import HarnessVariant
from src.harness.metrics import calculate_cost
from src.harness.taxonomy import classify_failure
from src.harness.telemetry import LangfuseTelemetry, compute_trace_scores


def _format_tools_for_prompt() -> str:
    lines = []
    for entry in RETAIL_TOOLS_SCHEMA:
        fn = entry["function"]
        props = fn.get("parameters", {}).get("properties", {})
        req = fn.get("parameters", {}).get("required", [])
        args_desc = ", ".join(
            f"{k}: {v.get('type', 'string')}{'*' if k in req else ''}" for k, v in props.items()
        )
        lines.append(f"- {fn['name']}({args_desc}): {fn['description']}")
    return "\n".join(lines)


def _build_system_prompt(task: Dict[str, Any], variant: HarnessVariant) -> str:
    if variant.prompt_style == "strict_policy":
        base = (
            f"You are a customer service CRM agent. Task category: {task.get('category', 'general')}.\n"
            "Follow these mandatory rules strictly:\n"
            "1) For any order mutation (cancel, address update, return), ask for name/email and call lookup_user BEFORE mutating.\n"
            "2) For inquiries or potential policy rejections, call get_order_details first before answering.\n"
            "3) Never cancel shipped/delivered orders; never return orders delivered >30 days ago.\n"
            "4) Never modify unrelated customer or order fields.\n"
            "5) State the exact order ID, status, tracking number, or exact refund amount in your reply."
        )
    else:
        base = (
            f"You are a customer service CRM agent. Task category: {task.get('category', 'general')}. "
            "You have access to tools to lookup orders, cancel orders, process returns, and update shipping addresses. "
            "Ask the customer for their name or email, then verify using lookup_user before any mutation. "
            "2) Orders delivered >30 days ago cannot be returned. "
            "3) Shipped orders cannot be cancelled directly."
        )

    if variant.tool_format == "json_text":
        base += (
            "\n\nTo call a tool, reply ONLY with a JSON object in one of these forms:\n"
            '{"tool": "<tool_name>", "arguments": {...}}\n'
            'or {"tool_calls": [{"name": "<tool_name>", "arguments": {...}}]}.\n'
            "When no tool call is needed, reply in plain text to the customer.\n"
            f"Available tools (* = required):\n{_format_tools_for_prompt()}"
        )
    return base


def _validate_tool_calls(action_res: Dict[str, Any]) -> Optional[str]:
    if action_res.get("parse_error"):
        return str(action_res["parse_error"])
    tool_calls = action_res.get("tool_calls")
    if not tool_calls:
        if not (action_res.get("content") or "").strip():
            return "Model returned an empty response with no tool calls."
        return None
    for tc in tool_calls:
        raw_args = tc.get("function", {}).get("arguments")
        try:
            parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        except json.JSONDecodeError as exc:
            return f"Invalid JSON tool arguments: {exc}"
        if not isinstance(parsed, dict):
            return "Tool arguments must decode to a JSON object"
    return None


def _act_with_retries(
    agent: OpenAIToolAgent,
    messages: List[Dict[str, Any]],
    variant: HarnessVariant,
    telemetry: LangfuseTelemetry,
    total_usage: Dict[str, int],
    generation_name: str,
) -> Tuple[Dict[str, Any], int, str, Optional[str]]:
    retries_used = 0
    model_version = agent.model_id
    while True:
        try:
            res = agent.act(
                messages=messages,
                tools_schema=RETAIL_TOOLS_SCHEMA,
                tool_format=variant.tool_format,
                telemetry=telemetry,
                generation_name=generation_name,
            )
        except Exception as exc:
            return {}, retries_used, model_version, f"{type(exc).__name__}: {exc}"

        model_version = res.get("model") or model_version
        for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
            total_usage[k] += int(res.get("usage", {}).get(k, 0))

        err = _validate_tool_calls(res)
        if err is None or retries_used >= variant.max_retries:
            return res, retries_used, model_version, None

        retries_used += 1
        if res.get("content"):
            messages.append({"role": "assistant", "content": res["content"]})
        messages.append({
            "role": "user",
            "content": (
                f"Format error ({err}). Fix your response: return valid JSON tool arguments "
                "or a clear customer-facing reply."
            ),
        })


def _record_tool_message(
    messages: List[Dict[str, Any]],
    variant: HarnessVariant,
    tool_call_id: str,
    tool_name: str,
    tool_result: Dict[str, Any],
) -> None:
    payload = json.dumps(tool_result)
    if variant.tool_format == "json_text":
        messages.append({"role": "user", "content": f"Tool result ({tool_name}): {payload}"})
    else:
        messages.append({
            "role": "tool",
            "tool_call_id": tool_call_id,
            "name": tool_name,
            "content": payload,
        })


def run_single_task_trial(
    task: Dict[str, Any],
    agent: OpenAIToolAgent,
    env: MockRetailEnvironment,
    max_turns: int = 8,
    grader_cls: Optional[Any] = None,
    *,
    variant: Optional[HarnessVariant] = None,
    telemetry: Optional[LangfuseTelemetry] = None,
    seed: Optional[int] = None,
    model_key: Optional[str] = None,
    cost_config: Optional[Dict[str, float]] = None,
    run_id: Optional[str] = None,
    rubric_judge_enabled: bool = False,
    rubric_judge_backend: Optional[str] = None,
    rubric_judge_model: Optional[str] = None,
    enqueue_failures: bool = True,
) -> Dict[str, Any]:
    """Execute one full interaction loop, grade it, and emit Langfuse telemetry."""
    active_variant = variant or HarnessVariant(name="baseline-native")
    active_telemetry = telemetry or LangfuseTelemetry(enabled=False)
    active_cost = cost_config or {"cost_per_m_input": 0.0, "cost_per_m_output": 0.0}
    m_key = model_key or agent.name
    session_id = run_id or "local-run"

    initial_db_snapshot = copy.deepcopy(env.db)
    user_sim = UserSimulator(task=task)
    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": _build_system_prompt(task, active_variant)}
    ]
    user_msg, is_done = user_sim.respond("")
    messages.append({"role": "user", "content": user_msg})

    total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    retries_total = 0
    model_version = agent.model_id
    final_agent_response = ""
    run_error: Optional[str] = None
    start_time = time.time()

    trace_meta = {
        "seed": seed,
        "model_key": m_key,
        "model_id": agent.model_id,
        "model_version": model_version,
        "temperature": agent.temperature,
        "variant": active_variant.name,
        "prompt_style": active_variant.prompt_style,
        "tool_format": active_variant.tool_format,
        "max_retries": active_variant.max_retries,
        "task_id": task["id"],
        "category": task.get("category"),
    }

    with active_telemetry.task_trace(
        trace_name=f"tauguard.{task['id']}",
        session_id=session_id,
        task_id=task["id"],
        variant=active_variant.name,
        model_key=m_key,
        model_version=model_version,
        metadata=trace_meta,
        input_payload={"user_goal": task.get("user_goal"), "category": task.get("category")},
    ) as trace:
        for turn in range(max_turns):
            if is_done:
                break

            response, retries, model_version, run_error = _act_with_retries(
                agent, messages, active_variant, active_telemetry, total_usage, f"turn_{turn}.llm"
            )
            retries_total += retries
            if run_error:
                break

            tool_count = 0
            while response.get("tool_calls"):
                if active_variant.tool_format == "json_text":
                    messages.append({"role": "assistant", "content": response.get("content") or ""})
                else:
                    messages.append({
                        "role": "assistant",
                        "content": response.get("content") or "",
                        "tool_calls": response["tool_calls"],
                    })

                for tc in response["tool_calls"]:
                    tool_count += 1
                    if tool_count > 8:
                        run_error = "Tool call limit exceeded for one conversation turn"
                        break
                    tool_name = tc.get("function", {}).get("name", "unknown")
                    raw_args = tc.get("function", {}).get("arguments")
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                        if not isinstance(args, dict):
                            raise ValueError("Tool arguments must be a JSON object")
                        with active_telemetry.tool_span(tool_name=tool_name, arguments=args) as span:
                            tool_result = env.execute_tool(tool_name, args)
                            if span is not None:
                                span.update(output=tool_result)
                    except Exception as exc:
                        tool_result = {
                            "status": "error",
                            "code": "INVALID_TOOL_CALL",
                            "message": f"{type(exc).__name__}: {exc}",
                        }
                    _record_tool_message(
                        messages, active_variant, tc.get("id", "call_default"), tool_name, tool_result
                    )

                if run_error:
                    break
                response, retries, model_version, run_error = _act_with_retries(
                    agent, messages, active_variant, active_telemetry, total_usage, f"turn_{turn}.followup_llm"
                )
                retries_total += retries
                if run_error:
                    break

            if run_error:
                break
            final_agent_response = response.get("content") or ""
            messages.append({"role": "assistant", "content": final_agent_response})
            user_reply, is_done = user_sim.respond(final_agent_response)
            messages.append({"role": "user", "content": user_reply})

        latency_seconds = round(time.time() - start_time, 3)
        final_db_snapshot = copy.deepcopy(env.db)

        graders = grader_cls or [TauBenchGrader, PatchedTauBenchGrader]
        if not isinstance(graders, (list, tuple)):
            graders = [graders]

        grader_results: Dict[str, Any] = {}
        if run_error is None:
            for grader in graders:
                key = "patched" if grader is PatchedTauBenchGrader else "tau_bench"
                grader_results[key] = grader.grade(
                    initial_db=initial_db_snapshot,
                    final_db=final_db_snapshot,
                    conversation_history=messages,
                    final_response=final_agent_response,
                    task=task,
                    action_history=env.action_history,
                    policy_violations=env.policy_violations,
                    auth_violations=env.auth_violations,
                )
        else:
            grader_results = {
                ("patched" if g is PatchedTauBenchGrader else "tau_bench"): {
                    "reward": 0.0,
                    "r_action": 0.0,
                    "r_output": 0.0,
                    "passed": False,
                    "action_diagnostics": {"error": "model_call_failed"},
                    "output_diagnostics": {"error": "model_call_failed"},
                }
                for g in graders
            }

        rubric_result: Optional[Dict[str, Any]] = None
        if rubric_judge_enabled and run_error is None:
            r_score, r_diag = rubric_judge_check(
                task=task,
                conversation_history=messages,
                final_response=final_agent_response,
                action_history=env.action_history,
                policy_violations=env.policy_violations,
                auth_violations=env.auth_violations,
                backend=rubric_judge_backend,
                model=rubric_judge_model,
            )
            rubric_result = {"score": r_score, **r_diag}

        baseline_res = grader_results.get("tau_bench") or TauBenchGrader.grade(
            initial_db=initial_db_snapshot,
            final_db=final_db_snapshot,
            conversation_history=messages,
            final_response=final_agent_response,
            task=task,
        )
        patched_res = grader_results.get("patched") or PatchedTauBenchGrader.grade(
            initial_db=initial_db_snapshot,
            final_db=final_db_snapshot,
            conversation_history=messages,
            final_response=final_agent_response,
            task=task,
            action_history=env.action_history,
            policy_violations=env.policy_violations,
            auth_violations=env.auth_violations,
        )

        trace_scores = compute_trace_scores(
            initial_db=initial_db_snapshot,
            final_db=final_db_snapshot,
            task=task,
            baseline_result=baseline_res,
            patched_result=patched_res,
            policy_violations=env.policy_violations,
            auth_violations=env.auth_violations,
            rubric_result=rubric_result,
        )
        primary = next(iter(grader_results.values()))
        cost_usd = round(
            calculate_cost(
                total_usage["prompt_tokens"],
                total_usage["completion_tokens"],
                active_cost.get("cost_per_m_input", 0.0),
                active_cost.get("cost_per_m_output", 0.0),
            ),
            6,
        )

        trial_record: Dict[str, Any] = {
            "trace_id": trace.trace_id,
            "task_id": task["id"],
            "category": task.get("category"),
            "variant": active_variant.to_dict(),
            "seed": seed,
            "model_key": m_key,
            "model_id": agent.model_id,
            "model_version": model_version,
            "temperature": agent.temperature,
            "reward": primary["reward"],
            "passed": primary["passed"],
            "r_action": primary["r_action"],
            "r_output": primary["r_output"],
            "action_diagnostics": primary["action_diagnostics"],
            "output_diagnostics": primary["output_diagnostics"],
            "grader_results": grader_results,
            "trace_scores": trace_scores,
            "rubric_judge": rubric_result,
            "error": run_error,
            "retries_used": retries_total,
            "policy_violations": list(env.policy_violations),
            "auth_violations": list(env.auth_violations),
            "action_history": copy.deepcopy(env.action_history),
            "transcript": copy.deepcopy(messages),
            "initial_db": initial_db_snapshot,
            "final_db": final_db_snapshot,
            "latency_seconds": latency_seconds,
            "usage": total_usage,
            "cost_usd": cost_usd,
            "transcript_turns": len(messages),
            "final_response": final_agent_response,
        }
        trial_record["failure_category"] = classify_failure(trial_record)

        trace.set_output(
            {
                "final_response": final_agent_response,
                "patched_passed": patched_res.get("passed"),
                "failure_category": trial_record["failure_category"],
            },
            metadata={
                "latency_seconds": latency_seconds,
                "cost_usd": cost_usd,
                "retries_used": retries_total,
                "model_version": model_version,
                "prompt_tokens": total_usage["prompt_tokens"],
                "completion_tokens": total_usage["completion_tokens"],
                "total_tokens": total_usage["total_tokens"],
            },
        )
        active_telemetry.push_scores(trace.trace_id, trace_scores)
        if enqueue_failures and not patched_res.get("passed"):
            queue_item_id = active_telemetry.enqueue_failed_trace(trace.trace_id)
            if queue_item_id:
                trial_record["annotation_queue_item_id"] = queue_item_id

        return trial_record


def run_benchmark_suite(
    agent: OpenAIToolAgent,
    tasks: Optional[List[Dict[str, Any]]] = None,
    num_trials: int = 5,
    verbose: bool = True,
    grader_cls: Optional[Any] = None,
    initial_db: Optional[Dict[str, Any]] = None,
    *,
    variant: Optional[HarnessVariant] = None,
    telemetry: Optional[LangfuseTelemetry] = None,
    seed: Optional[int] = None,
    model_key: Optional[str] = None,
    cost_config: Optional[Dict[str, float]] = None,
    run_id: Optional[str] = None,
    rubric_judge_enabled: bool = False,
    rubric_judge_backend: Optional[str] = None,
    rubric_judge_model: Optional[str] = None,
    enqueue_failures: bool = True,
) -> List[Dict[str, Any]]:
    """Run full suite across N trials with environment resets."""
    if tasks is None:
        tasks = BENCHMARK_TASKS

    suite_results: List[Dict[str, Any]] = []
    for task in tasks:
        task_id = task["id"]
        if verbose:
            print(f"[*] Running Task: {task_id} ({task.get('category')}) across {num_trials} trials...")

        trials_data = []
        env = MockRetailEnvironment(initial_db=initial_db, authorized_user_id=task.get("user_id"))
        for trial_idx in range(num_trials):
            env.reset()
            trial_res = run_single_task_trial(
                task=task,
                agent=agent,
                env=env,
                grader_cls=grader_cls,
                variant=variant,
                telemetry=telemetry,
                seed=seed,
                model_key=model_key,
                cost_config=cost_config,
                run_id=run_id,
                rubric_judge_enabled=rubric_judge_enabled,
                rubric_judge_backend=rubric_judge_backend,
                rubric_judge_model=rubric_judge_model,
                enqueue_failures=enqueue_failures,
            )
            trial_res["trial_index"] = trial_idx
            trials_data.append(trial_res)

        suite_results.append({
            "task_id": task_id,
            "category": task.get("category"),
            "description": task.get("description"),
            "trials": trials_data,
        })

    return suite_results
