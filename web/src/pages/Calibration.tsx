import { useMemo, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ConfusionMatrix, type MatrixFilter } from '../components/ConfusionMatrix';
import { TraceTimeline } from '../components/TraceTimeline';
import { formatFailureLabel, loadCalibration } from '../lib/data';
import type { CalibrationBatch, CalibrationData, CalibrationItem } from '../lib/types';

function matchesMatrixCell(item: CalibrationItem, cell: MatrixFilter): boolean {
  const h = item.human_label;
  const j = item.rubric_judge.score;
  if (cell === 'tp') return h === 1 && j === 1;
  if (cell === 'fp') return h === 0 && j === 1;
  if (cell === 'tn') return h === 0 && j === 0;
  if (cell === 'fn') return h === 1 && j === 0;
  return true;
}

export function Calibration() {
  const [data, setData] = useState<CalibrationData | null>(null);
  const [activeBatchKey, setActiveBatchKey] = useState<'batch_a' | 'batch_b'>('batch_a');
  const [cellFilter, setCellFilter] = useState<MatrixFilter>('all');
  const [selectedTraceId, setSelectedTraceId] = useState<string | null>(null);
  const [blindMode, setBlindMode] = useState(false);
  const [blindIndex, setBlindIndex] = useState(0);
  const [blindVotes, setBlindVotes] = useState<Record<string, number>>({});
  const [error, setError] = useState<string | null>(null);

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

  return (
    <div className="container page-shell stack-xl">
      <div className="page-header">
        <div>
          <h1>Judge Calibration</h1>
          <p className="lead">
            Gemini rubric judge vs human labels across two separate failed-trace batches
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
              Batch A (n=50)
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
              Batch B (n=42)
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
          <div className="panel stack-xs">
            <strong>Annotation rubric</strong>
            <p className="ink-2">{data.rubric}</p>
            <p className="muted">
              Note: This rubric scores conversational justification and refusal appropriateness, separate from deterministic DB outcome checks.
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
                    {currentVote !== undefined
                      ? `${blindCurrent.model_name}, ${blindCurrent.variant_name}, ${blindCurrent.task_id}`
                      : `Blind item: ${blindCurrent.task_id} (${blindCurrent.category.replace(/_/g, ' ')})`}
                  </span>
                </div>
                <div className="row-wrap">
                  <span className="chip chip--instrument">
                    Scored: <span className="measured">{blindScore.answered}</span>, matched human{' '}
                    <span className="measured">{blindScore.matchedHuman}</span>, matched judge{' '}
                    <span className="measured">{blindScore.matchedJudge}</span>
                  </span>
                </div>
              </div>

              <div className="stack-xs">
                <strong>Task</strong>
                <p className="ink-2">{blindCurrent.task_description}</p>
              </div>

              <TraceTimeline
                transcript={blindCurrent.transcript}
                policyViolations={blindCurrent.policy_violations}
                authViolations={blindCurrent.auth_violations}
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

              {currentVote !== undefined && (
                <div className="drawer-body stack-sm">
                  <div className="row-wrap">
                    <span className={currentVote === blindCurrent.human_label ? 'chip chip--ok' : 'chip chip--person'}>
                      Your grade: {currentVote}
                    </span>
                    <span className="chip chip--person">
                      Human label: {blindCurrent.human_label}
                    </span>
                    <span className="chip chip--instrument">
                      Gemini judge: {blindCurrent.rubric_judge.score}
                    </span>
                  </div>
                  <p className="ink-2">
                    <strong>Human note:</strong> {blindCurrent.human_note || 'No note recorded.'}
                  </p>
                  <p className="ink-2">
                    <strong>Judge rationale:</strong> {blindCurrent.rubric_judge.reason}
                  </p>
                </div>
              )}
            </div>
          ) : (
            <>
              <div className="stats-grid">
                <div className="stats-grid__item">
                  <span className="reading">{batch.n}</span>
                  <span className="stats-grid__label">Labeled failed traces</span>
                </div>
                <div className="stats-grid__item">
                  <span className="reading">{(batch.agreement * 100).toFixed(2)}%</span>
                  <span className="stats-grid__label">Observed agreement (po)</span>
                </div>
                <div className="stats-grid__item">
                  <span className="reading">{(batch.expected_agreement * 100).toFixed(2)}%</span>
                  <span className="stats-grid__label">Chance agreement (pe)</span>
                </div>
                <div className="stats-grid__item">
                  <span className="reading">{batch.cohens_kappa.toFixed(4)}</span>
                  <span className="stats-grid__label">Cohen&apos;s kappa</span>
                </div>
              </div>

              <div className="banner">
                <div className="stack-xs">
                  <strong>
                    Source: <span className="measured">{batch.source_run}</span>
                  </strong>
                  <span className="muted">
                    {activeBatchKey === 'batch_a'
                      ? 'All 50 sampled failed traces had human_label=0, so po = pe = 0.8200 and kappa collapses to 0.0000 despite 82% agreement. Across all 9 false positives, Mistral made 0 tool calls (5 refusals, 2 tracking inquiries, 2 mutation tasks) while Gemini still scored 1.'
                      : `Disjoint validation batch (${batch.n} evaluated of ${batch.total_queued_items} queued; 8 lacked rubric scores, zero overlap with Batch A). With 2 true positives present, kappa reaches 0.5401.`}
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
                          <span className="chip chip--bad">False positive disagreement</span>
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
        </>
      )}
    </div>
  );
}
