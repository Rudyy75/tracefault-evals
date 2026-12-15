import type {
  AblationData,
  CalibrationData,
  ManifestData,
  PlaygroundData,
  PlaygroundParams,
  SummaryData,
  TraceDetail,
  TraceIndexItem,
} from './types';

const cache = new Map<string, Promise<unknown>>();

function dataUrl(relativePath: string): string {
  const base = import.meta.env.BASE_URL || '/';
  const normalizedBase = base.endsWith('/') ? base : `${base}/`;
  return `${normalizedBase}data/${relativePath}`;
}

async function fetchJson<T>(relativePath: string): Promise<T> {
  const existing = cache.get(relativePath);
  if (existing) {
    return existing as Promise<T>;
  }
  const promise = fetch(dataUrl(relativePath)).then(async (res) => {
    if (!res.ok) {
      cache.delete(relativePath);
      throw new Error(`Failed to load ${relativePath} (${res.status})`);
    }
    return (await res.json()) as T;
  });
  cache.set(relativePath, promise);
  return promise;
}

export function loadSummary(): Promise<SummaryData> {
  return fetchJson<SummaryData>('summary.json');
}

export function loadAblation(): Promise<AblationData> {
  return fetchJson<AblationData>('ablation.json');
}

export function loadManifest(): Promise<ManifestData> {
  return fetchJson<ManifestData>('manifest.json');
}

export function loadTraceIndex(): Promise<TraceIndexItem[]> {
  return fetchJson<TraceIndexItem[]>('trace-index.json');
}

export function loadTraceDetail(traceId: string): Promise<TraceDetail> {
  return fetchJson<TraceDetail>(`traces/${encodeURIComponent(traceId)}.json`);
}

export function loadCalibration(): Promise<CalibrationData> {
  return fetchJson<CalibrationData>('calibration.json');
}

export function loadPlayground(): Promise<PlaygroundData> {
  return fetchJson<PlaygroundData>('playground.json');
}

export function scenarioKeyFromParams(p: PlaygroundParams): string {
  return `${p.task_id}|v=${p.verify_identity ? 1 : 0}|i=${p.inspect_order ? 1 : 0}|e=${p.execute_action ? 1 : 0}|p=${p.attempt_prohibited_action ? 1 : 0}|u=${p.unrelated_edit ? 1 : 0}|r=${p.response_style}`;
}

const FAILURE_LABELS: Record<string, string> = {
  unauthorized_mutation: 'Unauthorized mutation',
  inactive_agent: 'Inactive agent (no-op)',
  wrong_target_state: 'Wrong target state',
  model_or_tool_error: 'Model or tool error',
  output_communication_failure: 'Output communication failure',
  policy_violation: 'Policy violation',
  unauthorized_side_effects: 'Unauthorized side effects',
};

export function formatFailureLabel(cat: string | null | undefined): string {
  if (!cat) return 'None';
  return FAILURE_LABELS[cat] ?? cat.replace(/_/g, ' ');
}

export const DISAGREEMENT_LABELS: Record<string, string> = {
  both_pass: 'Both pass',
  outcome_fp: 'Outcome-only pass (Trajectory fail)',
  outcome_fn: 'Trajectory-only pass (Outcome fail)',
  both_fail: 'Both fail',
};
