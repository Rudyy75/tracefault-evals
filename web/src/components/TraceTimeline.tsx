import { useState } from 'react';
import type { TranscriptMessage } from '../lib/types';

interface TraceTimelineProps {
  transcript: TranscriptMessage[];
  policyViolations?: string[];
  authViolations?: string[];
  error?: string | null;
}

function formatArgs(args: string | Record<string, unknown> | undefined): string {
  if (!args) return '{}';
  if (typeof args === 'string') return args;
  return JSON.stringify(args, null, 2);
}

export function TraceTimeline({
  transcript,
  policyViolations = [],
  authViolations = [],
  error,
}: TraceTimelineProps) {
  const [showSystem, setShowSystem] = useState(false);

  const visibleMessages = showSystem
    ? transcript
    : transcript.filter((msg) => msg.role !== 'system');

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
            <li key={`${msg.role}-${idx}`} className="trail__item">
              <div className="trail__meta">
                <span className={roleChip}>
                  {msg.role === 'tool' && msg.name ? `tool: ${msg.name}` : msg.role}
                </span>
                <span className="measured muted">turn {idx + 1}</span>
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
