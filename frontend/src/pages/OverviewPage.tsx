import { useCallback, useEffect, useState } from 'react';
import { AlertCircle } from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, demoScopeParam } from '../api/client';
import type {
  AnalyticsSummary,
  IncidentItem,
  RiskDistributionItem,
  TimeseriesResponse,
} from '../api/types';
import { useDemoScope } from '../components/AppShell';
import { DataTable, type ColumnDef } from '../components/DataTable';
import { EmptyState } from '../components/EmptyState';
import { ErrorState } from '../components/ErrorState';
import { MetricDefinition } from '../components/MetricDefinition';
import { SeverityBadge } from '../components/SeverityBadge';
import { SummaryBandSkeleton, TableSkeleton } from '../components/Skeleton';
import { StatusBadge } from '../components/StatusBadge';
import { SummaryBand, type SummaryBandItem } from '../components/SummaryBand';
import { Timestamp } from '../components/Timestamp';

function riskBarColor(level: string): string {
  switch (level) {
    case 'CRITICAL':
      return 'var(--sev-critical)';
    case 'HIGH':
      return 'var(--sev-high)';
    case 'MEDIUM':
      return 'var(--sev-medium)';
    case 'LOW':
      return 'var(--sev-low)';
    default:
      return 'var(--unknown)';
  }
}

function formatRiskLabel(level: string): string {
  switch (level) {
    case 'CRITICAL':
      return 'Critical';
    case 'HIGH':
      return 'High';
    case 'MEDIUM':
      return 'Medium';
    case 'LOW':
      return 'Low';
    default:
      return 'Not scored';
  }
}

