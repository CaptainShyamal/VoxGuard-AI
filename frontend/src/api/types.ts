export type AnalysisStatus = 'PENDING' | 'RUNNING' | 'COMPLETED' | 'PARTIAL' | 'FAILED';
export type Verdict = 'COMPLIANT' | 'NON_COMPLIANT' | 'NEEDS_REVIEW' | 'INCOMPLETE';
export type RiskLevel = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
export type Severity = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
export type RuleType =
  | 'PATTERN_FORBIDDEN'
  | 'DISCLOSURE_REQUIRED'
  | 'ESCALATION_REQUIRED'
  | 'PII_DISCLOSURE'
  | 'AI_CONTEXTUAL';
export type AiCoverage =
  | 'NOT_REQUIRED'
  | 'FULL'
  | 'TIMEOUT'
  | 'UNAVAILABLE'
  | 'INVALID_OUTPUT'
  | 'EGRESS_BLOCKED';
export type AiEvaluationStatus = 'COMPLETED' | 'FAILED' | 'UNAVAILABLE' | 'SKIPPED';
export type IncidentStatus = 'OPEN' | 'INVESTIGATING' | 'RESOLVED' | 'FALSE_POSITIVE';
export type PolicyCategory =
  | 'SENSITIVE_INFO_DISCLOSURE'
  | 'UNAUTHORIZED_FINANCIAL_GUARANTEE'
  | 'MISLEADING_FINANCIAL_CLAIM'
  | 'FAILURE_TO_ESCALATE'
  | 'UNAUTHORIZED_COMMITMENT'
  | 'CONTEXT_DEPENDENT'
  | 'MISSING_MANDATORY_DISCLOSURE'
  | 'ABUSIVE_COMMUNICATION';

export type DemoScope = 'all' | 'real' | 'demo';

export interface CallSummaryItem {
  call_id: string;
  source_system: string;
  external_call_id: string;
  agent_id: string;
  customer_ref: string | null;
  is_demo: boolean;
  started_at: string;
  duration_seconds: number | null;
  turn_count: number;
  status: AnalysisStatus | null;
  verdict: Verdict | null;
  risk_score: number | null;
  risk_level: RiskLevel | null;
  ai_coverage: AiCoverage | null;
  ai_evaluation_status: AiEvaluationStatus | null;
  violation_count: number;
}

export interface CallListResponse {
  items: CallSummaryItem[];
  next_cursor: string | null;
}

export interface RedactedTurn {
  idx: number;
  speaker: string;
  text: string;
  offset_seconds: number | null;
}

export interface PiiTokenSpan {
  entity_type: string;
  token: string;
  turn_index: number;
  start: number;
  end: number;
}

export interface PiiSummary {
  total_redactions: number;
  counts: Record<string, number>;
  spans: PiiTokenSpan[];
}

export interface ViolationItem {
  id: string;
  analysis_id: string;
  call_id: string;
  policy_id: string;
  policy_key: string;
  policy_name: string;
  source: 'DETERMINISTIC' | 'AI';
  category: PolicyCategory;
  severity: Severity;
  confidence: string;
  review_status: 'CONFIRMED' | 'NEEDS_REVIEW';
  description: string;
  evidence_type: 'SPAN' | 'ABSENCE';
  evidence_turn_index: number | null;
  evidence_start: number | null;
  evidence_end: number | null;
  evidence_text: string | null;
  evidence_detail: Record<string, unknown> | null;
  created_at: string;
}

export interface ScoreBreakdownItem {
  violation_id: string;
  policy_key: string;
  category: PolicyCategory;
  severity: Severity;
  severity_value: string;
  category_weight: string;
  confidence: string;
  p_i: string;
}

export interface InvariantResultItem {
  invariant: string;
  passed: boolean;
  detail: string;
}

