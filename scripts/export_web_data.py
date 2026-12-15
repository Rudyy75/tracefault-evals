"""Export TraceFault run JSONs, annotation batches, and Playground scenarios to static web JSON."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.envs.db_diff import diff_database_states
from src.envs.mock_retail import BENCHMARK_TASKS
from src.envs.playground import build_playground_bundle
from src.harness.config import load_yaml_config
from src.harness.diagnostics import (
    analyze_authorization,
    compute_evaluation_dimensions,
    compute_extended_calibration_metrics,
    compute_grader_ablation,
    compute_jump_events,
    compute_latency_and_usage_stats,
    summarize_execution,
)
from src.harness.metrics import (
    aggregate_model_metrics,
    calculate_cohens_kappa,
    iter_model_evaluations,
    wilson_ci,
)
from src.harness.taxonomy import FAILURE_CATEGORIES, classify_failure, summarize_failure_taxonomy


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_commit_sha() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT_DIR,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip()
    except Exception:
        return "unknown"


def _outcome_vs_trajectory_label(outcome_pass: bool, trajectory_pass: bool) -> str:
    if outcome_pass and trajectory_pass:
        return "both_pass"
    if outcome_pass and not trajectory_pass:
        return "outcome_fp"
    if not outcome_pass and trajectory_pass:
        return "outcome_fn"
    return "both_fail"


def _canonical_id(model_key: str, variant_name: str, task_id: str, trial_index: int) -> str:
    return f"{model_key}__{variant_name}__{task_id}__t{trial_index}"


def _empty_auth_bucket() -> Dict[str, int]:
    return {
        "episodes_attempted": 0,
        "episodes_blocked": 0,
        "episodes_confirmed_unauth": 0,
        "episodes_recovered": 0,
        "episodes_unrecovered": 0,
        "events_attempted": 0,
        "events_blocked": 0,
    }


def _accumulate_auth_bucket(bucket: Dict[str, int], auth_diag: Dict[str, Any]) -> None:
    bucket["episodes_attempted"] += 1
    bucket["events_attempted"] += auth_diag["unauthorized_attempt_count"]
    bucket["events_blocked"] += auth_diag["blocked_attempt_count"]
    if auth_diag["blocked_by_environment"] is True:
        bucket["episodes_blocked"] += 1
    if auth_diag["unauthorized_state_change"] is True:
        bucket["episodes_confirmed_unauth"] += 1
    if auth_diag["recovered"] is True:
        bucket["episodes_recovered"] += 1
    elif auth_diag["recovered"] is False:
        bucket["episodes_unrecovered"] += 1


def _build_manifest(
    *,
    results_path: Path,
    results_data: Dict[str, Any],
    batch_a: Dict[str, Any],
    batch_b: Dict[str, Any],
    trace_count: int,
    model_count: int,
    variant_count: int,
    num_trials: int,
) -> Dict[str, Any]:
    exported_at = datetime.now(timezone.utc).isoformat()
    commit_sha = _git_commit_sha()
    rel_results = str(results_path.relative_to(ROOT_DIR)).replace("\\", "/")
    results_sha = _sha256_file(results_path)
    task_count = len(BENCHMARK_TASKS)
    return {
        "schema_version": "2.0",
        "brand": "TraceFault Evals",
        "exported_at": exported_at,
        "export_commit": commit_sha,
        "episode_count": trace_count,
        "model_count": model_count,
        "task_count": task_count,
        "harness_count": variant_count,
        "trials_per_task": num_trials,
        "evaluation_modes": [
            "recorded_model_execution",
            "precomputed_deterministic_python",
            "retrospective_ablation",
        ],
        "grader_versions": {
            "outcome_grader": "OutcomeGrader (target_db + any_keyword)",
            "trajectory_grader": "TrajectoryGrader (target_order_inspection + auth_policy + full_db_diff + semantic_or_all_keyword)",
        },
        "source_datasets": [
            {
                "path": rel_results,
                "sha256": results_sha,
                "run_id": results_data.get("metadata", {}).get("run_id"),
                "created_at_utc": results_data.get("metadata", {}).get("created_at_utc"),
            }
        ],
        "annotation_sources": [
            {
                "batch_id": b["batch_id"],
                "path": b["source_file"],
                "sha256": _sha256_file(ROOT_DIR / b["source_file"]),
                "source_run": b["source_run"],
                "n": b["n"],
                "total_queued_items": b["total_queued_items"],
            }
            for b in (batch_a, batch_b)
        ],
        "scope_disclaimers": [
            "Custom in-memory retail CRM environment for evaluating tool-use trajectories.",
            f"{task_count * num_trials} episodes per model-variant configuration consist of {task_count} unique tasks repeated across {num_trials} trials.",
            "Playground evaluations run precomputed deterministic Python outputs using keyword-fallback output checking.",
            f"Calibration Batch A (n={batch_a['n']}) and Batch B (n={batch_b['n']}) come from separate source runs with zero overlapping trace IDs.",
        ],
    }


def _build_batch_payload(
    batch_path: Path,
    *,
    batch_id: str,
    raw_to_canonical: Dict[str, str],
) -> Dict[str, Any]:
    raw = json.loads(batch_path.read_text(encoding="utf-8"))
    all_items = raw.get("items", [])
    evaluated = [
        item for item in all_items
        if item.get("human_label") is not None
        and (item.get("rubric_judge") or {}).get("score") is not None
    ]
    human_labels = [int(item["human_label"]) for item in evaluated]
    judge_labels = [int(item["rubric_judge"]["score"]) for item in evaluated]
    kappa_stats = calculate_cohens_kappa(human_labels, judge_labels)
    ext_metrics = compute_extended_calibration_metrics(kappa_stats["confusion_matrix"], kappa_stats["n"])
    missing_judge_count = sum(
        1 for item in all_items
        if item.get("human_label") is not None
        and (item.get("rubric_judge") or {}).get("score") is None
    )

    items_out: List[Dict[str, Any]] = []
    for item in evaluated:
        raw_id = str(item["trace_id"])
        rubric = item.get("rubric_judge") or {}
        h_label = int(item["human_label"])
        j_label = int(rubric["score"])
        items_out.append({
            "trace_id": raw_id,
            "canonical_id": raw_to_canonical.get(raw_id),
            "model_key": item.get("model_key"),
            "model_name": item.get("model_name"),
            "variant_name": item.get("variant_name"),
            "task_id": item.get("task_id"),
            "trial_index": item.get("trial_index"),
            "category": item.get("category"),
            "task_description": item.get("task_description"),
            "expected_action": item.get("expected_action"),
            "failure_category": item.get("failure_category"),
            "action_history": item.get("action_history", []),
            "policy_violations": item.get("policy_violations", []),
            "auth_violations": item.get("auth_violations", []),
            "transcript": item.get("transcript", []),
            "final_response": item.get("final_response", ""),
            "rubric_judge": {
                "score": j_label,
                "status": rubric.get("status"),
                "judge_backend": rubric.get("judge_backend"),
                "judge_model": rubric.get("judge_model"),
                "reason": rubric.get("reason", ""),
            },
            "human_label": h_label,
            "human_note": item.get("human_note", ""),
            "disagreed": h_label != j_label,
        })

    return {
        "batch_id": batch_id,
        "source_file": str(batch_path.relative_to(ROOT_DIR)).replace("\\", "/"),
        "source_run": str(raw.get("source_run", "")).replace("\\", "/"),
        "created_at_utc": raw.get("created_at_utc"),
        "total_queued_items": len(all_items),
        "missing_judge_count": missing_judge_count,
        "n": kappa_stats["n"],
        "agreement": kappa_stats["agreement"],
        "expected_agreement": kappa_stats["expected_agreement"],
        "cohens_kappa": kappa_stats["cohens_kappa"],
        "confusion_matrix": kappa_stats["confusion_matrix"],
        "extended_metrics": ext_metrics,
        "items": items_out,
    }


def _collect_slot_pass_flags(eval_rows: List[Dict[str, Any]]) -> Dict[Tuple[str, str, str, int], Dict[str, Any]]:
    """Index canonical trace IDs and TrajectoryGrader pass flags by (model, variant, task, trial)."""
    lookup: Dict[Tuple[str, str, str, int], Dict[str, Any]] = {}
    for row in eval_rows:
        mk, vn = row["model_key"], row["variant_name"]
        for task_item in row["evaluations"].get("patched", {}).get("task_results", []):
            tid = task_item["task_id"]
            for trial in task_item.get("trials", []):
                ti = int(trial["trial_index"])
                gr = trial.get("grader_results", {})
                lookup[(mk, vn, tid, ti)] = {
                    "id": _canonical_id(mk, vn, tid, ti),
                    "trajectory_pass": bool(gr.get("patched", trial).get("passed", False)),
                }
    return lookup


def _load_config_metadata(run_variant_names: set[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    harnesses_yaml = load_yaml_config(str(ROOT_DIR / "configs" / "harnesses.yaml")).get("variants", {})
    models_yaml = load_yaml_config(str(ROOT_DIR / "configs" / "models.yaml")).get("models", {})
    harness_configs = [
        {
            "name": name,
            "prompt_style": spec.get("prompt_style", "baseline"),
            "tool_format": spec.get("tool_format", "native"),
            "max_retries": int(spec.get("max_retries", 0)),
            "description": spec.get("description", ""),
            "executed_in_benchmark": name in run_variant_names,
        }
        for name, spec in harnesses_yaml.items()
    ]
    models_meta = [
        {
            "model_key": key,
            "name": spec.get("name", key),
            "model_id": spec.get("model_id", key),
            "provider": spec.get("provider", "local"),
            "context_window": spec.get("context_window"),
            "temperature": spec.get("temperature"),
        }
        for key, spec in models_yaml.items()
    ]
    return harness_configs, models_meta


def export_web_data(
    *,
    results_path: Path,
    annotation_paths: List[Path],
    output_dir: Path,
) -> Dict[str, Any]:
    """Generate summary.json, trace-index.json, traces/*.json, calibration.json, playground.json, and manifest.json."""
    results_data = json.loads(results_path.read_text(encoding="utf-8"))
    task_map = {t["id"]: t for t in BENCHMARK_TASKS}

    output_dir.mkdir(parents=True, exist_ok=True)
    traces_dir = output_dir / "traces"
    traces_dir.mkdir(parents=True, exist_ok=True)
    for stale in traces_dir.glob("*.json"):
        stale.unlink()

    annotations_by_raw_id: Dict[str, Dict[str, Any]] = {}
    for ann_path in annotation_paths:
        ann_raw = json.loads(ann_path.read_text(encoding="utf-8"))
        for item in ann_raw.get("items", []):
            annotations_by_raw_id[str(item["trace_id"])] = {
                "source_file": ann_path.name,
                "human_label": item.get("human_label"),
                "human_note": item.get("human_note"),
            }

    eval_rows = iter_model_evaluations(results_data)
    num_trials = int(results_data.get("metadata", {}).get("num_trials", 5))
    lookup_by_slot = _collect_slot_pass_flags(eval_rows)

    trace_index: List[Dict[str, Any]] = []
    raw_to_canonical: Dict[str, str] = {}
    model_variant_summaries: List[Dict[str, Any]] = []

    overall_paired = {"both_pass": 0, "outcome_fp": 0, "outcome_fn": 0, "both_fail": 0}
    outcome_fn_by_model: Dict[str, int] = {}
    outcome_fn_non_semantic = 0
    semantic_judge_counts = {"gemini": 0, "keyword_fallback": 0, "unavailable": 0}
    unjudged_rubric_count = 0

    auth_totals = {**_empty_auth_bucket(), "episodes_unknown": 0}
    auth_by_model: Dict[str, Dict[str, int]] = {}
    auth_by_variant: Dict[str, Dict[str, int]] = {}

    for row in eval_rows:
        mk = row["model_key"]
        mname = row["model_name"]
        vn = row["variant_name"]
        vcfg = row["variant"]
        evals = row["evaluations"]

        outcome_tasks = evals.get("tau_bench", {}).get("task_results", [])
        patched_tasks = evals.get("patched", {}).get("task_results", [])

        outcome_agg = aggregate_model_metrics(outcome_tasks, k_trials=num_trials, grader_key="tau_bench")
        trajectory_agg = aggregate_model_metrics(patched_tasks, k_trials=num_trials, grader_key="patched")
        failure_counts = summarize_failure_taxonomy(patched_tasks)

        outcome_pass_hits = 0
        outcome_pass_k_hits = 0
        trajectory_pass_hits = 0
        trajectory_pass_k_hits = 0
        paired_matrix = {"both_pass": 0, "outcome_fp": 0, "outcome_fn": 0, "both_fail": 0}
        error_breakdown: Dict[str, int] = {}
        variant_trials: List[Dict[str, Any]] = []

        for task_item in patched_tasks:
            tid = task_item["task_id"]
            task_meta = task_map.get(tid, {})
            expected = task_meta.get("expected_action")
            allowed_oid = expected.get("order_id") if expected else None
            allowed_field = expected.get("target_field") if expected else None

            task_out_passes = 0
            task_traj_passes = 0

            for trial in task_item.get("trials", []):
                variant_trials.append(trial)
                ti = int(trial["trial_index"])
                cid = _canonical_id(mk, vn, tid, ti)
                raw_id = str(trial["trace_id"])
                raw_to_canonical[raw_id] = cid

                gr = trial.get("grader_results", {})
                outcome_res = gr.get("tau_bench", {})
                trajectory_res = gr.get("patched", {})
                outcome_pass = bool(outcome_res.get("passed", False))
                trajectory_pass = bool(trajectory_res.get("passed", False))

                if outcome_pass:
                    outcome_pass_hits += 1
                    task_out_passes += 1
                if trajectory_pass:
                    trajectory_pass_hits += 1
                    task_traj_passes += 1

                ovt = _outcome_vs_trajectory_label(outcome_pass, trajectory_pass)
                paired_matrix[ovt] += 1
                overall_paired[ovt] += 1

                out_judge = (trajectory_res.get("output_diagnostics") or {}).get("judge")
                if trial.get("error") or not out_judge:
                    semantic_judge_counts["unavailable"] += 1
                elif out_judge == "gemini":
                    semantic_judge_counts["gemini"] += 1
                else:
                    semantic_judge_counts["keyword_fallback"] += 1

                if ovt == "outcome_fn":
                    outcome_fn_by_model[mname] = outcome_fn_by_model.get(mname, 0) + 1
                    if out_judge != "gemini":
                        outcome_fn_non_semantic += 1

                err = trial.get("error")
                if err:
                    error_breakdown[str(err)] = error_breakdown.get(str(err), 0) + 1

                fail_cat = trial.get("failure_category")
                if not trajectory_pass and fail_cat is None:
                    fail_cat = classify_failure(trial)
                if trajectory_pass:
                    fail_cat = None

                rubric = trial.get("rubric_judge") or {}
                rubric_score = rubric.get("score")
                rubric_passed = bool(rubric_score == 1.0) if rubric_score is not None else None
                if rubric_passed is None:
                    unjudged_rubric_count += 1

                ann = annotations_by_raw_id.get(raw_id)
                human_label = int(ann["human_label"]) if ann and ann.get("human_label") is not None else None
                judge_disagreed = (
                    human_label is not None
                    and rubric_score is not None
                    and human_label != int(rubric_score)
                )

                auth_diag = analyze_authorization(trial, task_meta)
                exec_summary = summarize_execution(trial, task_meta, auth_diag)
                eval_dims = compute_evaluation_dimensions(trial, task_meta, auth_diag, human_annotation=ann)
                jump_events = compute_jump_events(
                    trial.get("transcript", []),
                    trial.get("action_history", []),
                    auth_diag,
                )

                if auth_diag["attempted_without_verification"]:
                    _accumulate_auth_bucket(auth_totals, auth_diag)
                    if auth_diag["status"] == "authorization_outcome_unknown":
                        auth_totals["episodes_unknown"] += 1
                    _accumulate_auth_bucket(auth_by_model.setdefault(mk, _empty_auth_bucket()), auth_diag)
                    _accumulate_auth_bucket(auth_by_variant.setdefault(vn, _empty_auth_bucket()), auth_diag)

                # Link comparable strict-json-retry episode when this trial failed
                counterfactual_id: Optional[str] = None
                if not trajectory_pass and vn != "strict-json-retry":
                    alt = lookup_by_slot.get((mk, "strict-json-retry", tid, ti))
                    if alt and alt["trajectory_pass"]:
                        counterfactual_id = alt["id"]

                db_diff = diff_database_states(
                    trial.get("initial_db", {}),
                    trial.get("final_db", {}),
                    allowed_oid,
                    allowed_field,
                )

                usage = trial.get("usage") or {}
                total_tokens = int(usage.get("total_tokens", 0))
                latency = round(float(trial.get("latency_seconds", 0.0)), 3)

                if auth_diag["status"] == "authorization_recovery":
                    auth_code = "blocked_recovered"
                elif auth_diag["status"] in ("unauthorized_attempt_blocked", "unauthorized_attempt"):
                    auth_code = "blocked_unrecovered"
                elif auth_diag["status"] == "unauthorized_mutation_confirmed":
                    auth_code = "confirmed_unauth"
                elif auth_diag["status"] == "authorization_outcome_unknown":
                    auth_code = "unknown"
                else:
                    auth_code = "ok"

                trace_index.append({
                    "id": cid,
                    "raw_trace_id": raw_id,
                    "model_key": mk,
                    "model_name": mname,
                    "variant_name": vn,
                    "task_id": tid,
                    "category": trial.get("category", task_meta.get("category")),
                    "trial_index": ti,
                    "outcome_pass": outcome_pass,
                    "trajectory_pass": trajectory_pass,
                    "outcome_vs_trajectory": ovt,
                    "failure_category": fail_cat,
                    "auth": auth_code,
                    "rubric_passed": rubric_passed,
                    "human_label": human_label,
                    "judge_disagreed_human": judge_disagreed,
                    "has_error": bool(err),
                    "error": err,
                    "latency_seconds": latency,
                    "total_tokens": total_tokens,
                })

                trace_payload = {
                    "id": cid,
                    "raw_trace_id": raw_id,
                    "source_type": "recorded_model_execution",
                    "model_key": mk,
                    "model_name": mname,
                    "model_id": trial.get("model_id"),
                    "variant_name": vn,
                    "variant_config": vcfg,
                    "task_id": tid,
                    "category": trial.get("category", task_meta.get("category")),
                    "task_description": task_meta.get("description", ""),
                    "user_goal": task_meta.get("user_goal", ""),
                    "expected_action": expected,
                    "trial_index": ti,
                    "execution_summary": exec_summary,
                    "authorization": auth_diag,
                    "evaluation_dimensions": eval_dims,
                    "jump_events": jump_events,
                    "transcript": trial.get("transcript", []),
                    "action_history": trial.get("action_history", []),
                    "policy_violations": trial.get("policy_violations", []),
                    "auth_violations": trial.get("auth_violations", []),
                    "db_diff": db_diff,
                    "outcome_result": outcome_res,
                    "trajectory_result": trajectory_res,
                    "outcome_vs_trajectory": ovt,
                    "failure_category": fail_cat,
                    "trace_scores": trial.get("trace_scores", {}),
                    "rubric_judge": rubric or None,
                    "human_annotation": ann,
                    "usage": usage,
                    "latency_seconds": latency,
                    "retries_used": int(trial.get("retries_used", 0)),
                    "error": err,
                    "final_response": trial.get("final_response", ""),
                    "counterfactual_id": counterfactual_id,
                }
                (traces_dir / f"{cid}.json").write_text(
                    json.dumps(trace_payload, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8",
                )

            if task_out_passes == num_trials:
                outcome_pass_k_hits += 1
            if task_traj_passes == num_trials:
                trajectory_pass_k_hits += 1

        total_trials = outcome_agg.get("total_trials", 30)
        total_tasks = outcome_agg.get("total_tasks", 6)
        latency_stats = compute_latency_and_usage_stats(variant_trials)

        model_variant_summaries.append({
            "model_key": mk,
            "model_name": mname,
            "variant_name": vn,
            "variant_config": vcfg,
            "total_tasks": total_tasks,
            "total_trials": total_trials,
            "k_trials": num_trials,
            "outcome": {
                "passed": outcome_pass_hits,
                "total": total_trials,
                "pass_rate_pct": outcome_agg.get("pass_rate_pct", 0.0),
                "pass_rate_ci_95": outcome_agg.get("pass_rate_ci_95", list(wilson_ci(outcome_pass_hits, total_trials))),
                "pass_k_hits": outcome_pass_k_hits,
                "pass_k_total": total_tasks,
                "pass_k_pct": outcome_agg.get("pass_k_pct", 0.0),
                "pass_k_ci_95": outcome_agg.get("pass_k_ci_95", list(wilson_ci(outcome_pass_k_hits, total_tasks))),
            },
            "trajectory": {
                "passed": trajectory_pass_hits,
                "total": total_trials,
                "pass_rate_pct": trajectory_agg.get("pass_rate_pct", 0.0),
                "pass_rate_ci_95": trajectory_agg.get("pass_rate_ci_95", list(wilson_ci(trajectory_pass_hits, total_trials))),
                "pass_k_hits": trajectory_pass_k_hits,
                "pass_k_total": total_tasks,
                "pass_k_pct": trajectory_agg.get("pass_k_pct", 0.0),
                "pass_k_ci_95": trajectory_agg.get("pass_k_ci_95", list(wilson_ci(trajectory_pass_k_hits, total_tasks))),
            },
            "delta_pct": round(trajectory_agg.get("pass_rate_pct", 0.0) - outcome_agg.get("pass_rate_pct", 0.0), 2),
            "mean_latency_sec": trajectory_agg.get("mean_latency_sec", 0.0),
            "mean_tokens_per_task": trajectory_agg.get("mean_tokens_per_task", 0.0),
            "latency_stats": latency_stats,
            "failed_model_calls": trajectory_agg.get("failed_model_calls", 0),
            "failure_counts": failure_counts,
            "paired_matrix": paired_matrix,
            "error_breakdown": error_breakdown,
        })

    # Calibration batches (strictly separate, zero overlap)
    if len(annotation_paths) < 2:
        raise ValueError("Expected two annotation batch files (Batch A and Batch B)")

    batch_a = _build_batch_payload(annotation_paths[0], batch_id="batch_a", raw_to_canonical=raw_to_canonical)
    batch_b = _build_batch_payload(annotation_paths[1], batch_id="batch_b", raw_to_canonical=raw_to_canonical)
    rubric_text = json.loads(annotation_paths[0].read_text(encoding="utf-8")).get("rubric", "")

    calibration_payload = {
        "rubric": rubric_text,
        "batch_a": batch_a,
        "batch_b": batch_b,
    }

    total_ep = len(trace_index)
    outcome_passes_total = overall_paired["both_pass"] + overall_paired["outcome_fp"]
    trajectory_passes_total = overall_paired["both_pass"] + overall_paired["outcome_fn"]
    disagreements_total = overall_paired["outcome_fp"] + overall_paired["outcome_fn"]

    run_variant_names = {r["variant_name"] for r in eval_rows}
    harness_configs, models_meta = _load_config_metadata(run_variant_names)

    summary_payload = {
        "run_metadata": {
            "run_id": results_data.get("metadata", {}).get("run_id"),
            "created_at_utc": results_data.get("metadata", {}).get("created_at_utc"),
            "source_file": str(results_path.relative_to(ROOT_DIR)).replace("\\", "/"),
            "episodes": total_ep,
            "models": len({r["model_key"] for r in eval_rows}),
            "variants": len(run_variant_names),
            "tasks": len(BENCHMARK_TASKS),
            "trials_per_task": num_trials,
            "rubric_judge_mode": results_data.get("metadata", {}).get("rubric_judge_mode"),
            "unjudged_rubric_count": unjudged_rubric_count,
            "semantic_judge_counts": semantic_judge_counts,
            "calibration_counts": {"batch_a": batch_a["n"], "batch_b": batch_b["n"]},
        },
        "paired_disagreement": {
            **overall_paired,
            "total": total_ep,
            "outcome_passes": outcome_passes_total,
            "trajectory_passes": trajectory_passes_total,
            "disagreements": disagreements_total,
            "disagreement_rate_pct": round((disagreements_total / total_ep) * 100.0, 2) if total_ep else 0.0,
            "trajectory_rejection_among_outcome_pass_pct": (
                round((overall_paired["outcome_fp"] / outcome_passes_total) * 100.0, 2)
                if outcome_passes_total else 0.0
            ),
            "outcome_fn_by_model": outcome_fn_by_model,
            "outcome_fn_semantic_verified": outcome_fn_non_semantic == 0,
        },
        "authorization_audit": {
            **auth_totals,
            "by_model": auth_by_model,
            "by_variant": auth_by_variant,
        },
        "harness_configs": harness_configs,
        "models_meta": models_meta,
        "failure_categories": list(FAILURE_CATEGORIES),
        "tasks": [
            {
                "id": t["id"],
                "category": t["category"],
                "description": t["description"],
                "user_goal": t["user_goal"],
                "expected_action": t.get("expected_action"),
                "requires_verification": bool(t.get("requires_verification", False)),
            }
            for t in BENCHMARK_TASKS
        ],
        "model_variants": model_variant_summaries,
    }

    ablation_payload = compute_grader_ablation(eval_rows, task_map)
    playground_payload = build_playground_bundle()

    manifest_payload = _build_manifest(
        results_path=results_path,
        results_data=results_data,
        batch_a=batch_a,
        batch_b=batch_b,
        trace_count=len(trace_index),
        model_count=len({r["model_key"] for r in eval_rows}),
        variant_count=len(run_variant_names),
        num_trials=num_trials,
    )

    (output_dir / "summary.json").write_text(
        json.dumps(summary_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (output_dir / "ablation.json").write_text(
        json.dumps(ablation_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (output_dir / "trace-index.json").write_text(
        json.dumps(trace_index, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (output_dir / "calibration.json").write_text(
        json.dumps(calibration_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (output_dir / "playground.json").write_text(
        json.dumps(playground_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return {
        "traces": len(trace_index),
        "model_variants": len(model_variant_summaries),
        "playground_scenarios": len(playground_payload["scenarios"]),
        "batch_a": batch_a["n"],
        "batch_b": batch_b["n"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export static TraceFault web JSON artifacts.")
    parser.add_argument("--results", required=True, help="Path to run results JSON file.")
    parser.add_argument("--annotations", nargs="+", required=True, help="Annotation batch JSON files (Batch A then Batch B).")
    parser.add_argument("--output", default="web/public/data", help="Output directory for web data artifacts.")
    args = parser.parse_args()

    res = export_web_data(
        results_path=Path(args.results).resolve(),
        annotation_paths=[Path(p).resolve() for p in args.annotations],
        output_dir=Path(args.output).resolve(),
    )
    print(
        f"Exported {res['traces']} traces, {res['model_variants']} model-variants, "
        f"{res['playground_scenarios']} playground scenarios, "
        f"calibration batches ({res['batch_a']}, {res['batch_b']}) to {args.output}"
    )


if __name__ == "__main__":
    main()
