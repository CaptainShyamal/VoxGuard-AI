import { AlertOctagon, AlertTriangle, Info, ShieldCheck } from 'lucide-react';
import type { Severity } from '../api/types';

export function EvidenceMarker({
  severity,
  count,
  label,
}: {
  severity: Severity;
  count: number;
  label: string;
}): JSX.Element {
  const title = `${label} (${count})`;
  const props = { className: 'h-3.5 w-3.5 shrink-0', strokeWidth: 1.75, 'aria-label': title };
  switch (severity) {
    case 'CRITICAL':
      return (
        <span title={title} className="inline-flex items-center text-sev-critical">
          <AlertOctagon {...props} />
        </span>
      );
    case 'HIGH':
      return (
        <span title={title} className="inline-flex items-center text-sev-high">
          <AlertTriangle {...props} />
        </span>
      );
    case 'MEDIUM':
      return (
        <span title={title} className="inline-flex items-center text-sev-medium">
          <Info {...props} />
        </span>
      );
    default:
      return (
        <span title={title} className="inline-flex items-center text-sev-low">
          <ShieldCheck {...props} />
        </span>
      );
  }
}
