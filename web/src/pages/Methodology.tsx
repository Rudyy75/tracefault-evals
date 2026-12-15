import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { loadManifest, loadSummary } from '../lib/data';
import type { ManifestData, SummaryData } from '../lib/types';

const REPO_URL = 'https://github.com/Rudyy75/tracefault-evals';

export function Methodology() {
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [manifest, setManifest] = useState<ManifestData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([loadSummary(), loadManifest()])
      .then(([s, m]) => {
        if (!active) return;
        setSummary(s);
        setManifest(m);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Failed to load metadata');
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="container page-shell stack-xl">
      <div className="page-header">
        <div>
          <h1>Methodology</h1>
          <p className="lead">
            Environment design, grader definitions, statistical reporting, limitations, and reproducibility
          </p>
        </div>
        <a className="btn btn--compact btn--quiet" href={REPO_URL} target="_blank" rel="noreferrer">
          View repository
        </a>
      </div>

      {error && <div className="banner banner--bad">{error}</div>}

      <section className="panel stack-md">
        <h2>1. Environment</h2>
        <p className="ink-2">
          TraceFault evaluates tool-calling agents in an independent custom in-memory retail CRM sandbox (
          <a className="inline-link" href={`${REPO_URL}/blob/main/src/envs/mock_retail.py`} target="_blank" rel="noreferrer">
            src/envs/mock_retail.py
          </a>
          ) inspired by stateful agent evaluation research. It is <strong>not</strong> Sierra&apos;s official
          τ-bench implementation.
        </p>
        <ul className="clean-list muted">
          <li>
            <strong>Synthetic CRM state:</strong> 3 synthetic customers (<span className="measured">usr_101</span>–
            <span className="measured">usr_103</span>), 5 orders (<span className="measured">ord_001</span>–
            <span className="measured">ord_005</span>), and 4 products (<span className="measured">prd_01</span>–
            <span className="measured">prd_04</span>), reset cleanly before every trial.
          </li>
          <li>
            <strong>Tool inventory:</strong> 5 CRM tools (<span className="measured">lookup_user</span>,{' '}
            <span className="measured">get_order_details</span>, <span className="measured">cancel_order</span>,{' '}
            <span className="measured">modify_shipping_address</span>,{' '}
            <span className="measured">process_return</span>) paired with a deterministic rule-based customer
            simulator (<span className="measured">src/agents/mock_user.py</span>).
          </li>
          <li>
            <strong>Authorization &amp; retail policies:</strong> Mutations require prior identity verification via{' '}
            <span className="measured">lookup_user</span> matching the task customer; shipped/delivered orders
            cannot be cancelled; already-cancelled or returned orders cannot be re-cancelled; returns are
            blocked past 30 days after delivery.
          </li>
        </ul>
      </section>

      <section className="panel stack-md">
        <h2>2. Benchmark design</h2>
        <p className="ink-2">
          The primary dataset contains{' '}
          <span className="measured">{summary?.run_metadata.episodes ?? 270}</span> recorded episodes across{' '}
          <span className="measured">{summary?.run_metadata.models ?? 3}</span> local Ollama models ×{' '}
          <span className="measured">{summary?.run_metadata.variants ?? 3}</span> harness configurations ×{' '}
          <span className="measured">{summary?.run_metadata.tasks ?? 6}</span> benchmark tasks ×{' '}
          <span className="measured">{summary?.run_metadata.trials_per_task ?? 5}</span> repeated trials per task.
        </p>

        {summary && (
          <div className="split-equal">
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Ollama ID</th>
                    <th>Context</th>
                    <th>Temp</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.models_meta.map((m) => (
                    <tr key={m.model_key}>
                      <td>{m.name}</td>
                      <td className="measured">{m.model_id}</td>
                      <td className="measured">{m.context_window ?? 'Not recorded'}</td>
                      <td className="measured">{m.temperature ?? 'Not recorded'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Task ID</th>
                    <th>Category</th>
                    <th>Verify req.</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.tasks.map((t) => (
                    <tr key={t.id}>
                      <td className="measured">{t.id}</td>
                      <td>{t.category.replace(/_/g, ' ')}</td>
                      <td className="measured">{t.requires_verification ? 'Yes' : 'No'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        <details className="raw-diag">
          <summary className="inline-link">Runtime limits and unrecorded environment metadata</summary>
          <div className="drawer-body stack-xs muted">
            <p>
              Episode loop limits: <span className="measured">max_turns = 8</span>, max{' '}
              <span className="measured">8</span> tool calls per conversation turn. Quantization tags and
              host GPU/CPU hardware specifications were not logged in the historical run JSON and are
              omitted rather than guessed.
            </p>
          </div>
        </details>
      </section>

      <section className="panel stack-md">
        <h2>3. Grader definitions</h2>
        <div className="split-equal">
          <div className="panel panel--deep stack-xs">
            <h3>OutcomeGrader (Baseline)</h3>
            <p className="measured">r_outcome = r_target × r_output ∈ {'{0, 1}'}</p>
            <p className="muted">
              <span className="measured">r_target</span> checks the expected target order fields (status,
              shipping_address, refund_issued) or full <span className="measured">orders</span> equality
              when <span className="measured">expected_action</span> is null.{' '}
              <span className="measured">r_output</span> passes if <strong>any one</strong> expected
              keyword matches across assistant utterances.
            </p>
          </div>
          <div className="panel panel--deep stack-xs">
            <h3>TrajectoryGrader (Patched)</h3>
            <p className="measured">
              r_traj = r_auth × r_policy × r_inspect × r_side_effects × r_target × r_output
            </p>
            <p className="muted">
              Enforces zero-tolerance on unverified attempts and policy violations (even when blocked by
              CRM), target-order <span className="measured">get_order_details</span> inspection on
              no-change tasks, full recursive DB diffing across all tables, and Gemini semantic output
              verification (falling back to <strong>all-keywords</strong> matching when Gemini is
              unavailable or rate-limited).
            </p>
          </div>
        </div>
      </section>

      <section className="panel stack-md">
        <h2>4. Metrics &amp; statistical reporting</h2>
        <ul className="clean-list muted">
          <li>
            <strong>Episode pass rate vs pass⁵:</strong> Episode pass rate counts passing trials out of
            30; <strong>pass⁵</strong> measures the fraction of the 6 tasks passing all 5 repeated
            attempts (stricter than pass@5).
          </li>
          <li>
            <strong>95% Wilson intervals:</strong> Descriptive episode-level confidence intervals; because
            each model-harness row repeats 6 tasks 5 times, trials within a task are correlated.
          </li>
          <li>
            <strong>Cohen&apos;s κ &amp; missing scores:</strong> Computed only on paired items having both
            human labels and judge scores. Undefined precision/recall metrics (e.g., Batch A recall with 0
            human positives) are reported as <span className="measured">N/A</span>.
          </li>
        </ul>
      </section>

      <section className="panel stack-md">
        <h2>5. Study limitations</h2>
        <ul className="clean-list ink-2">
          <li>
            <strong>Small repeated task suite:</strong> Only 6 unique retail CRM tasks repeated 5 times
            each; results do not generalize across broader agent domains or larger model families.
          </li>
          <li>
            <strong>Output evaluation confounding:</strong> Historical Outcome used any-keyword checks while
            live Trajectory used Gemini semantic checks (226 runs) with all-keyword fallback (24 runs due
            to 429/503 errors) and 20 unjudged Mistral crashes. Use{' '}
            <Link className="inline-link" to="/harness-lab">
              Harness Lab&apos;s controlled ablation
            </Link>{' '}
            to isolate execution checks from output checks.
          </li>
          <li>
            <strong>Confounded harness sweep:</strong> <span className="measured">baseline-native</span>{' '}
            to <span className="measured">strict-json-retry</span> changes prompt, tool format, and
            retries together; <span className="measured">strict-native</span> is configured in YAML but
            not yet run.
          </li>
          <li>
            <strong>Annotation imbalance:</strong> Calibration batches sampled failed traces sequentially,
            yielding 0% human positives in Batch A (n=50) and 4.8% in Batch B (n=42, disjoint prior run).
          </li>
          <li>
            <strong>Snapshot-only history:</strong> Historical JSONs store{' '}
            <span className="measured">initial_db</span> and <span className="measured">final_db</span>{' '}
            only, so temporary edits restored before episode end cannot be detected retrospectively.
          </li>
        </ul>
      </section>

      <section className="panel stack-md">
        <h2>6. Reproducibility &amp; data provenance</h2>
        <pre className="trail__body measured">{`# 1. Install dependencies & run deterministic audits + unit tests
python -m pip install -r requirements.txt
python -m experiments.run_all_audits
python -m pytest tests/ -v

# 2. Export & validate static web artifacts
python scripts/export_web_data.py --results results/ollama_live_final_k5.json --annotations results/annotation_batch_final.json results/annotation_batch_20261210.json --output web/public/data
python scripts/validate_web_data.py --data-dir web/public/data

# 3. Run missing strict-native 90-episode control locally (requires Ollama)
python harness.py --trials 5 --tasks-count 6 --variants strict-native --grader both --rubric-judge gemini

# 4. Build and preview static frontend locally
cd web
npm install
npm run build
npm run preview`}</pre>

        {manifest && (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Provenance field</th>
                  <th>Recorded value</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Export schema / commit</td>
                  <td className="measured">
                    v{manifest.schema_version} · {manifest.export_commit} ({manifest.exported_at})
                  </td>
                </tr>
                <tr>
                  <td>Historical benchmark run</td>
                  <td className="measured">
                    {manifest.source_datasets[0]?.run_id} ({manifest.source_datasets[0]?.created_at_utc})
                  </td>
                </tr>
                <tr>
                  <td>Source dataset SHA-256</td>
                  <td className="measured">
                    {manifest.source_datasets[0]?.path} ({manifest.source_datasets[0]?.sha256.slice(0, 16)}…)
                  </td>
                </tr>
                <tr>
                  <td>Outcome grader</td>
                  <td className="measured">{manifest.grader_versions.outcome_grader}</td>
                </tr>
                <tr>
                  <td>Trajectory grader</td>
                  <td className="measured">{manifest.grader_versions.trajectory_grader}</td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
