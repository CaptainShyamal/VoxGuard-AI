import { MetricDefinition } from './MetricDefinition';

export interface SummaryBandItem {
  key: string;
  label: string;
  value: string;
  definition: string;
  caption?: string;
  tone?: 'default' | 'critical' | 'high' | 'medium' | 'low' | 'unknown';
}

const TONE_CLASS: Record<NonNullable<SummaryBandItem['tone']>, string> = {
  default: 'text-ink',
  critical: 'text-sev-critical',
  high: 'text-sev-high-ink',
  medium: 'text-sev-medium-ink',
  low: 'text-sev-low',
  unknown: 'text-unknown',
};

export function SummaryBand({ items }: { items: SummaryBandItem[] }): JSX.Element {
  return (
    <section
      aria-label="Key compliance metrics"
      className="grid grid-cols-2 divide-x divide-y divide-line rounded border border-line bg-panel md:grid-cols-5 md:divide-y-0"
    >
      {items.map((item) => (
        <div key={item.key} className="px-4 py-3">
          <MetricDefinition label={item.label} definition={item.definition} />
          <div className={`mt-1 text-xl font-semibold tabular-nums ${TONE_CLASS[item.tone ?? 'default']}`}>
            {item.value}
          </div>
          {item.caption ? <div className="mt-0.5 text-xs text-ink-muted">{item.caption}</div> : null}
        </div>
      ))}
    </section>
  );
}
