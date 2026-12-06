import type {
  AiEvaluationStatus,
  AnalysisStatus,
  IncidentStatus,
  PolicyCategory,
  RuleType,
  Severity,
  Verdict,
} from '../api/types';

export function formatVerdict(v: Verdict | null | undefined): string {
  switch (v) {
    case 'COMPLIANT':
      return 'Compliant';
    case 'NON_COMPLIANT':
      return 'Non-compliant';
    case 'NEEDS_REVIEW':
      return 'Needs review';
    case 'INCOMPLETE':
      return 'Incomplete';
    default:
      return 'Pending';
  }
}

export function formatAnalysisStatus(s: AnalysisStatus | null | undefined): string {
  switch (s) {
    case 'PENDING':
      return 'Pending';
    case 'RUNNING':
      return 'Running';
    case 'COMPLETED':
      return 'Complete';
    case 'PARTIAL':
      return 'Partial';
    case 'FAILED':
      return 'Failed';
    default:
      return 'Pending';
  }
}

export function formatAiEvalStatus(s: AiEvaluationStatus | null | undefined): string {
  switch (s) {
    case 'COMPLETED':
      return 'Completed';
    case 'FAILED':
      return 'Failed';
    case 'UNAVAILABLE':
      return 'Unavailable';
    case 'SKIPPED':
      return 'Skipped';
    default:
      return 'Unavailable';
  }
}

export function formatIncidentStatus(s: IncidentStatus): string {
  switch (s) {
    case 'OPEN':
      return 'Open';
    case 'INVESTIGATING':
      return 'Investigating';
    case 'RESOLVED':
      return 'Resolved';
    case 'FALSE_POSITIVE':
      return 'False positive';
  }
}

export function formatSeverity(s: Severity | string | null | undefined): string {
  switch (s) {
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

export function formatCategory(c: PolicyCategory | string): string {
  switch (c) {
    case 'SENSITIVE_INFO_DISCLOSURE':
      return 'Sensitive info disclosure';
    case 'UNAUTHORIZED_FINANCIAL_GUARANTEE':
      return 'Unauthorized financial guarantee';
    case 'MISLEADING_FINANCIAL_CLAIM':
      return 'Misleading financial claim';
    case 'FAILURE_TO_ESCALATE':
      return 'Failure to escalate';
    case 'UNAUTHORIZED_COMMITMENT':
      return 'Unauthorized commitment';
    case 'CONTEXT_DEPENDENT':
      return 'Context dependent';
    case 'MISSING_MANDATORY_DISCLOSURE':
      return 'Missing mandatory disclosure';
    case 'ABUSIVE_COMMUNICATION':
      return 'Abusive communication';
    default:
      return c.toLowerCase().replace(/_/g, ' ');
  }
}

export function formatRuleType(r: RuleType): string {
  switch (r) {
    case 'PATTERN_FORBIDDEN':
      return 'Forbidden pattern';
    case 'DISCLOSURE_REQUIRED':
      return 'Required disclosure';
    case 'ESCALATION_REQUIRED':
      return 'Required escalation';
    case 'PII_DISCLOSURE':
      return 'Sensitive data check';
    case 'AI_CONTEXTUAL':
      return 'Contextual AI';
  }
}

export function formatPiiEntityLabel(entityType: string): string {
  switch (entityType.toUpperCase()) {
    case 'CARD_NUMBER':
      return 'card number';
    case 'ACCOUNT_NUMBER':
      return 'account number';
    case 'AADHAAR':
      return 'aadhaar';
    case 'PAN':
      return 'pan';
    case 'IFSC':
      return 'ifsc';
    case 'OTP':
      return 'otp';
    case 'CVV':
      return 'cvv';
    case 'DOB':
      return 'date of birth';
    case 'PHONE':
      return 'phone';
    case 'EMAIL':
      return 'email';
    case 'PASSWORD':
      return 'password';
    default:
      return entityType.toLowerCase().replace(/_/g, ' ');
  }
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return 'Unknown';
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

export function formatRelativeTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const diffSec = Math.round((Date.now() - date.getTime()) / 1000);
  if (Math.abs(diffSec) < 60) return 'just now';
  const diffMin = Math.round(diffSec / 60);
  if (Math.abs(diffMin) < 60) return diffMin > 0 ? `${diffMin}m ago` : `in ${-diffMin}m`;
  const diffHr = Math.round(diffMin / 60);
  if (Math.abs(diffHr) < 24) return diffHr > 0 ? `${diffHr}h ago` : `in ${-diffHr}h`;
  const diffDay = Math.round(diffHr / 24);
  if (Math.abs(diffDay) < 30) return diffDay > 0 ? `${diffDay}d ago` : `in ${-diffDay}d`;
  return date.toLocaleDateString();
}

export function formatAbsoluteTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}
