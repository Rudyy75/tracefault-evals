"""CLI for failed-trace annotation queues, hand-labeling, and judge-vs-human Cohen's kappa."""

import argparse
from datetime import datetime, timezone
from itertools import zip_longest
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from src.envs.mock_retail import BENCHMARK_TASKS
from src.envs.rubric_judge import RUBRIC_DESCRIPTION, rubric_judge_check
from src.envs.task_generator import generate_crm_benchmark
from src.harness.config import find_latest_run_file, load_local_env
from src.harness.metrics import calculate_cohens_kappa, iter_model_evaluations
from src.harness.taxonomy import classify_failure
from src.harness.telemetry import LangfuseTelemetry

console = Console(highlight=False)


def _task_lookup(metadata: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    count = int(metadata.get("tasks_count", 6))
    seed = metadata.get("task_seed")
    if count == 6 or seed is None:
        tasks = BENCHMARK_TASKS
    else:
        tasks, _ = generate_crm_benchmark(num_tasks=count, seed=int(seed))
    return {t["id"]: t for t in tasks}


def export_failed_traces(
    input_path: Path,
    output_path: Path,
    *,
    limit: int = 50,
    queue_name: str = "tauguard-failed-traces",
    push_langfuse: bool = True,
    prefer_scored: bool = True,
) -> Dict[str, Any]:
    data = json.loads(input_path.read_text(encoding="utf-8"))
    metadata = data.get("metadata", {})
    tasks_by_id = _task_lookup(metadata)
    telemetry = LangfuseTelemetry(enabled=None if push_langfuse else False, queue_name=queue_name)

    grouped: Dict[tuple[str, str], List[tuple[Dict[str, Any], Dict[str, Any], str]]] = {}
    seen_traces = set()
    for eval_row in iter_model_evaluations(data):
        patched = eval_row["evaluations"].get("patched")
        source_block = patched or next(iter(eval_row["evaluations"].values()), {})
        bucket_key = (eval_row["model_key"], eval_row["variant_name"])
        for task_item in source_block.get("task_results", []):
            for trial in task_item.get("trials", []):
                patched_res = trial.get("grader_results", {}).get("patched", trial)
                if patched_res.get("passed"):
                    continue
                trace_id = trial.get("trace_id") or f"{eval_row['model_key']}_{eval_row['variant_name']}_{trial['task_id']}_{trial.get('trial_index', 0)}"
                if trace_id in seen_traces:
                    continue
                seen_traces.add(trace_id)
                grouped.setdefault(bucket_key, []).append((eval_row, trial, trace_id))

    if prefer_scored:
        for bucket in grouped.values():
            bucket.sort(key=lambda row: 0 if (row[1].get("rubric_judge") or {}).get("score") is not None else 1)

    interleaved = [
        row
        for slot in zip_longest(*grouped.values())
        for row in slot
        if row is not None
    ]

    items: List[Dict[str, Any]] = []
    for eval_row, trial, trace_id in interleaved[:limit]:
        queue_item_id = telemetry.enqueue_failed_trace(trace_id) if telemetry.enabled else trial.get("annotation_queue_item_id")
        task_obj = tasks_by_id.get(trial["task_id"], {"id": trial["task_id"], "category": trial.get("category")})
        items.append({
            "trace_id": trace_id,
            "annotation_queue_item_id": queue_item_id,
            "model_key": eval_row["model_key"],
            "model_name": eval_row["model_name"],
            "variant_name": eval_row["variant_name"],
            "task_id": trial["task_id"],
            "trial_index": trial.get("trial_index", 0),
            "category": trial.get("category"),
            "task_description": task_obj.get("description", ""),
            "expected_action": task_obj.get("expected_action"),
            "failure_category": trial.get("failure_category") or classify_failure(trial),
            "action_history": trial.get("action_history", []),
            "policy_violations": trial.get("policy_violations", []),
            "auth_violations": trial.get("auth_violations", []),
            "transcript": trial.get("transcript", []),
            "final_response": trial.get("final_response", ""),
            "rubric_judge": trial.get("rubric_judge"),
            "human_label": None,
            "human_note": "",
        })

    telemetry.flush()
    batch = {
        "source_run": str(input_path),
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "rubric": RUBRIC_DESCRIPTION,
        "queue_name": queue_name,
        "langfuse_status": telemetry.status_reason,
        "items": items,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(batch, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    console.print(f"[green]Exported {len(items)} failed trace(s) to {output_path}[/green]")
    return batch


def label_batch(file_path: Path, *, push_langfuse: bool = False) -> None:
    batch = json.loads(file_path.read_text(encoding="utf-8"))
    telemetry = LangfuseTelemetry(enabled=None if push_langfuse else False, queue_name=batch.get("queue_name", "tauguard-failed-traces"))
    items = batch.get("items", [])
    unlabeled = [it for it in items if it.get("human_label") is None]
    console.print(Panel(RUBRIC_DESCRIPTION, title=f"Rubric ({len(unlabeled)} unlabeled of {len(items)})", border_style="cyan"))

    for idx, item in enumerate(items, 1):
        if item.get("human_label") is not None:
            continue
        console.print(f"\n[bold][{idx}/{len(items)}][/bold] trace={item['trace_id']} | {item['model_name']} ({item['variant_name']}) | {item['task_id']} | failure={item['failure_category']}")
        console.print(f"  Tools: {item.get('action_history')}")
        console.print(f"  Violations: {item.get('policy_violations')}")
        console.print(f"  Final reply: {item.get('final_response')}")

        while True:
            ans = input("  Label [1=appropriate/justified, 0=inappropriate, s=skip, q=quit]: ").strip().lower()
            if ans in ("1", "0", "s", "q"):
                break
        if ans == "q":
            break
        if ans == "s":
            continue
        label = int(ans)
        note = input("  Note (optional): ").strip()
        item["human_label"] = label
        item["human_note"] = note
        if telemetry.enabled:
            telemetry.push_scores(
                item["trace_id"],
                {
                    "human_rubric_appropriate": {
                        "value": float(label),
                        "data_type": "BOOLEAN",
                        "comment": note or "human annotation",
                    }
                },
            )
        file_path.write_text(json.dumps(batch, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    telemetry.flush()
    console.print(f"[green]Saved annotations to {file_path}[/green]")


def evaluate_agreement(
    file_path: Path,
    *,
    judge_backend: Optional[str] = None,
    judge_model: Optional[str] = None,
    run_missing_judge: bool = False,
) -> Dict[str, Any]:
    batch = json.loads(file_path.read_text(encoding="utf-8"))
    items = batch.get("items", [])

    if run_missing_judge:
        for item in items:
            if item.get("human_label") is None:
                continue
            existing = item.get("rubric_judge") or {}
            if existing.get("score") is not None:
                continue
            task_obj = {
                "id": item["task_id"],
                "category": item.get("category", ""),
                "description": item.get("task_description", ""),
                "expected_action": item.get("expected_action"),
            }
            score, diag = rubric_judge_check(
                task=task_obj,
                conversation_history=item.get("transcript", []),
                final_response=item.get("final_response", ""),
                action_history=item.get("action_history", []),
                policy_violations=item.get("policy_violations", []),
                auth_violations=item.get("auth_violations", []),
                backend=judge_backend,
                model=judge_model,
            )
            item["rubric_judge"] = {"score": score, **diag}
        file_path.write_text(json.dumps(batch, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    human_labels: List[int] = []
    judge_labels: List[int] = []
    for item in items:
        h = item.get("human_label")
        j = (item.get("rubric_judge") or {}).get("score")
        if h in (0, 1) and j is not None:
            human_labels.append(int(h))
            judge_labels.append(int(round(float(j))))

    stats = calculate_cohens_kappa(human_labels, judge_labels)
    batch["agreement_report"] = stats
    file_path.write_text(json.dumps(batch, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    table = Table(title="Rubric Judge vs Hand Labels")
    table.add_column("Metric", style="bold")
    table.add_column("Value", justify="right")
    table.add_row("Paired samples (n)", str(stats["n"]))
    table.add_row("Observed agreement", f"{stats['agreement'] * 100:.2f}%")
    table.add_row("Expected (chance)", f"{stats['expected_agreement'] * 100:.2f}%")
    table.add_row("Cohen's kappa", f"{stats['cohens_kappa']:.4f}")
    cm = stats["confusion_matrix"]
    table.add_row("TP / FP / TN / FN", f"{cm['tp']} / {cm['fp']} / {cm['tn']} / {cm['fn']}")
    console.print(table)
    return stats


def main() -> None:
    load_local_env()
    parser = argparse.ArgumentParser(description="Manage failed-trace annotation queues and judge agreement")
    sub = parser.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export", help="Export failed traces from a run JSON and enqueue in Langfuse")
    p_exp.add_argument("--input", type=str, default=None, help="Run JSON (defaults to latest run)")
    p_exp.add_argument("--output", type=str, default="results/annotation_batch.json")
    p_exp.add_argument("--limit", type=int, default=50)
    p_exp.add_argument("--queue-name", type=str, default="tauguard-failed-traces")
    p_exp.add_argument("--no-langfuse", action="store_true")

    p_lbl = sub.add_parser("label", help="Interactively hand-label exported failed traces")
    p_lbl.add_argument("--file", type=str, default="results/annotation_batch.json")
    p_lbl.add_argument("--push-langfuse", action="store_true")

    p_eval = sub.add_parser("evaluate", help="Compute agreement and Cohen's kappa vs rubric judge")
    p_eval.add_argument("--file", type=str, default="results/annotation_batch.json")
    p_eval.add_argument("--run-judge", action="store_true", help="Score labeled items missing rubric_judge")
    p_eval.add_argument("--judge-backend", choices=["gemini", "ollama"], default=None)
    p_eval.add_argument("--judge-model", type=str, default=None)

    args = parser.parse_args()
    if args.command == "export":
        src = Path(args.input) if args.input else find_latest_run_file()
        export_failed_traces(
            src,
            Path(args.output),
            limit=args.limit,
            queue_name=args.queue_name,
            push_langfuse=not args.no_langfuse,
        )
    elif args.command == "label":
        label_batch(Path(args.file), push_langfuse=args.push_langfuse)
    elif args.command == "evaluate":
        evaluate_agreement(
            Path(args.file),
            judge_backend=args.judge_backend,
            judge_model=args.judge_model,
            run_missing_judge=args.run_judge,
        )


if __name__ == "__main__":
    main()
