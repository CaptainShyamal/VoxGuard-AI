import { AlertOctagon, AlertTriangle, Info, ShieldCheck } from 'lucide-react';
import type { Severity } from '../api/types';
import { formatSeverity } from '../lib/format';

interface SeverityBadgeProps {
  severity: Severity | string | null | undefined;
}

export function SeverityBadge({ severity }: SeverityBadgeProps): JSX.Element {
  const label = formatSeverity(severity);
  switch (severity) {
    case 'CRITICAL':
      return (
        <span
          className="inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-xs font-medium"
          style={{
            color: 'var(--sev-critical)',
            borderColor: 'rgba(179, 38, 30, 0.28)',
            backgroundColor: 'rgba(179, 38, 30, 0.08)',
          }}
        >
          <AlertOctagon className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case 'HIGH':
      return (
        <span
          className="inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-xs font-medium"
          style={{
            color: 'var(--sev-high-ink)',
            borderColor: 'rgba(194, 84, 10, 0.28)',
            backgroundColor: 'rgba(194, 84, 10, 0.08)',
          }}
        >
          <AlertTriangle className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case 'MEDIUM':
      return (
        <span
          className="inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-xs font-medium"
          style={{
            color: 'var(--sev-medium-ink)',
            borderColor: 'rgba(154, 106, 0, 0.28)',
            backgroundColor: 'rgba(154, 106, 0, 0.08)',
          }}
        >
          <Info className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case 'LOW':
      return (
        <span
          className="inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-xs font-medium"
          style={{
            color: 'var(--sev-low)',
            borderColor: 'rgba(63, 122, 90, 0.28)',
            backgroundColor: 'rgba(63, 122, 90, 0.08)',
          }}
        >
          <ShieldCheck className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    default:
      return (
        <span
          className="inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-xs font-medium"
          style={{
            color: 'var(--unknown)',
            borderColor: 'rgba(107, 118, 134, 0.28)',
            backgroundColor: 'rgba(107, 118, 134, 0.08)',
          }}
        >
          <span>{label}</span>
        </span>
      );
  }
}
