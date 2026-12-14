import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { DatabaseDiff } from '../components/DatabaseDiff';
import { ScoreInspector } from '../components/ScoreInspector';
import { TraceTimeline } from '../components/TraceTimeline';
import {
  DISAGREEMENT_LABELS,
  formatFailureLabel,
  loadTraceDetail,
  loadTraceIndex,
} from '../lib/data';
import type { TraceDetail, TraceIndexItem } from '../lib/types';

export function Traces() {
  const { traceId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();

  const [index, setIndex] = useState<TraceIndexItem[] | null>(null);
  const [detail, setDetail] = useState<TraceDetail | null>(null);
  const [counterfactual, setCounterfactual] = useState<TraceDetail | null>(null);
  const [showCounterfactual, setShowCounterfactual] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    let active = true;
    loadTraceIndex()
      .then((rows) => {
        if (active) setIndex(rows);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Failed to load trace index');
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    setError(null);
    setDetail(null);
    setCounterfactual(null);
    setShowCounterfactual(false);
    setCopied(false);
    if (!traceId) return () => { active = false; };
    loadTraceDetail(traceId)
      .then((d) => {
        if (active) setDetail(d);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Failed to load trace detail');
      });
    return () => {
      active = false;
    };
  }, [traceId]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

  const handleCompareCounterfactual = () => {
    if (!detail?.counterfactual_id) return;
    if (showCounterfactual) {
      setShowCounterfactual(false);
      return;
    }
    setShowCounterfactual(true);
    if (!counterfactual) {
      loadTraceDetail(detail.counterfactual_id)
        .then(setCounterfactual)
        .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load counterfactual trace'));
    }
  };

  const handleCopyLink = () => {
    if (typeof window === 'undefined' || !navigator.clipboard) return;
    navigator.clipboard
      .writeText(window.location.href)
      .then(() => {
        setCopied(true);
        if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
        copyTimerRef.current = window.setTimeout(() => setCopied(false), 2000);
      })
      .catch(() => {});
  };

  const modelFilter = searchParams.get('model') || 'all';
  const variantFilter = searchParams.get('variant') || 'all';
  const taskFilter = searchParams.get('task') || 'all';
  const failureFilter = searchParams.get('failure') || 'all';
  const outcomeFilter = searchParams.get('outcome') || 'all';
  const trajectoryFilter = searchParams.get('trajectory') || 'all';
  const judgeFilter = searchParams.get('judge') || 'all';
  const disagreementFilter = searchParams.get('disagreement') || 'all';
  const errorOnly = searchParams.get('errorOnly') === '1';
  const judgeDisagreedOnly = searchParams.get('judgeDisagreed') === '1';
  const searchQuery = searchParams.get('q') || '';

  const setFilter = (key: string, value: string) => {
    const next = new URLSearchParams(searchParams);
    if (!value || value === 'all' || value === '0') {
      next.delete(key);
    } else {
      next.set(key, value);
    }
    setSearchParams(next, { replace: true });
  };

  const resetFilters = () => {
    setSearchParams(new URLSearchParams(), { replace: true });
  };

  const quickCounts = useMemo(() => {
    if (!index) return { outcomeFp: 0, outcomeFn: 0, judgeDisagreed: 0, errors: 0, unjudged: 0 };
    return {
      outcomeFp: index.filter((r) => r.outcome_vs_trajectory === 'outcome_fp').length,
      outcomeFn: index.filter((r) => r.outcome_vs_trajectory === 'outcome_fn').length,
      judgeDisagreed: index.filter((r) => r.judge_disagreed_human).length,
      errors: index.filter((r) => r.has_error).length,
      unjudged: index.filter((r) => r.rubric_passed === null).length,
    };
  }, [index]);

  const filtered = useMemo(() => {
    if (!index) return [];
    const q = searchQuery.trim().toLowerCase();
    return index.filter((row) => {
      if (modelFilter !== 'all' && row.model_key !== modelFilter) return false;
      if (variantFilter !== 'all' && row.variant_name !== variantFilter) return false;
      if (taskFilter !== 'all' && row.task_id !== taskFilter) return false;
      if (failureFilter !== 'all' && row.failure_category !== failureFilter) return false;
      if (outcomeFilter === 'pass' && !row.outcome_pass) return false;
      if (outcomeFilter === 'fail' && row.outcome_pass) return false;
      if (trajectoryFilter === 'pass' && !row.trajectory_pass) return false;
      if (trajectoryFilter === 'fail' && row.trajectory_pass) return false;
      if (judgeFilter === 'pass' && row.rubric_passed !== true) return false;
      if (judgeFilter === 'fail' && row.rubric_passed !== false) return false;
      if (judgeFilter === 'none' && row.rubric_passed !== null) return false;
      if (disagreementFilter !== 'all' && row.outcome_vs_trajectory !== disagreementFilter) return false;
      if (errorOnly && !row.has_error) return false;
      if (judgeDisagreedOnly && !row.judge_disagreed_human) return false;
      if (q) {
        const hay = `${row.id} ${row.raw_trace_id} ${row.model_name} ${row.variant_name} ${row.task_id} ${row.category} ${row.failure_category || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [
    index,
    modelFilter,
    variantFilter,
    taskFilter,
    failureFilter,
    outcomeFilter,
    trajectoryFilter,
    judgeFilter,
    disagreementFilter,
    errorOnly,
    judgeDisagreedOnly,
    searchQuery,
  ]);

  if (traceId) {
    return (
      <div className="container page-shell stack-xl">
        <div className="page-header">
          <div className="stack-xs">
            <Link className="inline-link" to="/traces">
              Back to 270 traces
            </Link>
            <h1>{detail ? `${detail.model_name} on ${detail.task_id}` : 'Trace inspection'}</h1>
            <p className="lead">
              {detail
                ? `${detail.variant_name}, ${detail.category.replace(/_/g, ' ')}, trial ${detail.trial_index + 1}`
                : traceId}
            </p>
            <span className="measured muted">{traceId}</span>
          </div>
          <div className="row-wrap">
            <span className="chip chip--instrument">Recorded model execution</span>
            <button type="button" className="btn btn--compact" onClick={handleCopyLink}>
              {copied ? 'Copied URL' : 'Copy share link'}
            </button>
          </div>
        </div>

        {error && <div className="banner banner--bad">{error}</div>}

        {detail && (
          <>
            {detail.counterfactual_id && (
              <div className="banner banner--accent">
                <div className="stack-xs">
                  <strong>Counterfactual passing trace available</strong>
                  <span className="muted">
                    Same model and task succeeded under <span className="measured">strict-json-retry</span> (
                    <span className="measured">{detail.counterfactual_id}</span>).
                  </span>
                </div>
                <div className="row-wrap">
                  <button
                    type="button"
                    className="btn btn--compact"
                    onClick={handleCompareCounterfactual}
                  >
                    {showCounterfactual ? 'Hide side-by-side comparison' : 'Compare with counterfactual passing trace'}
                  </button>
                  <Link className="inline-link" to={`/traces/${detail.counterfactual_id}`}>
                    Open passing trace
                  </Link>
                </div>
              </div>
            )}

            {showCounterfactual && counterfactual && (
              <div className="split-equal">
                <div className="stack-md">
                  <div className="row-between">
                    <h3>Failed: {detail.variant_name}</h3>
                    <span className="chip chip--bad">{formatFailureLabel(detail.failure_category)}</span>
                  </div>
                  <TraceTimeline
                    transcript={detail.transcript}
                    policyViolations={detail.policy_violations}
                    authViolations={detail.auth_violations}
                    error={detail.error}
                  />
                </div>
                <div className="stack-md">
                  <div className="row-between">
                    <h3>Passing: {counterfactual.variant_name}</h3>
                    <span className="chip chip--ok">Trajectory PASS</span>
                  </div>
                  <TraceTimeline
                    transcript={counterfactual.transcript}
                    policyViolations={counterfactual.policy_violations}
                    authViolations={counterfactual.auth_violations}
                    error={counterfactual.error}
                  />
                </div>
              </div>
            )}

            <div className="panel stack-xs">
              <strong>Task goal</strong>
              <p className="ink-2">{detail.task_description}</p>
              <p className="measured muted">Customer prompt: "{detail.user_goal}"</p>
            </div>

            <div className="split-2">
              <TraceTimeline
                transcript={detail.transcript}
                policyViolations={detail.policy_violations}
                authViolations={detail.auth_violations}
                error={detail.error}
              />

              <ScoreInspector
                outcomeResult={detail.outcome_result}
                trajectoryResult={detail.trajectory_result}
                traceScores={detail.trace_scores}
                failureCategory={detail.failure_category}
                rubricJudge={detail.rubric_judge}
                humanAnnotation={detail.human_annotation}
                usage={detail.usage}
                latencySeconds={detail.latency_seconds}
                retriesUsed={detail.retries_used}
              />
            </div>

            <div className="stack-sm">
              <h3>Database state diff</h3>
              <DatabaseDiff diffs={detail.db_diff} />
            </div>
          </>
        )}
      </div>
    );
  }

  const models = Array.from(new Set(index?.map((r) => r.model_key) ?? []));
  const variants = Array.from(new Set(index?.map((r) => r.variant_name) ?? []));
  const tasks = Array.from(new Set(index?.map((r) => r.task_id) ?? [])).sort();
  const failures = Array.from(
    new Set(index?.map((r) => r.failure_category).filter((x): x is NonNullable<typeof x> => Boolean(x)) ?? []),
  );

  return (
    <div className="container page-shell stack-xl">
      <div className="page-header">
        <div>
          <h1>Trace Explorer</h1>
          <p className="lead">
            Filter all 270 recorded episodes and inspect transcripts, scores, and DB diffs
          </p>
        </div>
        <span className="chip chip--instrument">
          <span className="measured">{filtered.length}</span> of <span className="measured">{index?.length ?? 270}</span> shown
        </span>
      </div>

      {error && <div className="banner banner--bad">{error}</div>}

      <div className="panel stack-md">
        <div className="chip-row" aria-label="Quick filters">
          <button
            type="button"
            className="filter-btn"
            aria-pressed={disagreementFilter === 'outcome_fp'}
            onClick={() =>
              setFilter('disagreement', disagreementFilter === 'outcome_fp' ? 'all' : 'outcome_fp')
            }
          >
            Outcome pass, Trajectory fail ({quickCounts.outcomeFp})
          </button>
          <button
            type="button"
            className="filter-btn"
            aria-pressed={disagreementFilter === 'outcome_fn'}
            onClick={() =>
              setFilter('disagreement', disagreementFilter === 'outcome_fn' ? 'all' : 'outcome_fn')
            }
          >
            Outcome fail, Trajectory pass ({quickCounts.outcomeFn})
          </button>
          <button
            type="button"
            className="filter-btn"
            aria-pressed={judgeDisagreedOnly}
            onClick={() => setFilter('judgeDisagreed', judgeDisagreedOnly ? '0' : '1')}
          >
            Judge disagreed, Batch A ({quickCounts.judgeDisagreed})
          </button>
          <button
            type="button"
            className="filter-btn"
            aria-pressed={errorOnly}
            onClick={() => setFilter('errorOnly', errorOnly ? '0' : '1')}
          >
            Tool errors ({quickCounts.errors})
          </button>
          <button type="button" className="btn btn--compact btn--quiet" onClick={resetFilters}>
            Reset
          </button>
        </div>

        <div className="filters-grid">
          <div className="field">
            <label htmlFor="tr-search">Search</label>
            <input
              id="tr-search"
              className="input"
              type="search"
              placeholder="Model, task, or failure"
              value={searchQuery}
              onChange={(e) => setFilter('q', e.target.value)}
            />
          </div>

          <div className="field">
            <label htmlFor="tr-model">Model</label>
            <select
              id="tr-model"
              className="select"
              value={modelFilter}
              onChange={(e) => setFilter('model', e.target.value)}
            >
              <option value="all">All models</option>
              {models.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="tr-variant">Harness</label>
            <select
              id="tr-variant"
              className="select"
              value={variantFilter}
              onChange={(e) => setFilter('variant', e.target.value)}
            >
              <option value="all">All harnesses</option>
              {variants.map((v) => (
                <option key={v} value={v}>
                  {v}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="tr-task">Task</label>
            <select
              id="tr-task"
              className="select"
              value={taskFilter}
              onChange={(e) => setFilter('task', e.target.value)}
            >
              <option value="all">All tasks</option>
              {tasks.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="tr-failure">Failure category</label>
            <select
              id="tr-failure"
              className="select"
              value={failureFilter}
              onChange={(e) => setFilter('failure', e.target.value)}
            >
              <option value="all">All categories</option>
              {failures.map((f) => (
                <option key={f} value={f}>
                  {formatFailureLabel(f)}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="tr-outcome">Outcome verdict</label>
            <select
              id="tr-outcome"
              className="select"
              value={outcomeFilter}
              onChange={(e) => setFilter('outcome', e.target.value)}
            >
              <option value="all">Any</option>
              <option value="pass">Pass</option>
              <option value="fail">Fail</option>
            </select>
          </div>

          <div className="field">
            <label htmlFor="tr-traj">Trajectory verdict</label>
            <select
              id="tr-traj"
              className="select"
              value={trajectoryFilter}
              onChange={(e) => setFilter('trajectory', e.target.value)}
            >
              <option value="all">Any</option>
              <option value="pass">Pass</option>
              <option value="fail">Fail</option>
            </select>
          </div>

          <div className="field">
            <label htmlFor="tr-judge">Rubric judge</label>
            <select
              id="tr-judge"
              className="select"
              value={judgeFilter}
              onChange={(e) => setFilter('judge', e.target.value)}
            >
              <option value="all">Any</option>
              <option value="pass">Appropriate (1)</option>
              <option value="fail">Inappropriate (0)</option>
              <option value="none">Not judged ({quickCounts.unjudged})</option>
            </select>
          </div>
        </div>

        {judgeFilter === 'none' && (
          <p className="muted">
            41 episodes have no rubric judge score: 20 Mistral turn-limit crashes skipped judging, and 21 hit Gemini 429 or 503 API errors.
          </p>
        )}
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Episode</th>
              <th>Model and harness</th>
              <th>Outcome</th>
              <th>Trajectory</th>
              <th>Failure / disagreement</th>
              <th>Latency</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((row) => (
              <tr
                key={row.id}
                className="is-clickable"
                onClick={() => navigate(`/traces/${row.id}`)}
              >
                <td className="measured">
                  <Link
                    className="inline-link"
                    to={`/traces/${row.id}`}
                    onClick={(e) => e.stopPropagation()}
                  >
                    {row.task_id}, t{row.trial_index}
                  </Link>
                </td>
                <td>
                  <div className="stack-xs">
                    <span>{row.model_name}</span>
                    <span className="measured muted">{row.variant_name}</span>
                  </div>
                </td>
                <td>
                  <span className={row.outcome_pass ? 'chip chip--ok' : 'chip chip--bad'}>
                    {row.outcome_pass ? 'PASS' : 'FAIL'}
                  </span>
                </td>
                <td>
                  <span className={row.trajectory_pass ? 'chip chip--ok' : 'chip chip--bad'}>
                    {row.trajectory_pass ? 'PASS' : 'FAIL'}
                  </span>
                </td>
                <td>
                  {row.failure_category ? (
                    <span className="chip chip--person">{formatFailureLabel(row.failure_category)}</span>
                  ) : (
                    <span className="muted">{DISAGREEMENT_LABELS[row.outcome_vs_trajectory]}</span>
                  )}
                </td>
                <td className="measured">{row.latency_seconds.toFixed(2)} s</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
