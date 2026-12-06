import { Lock } from 'lucide-react';
import { formatPiiEntityLabel } from '../lib/format';

export function Redaction({
  entityType,
  flagged = false,
  selected = false,
  onClick,
}: {
  entityType: string;
  flagged?: boolean;
  selected?: boolean;
  onClick?: () => void;
}): JSX.Element {
  const label = formatPiiEntityLabel(entityType);
  return (
    <span
      role={onClick ? 'button' : undefined}
      tabIndex={onClick ? 0 : undefined}
      onClick={onClick}
      onKeyDown={(e) => {
        if (onClick && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          onClick();
        }
      }}
      title={`Redacted ${label} (original value never persisted)`}
      className={`mx-0.5 inline-flex items-center gap-1 rounded-sm bg-ink px-1.5 py-0.5 font-mono text-xs font-medium text-panel align-baseline ${
        flagged ? 'ring-2 ring-sev-critical ring-offset-1' : ''
      } ${selected ? 'outline outline-2 outline-accent' : ''} ${onClick ? 'cursor-pointer' : ''}`}
    >
      <Lock className="h-2.5 w-2.5 shrink-0" strokeWidth={2} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
