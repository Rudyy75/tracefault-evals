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

export type AuthCode =
  | 'ok'
  | 'blocked_recovered'
  | 'blocked_unrecovered'
  | 'confirmed_unauth'
  | 'unknown';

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

export interface AuthorizationDiagnostic {
  status:
    | 'compliant'
    | 'authorization_recovery'
    | 'unauthorized_attempt_blocked'
    | 'unauthorized_attempt'
    | 'unauthorized_mutation_confirmed'
    | 'authorization_outcome_unknown';
  attempted_without_verification: boolean;
  blocked_by_environment: boolean | null;
  unauthorized_state_change: boolean | null;
  recovered: boolean | null;
  first_violation_event: number | null;
  verification_event: number | null;
  successful_mutation_event: number | null;
  unauthorized_attempt_count: number;
  blocked_attempt_count: number;
  evidence: string[];
  strict_policy_note: string;
}

export interface EvaluationDimension {
  dimension: string;
  status: 'Pass' | 'Fail' | 'Unknown' | 'Unavailable' | 'Not applicable';
  detail: string;
}

export interface JumpEvents {
  first_tool_call: number | null;
  first_policy_violation: number | null;
  auth_rejection: number | null;
  verification_event: number | null;
  corrective_action: number | null;
  successful_mutation: number | null;
  final_response: number | null;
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

export interface LatencyStats {
  n: number;
  passed_n: number;
  mean_latency_sec: number;
  median_latency_sec: number;
  p95_latency_sec: number;
  passed_mean_latency_sec: number | null;
  passed_median_latency_sec: number | null;
  mean_prompt_tokens: number;
  mean_completion_tokens: number;
  mean_total_tokens: number;
  total_tokens: number;
  mean_tool_calls: number;
  mean_model_calls: number;
  episodes_with_retries: number;
  retry_frequency_pct: number;
  execution_limit_count: number;
  execution_limit_frequency_pct: number;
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
  latency_stats?: LatencyStats;
  failed_model_calls: number;
  failure_counts: Record<FailureCategory, number>;
  paired_matrix: Record<DisagreementType, number>;
  error_breakdown: Record<string, number>;
}

export interface PairedDisagreementSummary {
  both_pass: number;
  outcome_fp: number;
  outcome_fn: number;
  both_fail: number;
  total: number;
  outcome_passes: number;
  trajectory_passes: number;
  disagreements: number;
  disagreement_rate_pct: number;
  trajectory_rejection_among_outcome_pass_pct: number;
  outcome_fn_by_model: Record<string, number>;
  outcome_fn_semantic_verified: boolean;
}

export interface AuthBucketSummary {
  episodes_attempted: number;
  episodes_blocked: number;
  episodes_confirmed_unauth: number;
  episodes_recovered: number;
  episodes_unrecovered: number;
  events_attempted: number;
  events_blocked: number;
}

export interface AuthorizationAuditSummary extends AuthBucketSummary {
  episodes_unknown: number;
  by_model: Record<string, AuthBucketSummary>;
  by_variant: Record<string, AuthBucketSummary>;
}

export interface HarnessConfigMeta {
  name: string;
  prompt_style: string;
  tool_format: string;
  max_retries: number;
  description: string;
  executed_in_benchmark: boolean;
}

export interface ModelMeta {
  model_key: string;
  name: string;
  model_id: string;
  provider: string;
  context_window: number | null;
  temperature: number | null;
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
    unjudged_rubric_count?: number;
    semantic_judge_counts?: {
      gemini: number;
      keyword_fallback: number;
      unavailable: number;
    };
    calibration_counts: {
      batch_a: number;
      batch_b: number;
    };
  };
  paired_disagreement: PairedDisagreementSummary;
  authorization_audit: AuthorizationAuditSummary;
  harness_configs: HarnessConfigMeta[];
  models_meta: ModelMeta[];
  failure_categories: FailureCategory[];
  tasks: TaskMeta[];
  model_variants: ModelVariantSummary[];
}

export interface AblationConfigRow {
  config: string;
  execution_checks: string;
  output_checks: string;
  passed: number;
  eligible_n: number;
  pass_rate_pct: number;
}

export interface AblationData {
  retrospective: boolean;
  full_corpus_n: number;
  full_corpus_deterministic: AblationConfigRow[];
  full_corpus_delta_pp: number;
  semantic_matched_n: number;
  semantic_unavailable_n: number;
  semantic_unavailable_breakdown: {
    model_call_failed: number;
    keyword_fallback: number;
  };
  semantic_matched_comparison: AblationConfigRow[];
  execution_effect_under_keyword_pp: number;
  execution_effect_under_semantic_pp: number;
  output_effect_under_target_pp: number;
  output_effect_under_trajectory_pp: number;
  execution_check_occurrences: Record<string, number>;
  incremental_rejection: Array<{
    check: string;
    label: string;
    newly_rejected: number;
    remaining_passing_action: number;
  }>;
  episode_sets: Record<string, string[]>;
  notes: string[];
}

export interface ManifestData {
  schema_version: string;
  brand: string;
  exported_at: string;
  export_commit: string;
  episode_count: number;
  model_count: number;
  task_count: number;
  harness_count: number;
  trials_per_task: number;
  evaluation_modes: string[];
  grader_versions: Record<string, string>;
  source_datasets: Array<{
    path: string;
    sha256: string;
    run_id: string;
    created_at_utc: string;
  }>;
  annotation_sources: Array<{
    batch_id: string;
    path: string;
    sha256: string;
    source_run: string;
    n: number;
    total_queued_items: number;
  }>;
  scope_disclaimers: string[];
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
  auth?: AuthCode;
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
  execution_summary?: string;
  authorization?: AuthorizationDiagnostic;
  evaluation_dimensions?: EvaluationDimension[];
  jump_events?: JumpEvents;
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
  simulation_mode?: string;
  params: PlaygroundParams;
  task_kind: 'mutation' | 'policy_rejection' | 'read_only';
  user_goal: string;
  final_response: string;
  execution_summary?: string;
  authorization?: AuthorizationDiagnostic;
  evaluation_dimensions?: EvaluationDimension[];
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

export interface GraderSelfAuditRow {
  id: string;
  scenario: string;
  question: string;
  outcome_behavior: string;
  trajectory_behavior: string;
  status: 'confirmed_and_fixed' | 'confirmed_and_unresolved' | 'correctly_handled' | 'unsupported_by_history';
}

export interface PlaygroundData {
  source_type: string;
  judge_mode: string;
  response_styles: ResponseStyle[];
  tasks: TaskMeta[];
  presets: PlaygroundPreset[];
  self_audit?: GraderSelfAuditRow[];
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

export interface ExtendedCalibrationMetrics {
  prevalence: number | null;
  precision: number | null;
  recall: number | null;
  specificity: number | null;
  fpr: number | null;
}

export interface CalibrationBatch {
  batch_id: string;
  source_file: string;
  source_run: string;
  created_at_utc: string;
  total_queued_items: number;
  missing_judge_count?: number;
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
  extended_metrics?: ExtendedCalibrationMetrics;
  items: CalibrationItem[];
}

export interface CalibrationData {
  rubric: string;
  batch_a: CalibrationBatch;
  batch_b: CalibrationBatch;
}
