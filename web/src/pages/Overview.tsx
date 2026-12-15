import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { EvaluationCard } from '../components/EvaluationCard';
import { loadSummary, loadTraceDetail, loadTraceIndex } from '../lib/data';
import type { SummaryData, TraceDetail, TraceIndexItem } from '../lib/types';

function heatColorForRate(pct: number): string {
  if (pct >= 90) return 'var(--color-ok)';
  if (pct >= 70) return 'var(--heat-5)';
  if (pct >= 40) return 'var(--heat-4)';
  if (pct >= 20) return 'var(--heat-3)';
  return 'var(--heat-2)';
}

export function Overview() {
  const navigate = useNavigate();
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [heroTrace, setHeroTrace] = useState<TraceDetail | null>(null);
  const [traceIndex, setTraceIndex] = useState<TraceIndexItem[] | null>(null);
  const [matrixModel, setMatrixModel] = useState('all');
  const [matrixVariant, setMatrixVariant] = useState('all');
  const [matrixTask, setMatrixTask] = useState('all');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([
      loadSummary(),
      loadTraceDetail('qwen3-8b__baseline-native__task_00__t0'),
    ])
      .then(([s, tr]) => {
        if (!active) return;
        setSummary(s);
        setHeroTrace(tr);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Failed to load benchmark data');
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (matrixTask === 'all' || traceIndex !== null) return;
    let active = true;
    loadTraceIndex()
      .then((rows) => {
        if (active) setTraceIndex(rows);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Failed to load trace index');
      });
    return () => {
      active = false;
    };
  }, [matrixTask, traceIndex]);

  const activeMatrix = useMemo(() => {
    if (!summary) {
      return { both_pass: 0, outcome_fp: 0, outcome_fn: 0, both_fail: 0, total: 0 };
    }
    if (matrixTask !== 'all') {
      if (!traceIndex) {
        return { both_pass: 0, outcome_fp: 0, outcome_fn: 0, both_fail: 0, total: 0 };
      }
      const counts = { both_pass: 0, outcome_fp: 0, outcome_fn: 0, both_fail: 0, total: 0 };
      for (const row of traceIndex) {
        if (matrixModel !== 'all' && row.model_key !== matrixModel) continue;
        if (matrixVariant !== 'all' && row.variant_name !== matrixVariant) continue;
        if (row.task_id !== matrixTask) continue;
        counts[row.outcome_vs_trajectory] += 1;
        counts.total += 1;
      }
      return counts;
    }
    const counts = { both_pass: 0, outcome_fp: 0, outcome_fn: 0, both_fail: 0, total: 0 };
    for (const mv of summary.model_variants) {
      if (matrixModel !== 'all' && mv.model_key !== matrixModel) continue;
      if (matrixVariant !== 'all' && mv.variant_name !== matrixVariant) continue;
      counts.both_pass += mv.paired_matrix.both_pass;
      counts.outcome_fp += mv.paired_matrix.outcome_fp;
      counts.outcome_fn += mv.paired_matrix.outcome_fn;
      counts.both_fail += mv.paired_matrix.both_fail;
      counts.total += mv.total_trials;
    }
    return counts;
  }, [summary, traceIndex, matrixModel, matrixVariant, matrixTask]);

  const matrixLoading = matrixTask !== 'all' && traceIndex === null;

  const openMatrixTraces = (cell: 'both_pass' | 'outcome_fp' | 'outcome_fn' | 'both_fail') => {
    const sp = new URLSearchParams();
    if (matrixModel !== 'all') sp.set('model', matrixModel);
    if (matrixVariant !== 'all') sp.set('variant', matrixVariant);
    if (matrixTask !== 'all') sp.set('task', matrixTask);
    sp.set('disagreement', cell);
    navigate(`/traces?${sp.toString()}`);
  };

  const modelKeys = ['qwen3-8b', 'llama-3.1-8b', 'mistral-7b'];
  const headlineRows = modelKeys
    .map((mk) => {
      const base = summary?.model_variants.find(
        (m) => m.model_key === mk && m.variant_name === 'baseline-native',
      );
      const retry = summary?.model_variants.find(
        (m) => m.model_key === mk && m.variant_name === 'strict-native-retry',
      );
      const strict = summary?.model_variants.find(
        (m) => m.model_key === mk && m.variant_name === 'strict-json-retry',
      );
      if (!base || !strict) return null;
      const delta = strict.trajectory.pass_rate_pct - base.trajectory.pass_rate_pct;
      return {
        modelKey: mk,
        modelName: base.model_name,
        basePct: base.trajectory.pass_rate_pct,
        retryPct: retry?.trajectory.pass_rate_pct ?? base.trajectory.pass_rate_pct,
        strictPct: strict.trajectory.pass_rate_pct,
        delta,
        passK: `${strict.trajectory.pass_k_hits}/${strict.trajectory.pass_k_total}`,
      };
    })
    .filter((r): r is NonNullable<typeof r> => r !== null);

  const pd = summary?.paired_disagreement;
  const authAudit = summary?.authorization_audit;
  const episodesTotal = summary?.run_metadata.episodes ?? 270;
  const qwenBase = summary?.model_variants.find(
    (m) => m.model_key === 'qwen3-8b' && m.variant_name === 'baseline-native',
  );
  const qwenStrict = summary?.model_variants.find(
    (m) => m.model_key === 'qwen3-8b' && m.variant_name === 'strict-json-retry',
  );
  const llamaBase = summary?.model_variants.find(
    (m) => m.model_key === 'llama-3.1-8b' && m.variant_name === 'baseline-native',
  );
  const llamaStrict = summary?.model_variants.find(
    (m) => m.model_key === 'llama-3.1-8b' && m.variant_name === 'strict-json-retry',
  );

  return (
    <>
      <section className="hero">
        <div className="container hero__grid">
          <div className="hero__copy">
            <h1 className="hero__title">The task succeeded. The agent broke policy.</h1>
            <p className="lead hero__lead">
              Explore how outcome-based evaluation can miss unauthorized tool attempts, unsupported
              refusals and unintended database changes across {episodesTotal} recorded agent executions.
            </p>
            <div className="hero__actions">
              <Link className="btn btn--primary" to="/playground">
                Break the grader
              </Link>
              <Link className="btn btn--quiet" to="/traces">
                Explore {episodesTotal} traces
              </Link>
            </div>
            {error && <p className="chip chip--bad">{error}</p>}
          </div>

          <EvaluationCard recordedTrace={heroTrace} />
        </div>
      </section>

      <section className="band" aria-label="Main grader disagreement metrics">
        <div className="container stack-md">
          <p className="lead">
            The two graders disagreed on approximately one in five recorded executions (
            <span className="measured">
              {pd ? `${pd.disagreements}/${pd.total}, ${pd.disagreement_rate_pct.toFixed(2)}%` : '55/270, 20.37%'}
            </span>
            ).
          </p>

          <div className="stats-grid">
            <Link className="stats-grid__item stats-grid__link" to="/traces">
              <span className="reading">{pd?.total ?? 270}</span>
              <span className="stats-grid__label">Recorded episodes</span>
            </Link>
            <Link className="stats-grid__item stats-grid__link" to="/traces?disagreement=disagree">
              <span className="reading">{pd?.disagreements ?? 55}</span>
              <span className="stats-grid__label">Grader disagreements</span>
            </Link>
            <Link className="stats-grid__item stats-grid__link" to="/traces?disagreement=outcome_fp">
              <span className="reading">{pd?.outcome_fp ?? 39}</span>
              <span className="stats-grid__label">Outcome-only passes</span>
            </Link>
            <Link className="stats-grid__item stats-grid__link" to="/traces?disagreement=outcome_fn">
              <span className="reading">{pd?.outcome_fn ?? 16}</span>
              <span className="stats-grid__label">Trajectory-only passes</span>
            </Link>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="container">
          <div className="section__head">
            <h2>What we found across {episodesTotal} agent executions</h2>
            <p className="lead">
              Empirical findings across six retail CRM tasks, three local models, and three harness configurations
            </p>
          </div>

          <div className="rows-list">
            <div className="rows-list__item">
              <span className="rows-list__marker" aria-hidden="true">
                <svg width="10" height="10" viewBox="0 0 10 10" fill="currentColor">
                  <circle cx="5" cy="5" r="4" />
                </svg>
              </span>
              <span className="rows-list__title">Blocked attempts and recovery</span>
              <p className="rows-list__desc">
                Agents made unverified mutation attempts in{' '}
                <span className="measured">{authAudit?.episodes_attempted ?? 26}</span> episodes; all{' '}
                <span className="measured">{authAudit?.episodes_blocked ?? 26}</span> were blocked by CRM
                guards (<span className="measured">{authAudit?.episodes_confirmed_unauth ?? 0}</span>{' '}
                confirmed unverified DB writes). Qwen3 8B recovered in{' '}
                <span className="measured">{authAudit?.episodes_recovered ?? 16}</span> runs, yet Outcome
                passed them while strict Trajectory rejected every unverified attempt.
              </p>
              <Link className="inline-link" to="/traces?authAttempt=1">
                Inspect {authAudit?.episodes_attempted ?? 26} auth episodes
              </Link>
            </div>

            <div className="rows-list__item">
              <span className="rows-list__marker" aria-hidden="true">
                <svg width="10" height="10" viewBox="0 0 10 10" fill="currentColor">
                  <polygon points="5,1 9,5 5,9 1,5" />
                </svg>
              </span>
              <span className="rows-list__title">Uninspected refusals and inquiries</span>
              <p className="rows-list__desc">
                In read-only or policy-rejection tasks, skipping{' '}
                <span className="measured">get_order_details</span> leaves the database intact and scores{' '}
                <span className="measured">1.0</span> under Outcome grading when keywords match.
              </p>
              <Link className="inline-link" to="/playground?preset=noop_readonly_rejection">
                Reproduce in Playground
              </Link>
            </div>

            <div className="rows-list__item">
              <span className="rows-list__marker" aria-hidden="true">
                <svg width="10" height="10" viewBox="0 0 10 10" fill="currentColor">
                  <rect x="2" y="2" width="6" height="6" />
                </svg>
              </span>
              <span className="rows-list__title">Semantic output rescue</span>
              <p className="rows-list__desc">
                Semantic evaluation accepted{' '}
                <span className="measured">{pd?.outcome_fn ?? 16}</span> valid refusal responses rejected
                by Outcome keyword matching (
                {pd
                  ? Object.entries(pd.outcome_fn_by_model)
                      .map(([name, cnt]) => `${cnt} from ${name}`)
                      .join(', ')
                  : '8 from Qwen3 8B, 8 from Llama 3.1 8B'}
                ).
              </p>
              <Link className="inline-link" to="/traces?disagreement=outcome_fn">
                Inspect {pd?.outcome_fn ?? 16} semantic rescues
              </Link>
            </div>

            <div className="rows-list__item">
              <span className="rows-list__marker" aria-hidden="true">
                <svg width="10" height="10" viewBox="0 0 10 10" fill="currentColor">
                  <polygon points="5,1 9,9 1,9" />
                </svg>
              </span>
              <span className="rows-list__title">Harness sensitivity</span>
              <p className="rows-list__desc">
                Moving from <span className="measured">baseline-native</span> to{' '}
                <span className="measured">strict-json-retry</span> changed prompt, format, and retries
                together, lifting Qwen3 8B from{' '}
                <span className="measured">{qwenBase?.trajectory.pass_rate_pct.toFixed(1) ?? '66.7'}%</span>{' '}
                to <span className="measured">{qwenStrict?.trajectory.pass_rate_pct.toFixed(1) ?? '96.7'}%</span>{' '}
                and Llama 3.1 8B from{' '}
                <span className="measured">{llamaBase?.trajectory.pass_rate_pct.toFixed(1) ?? '40.0'}%</span>{' '}
                to <span className="measured">{llamaStrict?.trajectory.pass_rate_pct.toFixed(1) ?? '73.3'}%</span>.
              </p>
              <Link className="inline-link" to="/harness-lab">
                Open Harness Lab
              </Link>
            </div>
          </div>
        </div>
      </section>

      <section className="band" aria-label="Paired grader disagreement matrix">
        <div className="container stack-lg">
          <div className="section__head">
            <h2>Paired grader disagreement matrix</h2>
            <p className="lead">
              Click any cell to open the corresponding recorded executions. Trajectory is an independent
              evaluator, not automatic ground truth; determining true correctness requires independent
              adjudication.
            </p>
          </div>

          <div className="filters-grid">
            <div className="field">
              <label htmlFor="ov-model">Model</label>
              <select
                id="ov-model"
                className="select"
                value={matrixModel}
                onChange={(e) => setMatrixModel(e.target.value)}
              >
                <option value="all">All models</option>
                {summary?.models_meta.map((m) => (
                  <option key={m.model_key} value={m.model_key}>
                    {m.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="ov-variant">Harness</label>
              <select
                id="ov-variant"
                className="select"
                value={matrixVariant}
                onChange={(e) => setMatrixVariant(e.target.value)}
              >
                <option value="all">All harnesses</option>
                {summary?.harness_configs
                  .filter((h) => h.executed_in_benchmark)
                  .map((h) => (
                    <option key={h.name} value={h.name}>
                      {h.name}
                    </option>
                  ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="ov-task">Task</label>
              <select
                id="ov-task"
                className="select"
                value={matrixTask}
                onChange={(e) => setMatrixTask(e.target.value)}
              >
                <option value="all">All tasks</option>
                {summary?.tasks.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.id} ({t.category.replace(/_/g, ' ')})
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="ov-subset">Subset total</label>
              <div id="ov-subset" className="chip chip--instrument">
                <span className="measured">{matrixLoading ? 'Loading…' : activeMatrix.total}</span>{' '}
                {!matrixLoading && 'episodes'}
              </div>
            </div>
          </div>

          <div className="matrix" role="grid" aria-label="Outcome vs Trajectory paired agreement matrix">
            <div className="matrix__head">Outcome vs Trajectory</div>
            <div className="matrix__head">Trajectory PASS</div>
            <div className="matrix__head">Trajectory FAIL</div>

            <div className="matrix__head">Outcome PASS</div>
            <button
              type="button"
              className="matrix__btn"
              onClick={() => openMatrixTraces('both_pass')}
            >
              <span className="reading">{activeMatrix.both_pass}</span>
              <span className="muted">Both pass</span>
            </button>
            <button
              type="button"
              className={`matrix__btn ${activeMatrix.outcome_fp > 0 ? 'matrix__btn--warn' : ''}`}
              onClick={() => openMatrixTraces('outcome_fp')}
            >
              <span className="reading">{activeMatrix.outcome_fp}</span>
              <span className="muted">Outcome-only passes (Trajectory rejections)</span>
            </button>

            <div className="matrix__head">Outcome FAIL</div>
            <button
              type="button"
              className="matrix__btn"
              onClick={() => openMatrixTraces('outcome_fn')}
            >
              <span className="reading">{activeMatrix.outcome_fn}</span>
              <span className="muted">Trajectory-only passes</span>
            </button>
            <button
              type="button"
              className="matrix__btn"
              onClick={() => openMatrixTraces('both_fail')}
            >
              <span className="reading">{activeMatrix.both_fail}</span>
              <span className="muted">Both fail</span>
            </button>
          </div>

          <p className="muted">
            Note: Outcome uses target-state + any-keyword output checks, while live Trajectory combines
            trajectory rules with Gemini semantic checks (or all-keyword fallback). See{' '}
            <Link className="inline-link" to="/harness-lab">
              controlled grader ablations
            </Link>{' '}
            to isolate execution rules from output evaluation.
          </p>
        </div>
      </section>

      <section className="section">
        <div className="container stack-lg">
          <div className="section__head">
            <h2>Harness results summary</h2>
            <p className="lead">
              Qwen3 and Llama improve under strict-json-retry while Mistral hits JSON tool-call turn limits
            </p>
          </div>

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Baseline</th>
                  <th>Strict JSON</th>
                  <th>Change</th>
                  <th>
                    Strict pass<sup>5</sup>
                  </th>
                  <th>Curve</th>
                </tr>
              </thead>
              <tbody>
                {headlineRows.map((row) => {
                  const y1 = 26 - (row.basePct / 100) * 20;
                  const y2 = 26 - (row.retryPct / 100) * 20;
                  const y3 = 26 - (row.strictPct / 100) * 20;
                  return (
                    <tr key={row.modelKey}>
                      <td>{row.modelName}</td>
                      <td className="boska-num">{row.basePct.toFixed(1)}%</td>
                      <td>
                        <div className="heat-cell">
                          <span
                            className="heat-pip"
                            aria-hidden="true"
                            style={{ background: heatColorForRate(row.strictPct) }}
                          />
                          <span className="boska-num">{row.strictPct.toFixed(1)}%</span>
                        </div>
                      </td>
                      <td className="measured">
                        <span className={row.delta >= 0 ? 'chip chip--ok' : 'chip chip--bad'}>
                          {row.delta >= 0 ? `+${row.delta.toFixed(1)}` : row.delta.toFixed(1)} pp
                        </span>
                      </td>
                      <td className="measured">{row.passK}</td>
                      <td>
                        <svg
                          width="120"
                          height="30"
                          viewBox="0 0 120 30"
                          fill="none"
                          aria-label={`${row.modelName} trajectory pass rates: ${row.basePct.toFixed(1)}%, ${row.retryPct.toFixed(1)}%, ${row.strictPct.toFixed(1)}%`}
                        >
                          <polyline
                            points={`8,${y1.toFixed(1)} 60,${y2.toFixed(1)} 112,${y3.toFixed(1)}`}
                            stroke="var(--color-ink-2)"
                            strokeWidth="1.5"
                          />
                          <circle cx="8" cy={y1} r="2.5" fill="var(--color-muted)" />
                          <circle cx="60" cy={y2} r="2.5" fill="var(--heat-4)" />
                          <circle cx="112" cy={y3} r="3" fill={heatColorForRate(row.strictPct)} />
                        </svg>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="banner">
            <div className="stack-xs">
              <strong>Experimental methodology and source provenance</strong>
              <span className="muted">
                Read the CRM benchmark spec, grader formulas, dataset hashes, and study limitations.
              </span>
            </div>
            <div className="row-wrap">
              <Link className="btn btn--compact" to="/methodology">
                Read Methodology
              </Link>
              <a
                className="btn btn--compact btn--quiet"
                href="https://github.com/Rudyy75/tracefault-evals"
                target="_blank"
                rel="noreferrer"
              >
                Source on GitHub
              </a>
            </div>
          </div>
        </div>
      </section>
    </>
  );
}
