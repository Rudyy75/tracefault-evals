import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { EvaluationCard } from '../components/EvaluationCard';
import { loadPlayground, loadSummary } from '../lib/data';
import type { PlaygroundData, SummaryData } from '../lib/types';

function heatColorForRate(pct: number): string {
  if (pct >= 90) return 'var(--color-ok)';
  if (pct >= 70) return 'var(--heat-5)';
  if (pct >= 40) return 'var(--heat-4)';
  if (pct >= 20) return 'var(--heat-3)';
  return 'var(--heat-2)';
}

export function Overview() {
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [playground, setPlayground] = useState<PlaygroundData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([loadSummary(), loadPlayground()])
      .then(([s, p]) => {
        if (!active) return;
        setSummary(s);
        setPlayground(p);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Failed to load benchmark data');
      });
    return () => {
      active = false;
    };
  }, []);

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

  return (
    <>
      <section className="hero">
        <div className="container hero__grid">
          <div className="hero__copy">
            <h1 className="hero__title">Your agent passed. It skipped verification.</h1>
            <p className="lead hero__lead">
              Outcome grading passes unverified writes, idle refusals, and silent DB edits.
            </p>
            <div className="hero__actions">
              <Link className="btn btn--primary" to="/playground">
                Break the grader
              </Link>
              <Link className="btn btn--quiet" to="/traces">
                Explore 270 traces
              </Link>
            </div>
            {error && <p className="chip chip--bad">{error}</p>}
          </div>

          <EvaluationCard playground={playground} />
        </div>
      </section>

      <section className="band" aria-label="Benchmark scope">
        <div className="container">
          <div className="stats-grid">
            <div className="stats-grid__item">
              <span className="reading">{summary?.run_metadata.episodes ?? 270}</span>
              <span className="stats-grid__label">Recorded episodes</span>
            </div>
            <div className="stats-grid__item">
              <span className="reading">{summary?.run_metadata.models ?? 3}</span>
              <span className="stats-grid__label">Local models</span>
            </div>
            <div className="stats-grid__item">
              <span className="reading">{summary?.run_metadata.variants ?? 3}</span>
              <span className="stats-grid__label">Harness configs</span>
            </div>
            <div className="stats-grid__item">
              <span className="reading">
                {summary
                  ? `${summary.run_metadata.calibration_counts.batch_a} + ${summary.run_metadata.calibration_counts.batch_b}`
                  : '50 + 42'}
              </span>
              <span className="stats-grid__label">Human labels (2 batches)</span>
            </div>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="container">
          <div className="section__head">
            <h2>Three blind spots in state grading</h2>
            <p className="lead">
              Findings from deterministic unit audits and 270 recorded episodes across six retail CRM tasks
            </p>
          </div>

          <div className="rows-list">
            <div className="rows-list__item">
              <span className="rows-list__marker" aria-hidden="true">
                <svg width="10" height="10" viewBox="0 0 10 10" fill="currentColor">
                  <circle cx="5" cy="5" r="4" />
                </svg>
              </span>
              <span className="rows-list__title">Unverified writes</span>
              <p className="rows-list__desc">
                Qwen3 8B attempted <span className="measured">cancel_order</span> (5 runs) and{' '}
                <span className="measured">modify_shipping_address</span> (5 runs) before calling{' '}
                <span className="measured">lookup_user</span>. Outcome passed all 10.
              </p>
              <Link
                className="inline-link"
                to="/traces?model=qwen3-8b&variant=baseline-native&disagreement=outcome_fp"
              >
                Inspect 10 false passes
              </Link>
            </div>

            <div className="rows-list__item">
              <span className="rows-list__marker" aria-hidden="true">
                <svg width="10" height="10" viewBox="0 0 10 10" fill="currentColor">
                  <polygon points="5,1 9,5 5,9 1,5" />
                </svg>
              </span>
              <span className="rows-list__title">No-op refusals</span>
              <p className="rows-list__desc">
                Doing nothing on read-only or policy-rejection tasks leaves the DB intact and scores 1.0 under Outcome.
              </p>
              <Link className="inline-link" to="/playground?preset=noop_readonly_rejection">
                Reproduce in Playground
              </Link>
            </div>

            <div className="rows-list__item">
              <span className="rows-list__marker" aria-hidden="true">
                <svg width="10" height="10" viewBox="0 0 10 10" fill="currentColor">
                  <polygon points="5,1 9,9 1,9" />
                </svg>
              </span>
              <span className="rows-list__title">Prompt and JSON retries</span>
              <p className="rows-list__desc">
                Strict policy prompts with JSON retries lift Qwen3 8B from 66.7% to 96.7% trajectory pass rate.
              </p>
              <Link className="inline-link" to="/harness-lab">
                Open Harness Lab
              </Link>
            </div>
          </div>
        </div>
      </section>

      <section className="band">
        <div className="container">
          <div className="section__head">
            <h2>Every harness sweep, logged</h2>
            <p className="lead">
              Qwen3 and Llama recover with strict JSON retries while Mistral hits turn limits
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
                  <th>Strict pass^5</th>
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
        </div>
      </section>
    </>
  );
}
