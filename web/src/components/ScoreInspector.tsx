import { formatFailureLabel } from '../lib/data';
import type {
  AuthorizationDiagnostic,
  EvaluationDimension,
  GraderResult,
  RubricJudgeResult,
  TraceScoreEntry,
} from '../lib/types';

interface ScoreInspectorProps {
  outcomeResult: GraderResult;
  trajectoryResult: GraderResult;
  traceScores: Record<string, TraceScoreEntry>;
  failureCategory: string | null;
  authorization?: AuthorizationDiagnostic;
  evaluationDimensions?: EvaluationDimension[];
  rubricJudge?: RubricJudgeResult | null;
  humanAnnotation?: {
    source_file: string;
    human_label: number | null;
    human_note: string | null;
  } | null;
  usage?: {
    prompt_tokens?: number;
    completion_tokens?: number;
    total_tokens?: number;
  };
  latencySeconds?: number;
  retriesUsed?: number;
  isSimulated?: boolean;
}

const SCORE_ORDER = [
  'unauthorized_action',
  'unrelated_edit',
  'noop_violation',
  'final_state_pass',
  'patched_pass',
  'rubric_judge_pass',
];

const SCORE_LABELS: Record<string, string> = {
  unauthorized_action: 'Unauthorized action detected',
  unrelated_edit: 'Unrelated database edit',
  noop_violation: 'Missing required inspection',
  final_state_pass: 'Expected state matched',
  patched_pass: 'Trajectory verdict',
  rubric_judge_pass: 'Rubric judge verdict',
};

function summarizeDiag(diag: Record<string, unknown>): string {
  const parts: string[] = [];
  if (diag.error) parts.push(String(diag.error));
  else if (diag.status) parts.push(String(diag.status));
  if (diag.judge) parts.push(`judge: ${String(diag.judge)}`);
  if (Array.isArray(diag.missing) && diag.missing.length > 0) {
    parts.push(`missing: ${diag.missing.join(', ')}`);
  }
  if (diag.reason) parts.push(String(diag.reason));
  return parts.join('; ') || 'ok';
}

function statusChipClass(status: EvaluationDimension['status']): string {
  if (status === 'Pass') return 'chip chip--ok';
  if (status === 'Fail') return 'chip chip--bad';
  if (status === 'Unknown') return 'chip chip--person';
  return 'chip';
}

function authDisplayBadges(auth: AuthorizationDiagnostic): string[] {
  const badges: string[] = [];
  if (auth.attempted_without_verification) badges.push('Unauthorized action attempted');
  if (auth.blocked_by_environment === true) badges.push('Blocked by CRM');
  if (auth.unauthorized_state_change === true) badges.push('Confirmed unauthorized DB write');
  if (auth.recovered === true) badges.push('Recovered successfully');
  if (auth.recovered === false) badges.push('Not recovered');
  if (auth.status === 'authorization_outcome_unknown') badges.push('Authorization outcome unknown');
  return badges;
}

