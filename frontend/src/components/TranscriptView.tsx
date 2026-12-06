import { useEffect, useState } from 'react';
import { AlertTriangle } from 'lucide-react';
import type { PiiSummary, PiiTokenSpan, RedactedTurn, Severity, ViolationItem } from '../api/types';
import { formatDuration, formatSeverity } from '../lib/format';
import { EvidenceMarker } from './EvidenceMarker';
import { Redaction } from './Redaction';

const SEV_RANK: Record<Severity, number> = { CRITICAL: 4, HIGH: 3, MEDIUM: 2, LOW: 1 };

function highestSeverity(violations: ViolationItem[]): Severity {
  return violations.reduce<Severity>(
    (best, cur) => (SEV_RANK[cur.severity] > SEV_RANK[best] ? cur.severity : best),
    'LOW',
  );
}

function spanStyle(severity: Severity, selected: boolean): React.CSSProperties {
  const colorMap: Record<Severity, { bg: string; underline: string }> = {
    CRITICAL: { bg: 'rgba(179, 38, 30, 0.10)', underline: 'var(--sev-critical)' },
    HIGH: { bg: 'rgba(194, 84, 10, 0.10)', underline: 'var(--sev-high)' },
    MEDIUM: { bg: 'rgba(154, 106, 0, 0.10)', underline: 'var(--sev-medium)' },
    LOW: { bg: 'rgba(63, 122, 90, 0.10)', underline: 'var(--sev-low)' },
  };
  const cfg = colorMap[severity];
  return {
    backgroundColor: cfg.bg,
    textDecorationLine: 'underline',
    textDecorationColor: cfg.underline,
    textDecorationThickness: '2px',
    textUnderlineOffset: '3px',
    outline: selected ? '2px solid var(--accent)' : undefined,
    borderRadius: '2px',
  };
}

function speakerDisplay(speaker: string): string {
  switch (speaker.toLowerCase()) {
    case 'agent':
      return 'Agent';
    case 'customer':
      return 'Customer';
    case 'system':
      return 'System';
    default:
      return speaker;
  }
}

interface TurnSegment {
  start: number;
  end: number;
  piiSpan?: PiiTokenSpan;
  violation?: ViolationItem;
}

function segmentTurnText(
  turn: RedactedTurn,
  piiSpans: PiiTokenSpan[],
  spanViolations: ViolationItem[],
): TurnSegment[] {
  const textLen = turn.text.length;
  const cuts = new Set<number>([0, textLen]);

  for (const p of piiSpans) {
    if (p.start >= 0 && p.end <= textLen && p.end > p.start) {
      cuts.add(p.start);
      cuts.add(p.end);
    }
  }
  for (const v of spanViolations) {
    if (
      v.evidence_start !== null &&
      v.evidence_end !== null &&
      v.evidence_start >= 0 &&
      v.evidence_end <= textLen &&
      v.evidence_end > v.evidence_start
    ) {
      cuts.add(v.evidence_start);
      cuts.add(v.evidence_end);
    }
  }

  const points = Array.from(cuts).sort((a, b) => a - b);
  const segments: TurnSegment[] = [];

  for (let i = 0; i < points.length - 1; i++) {
    const start = points[i];
    const end = points[i + 1];
    if (end <= start) continue;

    const matchingPii = piiSpans.find((p) => start >= p.start && end <= p.end);
    const matchingViols = spanViolations.filter(
      (v) =>
        v.evidence_start !== null &&
        v.evidence_end !== null &&
        start >= v.evidence_start &&
        end <= v.evidence_end,
    );
    matchingViols.sort((a, b) => SEV_RANK[b.severity] - SEV_RANK[a.severity]);

    segments.push({
      start,
      end,
      piiSpan: matchingPii,
      violation: matchingViols[0],
    });
  }
  return segments;
}

