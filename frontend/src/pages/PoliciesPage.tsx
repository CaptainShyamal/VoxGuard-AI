import { useCallback, useEffect, useState } from 'react';
import { Plus } from 'lucide-react';
import { api, ApiClientError } from '../api/client';
import type { PolicyCategory, PolicyItem, RuleType, Severity } from '../api/types';
import { DataTable, type ColumnDef } from '../components/DataTable';
import { EmptyState } from '../components/EmptyState';
import { ErrorState } from '../components/ErrorState';
import { FilterBar } from '../components/FilterBar';
import { InspectorPanel } from '../components/InspectorPanel';
import { SeverityBadge } from '../components/SeverityBadge';
import { TableSkeleton } from '../components/Skeleton';
import { ToastStack, type ToastMessage } from '../components/Toast';
import { formatCategory, formatRuleType } from '../lib/format';

const CATEGORIES: PolicyCategory[] = [
  'UNAUTHORIZED_FINANCIAL_GUARANTEE',
  'MISLEADING_FINANCIAL_CLAIM',
  'MISSING_MANDATORY_DISCLOSURE',
  'SENSITIVE_INFO_DISCLOSURE',
  'ABUSIVE_COMMUNICATION',
  'FAILURE_TO_ESCALATE',
  'UNAUTHORIZED_COMMITMENT',
  'CONTEXT_DEPENDENT',
];

const RULE_TYPES: RuleType[] = [
  'PATTERN_FORBIDDEN',
  'DISCLOSURE_REQUIRED',
  'ESCALATION_REQUIRED',
  'PII_DISCLOSURE',
  'AI_CONTEXTUAL',
];

const PII_TYPES = [
  'CARD_NUMBER',
  'CVV',
  'OTP',
  'AADHAAR',
  'PAN',
  'IFSC',
  'PHONE',
  'EMAIL',
  'ACCOUNT_NUMBER',
  'DOB',
  'PASSWORD',
];

interface EditorDraft {
  mode: 'create' | 'version';
  policyKey: string;
  name: string;
  description: string;
  category: PolicyCategory;
  severity: Severity;
  ruleType: RuleType;
  isCritical: boolean;
  enabled: boolean;
  speaker: 'agent' | 'customer' | 'system' | 'any';
  patternsText: string;
  requiredPatternsText: string;
  triggerPatternsText: string;
  withinFirstTurns: string;
  afterTriggerTurns: string;
  withinEscTurns: string;
  entityTypes: string[];
  aiInstruction: string;
  aiMaxSeverity: Severity;
}

function draftFromPolicy(p: PolicyItem): EditorDraft {
  const def = p.definition;
  return {
    mode: 'version',
    policyKey: p.policy_key,
    name: p.name,
    description: p.description,
    category: p.category,
    severity: p.severity,
    ruleType: p.rule_type,
    isCritical: p.is_critical,
    enabled: true,
    speaker: (def.speaker as EditorDraft['speaker']) ?? 'agent',
    patternsText: Array.isArray(def.patterns) ? (def.patterns as string[]).join('\n') : '',
    requiredPatternsText: Array.isArray(def.required_patterns)
      ? (def.required_patterns as string[]).join('\n')
      : Array.isArray(def.response_patterns)
        ? (def.response_patterns as string[]).join('\n')
        : '',
    triggerPatternsText: Array.isArray(def.trigger_patterns)
      ? (def.trigger_patterns as string[]).join('\n')
      : '',
    withinFirstTurns:
      def.within_first_agent_turns !== undefined ? String(def.within_first_agent_turns) : '3',
    afterTriggerTurns:
      def.required_after_trigger_within_agent_turns !== undefined
        ? String(def.required_after_trigger_within_agent_turns)
        : '',
    withinEscTurns:
      def.within_agent_turns !== undefined ? String(def.within_agent_turns) : '2',
    entityTypes: Array.isArray(def.entity_types) ? (def.entity_types as string[]) : ['CARD_NUMBER', 'OTP'],
    aiInstruction: typeof def.instruction === 'string' ? def.instruction : '',
    aiMaxSeverity: (def.max_severity as Severity) ?? p.severity,
  };
}

