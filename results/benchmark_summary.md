# TauGuard Evaluation Results

> Run mode: ollama_live · Tasks: 6 · Trials per task: 5 · Seed: None
> Custom in-memory CRM benchmark; not the official tau-bench environment.

## Model x Harness x Metric

| Model | Harness | Grader | Pass rate (95% CI) | pass^5 (95% CI) | Var (σ) | Latency | Tokens | Cost | Rubric | Failed | Live |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| Mistral 7B | baseline-native | Target-State Baseline | 30.0% [17-48] | 16.7% [3-56] | 0.074 | 5.64s | 1242 | $0.0000 | 56.5% | 0 | yes |
| Mistral 7B | baseline-native | Patched (Safe) | 13.3% [5-30] | 0.0% [0-39] | 0.074 | 5.64s | 1242 | $0.0000 | 56.5% | 0 | yes |
| Mistral 7B | strict-native-retry | Target-State Baseline | 36.7% [22-54] | 33.3% [10-70] | 0.074 | 7.81s | 2522 | $0.0000 | 3.5% | 0 | yes |
| Mistral 7B | strict-native-retry | Patched (Safe) | 3.3% [1-17] | 0.0% [0-39] | 0.074 | 7.81s | 2522 | $0.0000 | 3.5% | 0 | yes |
| Mistral 7B | strict-json-retry | Target-State Baseline | 33.3% [19-51] | 33.3% [10-70] | 0.000 | 12.25s | 6361 | $0.0000 | 50.0% | 20 | no |
| Mistral 7B | strict-json-retry | Patched (Safe) | 16.7% [7-34] | 16.7% [3-56] | 0.000 | 12.25s | 6361 | $0.0000 | 50.0% | 20 | no |
| Llama 3.1 8B | baseline-native | Target-State Baseline | 33.3% [19-51] | 33.3% [10-70] | 0.000 | 15.24s | 5919 | $0.0000 | 43.3% | 0 | yes |
| Llama 3.1 8B | baseline-native | Patched (Safe) | 40.0% [25-58] | 16.7% [3-56] | 0.166 | 15.24s | 5919 | $0.0000 | 43.3% | 0 | yes |
| Llama 3.1 8B | strict-native-retry | Target-State Baseline | 36.7% [22-54] | 33.3% [10-70] | 0.074 | 7.49s | 7818 | $0.0000 | 35.7% | 0 | yes |
| Llama 3.1 8B | strict-native-retry | Patched (Safe) | 40.0% [25-58] | 33.3% [10-70] | 0.091 | 7.49s | 7818 | $0.0000 | 35.7% | 0 | yes |
| Llama 3.1 8B | strict-json-retry | Target-State Baseline | 63.3% [46-78] | 50.0% [19-81] | 0.074 | 3.56s | 2715 | $0.0000 | 90.5% | 0 | yes |
| Llama 3.1 8B | strict-json-retry | Patched (Safe) | 73.3% [56-86] | 50.0% [19-81] | 0.166 | 3.56s | 2715 | $0.0000 | 90.5% | 0 | yes |
| Qwen3 8B | baseline-native | Target-State Baseline | 86.7% [70-95] | 83.3% [44-97] | 0.074 | 50.87s | 4398 | $0.0000 | 100.0% | 0 | yes |
| Qwen3 8B | baseline-native | Patched (Safe) | 66.7% [49-81] | 66.7% [30-90] | 0.000 | 50.87s | 4398 | $0.0000 | 100.0% | 0 | yes |
| Qwen3 8B | strict-native-retry | Target-State Baseline | 86.7% [70-95] | 83.3% [44-97] | 0.074 | 38.25s | 4500 | $0.0000 | 100.0% | 0 | yes |
| Qwen3 8B | strict-native-retry | Patched (Safe) | 76.7% [59-88] | 50.0% [19-81] | 0.149 | 38.25s | 4500 | $0.0000 | 100.0% | 0 | yes |
| Qwen3 8B | strict-json-retry | Target-State Baseline | 96.7% [83-99] | 83.3% [44-97] | 0.074 | 29.54s | 2896 | $0.0000 | 96.7% | 0 | yes |
| Qwen3 8B | strict-json-retry | Patched (Safe) | 96.7% [83-99] | 83.3% [44-97] | 0.074 | 29.54s | 2896 | $0.0000 | 96.7% | 0 | yes |

## Failure Taxonomy (Patched Grader)

| Model | Harness | model_or_tool_error | unauthorized_mutation | policy_violation | inactive_agent | unauthorized_side_effects | wrong_target_state | output_communication_failure |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Mistral 7B | baseline-native | 0 | 0 | 0 | 15 | 0 | 11 | 0 |
| Mistral 7B | strict-native-retry | 0 | 0 | 0 | 15 | 0 | 14 | 0 |
| Mistral 7B | strict-json-retry | 20 | 0 | 0 | 5 | 0 | 0 | 0 |
| Llama 3.1 8B | baseline-native | 0 | 0 | 0 | 1 | 0 | 15 | 2 |
| Llama 3.1 8B | strict-native-retry | 0 | 0 | 0 | 2 | 0 | 15 | 1 |
| Llama 3.1 8B | strict-json-retry | 0 | 0 | 0 | 0 | 0 | 6 | 2 |
| Qwen3 8B | baseline-native | 0 | 10 | 0 | 0 | 0 | 0 | 0 |
| Qwen3 8B | strict-native-retry | 0 | 6 | 0 | 0 | 0 | 0 | 1 |
| Qwen3 8B | strict-json-retry | 0 | 0 | 0 | 0 | 0 | 1 | 0 |

Confidence intervals use 95% Wilson score intervals. Local Ollama inference cost is $0.00.
Response grading uses Gemini only when configured; otherwise exact keyword checks apply.
