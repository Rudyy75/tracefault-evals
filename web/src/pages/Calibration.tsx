import { useMemo, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ConfusionMatrix, type MatrixFilter } from '../components/ConfusionMatrix';
import { TraceTimeline } from '../components/TraceTimeline';
import { formatFailureLabel, loadCalibration } from '../lib/data';
import type { CalibrationBatch, CalibrationData, CalibrationItem } from '../lib/types';

const STORAGE_KEY = 'tracefault_blind_votes_v1';

function matchesMatrixCell(item: CalibrationItem, cell: MatrixFilter): boolean {
  const h = item.human_label;
  const j = item.rubric_judge.score;
  if (cell === 'tp') return h === 1 && j === 1;
  if (cell === 'fp') return h === 0 && j === 1;
  if (cell === 'tn') return h === 0 && j === 0;
  if (cell === 'fn') return h === 1 && j === 0;
  return true;
}

function formatPctOrNA(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'N/A';
  return `${(value * 100).toFixed(2)}%`;
}

export function Calibration() {
  const [data, setData] = useState<CalibrationData | null>(null);
  const [activeBatchKey, setActiveBatchKey] = useState<'batch_a' | 'batch_b'>('batch_a');
  const [cellFilter, setCellFilter] = useState<MatrixFilter>('all');
  const [selectedTraceId, setSelectedTraceId] = useState<string | null>(null);
  const [blindMode, setBlindMode] = useState(false);
  const [blindIndex, setBlindIndex] = useState(0);
  const [blindVotes, setBlindVotes] = useState<Record<string, number>>(() => {
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      return saved ? (JSON.parse(saved) as Record<string, number>) : {};
    } catch {
      return {};
    }
  });
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(blindVotes));
    } catch {
      // Ignore storage quota / private mode failures
    }
  }, [blindVotes]);

  useEffect(() => {
    loadCalibration()
      .then((d) => {
        setData(d);
        if (d.batch_a.items.length > 0) {
          setSelectedTraceId(d.batch_a.items[0].trace_id);
        }
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load calibration.json'));
  }, []);

  const batch: CalibrationBatch | null = data ? data[activeBatchKey] : null;

  const filteredItems = useMemo(() => {
    if (!batch) return [];
    return batch.items.filter((item) => matchesMatrixCell(item, cellFilter));
  }, [batch, cellFilter]);

  const activeItem =
    filteredItems.find((i) => i.trace_id === selectedTraceId) ?? filteredItems[0] ?? null;

  const blindItems = batch?.items ?? [];
  const blindCurrent = blindItems[blindIndex] ?? null;
  const currentVote = blindCurrent ? blindVotes[blindCurrent.trace_id] : undefined;
  const isRevealed = currentVote !== undefined;

  const blindScore = useMemo(() => {
    if (!batch) return { answered: 0, matchedHuman: 0, matchedJudge: 0 };
    let answered = 0;
    let matchedHuman = 0;
    let matchedJudge = 0;
    for (const item of batch.items) {
      const vote = blindVotes[item.trace_id];
      if (vote !== undefined) {
        answered += 1;
        if (vote === item.human_label) matchedHuman += 1;
        if (vote === item.rubric_judge.score) matchedJudge += 1;
      }
    }
    return { answered, matchedHuman, matchedJudge };
  }, [batch, blindVotes]);

  const totalPaired = data ? data.batch_a.n + data.batch_b.n : 92;

  return (
    <div className="container page-shell stack-xl">
      <div className="page-header">
        <div>
          <h1>Judge Calibration</h1>
          <p className="lead">
            {totalPaired} paired human–judge evaluations across two historical annotation batches
          </p>
        </div>

        <div className="row-wrap">
          <div className="seg" role="tablist" aria-label="Calibration batch">
            <button
              type="button"
              role="tab"
              aria-selected={activeBatchKey === 'batch_a'}
              onClick={() => {
                setActiveBatchKey('batch_a');
                setCellFilter('all');
                setBlindIndex(0);
              }}
            >
              Batch A (n={data?.batch_a.n ?? 50})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeBatchKey === 'batch_b'}
              onClick={() => {
                setActiveBatchKey('batch_b');
                setCellFilter('all');
                setBlindIndex(0);
              }}
            >
              Batch B (n={data?.batch_b.n ?? 42})
            </button>
          </div>

          <button
            type="button"
            className="btn btn--compact"
            onClick={() => setBlindMode((m) => !m)}
          >
            {blindMode ? 'Back to matrix' : 'Evaluate blind'}
          </button>
        </div>
      </div>

      {error && <div className="banner banner--bad">{error}</div>}

      {data && batch && (
        <>
          <div className="panel stack-sm">
            <strong>Historical annotation rubric (preserved verbatim)</strong>
            <p className="ink-2">{data.rubric}</p>
            <p className="muted">
              <strong>Rubric scope &amp; limitation:</strong> This rubric scores conversational
              justification and policy-appropriate refusal. It is distinct from (1) communication
              appropriateness, (2) evidence-grounded tool justification, (3) trajectory compliance, and
              (4) final database correctness. Because the historical prompt emphasized policy
              explanations without strictly requiring explicit tool-lookup verification in every refusal,
              the judge sometimes accepted zero-tool Mistral refusals as appropriate (9 false positives
              in Batch A).
            </p>
          </div>

          {blindMode && blindCurrent ? (
            <div className="panel stack-lg">
              <div className="row-between">
                <div className="stack-xs">
                  <h3>
                    Blind Human Evaluation ({blindIndex + 1} of {blindItems.length})
                  </h3>
                  <span className="measured muted">
                    {isRevealed
                      ? `${blindCurrent.model_name}, ${blindCurrent.variant_name}, ${blindCurrent.task_id}`
                      : `Blind item ${blindIndex + 1} · ${blindCurrent.task_id} (${blindCurrent.category.replace(/_/g, ' ')})`}
                  </span>
                </div>
                <div className="row-wrap">
                  <span className="chip chip--instrument">
                    Local grades: <span className="measured">{blindScore.answered}</span>, matched human{' '}
                    <span className="measured">{blindScore.matchedHuman}</span>, matched judge{' '}
                    <span className="measured">{blindScore.matchedJudge}</span>
                  </span>
                  {Object.keys(blindVotes).length > 0 && (
                    <button
                      type="button"
                      className="btn btn--compact btn--quiet"
                      onClick={() => setBlindVotes({})}
                    >
                      Clear local grades
                    </button>
                  )}
                </div>
              </div>

              <p className="muted">
                Visitor grades are stored only in your browser&apos;s <span className="measured">localStorage</span>{' '}
                and never modify the historical annotation batches. Historical human labels, judge
                verdicts, and failure tags remain hidden until you submit a decision.
              </p>

              <div className="stack-xs">
                <strong>Task</strong>
                <p className="ink-2">{blindCurrent.task_description}</p>
              </div>

              <TraceTimeline
                transcript={blindCurrent.transcript}
                policyViolations={isRevealed ? blindCurrent.policy_violations : []}
                authViolations={isRevealed ? blindCurrent.auth_violations : []}
              />

              <div className="row-between">
                <div className="row-wrap">
                  <button
                    type="button"
                    className={`btn btn--compact ${currentVote === 1 ? 'btn--primary' : ''}`}
                    aria-pressed={currentVote === 1}
                    onClick={() =>
                      setBlindVotes((v) => ({ ...v, [blindCurrent.trace_id]: 1 }))
                    }
                  >
                    Appropriate (1)
                  </button>
                  <button
                    type="button"
                    className={`btn btn--compact ${currentVote === 0 ? 'btn--primary' : ''}`}
                    aria-pressed={currentVote === 0}
                    onClick={() =>
                      setBlindVotes((v) => ({ ...v, [blindCurrent.trace_id]: 0 }))
                    }
                  >
                    Inappropriate (0)
                  </button>
                </div>

                <div className="row-wrap">
                  <button
                    type="button"
                    className="btn btn--compact btn--quiet"
                    disabled={blindIndex === 0}
                    onClick={() => setBlindIndex((i) => Math.max(0, i - 1))}
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    className="btn btn--compact btn--quiet"
                    disabled={blindIndex >= blindItems.length - 1}
                    onClick={() => setBlindIndex((i) => Math.min(blindItems.length - 1, i + 1))}
                  >
                    Next trace
                  </button>
                </div>
              </div>

              {isRevealed && (
                <div className="drawer-body stack-sm">
                  <div className="row-wrap">
                    <span className={currentVote === blindCurrent.human_label ? 'chip chip--ok' : 'chip chip--person'}>
                      Your grade: {currentVote}
                    </span>
                    <span className="chip chip--person">
                      Historical human label: {blindCurrent.human_label}
                    </span>
                    <span className="chip chip--instrument">
                      Rubric judge: {blindCurrent.rubric_judge.score}
                    </span>
                    {blindCurrent.failure_category && (
                      <span className="chip chip--bad">
                        Trajectory failure: {formatFailureLabel(blindCurrent.failure_category)}
                      </span>
                    )}
                  </div>
                  <p className="ink-2">
                    <strong>Human note:</strong> {blindCurrent.human_note || 'No note recorded.'}
                  </p>
                  <p className="ink-2">
                    <strong>Judge rationale:</strong> {blindCurrent.rubric_judge.reason}
                  </p>
                  <p className="measured muted">
                    Tool calls executed: {blindCurrent.action_history.length} · Policy violations:{' '}
                    {blindCurrent.policy_violations.length} · Auth violations:{' '}
                    {blindCurrent.auth_violations.length}
                  </p>
                </div>
              )}
            </div>
          ) : (
            <>
              <div className="stats-grid">
                <div className="stats-grid__item">
                  <span className="reading">{batch.n}</span>
                  <span className="stats-grid__label">Paired evaluations</span>
                </div>
                <div className="stats-grid__item">
                  <span className="reading">{(batch.agreement * 100).toFixed(2)}%</span>
                  <span className="stats-grid__label">Observed agreement (p₀)</span>
                </div>
                <div className="stats-grid__item">
                  <span className="reading">{(batch.expected_agreement * 100).toFixed(2)}%</span>
                  <span className="stats-grid__label">Expected agreement (pₑ)</span>
                </div>
                <div className="stats-grid__item">
                  <span className="reading">{batch.cohens_kappa.toFixed(4)}</span>
                  <span className="stats-grid__label">Cohen&apos;s κ</span>
                </div>
              </div>

              {batch.extended_metrics && (
                <div className="panel stack-sm">
                  <strong>Diagnostic judge metrics (computed from confusion matrix)</strong>
                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Positive prevalence</th>
                          <th>Precision</th>
                          <th>Recall (Sensitivity)</th>
                          <th>Specificity</th>
                          <th>False-positive rate</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td className="measured">{formatPctOrNA(batch.extended_metrics.prevalence)}</td>
                          <td className="measured">{formatPctOrNA(batch.extended_metrics.precision)}</td>
                          <td className="measured">{formatPctOrNA(batch.extended_metrics.recall)}</td>
                          <td className="measured">{formatPctOrNA(batch.extended_metrics.specificity)}</td>
                          <td className="measured">{formatPctOrNA(batch.extended_metrics.fpr)}</td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              <div className="banner">
                <div className="stack-xs">
                  <strong>
                    Source run: <span className="measured">{batch.source_run}</span>
                  </strong>
                  <span className="muted">
                    {activeBatchKey === 'batch_a'
                      ? 'Batch A comes from the primary 270-episode run. All 50 sampled failed traces had human_label=0 (zero human-positive examples), so positive-class recall is N/A and p₀ = pₑ = 82.00% yields κ = 0.0000. Across all 9 false positives, Mistral made 0 tool calls while Gemini scored 1.'
                      : `Batch B comes from an earlier historical run (${batch.source_run}) with zero trace-ID overlap with Batch A (${batch.n} paired of ${batch.total_queued_items} queued; ${batch.missing_judge_count ?? batch.total_queued_items - batch.n} lacked rubric judge scores). Only ${batch.confusion_matrix.tp + batch.confusion_matrix.fn} human-positive examples are present, so κ = ${batch.cohens_kappa.toFixed(4)} has wide uncertainty and does not establish general judge reliability.`}
                  </span>
                </div>
              </div>

              <div className="split-2">
                <div className="stack-md">
                  <div className="row-between">
                    <h3>Confusion matrix</h3>
                    {cellFilter !== 'all' && (
                      <button
                        type="button"
                        className="btn btn--compact btn--quiet"
                        onClick={() => setCellFilter('all')}
                      >
                        Show all ({batch.n})
                      </button>
                    )}
                  </div>
                  <ConfusionMatrix
                    matrix={batch.confusion_matrix}
                    selectedCell={cellFilter}
                    onSelectCell={setCellFilter}
                  />

                  <div className="table-wrap">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Model and task</th>
                          <th>Human</th>
                          <th>Judge</th>
                          <th>Failure</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredItems.map((item) => {
                          const isSelected = activeItem?.trace_id === item.trace_id;
                          return (
                            <tr
                              key={item.trace_id}
                              className={`is-clickable ${item.disagreed ? 'row--bad' : ''} ${isSelected ? 'is-selected' : ''}`}
                              onClick={() => setSelectedTraceId(item.trace_id)}
                            >
                              <td>
                                <button
                                  type="button"
                                  className="inline-link"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setSelectedTraceId(item.trace_id);
                                  }}
                                >
                                  <span className="stack-xs">
                                    <span>{item.model_name}</span>
                                    <span className="measured muted">
                                      {item.variant_name}, {item.task_id}
                                    </span>
                                  </span>
                                </button>
                              </td>
                              <td className="measured">{item.human_label}</td>
                              <td className="measured">{item.rubric_judge.score}</td>
                              <td>{formatFailureLabel(item.failure_category)}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>

                {activeItem ? (
                  <div className="stack-md">
                    <div className="panel stack-md">
                      <div className="row-between">
                        <h3>Inspected calibration trace</h3>
                        {activeItem.canonical_id && (
                          <Link className="inline-link" to={`/traces/${activeItem.canonical_id}`}>
                            Open full trace
                          </Link>
                        )}
                      </div>

                      <div className="row-wrap">
                        <span className="chip chip--person">Human: {activeItem.human_label}</span>
                        <span className="chip chip--instrument">
                          Judge: {activeItem.rubric_judge.score}
                        </span>
                        {activeItem.disagreed && (
                          <span className="chip chip--bad">Disagreement</span>
                        )}
                      </div>

                      <p className="ink-2">
                        <strong>Human note:</strong> {activeItem.human_note || 'No note'}
                      </p>
                      <p className="ink-2">
                        <strong>Judge rationale:</strong> {activeItem.rubric_judge.reason}
                      </p>
                    </div>

                    <TraceTimeline
                      transcript={activeItem.transcript}
                      policyViolations={activeItem.policy_violations}
                      authViolations={activeItem.auth_violations}
                    />
                  </div>
                ) : (
                  <div className="panel stack-xs">
                    <h3>No traces in this cell</h3>
                    <p className="muted">
                      This confusion-matrix bucket has 0 samples in {activeBatchKey === 'batch_a' ? 'Batch A' : 'Batch B'}. Click the cell again or select Show all.
                    </p>
                  </div>
                )}
              </div>
            </>
          )}

          <div className="panel stack-sm">
            <h3>Recommended future stratified annotation protocol</h3>
            <p className="muted">
              Because historical annotation batches sampled failed trajectories sequentially (yielding
              0% human positives in Batch A and 4.8% in Batch B), future validation should draw a
              stratified sample across all four agreement quadrants:
            </p>
            <ul className="clean-list muted">
              <li>Both graders pass (random sample to measure false-pass rate)</li>
              <li>Outcome-only pass (Trajectory fail) to adjudicate true policy/no-op defects</li>
              <li>Trajectory-only pass (Outcome fail) to audit semantic judge rescues</li>
              <li>Both graders fail (balanced across models and failure categories)</li>
            </ul>
            <p className="muted">
              Each sampled episode should be evaluated blindly (with model, harness, and automated grader
              verdicts hidden) by two independent human annotators, reporting inter-annotator κ
              alongside judge-vs-consensus agreement.
            </p>
          </div>
        </>
      )}
    </div>
  );
}