export function OverviewPage(): JSX.Element {
  const [demoScope] = useDemoScope();
  const navigate = useNavigate();

  const [summary, setSummary] = useState<AnalyticsSummary | null>(null);
  const [timeseries, setTimeseries] = useState<TimeseriesResponse | null>(null);
  const [riskDist, setRiskDist] = useState<RiskDistributionItem[]>([]);
  const [incidents, setIncidents] = useState<IncidentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const isDemo = demoScopeParam(demoScope);
    try {
      const [sum, ts, rd, inc] = await Promise.all([
        api.getAnalyticsSummary({ is_demo: isDemo }),
        api.getAnalyticsTimeseries({ metric: 'calls', interval: 'day', is_demo: isDemo }),
        api.getRiskDistribution({ is_demo: isDemo }),
        api.listIncidents({ is_demo: isDemo }),
      ]);
      setSummary(sum);
      setTimeseries(ts);
      setRiskDist(rd);
      setIncidents(inc.items.slice(0, 8));
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [demoScope]);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return (
      <div className="space-y-6">
        <SummaryBandSkeleton />
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <TableSkeleton rows={4} cols={2} />
          <TableSkeleton rows={4} cols={2} />
        </div>
        <TableSkeleton rows={5} cols={5} />
      </div>
    );
  }

  if (error || !summary) {
    return <ErrorState resource="overview metrics" error={error} onRetry={load} />;
  }

  if (summary.total_calls === 0) {
    return (
      <EmptyState
        title="No calls yet"
        description="Run make demo or send a transcript to POST /api/v1/calls."
        action={
          <Link
            to="/system"
            className="inline-flex rounded border border-line bg-panel px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas"
          >
            Open system status
          </Link>
        }
      />
    );
  }

  const incompleteCount = summary.partial_calls + summary.failed_calls;
  const attentionCount = summary.partial_calls + summary.failed_calls + summary.needs_review_calls;

  const bandItems: SummaryBandItem[] = [
    {
      key: 'calls',
      label: 'Calls analysed',
      value: String(summary.processed_calls),
      definition: 'Calls whose current analysis reached a terminal state (Complete, Partial, or Failed).',
      caption: `${summary.total_calls} total · ${summary.pending_calls} pending`,
    },
    {
      key: 'compliance',
      label: 'Compliance rate',
      value:
        summary.compliance_rate !== null
          ? `${(summary.compliance_rate * 100).toFixed(1)}%`
          : 'Not scored',
      definition:
        'Compliant calls divided by calls with Complete analysis status. Partial and Failed analyses are excluded from the denominator.',
      caption: `${summary.compliant_calls} compliant`,
      tone:
        summary.compliance_rate === null
          ? 'unknown'
          : summary.compliance_rate >= 0.8
            ? 'low'
            : 'high',
    },
    {
      key: 'violations',
      label: 'Violations',
      value: String(summary.total_violations),
      definition: 'Confirmed deterministic and AI policy violations on current analyses.',
      caption: `Avg score ${summary.average_risk_score ?? 'Not scored'}`,
      tone: summary.total_violations > 0 ? 'high' : 'default',
    },
    {
      key: 'critical_incidents',
      label: 'Open critical incidents',
      value: String(summary.critical_incidents),
      definition: 'Open or Investigating incidents with Critical severity.',
      caption: `${summary.open_incidents} open total`,
      tone: summary.critical_incidents > 0 ? 'critical' : 'default',
    },
    {
      key: 'attention',
      label: 'Needing attention',
      value: String(attentionCount),
      definition: 'Calls in Partial, Failed, or Needs review state requiring analyst or system follow-up.',
      caption: `${summary.partial_calls} partial · ${summary.failed_calls} failed`,
      tone: attentionCount > 0 ? 'medium' : 'default',
    },
  ];

  const volumeData = (timeseries?.points ?? []).map((p) => ({
    label: new Date(p.bucket).toLocaleDateString(),
    calls: p.value,
  }));

  const riskChartData = riskDist.map((r) => ({
    level: r.risk_level,
    label: formatRiskLabel(r.risk_level),
    count: r.count,
  }));

  const incidentColumns: ColumnDef<IncidentItem>[] = [
    {
      key: 'call',
      header: 'Call id',
      render: (inc) => (
        <span className="font-mono text-xs text-ink">
          {inc.external_call_id ?? inc.call_id.slice(0, 8)}
        </span>
      ),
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
      key: 'opened_at',
      header: 'Opened',
      render: (inc) => <Timestamp iso={inc.opened_at} />,
    },
  ];

  return (
    <div className="space-y-6">
      {incompleteCount > 0 ? (
        <div
          className="flex items-center justify-between gap-3 rounded border border-line bg-panel px-4 py-2 text-xs text-ink"
          style={{ borderLeftWidth: '3px', borderLeftColor: 'var(--sev-medium)' }}
        >
          <div className="flex items-center gap-2">
            <AlertCircle className="h-3.5 w-3.5 shrink-0 text-sev-medium" strokeWidth={1.75} aria-hidden="true" />
            <span>
              {incompleteCount} {incompleteCount === 1 ? 'call has' : 'calls have'} partial or failed analysis and are not counted as compliant.
            </span>
          </div>
          <Link to="/calls?needs_attention=true" className="font-medium text-accent hover:underline">
            Review calls
          </Link>
        </div>
      ) : null}

      <SummaryBand items={bandItems} />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="rounded border border-line bg-panel p-4">
          <div className="mb-3 flex items-center justify-between">
            <MetricDefinition
              label="Call volume over time"
              definition="Number of calls ingested per day based on call started_at timestamp."
            />
          </div>
          {volumeData.length === 0 ? (
            <EmptyState title="No volume points" description="Ingest calls to populate daily call volume." />
          ) : (
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={volumeData} margin={{ top: 16, right: 12, left: 0, bottom: 4 }}>
                  <CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="3 3" />
                  <XAxis
                    dataKey="label"
                    tick={{ fill: 'var(--ink-muted)', fontSize: 12 }}
                    axisLine={{ stroke: 'var(--line)' }}
                    tickLine={false}
                  />
                  <YAxis
                    allowDecimals={false}
                    domain={[0, 'auto']}
                    tick={{ fill: 'var(--ink-muted)', fontSize: 12 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    formatter={(value) => [`${value} calls`, 'Daily volume']}
                    contentStyle={{
                      backgroundColor: 'var(--panel)',
                      borderColor: 'var(--line)',
                      borderRadius: 4,
                      fontSize: 12,
                    }}
                  />
                  <Bar dataKey="calls" fill="var(--accent)" radius={[2, 2, 0, 0]}>
                    <LabelList
                      dataKey="calls"
                      position="top"
                      style={{ fill: 'var(--ink-muted)', fontSize: 11 }}
                    />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        <section className="rounded border border-line bg-panel p-4">
          <div className="mb-3 flex items-center justify-between">
            <MetricDefinition
              label="Risk distribution"
              definition="Distribution of calls across risk levels on each call's current analysis."
            />
          </div>
          {riskChartData.length === 0 ? (
            <EmptyState title="No scored calls" description="Completed analyses appear here once processed." />
          ) : (
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={riskChartData}
                  layout="vertical"
                  margin={{ top: 4, right: 32, left: 16, bottom: 4 }}
                >
                  <CartesianGrid horizontal={false} stroke="var(--line)" strokeDasharray="3 3" />
                  <XAxis
                    type="number"
                    allowDecimals={false}
                    domain={[0, 'auto']}
                    tick={{ fill: 'var(--ink-muted)', fontSize: 12 }}
                    axisLine={{ stroke: 'var(--line)' }}
                    tickLine={false}
                  />
                  <YAxis
                    type="category"
                    dataKey="label"
                    width={84}
                    tick={{ fill: 'var(--ink)', fontSize: 12 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    formatter={(value) => [`${value} calls`, 'Current analysis risk level']}
                    contentStyle={{
                      backgroundColor: 'var(--panel)',
                      borderColor: 'var(--line)',
                      borderRadius: 4,
                      fontSize: 12,
                    }}
                  />
                  <Bar dataKey="count" radius={[0, 2, 2, 0]}>
                    {riskChartData.map((entry) => (
                      <Cell key={entry.level} fill={riskBarColor(entry.level)} />
                    ))}
                    <LabelList
                      dataKey="count"
                      position="right"
                      style={{ fill: 'var(--ink)', fontSize: 12 }}
                    />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>
      </div>

      <section className="space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-ink">Recent incidents</h2>
          <Link to="/incidents" className="text-xs font-medium text-accent hover:underline">
            View all incidents
          </Link>
        </div>
        {incidents.length === 0 ? (
          <EmptyState
            title="No incidents opened"
            description="High and Critical non-compliant calls automatically create one incident per call."
          />
        ) : (
          <DataTable
            columns={incidentColumns}
            rows={incidents}
            rowKey={(inc) => inc.id}
            onRowOpen={(inc) => navigate(`/incidents?selected=${inc.id}`)}
            enableColumnToggle={false}
          />
        )}
      </section>
    </div>
  );
}
