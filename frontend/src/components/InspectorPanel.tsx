import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { X } from 'lucide-react';

export function InspectorPanel({
  open,
  title,
  subtitle,
  onClose,
  children,
  inline = false,
}: {
  open: boolean;
  title: string;
  subtitle?: string;
  onClose?: () => void;
  children: ReactNode;
  inline?: boolean;
}): JSX.Element | null {
  const [width, setWidth] = useState(460);
  const draggingRef = useRef(false);

  useEffect(() => {
    if (!open || !onClose) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  useEffect(() => {
    const onMouseMove = (e: MouseEvent) => {
      if (!draggingRef.current) return;
      const next = Math.max(340, Math.min(740, window.innerWidth - e.clientX));
      setWidth(next);
    };
    const onMouseUp = () => {
      draggingRef.current = false;
    };
    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
    return () => {
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };
  }, []);

  if (!open) return null;

  if (inline) {
    return (
      <aside aria-label={title} className="flex flex-col rounded border border-line bg-panel">
        <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
          <div className="min-w-0">
            <h2 className="truncate text-sm font-semibold text-ink">{title}</h2>
            {subtitle ? <p className="truncate text-xs text-ink-muted">{subtitle}</p> : null}
          </div>
          {onClose ? (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close inspector"
              className="rounded p-1 text-ink-muted hover:bg-canvas hover:text-ink"
            >
              <X className="h-4 w-4" strokeWidth={1.5} />
            </button>
          ) : null}
        </div>
        <div className="p-4">{children}</div>
      </aside>
    );
  }

  return (
    <aside
      aria-label={title}
      style={{ width: `${width}px` }}
      className="fixed bottom-0 right-0 top-10 z-30 flex max-w-full flex-col border-l border-line bg-panel shadow-floating"
    >
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize inspector panel"
        onMouseDown={() => {
          draggingRef.current = true;
        }}
        className="absolute bottom-0 left-0 top-0 w-1.5 cursor-col-resize hover:bg-accent/30"
      />
      <div className="flex items-center justify-between border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h2 className="truncate text-sm font-semibold text-ink">{title}</h2>
          {subtitle ? <p className="truncate text-xs text-ink-muted">{subtitle}</p> : null}
        </div>
        {onClose ? (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close inspector"
            className="rounded p-1 text-ink-muted hover:bg-canvas hover:text-ink"
          >
            <X className="h-4 w-4" strokeWidth={1.5} />
          </button>
        ) : null}
      </div>
      <div className="flex-1 overflow-y-auto p-4">{children}</div>
    </aside>
  );
}
