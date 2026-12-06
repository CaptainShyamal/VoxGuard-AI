import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, RefreshCw, XCircle } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api/client';
import type { AnalysisItem, AuditLogItem, CallDetailResponse } from '../api/types';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { CopyButton } from '../components/CopyButton';
import { EmptyState } from '../components/EmptyState';
import { ErrorState } from '../components/ErrorState';
import { KeyValue } from '../components/KeyValue';
import { SeverityBadge } from '../components/SeverityBadge';
import { TableSkeleton } from '../components/Skeleton';
import { StatusBadge } from '../components/StatusBadge';
import { Timestamp } from '../components/Timestamp';
import { ToastStack, type ToastMessage } from '../components/Toast';
import { TranscriptView } from '../components/TranscriptView';
import { VerdictBadge } from '../components/VerdictBadge';
import { formatCategory, formatDuration } from '../lib/format';

type InspectorTab = 'violations' | 'score' | 'ai' | 'invariants' | 'audit';

export function CallDetailsPage(): JSX.Element {
  const { callId = '' } = useParams<{ callId: string }>();

  const [detail, setDetail] = useState<CallDetailResponse | null>(null);
  const [analyses, setAnalyses] = useState<AnalysisItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [selectedVersion, setSelectedVersion] = useState<number | undefined>(undefined);
  const [activeTab, setActiveTab] = useState<InspectorTab>('violations');
  const [selectedViolationId, setSelectedViolationId] = useState<string | null>(null);
  const [flashNonce, setFlashNonce] = useState(0);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [reprocessOpen, setReprocessOpen] = useState(false);
  const [reprocessReason, setReprocessReason] = useState('Manual compliance re-evaluation');
  const [reprocessing, setReprocessing] = useState(false);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  const pushToast = (kind: 'success' | 'error', text: string) => {
    const id = Date.now();
    setToasts((prev) => [...prev, { id, kind, text }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3500);
  };

  const load = useCallback(async () => {
    if (!callId) return;
    setLoading(true);
    setError(null);
    try {
      const [det, hist, logs] = await Promise.all([
        api.getCallDetail(callId, selectedVersion),
        api.getCallAnalyses(callId),
        api.getAuditLogs({ call_id: callId, limit: 100 }),
      ]);
      setDetail(det);
      setAnalyses(hist.analyses);
      setAuditLogs(logs.items);
      if (det.violations.length > 0 && !selectedViolationId) {
        setSelectedViolationId(det.violations[0].id);
      }
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [callId, selectedVersion, selectedViolationId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSelectViolationFromInspector = (violationId: string) => {
    setSelectedViolationId(violationId);
    setFlashNonce((n) => n + 1);
  };

  const handleSelectViolationFromTranscript = (violationId: string) => {
    setSelectedViolationId(violationId);
    setActiveTab('violations');
  };

  const handleConfirmReprocess = async () => {
    if (!detail) return;
    setReprocessing(true);
    try {
      await api.reprocessCall(detail.call_id, reprocessReason.trim() || 'Manual reprocess');
      setReprocessOpen(false);
      setSelectedVersion(undefined);
      pushToast('success', 'Call queued for reprocess.');
      await load();
    } catch (err) {
      pushToast('error', err instanceof Error ? err.message : 'Reprocess request failed.');
    } finally {
      setReprocessing(false);
    }
  };

  if (loading) {
    return (
      <div className="space-y-4">
        <TableSkeleton rows={2} cols={5} />
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[3fr_2fr]">
          <TableSkeleton rows={8} cols={2} />
          <TableSkeleton rows={6} cols={2} />
        </div>
      </div>
    );
  }

  if (error || !detail) {
    return <ErrorState resource="call details" error={error} onRetry={load} />;
  }

  const cur = detail.current_analysis;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded border border-line bg-panel px-4 py-3">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Link to="/calls" className="text-xs text-ink-muted hover:text-ink hover:underline">
              Calls
            </Link>
            <span className="text-xs text-ink-muted">/</span>
            <span className="font-mono text-sm font-semibold text-ink">{detail.external_call_id}</span>
            <CopyButton value={detail.external_call_id} label="Copy external call id" />
            {detail.is_demo ? (
              <span className="rounded-sm border border-line bg-canvas px-1.5 py-0.5 text-xs text-ink-muted">
                Demo
              </span>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-4 text-xs text-ink-muted">
            <span>Agent {detail.agent_id}</span>
            <span>Duration {formatDuration(detail.duration_seconds)}</span>
            <span>
              Started <Timestamp iso={detail.started_at} />
            </span>
            {detail.open_incident_id ? (
              <Link
                to={`/incidents?selected=${detail.open_incident_id}`}
                className="font-medium text-accent hover:underline"
              >
                Open linked incident
              </Link>
            ) : null}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <VerdictBadge verdict={cur?.verdict} />
          {cur && cur.risk_score !== null ? (
            <div
              className="inline-flex items-center gap-1.5 rounded border border-line bg-canvas px-2 py-1 text-xs"
              title={
                cur.score_is_lower_bound
                  ? 'Lower bound score only because AI evaluation did not complete.'
                  : 'Final computed risk score'
              }
            >
              <span className="font-semibold tabular-nums text-ink">
                {cur.score_is_lower_bound ? `>= ${cur.risk_score}` : cur.risk_score}
              </span>
              <SeverityBadge severity={cur.risk_level} />
            </div>
          ) : (
            <span
              className="rounded border border-line bg-canvas px-2 py-1 text-xs text-unknown"
              title="No score assigned because the analysis is incomplete or failed."
            >
              Not scored
            </span>
          )}

          {cur ? <StatusBadge kind="ai" value={cur.ai_evaluation_status} /> : null}
          {cur ? <StatusBadge kind="analysis" value={cur.status} /> : null}

          {analyses.length > 0 ? (
            <select
              aria-label="Select analysis version"
              value={cur?.analysis_version ?? analyses[0].analysis_version}
              onChange={(e) => setSelectedVersion(Number(e.target.value))}
              className="h-8 rounded border border-line bg-panel px-2 text-xs text-ink"
            >
              {analyses.map((a) => (
                <option key={a.id} value={a.analysis_version}>
                  v{a.analysis_version} ({a.trigger.toLowerCase().replace(/_/g, ' ')})
                </option>
              ))}
            </select>
          ) : null}

          <button
            type="button"
            onClick={() => setReprocessOpen(true)}
            className="inline-flex h-8 items-center gap-1.5 rounded border border-line bg-panel px-3 text-xs font-medium text-ink hover:bg-canvas"
          >
            <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
            <span>Reprocess call</span>
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[3fr_2fr]">
        <TranscriptView
          turns={detail.transcript}
          piiSummary={detail.pii_summary}
          violations={detail.violations}
          selectedViolationId={selectedViolationId}
          flashNonce={flashNonce}
          onSelectViolation={handleSelectViolationFromTranscript}
        />

        <aside className="rounded border border-line bg-panel">
          <div role="tablist" aria-label="Call inspection tabs" className="flex overflow-x-auto border-b border-line">
            {(
              [
                ['violations', `Violations (${detail.violations.length})`],
                ['score', 'Score'],
                ['ai', 'AI evaluation'],
                ['invariants', 'Invariants'],
                ['audit', 'Audit trail'],
              ] as Array<[InspectorTab, string]>
            ).map(([tabKey, label]) => {
              const active = activeTab === tabKey;
              return (
                <button
                  key={tabKey}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setActiveTab(tabKey)}
                  className={`relative whitespace-nowrap px-3 py-2.5 text-xs font-medium transition-colors duration-100 ${
                    active ? 'text-ink' : 'text-ink-muted hover:text-ink'
                  }`}
                >
                  {label}
                  {active ? (
                    <span aria-hidden="true" className="absolute bottom-0 left-0 right-0 h-0.5 bg-accent" />
                  ) : null}
                </button>
              );
            })}
          </div>

          <div className="p-4">
            {activeTab === 'violations' ? (
              detail.violations.length === 0 ? (
                <EmptyState
                  title="No violations recorded"
                  description="Neither deterministic policies nor contextual AI checks flagged a rule breach in this analysis."
                />
              ) : (
                <div className="space-y-2">
                  {detail.violations.map((v) => {
                    const selected = selectedViolationId === v.id;
                    return (
                      <button
                        key={v.id}
                        type="button"
                        onClick={() => handleSelectViolationFromInspector(v.id)}
                        className={`w-full rounded border p-3 text-left transition-colors duration-100 ${
                          selected
                            ? 'border-accent bg-accent/[0.04]'
                            : 'border-line bg-panel hover:bg-canvas/60'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono text-xs font-medium text-ink">
                            {v.policy_key}
                          </span>
                          <SeverityBadge severity={v.severity} />
                        </div>
                        <div className="mt-1 text-sm font-medium text-ink">{v.policy_name}</div>
                        <div className="mt-0.5 text-xs text-ink-muted">
                          {formatCategory(v.category)},{' '}
                          {v.source === 'DETERMINISTIC' ? 'Deterministic' : `AI (${v.confidence})`},{' '}
                          {v.evidence_type === 'SPAN' && v.evidence_turn_index !== null
                            ? `Turn #${v.evidence_turn_index}`
                            : 'Absence check'}
                        </div>
                        <p className="mt-1.5 text-xs text-ink-muted">{v.description}</p>
                        {v.evidence_text ? (
                          <div className="mt-2 rounded-sm border border-line bg-canvas px-2 py-1 font-mono text-xs text-ink">
                            {v.evidence_text}
                          </div>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
              )
            ) : null}

            {activeTab === 'score' ? (
              <div className="space-y-4">
                <dl>
                  <KeyValue
                    label="Risk score"
                    value={
                      cur && cur.risk_score !== null ? (
                        <span className="tabular-nums font-semibold">{cur.risk_score} / 100</span>
                      ) : (
                        <span className="text-unknown">Not scored</span>
                      )
                    }
                  />
                  <KeyValue
                    label="Formula"
                    value="round(100 * (1 - prod(1 - p_i)))"
                    mono
                  />
                  <KeyValue
                    label="Lower bound only"
                    value={cur?.score_is_lower_bound ? 'Yes (AI incomplete)' : 'No'}
                  />
                </dl>
                {detail.score_breakdown.length > 0 ? (
                  <div className="overflow-x-auto rounded border border-line">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-line bg-canvas text-ink-muted">
                        <tr>
                          <th className="px-2.5 py-2 font-medium">Policy</th>
                          <th className="px-2.5 py-2 text-right font-medium">s</th>
                          <th className="px-2.5 py-2 text-right font-medium">w</th>
                          <th className="px-2.5 py-2 text-right font-medium">c</th>
                          <th className="px-2.5 py-2 text-right font-medium">p_i</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line tabular-nums">
                        {detail.score_breakdown.map((b) => (
                          <tr key={b.violation_id}>
                            <td className="px-2.5 py-1.5 font-mono">{b.policy_key}</td>
                            <td className="px-2.5 py-1.5 text-right">{b.severity_value}</td>
                            <td className="px-2.5 py-1.5 text-right">{b.category_weight}</td>
                            <td className="px-2.5 py-1.5 text-right">{b.confidence}</td>
                            <td className="px-2.5 py-1.5 text-right font-medium">{b.p_i}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="text-xs text-ink-muted">No violations contributed to the score.</p>
                )}
              </div>
            ) : null}

            {activeTab === 'ai' ? (
              cur ? (
                <dl>
                  <KeyValue label="AI evaluation status" value={<StatusBadge kind="ai" value={cur.ai_evaluation_status} />} />
                  <KeyValue label="Coverage state" value={cur.ai_coverage.toLowerCase()} />
                  <KeyValue label="Provider" value={cur.llm_provider ?? 'None'} />
                  <KeyValue label="Model" value={cur.llm_model ?? 'None'} mono />
                  <KeyValue label="Prompt version" value={cur.llm_prompt_version ?? 'None'} mono />
                  <KeyValue
                    label="Latency"
                    value={cur.llm_latency_ms !== null ? `${cur.llm_latency_ms} ms` : 'Not measured'}
                  />
                  {cur.error_detail ? <KeyValue label="Detail" value={cur.error_detail} /> : null}
                </dl>
              ) : (
                <EmptyState title="No analysis yet" description="Waiting for worker execution." />
              )
            ) : null}

            {activeTab === 'invariants' ? (
              cur?.invariant_results && cur.invariant_results.length > 0 ? (
                <div className="divide-y divide-line rounded border border-line">
                  {cur.invariant_results.map((inv) => (
                    <div key={inv.invariant} className="flex items-start gap-2.5 px-3 py-2.5 text-xs">
                      {inv.passed ? (
                        <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sev-low" strokeWidth={1.75} aria-hidden="true" />
                      ) : (
                        <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sev-critical" strokeWidth={1.75} aria-hidden="true" />
                      )}
                      <div>
                        <div className="font-mono font-medium text-ink">{inv.invariant}</div>
                        <div className="mt-0.5 text-ink-muted">{inv.detail}</div>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <EmptyState
                  title="No invariant report yet"
                  description="Pre-commit invariant verification results appear once an analysis finalises."
                />
              )
            ) : null}

            {activeTab === 'audit' ? (
              auditLogs.length === 0 ? (
                <EmptyState title="No audit events" description="No audit events recorded for this call." />
              ) : (
                <ol className="space-y-2 border-l border-line pl-3">
                  {auditLogs.map((log) => (
                    <li key={log.id} className="text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-medium text-ink">{log.event_type}</span>
                        <Timestamp iso={log.occurred_at} />
                      </div>
                      <div className="mt-0.5 text-ink-muted">
                        Actor {log.actor}
                        {log.request_id ? `, req ${log.request_id.slice(0, 8)}` : ''}
                      </div>
                    </li>
                  ))}
                </ol>
              )
            ) : null}
          </div>
        </aside>
      </div>

      <ConfirmDialog
        open={reprocessOpen}
        title="Reprocess call"
        description="Creates a new immutable analysis version using currently enabled policies. Existing versions remain preserved."
        confirmLabel={reprocessing ? 'Queuing' : 'Reprocess call'}
        confirmDisabled={reprocessing || reprocessReason.trim().length < 3}
        onConfirm={handleConfirmReprocess}
        onCancel={() => setReprocessOpen(false)}
      >
        <label htmlFor="reprocess-reason" className="block text-xs font-medium text-ink">
          Reason
        </label>
        <input
          id="reprocess-reason"
          type="text"
          value={reprocessReason}
          onChange={(e) => setReprocessReason(e.target.value)}
          className="mt-1 h-8 w-full rounded border border-line bg-panel px-2.5 text-sm text-ink"
        />
      </ConfirmDialog>

      <ToastStack
        toasts={toasts}
        onDismiss={(id) => setToasts((prev) => prev.filter((t) => t.id !== id))}
      />
    </div>
  );
}
