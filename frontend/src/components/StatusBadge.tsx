import { Check, Clock, AlertCircle, MinusCircle, RefreshCw } from 'lucide-react';
import type { AiEvaluationStatus, AnalysisStatus, IncidentStatus } from '../api/types';
import { formatAiEvalStatus, formatAnalysisStatus, formatIncidentStatus } from '../lib/format';

export function StatusBadge({
  kind,
  value,
}: {
  kind: 'analysis' | 'ai' | 'incident';
  value: AnalysisStatus | AiEvaluationStatus | IncidentStatus | null | undefined;
}): JSX.Element {
  if (kind === 'analysis') {
    const v = value as AnalysisStatus | null | undefined;
    const label = formatAnalysisStatus(v);
    if (v === 'COMPLETED') {
      return (
        <span className="inline-flex items-center gap-1 rounded-sm border border-line bg-panel px-1.5 py-0.5 text-xs text-sev-low">
          <Check className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    }
    if (v === 'PARTIAL') {
      return (
        <span className="inline-flex items-center gap-1 rounded-sm border border-line bg-panel px-1.5 py-0.5 text-xs text-sev-medium-ink">
          <AlertCircle className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    }
    if (v === 'FAILED') {
      return (
        <span className="inline-flex items-center gap-1 rounded-sm border border-line bg-panel px-1.5 py-0.5 text-xs text-sev-critical">
          <MinusCircle className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-sm border border-line bg-panel px-1.5 py-0.5 text-xs text-unknown">
        <Clock className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
        <span>{label}</span>
      </span>
    );
  }

  if (kind === 'ai') {
    const v = value as AiEvaluationStatus | null | undefined;
    const label = formatAiEvalStatus(v);
    const tone =
      v === 'COMPLETED'
        ? 'text-sev-low'
        : v === 'FAILED'
          ? 'text-sev-critical'
          : v === 'UNAVAILABLE'
            ? 'text-sev-medium-ink'
            : 'text-unknown';
    return (
      <span className={`inline-flex items-center gap-1 rounded-sm border border-line bg-panel px-1.5 py-0.5 text-xs ${tone}`}>
        <span>{label}</span>
      </span>
    );
  }

  const v = value as IncidentStatus;
  const label = formatIncidentStatus(v);
  const style =
    v === 'OPEN'
      ? { color: 'var(--sev-critical)', bg: 'rgba(179, 38, 30, 0.08)' }
      : v === 'INVESTIGATING'
        ? { color: 'var(--sev-medium-ink)', bg: 'rgba(154, 106, 0, 0.08)' }
        : v === 'RESOLVED'
          ? { color: 'var(--sev-low)', bg: 'rgba(63, 122, 90, 0.08)' }
          : { color: 'var(--unknown)', bg: 'rgba(107, 118, 134, 0.08)' };

  return (
    <span
      className="inline-flex items-center gap-1 rounded-sm border border-line px-1.5 py-0.5 text-xs font-medium"
      style={{ color: style.color, backgroundColor: style.bg }}
    >
      {v === 'INVESTIGATING' ? <RefreshCw className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" /> : null}
      <span>{label}</span>
    </span>
  );
}
