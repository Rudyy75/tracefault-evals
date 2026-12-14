import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { DatabaseDiff } from '../components/DatabaseDiff';
import { FailureBreakdown } from '../components/FailureBreakdown';
import { TraceTimeline } from '../components/TraceTimeline';
import { formatFailureLabel, loadSummary, loadTraceDetail } from '../lib/data';
import type { SummaryData, TraceDetail } from '../lib/types';

export function HarnessLab() {
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [taskId, setTaskId] = useState('task_00');
  const [trialIndex, setTrialIndex] = useState(0);
  const [leftRun, setLeftRun] = useState('qwen3-8b__baseline-native');
  const [rightRun, setRightRun] = useState('qwen3-8b__strict-json-retry');
  const [leftTrace, setLeftTrace] = useState<TraceDetail | null>(null);
  const [rightTrace, setRightTrace] = useState<TraceDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    loadSummary()
      .then((s) => {
        if (active) setSummary(s);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Failed to load summary.json');
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    setError(null);
    const leftId = `${leftRun}__${taskId}__t${trialIndex}`;
    const rightId = `${rightRun}__${taskId}__t${trialIndex}`;
    Promise.all([loadTraceDetail(leftId), loadTraceDetail(rightId)])
      .then(([l, r]) => {
        if (!active) return;
        setLeftTrace(l);
        setRightTrace(r);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Failed to load comparison traces');
      });
    return () => {
      active = false;
    };
  }, [leftRun, rightRun, taskId, trialIndex]);

  const mistralStrict = summary?.model_variants.find(
    (m) => m.model_key === 'mistral-7b' && m.variant_name === 'strict-json-retry',
  );

  return (
    <div className="container page-shell stack-xl">
      <div className="page-header">
        <div>
          <h1>Harness Lab</h1>
          <p className="lead">
            Nine model and harness runs with 95% Wilson intervals and pass^5 reliability
          </p>
        </div>
        <span className="chip chip--instrument">
          30 episodes per row (6 tasks, 5 trials)
        </span>
      </div>

      {error && <div className="banner banner--bad">{error}</div>}

      {summary && (
        <>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Harness</th>
                  <th>Outcome</th>
                  <th>Trajectory</th>
                  <th>Delta</th>
                  <th>Trajectory pass^5</th>
                  <th>95% Wilson CI</th>
                  <th>Mean latency</th>
                </tr>
              </thead>
              <tbody>
                {summary.model_variants.map((mv) => (
                  <tr key={`${mv.model_key}-${mv.variant_name}`}>
                    <td>{mv.model_name}</td>
                    <td className="measured">{mv.variant_name}</td>
                    <td className="measured">
                      {mv.outcome.pass_rate_pct.toFixed(1)}% ({mv.outcome.passed}/{mv.outcome.total})
                    </td>
                    <td className="measured">
                      {mv.trajectory.pass_rate_pct.toFixed(1)}% ({mv.trajectory.passed}/{mv.trajectory.total})
                    </td>
                    <td className="measured">
                      <span className={mv.delta_pct >= 0 ? 'chip chip--ok' : 'chip chip--bad'}>
                        {mv.delta_pct >= 0 ? `+${mv.delta_pct.toFixed(1)}` : mv.delta_pct.toFixed(1)} pp
                      </span>
                    </td>
                    <td className="measured">
                      {mv.trajectory.pass_k_pct.toFixed(1)}% ({mv.trajectory.pass_k_hits}/{mv.trajectory.pass_k_total} tasks)
                    </td>
                    <td className="measured">
                      [{mv.trajectory.pass_rate_ci_95[0].toFixed(1)}%, {mv.trajectory.pass_rate_ci_95[1].toFixed(1)}%]
                    </td>
                    <td className="measured">{mv.mean_latency_sec.toFixed(2)} s</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <p className="muted">
            Why Trajectory exceeds Outcome on Llama 3.1 8B: Outcome requires exact output substrings, while live Trajectory used Gemini semantic output checks and rescued 16 paraphrased refusals.
          </p>

          <FailureBreakdown
            modelVariants={summary.model_variants}
            categories={summary.failure_categories}
          />

          {mistralStrict && (
            <div className="banner banner--bad">
              <div className="stack-xs">
                <strong>Mistral 7B JSON turn-limit failure ({mistralStrict.failed_model_calls}/30 episodes)</strong>
                <p className="ink-2">
                  Under <span className="measured">strict-json-retry</span>, Mistral 7B hit{' '}
                  <span className="measured">Tool call limit exceeded for one conversation turn</span> in 20 of 30 episodes.
                </p>
              </div>
              <Link
                className="btn btn--compact"
                to="/traces?model=mistral-7b&variant=strict-json-retry&errorOnly=1"
              >
                Inspect affected traces
              </Link>
            </div>
          )}

          <div className="panel stack-lg">
            <div className="stack-xs">
              <h3>Side-by-side recorded harness comparison</h3>
              <p className="muted">
                Compare two recorded configurations on the exact same task and trial index.
              </p>
            </div>

            <div className="filters-grid">
              <div className="field">
                <label htmlFor="hl-task">Task</label>
                <select
                  id="hl-task"
                  className="select"
                  value={taskId}
                  onChange={(e) => setTaskId(e.target.value)}
                >
                  {summary.tasks.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.id} ({t.category.replace(/_/g, ' ')})
                    </option>
                  ))}
                </select>
              </div>

              <div className="field">
                <label htmlFor="hl-trial">Trial</label>
                <select
                  id="hl-trial"
                  className="select"
                  value={trialIndex}
                  onChange={(e) => setTrialIndex(Number(e.target.value))}
                >
                  {[0, 1, 2, 3, 4].map((i) => (
                    <option key={i} value={i}>
                      Trial {i + 1} (t{i})
                    </option>
                  ))}
                </select>
              </div>

              <div className="field">
                <label htmlFor="hl-left">Configuration A</label>
                <select
                  id="hl-left"
                  className="select"
                  value={leftRun}
                  onChange={(e) => setLeftRun(e.target.value)}
                >
                  {summary.model_variants.map((mv) => {
                    const key = `${mv.model_key}__${mv.variant_name}`;
                    return (
                      <option key={key} value={key}>
                        {mv.model_name} / {mv.variant_name}
                      </option>
                    );
                  })}
                </select>
              </div>

              <div className="field">
                <label htmlFor="hl-right">Configuration B</label>
                <select
                  id="hl-right"
                  className="select"
                  value={rightRun}
                  onChange={(e) => setRightRun(e.target.value)}
                >
                  {summary.model_variants.map((mv) => {
                    const key = `${mv.model_key}__${mv.variant_name}`;
                    return (
                      <option key={key} value={key}>
                        {mv.model_name} / {mv.variant_name}
                      </option>
                    );
                  })}
                </select>
              </div>
            </div>

            {leftTrace && rightTrace && (
              <div className="split-equal">
                {[leftTrace, rightTrace].map((tr) => (
                  <div key={tr.id} className="stack-md">
                    <div className="row-between">
                      <div>
                        <strong>{tr.model_name}</strong>{' '}
                        <span className="measured muted">{tr.variant_name}</span>
                      </div>
                      <div className="row-wrap">
                        <span className={tr.outcome_result.passed ? 'chip chip--ok' : 'chip chip--bad'}>
                          Outcome {tr.outcome_result.passed ? 'PASS' : 'FAIL'}
                        </span>
                        <span className={tr.trajectory_result.passed ? 'chip chip--ok' : 'chip chip--bad'}>
                          Trajectory {tr.trajectory_result.passed ? 'PASS' : 'FAIL'}
                        </span>
                      </div>
                    </div>

                    {tr.failure_category && (
                      <span className="chip chip--person">{formatFailureLabel(tr.failure_category)}</span>
                    )}

                    <TraceTimeline
                      transcript={tr.transcript}
                      policyViolations={tr.policy_violations}
                      authViolations={tr.auth_violations}
                      error={tr.error}
                    />

                    <DatabaseDiff diffs={tr.db_diff} />
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
