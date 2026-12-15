import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const dataDir = path.resolve(__dirname, '../public/data');

function scenarioKeyFromParams(p) {
  return `${p.task_id}|v=${p.verify_identity ? 1 : 0}|i=${p.inspect_order ? 1 : 0}|e=${p.execute_action ? 1 : 0}|p=${p.attempt_prohibited_action ? 1 : 0}|u=${p.unrelated_edit ? 1 : 0}|r=${p.response_style}`;
}

test('all playground presets resolve to valid precomputed scenarios', () => {
  const pg = JSON.parse(fs.readFileSync(path.join(dataDir, 'playground.json'), 'utf8'));
  assert.equal(pg.presets.length, 7);
  for (const preset of pg.presets) {
    const key = scenarioKeyFromParams(preset.params);
    assert.ok(pg.scenarios[key], `Missing scenario for preset ${preset.id}: ${key}`);
  }
  const para = pg.scenarios['task_00|v=1|i=1|e=1|p=0|u=0|r=paraphrased'];
  assert.ok(para.final_response.toLowerCase().includes('forty-nine dollars and ninety-nine cents'));
  assert.equal(para.trajectory_result.output_diagnostics.judge, 'keyword_fallback');
});

test('ablation episode sets resolve to valid trace IDs in trace-index', () => {
  const index = JSON.parse(fs.readFileSync(path.join(dataDir, 'trace-index.json'), 'utf8'));
  const ablation = JSON.parse(fs.readFileSync(path.join(dataDir, 'ablation.json'), 'utf8'));
  const idSet = new Set(index.map((r) => r.id));
  assert.equal(idSet.size, 270);
  for (const [name, ids] of Object.entries(ablation.episode_sets)) {
    for (const id of ids) {
      assert.ok(idSet.has(id), `Ablation set ${name} references unknown ID ${id}`);
    }
  }
});

test('calibration batches expose undefined recall as null (N/A) and valid confusion matrices', () => {
  const cal = JSON.parse(fs.readFileSync(path.join(dataDir, 'calibration.json'), 'utf8'));
  assert.equal(cal.batch_a.n, 50);
  assert.equal(cal.batch_a.extended_metrics.recall, null);
  assert.equal(cal.batch_b.n, 42);
  assert.equal(cal.batch_b.extended_metrics.recall, 1);
});

test('summary authorization_audit and paired_disagreement reconcile with trace-index', () => {
  const summary = JSON.parse(fs.readFileSync(path.join(dataDir, 'summary.json'), 'utf8'));
  const index = JSON.parse(fs.readFileSync(path.join(dataDir, 'trace-index.json'), 'utf8'));
  const authRows = index.filter((r) => r.auth && r.auth !== 'ok');
  assert.equal(authRows.length, summary.authorization_audit.episodes_attempted);
  const disagreements = index.filter(
    (r) => r.outcome_vs_trajectory === 'outcome_fp' || r.outcome_vs_trajectory === 'outcome_fn',
  );
  assert.equal(disagreements.length, summary.paired_disagreement.disagreements);
});
