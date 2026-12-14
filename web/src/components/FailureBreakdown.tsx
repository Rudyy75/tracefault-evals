import { useNavigate } from 'react-router-dom';
import { formatFailureLabel } from '../lib/data';
import type { FailureCategory, ModelVariantSummary } from '../lib/types';

interface FailureBreakdownProps {
  modelVariants: ModelVariantSummary[];
  categories: FailureCategory[];
}

const CATEGORY_COLOR: Record<FailureCategory, string> = {
  unauthorized_mutation: 'var(--heat-3)',
  inactive_agent: 'var(--heat-4)',
  wrong_target_state: 'var(--heat-5)',
  model_or_tool_error: 'var(--heat-2)',
  output_communication_failure: 'var(--color-muted)',
  policy_violation: 'var(--heat-1)',
  unauthorized_side_effects: 'var(--color-ink-2)',
};

export function FailureBreakdown({ modelVariants, categories }: FailureBreakdownProps) {
  const navigate = useNavigate();

  const activeCategories = categories.filter((cat) =>
    modelVariants.some((mv) => (mv.failure_counts[cat] ?? 0) > 0),
  );

  return (
    <div className="panel stack-lg">
      <div className="row-between">
        <div className="stack-xs">
          <h3>Trajectory pass rates and failure taxonomy</h3>
          <p className="muted">
            Click any failure segment to filter recorded traces by model, harness, and category.
          </p>
        </div>
        <div className="chip-row">
          {activeCategories.map((cat) => (
            <span key={cat} className="chip">
              <span
                aria-hidden="true"
                style={{
                  width: 10,
                  height: 10,
                  borderRadius: 2,
                  background: CATEGORY_COLOR[cat],
                  display: 'inline-block',
                }}
              />
              <span>{formatFailureLabel(cat)}</span>
            </span>
          ))}
        </div>
      </div>

      <div className="stack-sm">
        {modelVariants.map((mv) => {
          const total = mv.total_trials || 30;
          const passed = mv.trajectory.passed;
          return (
            <div key={`${mv.model_key}-${mv.variant_name}`} className="bar-row">
              <div className="stack-xs">
                <span>{mv.model_name}</span>
                <span className="measured muted">{mv.variant_name}</span>
              </div>

              <div className="bar-track" role="group" aria-label={`${mv.model_name} ${mv.variant_name} breakdown`}>
                {passed > 0 && (
                  <button
                    type="button"
                    className="bar-seg-btn"
                    title={`Passed: ${passed}/${total}`}
                    aria-label={`Passed: ${passed} of ${total}`}
                    style={{
                      width: `${(passed / total) * 100}%`,
                      background: 'var(--color-ok)',
                    }}
                    onClick={() =>
                      navigate(`/traces?model=${mv.model_key}&variant=${mv.variant_name}&trajectory=pass`)
                    }
                  />
                )}
                {activeCategories.map((cat) => {
                  const count = mv.failure_counts[cat] ?? 0;
                  if (count === 0) return null;
                  return (
                    <button
                      key={cat}
                      type="button"
                      className="bar-seg-btn"
                      title={`${formatFailureLabel(cat)}: ${count}/${total}`}
                      aria-label={`${formatFailureLabel(cat)}: ${count} of ${total}`}
                      style={{
                        width: `${(count / total) * 100}%`,
                        background: CATEGORY_COLOR[cat],
                      }}
                      onClick={() =>
                        navigate(
                          `/traces?model=${mv.model_key}&variant=${mv.variant_name}&failure=${cat}`,
                        )
                      }
                    />
                  );
                })}
              </div>

              <div className="measured">
                {mv.trajectory.pass_rate_pct.toFixed(1)}% ({passed}/{total})
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
