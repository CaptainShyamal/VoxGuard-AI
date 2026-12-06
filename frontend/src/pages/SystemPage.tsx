import { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import type { AnalysisStatus, AuditLogItem, SystemInvariantsResponse, SystemStatus } from '../api/types';
import { DataTable, type ColumnDef } from '../components/DataTable';
import { EmptyState } from '../components/EmptyState';
import { ErrorState } from '../components/ErrorState';
import { TableSkeleton } from '../components/Skeleton';
import { StatusBadge } from '../components/StatusBadge';
import { Timestamp } from '../components/Timestamp';

export function SystemPage(): JSX.Element {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [invariants, setInvariants] = useState<SystemInvariantsResponse | null>(null);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [checkedAt, setCheckedAt] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [st, inv, logs] = await Promise.all([
        api.getSystemStatus(),
        api.getSystemInvariants(),
        api.getAuditLogs({ limit: 40 }),
      ]);
      setStatus(st);
      setInvariants(inv);
      setAuditLogs(logs.items);
      setCheckedAt(new Date().toISOString());
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return (
      <div className="space-y-6">
        <TableSkeleton rows={5} cols={4} />
        <TableSkeleton rows={6} cols={3} />
      </div>
    );
  }

  if (error || !status || !invariants) {
    return <ErrorState resource="system health" error={error} onRetry={load} />;
  }

  const formatSystemLlmState = (raw: string): string => {
    const cleaned = raw.replace(/_/g, ' ').trim();
    return cleaned ? cleaned.charAt(0).toUpperCase() + cleaned.slice(1).toLowerCase() : 'Unknown';
  };

  const componentRows = [
    {
      name: 'API process',
      state: status.api_status === 'ok' ? 'Healthy' : 'Degraded',
      ok: status.api_status === 'ok',
      detail: 'FastAPI serving authenticated endpoints',
    },
    {
      name: 'Database',
      state: status.database_connected ? 'Connected' : 'Unreachable',
      ok: status.database_connected,
      detail: `${status.database_source === 'local' ? 'Local' : status.database_source === 'supabase' ? 'Supabase' : 'External'}, ${status.database_version ?? 'No version reported'}`,
    },
    {
      name: 'LLM provider',
      state: formatSystemLlmState(status.llm_status),
      ok: status.llm_status === 'healthy',
      detail: `${status.llm_provider}${status.llm_model ? ` (${status.llm_model})` : ''}, fallback ${
        status.llm_fallback_enabled ? 'enabled' : 'disabled'
      }`,
    },
    {
      name: 'Job queue',
      state: status.queue_depth === 0 ? 'Idle' : `${status.queue_depth} queued`,
      ok: true,
      detail: `Queued ${status.jobs_by_status.QUEUED ?? 0}, Leased ${status.jobs_by_status.LEASED ?? 0}, Dead ${status.jobs_by_status.DEAD ?? 0}${
        status.oldest_queued_age_seconds !== null
          ? `, Oldest ${status.oldest_queued_age_seconds}s`
          : ''
      }`,
    },
    {
      name: 'Worker latency',
      state: status.latency_p95_ms !== null ? `p95 ${status.latency_p95_ms} ms` : 'Not measured',
      ok: true,
      detail: `p50 ${status.latency_p50_ms ?? 'Not measured'} ms, Completed ${status.analyses_by_status.COMPLETED ?? 0}, Partial ${status.analyses_by_status.PARTIAL ?? 0}, Failed ${status.analyses_by_status.FAILED ?? 0}`,
    },
  ];

  const auditColumns: ColumnDef<AuditLogItem>[] = [
    {
      key: 'id',
      header: 'Seq',
      align: 'right',
      render: (l) => <span className="font-mono text-xs text-ink-muted">{l.id}</span>,
    },
    {
      key: 'event_type',
      header: 'Event',
      hideable: false,
      render: (l) => <span className="font-mono text-xs text-ink">{l.event_type}</span>,
    },
    {
      key: 'entity',
      header: 'Entity',
      render: (l) => (
        <span className="text-xs text-ink-muted">
          {l.entity_type} {l.entity_id ? l.entity_id.slice(0, 8) : ''}
        </span>
      ),
    },
    {
      key: 'actor',
      header: 'Actor',
      render: (l) => <span className="text-xs text-ink">{l.actor}</span>,
    },
    {
      key: 'occurred_at',
      header: 'Time',
      render: (l) => <Timestamp iso={l.occurred_at} />,
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div className="text-xs text-ink-muted">
          Last checked <Timestamp iso={checkedAt} />
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex h-7 items-center gap-1.5 rounded border border-line bg-panel px-2.5 text-xs font-medium text-ink hover:bg-canvas"
        >
          <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
          <span>Refresh checks</span>
        </button>
      </div>

      <section className="overflow-hidden rounded border border-line bg-panel">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-line bg-canvas text-xs font-medium text-ink-muted">
            <tr className="h-9">
              <th className="px-3 font-medium">Component</th>
              <th className="px-3 font-medium">State</th>
              <th className="px-3 font-medium">Detail</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line text-xs">
            {componentRows.map((c) => (
              <tr key={c.name} className="h-9">
                <td className="px-3 font-medium text-ink">{c.name}</td>
                <td className={`px-3 font-medium ${c.ok ? 'text-sev-low' : 'text-sev-critical'}`}>
                  {c.state}
                </td>
                <td className="px-3 text-ink-muted">{c.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-ink">Live database invariant checks</h2>
        <div className="overflow-hidden rounded border border-line bg-panel">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line bg-canvas text-xs font-medium text-ink-muted">
              <tr className="h-9">
                <th className="px-3 font-medium">Invariant check</th>
                <th className="px-3 font-medium">Description</th>
                <th className="px-3 text-right font-medium">Violations</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line text-xs">
              {invariants.checks.map((chk) => (
                <tr key={chk.name} className="h-9">
                  <td className="px-3 font-mono text-ink">{chk.name}</td>
                  <td className="px-3 text-ink-muted">{chk.description}</td>
                  <td className="px-3 text-right tabular-nums">
                    {chk.violation_count === 0 ? (
                      <span className="text-ink-muted">0 violations</span>
                    ) : (
                      <Link
                        to="/calls?needs_attention=true"
                        className="font-medium text-sev-critical hover:underline"
                      >
                        {chk.violation_count} violations
                      </Link>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-ink">Recent errors and evaluation failures</h2>
        {status.recent_errors.length === 0 ? (
          <EmptyState
            title="No recent analysis errors"
            description="Failed analyses and degraded AI evaluation events appear here."
          />
        ) : (
          <div className="overflow-x-auto rounded border border-line bg-panel">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-line bg-canvas text-ink-muted">
                <tr className="h-9">
                  <th className="px-3 font-medium">Call</th>
                  <th className="px-3 font-medium">Status</th>
                  <th className="px-3 font-medium">AI coverage</th>
                  <th className="px-3 font-medium">Error</th>
                  <th className="px-3 font-medium">Time</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {status.recent_errors.map((er) => (
                  <tr key={er.analysis_id} className="h-9">
                    <td className="px-3 font-mono">
                      <Link to={`/calls/${er.call_id}`} className="text-accent hover:underline">
                        {er.call_id.slice(0, 8)} v{er.analysis_version}
                      </Link>
                    </td>
                    <td className="px-3 text-ink">
                      <StatusBadge kind="analysis" value={er.status as AnalysisStatus} />
                    </td>
                    <td className="px-3 text-ink-muted">
                      {(() => {
                        const txt = er.ai_coverage.toLowerCase().replace(/_/g, ' ');
                        return txt.charAt(0).toUpperCase() + txt.slice(1);
                      })()}
                    </td>
                    <td className="px-3 text-ink-muted">
                      {er.error_code ?? ''} {er.error_detail ?? ''}
                    </td>
                    <td className="px-3">
                      <Timestamp iso={er.created_at} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-ink">Audit log</h2>
        {auditLogs.length === 0 ? (
          <EmptyState title="No audit logs" description="Audit entries appear as calls and policies are processed." />
        ) : (
          <DataTable columns={auditColumns} rows={auditLogs} rowKey={(l) => String(l.id)} />
        )}
      </section>
    </div>
  );
}
