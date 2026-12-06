import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { ArrowDown, ArrowUp, ArrowUpDown, Columns3 } from 'lucide-react';

export interface ColumnDef<T> {
  key: string;
  header: string;
  align?: 'left' | 'right';
  sortable?: boolean;
  hideable?: boolean;
  defaultHidden?: boolean;
  render: (row: T) => ReactNode;
}

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  sortKey,
  sortOrder,
  onSortChange,
  onRowOpen,
  selectedKey,
  onSelectKey,
  pagination,
  enableColumnToggle = true,
}: {
  columns: ColumnDef<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  sortKey?: string;
  sortOrder?: 'asc' | 'desc';
  onSortChange?: (key: string) => void;
  onRowOpen?: (row: T) => void;
  selectedKey?: string | null;
  onSelectKey?: (key: string) => void;
  pagination?: {
    offset: number;
    pageSize: number;
    hasPrev: boolean;
    hasNext: boolean;
    onPrev: () => void;
    onNext: () => void;
  };
  enableColumnToggle?: boolean;
}): JSX.Element {
  const [hiddenCols, setHiddenCols] = useState<Set<string>>(
    () => new Set(columns.filter((c) => c.defaultHidden).map((c) => c.key)),
  );
  const [colMenuOpen, setColMenuOpen] = useState(false);

  const visibleColumns = columns.filter((c) => !hiddenCols.has(c.key));

  // j / k / Enter keyboard navigation on table rows
  useEffect(() => {
    if (rows.length === 0 || (!onRowOpen && !onSelectKey)) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = document.activeElement?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.key !== 'j' && e.key !== 'k' && e.key !== 'Enter') return;

      const keys = rows.map(rowKey);
      const curIdx = selectedKey ? keys.indexOf(selectedKey) : -1;

      if (e.key === 'j') {
        e.preventDefault();
        const nextIdx = curIdx < keys.length - 1 ? curIdx + 1 : 0;
        onSelectKey?.(keys[nextIdx]);
      } else if (e.key === 'k') {
        e.preventDefault();
        const prevIdx = curIdx > 0 ? curIdx - 1 : keys.length - 1;
        onSelectKey?.(keys[prevIdx]);
      } else if (e.key === 'Enter' && curIdx >= 0 && onRowOpen) {
        e.preventDefault();
        onRowOpen(rows[curIdx]);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [rows, rowKey, selectedKey, onSelectKey, onRowOpen]);

  const toggleCol = (key: string) => {
    setHiddenCols((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else if (visibleColumns.length > 1) next.add(key);
      return next;
    });
  };

  const startNum = rows.length === 0 ? 0 : (pagination?.offset ?? 0) + 1;
  const endNum = (pagination?.offset ?? 0) + rows.length;

  return (
    <div className="rounded border border-line bg-panel">
      {enableColumnToggle && columns.some((c) => c.hideable !== false) ? (
        <div className="relative flex items-center justify-end border-b border-line px-3 py-1.5">
          <button
            type="button"
            onClick={() => setColMenuOpen((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded border border-line bg-panel px-2 py-1 text-xs text-ink-muted hover:text-ink"
          >
            <Columns3 className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
            <span>Columns</span>
          </button>
          {colMenuOpen ? (
            <div className="absolute right-3 top-9 z-20 w-48 rounded border border-line bg-panel p-2 shadow-floating">
              <div className="mb-1 text-xs font-medium text-ink-muted">Visible columns</div>
              {columns
                .filter((c) => c.hideable !== false)
                .map((c) => (
                  <label
                    key={c.key}
                    className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 text-xs text-ink hover:bg-canvas"
                  >
                    <input
                      type="checkbox"
                      checked={!hiddenCols.has(c.key)}
                      onChange={() => toggleCol(c.key)}
                      className="rounded border-line accent-accent"
                    />
                    <span>{c.header}</span>
                  </label>
                ))}
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-sm">
          <thead className="sticky top-0 z-10 border-b border-line bg-canvas text-xs font-medium text-ink-muted">
            <tr>
              {visibleColumns.map((col) => {
                const isSorted = sortKey === col.key;
                return (
                  <th
                    key={col.key}
                    className={`h-9 whitespace-nowrap px-3 font-medium ${
                      col.align === 'right' ? 'text-right' : 'text-left'
                    }`}
                  >
                    {col.sortable && onSortChange ? (
                      <button
                        type="button"
                        onClick={() => onSortChange(col.key)}
                        className="inline-flex items-center gap-1 hover:text-ink"
                      >
                        <span>{col.header}</span>
                        {isSorted ? (
                          sortOrder === 'asc' ? (
                            <ArrowUp className="h-3 w-3 text-ink" strokeWidth={1.75} />
                          ) : (
                            <ArrowDown className="h-3 w-3 text-ink" strokeWidth={1.75} />
                          )
                        ) : (
                          <ArrowUpDown className="h-3 w-3 opacity-50" strokeWidth={1.5} />
                        )}
                      </button>
                    ) : (
                      col.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((row) => {
              const id = rowKey(row);
              const selected = selectedKey === id;
              return (
                <tr
                  key={id}
                  onClick={() => {
                    onSelectKey?.(id);
                    onRowOpen?.(row);
                  }}
                  className={`h-9 transition-colors duration-100 ${
                    onRowOpen || onSelectKey ? 'cursor-pointer' : ''
                  } ${selected ? 'bg-accent/[0.06]' : 'hover:bg-canvas/70'}`}
                >
                  {visibleColumns.map((col) => (
                    <td
                      key={col.key}
                      className={`whitespace-nowrap px-3 py-1.5 ${
                        col.align === 'right' ? 'text-right tabular-nums' : 'text-left'
                      }`}
                    >
                      {col.render(row)}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {pagination ? (
        <div className="flex items-center justify-between border-t border-line px-3 py-2 text-xs text-ink-muted">
          <span className="tabular-nums">
            Showing {startNum}–{endNum}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={!pagination.hasPrev}
              onClick={pagination.onPrev}
              className="rounded border border-line bg-panel px-2.5 py-1 text-xs font-medium text-ink disabled:opacity-40 hover:bg-canvas"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={!pagination.hasNext}
              onClick={pagination.onNext}
              className="rounded border border-line bg-panel px-2.5 py-1 text-xs font-medium text-ink disabled:opacity-40 hover:bg-canvas"
            >
              Next
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
