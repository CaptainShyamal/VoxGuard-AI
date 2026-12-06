import { AlertOctagon, RotateCw } from 'lucide-react';
import { ApiClientError } from '../api/client';

export function ErrorState({
  resource,
  error,
  onRetry,
}: {
  resource: string;
  error: unknown;
  onRetry?: () => void;
}): JSX.Element {
  const status = error instanceof ApiClientError ? error.status : 0;
  const msg = error instanceof Error ? error.message : 'Unexpected failure';
  const reqId = error instanceof ApiClientError ? error.requestId : 'unknown';

  const summary =
    status > 0
      ? `Couldn't load ${resource}. The API returned ${status} (${msg}).`
      : `Couldn't load ${resource}. ${msg}.`;

  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded border border-line bg-panel px-4 py-3"
      style={{ borderLeftWidth: '3px', borderLeftColor: 'var(--sev-critical)' }}
    >
      <div className="flex items-start gap-2.5">
        <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0 text-sev-critical" strokeWidth={1.75} aria-hidden="true" />
        <div>
          <p className="text-sm font-medium text-ink">{summary}</p>
          <p className="mt-0.5 font-mono text-xs text-ink-muted">Request id {reqId}</p>
        </div>
      </div>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-1.5 rounded border border-line bg-panel px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas"
        >
          <RotateCw className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
          <span>Retry</span>
        </button>
      ) : null}
    </div>
  );
}
