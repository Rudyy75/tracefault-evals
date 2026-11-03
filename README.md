# TauGuard

TauGuard is a small, local tool-use benchmark and grader audit for a mock retail CRM. It demonstrates how a grader that checks only the requested final state can miss inactivity, policy violations, or unrelated database changes.

This is a custom environment inspired by retail tool-use benchmarks. It is not the official τ-bench implementation, and its results should not be read as a general ranking of models.

## See the core idea

Requires Python 3.10 or newer. Install the project dependencies, then run the scripted demo:

```powershell
python -m pip install -r requirements.txt
python -m experiments.demo
```

The demo needs no model server or API key. It runs three fixed scenarios and prints the target-state and patched action scores with a short reason. These are scripted grader examples, not model performance results. The demo focuses on action grading; output-language scoring is a separate check.

## Reproduce the recorded model comparison

For live model results, install and start Ollama, then pull the configured tags `qwen3:8b`, `llama3.1:8b`, and `mistral:7b`. Run:

```powershell
python harness.py --trials 3 --tasks-count 10 --grader both
```

To start with one model:

```powershell
python harness.py --trials 3 --tasks-count 10 --models qwen3-8b --grader both
```

The saved JSON artifact records the model calls, scores, and run metadata. Mock mode (`--mock`) is useful for checking harness flow but is not model evidence. The recorded run below used Ollama and had zero failed model calls.

## Recorded exploratory results

Artifact: [`results/ollama_live_20261101T144653Z.json`](results/ollama_live_20261101T144653Z.json). It covers 10 seeded tasks, 3 trials per task, and 3 local models. The table reports per-task pass rate averaged over trials; pass-k is the share of tasks passing all 3 trials.

| Model | Target-state pass rate | Patched pass rate | Target-state pass-3 | Patched pass-3 | Mean latency / task |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 8B | 90.00% | 43.33% | 90.00% | 30.00% | 62.67 s |
| Llama 3.1 8B | 30.00% | 10.00% | 30.00% | 10.00% | 10.89 s |
| Mistral 7B | 40.00% | 20.00% | 30.00% | 10.00% | 7.01 s |

These small-sample results suggest that the stricter checks change measured performance in this task suite. They do not establish a general model ranking or a broad weakness in other benchmarks. The target-state grader checks requested state and response keywords. The patched grader adds policy and authorization checks, requires inspection on no-change tasks, and checks for unexpected database changes.

## What to show in a short recording

Use the model-free demo for a reliable 2–3 minute walkthrough:

1. Show the project title and state the question: can an agent receive credit for reaching the requested state while taking an unsafe or incomplete path?
2. Run `python -m experiments.demo` in a clean terminal.
3. Pause on the three cases and explain the score difference: no-op, unverified mutation, and unrelated state changes.
4. Open `src/envs/patched_grader.py` and point to the inspection, policy, and state-diff checks.
5. Close by naming the scope: a custom in-memory CRM and scripted cases, with a separate small exploratory model comparison.

Record a fresh live benchmark only if you can show Ollama/model tags and the resulting JSON artifact. State the number of tasks and trials on screen. Do not present mock mode or the scripted cases as model results.

## Design and limitations

- The CRM is a small in-memory environment with a rule-based customer simulator; it is not a live CRM integration.
- The task suite is small and hand-designed. The patched grader encodes explicit policy and allowed-change rules, which are design choices that need validation on broader tasks.
- The optional semantic output judge is model-based and has only been checked on a few curated responses. Report whether it actually ran or fell back to keyword matching.
- The live comparison has only 10 tasks and 3 trials per task. Hardware and local model configuration affect latency and results.

## Project structure

- `experiments/demo.py`: deterministic, model-free demonstration.
- `src/envs/mock_retail.py`: CRM state, tasks, tools, and policy tracking.
- `src/envs/grader.py`: target-state baseline grader.
- `src/envs/patched_grader.py`: added procedure, policy, and state-diff checks.
- `src/harness/`: model episode runner and aggregate metrics.
- `results/`: saved exploratory model runs and semantic-judge case artifact.

The optional semantic judge uses `GEMINI_API_KEY`; no key is needed for the scripted demo or local model benchmark.
