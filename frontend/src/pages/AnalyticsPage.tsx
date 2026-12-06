import { useCallback, useEffect, useState } from 'react';
import { Download } from 'lucide-react';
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
  AgentRiskSummaryItem,
  CategoryDistributionItem,
  RiskDistributionItem,
  TimeseriesResponse,
} from '../api/types';
import { useDemoScope } from '../components/AppShell';
import { DataTable, type ColumnDef } from '../components/DataTable';
import { EmptyState } from '../components/EmptyState';
import { ErrorState } from '../components/ErrorState';
import { FilterBar } from '../components/FilterBar';
import { MetricDefinition } from '../components/MetricDefinition';
import { TableSkeleton } from '../components/Skeleton';
import { formatCategory } from '../lib/format';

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

export function AnalyticsPage(): JSX.Element {
  const [demoScope] = useDemoScope();
  const [agentId, setAgentId] = useState('');
  const [metric, setMetric] = useState<'calls' | 'violations' | 'risk_avg'>('violations');
  const [interval, setInterval] = useState<'day' | 'hour'>('day');

  const [timeseries, setTimeseries] = useState<TimeseriesResponse | null>(null);
  const [categories, setCategories] = useState<CategoryDistributionItem[]>([]);
  const [riskDist, setRiskDist] = useState<RiskDistributionItem[]>([]);
  const [agents, setAgents] = useState<AgentRiskSummaryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const isDemo = demoScopeParam(demoScope);
    try {
      const [ts, cats, rd, ag] = await Promise.all([
        api.getAnalyticsTimeseries({
          metric,
          interval,
          is_demo: isDemo,
          agent_id: agentId || undefined,
        }),
        api.getCategoryDistribution({ is_demo: isDemo, agent_id: agentId || undefined }),
        api.getRiskDistribution({ is_demo: isDemo, agent_id: agentId || undefined }),
        api.getAgentSummaries({ is_demo: isDemo, min_calls: 1, limit: 25 }),
      ]);
      setTimeseries(ts);
      setCategories(cats);
      setRiskDist(rd);
      setAgents(ag);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [demoScope, agentId, metric, interval]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleExportCsv = async () => {
    try {
      const csv = await api.exportAnalyticsCsv({
        is_demo: demoScopeParam(demoScope),
        agent_id: agentId || undefined,
      });
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'voxguard-calls.csv';
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      // handled silently if canceled
    }
  };

  if (loading) {
    return (
      <div className="space-y-6">
        <TableSkeleton rows={4} cols={3} />
        <TableSkeleton rows={5} cols={4} />
      </div>
    );
  }

  if (error) {
    return <ErrorState resource="analytics" error={error} onRetry={load} />;
  }

  const tsData = (timeseries?.points ?? []).map((p) => ({
    label:
      interval === 'hour'
        ? new Date(p.bucket).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit' })
        : new Date(p.bucket).toLocaleDateString(),
    value: p.value,
  }));

  const catData = categories.map((c) => ({
    name: formatCategory(c.category),
    violations: c.violation_count,
  }));

  const riskData = riskDist.map((r) => ({
    level: r.risk_level,
    name: r.risk_level === 'UNSCORED' ? 'Not scored' : r.risk_level.charAt(0) + r.risk_level.slice(1).toLowerCase(),
    count: r.count,
  }));

  const agentColumns: ColumnDef<AgentRiskSummaryItem>[] = [
    {
      key: 'agent_id',
      header: 'Agent',
      hideable: false,
      render: (a) => <span className="font-mono text-xs text-ink">{a.agent_id}</span>,
    },
    {
      key: 'total_calls',
      header: 'Calls',
      align: 'right',
      render: (a) => <span className="tabular-nums text-xs">{a.total_calls}</span>,
    },
    {
      key: 'non_compliant_calls',
      header: 'Non-compliant',
      align: 'right',
      render: (a) => <span className="tabular-nums text-xs">{a.non_compliant_calls}</span>,
    },
    {
      key: 'non_compliance_rate',
      header: 'Non-compliance rate',
      align: 'right',
      render: (a) => (
        <span className="tabular-nums text-xs font-medium text-sev-high-ink">
          {(a.non_compliance_rate * 100).toFixed(1)}%
        </span>
      ),
    },
    {
      key: 'average_risk_score',
      header: 'Average risk score',
      align: 'right',
      render: (a) => (
        <span className="tabular-nums text-xs">
          {a.average_risk_score !== null ? a.average_risk_score.toFixed(1) : 'Not scored'}
        </span>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <FilterBar
        controls={
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Select trend metric"
                value={metric}
                onChange={(e) => setMetric(e.target.value as 'calls' | 'violations' | 'risk_avg')}
                className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
              >
                <option value="violations">Violations over time</option>
                <option value="calls">Calls over time</option>
                <option value="risk_avg">Average risk score</option>
              </select>

              <select
                aria-label="Select time interval"
                value={interval}
                onChange={(e) => setInterval(e.target.value as 'day' | 'hour')}
                className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
              >
                <option value="day">Daily</option>
                <option value="hour">Hourly</option>
              </select>

              <input
                type="text"
                aria-label="Filter analytics by agent id"
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                placeholder="Agent id"
                className="h-7 w-32 rounded border border-line bg-panel px-2 text-xs text-ink placeholder:text-ink-muted"
              />
            </div>

            <button
              type="button"
              onClick={() => void handleExportCsv()}
              className="inline-flex h-7 items-center gap-1.5 rounded border border-line bg-panel px-2.5 text-xs font-medium text-ink hover:bg-canvas"
            >
              <Download className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
              <span>Export CSV</span>
            </button>
          </div>
        }
      />

      <section className="rounded border border-line bg-panel p-4">
        <div className="mb-3">
          <MetricDefinition
            label="Time trend"
            definition="Aggregated over current analyses by call started_at timestamp."
          />
        </div>
        {tsData.length === 0 ? (
          <EmptyState title="No trend data" description="Ingest calls to generate time-series buckets." />
        ) : (
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={tsData} margin={{ top: 16, right: 12, left: 0, bottom: 4 }}>
                <CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="3 3" />
                <XAxis dataKey="label" tick={{ fill: 'var(--ink-muted)', fontSize: 12 }} axisLine={{ stroke: 'var(--line)' }} tickLine={false} />
                <YAxis domain={[0, 'auto']} tick={{ fill: 'var(--ink-muted)', fontSize: 12 }} axisLine={false} tickLine={false} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: 'var(--panel)',
                    borderColor: 'var(--line)',
                    borderRadius: 4,
                    fontSize: 12,
                  }}
                />
                <Bar dataKey="value" fill="var(--accent)" radius={[2, 2, 0, 0]}>
                  <LabelList dataKey="value" position="top" style={{ fill: 'var(--ink-muted)', fontSize: 11 }} />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="rounded border border-line bg-panel p-4">
          <div className="mb-3">
            <MetricDefinition
              label="Violations by category"
              definition="Counts all violations on current analyses grouped by policy category."
            />
          </div>
          {catData.length === 0 ? (
            <EmptyState title="No violations" description="No policy violations match the current filter." />
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={catData} layout="vertical" margin={{ top: 4, right: 32, left: 24, bottom: 4 }}>
                  <CartesianGrid horizontal={false} stroke="var(--line)" strokeDasharray="3 3" />
                  <XAxis type="number" allowDecimals={false} domain={[0, 'auto']} tick={{ fill: 'var(--ink-muted)', fontSize: 12 }} axisLine={{ stroke: 'var(--line)' }} tickLine={false} />
                  <YAxis type="category" dataKey="name" width={175} tick={{ fill: 'var(--ink)', fontSize: 12 }} axisLine={false} tickLine={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: 'var(--panel)',
                      borderColor: 'var(--line)',
                      borderRadius: 4,
                      fontSize: 12,
                    }}
                  />
                  <Bar dataKey="violations" fill="var(--sev-high)" radius={[0, 2, 2, 0]}>
                    <LabelList dataKey="violations" position="right" style={{ fill: 'var(--ink)', fontSize: 12 }} />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        <section className="rounded border border-line bg-panel p-4">
          <div className="mb-3">
            <MetricDefinition
              label="Risk score distribution"
              definition="Number of calls at each risk level (Low 0-24, Medium 25-49, High 50-74, Critical 75-100)."
            />
          </div>
          {riskData.length === 0 ? (
            <EmptyState title="No calls" description="Ingest calls to compute risk distributions." />
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={riskData} layout="vertical" margin={{ top: 4, right: 32, left: 16, bottom: 4 }}>
                  <CartesianGrid horizontal={false} stroke="var(--line)" strokeDasharray="3 3" />
                  <XAxis type="number" allowDecimals={false} domain={[0, 'auto']} tick={{ fill: 'var(--ink-muted)', fontSize: 12 }} axisLine={{ stroke: 'var(--line)' }} tickLine={false} />
                  <YAxis type="category" dataKey="name" width={92} tick={{ fill: 'var(--ink)', fontSize: 12 }} axisLine={false} tickLine={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: 'var(--panel)',
                      borderColor: 'var(--line)',
                      borderRadius: 4,
                      fontSize: 12,
                    }}
                  />
                  <Bar dataKey="count" radius={[0, 2, 2, 0]}>
                    {riskData.map((entry) => (
                      <Cell key={entry.level} fill={riskBarColor(entry.level)} />
                    ))}
                    <LabelList dataKey="count" position="right" style={{ fill: 'var(--ink)', fontSize: 12 }} />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>
      </div>

      <section className="space-y-2">
        <MetricDefinition
          label="Agent compliance breakdown"
          definition="Agents ordered by non-compliance rate (Non-compliant calls divided by total calls per agent)."
        />
        {agents.length === 0 ? (
          <EmptyState title="No agent records" description="Ingest calls to see agent-level summaries." />
        ) : (
          <DataTable columns={agentColumns} rows={agents} rowKey={(a) => a.agent_id} />
        )}
      </section>
    </div>
  );
}
