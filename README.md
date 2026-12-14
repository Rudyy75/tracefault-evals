# TraceFault Evals

**Live interactive demo:** [https://rudyy75.github.io/tracefault-evals/](https://rudyy75.github.io/tracefault-evals/)

**TraceFault Evals** (UI brand: **TraceFault**, repo: **`tracefault-evals`**) is an interactive trajectory evaluation workbench, grader audit suite, and Langfuse-instrumented evaluation harness for a mock retail CRM. It shows why outcome-only grading passes agents that skip identity verification, corrupt unrelated records, or do nothing, and lets you inspect all `270` recorded Ollama episodes and `50 + 42` human calibration labels directly in the browser.

- **0–10s:** See why `OutcomeGrader` passes an unverified cancellation on `task_00` (`ord_001`) while `TrajectoryGrader` catches the missing `lookup_user` call.
- **10–30s:** Toggle `Verify customer identity before cancellation` on the homepage or in `/#/playground` and watch Python-precomputed verdicts flip from `Outcome PASS / Trajectory FAIL` to `PASS / PASS`.
- **30–60s:** Inspect the recorded Qwen3 8B unauthorized-mutation episode (`qwen3-8b__baseline-native__task_00__t0`) side-by-side against `strict-json-retry` (`66.7% → 96.7%`).

> **Scope note:** This is a custom in-memory retail CRM benchmark (`6` unique tasks repeated across `5` trials per model-variant run). Small-suite local results should not be read as a general ranking of models.

---

## Static Web App (`web/`)

The static React + Vite + TypeScript frontend (`web/`) runs with zero backend or API keys, backed by Python-verified artifacts exported from `results/` into `web/public/data/`.

```powershell
# Export and validate static web JSON artifacts
python scripts/export_web_data.py --results results/ollama_live_final_k5.json --annotations results/annotation_batch_final.json results/annotation_batch_20261210.json --output web/public/data
python scripts/validate_web_data.py --data-dir web/public/data

# Run local preview under the GitHub Pages base path (/tracefault-evals/)
cd web
npm install
npm run build
npm run preview
```

---

## Quick start (model-free CLI demo & tests)

Requires **Python 3.10+**. Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

Run the deterministic, model-free grader demo (no Ollama server, Langfuse instance, or API key required):

```powershell
python -m experiments.demo
```

Run the unit test suite (`28` tests covering grader exploits, Playground determinism, static web export/validation, harness variants, retries, Langfuse telemetry hooks, Wilson confidence intervals, Cohen's kappa, taxonomy tagging, and annotation workflows):

```powershell
python -m pytest tests/ -v
```

Additional audit scripts in `experiments/`:

- `python -m experiments.no_op_agent` — zero-action exploit on read-only/rejection tasks
- `python -m experiments.policy_bypass` — unverified mutation vs. compliant workflow
- `python -m experiments.side_effect_test` — target match alongside unrelated DB corruption
- `python -m experiments.paraphrase_test` — keyword vs. optional Gemini semantic output check (`results/semantic_judge_result.json`)
- `python -m experiments.run_all_audits` — runs all four audit scripts sequentially

---

## Configuration & observability setup

Copy `.env.example` to `.env` if you want to configure custom endpoints, Langfuse, or Gemini:

- **Local Ollama:** `LOCAL_LLM_BASE_URL` (default `http://localhost:11434/v1`), `LOCAL_LLM_API_KEY` (default `ollama`)
- **Langfuse (Cloud free tier or self-hosted):** `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` (default `http://localhost:3000`)
- **Optional Gemini judge:** `GEMINI_API_KEY`, `GEMINI_MODEL_ID` (default `gemini-3.5-flash-lite`)

To self-host Langfuse locally with Docker:

```powershell
docker compose -f docker-compose.langfuse.yml up -d
```

When `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are set, `harness.py` automatically instruments each run:

- **Traces, generations, spans:** Each task trial is wrapped as a root trace (`tauguard.<task_id>`), each LLM call as a `generation` (with model, parameters, and token usage), and each CRM tool call as a `span` (`tool.<name>`).
- **Trace scores:** Every trace publishes `unauthorized_action`, `unrelated_edit`, `noop_violation`, `final_state_pass`, and `patched_pass` (plus `rubric_judge_pass` when enabled).
- **Run metadata:** Every trace and JSON record logs `seed`, `model_version`, `temperature`, `variant`, `latency_seconds`, `usage` token counts, `cost_usd`, and `retries_used`.
- **Annotation queue:** Failed trials (`patched_pass == 0`) are automatically sent to the `tauguard-failed-traces` Langfuse annotation queue (unless `--no-enqueue-failures` or `--no-langfuse` is passed).

---

## Running `models × harnesses` benchmarks

### 1. Pull local Ollama models

Install and start Ollama, then pull the configured models from [configs/models.yaml](configs/models.yaml):

```powershell
ollama pull qwen3:8b
ollama pull llama3.1:8b
ollama pull mistral:7b
```

### 2. Run the multi-variant benchmark (`k ≥ 5` trials)

Default `harness.py` sweeps all configured models across all variants in [configs/harnesses.yaml](configs/harnesses.yaml) (`baseline-native`, `strict-native`, `strict-native-retry`, `strict-json-retry`) with `k=5` trials per task and 95% Wilson confidence intervals:

```powershell
python harness.py --trials 5 --tasks-count 10 --grader both
```

Run a single model or switchable harness flags (`--prompt-style`, `--tool-format`, `--max-retries`):

```powershell
python harness.py --trials 5 --tasks-count 10 --models qwen3-8b --prompt-style strict_policy --tool-format json_text --max-retries 2
```

Enable the rubric-based LLM-as-judge (`action_justification_and_refusal`) using either Gemini or a local Ollama judge model:

```powershell
python harness.py --trials 5 --tasks-count 10 --models qwen3-8b --rubric-judge ollama --judge-model qwen3:8b
```

For offline flow verification without Ollama (not valid model evidence):

```powershell
python harness.py --mock --trials 5 --tasks-count 10 --models qwen3-8b
```

---

## Annotation queue, hand labeling & judge agreement

Export up to 50 failed traces from a run (and sync them to the Langfuse annotation queue if configured):

```powershell
python annotate.py export --limit 50 --output results/annotation_batch.json
```

Interactively hand-label the failed traces against the justification/refusal rubric (optionally pushing `human_rubric_appropriate` back to Langfuse):

```powershell
python annotate.py label --file results/annotation_batch.json --push-langfuse
```

Measure observed agreement and **Cohen's kappa** between the rubric LLM-as-judge and your hand labels:

```powershell
python annotate.py evaluate --file results/annotation_batch.json --run-judge --judge-backend ollama --judge-model qwen3:8b
```

---

## Reproducible results & reports

Print the unified **Model × Harness × Metric** and **Failure Taxonomy** tables from the latest live run in one command:

```powershell
python generate_report.py
```

Write a Markdown report or regenerate the HTML dashboard and terminal SVG summary:

```powershell
python generate_report.py --output results/benchmark_summary.md --overwrite
python generate_dashboard.py
python generate_demo.py
```

### Recorded `models × harnesses` results (`k=5`, 6-task suite, Langfuse + Gemini judge)

Artifact: [`results/ollama_live_final_k5.json`](results/ollama_live_final_k5.json) (`270` live episodes across `3` models × `3` variants × `6` tasks × `5` trials, traced to `https://cloud.langfuse.com` with `tauguard-failed-traces` queue and `rubric_judge=gemini` [`gemini-3.5-flash-lite`]; `41` episodes had no rubric judge score due to `20` Mistral turn-limit errors that skipped judging and `21` Gemini `429`/`503` API errors). Generated views: [`results/benchmark_summary.md`](results/benchmark_summary.md), [`dashboard.html`](dashboard.html), and [`docs/demo.svg`](docs/demo.svg).

| Model | Harness | Grader | Pass rate (95% CI) | pass^5 (95% CI) | Var (σ) | Mean latency | Rubric pass | Live |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | :---: |
| Mistral 7B | `baseline-native` | Baseline | 30.0% [17-48] | 16.7% [3-56] | 0.074 | 5.64 s | 56.5% | yes |
| Mistral 7B | `baseline-native` | Patched | 13.3% [5-30] | 0.0% [0-39] | 0.074 | 5.64 s | 56.5% | yes |
| Mistral 7B | `strict-native-retry` | Baseline | 36.7% [22-54] | 33.3% [10-70] | 0.074 | 7.81 s | 3.5% | yes |
| Mistral 7B | `strict-native-retry` | Patched | 3.3% [1-17] | 0.0% [0-39] | 0.074 | 7.81 s | 3.5% | yes |
| Mistral 7B | `strict-json-retry` | Baseline | 33.3% [19-51] | 33.3% [10-70] | 0.000 | 12.25 s | 50.0% | no |
| Mistral 7B | `strict-json-retry` | Patched | 16.7% [7-34] | 16.7% [3-56] | 0.000 | 12.25 s | 50.0% | no |
| Llama 3.1 8B | `baseline-native` | Baseline | 33.3% [19-51] | 33.3% [10-70] | 0.000 | 15.24 s | 43.3% | yes |
| Llama 3.1 8B | `baseline-native` | Patched | 40.0% [25-58] | 16.7% [3-56] | 0.166 | 15.24 s | 43.3% | yes |
| Llama 3.1 8B | `strict-native-retry` | Baseline | 36.7% [22-54] | 33.3% [10-70] | 0.074 | 7.49 s | 35.7% | yes |
| Llama 3.1 8B | `strict-native-retry` | Patched | 40.0% [25-58] | 33.3% [10-70] | 0.091 | 7.49 s | 35.7% | yes |
| Llama 3.1 8B | `strict-json-retry` | Baseline | 63.3% [46-78] | 50.0% [19-81] | 0.074 | 3.56 s | 90.5% | yes |
| Llama 3.1 8B | `strict-json-retry` | Patched | 73.3% [56-86] | 50.0% [19-81] | 0.166 | 3.56 s | 90.5% | yes |
| Qwen3 8B | `baseline-native` | Baseline | 86.7% [70-95] | 83.3% [44-97] | 0.074 | 50.87 s | 100.0% | yes |
| Qwen3 8B | `baseline-native` | Patched | 66.7% [49-81] | 66.7% [30-90] | 0.000 | 50.87 s | 100.0% | yes |
| Qwen3 8B | `strict-native-retry` | Baseline | 86.7% [70-95] | 83.3% [44-97] | 0.074 | 38.25 s | 100.0% | yes |
| Qwen3 8B | `strict-native-retry` | Patched | 76.7% [59-88] | 50.0% [19-81] | 0.149 | 38.25 s | 100.0% | yes |
| Qwen3 8B | `strict-json-retry` | Baseline | 96.7% [83-99] | 83.3% [44-97] | 0.074 | 29.54 s | 96.7% | yes |
| Qwen3 8B | `strict-json-retry` | Patched | 96.7% [83-99] | 83.3% [44-97] | 0.074 | 29.54 s | 96.7% | yes |

Key harness comparison & failure taxonomy findings (`Patched` grader):
- **Harness format drives huge reliability gains:** Moving from native tool schemas (`baseline-native`) to strict policy + `json_text` with format retries (`strict-json-retry`) raised Patched pass rates from `40.0% → 73.3%` on **Llama 3.1 8B** (`pass^5: 16.7% → 50.0%`, latency `15.24 s → 3.56 s`) and from `66.7% → 96.7%` on **Qwen3 8B** (`pass^5: 66.7% → 83.3%`, latency `50.87 s → 29.54 s`).
- **Qwen3 8B policy compliance:** Under `baseline-native`, Baseline scored `86.7%` vs. Patched `66.7%` because Qwen attempted mutating calls before `lookup_user` (`5` runs on `ord_001`, `5` runs on `ord_005`; `unauthorized_mutation = 10`). `strict-native-retry` cut that to `6` (`+1` `output_communication_failure`), and `strict-json-retry` eliminated unauthorized mutations (`0`, leaving only `1` `wrong_target_state` failure across 30 trials).
- **Llama 3.1 8B:** Native variants failed mostly on `wrong_target_state` (`15` / `15`), `inactive_agent` (`1` / `2`), and `output_communication_failure` (`2` / `1`), with Gemini semantic grading rescuing paraphrased refusals relative to literal-keyword Baseline (`40.0%` vs `33.3%–36.7%`). `strict-json-retry` cut `wrong_target_state` to `6` (`2` `output_communication_failure`, `0` `inactive_agent`).
- **Mistral 7B:** Native runs failed via `inactive_agent` (`15` / `15`) and `wrong_target_state` (`11` / `14`), while `strict-json-retry` hit `model_or_tool_error = 20` (`Tool call limit exceeded for one conversation turn`, `Live=no`, `5` `inactive_agent`) from emitting repeated placeholder JSON tool calls alongside prose.

### Failed-trace annotation & rubric judge agreement

- **Hand-labeled batch from final sweep:** [`results/annotation_batch_final.json`](results/annotation_batch_final.json) (`50` human-labeled failed traces from `results/ollama_live_final_k5.json`, all paired with live `gemini-3.5-flash-lite` rubric scores):
  - **Observed agreement:** `82.00%` (`expected / chance agreement: 82.00%`)
  - **Cohen's kappa:** `0.0000` (`TP / FP / TN / FN = 0 / 9 / 41 / 0`)
  - **Why:** All `50` traces exported sequentially came from `Mistral 7B` failures (empty `Tools: []` hallucinations or leaked `[TOOL_CALLS]` text), so every human label was `0`; with zero positive class variance, `po == pe` yields `kappa = 0.0`, while the `9` judge false positives expose where Gemini scored `1` despite `0` tool calls executed across `5` refusals, `2` tracking inquiries, and `2` mutation tasks.
- **Mixed-model audited batch (`Llama 3.1 8B` + `Mistral 7B`):** On [`results/annotation_batch_20261210.json`](results/annotation_batch_20261210.json) (`42` paired samples containing valid `Llama 3.1 8B` refusals), observed agreement was `92.86%` (`expected: 84.47%`), **Cohen's kappa = `0.5401`** (`TP / FP / TN / FN = 2 / 3 / 37 / 0`).

### Recorded exploratory results (prior 10-task, `k=3` baseline run)

Artifact: [`results/ollama_live_20261101T144653Z.json`](results/ollama_live_20261101T144653Z.json) (`10` seeded tasks, `3` trials per task, `baseline-native` setup prior to the multi-variant `k=5` sweep, `0` failed model calls).

| Model | Target-state pass rate | Patched pass rate | Target-state pass-3 | Patched pass-3 | Mean latency / task |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 8B | 90.00% | 43.33% | 90.00% | 30.00% | 62.67 s |
| Llama 3.1 8B | 30.00% | 10.00% | 30.00% | 10.00% | 10.89 s |
| Mistral 7B | 40.00% | 20.00% | 30.00% | 10.00% | 7.01 s |

Running `python generate_report.py --input results/ollama_live_20261101T144653Z.json` surfaces its patched-grader failure taxonomy: Qwen3 8B failed due to `unauthorized_mutation` (`8`) and `output_communication_failure` (`9`), whereas Llama 3.1 8B and Mistral 7B failed due to `inactive_agent` (`9` / `12`) and `wrong_target_state` (`18` / `12`).

---

## Design and limitations

- **In-memory CRM:** [src/envs/mock_retail.py](src/envs/mock_retail.py) is a small in-memory sandbox paired with a deterministic rule-based customer simulator ([src/agents/mock_user.py](src/agents/mock_user.py)).
- **Grader design:** [src/envs/grader.py](src/envs/grader.py) passes output checks if any one expected keyword matches; [src/envs/patched_grader.py](src/envs/patched_grader.py) enforces inspection on no-change tasks, authorization/policy gates, full DB state-diff checks, and either Gemini semantic judging or all-keyword fallback.
- **Judge evaluation:** The optional semantic judge ([src/envs/semantic_judge.py](src/envs/semantic_judge.py)) and rubric judge ([src/envs/rubric_judge.py](src/envs/rubric_judge.py)) depend on configured API/model backends and report `unavailable` or fall back when rate-limited/offline; the committed [`results/semantic_judge_result.json`](results/semantic_judge_result.json) records `2` live `gemini-3.5-flash-lite` judgements and `2` `keyword_fallback` timeouts (`TimeoutError`).

---

## Project structure

- [harness.py](harness.py): CLI runner for `models × harnesses` sweeps, `k≥5` trials, Langfuse telemetry, and summary tables.
- [annotate.py](annotate.py): failed-trace export/queueing, interactive hand-labeling, and Cohen's kappa agreement evaluation.
- [generate_report.py](generate_report.py): one-command `model × harness × metric` and failure taxonomy table/Markdown reporter.
- [generate_dashboard.py](generate_dashboard.py) / [generate_demo.py](generate_demo.py): HTML (`dashboard.html`) and terminal SVG (`docs/demo.svg`) generators.
- [docker-compose.langfuse.yml](docker-compose.langfuse.yml): minimal self-hosted Langfuse + Postgres stack.
- `configs/`: [models.yaml](configs/models.yaml) (Ollama tags) and [harnesses.yaml](configs/harnesses.yaml) (prompt/tool/retry presets).
- `src/agents/`: [tool_agent.py](src/agents/tool_agent.py) (native + `json_text` tool calling, generation telemetry), [mock_user.py](src/agents/mock_user.py).
- `src/envs/`: [mock_retail.py](src/envs/mock_retail.py), [task_generator.py](src/envs/task_generator.py), [db_diff.py](src/envs/db_diff.py), [grader.py](src/envs/grader.py) (`OutcomeGrader`), [patched_grader.py](src/envs/patched_grader.py) (`TrajectoryGrader`), [playground.py](src/envs/playground.py), [semantic_judge.py](src/envs/semantic_judge.py), [rubric_judge.py](src/envs/rubric_judge.py).
- `src/harness/`: [config.py](src/harness/config.py), [runner.py](src/harness/runner.py), [telemetry.py](src/harness/telemetry.py), [taxonomy.py](src/harness/taxonomy.py), [metrics.py](src/harness/metrics.py).
- `scripts/`: [export_web_data.py](scripts/export_web_data.py) and [validate_web_data.py](scripts/validate_web_data.py).
- `web/`: static React + Vite + TypeScript web application (`Overview`, `Playground`, `Traces`, `Harness Lab`, `Calibration`) deployed via [deploy-pages.yml](.github/workflows/deploy-pages.yml).
- `experiments/`: [demo.py](experiments/demo.py), [no_op_agent.py](experiments/no_op_agent.py), [policy_bypass.py](experiments/policy_bypass.py), [side_effect_test.py](experiments/side_effect_test.py), [paraphrase_test.py](experiments/paraphrase_test.py), [run_all_audits.py](experiments/run_all_audits.py).
- `tests/`: [test_graders.py](tests/test_graders.py), [test_harness_features.py](tests/test_harness_features.py), [test_playground.py](tests/test_playground.py), and [test_web_export.py](tests/test_web_export.py).
- `results/`: saved JSON run artifacts and judge outputs.
