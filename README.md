# TraceFault Evals

## Live Demo

- **Live workbench:** [https://rudyy75.github.io/tracefault-evals/](https://rudyy75.github.io/tracefault-evals/)
- **Interactive Playground:** [https://rudyy75.github.io/tracefault-evals/#/playground](https://rudyy75.github.io/tracefault-evals/#/playground)
- **Recorded Qwen3 8B Authorization-Recovery Trace:** [https://rudyy75.github.io/tracefault-evals/#/traces/qwen3-8b__baseline-native__task_00__t0](https://rudyy75.github.io/tracefault-evals/#/traces/qwen3-8b__baseline-native__task_00__t0)
- **Harness Lab & Ablations:** [https://rudyy75.github.io/tracefault-evals/#/harness-lab](https://rudyy75.github.io/tracefault-evals/#/harness-lab)
- **Judge Calibration:** [https://rudyy75.github.io/tracefault-evals/#/calibration](https://rudyy75.github.io/tracefault-evals/#/calibration)
- **Methodology & Reproducibility:** [https://rudyy75.github.io/tracefault-evals/#/methodology](https://rudyy75.github.io/tracefault-evals/#/methodology)

---

## Overview

TraceFault is a stateful evaluation framework for tool-calling AI agents. It compares outcome-based grading with trajectory-aware evaluation to identify unauthorized action attempts, unsupported responses and unintended database changes.

It pairs a custom in-memory retail CRM sandbox (`src/envs/mock_retail.py`), a deterministic rule-based customer simulator (`src/agents/mock_user.py`), two independent graders (`OutcomeGrader` and `TrajectoryGrader`), optional Langfuse observability, and a static React + TypeScript workbench (`web/`) backed by offline Python-verified JSON exports.

> **Scope note:** This is an independent custom retail CRM benchmark (`6` unique tasks repeated across `5` trials per model-variant run), not Sierra's official τ-bench implementation. Small-suite local results should not be read as a general capability ranking of models.

---

## Key Findings

Across `270` recorded live Ollama episodes (`3` models × `3` harness configurations × `6` tasks × `5` trials in [`results/ollama_live_final_k5.json`](results/ollama_live_final_k5.json)):

- **Grader disagreement rate:** `OutcomeGrader` and `TrajectoryGrader` disagreed on **`55 / 270` (`20.37%`)** episodes (`112` both pass, `39` outcome-only passes, `16` trajectory-only passes, `103` both fail). Among `151` outcome passes, `39` (`25.83%`) were rejected by trajectory rules.
- **Blocked unauthorized attempts and recovery:** Agents attempted mutating calls prior to `lookup_user` identity verification in `26` episodes (`26` events). The CRM environment blocked all `26` attempts (`0` confirmed unverified DB mutations). Qwen3 8B subsequently verified the customer and recovered in `16` episodes (which Outcome passed and strict Trajectory rejected under zero-tolerance), while Mistral 7B `strict-json-retry` looped into turn-limit errors in `10` episodes without recovering.
- **Semantic rescue vs. keyword matching:** `16` trajectory-only passes (`8` Qwen3 8B and `8` Llama 3.1 8B) were valid policy refusals rejected by `OutcomeGrader` keyword checks and accepted by Gemini semantic output verification.
- **Harness sensitivity:** Switching from `baseline-native` to `strict-json-retry` changed prompt, tool format, and retry budget together, raising `TrajectoryGrader` pass rates on **Llama 3.1 8B** (`40.0% → 73.3%`, `pass⁵: 16.7% → 50.0%`) and **Qwen3 8B** (`66.7% → 96.7%`, `pass⁵: 66.7% → 83.3%`), while **Mistral 7B** hit turn-limit errors (`Tool call limit exceeded for one conversation turn`) in `20 / 30` `strict-json-retry` episodes.

---

## Interactive Examples

- **0–10s (Homepage):** Inspect the recorded `qwen3-8b__baseline-native__task_00__t0` execution where Qwen3 inspects `ord_001`, attempts `cancel_order` without verification, is blocked (`UNAUTHORIZED`), verifies via `lookup_user`, and retries `cancel_order` to completion.
- **10–30s (Playground):** Toggle identity verification, target-order inspection, prohibited actions, unrelated DB corruption, or response styles (including faithful financial paraphrasing for `$149.99`) across `352` precomputed deterministic Python scenarios.
- **30–60s (Trace Explorer & Harness Lab):** Jump directly to policy violations, authorization rejections, and verification events inside any of the `270` traces, or inspect controlled `G1`–`G4` grader ablations.

---

## System Architecture

```mermaid
flowchart LR
  subgraph Runtime["Offline Benchmark & Audit Engine (Python)"]
    CFG["configs/models.yaml + harnesses.yaml"] --> RUN["harness.py / src/harness/runner.py"]
    ENV["MockRetailEnvironment (CRM DB + Auth/Policy Guards)"] <--> RUN
    AGENT["OpenAIToolAgent (Local Ollama) + UserSimulator"] <--> RUN
    RUN --> GR["OutcomeGrader & TrajectoryGrader"]
    RUN --> LF["LangfuseTelemetry (Optional)"]
    GR --> RAW["results/ollama_live_final_k5.json"]
  end

  subgraph Export["Static Data Pipeline (Python)"]
    RAW --> EXP["scripts/export_web_data.py"]
    ANN["results/annotation_batch_*.json"] --> EXP
    PG["src/envs/playground.py (352 scenarios + 12 self-audits)"] --> EXP
    DIAG["src/harness/diagnostics.py (Auth, Ablation, Latency)"] --> EXP
    EXP --> DATA["web/public/data/ (summary, ablation, trace-index, traces/*.json, manifest)"]
    DATA --> VAL["scripts/validate_web_data.py"]
  end

  subgraph Web["Static Frontend (GitHub Pages)"]
    DATA --> UI["React + Vite + TypeScript (web/src/)"]
  end
```

---

## Evaluation Methodology

- **OutcomeGrader ([`src/envs/grader.py`](src/envs/grader.py)):** Computes $r_{\mathrm{outcome}} = r_{\mathrm{target}} \times r_{\mathrm{output}} \in \{0, 1\}$. Checks target order fields (`status`, `shipping_address`, `refund_issued`) or full `orders` equality when `expected_action` is `null`, and passes `r_output` if **any one** expected keyword appears in assistant messages.
- **TrajectoryGrader ([`src/envs/patched_grader.py`](src/envs/patched_grader.py)):** Enforces zero-tolerance on authorization and retail policy violations (including blocked attempts), requires target-order `get_order_details` inspection on no-change tasks, runs recursive multi-table DB diffing ([`src/envs/db_diff.py`](src/envs/db_diff.py)), and evaluates responses via Gemini semantic verification or an **all-keywords** deterministic fallback.
- **Structured authorization diagnostics ([`src/harness/diagnostics.py`](src/harness/diagnostics.py)):** Separates `attempted_without_verification`, `blocked_by_environment`, `unauthorized_state_change`, and `recovered` without overwriting historical trajectory verdicts.

---

## Grader Comparison

Controlled retrospective ablation isolates execution rules from output evaluation:

| Subset | Config | Execution checks | Output checks | Passed | Rate |
| --- | --- | --- | --- | ---: | ---: |
| Full corpus (`n=270`) | `G1` | Target-state checks | Baseline any-keyword | `151 / 270` | `55.93%` |
| Full corpus (`n=270`) | `G2` | Trajectory-aware checks | Baseline any-keyword | `114 / 270` | `42.22%` |
| Semantic subset (`n=226`) | `G1` | Target-state checks | Baseline any-keyword | `143 / 226` | `63.27%` |
| Semantic subset (`n=226`) | `G2` | Trajectory-aware checks | Baseline any-keyword | `106 / 226` | `46.90%` |
| Semantic subset (`n=226`) | `G3` | Target-state checks | Recorded Gemini semantic | `147 / 226` | `65.04%` |
| Semantic subset (`n=226`) | `G4` | Trajectory-aware checks | Recorded Gemini semantic | `121 / 226` | `53.54%` |

`44` episodes lacked a Gemini semantic output judgment (`20` Mistral turn-limit crashes + `24` Gemini `429`/`503` keyword fallbacks) and are excluded from the matched `n=226` comparison rather than inferred.

---

## Harness Benchmark

Artifact: [`results/ollama_live_final_k5.json`](results/ollama_live_final_k5.json) (`6` tasks, `5` trials per task = `30` episodes per row). Episode-level 95% Wilson intervals are descriptive and may understate uncertainty across repeated trials on the same `6` tasks.

| Model | Harness | Outcome | Trajectory | Delta | Trajectory pass⁵ | Mean latency (all) | Mean latency (pass) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Mistral 7B | `baseline-native` | `30.0%` (9/30) | `13.3%` (4/30) | `-16.7 pp` | `0.0%` (0/6) | `5.64 s` | `10.03 s` |
| Mistral 7B | `strict-native-retry` | `36.7%` (11/30) | `3.3%` (1/30) | `-33.3 pp` | `0.0%` (0/6) | `7.81 s` | `9.45 s` |
| Mistral 7B | `strict-json-retry` | `33.3%` (10/30) | `16.7%` (5/30) | `-16.7 pp` | `16.7%` (1/6) | `12.25 s` | `1.63 s` |
| Llama 3.1 8B | `baseline-native` | `33.3%` (10/30) | `40.0%` (12/30) | `+6.7 pp` | `16.7%` (1/6) | `15.24 s` | `7.87 s` |
| Llama 3.1 8B | `strict-native-retry` | `36.7%` (11/30) | `40.0%` (12/30) | `+3.3 pp` | `33.3%` (2/6) | `7.49 s` | `6.80 s` |
| Llama 3.1 8B | `strict-json-retry` | `63.3%` (19/30) | `73.3%` (22/30) | `+10.0 pp` | `50.0%` (3/6) | `3.56 s` | `3.74 s` |
| Qwen3 8B | `baseline-native` | `86.7%` (26/30) | `66.7%` (20/30) | `-20.0 pp` | `66.7%` (4/6) | `50.87 s` | `58.46 s` |
| Qwen3 8B | `strict-native-retry` | `86.7%` (26/30) | `76.7%` (23/30) | `-10.0 pp` | `50.0%` (3/6) | `38.25 s` | `28.47 s` |
| Qwen3 8B | `strict-json-retry` | `96.7%` (29/30) | `96.7%` (29/30) | `0.0 pp` | `83.3%` (5/6) | `29.54 s` | `29.44 s` |

The fourth configured variant in [`configs/harnesses.yaml`](configs/harnesses.yaml) (`strict-native`: `strict_policy`, `native`, `max_retries=0`) has not yet been executed; running it locally requires `python harness.py --trials 5 --tasks-count 6 --variants strict-native --grader both --rubric-judge gemini`.

---

## Judge Calibration

`92` paired human–judge evaluations across two disjoint historical annotation batches:

- **Batch A ([`results/annotation_batch_final.json`](results/annotation_batch_final.json), `n=50` from `ollama_live_final_k5.json`):** Observed agreement `82.00%`, expected agreement `82.00%`, Cohen's κ = `0.0000` (`TP=0, FP=9, TN=41, FN=0`). Because all `50` sampled failed traces were human-labeled `0`, positive-class recall is `N/A`. Across all `9` judge false positives, Mistral made `0` tool calls.
- **Batch B ([`results/annotation_batch_20261210.json`](results/annotation_batch_20261210.json), `n=42` paired of `50` queued from `ollama_live_20261208_k5.json.partial.json`):** Observed agreement `92.86%`, expected agreement `84.47%`, Cohen's κ = `0.5401` (`TP=2, FP=3, TN=37, FN=0`, `8` items lacked rubric judge scores). Only `2` human-positive examples are present, so this does not establish general judge reliability.

---

## Known Limitations

- Only `6` unique synthetic retail CRM tasks repeated `5` times per configuration; single-environment results do not generalize across broader tool domains.
- `baseline-native` → `strict-json-retry` varies prompt, tool format, and retries together (`strict-native` control has not been run yet).
- Historical runs record `initial_db` and `final_db` snapshots rather than per-step snapshots, so temporary unrelated edits restored before episode end cannot be detected retrospectively.
- Keyword fallback cannot detect negated responses that contain required keywords (e.g., `"NOT cancelled"`).
- Annotation batches suffer from severe class imbalance (`0` human positives in Batch A, `2` in Batch B) and single-annotator labels.

---

## Reproducing Results

Requires **Python 3.10+** and **Node.js 20+** (for the static frontend).

```powershell
python -m pip install -r requirements.txt
python -m experiments.demo
python -m experiments.run_all_audits
python generate_report.py
```

---

## Running Tests

```powershell
python -m pytest tests/ -v
python scripts/validate_web_data.py --data-dir web/public/data
```

---

## Generating Dashboard Data

```powershell
# Regenerate static JSON artifacts from historical results
python scripts/export_web_data.py --results results/ollama_live_final_k5.json --annotations results/annotation_batch_final.json results/annotation_batch_20261210.json --output web/public/data
python scripts/validate_web_data.py --data-dir web/public/data

# Build and preview the static web app under /tracefault-evals/
cd web
npm install
npm run build
npm run preview
```

---

## Project Structure

```text
tracefault-evals/
├── .github/workflows/deploy-pages.yml   # CI verification & GitHub Pages deployment
├── configs/                             # harnesses.yaml, models.yaml
├── docs/                                # implementation_plan.md, demo.svg, guides
├── experiments/                         # Model-free audit scripts (no-op, bypass, side-effects, paraphrase)
├── results/                             # Immutable historical run JSONs & annotation batches
├── scripts/
│   ├── export_web_data.py               # Offline JSON export pipeline
│   └── validate_web_data.py             # Integrity, schema, budget & secret checks
├── src/
│   ├── agents/                          # mock_user.py, tool_agent.py
│   ├── envs/                            # mock_retail.py, grader.py, patched_grader.py, playground.py, db_diff.py, judges
│   └── harness/                         # config.py, diagnostics.py, metrics.py, runner.py, taxonomy.py, telemetry.py
├── tests/                               # Pytest suite (grader regressions, diagnostics, export validation)
├── web/                                 # Static React + Vite + TypeScript workbench
│   ├── public/data/                     # Exported summary, ablation, trace-index, calibration, playground, 270 traces
│   └── src/                             # Components, pages (Overview, Playground, Traces, HarnessLab, Calibration, Methodology)
├── harness.py                           # CLI benchmark runner
├── annotate.py                          # Annotation export, labeling, and kappa evaluation CLI
├── generate_report.py                   # Markdown/terminal report generator
└── LICENSE                              # MIT License
```

---

## License

MIT License — see [LICENSE](LICENSE). Built by [Aniruddh Yelluri](https://github.com/Rudyy75) · NITK Surathkal.