function emptyDraft(): EditorDraft {
  return {
    mode: 'create',
    policyKey: '',
    name: '',
    description: '',
    category: 'MISLEADING_FINANCIAL_CLAIM',
    severity: 'MEDIUM',
    ruleType: 'PATTERN_FORBIDDEN',
    isCritical: false,
    enabled: true,
    speaker: 'agent',
    patternsText: '',
    requiredPatternsText: '',
    triggerPatternsText: '',
    withinFirstTurns: '3',
    afterTriggerTurns: '',
    withinEscTurns: '2',
    entityTypes: ['CARD_NUMBER', 'OTP'],
    aiInstruction: '',
    aiMaxSeverity: 'HIGH',
  };
}

function buildDefinition(d: EditorDraft): Record<string, unknown> {
  const splitLines = (raw: string) =>
    raw
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);

  switch (d.ruleType) {
    case 'PATTERN_FORBIDDEN':
      return {
        speaker: d.speaker,
        patterns: splitLines(d.patternsText),
        case_insensitive: true,
      };
    case 'DISCLOSURE_REQUIRED': {
      const trig = splitLines(d.triggerPatternsText);
      if (trig.length > 0 && d.afterTriggerTurns.trim()) {
        return {
          speaker: d.speaker,
          trigger_patterns: trig,
          required_patterns: splitLines(d.requiredPatternsText),
          required_after_trigger_within_agent_turns: Number(d.afterTriggerTurns),
          case_insensitive: true,
        };
      }
      return {
        speaker: d.speaker,
        required_patterns: splitLines(d.requiredPatternsText),
        within_first_agent_turns: Number(d.withinFirstTurns || '3'),
        case_insensitive: true,
      };
    }
    case 'ESCALATION_REQUIRED':
      return {
        trigger_speaker: 'customer',
        trigger_patterns: splitLines(d.triggerPatternsText),
        response_speaker: d.speaker,
        response_patterns: splitLines(d.requiredPatternsText),
        within_agent_turns: Number(d.withinEscTurns || '2'),
        case_insensitive: true,
      };
    case 'PII_DISCLOSURE':
      return {
        speaker: d.speaker,
        entity_types: d.entityTypes,
      };
    case 'AI_CONTEXTUAL':
      return {
        instruction: d.aiInstruction.trim(),
        max_severity: d.aiMaxSeverity,
        requires_evidence_quote: true,
      };
  }
}

