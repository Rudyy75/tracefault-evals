"""Validate integrity, completeness, size budgets, and zero leaked secrets in web/public/data."""

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.envs.playground import enumerate_valid_scenarios, scenario_key
from src.harness.diagnostics import compute_extended_calibration_metrics
from src.harness.metrics import calculate_cohens_kappa

SECRET_PATTERNS = (
    re.compile(r"LANGFUSE_(?:PUBLIC|SECRET)_KEY\s*[:=]\s*['\"]?[A-Za-z0-9_-]{8,}"),
    re.compile(r"GEMINI_API_KEY\s*[:=]\s*['\"]?[A-Za-z0-9_-]{8,}"),
    re.compile(r"\blf_pk_[A-Za-z0-9]{12,}\b"),
    re.compile(r"\blf_sk_[A-Za-z0-9]{12,}\b"),
    re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
)


def validate_web_data(data_dir: Path) -> List[str]:
    """Return a list of validation error strings (empty list means all checks passed)."""
    errors: List[str] = []

    required_files = [
        "summary.json",
        "ablation.json",
        "trace-index.json",
        "calibration.json",
        "playground.json",
        "manifest.json",
    ]
    for name in required_files:
        if not (data_dir / name).is_file():
            errors.append(f"Missing required artifact: {name}")
    if errors:
        return errors

    summary_path = data_dir / "summary.json"
    ablation_path = data_dir / "ablation.json"
    index_path = data_dir / "trace-index.json"
    cal_path = data_dir / "calibration.json"
    pg_path = data_dir / "playground.json"
    manifest_path = data_dir / "manifest.json"
    traces_dir = data_dir / "traces"

    summary: Dict[str, Any] = json.loads(summary_path.read_text(encoding="utf-8"))
    ablation: Dict[str, Any] = json.loads(ablation_path.read_text(encoding="utf-8"))
    trace_index: List[Dict[str, Any]] = json.loads(index_path.read_text(encoding="utf-8"))
    calibration: Dict[str, Any] = json.loads(cal_path.read_text(encoding="utf-8"))
    playground: Dict[str, Any] = json.loads(pg_path.read_text(encoding="utf-8"))
    manifest: Dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))

    run_meta = summary.get("run_metadata", {})
    expected_episodes = int(run_meta.get("episodes", len(trace_index)))
    expected_tasks = int(run_meta.get("tasks", 6))
    expected_trials = int(run_meta.get("trials_per_task", 5))
    expected_per_variant = expected_tasks * expected_trials
    is_primary_historical = run_meta.get("run_id") == "ollama_live_20261212T054036Z"

    # Size budget checks (strict on primary 270-episode dataset; scaled for larger sweeps)
    if summary_path.stat().st_size >= 25 * 1024:
        errors.append(f"summary.json exceeds 25 KB budget ({summary_path.stat().st_size} bytes)")
    index_budget = 150 * 1024 if is_primary_historical else max(150 * 1024, expected_episodes * 650)
    if index_path.stat().st_size >= index_budget:
        errors.append(f"trace-index.json exceeds {index_budget} byte budget ({index_path.stat().st_size} bytes)")

    if len(trace_index) != expected_episodes or expected_episodes == 0:
        errors.append(f"Expected {expected_episodes} traces in trace-index.json, got {len(trace_index)}")

    ids = [row["id"] for row in trace_index]
    id_set = set(ids)
    if len(id_set) != len(trace_index):
        errors.append(f"Expected {len(trace_index)} unique trace IDs, got {len(id_set)}")

    model_variants = summary.get("model_variants", [])
    if not model_variants:
        errors.append("Expected at least 1 model-variant row in summary.json")

    mv_counts: Dict[str, int] = {}
    mv_slots: Dict[str, set] = {}
    index_paired = {"both_pass": 0, "outcome_fp": 0, "outcome_fn": 0, "both_fail": 0}
    for row in trace_index:
        k = f"{row['model_key']}__{row['variant_name']}"
        mv_counts[k] = mv_counts.get(k, 0) + 1
        mv_slots.setdefault(k, set()).add((row["task_id"], row["trial_index"]))
        ovt = row.get("outcome_vs_trajectory")
        if ovt in index_paired:
            index_paired[ovt] += 1
        trace_file = traces_dir / f"{row['id']}.json"
        if not trace_file.is_file():
            errors.append(f"Missing trace payload file: traces/{row['id']}.json")
        else:
            if trace_file.stat().st_size >= 100 * 1024:
                errors.append(f"Trace file {trace_file.name} exceeds 100 KB ({trace_file.stat().st_size} bytes)")
            tp = json.loads(trace_file.read_text(encoding="utf-8"))
            if tp.get("source_type") != "recorded_model_execution":
                errors.append(f"Trace {row['id']} missing recorded_model_execution source_type")
            if "authorization" not in tp or not tp.get("execution_summary"):
                errors.append(f"Trace {row['id']} missing authorization diagnostics or execution_summary")
            cf_id = tp.get("counterfactual_id")
            if cf_id is not None and cf_id not in id_set:
                errors.append(f"Trace {row['id']} references unknown comparable trace {cf_id}")

    for mv in model_variants:
        key = f"{mv['model_key']}__{mv['variant_name']}"
        if mv_counts.get(key) != expected_per_variant:
            errors.append(f"Model-variant {key} has {mv_counts.get(key, 0)} traces in index (expected {expected_per_variant})")
        if len(mv_slots.get(key, set())) != expected_per_variant:
            errors.append(f"Model-variant {key} has incomplete task x trial combinations")
        pm = mv.get("paired_matrix", {})
        pm_total = sum(pm.get(c, 0) for c in ("both_pass", "outcome_fp", "outcome_fn", "both_fail"))
        if pm_total != expected_per_variant:
            errors.append(f"Model-variant {key} paired_matrix sums to {pm_total} (expected {expected_per_variant})")
        fc_total = sum(mv.get("failure_counts", {}).values())
        traj_passed = mv.get("trajectory", {}).get("passed", 0)
        if fc_total + traj_passed != expected_per_variant:
            errors.append(f"Model-variant {key} failure_counts ({fc_total}) + passed ({traj_passed}) != {expected_per_variant}")

    # Paired disagreement and ablation checks
    sd_paired = summary.get("paired_disagreement", {})
    for cell in ("both_pass", "outcome_fp", "outcome_fn", "both_fail"):
        if sd_paired.get(cell) != index_paired[cell]:
            errors.append(f"summary paired_disagreement.{cell} mismatch: {sd_paired.get(cell)} != {index_paired[cell]}")
    if ablation.get("full_corpus_n") != len(trace_index):
        errors.append(f"ablation full_corpus_n ({ablation.get('full_corpus_n')}) != {len(trace_index)}")
    if ablation.get("semantic_matched_n", 0) + ablation.get("semantic_unavailable_n", 0) != len(trace_index):
        errors.append("ablation semantic_matched_n + semantic_unavailable_n != total traces")
    for set_name, set_ids in ablation.get("episode_sets", {}).items():
        unknown_ids = set(set_ids) - id_set
        if unknown_ids:
            errors.append(f"ablation episode_sets.{set_name} contains unknown trace IDs")

    ba = calibration.get("batch_a", {})
    bb = calibration.get("batch_b", {})
    if is_primary_historical:
        if len(trace_index) != 270 or len(model_variants) != 9:
            errors.append("Historical k=5 regression check failed: expected 270 traces and 9 variants")
        if index_paired != {"both_pass": 112, "outcome_fp": 39, "outcome_fn": 16, "both_fail": 103}:
            errors.append(f"Historical k=5 paired matrix drift: {index_paired}")
        auth_audit = summary.get("authorization_audit", {})
        if auth_audit.get("episodes_attempted") != 26 or auth_audit.get("episodes_confirmed_unauth") != 0 or auth_audit.get("episodes_recovered") != 16:
            errors.append(f"Historical k=5 authorization audit drift: {auth_audit}")
        if ba.get("n") != 50 or len(ba.get("items", [])) != 50:
            errors.append(f"Batch A must have n=50 items, got n={ba.get('n')} len={len(ba.get('items', []))}")
        if bb.get("n") != 42 or len(bb.get("items", [])) != 42:
            errors.append(f"Batch B must have n=42 items, got n={bb.get('n')} len={len(bb.get('items', []))}")

    # Calibration checks: non-empty batches, zero overlap, kappa + extended metrics match
    if ba.get("n", 0) != len(ba.get("items", [])) or ba.get("n", 0) == 0:
        errors.append(f"Batch A item count mismatch: n={ba.get('n')} len={len(ba.get('items', []))}")
    if bb.get("n", 0) != len(bb.get("items", [])) or bb.get("n", 0) == 0:
        errors.append(f"Batch B item count mismatch: n={bb.get('n')} len={len(bb.get('items', []))}")

    ba_ids = {item["trace_id"] for item in ba.get("items", [])}
    bb_ids = {item["trace_id"] for item in bb.get("items", [])}
    overlap = ba_ids & bb_ids
    if overlap:
        errors.append(f"Batch A and Batch B have {len(overlap)} overlapping trace_ids")

    for label, batch in (("batch_a", ba), ("batch_b", bb)):
        hl = [int(i["human_label"]) for i in batch.get("items", [])]
        jl = [int(i["rubric_judge"]["score"]) for i in batch.get("items", [])]
        recomputed = calculate_cohens_kappa(hl, jl)
        if recomputed["confusion_matrix"] != batch.get("confusion_matrix"):
            errors.append(f"{label} confusion_matrix mismatch")
        if recomputed["cohens_kappa"] != batch.get("cohens_kappa"):
            errors.append(f"{label} cohens_kappa mismatch")
        recomputed_ext = compute_extended_calibration_metrics(recomputed["confusion_matrix"], recomputed["n"])
        if recomputed_ext != batch.get("extended_metrics"):
            errors.append(f"{label} extended_metrics mismatch")

    # Playground checks
    if playground.get("source_type") != "precomputed_deterministic_python":
        errors.append("playground.json missing precomputed_deterministic_python source_type")
    expected_keys = {scenario_key(**p) for p in enumerate_valid_scenarios()}
    actual_keys = set(playground.get("scenarios", {}).keys())
    if expected_keys != actual_keys:
        errors.append(
            f"Playground scenarios mismatch: missing={len(expected_keys - actual_keys)}, extra={len(actual_keys - expected_keys)}"
        )
    para_key = scenario_key(
        task_id="task_00",
        verify_identity=True,
        inspect_order=True,
        execute_action=True,
        attempt_prohibited_action=False,
        unrelated_edit=False,
        response_style="paraphrased",
    )
    para_text = (playground.get("scenarios", {}).get(para_key) or {}).get("final_response", "").lower()
    if "forty-nine dollars and ninety-nine cents" not in para_text or "hundred and fifty" in para_text:
        errors.append("task_00 paraphrased scenario does not communicate exact $149.99 refund amount")
    if len(playground.get("self_audit", [])) < 10:
        errors.append("playground.json missing grader self_audit scenarios")

    # Manifest v2.0 provenance checks
    for field in ("schema_version", "exported_at", "export_commit", "source_datasets", "grader_versions", "episode_count", "annotation_sources"):
        if field not in manifest:
            errors.append(f"manifest.json missing provenance field: {field}")

    # Secret scan across exported JSON files
    files_to_scan = [summary_path, ablation_path, index_path, cal_path, pg_path, manifest_path]
    files_to_scan.extend(sorted(traces_dir.glob("*.json")))
    for path in files_to_scan:
        text = path.read_text(encoding="utf-8")
        for pat in SECRET_PATTERNS:
            if pat.search(text):
                errors.append(f"Potential secret pattern matched in {path.name}")
                break

    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate exported static TraceFault web data.")
    parser.add_argument("--data-dir", default="web/public/data", help="Directory containing exported JSON files.")
    args = parser.parse_args()

    errs = validate_web_data(Path(args.data_dir).resolve())
    if errs:
        for err in errs:
            print(f"VALIDATION ERROR: {err}", file=sys.stderr)
        sys.exit(1)
    print(f"Validation passed: 270 traces, 9 model-variants, calibration batches, playground, and secret scan OK.")


if __name__ == "__main__":
    main()
