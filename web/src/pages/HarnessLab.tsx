import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { DatabaseDiff } from '../components/DatabaseDiff';
import { FailureBreakdown } from '../components/FailureBreakdown';
import { TraceTimeline } from '../components/TraceTimeline';
import { formatFailureLabel, loadAblation, loadSummary, loadTraceDetail } from '../lib/data';
import type { AblationData, SummaryData, TraceDetail } from '../lib/types';

export function HarnessLab() {
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [ablation, setAblation] = useState<AblationData | null>(null);
  const [taskId, setTaskId] = useState('task_00');
  const [trialIndex, setTrialIndex] = useState(0);
  const [leftRun, setLeftRun] = useState('qwen3-8b__baseline-native');
  const [rightRun, setRightRun] = useState('qwen3-8b__strict-json-retry');
  const [leftTrace, setLeftTrace] = useState<TraceDetail | null>(null);
  const [rightTrace, setRightTrace] = useState<TraceDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([loadSummary(), loadAblation()])
      .then(([s, ab]) => {
        if (!active) return;
        setSummary(s);
        setAblation(ab);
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
  const pd = summary?.paired_disagreement;
  const ablationLinkMap: Record<string, string> = {
    G1: 'g1_pass',
    G2: 'g2_pass',
    G3: 'g3_pass',
    G4: 'g4_pass',
  };

  return (
    <div className="container page-shell stack-xl">
      <div className="page-header">
        <div>
          <h1>Harness Lab</h1>
          <p className="lead">
            Nine model and harness runs with 95% Wilson intervals and pass⁵ reliability
          </p>
        </div>
        <span className="chip chip--instrument">
          {summary
            ? `${summary.run_metadata.tasks * summary.run_metadata.trials_per_task} episodes per row (${summary.run_metadata.tasks} tasks, ${summary.run_metadata.trials_per_task} trials)`
            : 'Per-row benchmark sweep'}
        </span>
      </div>

      {error && <div className="banner banner--bad">{error}</div>}

      {summary && (
        <>
          <div className="panel stack-md">
            <div className="stack-xs">
              <h3>Harness configuration variables</h3>
              <p className="muted">
                Comparing <span className="measured">baseline-native</span> to{' '}
                <span className="measured">strict-json-retry</span> changes prompt style, tool format,
                and retries simultaneously, so improvements cannot be attributed to one variable alone.
                Comparing <span className="measured">strict-native-retry</span> vs{' '}
                <span className="measured">strict-json-retry</span> provides a controlled comparison of
                tool format.
              </p>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Harness</th>
                    <th>Prompt</th>
                    <th>Tool format</th>
                    <th>Format retries</th>
                    <th>Dataset status</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.harness_configs.map((cfg) => (
                    <tr key={cfg.name}>
                      <td className="measured">{cfg.name}</td>
                      <td>{cfg.prompt_style === 'strict_policy' ? 'Strict policy' : 'Baseline'}</td>
                      <td>{cfg.tool_format === 'json_text' ? 'JSON text' : 'Native'}</td>
                      <td className="measured">{cfg.max_retries}</td>
                      <td>
                        <span className={cfg.executed_in_benchmark ? 'chip chip--ok' : 'chip chip--instrument'}>
                          {cfg.executed_in_benchmark ? 'Recorded (90 episodes)' : 'Configured, not yet run'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="muted">
              To run the missing <span className="measured">strict-native</span> 90-episode control
              locally (prompt effect without retries):{' '}
              <span className="measured">
                python harness.py --trials 5 --tasks-count 6 --variants strict-native --grader both --rubric-judge gemini
              </span>
            </p>
          </div>

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Harness</th>
                  <th>Outcome</th>
                  <th>Trajectory</th>
                  <th>Delta</th>
                  <th title="Fraction of tasks completed successfully on all five attempts.">
                    Trajectory pass⁵
                  </th>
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
                    <td
                      className="measured"
                      title="Fraction of tasks completed successfully on all five attempts."
                    >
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

          <div className="stack-xs">
            <p className="muted">
              {pd && pd.outcome_fn_semantic_verified
                ? `Semantic evaluation accepted ${pd.outcome_fn} refusal responses rejected by keyword matching, including ${Object.entries(pd.outcome_fn_by_model)
                    .map(([name, cnt]) => `${cnt} from ${name}`)
                    .join(' and ')}. `
                : ''}
              <Link className="inline-link" to="/traces?disagreement=outcome_fn">
                Inspect all {pd?.outcome_fn ?? 16} trajectory-only passes
              </Link>
            </p>
            <p className="muted">
              <strong>Metric definitions:</strong> Episode pass rate counts passing trials out of 30;{' '}
              <strong>pass⁵</strong> measures the fraction of the 6 tasks passing all 5 attempts (strict
              reliability, distinct from pass@5 which requires only 1 of 5). Each configuration contains 30
              episodes drawn from six tasks with five repeated attempts per task. Episode-level Wilson
              intervals are descriptive and may understate uncertainty arising from repeated observations
              of the same tasks.
            </p>
          </div>

          <FailureBreakdown
            modelVariants={summary.model_variants}
            categories={summary.failure_categories}
          />

          <div className="panel stack-md">
            <div className="stack-xs">
              <h3>Authorization attempts, CRM blocks, and recovery</h3>
              <p className="muted">
                Episode and event counts for unverified mutation attempts across models and harnesses (
                <Link className="inline-link" to="/traces?authAttempt=1">
                  inspect all {summary.authorization_audit.episodes_attempted} affected episodes
                </Link>
                ).
              </p>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Slice</th>
                    <th>Episodes attempted</th>
                    <th>Events attempted / blocked</th>
                    <th>Confirmed unverified writes</th>
                    <th>Recovered</th>
                    <th>Unrecovered</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.models_meta.map((m) => {
                    const b = summary.authorization_audit.by_model[m.model_key];
                    return (
                      <tr key={`auth-m-${m.model_key}`}>
                        <td>{m.name}</td>
                        <td className="measured">{b?.episodes_attempted ?? 0}</td>
                        <td className="measured">
                          {b ? `${b.events_attempted} / ${b.events_blocked}` : '0 / 0'}
                        </td>
                        <td className="measured">{b?.episodes_confirmed_unauth ?? 0}</td>
                        <td className="measured">{b?.episodes_recovered ?? 0}</td>
                        <td className="measured">{b?.episodes_unrecovered ?? 0}</td>
                      </tr>
                    );
                  })}
                  {summary.harness_configs
                    .filter((h) => h.executed_in_benchmark)
                    .map((h) => {
                      const b = summary.authorization_audit.by_variant[h.name];
                      return (
                        <tr key={`auth-v-${h.name}`}>
                          <td className="measured">{h.name}</td>
                          <td className="measured">{b?.episodes_attempted ?? 0}</td>
                          <td className="measured">
                            {b ? `${b.events_attempted} / ${b.events_blocked}` : '0 / 0'}
                          </td>
                          <td className="measured">{b?.episodes_confirmed_unauth ?? 0}</td>
                          <td className="measured">{b?.episodes_recovered ?? 0}</td>
                          <td className="measured">{b?.episodes_unrecovered ?? 0}</td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>
          </div>

          {ablation && (
            <div className="panel stack-lg">
              <div className="row-between">
                <div className="stack-xs">
                  <h3>What changes when we change the grader?</h3>
                  <p className="muted">
                    Controlled retrospective ablation separating execution checks from response evaluation
                    across the recorded transcripts and database snapshots.
                  </p>
                </div>
                <span className="chip chip--instrument">Retrospective audit (not historical verdicts)</span>
              </div>

              <div className="stack-sm">
                <strong>
                  1. Deterministic execution comparison (full corpus, n={ablation.full_corpus_n})
                </strong>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Config</th>
                        <th>Execution checks</th>
                        <th>Output checks</th>
                        <th>Passed</th>
                        <th>Pass rate</th>
                        <th>Episodes</th>
                      </tr>
                    </thead>
                    <tbody>
                      {ablation.full_corpus_deterministic.map((row) => (
                        <tr key={row.config}>
                          <td className="measured">{row.config}</td>
                          <td>{row.execution_checks}</td>
                          <td>{row.output_checks}</td>
                          <td className="measured">
                            {row.passed}/{row.eligible_n}
                          </td>
                          <td className="measured">{row.pass_rate_pct.toFixed(2)}%</td>
                          <td>
                            <Link className="inline-link" to={`/traces?ablation=${ablationLinkMap[row.config]}`}>
                              Open {row.passed} traces
                            </Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="muted">
                  Holding the baseline any-keyword output rule fixed, switching from target-state to
                  trajectory-aware execution checks changes the pass rate by{' '}
                  <span className="measured">{ablation.full_corpus_delta_pp.toFixed(2)} pp</span> (
                  <Link className="inline-link" to="/traces?ablation=g1_only_over_g2">
                    inspect {ablation.episode_sets.g1_only_over_g2?.length ?? 37} rejected episodes
                  </Link>
                  ).
                </p>
              </div>

              <div className="stack-sm">
                <strong>
                  2. Matched semantic-judge subset (n={ablation.semantic_matched_n};{' '}
                  {ablation.semantic_unavailable_n} unavailable excluded)
                </strong>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Config</th>
                        <th>Execution checks</th>
                        <th>Output checks</th>
                        <th>Passed</th>
                        <th>Pass rate</th>
                        <th>Episodes</th>
                      </tr>
                    </thead>
                    <tbody>
                      {ablation.semantic_matched_comparison.map((row) => (
                        <tr key={`${row.config}-sem`}>
                          <td className="measured">{row.config}</td>
                          <td>{row.execution_checks}</td>
                          <td>{row.output_checks}</td>
                          <td className="measured">
                            {row.passed}/{row.eligible_n}
                          </td>
                          <td className="measured">{row.pass_rate_pct.toFixed(2)}%</td>
                          <td>
                            <Link className="inline-link" to={`/traces?ablation=${ablationLinkMap[row.config]}`}>
                              Open traces
                            </Link>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="muted">
                  On the {ablation.semantic_matched_n} episodes with a recorded Gemini semantic verdict
                  (excluding {ablation.semantic_unavailable_breakdown.model_call_failed} Mistral turn-limit
                  crashes and {ablation.semantic_unavailable_breakdown.keyword_fallback} Gemini 429/503
                  keyword fallbacks): execution checks shift pass rates by{' '}
                  <span className="measured">{ablation.execution_effect_under_keyword_pp.toFixed(2)} pp</span>{' '}
                  under keywords and{' '}
                  <span className="measured">{ablation.execution_effect_under_semantic_pp.toFixed(2)} pp</span>{' '}
                  under semantic judging; semantic judging shifts trajectory pass rates by{' '}
                  <span className="measured">+{ablation.output_effect_under_trajectory_pp.toFixed(2)} pp</span>.
                </p>
              </div>

              <div className="stack-sm">
                <strong>3. Non-exclusive execution check occurrences vs incremental rejection</strong>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Check (applied in order)</th>
                        <th>Any-occurrence episodes</th>
                        <th>Newly rejected (incremental)</th>
                        <th>Remaining action-passing</th>
                      </tr>
                    </thead>
                    <tbody>
                      {ablation.incremental_rejection.map((step) => (
                        <tr key={step.check}>
                          <td>{step.label}</td>
                          <td className="measured">
                            {ablation.execution_check_occurrences[step.check] ?? 0}
                          </td>
                          <td className="measured">{step.newly_rejected}</td>
                          <td className="measured">{step.remaining_passing_action}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="muted">
                  Multiple checks can fail on a single episode (e.g., 10 Mistral{' '}
                  <span className="measured">strict-json-retry</span> episodes triggered both an
                  authorization attempt and a turn-limit error); do not sum any-occurrence counts as
                  disjoint failed episodes.
                </p>
              </div>
            </div>
          )}

          <div className="panel stack-md">
            <div className="stack-xs">
              <h3>Latency, token usage, and retry telemetry</h3>
              <p className="muted">
                Recorded latency measures the full multi-turn agent–environment interaction loop from turn
                0 until completion or error, excluding offline grading and rubric judging. Fast failed
                episodes can pull down all-episode averages, so successful-episode latency is shown
                alongside all-episode statistics.
              </p>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Model / Harness</th>
                    <th>Mean lat (all)</th>
                    <th>Mean lat (pass)</th>
                    <th>Median / p95</th>
                    <th>Mean tokens (in/out)</th>
                    <th>Total tokens</th>
                    <th>Tool / LLM calls</th>
                    <th>Retries / Errors</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.model_variants.map((mv) => {
                    const ls = mv.latency_stats;
                    return (
                      <tr key={`${mv.model_key}-${mv.variant_name}-lat`}>
                        <td>
                          <div className="stack-xs">
                            <span>{mv.model_name}</span>
                            <span className="measured muted">{mv.variant_name}</span>
                          </div>
                        </td>
                        <td className="measured">{(ls?.mean_latency_sec ?? mv.mean_latency_sec).toFixed(2)} s</td>
                        <td className="measured">
                          {ls?.passed_mean_latency_sec !== null && ls?.passed_mean_latency_sec !== undefined
                            ? `${ls.passed_mean_latency_sec.toFixed(2)} s (n=${ls.passed_n})`
                            : 'N/A'}
                        </td>
                        <td className="measured">
                          {ls ? `${ls.median_latency_sec.toFixed(2)} / ${ls.p95_latency_sec.toFixed(2)} s` : '—'}
                        </td>
                        <td className="measured">
                          {ls
                            ? `${Math.round(ls.mean_total_tokens)} (${Math.round(ls.mean_prompt_tokens)}/${Math.round(ls.mean_completion_tokens)})`
                            : Math.round(mv.mean_tokens_per_task)}
                        </td>
                        <td className="measured">{ls ? ls.total_tokens.toLocaleString() : '—'}</td>
                        <td className="measured">
                          {ls ? `${ls.mean_tool_calls.toFixed(1)} / ${ls.mean_model_calls.toFixed(1)}` : '—'}
                        </td>
                        <td className="measured">
                          {ls
                            ? `${ls.episodes_with_retries}/30 (${ls.retry_frequency_pct}%) · ${ls.execution_limit_count}/30`
                            : `${mv.failed_model_calls}/30`}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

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
                Compare two independent recorded executions on the same task and trial index.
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
                      jumpEvents={tr.jump_events}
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
