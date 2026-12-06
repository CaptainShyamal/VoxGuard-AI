import { CheckCircle2, Eye, HelpCircle, XCircle } from 'lucide-react';
import type { Verdict } from '../api/types';
import { formatVerdict } from '../lib/format';

export function VerdictBadge({ verdict }: { verdict: Verdict | null | undefined }): JSX.Element {
  const label = formatVerdict(verdict);
  switch (verdict) {
    case 'COMPLIANT':
      return (
        <span
          className="inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-xs font-medium"
          style={{
            color: 'var(--sev-low)',
            borderColor: 'rgba(63, 122, 90, 0.28)',
            backgroundColor: 'rgba(63, 122, 90, 0.08)',
          }}
        >
          <CheckCircle2 className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case 'NON_COMPLIANT':
      return (
        <span
          className="inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-xs font-medium"
          style={{
            color: 'var(--sev-critical)',
            borderColor: 'rgba(179, 38, 30, 0.28)',
            backgroundColor: 'rgba(179, 38, 30, 0.08)',
          }}
        >
          <XCircle className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case 'NEEDS_REVIEW':
      return (
        <span
          className="inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-xs font-medium"
          style={{
            color: 'var(--sev-medium-ink)',
            borderColor: 'rgba(154, 106, 0, 0.28)',
            backgroundColor: 'rgba(154, 106, 0, 0.08)',
          }}
        >
          <Eye className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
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
          <HelpCircle className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
  }
}
