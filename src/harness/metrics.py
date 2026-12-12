"""Statistical metrics, Wilson confidence intervals, and inter-rater agreement."""

import math
import statistics
from typing import Any, Dict, List, Optional, Tuple

from src.harness.taxonomy import summarize_failure_taxonomy


def calculate_pass_k(trial_passes: List[int], k: int) -> float:
    """Return 1.0 if all first k trials passed, else 0.0."""
    if not trial_passes or len(trial_passes) < k:
        return 0.0
    return 1.0 if sum(trial_passes[:k]) == k else 0.0


def calculate_variance(trial_passes: List[int]) -> float:
    """Calculate sample standard deviation of pass/fail across trials."""
    if len(trial_passes) <= 1:
        return 0.0
    return statistics.stdev(trial_passes)


def calculate_cost(
    prompt_tokens: int,
    completion_tokens: int,
    cost_per_m_input: float = 0.15,
    cost_per_m_output: float = 0.60,
) -> float:
    """Compute estimated dollar cost based on token counts."""
    input_cost = (prompt_tokens / 1_000_000.0) * cost_per_m_input
    output_cost = (completion_tokens / 1_000_000.0) * cost_per_m_output
    return input_cost + output_cost


def wilson_ci(successes: int, total: int, z: float = 1.96) -> Tuple[float, float]:
    """Return bounded 95% Wilson score confidence interval as percentages."""
    if total <= 0:
        return (0.0, 0.0)
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    low = max(0.0, (center - margin) * 100.0)
    high = min(100.0, (center + margin) * 100.0)
    return (round(low, 2), round(high, 2))


def calculate_cohens_kappa(human_labels: List[int], judge_labels: List[int]) -> Dict[str, Any]:
    """Compute observed agreement and Cohen's kappa for binary labels (0/1)."""
    if len(human_labels) != len(judge_labels):
        raise ValueError("human_labels and judge_labels must have equal length")
    n = len(human_labels)
    if n == 0:
        return {
            "n": 0,
            "agreement": 0.0,
            "expected_agreement": 0.0,
            "cohens_kappa": 0.0,
            "confusion_matrix": {"tp": 0, "fp": 0, "tn": 0, "fn": 0},
        }

    tp = sum(1 for h, j in zip(human_labels, judge_labels) if h == 1 and j == 1)
    fp = sum(1 for h, j in zip(human_labels, judge_labels) if h == 0 and j == 1)
    tn = sum(1 for h, j in zip(human_labels, judge_labels) if h == 0 and j == 0)
    fn = sum(1 for h, j in zip(human_labels, judge_labels) if h == 1 and j == 0)

    po = (tp + tn) / n
    pe = (((tp + fn) * (tp + fp)) + ((tn + fp) * (tn + fn))) / (n * n)
    if abs(1.0 - pe) < 1e-12:
        kappa = 1.0 if po == 1.0 else 0.0
    else:
        kappa = (po - pe) / (1.0 - pe)

    return {
        "n": n,
        "agreement": round(po, 4),
        "expected_agreement": round(pe, 4),
        "cohens_kappa": round(kappa, 4),
        "confusion_matrix": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
    }


