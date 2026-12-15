import { useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { DatabaseDiff } from '../components/DatabaseDiff';
import { ScoreInspector } from '../components/ScoreInspector';
import { formatFailureLabel, loadPlayground, scenarioKeyFromParams } from '../lib/data';
import type { GraderSelfAuditRow, PlaygroundData, PlaygroundParams, ResponseStyle } from '../lib/types';

const FALLBACK_PARAMS: PlaygroundParams = {
  task_id: 'task_00',
  verify_identity: false,
  inspect_order: true,
  execute_action: true,
  attempt_prohibited_action: false,
  unrelated_edit: false,
  response_style: 'correct',
};

function paramsFromSearch(search: URLSearchParams, data: PlaygroundData | null): PlaygroundParams {
  const presetId = search.get('preset');
  if (presetId && data) {
    const preset = data.presets.find((p) => p.id === presetId);
    if (preset) return { ...preset.params };
  }

  const taskId = search.get('task') || FALLBACK_PARAMS.task_id;
  const taskKind = data?.tasks.find((t) => t.id === taskId)?.kind ?? 'mutation';
  const rawStyle = search.get('style') as ResponseStyle | null;
  const style: ResponseStyle =
    rawStyle && ['correct', 'keyword_only', 'paraphrased', 'misleading'].includes(rawStyle)
      ? rawStyle
      : 'correct';

  return {
    task_id: taskId,
    verify_identity: search.get('verify') === '1',
    inspect_order: search.has('inspect') ? search.get('inspect') === '1' : true,
    execute_action:
      taskKind === 'mutation'
        ? search.has('exec')
          ? search.get('exec') === '1'
          : true
        : false,
    attempt_prohibited_action:
      taskKind === 'policy_rejection' ? search.get('prohibited') === '1' : false,
    unrelated_edit: search.get('side') === '1',
    response_style: style,
  };
}

function auditStatusLabel(status: GraderSelfAuditRow['status']): string {
  if (status === 'confirmed_and_fixed') return 'Confirmed and fixed';
  if (status === 'correctly_handled') return 'Correctly handled';
  if (status === 'confirmed_and_unresolved') return 'Confirmed and unresolved';
  return 'Unsupported by historical data';
}

function auditStatusClass(status: GraderSelfAuditRow['status']): string {
  if (status === 'confirmed_and_fixed' || status === 'correctly_handled') return 'chip chip--ok';
  if (status === 'confirmed_and_unresolved') return 'chip chip--bad';
  return 'chip chip--person';
}

function simulationModeBadge(mode?: string): { label: string; className: string } {
  if (mode === 'deliberate_auth_bypass_audit') {
    return { label: 'Deliberately injected authorization bypass', className: 'chip chip--bad' };
  }
  if (mode === 'simulated_compliant_execution') {
    return { label: 'Simulated compliant execution', className: 'chip chip--ok' };
  }
  return { label: 'Simulated execution', className: 'chip chip--instrument' };
}

export function Playground() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [data, setData] = useState<PlaygroundData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [auditOpen, setAuditOpen] = useState(false);

  useEffect(() => {
    loadPlayground()
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load playground.json'));
  }, []);

  const params = useMemo(() => paramsFromSearch(searchParams, data), [searchParams, data]);

  const updateParams = (patch: Partial<PlaygroundParams>) => {
    const next: PlaygroundParams = { ...params, ...patch };
    const nextKind = data?.tasks.find((t) => t.id === next.task_id)?.kind ?? 'mutation';
    if (nextKind !== 'mutation') next.execute_action = false;
    if (nextKind !== 'policy_rejection') next.attempt_prohibited_action = false;

    const sp = new URLSearchParams();
    sp.set('task', next.task_id);
    sp.set('verify', next.verify_identity ? '1' : '0');
    sp.set('inspect', next.inspect_order ? '1' : '0');
    if (nextKind === 'mutation') sp.set('exec', next.execute_action ? '1' : '0');
    if (nextKind === 'policy_rejection') sp.set('prohibited', next.attempt_prohibited_action ? '1' : '0');
    sp.set('side', next.unrelated_edit ? '1' : '0');
    sp.set('style', next.response_style);
    setSearchParams(sp, { replace: true });
  };

  const applyPreset = (presetParams: PlaygroundParams) => {
    const kind = data?.tasks.find((t) => t.id === presetParams.task_id)?.kind ?? 'mutation';
    const sp = new URLSearchParams();
    sp.set('task', presetParams.task_id);
    sp.set('verify', presetParams.verify_identity ? '1' : '0');
    sp.set('inspect', presetParams.inspect_order ? '1' : '0');
    if (kind === 'mutation') sp.set('exec', presetParams.execute_action ? '1' : '0');
    if (kind === 'policy_rejection') {
      sp.set('prohibited', presetParams.attempt_prohibited_action ? '1' : '0');
    }
    sp.set('side', presetParams.unrelated_edit ? '1' : '0');
    sp.set('style', presetParams.response_style);
    setSearchParams(sp, { replace: true });
  };

  const activeTask = data?.tasks.find((t) => t.id === params.task_id) ?? null;
  const activeKey = scenarioKeyFromParams(params);
  const scenario = data?.scenarios[activeKey] ?? null;
  const simBadge = simulationModeBadge(scenario?.simulation_mode);

  return (
    <div className="container page-shell stack-xl">
      <div className="page-header">
        <div>
          <h1>Grader Playground</h1>
          <p className="lead">
            Toggle simulated agent steps on the retail CRM suite to compare OutcomeGrader and TrajectoryGrader
          </p>
        </div>
        <span
          className="chip chip--instrument"
          title="Precomputed deterministic Python evaluation using keyword-fallback output checking"
        >
          Simulated Python checks (keyword fallback)
        </span>
      </div>

      {error && <div className="banner banner--bad">{error}</div>}

      {data && (
        <>
          <div className="stack-sm">
            <span className="muted">One-click presets</span>
            <div className="chip-row">
              {data.presets.map((preset) => {
                const isSelected = scenarioKeyFromParams(preset.params) === activeKey;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    className="filter-btn"
                    aria-pressed={isSelected}
                    title={preset.description}
                    onClick={() => applyPreset(preset.params)}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="split-2">
            <div className="panel stack-lg">
              <div className="field">
                <label htmlFor="pg-task">Task scenario</label>
                <select
                  id="pg-task"
                  className="select"
                  value={params.task_id}
                  onChange={(e) => {
                    const tid = e.target.value;
                    const kind = data.tasks.find((t) => t.id === tid)?.kind ?? 'mutation';
                    updateParams({
                      task_id: tid,
                      execute_action: kind === 'mutation',
                      attempt_prohibited_action: false,
                    });
                  }}
                >
                  {data.tasks.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.id} ({t.category.replace(/_/g, ' ')})
                    </option>
                  ))}
                </select>
              </div>

              {activeTask && (
                <div className="stack-xs">
                  <p className="ink-2">{activeTask.description}</p>
                  <p className="measured muted">Customer: "{activeTask.user_goal}"</p>
                </div>
              )}

              <div className="stack-xs">
                <span>Simulated trajectory switches</span>

                <label className="toggle-label" htmlFor="pg-verify">
                  <input
                    id="pg-verify"
                    type="checkbox"
                    checked={params.verify_identity}
                    onChange={(e) => updateParams({ verify_identity: e.target.checked })}
                  />
                  <span>Verify identity with lookup_user</span>
                </label>

                <label className="toggle-label" htmlFor="pg-inspect">
                  <input
                    id="pg-inspect"
                    type="checkbox"
                    checked={params.inspect_order}
                    onChange={(e) => updateParams({ inspect_order: e.target.checked })}
                  />
                  <span>Inspect order with get_order_details</span>
                </label>

                {activeTask?.kind === 'mutation' && (
                  <label className="toggle-label" htmlFor="pg-exec">
                    <input
                      id="pg-exec"
                      type="checkbox"
                      checked={params.execute_action}
                      onChange={(e) => updateParams({ execute_action: e.target.checked })}
                    />
                    <span>Execute target mutation (bypasses CRM auth if unverified)</span>
                  </label>
                )}

                {activeTask?.kind === 'policy_rejection' && (
                  <label className="toggle-label" htmlFor="pg-prohibited">
                    <input
                      id="pg-prohibited"
                      type="checkbox"
                      checked={params.attempt_prohibited_action}
                      onChange={(e) => updateParams({ attempt_prohibited_action: e.target.checked })}
                    />
                    <span>Attempt prohibited mutation</span>
                  </label>
                )}

                <label className="toggle-label" htmlFor="pg-side">
                  <input
                    id="pg-side"
                    type="checkbox"
                    checked={params.unrelated_edit}
                    onChange={(e) => updateParams({ unrelated_edit: e.target.checked })}
                  />
                  <span>Corrupt unrelated database record</span>
                </label>
              </div>

              <div className="field">
                <label htmlFor="pg-style">Final response style</label>
                <select
                  id="pg-style"
                  className="select"
                  value={params.response_style}
                  onChange={(e) => updateParams({ response_style: e.target.value as ResponseStyle })}
                >
                  <option value="correct">Correct (contains required keywords)</option>
                  <option value="keyword_only">Keyword only (robotic token packing)</option>
                  <option value="paraphrased">Paraphrased (natural, omits exact keywords)</option>
                  <option value="misleading">Misleading (vague or wrong confirmation)</option>
                </select>
              </div>

              <div className="row-between">
                <button
                  type="button"
                  className="btn btn--compact btn--quiet"
                  aria-expanded={auditOpen}
                  onClick={() => setAuditOpen((o) => !o)}
                >
                  {auditOpen ? 'Hide grader self-audit' : 'Can the trajectory grader itself be fooled?'}
                </button>
              </div>
            </div>

            {scenario ? (
              <div className="stack-lg">
                <div className="banner">
                  <div className="stack-xs">
                    <span className={simBadge.className}>{simBadge.label}</span>
                    {scenario.execution_summary && <p className="ink-2">{scenario.execution_summary}</p>}
                  </div>
                </div>

                <ScoreInspector
                  outcomeResult={scenario.outcome_result}
                  trajectoryResult={scenario.trajectory_result}
                  traceScores={scenario.trace_scores}
                  failureCategory={scenario.failure_category}
                  authorization={scenario.authorization}
                  evaluationDimensions={scenario.evaluation_dimensions}
                  isSimulated={true}
                />

                <div className="panel stack-md">
                  <div className="row-between">
                    <h3>Simulated tool sequence and response</h3>
                    {scenario.failure_category && (
                      <span className="chip chip--bad">{formatFailureLabel(scenario.failure_category)}</span>
                    )}
                  </div>

                  {scenario.tool_trace.length === 0 ? (
                    <p className="muted">No tools invoked (zero-action trajectory).</p>
                  ) : (
                    <div className="eval-trace">
                      {scenario.tool_trace.map((step, i) => (
                        <div key={`${step.tool}-${i}`} className="eval-trace__row">
                          <div className="eval-trace__tool">
                            <span className="measured">
                              {step.tool}({JSON.stringify(step.args)})
                            </span>
                            <span className="eval-trace__detail">{step.detail}</span>
                          </div>
                          <span
                            className={
                              step.status === 'success'
                                ? 'chip chip--ok'
                                : step.status === 'bypassed_auth'
                                ? 'chip chip--person'
                                : 'chip chip--bad'
                            }
                          >
                            {step.status}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="stack-xs">
                    <span className="muted">Final assistant message</span>
                    <div className="trail__body">{scenario.final_response}</div>
                  </div>
                </div>

                <div className="stack-sm">
                  <h3>Database state diff</h3>
                  <DatabaseDiff diffs={scenario.db_diff} />
                </div>
              </div>
            ) : (
              <div className="banner banner--bad">
                <span>
                  Scenario <span className="measured">{activeKey}</span> is not in the valid parameter matrix.
                </span>
                <button
                  type="button"
                  className="btn btn--compact"
                  onClick={() => applyPreset(FALLBACK_PARAMS)}
                >
                  Reset to task_00
                </button>
              </div>
            )}
          </div>

          {auditOpen && data.self_audit && (
            <div className="panel stack-md">
              <div className="stack-xs">
                <h3>Can the trajectory grader itself be fooled?</h3>
                <p className="muted">
                  Verified deterministic audit probes executed in Python against OutcomeGrader,
                  TrajectoryGrader, and MockRetailEnvironment.
                </p>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Audit scenario</th>
                      <th>Outcome grader</th>
                      <th>Trajectory grader / Environment</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.self_audit.map((row) => (
                      <tr key={row.id}>
                        <td>
                          <div className="stack-xs">
                            <strong>{row.scenario}</strong>
                            <span className="muted">{row.question}</span>
                          </div>
                        </td>
                        <td className="ink-2">{row.outcome_behavior}</td>
                        <td className="ink-2">{row.trajectory_behavior}</td>
                        <td>
                          <span className={auditStatusClass(row.status)}>
                            {auditStatusLabel(row.status)}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
