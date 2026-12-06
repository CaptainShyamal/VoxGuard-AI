import { useEffect, useRef } from 'react';
import type { ReactNode } from 'react';
import { Search, X } from 'lucide-react';

export interface ActiveFilterChip {
  key: string;
  label: string;
  onRemove: () => void;
}

export function FilterBar({
  searchValue,
  searchPlaceholder = 'Search',
  onSearchChange,
  controls,
  chips = [],
  onClearAll,
}: {
  searchValue?: string;
  searchPlaceholder?: string;
  onSearchChange?: (val: string) => void;
  controls?: ReactNode;
  chips?: ActiveFilterChip[];
  onClearAll?: () => void;
}): JSX.Element {
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (
        e.key === '/' &&
        document.activeElement?.tagName !== 'INPUT' &&
        document.activeElement?.tagName !== 'TEXTAREA' &&
        document.activeElement?.tagName !== 'SELECT'
      ) {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 rounded border border-line bg-panel px-3 py-2">
        {onSearchChange !== undefined ? (
          <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
              strokeWidth={1.5}
              aria-hidden="true"
            />
            <input
              ref={inputRef}
              type="search"
              value={searchValue ?? ''}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder={searchPlaceholder}
              aria-label={searchPlaceholder}
              className="h-7 w-full rounded border border-line bg-canvas/40 pl-8 pr-2 text-sm text-ink placeholder:text-ink-muted"
            />
          </div>
        ) : null}
        {controls}
      </div>

      {chips.length > 0 ? (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {chips.map((chip) => (
            <span
              key={chip.key}
              className="inline-flex items-center gap-1 rounded-sm border border-line bg-panel px-2 py-0.5 text-ink"
            >
              <span>{chip.label}</span>
              <button
                type="button"
                onClick={chip.onRemove}
                aria-label={`Remove ${chip.label} filter`}
                className="text-ink-muted hover:text-ink"
              >
                <X className="h-3 w-3" strokeWidth={1.5} />
              </button>
            </span>
          ))}
          {onClearAll ? (
            <button
              type="button"
              onClick={onClearAll}
              className="ml-1 text-xs font-medium text-accent hover:underline"
            >
              Clear filters
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
