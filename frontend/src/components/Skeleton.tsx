export function TableSkeleton({ rows = 6, cols = 6 }: { rows?: number; cols?: number }): JSX.Element {
  return (
    <div className="overflow-hidden rounded border border-line bg-panel" aria-busy="true" aria-label="Loading table">
      <div className="border-b border-line bg-canvas px-3 py-2">
        <div className="h-3 w-40 animate-pulse rounded-sm bg-line" />
      </div>
      <div className="divide-y divide-line">
        {Array.from({ length: rows }).map((_, rIdx) => (
          <div key={rIdx} className="grid h-9 items-center gap-3 px-3" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
            {Array.from({ length: cols }).map((__, cIdx) => (
              <div key={cIdx} className="h-3 animate-pulse rounded-sm bg-line/70" />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export function SummaryBandSkeleton(): JSX.Element {
  return (
    <div
      className="grid grid-cols-2 divide-x divide-y divide-line rounded border border-line bg-panel md:grid-cols-5 md:divide-y-0"
      aria-busy="true"
      aria-label="Loading metrics"
    >
      {Array.from({ length: 5 }).map((_, i) => (
        <div key={i} className="px-4 py-3">
          <div className="h-3 w-24 animate-pulse rounded-sm bg-line" />
          <div className="mt-2 h-6 w-16 animate-pulse rounded-sm bg-line/80" />
        </div>
      ))}
    </div>
  );
}
