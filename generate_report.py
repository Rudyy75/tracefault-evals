"""Reproducible results script: outputs model x harness x metric & failure taxonomy tables."""

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

from rich.console import Console
from rich.table import Table

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from src.harness.config import find_latest_run_file
from src.harness.metrics import iter_model_evaluations
from src.harness.taxonomy import FAILURE_CATEGORIES, summarize_failure_taxonomy

_TAXONOMY_SHORT = {
    "model_or_tool_error": "err",
    "unauthorized_mutation": "unauth",
    "policy_violation": "policy",
    "inactive_agent": "noop",
    "unauthorized_side_effects": "side_fx",
    "wrong_target_state": "state",
    "output_communication_failure": "output",
}


def _format_ci(rate: float, ci: Optional[List[float]]) -> str:
    if not ci or len(ci) != 2:
        return f"{rate:.1f}%"
    return f"{rate:.1f}% [{ci[0]:.0f}-{ci[1]:.0f}]"


def _extract_rows_from_data(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    meta = data.get("metadata", {})
    run_mode = meta.get("run_mode", "unknown")
    rows: List[Dict[str, Any]] = []
    for item in iter_model_evaluations(data):
        for g_key, ev in item["evaluations"].items():
            m = dict(ev.get("metrics", {}))
            m.setdefault("model_name", item["model_name"])
            m.setdefault("variant_name", item["variant_name"])
            m.setdefault("grader_label", "Patched" if g_key == "patched" else "Baseline")
            m.setdefault("valid_for_comparison", run_mode == "ollama_live" and m.get("failed_model_calls", 0) == 0)
            if g_key == "patched" and not isinstance(m.get("failure_taxonomy"), dict):
                m["failure_taxonomy"] = summarize_failure_taxonomy(ev.get("task_results", []))
            rows.append(m)
    return rows


def print_comparison_tables(rows: List[Dict[str, Any]], trials: Any, *, console: Optional[Console] = None) -> None:
    """Render Model x Harness x Metric and Failure Taxonomy Rich tables."""
    out = console or Console(highlight=False, width=132)
    table = Table(title="TauGuard Comparison (Model x Harness x Metric)")
    table.add_column("Model", style="bold white", no_wrap=True)
    table.add_column("Variant", style="magenta", no_wrap=True)
    table.add_column("Grader", style="cyan", no_wrap=True)
    table.add_column("Pass (95% CI)", style="bold yellow", justify="right", no_wrap=True)
    table.add_column(f"pass^{trials} (95% CI)", style="bold green", justify="right", no_wrap=True)
    table.add_column("Var", justify="right", no_wrap=True)
    table.add_column("Lat", style="blue", justify="right", no_wrap=True)
    table.add_column("Tok", justify="right", no_wrap=True)
    table.add_column("Cost", justify="right", no_wrap=True)
    table.add_column("Rubric", justify="right", no_wrap=True)
    table.add_column("Live", justify="center", no_wrap=True)

    for m in rows:
        rubric = m.get("rubric_pass_rate_pct")
        grader_short = "Patched" if "Patched" in str(m.get("grader_label", "")) else "Baseline"
        table.add_row(
            str(m["model_name"]),
            str(m["variant_name"]),
            grader_short,
            _format_ci(float(m.get("pass_rate_pct", 0)), m.get("pass_rate_ci_95")),
            _format_ci(float(m.get("pass_k_pct", 0)), m.get("pass_k_ci_95")),
            f"{m.get('mean_variance', 0):.3f}",
            f"{m.get('mean_latency_sec', 0):.2f}s",
            f"{m.get('mean_tokens_per_task', 0):.0f}",
            f"${m.get('total_cost_usd', 0.0):.4f}",
            f"{rubric:.1f}%" if rubric is not None else "-",
            "yes" if m.get("valid_for_comparison") else "no",
        )
    out.print(table)

    tax_rows = [r for r in rows if isinstance(r.get("failure_taxonomy"), dict)]
    if tax_rows:
        tax_table = Table(title="Failure Taxonomy Summary (Patched Grader)")
        tax_table.add_column("Model", style="bold white", no_wrap=True)
        tax_table.add_column("Variant", style="magenta", no_wrap=True)
        for cat in FAILURE_CATEGORIES:
            tax_table.add_column(_TAXONOMY_SHORT[cat], justify="right", no_wrap=True)
        for r in tax_rows:
            tax = r["failure_taxonomy"]
            tax_table.add_row(str(r["model_name"]), str(r["variant_name"]), *(str(tax.get(c, 0)) for c in FAILURE_CATEGORIES))
        out.print(tax_table)
        out.print("[dim]Columns: err=model_or_tool_error, unauth=unauthorized_mutation, policy=policy_violation, noop=inactive_agent, side_fx=unauthorized_side_effects, state=wrong_target_state, output=output_communication_failure[/dim]")


def generate_markdown_report(data: Dict[str, Any]) -> str:
    metadata = data.get("metadata", {})
    run_mode = metadata.get("run_mode", "unknown / legacy artifact")
    trials = metadata.get("num_trials", "?")
    rows = _extract_rows_from_data(data)

    lines = [
        "# TauGuard Evaluation Results",
        "",
        f"> Run mode: {run_mode} · Tasks: {metadata.get('tasks_count', '?')} · "
        f"Trials per task: {trials} · Seed: {metadata.get('task_seed')}",
        "> Custom in-memory CRM benchmark; not the official tau-bench environment.",
        "",
    ]
    if run_mode != "ollama_live":
        lines.append("> Not a live-model result. Only successful `ollama_live` runs count as model evidence.\n")

    lines.extend([
        "## Model x Harness x Metric",
        "",
        f"| Model | Harness | Grader | Pass rate (95% CI) | pass^{trials} (95% CI) | Var (σ) | Latency | Tokens | Cost | Rubric | Failed | Live |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ])
    for m in rows:
        rubric = m.get("rubric_pass_rate_pct")
        lines.append(
            f"| {m['model_name']} | {m['variant_name']} | {m['grader_label']} | "
            f"{_format_ci(float(m.get('pass_rate_pct', 0)), m.get('pass_rate_ci_95'))} | "
            f"{_format_ci(float(m.get('pass_k_pct', 0)), m.get('pass_k_ci_95'))} | "
            f"{m.get('mean_variance', 0):.3f} | "
            f"{m.get('mean_latency_sec', 0):.2f}s | "
            f"{m.get('mean_tokens_per_task', 0):.0f} | "
            f"${m.get('total_cost_usd', 0.0):.4f} | "
            f"{f'{rubric:.1f}%' if rubric is not None else '-'} | "
            f"{m.get('failed_model_calls', 0)} | {'yes' if m.get('valid_for_comparison') else 'no'} |"
        )

    tax_rows = [r for r in rows if isinstance(r.get("failure_taxonomy"), dict)]
    if tax_rows:
        lines.extend([
            "",
            "## Failure Taxonomy (Patched Grader)",
            "",
            "| Model | Harness | " + " | ".join(FAILURE_CATEGORIES) + " |",
            "| --- | --- | " + " | ".join("---:" for _ in FAILURE_CATEGORIES) + " |",
        ])
        for r in tax_rows:
            tax = r["failure_taxonomy"]
            lines.append(f"| {r['model_name']} | {r['variant_name']} | " + " | ".join(str(tax.get(c, 0)) for c in FAILURE_CATEGORIES) + " |")

    lines.extend([
        "",
        "Confidence intervals use 95% Wilson score intervals. Local Ollama inference cost is $0.00.",
        "Response grading uses Gemini only when configured; otherwise exact keyword checks apply.",
    ])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Output model x harness x metric comparison tables from a run JSON")
    parser.add_argument("--input", type=str, default=None, help="Run JSON (defaults to latest results/ollama_live_*.json)")
    parser.add_argument("--output", type=str, default=None, help="Optional Markdown output file path")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite --output if it exists")
    args = parser.parse_args()

    source = Path(args.input) if args.input else find_latest_run_file()
    if not source.is_file():
        raise SystemExit(f"Input file not found: {source}")

    data = json.loads(source.read_text(encoding="utf-8"))
    meta = data.get("metadata", {})
    console = Console(highlight=False, width=132)
    console.print(f"[bold cyan]Artifact:[/bold cyan] {source} (mode={meta.get('run_mode')}, tasks={meta.get('tasks_count')}, k={meta.get('num_trials', '?')}, seed={meta.get('task_seed')})")
    print_comparison_tables(_extract_rows_from_data(data), meta.get("num_trials", "?"), console=console)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        mode = "w" if args.overwrite else "x"
        with open(out_path, mode, encoding="utf-8") as f:
            f.write(generate_markdown_report(data))
        print(f"[SUCCESS] Markdown report written to: {out_path}")


if __name__ == "__main__":
    main()
