import { useEffect, useRef } from 'react';
import type { ReactNode } from 'react';

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  danger = false,
  confirmDisabled = false,
  children,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  description: string;
  confirmLabel: string;
  danger?: boolean;
  confirmDisabled?: boolean;
  children?: ReactNode;
  onConfirm: () => void;
  onCancel: () => void;
}): JSX.Element | null {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (open && !el.open) {
      el.showModal();
    } else if (!open && el.open) {
      el.close();
    }
  }, [open]);

  if (!open) return null;

  return (
    <dialog
      ref={dialogRef}
      onCancel={(e) => {
        e.preventDefault();
        onCancel();
      }}
      aria-labelledby="confirm-dialog-title"
      className="w-full max-w-md rounded border border-line bg-panel p-5 text-ink shadow-floating backdrop:bg-ink/30"
    >
      <h2 id="confirm-dialog-title" className="text-base font-semibold text-ink">
        {title}
      </h2>
      <p className="mt-1 text-sm text-ink-muted">{description}</p>
      {children ? <div className="mt-3">{children}</div> : null}
      <div className="mt-4 flex justify-end gap-2">
        <button
          type="button"
          onClick={onCancel}
          className="rounded border border-line bg-panel px-3 py-1.5 text-sm font-medium text-ink hover:bg-canvas"
        >
          Cancel
        </button>
        <button
          type="button"
          disabled={confirmDisabled}
          onClick={onConfirm}
          className={`rounded px-3 py-1.5 text-sm font-medium text-panel disabled:opacity-50 ${
            danger ? 'bg-sev-critical hover:opacity-90' : 'bg-accent hover:opacity-90'
          }`}
        >
          {confirmLabel}
        </button>
      </div>
    </dialog>
  );
}
