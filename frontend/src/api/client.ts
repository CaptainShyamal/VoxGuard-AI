import type {
  AgentRiskSummaryItem,
  AnalyticsSummary,
  AuditLogItem,
  CallAnalysesResponse,
  CallDetailResponse,
  CallListResponse,
  CategoryDistributionItem,
  DemoScope,
  IncidentDetailResponse,
  IncidentItem,
  IncidentStatus,
  PolicyCategory,
  PolicyItem,
  PolicyValidateResponse,
  RiskDistributionItem,
  RuleType,
  Severity,
  SystemInvariantsResponse,
  SystemStatus,
  TimeseriesResponse,
} from './types';

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string;

  constructor(message: string, status: number, code: string, requestId: string) {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') ?? '';

let runtimeApiKey = '';
let onUnauthorizedHandler: (() => void) | null = null;

export function setRuntimeApiKey(key: string): void {
  runtimeApiKey = key;
}

export function getRuntimeApiKey(): string {
  return runtimeApiKey;
}

export function setUnauthorizedHandler(fn: (() => void) | null): void {
  onUnauthorizedHandler = fn;
}

function buildQuery(params: Record<string, string | number | boolean | undefined | null>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') {
      qs.set(k, String(v));
    }
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : '';
}

export function demoScopeParam(scope: DemoScope): boolean | undefined {
  if (scope === 'demo') return true;
  if (scope === 'real') return false;
  return undefined;
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  overrideKey?: string,
): Promise<T> {
  const key = overrideKey ?? runtimeApiKey;
  const headers = new Headers(options.headers);
  if (key) {
    headers.set('X-API-Key', key);
  }
  if (options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  } catch (err) {
    const msg = err instanceof Error ? err.message : 'Network error';
    throw new ApiClientError(`Network request failed (${msg})`, 0, 'NETWORK_ERROR', 'none');
  }

  const headerReqId = res.headers.get('X-Request-ID') ?? '';
  if (!res.ok) {
    let code = `HTTP_${res.status}`;
    let message = res.statusText || 'Request failed';
    let requestId = headerReqId || 'unknown';
    try {
      const body = (await res.json()) as {
        error?: { code?: string; message?: string; request_id?: string };
      };
      if (body.error) {
        code = body.error.code ?? code;
        message = body.error.message ?? message;
        requestId = body.error.request_id || requestId;
      }
    } catch {
      // keep HTTP fallback message
    }
    if (res.status === 401 && onUnauthorizedHandler && !overrideKey) {
      onUnauthorizedHandler();
    }
    throw new ApiClientError(message, res.status, code, requestId);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export const api = {
  verifyDashboardKey: (key: string): Promise<SystemStatus> =>
    request<SystemStatus>('/api/v1/system/status', {}, key),

  getSystemStatus: (): Promise<SystemStatus> => request<SystemStatus>('/api/v1/system/status'),

  getSystemInvariants: (): Promise<SystemInvariantsResponse> =>
    request<SystemInvariantsResponse>('/api/v1/system/invariants'),

  getAuditLogs: (params: {
    call_id?: string;
    event_type?: string;
    limit?: number;
    cursor?: string;
  }): Promise<{ items: AuditLogItem[]; next_cursor: string | null }> =>
    request(`/api/v1/audit-logs${buildQuery(params)}`),

  listCalls: (params: {
    from?: string;
    to?: string;
    verdict?: string;
    risk_level?: string;
    status?: string;
    agent_id?: string;
    q?: string;
    needs_attention?: boolean;
    is_demo?: boolean;
    sort?: string;
    order?: string;
    limit?: number;
    cursor?: string;
  }): Promise<CallListResponse> => request(`/api/v1/calls${buildQuery(params)}`),

  getCallDetail: (callId: string, analysisVersion?: number): Promise<CallDetailResponse> =>
    request(
      `/api/v1/calls/${encodeURIComponent(callId)}${buildQuery({
        analysis_version: analysisVersion,
      })}`,
    ),

  getCallAnalyses: (callId: string): Promise<CallAnalysesResponse> =>
    request(`/api/v1/calls/${encodeURIComponent(callId)}/analyses`),

  reprocessCall: (
    callId: string,
    reason: string,
  ): Promise<{ call_id: string; analysis_id: string; analysis_version: number; status: string }> =>
    request(`/api/v1/calls/${encodeURIComponent(callId)}/reprocess`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),

  listPolicies: (params?: {
    category?: string;
    rule_type?: string;
    enabled?: boolean;
  }): Promise<PolicyItem[]> => request(`/api/v1/policies${buildQuery(params ?? {})}`),

  createPolicy: (payload: {
    policy_key: string;
    name: string;
    description: string;
    category: PolicyCategory;
    severity: Severity;
    rule_type: RuleType;
    is_critical: boolean;
    enabled: boolean;
    definition: Record<string, unknown>;
  }): Promise<PolicyItem> =>
    request('/api/v1/policies', { method: 'POST', body: JSON.stringify(payload) }),

  createPolicyVersion: (
    policyKey: string,
    payload: {
      name: string;
      description: string;
      category: PolicyCategory;
      severity: Severity;
      rule_type: RuleType;
      is_critical: boolean;
      enabled: boolean;
      definition: Record<string, unknown>;
    },
  ): Promise<PolicyItem> =>
    request(`/api/v1/policies/${encodeURIComponent(policyKey)}/versions`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  togglePolicy: (policyId: string, enabled: boolean): Promise<PolicyItem> =>
    request(`/api/v1/policies/${encodeURIComponent(policyId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ enabled }),
    }),

  validatePolicy: (payload: {
    rule_type: RuleType;
    severity: Severity;
    category: PolicyCategory;
    definition: Record<string, unknown>;
    sample_turns?: Array<{ speaker: string; text: string }>;
  }): Promise<PolicyValidateResponse> =>
    request('/api/v1/policies/validate', { method: 'POST', body: JSON.stringify(payload) }),

  listIncidents: (params: {
    status?: string;
    severity?: string;
    assignee?: string;
    is_demo?: boolean;
  }): Promise<{ items: IncidentItem[] }> => request(`/api/v1/incidents${buildQuery(params)}`),

  getIncidentDetail: (incidentId: string): Promise<IncidentDetailResponse> =>
    request(`/api/v1/incidents/${encodeURIComponent(incidentId)}`),

  addIncidentNote: (incidentId: string, note: string, actor = 'analyst'): Promise<unknown> =>
    request(`/api/v1/incidents/${encodeURIComponent(incidentId)}/notes`, {
      method: 'POST',
      body: JSON.stringify({ note, actor }),
    }),

  patchIncident: (
    incidentId: string,
    payload: {
      status?: IncidentStatus;
      assignee?: string;
      resolution_notes?: string;
      actor?: string;
    },
  ): Promise<IncidentDetailResponse> =>
    request(`/api/v1/incidents/${encodeURIComponent(incidentId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  getAnalyticsSummary: (params: {
    from?: string;
    to?: string;
    is_demo?: boolean;
  }): Promise<AnalyticsSummary> => request(`/api/v1/analytics/summary${buildQuery(params)}`),

  getAnalyticsTimeseries: (params: {
    metric: 'calls' | 'violations' | 'risk_avg';
    interval: 'hour' | 'day';
    from?: string;
    to?: string;
    is_demo?: boolean;
    agent_id?: string;
  }): Promise<TimeseriesResponse> => request(`/api/v1/analytics/timeseries${buildQuery(params)}`),

  getCategoryDistribution: (params: {
    from?: string;
    to?: string;
    is_demo?: boolean;
    agent_id?: string;
  }): Promise<CategoryDistributionItem[]> =>
    request(`/api/v1/analytics/by-category${buildQuery(params)}`),

  getRiskDistribution: (params: {
    from?: string;
    to?: string;
    is_demo?: boolean;
    agent_id?: string;
  }): Promise<RiskDistributionItem[]> =>
    request(`/api/v1/analytics/risk-distribution${buildQuery(params)}`),

  getAgentSummaries: (params: {
    from?: string;
    to?: string;
    is_demo?: boolean;
    min_calls?: number;
    limit?: number;
  }): Promise<AgentRiskSummaryItem[]> => request(`/api/v1/analytics/agents${buildQuery(params)}`),

  exportAnalyticsCsv: async (params: {
    from?: string;
    to?: string;
    is_demo?: boolean;
    agent_id?: string;
    category?: string;
  }): Promise<string> => {
    const res = await fetch(`${API_BASE}/api/v1/analytics/export${buildQuery({ format: 'csv', ...params })}`, {
      headers: { 'X-API-Key': runtimeApiKey },
    });
    if (!res.ok) {
      throw new ApiClientError('CSV export failed', res.status, `HTTP_${res.status}`, res.headers.get('X-Request-ID') ?? 'unknown');
    }
    return res.text();
  },
};
