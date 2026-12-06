import { HelpCircle } from 'lucide-react';

export function MetricDefinition({
  label,
  definition,
}: {
  label: string;
  definition: string;
}): JSX.Element {
  return (
    <span className="inline-flex items-center gap-1 text-xs text-ink-muted" title={definition}>
      <span>{label}</span>
      <HelpCircle className="h-3 w-3 shrink-0 text-ink-muted" strokeWidth={1.5} aria-label={definition} />
    </span>
  );
}
