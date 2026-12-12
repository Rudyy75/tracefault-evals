"""TauGuard CLI evaluation harness with model x harness sweeps and Langfuse tracing."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict, List

from rich.console import Console

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from generate_report import print_comparison_tables
from src.agents.tool_agent import OpenAIToolAgent
from src.envs.grader import TauBenchGrader
from src.envs.mock_retail import BENCHMARK_TASKS
from src.envs.patched_grader import PatchedTauBenchGrader
from src.envs.task_generator import generate_crm_benchmark
from src.harness.config import (
    VALID_PROMPT_STYLES,
    VALID_TOOL_FORMATS,
    load_local_env,
    load_yaml_config,
    resolve_harness_variants,
)
from src.harness.metrics import aggregate_model_metrics
from src.harness.runner import run_benchmark_suite
from src.harness.telemetry import LangfuseTelemetry

console = Console(highlight=False, width=132)


def main() -> None:
    load_local_env()

    parser = argparse.ArgumentParser(description="Agentic CRM Benchmark Evaluation Harness")
    parser.add_argument("--trials", type=int, default=5, help="Trials per task (default: 5)")
    parser.add_argument(
        "--models",
        nargs="+",
        default=["qwen3-8b", "llama-3.1-8b", "mistral-7b"],
        help="Local Ollama model keys from configs/models.yaml",
    )
    parser.add_argument("--output", type=str, default=None, help="New JSON output path")
    parser.add_argument("--mock", action="store_true", help="Force deterministic offline simulation")
    parser.add_argument("--config", type=str, default="configs/models.yaml", help="Models YAML config")
    parser.add_argument("--harnesses-config", type=str, default="configs/harnesses.yaml", help="Harnesses YAML config")
    parser.add_argument(
        "--variants",
        nargs="+",
        default=None,
        help="Preset variant keys from configs/harnesses.yaml (default: all configured or CLI flags)",
    )
    parser.add_argument("--prompt-style", choices=VALID_PROMPT_STYLES, default=None, help="Override prompt style")
    parser.add_argument("--tool-format", choices=VALID_TOOL_FORMATS, default=None, help="Override tool-call format")
    parser.add_argument("--max-retries", type=int, default=None, help="Override format-error retries per LLM step")
    parser.add_argument("--grader", choices=["baseline", "patched", "both"], default="both")
    parser.add_argument("--tasks-count", type=int, choices=[6, 10, 30], default=10)
    parser.add_argument("--seed", type=int, default=42, help="Seed for generated 10/30 task suites")
    parser.add_argument("--no-langfuse", action="store_true", help="Disable Langfuse tracing even if keys exist")
    parser.add_argument("--require-langfuse", action="store_true", help="Fail immediately if Langfuse is not configured")
    parser.add_argument("--annotation-queue", type=str, default="tauguard-failed-traces")
    parser.add_argument("--no-enqueue-failures", action="store_true", help="Do not send failed traces to annotation queue")
    parser.add_argument("--rubric-judge", choices=["none", "auto", "gemini", "ollama"], default="none")
    parser.add_argument("--judge-model", type=str, default=None, help="Judge model ID (e.g. qwen3:8b or Gemini model)")
    parser.add_argument("--resume", type=str, default=None, help="Resume from an existing checkpoint JSON path")
    args = parser.parse_args()

    if args.trials < 1:
        parser.error("--trials must be >= 1")

    cfg = load_yaml_config(args.config)
    models_cfg = cfg.get("models", {})
    unknown_models = [key for key in args.models if key not in models_cfg]
    if unknown_models:
        parser.error(f"Unknown model key(s) in {args.config}: {', '.join(unknown_models)}")
    non_local = [key for key in args.models if models_cfg[key].get("provider") != "local"]
    if non_local:
        parser.error(f"Only configured local Ollama models are supported: {', '.join(non_local)}")

    if args.variants is None and args.prompt_style is None and args.tool_format is None and args.max_retries is None:
        all_presets = list(load_yaml_config(args.harnesses_config).get("variants", {}).keys())
        variant_names = all_presets or None
    else:
        variant_names = args.variants

    variants = resolve_harness_variants(
        config_path=args.harnesses_config,
        variant_names=variant_names,
        prompt_style=args.prompt_style,
        tool_format=args.tool_format,
        max_retries=args.max_retries,
    )

    if args.tasks_count == 6:
        tasks = BENCHMARK_TASKS
        initial_db = None
        effective_seed = None
    else:
        effective_seed = args.seed
        tasks, initial_db = generate_crm_benchmark(num_tasks=args.tasks_count, seed=effective_seed)

    graders_to_run = []
    if args.grader in ("baseline", "both"):
        graders_to_run.append(("Target-State Baseline", TauBenchGrader, "tau_bench"))
    if args.grader in ("patched", "both"):
        graders_to_run.append(("Patched (Safe)", PatchedTauBenchGrader, "patched"))
    graders_for_run = [g_cls for _, g_cls, _ in graders_to_run]

    telemetry = LangfuseTelemetry(
        enabled=False if args.no_langfuse else None,
        require=args.require_langfuse,
        queue_name=args.annotation_queue,
    )

    rubric_enabled = args.rubric_judge != "none" or bool(args.judge_model)
    rubric_backend = None if args.rubric_judge in ("none", "auto") else args.rubric_judge

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_mode = "deterministic_mock" if args.mock else "ollama_live"
    output_path = args.resume or args.output or f"results/{run_mode}_{timestamp}.json"
    if not args.resume and os.path.exists(output_path):
        raise FileExistsError(f"Refusing to overwrite existing results: {output_path}")
    Path(os.path.dirname(output_path) or ".").mkdir(parents=True, exist_ok=True)
    checkpoint_path = f"{output_path}.partial.json"

    console.print("[bold cyan]====================================================================[/bold cyan]")
    console.print("[bold green]   TauGuard Benchmark Harness (Models x Harnesses + Langfuse)[/bold green]")
    console.print("[bold cyan]====================================================================[/bold cyan]")
    console.print(f"[*] Trials per task: [bold]{args.trials}[/bold] | Tasks: [bold]{len(tasks)}[/bold] | Seed: [bold]{effective_seed}[/bold]")
    console.print(f"[*] Models:          [bold]{', '.join(args.models)}[/bold]")
    console.print(f"[*] Variants:        [bold]{', '.join(v.name for v in variants)}[/bold]")
    console.print(f"[*] Run mode:        [bold]{run_mode}[/bold] | Langfuse: [bold]{telemetry.status_reason}[/bold]\n")

    summary_rows: List[Dict[str, Any]] = []
    resume_source = Path(checkpoint_path) if args.resume and os.path.exists(checkpoint_path) else (Path(output_path) if args.resume and os.path.exists(output_path) else None)
    if resume_source is not None:
        full_record = json.loads(resume_source.read_text(encoding="utf-8"))
        console.print(f"[cyan][*] Resuming from checkpoint: {resume_source}[/cyan]\n")
    else:
        full_record = {
            "metadata": {
                "run_id": f"{run_mode}_{timestamp}",
                "num_trials": args.trials,
                "tasks_count": len(tasks),
                "run_mode": run_mode,
                "grader_mode": args.grader,
                "created_at_utc": timestamp,
                "customer_simulator": "deterministic rule-based simulator",
                "fallback_enabled": bool(args.mock),
                "task_seed": effective_seed,
                "variants": [v.to_dict() for v in variants],
                "langfuse_enabled": telemetry.enabled,
                "langfuse_host": telemetry.host if telemetry.enabled else None,
                "langfuse_status": telemetry.status_reason,
                "annotation_queue": args.annotation_queue if (telemetry.enabled and not args.no_enqueue_failures) else None,
                "rubric_judge_mode": args.rubric_judge,
                "rubric_judge_model": args.judge_model,
            },
            "models": {},
        }

    for m_key in args.models:
        m_info = models_cfg[m_key]
        cost_cfg = {
            "cost_per_m_input": float(m_info.get("cost_per_million_input", 0.0)),
            "cost_per_m_output": float(m_info.get("cost_per_million_output", 0.0)),
        }
        full_record["models"].setdefault(m_key, {"info": m_info, "variants": {}})

        agent = OpenAIToolAgent(
            name=m_info.get("name", m_key),
            model_id=m_info.get("model_id", m_key),
            temperature=float(m_info.get("temperature", 0.0)),
            mock_fallback=args.mock,
        )

        for variant in variants:
            existing_variants = full_record["models"][m_key]["variants"]
            if variant.name in existing_variants and existing_variants[variant.name].get("evaluations"):
                console.print(f"[dim][skip] {m_info.get('name', m_key)} | variant={variant.name} (already in checkpoint)[/dim]")
                for _, _, g_key in graders_to_run:
                    if g_key in existing_variants[variant.name]["evaluations"]:
                        summary_rows.append(existing_variants[variant.name]["evaluations"][g_key]["metrics"])
                continue

            console.print(f"[bold yellow]>>> {m_info.get('name', m_key)} | variant={variant.name}[/bold yellow]")
            sys.stdout.flush()
            shared_task_results = run_benchmark_suite(
                agent=agent,
                tasks=tasks,
                num_trials=args.trials,
                verbose=True,
                grader_cls=graders_for_run,
                initial_db=initial_db,
                variant=variant,
                telemetry=telemetry,
                seed=effective_seed,
                model_key=m_key,
                cost_config=cost_cfg,
                run_id=full_record["metadata"]["run_id"],
                rubric_judge_enabled=rubric_enabled,
                rubric_judge_backend=rubric_backend,
                rubric_judge_model=args.judge_model,
                enqueue_failures=not args.no_enqueue_failures,
            )

            variant_evals: Dict[str, Any] = {}
            for g_label, _, g_key in graders_to_run:
                metrics = aggregate_model_metrics(
                    shared_task_results,
                    k_trials=args.trials,
                    cost_config=cost_cfg,
                    grader_key=g_key,
                )
                metrics["model_name"] = m_info.get("name", m_key)
                metrics["variant_name"] = variant.name
                metrics["grader_label"] = g_label
                metrics["valid_for_comparison"] = (not args.mock and metrics["failed_model_calls"] == 0)
                variant_evals[g_key] = {"metrics": metrics, "task_results": shared_task_results}
                summary_rows.append(metrics)

            full_record["models"][m_key]["variants"][variant.name] = {
                "variant": variant.to_dict(),
                "evaluations": variant_evals,
            }
            telemetry.flush()
            Path(checkpoint_path).write_text(json.dumps(full_record, indent=2), encoding="utf-8")

    telemetry.flush()
    if telemetry.errors:
        full_record["metadata"]["telemetry_errors"] = telemetry.errors
        console.print(f"[bold red][!] Langfuse reported {len(telemetry.errors)} error(s):[/bold red] {telemetry.errors[0]}")

    with open(output_path, "w" if args.resume else "x", encoding="utf-8") as f:
        json.dump(full_record, f, indent=2)
    if os.path.exists(checkpoint_path):
        os.remove(checkpoint_path)

    console.print(f"\n[bold green][SUCCESS] Saved run artifact to: {output_path}[/bold green]\n")
    print_comparison_tables(summary_rows, args.trials, console=console)


if __name__ == "__main__":
    main()