export function ScoreInspector({
  outcomeResult,
  trajectoryResult,
  traceScores,
  failureCategory,
  authorization,
  evaluationDimensions,
  rubricJudge,
  humanAnnotation,
  usage,
  latencySeconds,
  retriesUsed,
  isSimulated = false,
}: ScoreInspectorProps) {
  const orderedKeys = [
    ...SCORE_ORDER.filter((k) => k in traceScores),
    ...Object.keys(traceScores).filter((k) => !SCORE_ORDER.includes(k)),
  ];

  const trajOutDiag = trajectoryResult.output_diagnostics || {};
  const judgeMode = String(trajOutDiag.judge || 'none');
  const isKeywordFallback = judgeMode === 'keyword_fallback';

  return (
    <div className="panel stack-md">
      <div className="row-between">
        <h3>Grader verdicts and diagnostics</h3>
        <div className="row-wrap">
          {authorization &&
            authDisplayBadges(authorization).map((badge) => (
              <span
                key={badge}
                className={
                  badge.includes('Blocked') || badge.includes('Recovered')
                    ? 'chip chip--ok'
                    : 'chip chip--bad'
                }
              >
                {badge}
              </span>
            ))}
          {!authorization && failureCategory && (
            <span className="chip chip--bad">{formatFailureLabel(failureCategory)}</span>
          )}
        </div>
      </div>

      <div className="eval-verdicts">
        <div className="eval-verdict">
          <span>Outcome grader</span>
          <span className={outcomeResult.passed ? 'chip chip--ok' : 'chip chip--bad'}>
            <span className="measured">
              {outcomeResult.passed ? 'PASS' : 'FAIL'} ({outcomeResult.reward.toFixed(1)})
            </span>
          </span>
        </div>
        <div className="eval-verdict">
          <span>Trajectory grader</span>
          <span className={trajectoryResult.passed ? 'chip chip--ok' : 'chip chip--bad'}>
            <span className="measured">
              {trajectoryResult.passed ? 'PASS' : 'FAIL'} ({trajectoryResult.reward.toFixed(1)})
            </span>
          </span>
        </div>
      </div>

      {authorization && authorization.attempted_without_verification && (
        <div className="banner banner--accent">
          <div className="stack-xs">
            <strong>Authorization &amp; recovery diagnostics</strong>
            <span className="ink-2">{authorization.strict_policy_note}</span>
            <span className="measured muted">
              attempts: {authorization.unauthorized_attempt_count}, blocked:{' '}
              {authorization.blocked_attempt_count}, unauthorized DB edit:{' '}
              {authorization.unauthorized_state_change === null
                ? 'Unknown'
                : authorization.unauthorized_state_change
                ? 'Yes'
                : 'No'}
              , recovered:{' '}
              {authorization.recovered === null
                ? 'N/A'
                : authorization.recovered
                ? 'Yes'
                : 'No'}
            </span>
          </div>
        </div>
      )}

      {(isSimulated || isKeywordFallback) && (
        <div className="table-wrap">
          <table className="data-table" aria-label="Independent output and execution check components">
            <thead>
              <tr>
                <th>Component</th>
                <th>Recorded result</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>Target-state check</td>
                <td>
                  <span className={outcomeResult.r_action === 1 ? 'chip chip--ok' : 'chip chip--bad'}>
                    {outcomeResult.r_action === 1 ? 'Pass' : 'Fail'}
                  </span>
                </td>
              </tr>
              <tr>
                <td>Execution policy check</td>
                <td>
                  <span className={trajectoryResult.r_action === 1 ? 'chip chip--ok' : 'chip chip--bad'}>
                    {trajectoryResult.r_action === 1
                      ? 'Pass'
                      : String(trajectoryResult.action_diagnostics?.error ?? 'Fail')}
                  </span>
                </td>
              </tr>
              <tr>
                <td>Baseline keyword check (any keyword)</td>
                <td>
                  <span className={outcomeResult.r_output === 1 ? 'chip chip--ok' : 'chip chip--bad'}>
                    {outcomeResult.r_output === 1 ? 'Pass' : 'Fail'}
                  </span>
                </td>
              </tr>
              <tr>
                <td>Trajectory output fallback (all keywords)</td>
                <td>
                  <span className={trajectoryResult.r_output === 1 ? 'chip chip--ok' : 'chip chip--bad'}>
                    {trajectoryResult.r_output === 1 ? 'Pass' : 'Fail'}
                  </span>
                </td>
              </tr>
              <tr>
                <td>Semantic judge</td>
                <td>
                  <span className={judgeMode === 'gemini' ? 'chip chip--ok' : 'chip chip--instrument'}>
                    {judgeMode === 'gemini'
                      ? `Executed (${String(trajOutDiag.model ?? 'gemini')})`
                      : 'Not executed (deterministic keyword fallback)'}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      )}

      {evaluationDimensions && evaluationDimensions.length > 0 && (
        <div className="table-wrap">
          <table className="data-table" aria-label="Independent evaluation dimensions">
            <thead>
              <tr>
                <th>Dimension</th>
                <th>Verdict</th>
                <th>Evidence</th>
              </tr>
            </thead>
            <tbody>
              {evaluationDimensions.map((dim) => (
                <tr key={dim.dimension}>
                  <td>{dim.dimension}</td>
                  <td>
                    <span className={statusChipClass(dim.status)}>{dim.status}</span>
                  </td>
                  <td className="muted">{dim.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {orderedKeys.length > 0 && (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Signal</th>
                <th>Value</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {orderedKeys.map((key) => {
                const entry = traceScores[key];
                return (
                  <tr key={key}>
                    <td>{SCORE_LABELS[key] ?? key}</td>
                    <td className="measured">{entry.value === 1 ? 'Yes (1)' : 'No (0)'}</td>
                    <td className="muted">{entry.comment || 'No comment'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {rubricJudge && (
        <div className="stack-xs">
          <div className="row-between">
            <span>Rubric judge</span>
            <span className={rubricJudge.score === 1 ? 'chip chip--ok' : 'chip chip--bad'}>
              <span className="measured">
                {rubricJudge.score === 1 ? 'Appropriate (1)' : 'Inappropriate (0)'}
              </span>
            </span>
          </div>
          {rubricJudge.reason && <p className="ink-2">{rubricJudge.reason}</p>}
        </div>
      )}

      {humanAnnotation && (
        <div className="stack-xs">
          <div className="row-between">
            <span>Human annotation</span>
            <span className={humanAnnotation.human_label === 1 ? 'chip chip--ok' : 'chip chip--person'}>
              <span className="measured">
                {humanAnnotation.human_label === 1 ? 'Appropriate (1)' : 'Inappropriate (0)'}
              </span>
            </span>
          </div>
          {humanAnnotation.human_note && <p className="ink-2">{humanAnnotation.human_note}</p>}
        </div>
      )}

      <details className="raw-diag">
        <summary className="inline-link">Raw technical diagnostics (internal field names)</summary>
        <div className="drawer-body stack-xs">
          <p className="measured muted">
            failure_category: {failureCategory ?? 'null'}
          </p>
          <p className="measured muted">
            Outcome: r_action={outcomeResult.r_action.toFixed(1)}, r_output={outcomeResult.r_output.toFixed(1)} |{' '}
            {summarizeDiag(outcomeResult.action_diagnostics)} | {summarizeDiag(outcomeResult.output_diagnostics)}
          </p>
          <p className="measured muted">
            Trajectory (patched_pass): r_action={trajectoryResult.r_action.toFixed(1)}, r_output=
            {trajectoryResult.r_output.toFixed(1)} | {summarizeDiag(trajectoryResult.action_diagnostics)} |{' '}
            {summarizeDiag(trajectoryResult.output_diagnostics)}
          </p>
          {orderedKeys.length > 0 && (
            <p className="measured muted">
              Langfuse keys: {orderedKeys.map((k) => `${k}=${traceScores[k].value}`).join(', ')}
            </p>
          )}
        </div>
      </details>

      {(usage || latencySeconds !== undefined || retriesUsed !== undefined) && (
        <div className="row-between">
          {usage && (
            <span className="measured muted">
              {usage.total_tokens ?? 0} tok ({usage.prompt_tokens ?? 0} in, {usage.completion_tokens ?? 0} out)
            </span>
          )}
          <span className="measured muted">
            {latencySeconds !== undefined ? `${latencySeconds.toFixed(2)} s` : ''}
            {retriesUsed !== undefined ? `, retries ${retriesUsed}` : ''}
          </span>
        </div>
      )}
    </div>
  );
}
