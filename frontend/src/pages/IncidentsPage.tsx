import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api, ApiClientError, demoScopeParam } from '../api/client';
import type { IncidentDetailResponse, IncidentItem, IncidentStatus } from '../api/types';
import { useDemoScope } from '../components/AppShell';
import { CopyButton } from '../components/CopyButton';
import { DataTable, type ColumnDef } from '../components/DataTable';
import { EmptyState } from '../components/EmptyState';
import { ErrorState } from '../components/ErrorState';
import { FilterBar } from '../components/FilterBar';
import { InspectorPanel } from '../components/InspectorPanel';
import { SeverityBadge } from '../components/SeverityBadge';
import { TableSkeleton } from '../components/Skeleton';
import { StatusBadge } from '../components/StatusBadge';
import { Timestamp } from '../components/Timestamp';
import { ToastStack, type ToastMessage } from '../components/Toast';
import { formatIncidentStatus } from '../lib/format';

export function IncidentsPage(): JSX.Element {
  const [searchParams, setSearchParams] = useSearchParams();
  const [demoScope] = useDemoScope();

  const statusFilter = searchParams.get('status') ?? '';
  const severityFilter = searchParams.get('severity') ?? '';
  const assigneeFilter = searchParams.get('assignee') ?? '';
  const selectedId = searchParams.get('selected');

  const [rows, setRows] = useState<IncidentItem[]>([]);
  const [detail, setDetail] = useState<IncidentDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const [assigneeEdit, setAssigneeEdit] = useState('');
  const [notesEdit, setNotesEdit] = useState('');
  const [newNote, setNewNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  const pushToast = (kind: 'success' | 'error', text: string) => {
    const id = Date.now();
    setToasts((prev) => [...prev, { id, kind, text }]);
    window.setTimeout(() => setToasts((p) => p.filter((t) => t.id !== id)), 3500);
  };

  const setFilter = (key: string, val: string) => {
    const next = new URLSearchParams(searchParams);
    if (!val) next.delete(key);
    else next.set(key, val);
    setSearchParams(next, { replace: true });
  };

  const loadList = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listIncidents({
        status: statusFilter || undefined,
        severity: severityFilter || undefined,
        assignee: assigneeFilter || undefined,
        is_demo: demoScopeParam(demoScope),
      });
      setRows(res.items);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [statusFilter, severityFilter, assigneeFilter, demoScope]);

  const loadDetail = useCallback(async (id: string | null) => {
    if (!id) {
      setDetail(null);
      return;
    }
    try {
      const d = await api.getIncidentDetail(id);
      setDetail(d);
      setAssigneeEdit(d.incident.assignee ?? '');
      setNotesEdit(d.incident.resolution_notes ?? '');
    } catch (err) {
      pushToast('error', err instanceof Error ? err.message : 'Failed to load incident.');
    }
  }, []);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    void loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  const handleTransition = async (nextStatus?: IncidentStatus) => {
    if (!detail) return;
    setSaving(true);
    try {
      const updated = await api.patchIncident(detail.incident.id, {
        status: nextStatus,
        assignee: assigneeEdit,
        resolution_notes: notesEdit || undefined,
      });
      setDetail(updated);
      const msg =
        nextStatus === 'RESOLVED'
          ? 'Incident resolved.'
          : nextStatus === 'FALSE_POSITIVE'
            ? 'Marked false positive.'
            : nextStatus === 'INVESTIGATING'
              ? 'Investigation started.'
              : nextStatus === 'OPEN'
                ? 'Incident reopened.'
                : 'Incident updated.';
      pushToast('success', msg);
      await loadList();
    } catch (err) {
      const msg = err instanceof ApiClientError ? err.message : 'Failed to update incident';
      pushToast('error', msg);
    } finally {
      setSaving(false);
    }
  };

  const handleAddNote = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail || !newNote.trim()) return;
    setSaving(true);
    try {
      await api.addIncidentNote(detail.incident.id, newNote.trim());
      setNewNote('');
      pushToast('success', 'Note added.');
      await loadDetail(detail.incident.id);
    } catch (err) {
      pushToast('error', err instanceof Error ? err.message : 'Failed to add note.');
    } finally {
      setSaving(false);
    }
  };

  const columns: ColumnDef<IncidentItem>[] = [
    {
      key: 'call',
      header: 'Call id',
      hideable: false,
      render: (inc) => (
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs text-ink">
            {inc.external_call_id ?? inc.call_id.slice(0, 8)}
          </span>
          <CopyButton value={inc.external_call_id ?? inc.call_id} />
        </div>
      ),
    },
    {
      key: 'agent',
      header: 'Agent',
      render: (inc) => <span className="text-xs text-ink">{inc.agent_id ?? 'Unknown'}</span>,
    },
    {
      key: 'severity',
      header: 'Severity',
      render: (inc) => <SeverityBadge severity={inc.severity} />,
    },
    {
      key: 'status',
      header: 'Status',
      render: (inc) => <StatusBadge kind="incident" value={inc.status} />,
    },
    {
      key: 'assignee',
      header: 'Assignee',
      render: (inc) => (
        <span className="text-xs text-ink-muted">{inc.assignee ?? 'Unassigned'}</span>
      ),
    },
    {
      key: 'opened',
      header: 'Opened',
      render: (inc) => <Timestamp iso={inc.opened_at} />,
    },
  ];

  return (
    <div className="space-y-4">
      <FilterBar
        controls={
          <>
            <select
              aria-label="Filter by incident status"
              value={statusFilter}
              onChange={(e) => setFilter('status', e.target.value)}
              className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
            >
              <option value="">All statuses</option>
              <option value="OPEN">Open</option>
              <option value="INVESTIGATING">Investigating</option>
              <option value="RESOLVED">Resolved</option>
              <option value="FALSE_POSITIVE">False positive</option>
            </select>

            <select
              aria-label="Filter by severity"
              value={severityFilter}
              onChange={(e) => setFilter('severity', e.target.value)}
              className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
            >
              <option value="">All severities</option>
              <option value="CRITICAL">Critical</option>
              <option value="HIGH">High</option>
              <option value="MEDIUM">Medium</option>
              <option value="LOW">Low</option>
            </select>

            <input
              type="text"
              aria-label="Filter by assignee"
              value={assigneeFilter}
              onChange={(e) => setFilter('assignee', e.target.value)}
              placeholder="Assignee"
              className="h-7 w-32 rounded border border-line bg-panel px-2 text-xs text-ink placeholder:text-ink-muted"
            />
          </>
        }
      />

      {loading ? (
        <TableSkeleton rows={6} cols={6} />
      ) : error ? (
        <ErrorState resource="incidents" error={error} onRetry={loadList} />
      ) : rows.length === 0 ? (
        <EmptyState
          title="No incidents match these filters"
          description="High and Critical non-compliant calls generate one incident per call."
        />
      ) : (
        <DataTable
          columns={columns}
          rows={rows}
          rowKey={(r) => r.id}
          selectedKey={selectedId}
          onRowOpen={(inc) => setFilter('selected', inc.id)}
        />
      )}

      <InspectorPanel
        open={detail !== null}
        title={detail?.incident.external_call_id ?? 'Incident detail'}
        subtitle={
          detail
            ? `Status: ${formatIncidentStatus(detail.incident.status)}`
            : undefined
        }
        onClose={() => setFilter('selected', '')}
      >
        {detail ? (
          <div className="space-y-4 text-xs">
            <div className="flex items-center justify-between rounded border border-line bg-canvas/50 px-3 py-2">
              <div className="flex items-center gap-2">
                <SeverityBadge severity={detail.incident.severity} />
                <StatusBadge kind="incident" value={detail.incident.status} />
              </div>
              <Link
                to={`/calls/${detail.incident.call_id}`}
                className="font-medium text-accent hover:underline"
              >
                Open call transcript
              </Link>
            </div>

            <div className="space-y-2">
              <div>
                <label className="block font-medium text-ink">Assignee</label>
                <input
                  type="text"
                  value={assigneeEdit}
                  onChange={(e) => setAssigneeEdit(e.target.value)}
                  placeholder="analyst-1"
                  className="mt-1 h-8 w-full rounded border border-line bg-panel px-2.5 text-xs text-ink"
                />
              </div>

              <div>
                <label className="block font-medium text-ink">
                  Resolution notes (required to resolve)
                </label>
                <textarea
                  rows={3}
                  value={notesEdit}
                  onChange={(e) => setNotesEdit(e.target.value)}
                  className="mt-1 w-full rounded border border-line bg-panel p-2 text-xs text-ink"
                />
              </div>

              <div className="flex flex-wrap gap-2 pt-1">
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleTransition(undefined)}
                  className="h-8 rounded border border-line bg-panel px-2.5 text-xs font-medium text-ink hover:bg-canvas"
                >
                  Save assignee
                </button>
                {detail.incident.status === 'OPEN' ? (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => void handleTransition('INVESTIGATING')}
                    className="h-8 rounded border border-line bg-panel px-2.5 text-xs font-medium text-ink hover:bg-canvas"
                  >
                    Start investigation
                  </button>
                ) : null}
                {detail.incident.status === 'OPEN' || detail.incident.status === 'INVESTIGATING' ? (
                  <>
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => void handleTransition('RESOLVED')}
                      className="h-8 rounded bg-accent px-2.5 text-xs font-medium text-panel hover:opacity-90"
                    >
                      Resolve incident
                    </button>
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => void handleTransition('FALSE_POSITIVE')}
                      className="h-8 rounded border border-line bg-panel px-2.5 text-xs font-medium text-ink hover:bg-canvas"
                    >
                      Mark false positive
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => void handleTransition('OPEN')}
                    className="h-8 rounded border border-line bg-panel px-2.5 text-xs font-medium text-ink hover:bg-canvas"
                  >
                    Reopen incident
                  </button>
                )}
              </div>
            </div>

            <form onSubmit={handleAddNote} className="space-y-2 border-t border-line pt-3">
              <label className="block font-medium text-ink">Append timeline note</label>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={newNote}
                  onChange={(e) => setNewNote(e.target.value)}
                  placeholder="Add investigation note"
                  className="h-8 flex-1 rounded border border-line bg-panel px-2.5 text-xs text-ink"
                />
                <button
                  type="submit"
                  disabled={saving || !newNote.trim()}
                  className="h-8 rounded border border-line bg-panel px-3 text-xs font-medium text-ink hover:bg-canvas disabled:opacity-50"
                >
                  Add note
                </button>
              </div>
            </form>

            <div className="border-t border-line pt-3">
              <h3 className="mb-2 text-xs font-semibold text-ink">Status history</h3>
              <ol className="space-y-2 border-l border-line pl-3">
                {detail.events.map((ev) => (
                  <li key={ev.id}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-ink">
                        {ev.event_type === 'STATUS_CHANGED' && ev.to_status
                          ? `${formatIncidentStatus(ev.from_status ?? 'OPEN')} to ${formatIncidentStatus(ev.to_status)}`
                          : ev.event_type.toLowerCase().replace(/_/g, ' ')}
                      </span>
                      <Timestamp iso={ev.created_at} />
                    </div>
                    {ev.note ? <p className="mt-0.5 text-ink-muted">{ev.note}</p> : null}
                    <div className="text-ink-muted">Actor {ev.actor}</div>
                  </li>
                ))}
              </ol>
            </div>
          </div>
        ) : null}
      </InspectorPanel>

      <ToastStack
        toasts={toasts}
        onDismiss={(id) => setToasts((p) => p.filter((t) => t.id !== id))}
      />
    </div>
  );
}