def aggregate_model_metrics(
    task_results: List[Dict[str, Any]],
    k_trials: int = 3,
    cost_config: Optional[Dict[str, float]] = None,
    grader_key: str = "tau_bench",
) -> Dict[str, Any]:
    """Aggregate trial results, Wilson 95% CIs, cost, rubric rates, and failure counts."""
    active_cost = cost_config or {"cost_per_m_input": 0.15, "cost_per_m_output": 0.60}

    total_tasks = len(task_results)
    if total_tasks == 0:
        return {}

    all_trial_passes: List[int] = []
    pass_k_hits = 0
    task_variances: List[float] = []
    total_latencies: List[float] = []
    total_tokens_list: List[int] = []
    total_costs: List[float] = []
    rubric_scores: List[float] = []

    for item in task_results:
        trials = item.get("trials", [])
        passes = [
            1 if t.get("grader_results", {}).get(grader_key, t).get("passed", False) else 0
            for t in trials
        ]
        all_trial_passes.extend(passes)
        if len(passes) >= k_trials and sum(passes[:k_trials]) == k_trials:
            pass_k_hits += 1
        task_variances.append(calculate_variance(passes))

        for t in trials:
            total_latencies.append(float(t.get("latency_seconds", 0.0)))
            usage = t.get("usage", {})
            p_tok = int(usage.get("prompt_tokens", 0))
            c_tok = int(usage.get("completion_tokens", 0))
            t_tok = int(usage.get("total_tokens", 0))
            total_tokens_list.append(t_tok)
            total_costs.append(
                float(t["cost_usd"])
                if cost_config is None and t.get("cost_usd") is not None
                else calculate_cost(
                    p_tok,
                    c_tok,
                    active_cost.get("cost_per_m_input", 0.15),
                    active_cost.get("cost_per_m_output", 0.60),
                )
            )
            rubric = t.get("rubric_judge") or {}
            if rubric.get("score") is not None:
                rubric_scores.append(float(rubric["score"]))

    total_trials = len(all_trial_passes)
    pass_hits = sum(all_trial_passes)
    overall_pass_rate = (pass_hits / total_trials) * 100.0 if total_trials else 0.0
    pass_k_rate = (pass_k_hits / total_tasks) * 100.0 if total_tasks else 0.0

    metrics: Dict[str, Any] = {
        "total_tasks": total_tasks,
        "total_trials": total_trials,
        "k_trials": k_trials,
        "pass_rate_pct": round(overall_pass_rate, 2),
        "pass_rate_ci_95": list(wilson_ci(pass_hits, total_trials)),
        "pass_k_pct": round(pass_k_rate, 2),
        "pass_k_ci_95": list(wilson_ci(pass_k_hits, total_tasks)),
        "mean_variance": round(statistics.mean(task_variances) if task_variances else 0.0, 4),
        "mean_latency_sec": round(statistics.mean(total_latencies) if total_latencies else 0.0, 2),
        "mean_tokens_per_task": round(statistics.mean(total_tokens_list) if total_tokens_list else 0.0, 1),
        "mean_cost_per_task_usd": round(statistics.mean(total_costs) if total_costs else 0.0, 6),
        "total_cost_usd": round(sum(total_costs), 6),
        "failed_model_calls": sum(
            1 for item in task_results for t in item.get("trials", []) if t.get("error")
        ),
        "rubric_evaluated_trials": len(rubric_scores),
        "rubric_pass_rate_pct": round((sum(rubric_scores) / len(rubric_scores)) * 100.0, 2) if rubric_scores else None,
    }
    if grader_key == "patched":
        metrics["failure_taxonomy"] = summarize_failure_taxonomy(task_results)
    return metrics


def iter_model_evaluations(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Flatten legacy (`models[m].evaluations`) and multi-variant (`models[m].variants`) schemas."""
    rows: List[Dict[str, Any]] = []
    for model_key, model_data in data.get("models", {}).items():
        info = model_data.get("info", {})
        model_name = str(info.get("name", model_key))
        variants = model_data.get("variants")
        if isinstance(variants, dict):
            for variant_name, variant_block in variants.items():
                variant_cfg = variant_block.get("variant", {"name": variant_name})
                evals = variant_block.get("evaluations", {})
                if evals:
                    rows.append({
                        "model_key": model_key,
                        "model_name": model_name,
                        "variant_name": variant_name,
                        "variant": variant_cfg,
                        "evaluations": evals,
                    })
        elif isinstance(model_data.get("evaluations"), dict):
            rows.append({
                "model_key": model_key,
                "model_name": model_name,
                "variant_name": "baseline-native",
                "variant": {"name": "baseline-native", "prompt_style": "baseline", "tool_format": "native", "max_retries": 0},
                "evaluations": model_data["evaluations"],
            })
    return rows

