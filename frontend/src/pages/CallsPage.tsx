import { useCallback, useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { api, demoScopeParam } from '../api/client';
import type { AnalysisStatus, CallSummaryItem, RiskLevel, Verdict } from '../api/types';
import { useDemoScope } from '../components/AppShell';
import { CopyButton } from '../components/CopyButton';
import { DataTable, type ColumnDef } from '../components/DataTable';
import { EmptyState } from '../components/EmptyState';
import { ErrorState } from '../components/ErrorState';
import { FilterBar, type ActiveFilterChip } from '../components/FilterBar';
import { SeverityBadge } from '../components/SeverityBadge';
import { TableSkeleton } from '../components/Skeleton';
import { StatusBadge } from '../components/StatusBadge';
import { Timestamp } from '../components/Timestamp';
import { VerdictBadge } from '../components/VerdictBadge';
import { formatAnalysisStatus, formatDuration, formatSeverity, formatVerdict } from '../lib/format';

const PAGE_SIZE = 50;
const SCROLL_STORAGE_KEY = 'voxguard_calls_scroll_y';

export function CallsPage(): JSX.Element {
  const [searchParams, setSearchParams] = useSearchParams();
  const [demoScope] = useDemoScope();
  const navigate = useNavigate();
  const location = useLocation();

  const q = searchParams.get('q') ?? '';
  const verdict = searchParams.get('verdict') ?? '';
  const riskLevel = searchParams.get('risk_level') ?? '';
  const status = searchParams.get('status') ?? '';
  const agentId = searchParams.get('agent_id') ?? '';
  const needsAttention = searchParams.get('needs_attention') === 'true';
  const sort = (searchParams.get('sort') as 'started_at' | 'risk_score') || 'started_at';
  const order = (searchParams.get('order') as 'asc' | 'desc') || 'desc';

  const [cursorStack, setCursorStack] = useState<Array<string | null>>([null]);
  const [pageIdx, setPageIdx] = useState(0);
  const [rows, setRows] = useState<CallSummaryItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const currentCursor = cursorStack[pageIdx] ?? undefined;

  const updateFilter = useCallback(
    (patch: Record<string, string | null>) => {
      const next = new URLSearchParams(searchParams);
      for (const [k, v] of Object.entries(patch)) {
        if (!v) next.delete(k);
        else next.set(k, v);
      }
      setCursorStack([null]);
      setPageIdx(0);
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams],
  );

  const clearAll = useCallback(() => {
    const next = new URLSearchParams();
    if (demoScope !== 'all') next.set('demo', demoScope);
    setCursorStack([null]);
    setPageIdx(0);
    setSearchParams(next, { replace: true });
  }, [demoScope, setSearchParams]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await api.listCalls({
        q: q || undefined,
        verdict: verdict || undefined,
        risk_level: riskLevel || undefined,
        status: status || undefined,
        agent_id: agentId || undefined,
        needs_attention: needsAttention ? true : undefined,
        is_demo: demoScopeParam(demoScope),
        sort,
        order,
        limit: PAGE_SIZE,
        cursor: currentCursor,
      });
      setRows(resp.items);
      setNextCursor(resp.next_cursor);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [q, verdict, riskLevel, status, agentId, needsAttention, demoScope, sort, order, currentCursor]);

  useEffect(() => {
    void load();
  }, [load]);

  // Restore scroll position when returning from Call Details
  useEffect(() => {
    if (loading) return;
    try {
      const saved = sessionStorage.getItem(SCROLL_STORAGE_KEY);
      if (saved) {
        window.scrollTo(0, Number(saved));
        sessionStorage.removeItem(SCROLL_STORAGE_KEY);
      }
    } catch {
      // ignore
    }
  }, [loading]);

  const openCall = (call: CallSummaryItem) => {
    try {
      sessionStorage.setItem(SCROLL_STORAGE_KEY, String(window.scrollY));
    } catch {
      // ignore
    }
    navigate({ pathname: `/calls/${call.call_id}`, search: location.search });
  };

  const handleSortChange = (colKey: string) => {
    const mapped = colKey === 'risk' ? 'risk_score' : 'started_at';
    if (sort === mapped) {
      updateFilter({ order: order === 'desc' ? 'asc' : 'desc' });
    } else {
      updateFilter({ sort: mapped, order: 'desc' });
    }
  };

  const chips: ActiveFilterChip[] = useMemo(() => {
    const list: ActiveFilterChip[] = [];
    if (q) list.push({ key: 'q', label: `Search: ${q}`, onRemove: () => updateFilter({ q: null }) });
    if (verdict) {
      list.push({
        key: 'verdict',
        label: `Verdict: ${formatVerdict(verdict as Verdict)}`,
        onRemove: () => updateFilter({ verdict: null }),
      });
    }
    if (riskLevel) {
      list.push({
        key: 'risk_level',
        label: `Risk: ${formatSeverity(riskLevel as RiskLevel)}`,
        onRemove: () => updateFilter({ risk_level: null }),
      });
    }
    if (status) {
      list.push({
        key: 'status',
        label: `Status: ${formatAnalysisStatus(status as AnalysisStatus)}`,
        onRemove: () => updateFilter({ status: null }),
      });
    }
    if (agentId) {
      list.push({
        key: 'agent_id',
        label: `Agent: ${agentId}`,
        onRemove: () => updateFilter({ agent_id: null }),
      });
    }
    if (needsAttention) {
      list.push({
        key: 'needs_attention',
        label: 'Needs attention',
        onRemove: () => updateFilter({ needs_attention: null }),
      });
    }
    return list;
  }, [q, verdict, riskLevel, status, agentId, needsAttention, updateFilter]);

  const columns: ColumnDef<CallSummaryItem>[] = [
    {
      key: 'external_call_id',
      header: 'Call id',
      hideable: false,
      render: (c) => (
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs text-ink">{c.external_call_id}</span>
          <CopyButton value={c.external_call_id} label={`Copy ${c.external_call_id}`} />
          {c.is_demo ? (
            <span className="rounded-sm border border-line bg-canvas px-1 py-0.5 text-2xs text-ink-muted">
              Demo
            </span>
          ) : null}
        </div>
      ),
    },
    {
      key: 'agent_id',
      header: 'Agent',
      render: (c) => <span className="text-xs text-ink">{c.agent_id}</span>,
    },
    {
      key: 'started_at',
      header: 'Started',
      sortable: true,
      render: (c) => <Timestamp iso={c.started_at} />,
    },
    {
      key: 'duration',
      header: 'Duration',
      align: 'right',
      render: (c) => (
        <span className="tabular-nums text-xs text-ink-muted">
          {formatDuration(c.duration_seconds)}
        </span>
      ),
    },
    {
      key: 'verdict',
      header: 'Verdict',
      render: (c) => <VerdictBadge verdict={c.verdict} />,
    },
    {
      key: 'risk',
      header: 'Risk',
      align: 'right',
      sortable: true,
      render: (c) =>
        c.risk_score !== null ? (
          <div className="inline-flex items-center justify-end gap-2">
            <span className="tabular-nums text-xs font-medium text-ink">{c.risk_score}</span>
            <SeverityBadge severity={c.risk_level} />
          </div>
        ) : (
          <span
            className="text-xs text-unknown"
            title="Score is not assigned until analysis completes with deterministic or AI coverage."
          >
            Not scored
          </span>
        ),
    },
    {
      key: 'violations',
      header: 'Violations',
      align: 'right',
      render: (c) => <span className="tabular-nums text-xs text-ink">{c.violation_count}</span>,
    },
    {
      key: 'ai_status',
      header: 'AI status',
      render: (c) => <StatusBadge kind="ai" value={c.ai_evaluation_status} />,
    },
    {
      key: 'status',
      header: 'Analysis',
      render: (c) => <StatusBadge kind="analysis" value={c.status} />,
    },
  ];

  return (
    <div className="space-y-4">
      <FilterBar
        searchValue={q}
        searchPlaceholder="Search external call id"
        onSearchChange={(val) => updateFilter({ q: val || null })}
        chips={chips}
        onClearAll={clearAll}
        controls={
          <>
            <button
              type="button"
              onClick={() =>
                updateFilter({ needs_attention: needsAttention ? null : 'true' })
              }
              aria-pressed={needsAttention}
              className={`h-7 rounded border px-2.5 text-xs font-medium ${
                needsAttention
                  ? 'border-accent bg-accent/10 text-accent'
                  : 'border-line bg-panel text-ink hover:bg-canvas'
              }`}
            >
              Needs attention
            </button>

            <select
              aria-label="Filter by verdict"
              value={verdict}
              onChange={(e) => updateFilter({ verdict: e.target.value || null })}
              className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
            >
              <option value="">All verdicts</option>
              <option value="COMPLIANT">Compliant</option>
              <option value="NON_COMPLIANT">Non-compliant</option>
              <option value="NEEDS_REVIEW">Needs review</option>
              <option value="INCOMPLETE">Incomplete</option>
            </select>

            <select
              aria-label="Filter by risk level"
              value={riskLevel}
              onChange={(e) => updateFilter({ risk_level: e.target.value || null })}
              className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
            >
              <option value="">All risk levels</option>
              <option value="CRITICAL">Critical</option>
              <option value="HIGH">High</option>
              <option value="MEDIUM">Medium</option>
              <option value="LOW">Low</option>
            </select>

            <select
              aria-label="Filter by analysis status"
              value={status}
              onChange={(e) => updateFilter({ status: e.target.value || null })}
              className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
            >
              <option value="">All analysis states</option>
              <option value="COMPLETED">Complete</option>
              <option value="PARTIAL">Partial</option>
              <option value="FAILED">Failed</option>
              <option value="PENDING">Pending</option>
              <option value="RUNNING">Running</option>
            </select>

            <input
              type="text"
              aria-label="Filter by agent id"
              value={agentId}
              onChange={(e) => updateFilter({ agent_id: e.target.value || null })}
              placeholder="Agent id"
              className="h-7 w-28 rounded border border-line bg-panel px-2 text-xs text-ink placeholder:text-ink-muted"
            />
          </>
        }
      />

      {loading ? (
        <TableSkeleton rows={8} cols={8} />
      ) : error ? (
        <ErrorState resource="calls" error={error} onRetry={load} />
      ) : rows.length === 0 ? (
        <EmptyState
          title={chips.length > 0 ? 'No calls match these filters' : 'No calls yet'}
          description={
            chips.length > 0
              ? 'No calls match these filters. Clear filters or widen the date range.'
              : 'No calls yet. Run make demo or send a transcript to POST /api/v1/calls.'
          }
          action={
            chips.length > 0 ? (
              <button
                type="button"
                onClick={clearAll}
                className="rounded border border-line bg-panel px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas"
              >
                Clear filters
              </button>
            ) : undefined
          }
        />
      ) : (
        <DataTable
          columns={columns}
          rows={rows}
          rowKey={(c) => c.call_id}
          sortKey={sort === 'risk_score' ? 'risk' : 'started_at'}
          sortOrder={order}
          onSortChange={handleSortChange}
          selectedKey={selectedId}
          onSelectKey={setSelectedId}
          onRowOpen={openCall}
          pagination={{
            offset: pageIdx * PAGE_SIZE,
            pageSize: PAGE_SIZE,
            hasPrev: pageIdx > 0,
            hasNext: nextCursor !== null,
            onPrev: () => setPageIdx((i) => Math.max(0, i - 1)),
            onNext: () => {
              if (!nextCursor) return;
              setCursorStack((prev) => [...prev.slice(0, pageIdx + 1), nextCursor]);
              setPageIdx((i) => i + 1);
            },
          }}
        />
      )}
    </div>
  );
}
