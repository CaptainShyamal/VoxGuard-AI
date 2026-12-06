import { CheckCircle2, AlertOctagon, X } from 'lucide-react';

export interface ToastMessage {
  id: number;
  kind: 'success' | 'error';
  text: string;
}

export function ToastStack({
  toasts,
  onDismiss,
}: {
  toasts: ToastMessage[];
  onDismiss: (id: number) => void;
}): JSX.Element {
  return (
    <div
      aria-live="polite"
      aria-atomic="true"
      className="pointer-events-none fixed bottom-4 right-4 z-50 flex flex-col gap-2"
    >
      {toasts.map((t) => (
        <div
          key={t.id}
          className="pointer-events-auto flex items-center gap-2 rounded border border-line bg-panel px-3 py-2 text-sm text-ink shadow-floating"
        >
          {t.kind === 'success' ? (
            <CheckCircle2 className="h-4 w-4 shrink-0 text-sev-low" strokeWidth={1.75} aria-hidden="true" />
          ) : (
            <AlertOctagon className="h-4 w-4 shrink-0 text-sev-critical" strokeWidth={1.75} aria-hidden="true" />
          )}
          <span>{t.text}</span>
          <button
            type="button"
            onClick={() => onDismiss(t.id)}
            aria-label="Dismiss notification"
            className="ml-2 text-ink-muted hover:text-ink"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