export function TranscriptView({
  turns,
  piiSummary,
  violations,
  selectedViolationId,
  flashNonce,
  onSelectViolation,
}: {
  turns: RedactedTurn[];
  piiSummary: PiiSummary;
  violations: ViolationItem[];
  selectedViolationId: string | null;
  flashNonce: number;
  onSelectViolation: (violationId: string) => void;
}): JSX.Element {
  const [flashingId, setFlashingId] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedViolationId || flashNonce === 0) return;
    const anchor = document.querySelector<HTMLElement>(
      `[data-violation-anchor="${CSS.escape(selectedViolationId)}"]`,
    );
    if (anchor && typeof anchor.scrollIntoView === 'function') {
      anchor.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
    setFlashingId(selectedViolationId);
    const timer = window.setTimeout(() => setFlashingId(null), 620);
    return () => window.clearTimeout(timer);
  }, [selectedViolationId, flashNonce]);

  const absenceViolations = violations.filter((v) => v.evidence_type === 'ABSENCE');
  const spanViolations = violations.filter((v) => v.evidence_type === 'SPAN');

  const absenceAnchorMap = new Map<number, ViolationItem[]>();
  const unanchoredAbsences: ViolationItem[] = [];

  for (const av of absenceViolations) {
    const checked = Array.isArray(av.evidence_detail?.checked_turns)
      ? (av.evidence_detail?.checked_turns as number[])
      : [];
    const anchorTurn =
      typeof av.evidence_detail?.trigger_turn === 'number'
        ? (av.evidence_detail.trigger_turn as number)
        : checked.length > 0
          ? checked[0]
          : null;
    if (anchorTurn !== null && turns.some((t) => t.idx === anchorTurn)) {
      const list = absenceAnchorMap.get(anchorTurn) ?? [];
      list.push(av);
      absenceAnchorMap.set(anchorTurn, list);
    } else {
      unanchoredAbsences.push(av);
    }
  }

  return (
    <div className="rounded border border-line bg-panel">
      <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <div className="text-xs font-medium text-ink">
          Redacted transcript ({turns.length} turns · {piiSummary.total_redactions} redactions)
        </div>
        <div className="text-xs text-ink-muted">Click highlighted evidence to inspect</div>
      </div>

      {unanchoredAbsences.map((av) => (
        <AbsenceBanner
          key={av.id}
          violation={av}
          selected={selectedViolationId === av.id}
          flashing={flashingId === av.id}
          onSelect={() => onSelectViolation(av.id)}
        />
      ))}

      <div className="divide-y divide-line">
        {turns.map((turn) => {
          const turnPii = (piiSummary.spans ?? []).filter((s) => s.turn_index === turn.idx);
          const turnSpanViols = spanViolations.filter((v) => v.evidence_turn_index === turn.idx);
          const turnAbsences = absenceAnchorMap.get(turn.idx) ?? [];
          const allTurnViols = [...turnSpanViols, ...turnAbsences];
          const segments = segmentTurnText(turn, turnPii, turnSpanViols);
          const isAgent = turn.speaker.toLowerCase() === 'agent';

          return (
            <div key={turn.idx}>
              {turnAbsences.map((av) => (
                <AbsenceBanner
                  key={av.id}
                  violation={av}
                  selected={selectedViolationId === av.id}
                  flashing={flashingId === av.id}
                  onSelect={() => onSelectViolation(av.id)}
                />
              ))}
              <div
                className={`grid grid-cols-[124px_1fr] gap-3 px-4 py-2.5 ${
                  allTurnViols.length > 0 ? 'bg-canvas/50' : ''
                }`}
              >
                <div className="flex items-start justify-between gap-2 pt-0.5 text-xs">
                  <div>
                    <div className={`font-medium ${isAgent ? 'text-ink' : 'text-ink-muted'}`}>
                      {speakerDisplay(turn.speaker)}
                    </div>
                    <div className="tabular-nums text-ink-muted">
                      #{String(turn.idx).padStart(2, '0')}
                      {turn.offset_seconds !== null ? ` · ${formatDuration(turn.offset_seconds)}` : ''}
                    </div>
                  </div>
                  {allTurnViols.length > 0 ? (
                    <EvidenceMarker
                      severity={highestSeverity(allTurnViols)}
                      count={allTurnViols.length}
                      label={`${formatSeverity(highestSeverity(allTurnViols))} violation on turn ${turn.idx}`}
                    />
                  ) : null}
                </div>

                <div className="min-w-0 font-mono text-[13px] leading-[1.6] text-ink break-words">
                  {segments.map((seg, sIdx) => {
                    const sliceText = turn.text.slice(seg.start, seg.end);
                    const v = seg.violation;
                    const isFirstSpanNode =
                      v !== undefined && v.evidence_start === seg.start;
                    const isSelected = v !== undefined && selectedViolationId === v.id;
                    const isFlashing = v !== undefined && flashingId === v.id;

                    if (seg.piiSpan) {
                      return (
                        <span
                          key={`${turn.idx}-${sIdx}`}
                          data-violation-anchor={isFirstSpanNode && v ? v.id : undefined}
                          className={isFlashing ? 'animate-evidence-flash rounded-sm' : undefined}
                        >
                          <Redaction
                            entityType={seg.piiSpan.entity_type}
                            flagged={Boolean(v)}
                            selected={isSelected}
                            onClick={v ? () => onSelectViolation(v.id) : undefined}
                          />
                        </span>
                      );
                    }

                    if (v) {
                      return (
                        <mark
                          key={`${turn.idx}-${sIdx}`}
                          data-violation-anchor={isFirstSpanNode ? v.id : undefined}
                          data-violation-id={v.id}
                          role="button"
                          tabIndex={0}
                          onClick={() => onSelectViolation(v.id)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault();
                              onSelectViolation(v.id);
                            }
                          }}
                          title={`${v.policy_key}: ${v.policy_name}`}
                          style={spanStyle(v.severity, isSelected)}
                          className={`cursor-pointer px-0.5 text-ink ${
                            isFlashing ? 'animate-evidence-flash' : ''
                          }`}
                        >
                          {sliceText}
                        </mark>
                      );
                    }

                    return <span key={`${turn.idx}-${sIdx}`}>{sliceText}</span>;
                  })}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function AbsenceBanner({
  violation,
  selected,
  flashing,
  onSelect,
}: {
  violation: ViolationItem;
  selected: boolean;
  flashing: boolean;
  onSelect: () => void;
}): JSX.Element {
  const checkedTurns = Array.isArray(violation.evidence_detail?.checked_turns)
    ? (violation.evidence_detail?.checked_turns as number[])
    : [];
  const required = Array.isArray(violation.evidence_detail?.required_patterns)
    ? (violation.evidence_detail?.required_patterns as string[])
    : Array.isArray(violation.evidence_detail?.response_patterns)
      ? (violation.evidence_detail?.response_patterns as string[])
      : [];

  return (
    <button
      type="button"
      data-violation-anchor={violation.id}
      onClick={onSelect}
      className={`flex w-full items-start gap-2 border-b border-line px-4 py-2 text-left text-xs ${
        selected ? 'ring-2 ring-inset ring-accent' : ''
      } ${flashing ? 'animate-evidence-flash' : ''}`}
      style={{ backgroundColor: 'rgba(194, 84, 10, 0.08)' }}
    >
      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sev-high" strokeWidth={1.75} aria-hidden="true" />
      <div className="min-w-0">
        <div className="font-medium text-ink">
          {violation.policy_name} ({formatSeverity(violation.severity)} · Absence)
        </div>
        <div className="mt-0.5 text-ink-muted">
          {violation.description}
          {checkedTurns.length > 0 ? ` Checked turns: ${checkedTurns.map((n) => `#${n}`).join(', ')}.` : ''}
          {required.length > 0 ? ` Expected pattern: ${required[0]}` : ''}
        </div>
      </div>
    </button>
  );
}
