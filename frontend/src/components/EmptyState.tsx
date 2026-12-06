import type { ReactNode } from 'react';
import { Inbox } from 'lucide-react';

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}): JSX.Element {
  return (
    <div className="flex flex-col items-start justify-center rounded border border-line bg-panel px-5 py-8">
      <div className="flex items-center gap-2 text-sm font-medium text-ink">
        <Inbox className="h-4 w-4 text-ink-muted" strokeWidth={1.5} aria-hidden="true" />
        <span>{title}</span>
      </div>
      <p className="mt-1 max-w-[72ch] text-sm text-ink-muted">{description}</p>
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  );
}
