import { useId, useState } from 'react';
import type { JumpEvents, TranscriptMessage } from '../lib/types';

interface TraceTimelineProps {
  transcript: TranscriptMessage[];
  policyViolations?: string[];
  authViolations?: string[];
  error?: string | null;
  jumpEvents?: JumpEvents;
}

function formatArgs(args: string | Record<string, unknown> | undefined): string {
  if (!args) return '{}';
  if (typeof args === 'string') return args;
  return JSON.stringify(args, null, 2);
}

const JUMP_LABELS: Array<{ key: keyof JumpEvents; label: string }> = [
  { key: 'first_tool_call', label: 'First tool call' },
  { key: 'first_policy_violation', label: 'First policy violation' },
  { key: 'auth_rejection', label: 'Authorization rejection' },
  { key: 'verification_event', label: 'Verification event' },
  { key: 'corrective_action', label: 'Corrective action' },
  { key: 'successful_mutation', label: 'Successful mutation' },
  { key: 'final_response', label: 'Final response' },
];

export function TraceTimeline({
  transcript,
  policyViolations = [],
  authViolations = [],
  error,
  jumpEvents,
}: TraceTimelineProps) {
  const [showSystem, setShowSystem] = useState(false);
  const [highlightedIdx, setHighlightedIdx] = useState<number | null>(null);
  const timelineId = useId();

  const visibleMessages = showSystem
    ? transcript
    : transcript.filter((msg) => msg.role !== 'system');

  const jumpControls = jumpEvents
    ? JUMP_LABELS.filter((item) => {
        const val = jumpEvents[item.key];
        if (val === null || val === undefined) return false;
        if (item.key === 'corrective_action' && val === jumpEvents.verification_event) return false;
        return true;
      }).map((item) =>
        item.key === 'verification_event' &&
        jumpEvents.corrective_action === jumpEvents.verification_event
          ? { ...item, label: 'Verification / corrective action' }
          : item,
      )
    : [];

  const handleJump = (visibleIndex: number) => {
    const targetIndex = showSystem
      ? visibleIndex + transcript.filter((m) => m.role === 'system').length
      : visibleIndex;
    setHighlightedIdx(targetIndex);
    const el = document.getElementById(`${timelineId}-event-${targetIndex}`);
    if (el) {
      const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      el.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'center' });
    }
  };

  return (
    <div className="panel stack-md">
      <div className="row-between">
        <h3>Execution timeline</h3>
        <button
          type="button"
          className="btn btn--compact btn--quiet"
          onClick={() => setShowSystem((prev) => !prev)}
        >
          {showSystem ? 'Hide system prompt' : 'Show system prompt'}
        </button>
      </div>

      {jumpControls.length > 0 && (
        <div className="chip-row" aria-label="Jump to execution event">
          <span className="muted">Jump to:</span>
          {jumpControls.map((ctrl) => {
            const idx = jumpEvents![ctrl.key] as number;
            const resolvedIdx = showSystem
              ? idx + transcript.filter((m) => m.role === 'system').length
              : idx;
            return (
              <button
                key={ctrl.key}
                type="button"
                className="filter-btn"
                aria-pressed={highlightedIdx === resolvedIdx}
                onClick={() => handleJump(idx)}
              >
                {ctrl.label}
              </button>
            );
          })}
        </div>
      )}

      {error && (
        <div className="banner banner--bad">
          <span>Execution error</span>
          <span className="measured">{error}</span>
        </div>
      )}

      {(authViolations.length > 0 || policyViolations.length > 0) && (
        <div className="banner banner--accent">
          <div className="stack-xs">
            <strong>Recorded guardrail violations</strong>
            {Array.from(new Set([...authViolations, ...policyViolations])).map((v) => (
              <span key={v} className="measured">
                {v}
              </span>
            ))}
          </div>
        </div>
      )}

      <ol className="trail">
        {visibleMessages.map((msg, idx) => {
          const roleChip =
            msg.role === 'user'
              ? 'chip chip--person'
              : msg.role === 'tool'
              ? 'chip chip--instrument'
              : 'chip';

          return (
            <li
              key={`${msg.role}-${idx}`}
              id={`${timelineId}-event-${idx}`}
              className={`trail__item ${highlightedIdx === idx ? 'is-highlighted' : ''}`}
            >
              <div className="trail__meta">
                <span className={roleChip}>
                  {msg.role === 'tool' && msg.name ? `tool: ${msg.name}` : msg.role}
                </span>
                <span className="measured muted">event {idx + 1}</span>
              </div>

              {msg.content && <div className="trail__body">{msg.content}</div>}

              {msg.tool_calls && msg.tool_calls.length > 0 && (
                <div className="stack-xs">
                  {msg.tool_calls.map((tc, tIdx) => (
                    <div key={`${tc.id || 'tc'}-${tIdx}`} className="trail__body measured">
                      {tc.function?.name || 'unknown'}({formatArgs(tc.function?.arguments)})
                    </div>
                  ))}
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
