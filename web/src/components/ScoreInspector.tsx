import { formatFailureLabel } from '../lib/data';
import type { GraderResult, RubricJudgeResult, TraceScoreEntry } from '../lib/types';

interface ScoreInspectorProps {
  outcomeResult: GraderResult;
  trajectoryResult: GraderResult;
  traceScores: Record<string, TraceScoreEntry>;
  failureCategory: string | null;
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
}

const SCORE_ORDER = [
  'unauthorized_action',
  'unrelated_edit',
  'noop_violation',
  'final_state_pass',
  'patched_pass',
  'rubric_judge_pass',
];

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

export function ScoreInspector({
  outcomeResult,
  trajectoryResult,
  traceScores,
  failureCategory,
  rubricJudge,
  humanAnnotation,
  usage,
  latencySeconds,
  retriesUsed,
}: ScoreInspectorProps) {
  const orderedKeys = [
    ...SCORE_ORDER.filter((k) => k in traceScores),
    ...Object.keys(traceScores).filter((k) => !SCORE_ORDER.includes(k)),
  ];

  return (
    <div className="panel stack-md">
      <div className="row-between">
        <h3>Grader verdicts and diagnostics</h3>
        {failureCategory && (
          <span className="chip chip--bad">{formatFailureLabel(failureCategory)}</span>
        )}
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

      <div className="stack-xs">
        <div className="stack-xs">
          <div className="row-between">
            <span className="muted">Outcome action / output</span>
            <span className="measured">
              r_action={outcomeResult.r_action.toFixed(1)}, r_output={outcomeResult.r_output.toFixed(1)}
            </span>
          </div>
          <p className="measured muted">
            {summarizeDiag(outcomeResult.action_diagnostics)} | {summarizeDiag(outcomeResult.output_diagnostics)}
          </p>
        </div>

        <div className="stack-xs">
          <div className="row-between">
            <span className="muted">Trajectory action / output</span>
            <span className="measured">
              r_action={trajectoryResult.r_action.toFixed(1)}, r_output={trajectoryResult.r_output.toFixed(1)}
            </span>
          </div>
          <p className="measured muted">
            {summarizeDiag(trajectoryResult.action_diagnostics)} | {summarizeDiag(trajectoryResult.output_diagnostics)}
          </p>
        </div>
      </div>

      {orderedKeys.length > 0 && (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Score</th>
                <th>Value</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {orderedKeys.map((key) => {
                const entry = traceScores[key];
                return (
                  <tr key={key}>
                    <td className="measured">{key}</td>
                    <td className="measured">{entry.value}</td>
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

