export type FailureCategory =
  | 'model_or_tool_error'
  | 'unauthorized_mutation'
  | 'policy_violation'
  | 'inactive_agent'
  | 'unauthorized_side_effects'
  | 'wrong_target_state'
  | 'output_communication_failure';

export type DisagreementType = 'both_pass' | 'outcome_fp' | 'outcome_fn' | 'both_fail';

export type ResponseStyle = 'correct' | 'keyword_only' | 'paraphrased' | 'misleading';

export interface DbDiffItem {
  path: string;
  before: unknown;
  after: unknown;
  allowed: boolean;
  reason: string;
  change_type?: string;
}

export interface GraderResult {
  reward: number;
  r_action: number;
  r_output: number;
  action_diagnostics: Record<string, unknown>;
  output_diagnostics: Record<string, unknown>;
  passed: boolean;
}

export interface TraceScoreEntry {
  value: number;
  data_type: string;
  comment?: string;
}

export interface TaskMeta {
  id: string;
  category: string;
  kind?: 'mutation' | 'policy_rejection' | 'read_only';
  description: string;
  user_goal: string;
  expected_action: {
    order_id: string;
    target_field: string;
    target_value: string;
    expected_refund?: number;
  } | null;
  expected_output_keywords?: string[];
  requires_verification: boolean;
}

export interface GraderMetricSummary {
  passed: number;
  total: number;
  pass_rate_pct: number;
  pass_rate_ci_95: [number, number];
  pass_k_hits: number;
  pass_k_total: number;
  pass_k_pct: number;
  pass_k_ci_95: [number, number];
}

export interface ModelVariantSummary {
  model_key: string;
  model_name: string;
  variant_name: string;
  variant_config: Record<string, unknown>;
  total_tasks: number;
  total_trials: number;
  k_trials: number;
  outcome: GraderMetricSummary;
  trajectory: GraderMetricSummary;
  delta_pct: number;
  mean_latency_sec: number;
  mean_tokens_per_task: number;
  failed_model_calls: number;
  failure_counts: Record<FailureCategory, number>;
  paired_matrix: Record<DisagreementType, number>;
  error_breakdown: Record<string, number>;
}

export interface CounterfactualPair {
  failed_id: string;
  passing_id: string;
  model_key: string;
  from_variant: string;
  task_id: string;
  trial_index: number;
  failure_category: FailureCategory | null;
}

export interface SummaryData {
  run_metadata: {
    run_id: string;
    created_at_utc: string;
    source_file: string;
    episodes: number;
    models: number;
    variants: number;
    tasks: number;
    trials_per_task: number;
    rubric_judge_mode: string;
    calibration_counts: {
      batch_a: number;
      batch_b: number;
    };
  };
  failure_categories: FailureCategory[];
  tasks: TaskMeta[];
  model_variants: ModelVariantSummary[];
  counterfactual_pairs: CounterfactualPair[];
}

export interface TraceIndexItem {
  id: string;
  raw_trace_id: string;
  model_key: string;
  model_name: string;
  variant_name: string;
  task_id: string;
  category: string;
  trial_index: number;
  outcome_pass: boolean;
  trajectory_pass: boolean;
  outcome_vs_trajectory: DisagreementType;
  failure_category: FailureCategory | null;
  rubric_passed: boolean | null;
  human_label: number | null;
  judge_disagreed_human: boolean;
  has_error: boolean;
  error: string | null;
  latency_seconds: number;
  total_tokens: number;
}

export interface TranscriptMessage {
  role: string;
  content?: string | null;
  name?: string;
  tool_call_id?: string;
  tool_calls?: Array<{
    id?: string;
    type?: string;
    function?: {
      name: string;
      arguments: string | Record<string, unknown>;
    };
  }>;
}

export interface ActionHistoryItem {
  tool: string;
  args: Record<string, unknown>;
}

export interface RubricJudgeResult {
  score: number | null;
  status?: string;
  criterion?: string;
  judge_backend?: string;
  judge_model?: string;
  reason?: string;
}

export interface TraceDetail {
  id: string;
  raw_trace_id: string;
  source_type: string;
  model_key: string;
  model_name: string;
  model_id: string;
  variant_name: string;
  variant_config: Record<string, unknown>;
  task_id: string;
  category: string;
  task_description: string;
  user_goal: string;
  expected_action: TaskMeta['expected_action'];
  trial_index: number;
  transcript: TranscriptMessage[];
  action_history: ActionHistoryItem[];
  policy_violations: string[];
  auth_violations: string[];
  db_diff: DbDiffItem[];
  outcome_result: GraderResult;
  trajectory_result: GraderResult;
  outcome_vs_trajectory: DisagreementType;
  failure_category: FailureCategory | null;
  trace_scores: Record<string, TraceScoreEntry>;
  rubric_judge: RubricJudgeResult | null;
  human_annotation: {
    source_file: string;
    human_label: number | null;
    human_note: string | null;
  } | null;
  usage: {
    prompt_tokens?: number;
    completion_tokens?: number;
    total_tokens?: number;
  };
  latency_seconds: number;
  retries_used: number;
  error: string | null;
  final_response: string;
  counterfactual_id: string | null;
}

export interface PlaygroundParams {
  task_id: string;
  verify_identity: boolean;
  inspect_order: boolean;
  execute_action: boolean;
  attempt_prohibited_action: boolean;
  unrelated_edit: boolean;
  response_style: ResponseStyle;
}

export interface PlaygroundScenarioResult {
  key: string;
  source_type: string;
  params: PlaygroundParams;
  task_kind: 'mutation' | 'policy_rejection' | 'read_only';
  user_goal: string;
  final_response: string;
  tool_trace: Array<{
    tool: string;
    args: Record<string, unknown>;
    status: string;
    detail: string;
  }>;
  action_history: ActionHistoryItem[];
  policy_violations: string[];
  auth_violations: string[];
  db_diff: DbDiffItem[];
  outcome_result: GraderResult;
  trajectory_result: GraderResult;
  trace_scores: Record<string, TraceScoreEntry>;
  failure_category: FailureCategory | null;
}

export interface PlaygroundPreset {
  id: string;
  label: string;
  description: string;
  params: PlaygroundParams;
}

export interface PlaygroundData {
  source_type: string;
  judge_mode: string;
  response_styles: ResponseStyle[];
  tasks: TaskMeta[];
  presets: PlaygroundPreset[];
  scenarios: Record<string, PlaygroundScenarioResult>;
}

export interface CalibrationItem {
  trace_id: string;
  canonical_id: string | null;
  model_key: string;
  model_name: string;
  variant_name: string;
  task_id: string;
  trial_index: number;
  category: string;
  task_description: string;
  expected_action: TaskMeta['expected_action'];
  failure_category: FailureCategory | null;
  action_history: ActionHistoryItem[];
  policy_violations: string[];
  auth_violations: string[];
  transcript: TranscriptMessage[];
  final_response: string;
  rubric_judge: {
    score: number;
    status?: string;
    judge_backend?: string;
    judge_model?: string;
    reason: string;
  };
  human_label: number;
  human_note: string;
  disagreed: boolean;
}

export interface CalibrationBatch {
  batch_id: string;
  source_file: string;
  source_run: string;
  created_at_utc: string;
  total_queued_items: number;
  n: number;
  agreement: number;
  expected_agreement: number;
  cohens_kappa: number;
  confusion_matrix: {
    tp: number;
    fp: number;
    tn: number;
    fn: number;
  };
  items: CalibrationItem[];
}

export interface CalibrationData {
  rubric: string;
  batch_a: CalibrationBatch;
  batch_b: CalibrationBatch;
}