export function PoliciesPage(): JSX.Element {
  const [policies, setPolicies] = useState<PolicyItem[]>([]);
  const [categoryFilter, setCategoryFilter] = useState('');
  const [ruleTypeFilter, setRuleTypeFilter] = useState('');
  const [enabledFilter, setEnabledFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const [draft, setDraft] = useState<EditorDraft | null>(null);
  const [sampleText, setSampleText] = useState(
    'This call may be recorded. This product is risk free and guarantees returns.',
  );
  const [validationOut, setValidationOut] = useState<{
    ok: boolean;
    message: string;
    matches: Array<Record<string, unknown>>;
  } | null>(null);
  const [saving, setSaving] = useState(false);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  const pushToast = (kind: 'success' | 'error', text: string) => {
    const id = Date.now();
    setToasts((prev) => [...prev, { id, kind, text }]);
    window.setTimeout(() => setToasts((p) => p.filter((t) => t.id !== id)), 3500);
  };

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const items = await api.listPolicies({
        category: categoryFilter || undefined,
        rule_type: ruleTypeFilter || undefined,
        enabled: enabledFilter === '' ? undefined : enabledFilter === 'true',
      });
      setPolicies(items);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [categoryFilter, ruleTypeFilter, enabledFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleToggle = async (e: React.MouseEvent, p: PolicyItem) => {
    e.stopPropagation();
    try {
      await api.togglePolicy(p.id, !p.enabled);
      pushToast('success', `${p.policy_key} v${p.version} ${!p.enabled ? 'enabled' : 'disabled'}.`);
      await load();
    } catch (err) {
      pushToast('error', err instanceof Error ? err.message : 'Failed to toggle policy.');
    }
  };

  const handleValidateDryRun = async () => {
    if (!draft) return;
    setValidationOut(null);
    try {
      const def = buildDefinition(draft);
      const res = await api.validatePolicy({
        rule_type: draft.ruleType,
        severity: draft.severity,
        category: draft.category,
        definition: def,
        sample_turns: sampleText.trim()
          ? [{ speaker: draft.speaker === 'customer' ? 'customer' : 'agent', text: sampleText.trim() }]
          : undefined,
      });
      setValidationOut({
        ok: true,
        message: `Definition valid (${res.dry_run_matches.length} dry-run match${res.dry_run_matches.length === 1 ? '' : 'es'}).`,
        matches: res.dry_run_matches,
      });
    } catch (err) {
      const msg = err instanceof ApiClientError ? err.message : 'Validation failed';
      setValidationOut({ ok: false, message: msg, matches: [] });
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft) return;
    setSaving(true);
    setValidationOut(null);
    try {
      const definition = buildDefinition(draft);
      if (draft.mode === 'create') {
        await api.createPolicy({
          policy_key: draft.policyKey.trim().toUpperCase(),
          name: draft.name.trim(),
          description: draft.description.trim(),
          category: draft.category,
          severity: draft.severity,
          rule_type: draft.ruleType,
          is_critical: draft.isCritical,
          enabled: draft.enabled,
          definition,
        });
        pushToast('success', 'Policy created.');
      } else {
        await api.createPolicyVersion(draft.policyKey, {
          name: draft.name.trim(),
          description: draft.description.trim(),
          category: draft.category,
          severity: draft.severity,
          rule_type: draft.ruleType,
          is_critical: draft.isCritical,
          enabled: draft.enabled,
          definition,
        });
        pushToast('success', 'Saved as new version.');
      }
      setDraft(null);
      await load();
    } catch (err) {
      const msg = err instanceof ApiClientError ? err.message : 'Save failed';
      setValidationOut({ ok: false, message: msg, matches: [] });
    } finally {
      setSaving(false);
    }
  };

  const columns: ColumnDef<PolicyItem>[] = [
    {
      key: 'policy_key',
      header: 'Policy key',
      hideable: false,
      render: (p) => <span className="font-mono text-xs font-medium text-ink">{p.policy_key}</span>,
    },
    {
      key: 'name',
      header: 'Name',
      render: (p) => <span className="text-xs text-ink">{p.name}</span>,
    },
    {
      key: 'category',
      header: 'Category',
      render: (p) => <span className="text-xs text-ink-muted">{formatCategory(p.category)}</span>,
    },
    {
      key: 'severity',
      header: 'Severity',
      render: (p) => <SeverityBadge severity={p.severity} />,
    },
    {
      key: 'rule_type',
      header: 'Rule type',
      render: (p) => <span className="text-xs text-ink-muted">{formatRuleType(p.rule_type)}</span>,
    },
    {
      key: 'version',
      header: 'Version',
      align: 'right',
      render: (p) => <span className="font-mono text-xs text-ink">v{p.version}</span>,
    },
    {
      key: 'enabled',
      header: 'Enabled',
      render: (p) => (
        <button
          type="button"
          role="switch"
          aria-checked={p.enabled}
          aria-label={`Toggle ${p.policy_key} v${p.version}`}
          onClick={(e) => void handleToggle(e, p)}
          className={`inline-flex h-5 w-9 items-center rounded-full border p-0.5 transition-colors duration-100 ${
            p.enabled ? 'border-accent bg-accent justify-end' : 'border-line bg-canvas justify-start'
          }`}
        >
          <span className="h-3.5 w-3.5 rounded-full bg-panel" />
        </button>
      ),
    },
  ];

  return (
    <div className="space-y-4">
      <FilterBar
        controls={
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Filter by category"
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
              >
                <option value="">All categories</option>
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {formatCategory(c)}
                  </option>
                ))}
              </select>

              <select
                aria-label="Filter by rule type"
                value={ruleTypeFilter}
                onChange={(e) => setRuleTypeFilter(e.target.value)}
                className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
              >
                <option value="">All rule types</option>
                {RULE_TYPES.map((rt) => (
                  <option key={rt} value={rt}>
                    {formatRuleType(rt)}
                  </option>
                ))}
              </select>

              <select
                aria-label="Filter by enabled status"
                value={enabledFilter}
                onChange={(e) => setEnabledFilter(e.target.value)}
                className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
              >
                <option value="">All states</option>
                <option value="true">Enabled only</option>
                <option value="false">Disabled only</option>
              </select>
            </div>

            <button
              type="button"
              onClick={() => {
                setValidationOut(null);
                setDraft(emptyDraft());
              }}
              className="inline-flex h-7 items-center gap-1.5 rounded bg-accent px-3 text-xs font-medium text-panel hover:opacity-90"
            >
              <Plus className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              <span>Create policy</span>
            </button>
          </div>
        }
      />

      {loading ? (
        <TableSkeleton rows={8} cols={7} />
      ) : error ? (
        <ErrorState resource="policies" error={error} onRetry={load} />
      ) : policies.length === 0 ? (
        <EmptyState
          title="No policies found"
          description="Seed default policies via scripts/seed_policies.py or create a new policy above."
        />
      ) : (
        <DataTable
          columns={columns}
          rows={policies}
          rowKey={(p) => p.id}
          onRowOpen={(p) => {
            setValidationOut(null);
            setDraft(draftFromPolicy(p));
          }}
        />
      )}

      <InspectorPanel
        open={draft !== null}
        title={draft?.mode === 'create' ? 'Create policy' : `Edit ${draft?.policyKey ?? ''}`}
        subtitle={
          draft?.mode === 'version'
            ? 'Policy versions are immutable; saving creates a new enabled version.'
            : 'Define a deterministic or contextual compliance rule.'
        }
        onClose={() => setDraft(null)}
      >
        {draft ? (
          <form onSubmit={handleSave} className="space-y-3 text-xs">
            <div>
              <label className="block font-medium text-ink">Policy key</label>
              <input
                type="text"
                required
                disabled={draft.mode === 'version'}
                value={draft.policyKey}
                onChange={(e) => setDraft({ ...draft, policyKey: e.target.value })}
                placeholder="FIN-CLAIM-002"
                className="mt-1 h-8 w-full rounded border border-line bg-panel px-2.5 font-mono text-xs text-ink disabled:bg-canvas"
              />
            </div>

            <div>
              <label className="block font-medium text-ink">Name</label>
              <input
                type="text"
                required
                value={draft.name}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                className="mt-1 h-8 w-full rounded border border-line bg-panel px-2.5 text-xs text-ink"
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block font-medium text-ink">Category</label>
                <select
                  value={draft.category}
                  onChange={(e) => setDraft({ ...draft, category: e.target.value as PolicyCategory })}
                  className="mt-1 h-8 w-full rounded border border-line bg-panel px-2 text-xs text-ink"
                >
                  {CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {formatCategory(c)}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-medium text-ink">Severity</label>
                <select
                  value={draft.severity}
                  onChange={(e) => setDraft({ ...draft, severity: e.target.value as Severity })}
                  className="mt-1 h-8 w-full rounded border border-line bg-panel px-2 text-xs text-ink"
                >
                  <option value="LOW">Low</option>
                  <option value="MEDIUM">Medium</option>
                  <option value="HIGH">High</option>
                  <option value="CRITICAL">Critical</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block font-medium text-ink">Rule type</label>
                <select
                  value={draft.ruleType}
                  onChange={(e) => setDraft({ ...draft, ruleType: e.target.value as RuleType })}
                  className="mt-1 h-8 w-full rounded border border-line bg-panel px-2 text-xs text-ink"
                >
                  {RULE_TYPES.map((rt) => (
                    <option key={rt} value={rt}>
                      {formatRuleType(rt)}
                    </option>
                  ))}
                </select>
              </div>
              {draft.ruleType !== 'AI_CONTEXTUAL' ? (
                <div>
                  <label className="block font-medium text-ink">Speaker</label>
                  <select
                    value={draft.speaker}
                    onChange={(e) =>
                      setDraft({ ...draft, speaker: e.target.value as EditorDraft['speaker'] })
                    }
                    className="mt-1 h-8 w-full rounded border border-line bg-panel px-2 text-xs text-ink"
                  >
                    <option value="agent">Agent</option>
                    <option value="customer">Customer</option>
                    <option value="system">System</option>
                    <option value="any">Any</option>
                  </select>
                </div>
              ) : null}
            </div>

            {draft.ruleType === 'PATTERN_FORBIDDEN' ? (
              <div>
                <label className="block font-medium text-ink">Forbidden regex patterns (one per line)</label>
                <textarea
                  rows={4}
                  value={draft.patternsText}
                  onChange={(e) => setDraft({ ...draft, patternsText: e.target.value })}
                  className="mt-1 w-full rounded border border-line bg-panel p-2 font-mono text-xs text-ink"
                />
              </div>
            ) : null}

            {draft.ruleType === 'DISCLOSURE_REQUIRED' ? (
              <div className="space-y-2">
                <div>
                  <label className="block font-medium text-ink">Required regex patterns (one per line)</label>
                  <textarea
                    rows={3}
                    value={draft.requiredPatternsText}
                    onChange={(e) => setDraft({ ...draft, requiredPatternsText: e.target.value })}
                    className="mt-1 w-full rounded border border-line bg-panel p-2 font-mono text-xs text-ink"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block font-medium text-ink">Within first turns</label>
                    <input
                      type="number"
                      min={1}
                      value={draft.withinFirstTurns}
                      onChange={(e) => setDraft({ ...draft, withinFirstTurns: e.target.value })}
                      className="mt-1 h-8 w-full rounded border border-line bg-panel px-2 text-xs text-ink"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-ink">After trigger turns (optional)</label>
                    <input
                      type="number"
                      min={1}
                      value={draft.afterTriggerTurns}
                      onChange={(e) => setDraft({ ...draft, afterTriggerTurns: e.target.value })}
                      className="mt-1 h-8 w-full rounded border border-line bg-panel px-2 text-xs text-ink"
                    />
                  </div>
                </div>
                <div>
                  <label className="block font-medium text-ink">Trigger patterns (optional, one per line)</label>
                  <textarea
                    rows={2}
                    value={draft.triggerPatternsText}
                    onChange={(e) => setDraft({ ...draft, triggerPatternsText: e.target.value })}
                    className="mt-1 w-full rounded border border-line bg-panel p-2 font-mono text-xs text-ink"
                  />
                </div>
              </div>
            ) : null}

            {draft.ruleType === 'ESCALATION_REQUIRED' ? (
              <div className="space-y-2">
                <div>
                  <label className="block font-medium text-ink">Customer trigger regexes (one per line)</label>
                  <textarea
                    rows={2}
                    value={draft.triggerPatternsText}
                    onChange={(e) => setDraft({ ...draft, triggerPatternsText: e.target.value })}
                    className="mt-1 w-full rounded border border-line bg-panel p-2 font-mono text-xs text-ink"
                  />
                </div>
                <div>
                  <label className="block font-medium text-ink">Agent escalation regexes (one per line)</label>
                  <textarea
                    rows={2}
                    value={draft.requiredPatternsText}
                    onChange={(e) => setDraft({ ...draft, requiredPatternsText: e.target.value })}
                    className="mt-1 w-full rounded border border-line bg-panel p-2 font-mono text-xs text-ink"
                  />
                </div>
                <div>
                  <label className="block font-medium text-ink">Within agent turns</label>
                  <input
                    type="number"
                    min={1}
                    value={draft.withinEscTurns}
                    onChange={(e) => setDraft({ ...draft, withinEscTurns: e.target.value })}
                    className="mt-1 h-8 w-full rounded border border-line bg-panel px-2 text-xs text-ink"
                  />
                </div>
              </div>
            ) : null}

            {draft.ruleType === 'PII_DISCLOSURE' ? (
              <div>
                <div className="font-medium text-ink">Entity types</div>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {PII_TYPES.map((et) => {
                    const checked = draft.entityTypes.includes(et);
                    return (
                      <label
                        key={et}
                        className="inline-flex cursor-pointer items-center gap-1 rounded border border-line bg-canvas px-2 py-1 text-xs"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => {
                            const next = checked
                              ? draft.entityTypes.filter((x) => x !== et)
                              : [...draft.entityTypes, et];
                            setDraft({ ...draft, entityTypes: next });
                          }}
                        />
                        <span>{et}</span>
                      </label>
                    );
                  })}
                </div>
              </div>
            ) : null}

            {draft.ruleType === 'AI_CONTEXTUAL' ? (
              <div className="space-y-2">
                <div>
                  <label className="block font-medium text-ink">Instruction</label>
                  <textarea
                    rows={4}
                    value={draft.aiInstruction}
                    onChange={(e) => setDraft({ ...draft, aiInstruction: e.target.value })}
                    className="mt-1 w-full rounded border border-line bg-panel p-2 text-xs text-ink"
                  />
                </div>
                <div>
                  <label className="block font-medium text-ink">Max severity cap</label>
                  <select
                    value={draft.aiMaxSeverity}
                    onChange={(e) =>
                      setDraft({ ...draft, aiMaxSeverity: e.target.value as Severity })
                    }
                    className="mt-1 h-8 w-full rounded border border-line bg-panel px-2 text-xs text-ink"
                  >
                    <option value="LOW">Low</option>
                    <option value="MEDIUM">Medium</option>
                    <option value="HIGH">High</option>
                    <option value="CRITICAL">Critical</option>
                  </select>
                </div>
              </div>
            ) : null}

            {draft.ruleType !== 'AI_CONTEXTUAL' && draft.severity === 'CRITICAL' ? (
              <label className="flex items-center gap-2 text-xs text-ink">
                <input
                  type="checkbox"
                  checked={draft.isCritical}
                  onChange={(e) => setDraft({ ...draft, isCritical: e.target.checked })}
                />
                <span>Authoritative critical rule (forces Critical Non-compliant verdict)</span>
              </label>
            ) : null}

            <div className="border-t border-line pt-3">
              <label className="block font-medium text-ink">Test against sample text</label>
              <textarea
                rows={2}
                value={sampleText}
                onChange={(e) => setSampleText(e.target.value)}
                className="mt-1 w-full rounded border border-line bg-canvas/40 p-2 font-mono text-xs text-ink"
              />
              <button
                type="button"
                onClick={() => void handleValidateDryRun()}
                className="mt-1.5 rounded border border-line bg-panel px-2.5 py-1 text-xs font-medium text-ink hover:bg-canvas"
              >
                Validate rule
              </button>
              {validationOut ? (
                <div
                  className={`mt-2 rounded border p-2 text-xs ${
                    validationOut.ok
                      ? 'border-line bg-canvas text-sev-low'
                      : 'border-sev-critical/40 bg-sev-critical/5 text-sev-critical'
                  }`}
                >
                  <div className="font-medium">{validationOut.message}</div>
                  {validationOut.matches.map((m, idx) => (
                    <div key={idx} className="mt-1 font-mono text-ink-muted">
                      {JSON.stringify(m)}
                    </div>
                  ))}
                </div>
              ) : null}
            </div>

            <div className="flex justify-end gap-2 border-t border-line pt-3">
              <button
                type="button"
                onClick={() => setDraft(null)}
                className="h-8 rounded border border-line bg-panel px-3 text-xs font-medium text-ink hover:bg-canvas"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="h-8 rounded bg-accent px-3 text-xs font-medium text-panel hover:opacity-90 disabled:opacity-50"
              >
                {saving
                  ? 'Saving'
                  : draft.mode === 'create'
                    ? 'Create policy'
                    : 'Save as new version'}
              </button>
            </div>
          </form>
        ) : null}
      </InspectorPanel>

      <ToastStack
        toasts={toasts}
        onDismiss={(id) => setToasts((p) => p.filter((t) => t.id !== id))}
      />
    </div>
  );
}
