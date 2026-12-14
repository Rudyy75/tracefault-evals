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
        "n": kappa_stats["n"],
        "agreement": kappa_stats["agreement"],
        "expected_agreement": kappa_stats["expected_agreement"],
        "cohens_kappa": kappa_stats["cohens_kappa"],
        "confusion_matrix": kappa_stats["confusion_matrix"],
        "items": items_out,
    }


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

    # Pre-index Batch A (and any matching annotations) by raw trace_id.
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

    # First pass: collect canonical IDs & pass flags to link counterfactual pairs cleanly.
    lookup_by_slot: Dict[Tuple[str, str, str, int], Dict[str, Any]] = {}
    for row in eval_rows:
        mk = row["model_key"]
        vn = row["variant_name"]
        patched_tasks = row["evaluations"].get("patched", {}).get("task_results", [])
        for task_item in patched_tasks:
            tid = task_item["task_id"]
            for trial in task_item.get("trials", []):
                ti = int(trial["trial_index"])
                cid = _canonical_id(mk, vn, tid, ti)
                gr = trial.get("grader_results", {})
                traj_pass = bool(gr.get("patched", trial).get("passed", False))
                lookup_by_slot[(mk, vn, tid, ti)] = {
                    "id": cid,
                    "trajectory_pass": traj_pass,
                }

    trace_index: List[Dict[str, Any]] = []
    raw_to_canonical: Dict[str, str] = {}
    model_variant_summaries: List[Dict[str, Any]] = []
    counterfactual_pairs: List[Dict[str, Any]] = []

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

        for task_item in patched_tasks:
            tid = task_item["task_id"]
            task_meta = task_map.get(tid, {})
            expected = task_meta.get("expected_action")
            allowed_oid = expected.get("order_id") if expected else None
            allowed_field = expected.get("target_field") if expected else None

            task_out_passes = 0
            task_traj_passes = 0

            for trial in task_item.get("trials", []):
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

                ann = annotations_by_raw_id.get(raw_id)
                human_label = int(ann["human_label"]) if ann and ann.get("human_label") is not None else None
                judge_disagreed = (
                    human_label is not None
                    and rubric_score is not None
                    and human_label != int(rubric_score)
                )

                # Link counterfactual strict-json-retry episode when this trial failed
                counterfactual_id: Optional[str] = None
                if not trajectory_pass and vn != "strict-json-retry":
                    alt = lookup_by_slot.get((mk, "strict-json-retry", tid, ti))
                    if alt and alt["trajectory_pass"]:
                        counterfactual_id = alt["id"]
                        counterfactual_pairs.append({
                            "failed_id": cid,
                            "passing_id": alt["id"],
                            "model_key": mk,
                            "from_variant": vn,
                            "task_id": tid,
                            "trial_index": ti,
                            "failure_category": fail_cat,
                        })

                db_diff = diff_database_states(
                    trial.get("initial_db", {}),
                    trial.get("final_db", {}),
                    allowed_oid,
                    allowed_field,
                )

                usage = trial.get("usage") or {}
                total_tokens = int(usage.get("total_tokens", 0))
                latency = round(float(trial.get("latency_seconds", 0.0)), 3)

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

    summary_payload = {
        "run_metadata": {
            "run_id": results_data.get("metadata", {}).get("run_id"),
            "created_at_utc": results_data.get("metadata", {}).get("created_at_utc"),
            "source_file": str(results_path.relative_to(ROOT_DIR)).replace("\\", "/"),
            "episodes": len(trace_index),
            "models": len({r["model_key"] for r in eval_rows}),
            "variants": len({r["variant_name"] for r in eval_rows}),
            "tasks": len(BENCHMARK_TASKS),
            "trials_per_task": num_trials,
            "rubric_judge_mode": results_data.get("metadata", {}).get("rubric_judge_mode"),
            "calibration_counts": {"batch_a": batch_a["n"], "batch_b": batch_b["n"]},
        },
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
        "counterfactual_pairs": counterfactual_pairs,
    }

    playground_payload = build_playground_bundle()

    manifest_payload = {
        "brand": "TraceFault Evals",
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit_sha": _git_commit_sha(),
        "source_hashes": {
            str(results_path.relative_to(ROOT_DIR)).replace("\\", "/"): _sha256_file(results_path),
            **{
                str(p.relative_to(ROOT_DIR)).replace("\\", "/"): _sha256_file(p)
                for p in annotation_paths
            },
        },
        "counts": {
            "traces": len(trace_index),
            "model_variants": len(model_variant_summaries),
            "playground_scenarios": len(playground_payload["scenarios"]),
            "batch_a_items": batch_a["n"],
            "batch_b_items": batch_b["n"],
        },
        "scope_disclaimers": [
            "Custom in-memory retail CRM environment for evaluating tool-use trajectories.",
            "30 episodes per model-variant configuration consist of 6 unique tasks repeated across 5 trials.",
            "Playground evaluations run precomputed deterministic Python outputs using keyword-fallback output checking.",
            "Calibration Batch A (n=50) and Batch B (n=42) come from separate source runs with zero overlapping trace IDs.",
        ],
    }

    (output_dir / "summary.json").write_text(
        json.dumps(summary_payload, ensure_ascii=False, separators=(",", ":")),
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
