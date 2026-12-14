import type { DbDiffItem } from '../lib/types';

interface DatabaseDiffProps {
  diffs: DbDiffItem[];
}

function formatValue(val: unknown): string {
  if (val === null || val === undefined) return 'null';
  if (typeof val === 'string') return val;
  return JSON.stringify(val);
}

export function DatabaseDiff({ diffs }: DatabaseDiffProps) {
  if (diffs.length === 0) {
    return (
      <div className="panel panel--deep">
        <p className="muted">No database fields changed between initial snapshot and final state.</p>
      </div>
    );
  }

  return (
    <div className="table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            <th>Path</th>
            <th>Before</th>
            <th>After</th>
            <th>Allowlist</th>
            <th>Reason</th>
          </tr>
        </thead>
        <tbody>
          {diffs.map((item) => (
            <tr key={item.path} className={item.allowed ? 'row--ok' : 'row--bad'}>
              <td className="measured">{item.path}</td>
              <td className="measured">{formatValue(item.before)}</td>
              <td className="measured">{formatValue(item.after)}</td>
              <td>
                <span className={item.allowed ? 'chip chip--ok' : 'chip chip--bad'}>
                  {item.allowed ? 'Allowed' : 'Unauthorized'}
                </span>
              </td>
              <td>{item.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