export interface AnalysisItem {
  id: string;
  call_id: string;
  analysis_version: number;
  trigger: string;
  status: AnalysisStatus;
  verdict: Verdict | null;
  risk_score: number | null;
  risk_level: RiskLevel | null;
  score_is_lower_bound: boolean;
  ai_coverage: AiCoverage;
  ai_evaluation_status: AiEvaluationStatus;
  scoring_profile_id: string;
  policy_snapshot: Array<Record<string, unknown>>;
  policy_set_hash: string;
  llm_provider: string | null;
  llm_model: string | null;
  llm_prompt_version: string | null;
  llm_latency_ms: number | null;
  invariant_results: InvariantResultItem[] | null;
  llm_findings: Record<string, unknown> | null;
  error_code: string | null;
  error_detail: string | null;
  requested_by: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface CallDetailResponse {
  call_id: string;
  source_system: string;
  external_call_id: string;
  agent_id: string;
  customer_ref: string | null;
  is_demo: boolean;
  started_at: string;
  duration_seconds: number | null;
  turn_count: number;
  created_at: string;
  transcript: RedactedTurn[];
  pii_summary: PiiSummary;
  current_analysis: AnalysisItem | null;
  violations: ViolationItem[];
  score_breakdown: ScoreBreakdownItem[];
  open_incident_id: string | null;
}

export interface CallAnalysesResponse {
  call_id: string;
  analyses: AnalysisItem[];
}

export interface PolicyItem {
  id: string;
  policy_key: string;
  version: number;
  name: string;
  description: string;
  category: PolicyCategory;
  severity: Severity;
  rule_type: RuleType;
  is_critical: boolean;
  definition: Record<string, unknown>;
  enabled: boolean;
  content_hash: string;
  created_by: string;
  created_at: string;
}

export interface PolicyValidateResponse {
  valid: boolean;
  normalized_definition: Record<string, unknown>;
  dry_run_matches: Array<Record<string, unknown>>;
}

export interface IncidentItem {
  id: string;
  call_id: string;
  external_call_id: string | null;
  agent_id: string | null;
  is_demo: boolean;
  first_analysis_id: string;
  latest_analysis_id: string;
  severity: Severity;
  status: IncidentStatus;
  assignee: string | null;
  resolution_notes: string | null;
  opened_at: string;
  updated_at: string;
  resolved_at: string | null;
}

export interface IncidentEventItem {
  id: number;
  incident_id: string;
  event_type: string;
  from_status: IncidentStatus | null;
  to_status: IncidentStatus | null;
  note: string | null;
  actor: string;
  created_at: string;
}

export interface IncidentDetailResponse {
  incident: IncidentItem;
  events: IncidentEventItem[];
}

export interface AnalyticsSummary {
  total_calls: number;
  processed_calls: number;
  pending_calls: number;
  partial_calls: number;
  failed_calls: number;
  compliant_calls: number;
  non_compliant_calls: number;
  needs_review_calls: number;
  incomplete_calls: number;
  needing_attention_calls: number;
  total_violations: number;
  open_incidents: number;
  critical_incidents: number;
  compliance_rate: number | null;
  compliance_rate_denominator: string;
  average_risk_score: number | null;
  p95_risk_score: number | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  degraded_ai_calls: number;
}

export interface TimeseriesResponse {
  metric: string;
  interval: string;
  points: Array<{ bucket: string; value: number; count: number }>;
}

export interface CategoryDistributionItem {
  category: PolicyCategory;
  violation_count: number;
  critical_count: number;
  high_count: number;
}

export interface RiskDistributionItem {
  risk_level: string;
  count: number;
}

export interface AgentRiskSummaryItem {
  agent_id: string;
  total_calls: number;
  non_compliant_calls: number;
  non_compliance_rate: number;
  average_risk_score: number | null;
}

export interface SystemStatus {
  api_status: string;
  database_connected: boolean;
  database_source: string;
  database_version: string | null;
  llm_provider: string;
  llm_model: string | null;
  llm_status: string;
  llm_fallback_enabled: boolean;
  llm_recent_error_rate: number | null;
  queue_depth: number;
  oldest_queued_age_seconds: number | null;
  jobs_by_status: Record<string, number>;
  analyses_by_status: Record<string, number>;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  recent_errors: Array<{
    analysis_id: string;
    call_id: string;
    analysis_version: number;
    status: string;
    ai_coverage: string;
    error_code: string | null;
    error_detail: string | null;
    created_at: string;
  }>;
}

export interface SystemInvariantsResponse {
  all_passed: boolean;
  checks: Array<{
    name: string;
    description: string;
    violation_count: number;
    passed: boolean;
  }>;
}

export interface AuditLogItem {
  id: number;
  occurred_at: string;
  event_type: string;
  entity_type: string;
  entity_id: string | null;
  call_id: string | null;
  actor: string;
  request_id: string | null;
  details: Record<string, unknown>;
}
