import { formatAbsoluteTime, formatRelativeTime } from '../lib/format';

export function Timestamp({ iso }: { iso: string | null | undefined }): JSX.Element {
  if (!iso) {
    return <span className="text-xs text-unknown">Not recorded</span>;
  }
  return (
    <time
      dateTime={iso}
      title={formatAbsoluteTime(iso)}
      className="tabular-nums text-xs text-ink-muted"
    >
      {formatRelativeTime(iso)}
    </time>
  );
}
