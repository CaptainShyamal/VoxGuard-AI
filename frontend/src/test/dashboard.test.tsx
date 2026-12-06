import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiClientError, setRuntimeApiKey } from '../api/client';
import type { CallSummaryItem, PiiSummary, RedactedTurn, ViolationItem } from '../api/types';
import { AuthProvider } from '../auth/AuthContext';
import { AppShell } from '../components/AppShell';
import { ErrorState } from '../components/ErrorState';
import { TranscriptView } from '../components/TranscriptView';
import { CallsPage } from '../pages/CallsPage';
import { VerdictBadge } from '../components/VerdictBadge';

describe('VoxGuard frontend core components and states', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    sessionStorage.clear();
    setRuntimeApiKey('');
  });

  it('renders TranscriptView offsets, redactions, absence banners, and escapes <script> as literal text', () => {
    const turns: RedactedTurn[] = [
      {
        idx: 0,
        speaker: 'agent',
        text: 'Hello, card [CARD_NUMBER_1] is on file.',
        offset_seconds: 0,
      },
      {
        idx: 1,
        speaker: 'customer',
        text: "<script>alert('xss')</script> I will go to consumer court.",
        offset_seconds: 10,
      },
    ];
    const piiSummary: PiiSummary = {
      total_redactions: 1,
      counts: { CARD_NUMBER: 1 },
      spans: [
        {
          entity_type: 'CARD_NUMBER',
          token: '[CARD_NUMBER_1]',
          turn_index: 0,
          start: 12,
          end: 27,
        },
      ],
    };
    const violations: ViolationItem[] = [
      {
        id: 'v-span-1',
        analysis_id: 'a-1',
        call_id: 'c-1',
        policy_id: 'p-1',
        policy_key: 'PII-DISCLOSURE-001',
        policy_name: 'Agent discloses sensitive data',
        source: 'DETERMINISTIC',
        category: 'SENSITIVE_INFO_DISCLOSURE',
        severity: 'CRITICAL',
        confidence: '1.000',
        review_status: 'CONFIRMED',
        description: 'Disclosed card number.',
        evidence_type: 'SPAN',
        evidence_turn_index: 0,
        evidence_start: 12,
        evidence_end: 27,
        evidence_text: '[CARD_NUMBER_1]',
        evidence_detail: null,
        created_at: '2026-01-15T10:00:00Z',
      },
      {
        id: 'v-abs-1',
        analysis_id: 'a-1',
        call_id: 'c-1',
        policy_id: 'p-2',
        policy_key: 'ESC-001',
        policy_name: 'Escalation of complaint',
        source: 'DETERMINISTIC',
        category: 'FAILURE_TO_ESCALATE',
        severity: 'HIGH',
        confidence: '1.000',
        review_status: 'CONFIRMED',
        description: 'Agent did not escalate within 2 turns.',
        evidence_type: 'ABSENCE',
        evidence_turn_index: null,
        evidence_start: null,
        evidence_end: null,
        evidence_text: null,
        evidence_detail: { trigger_turn: 1, checked_turns: [1], response_patterns: ['transfer'] },
        created_at: '2026-01-15T10:00:00Z',
      },
    ];

    const onSelect = vi.fn();
    const { container } = render(
      <TranscriptView
        turns={turns}
        piiSummary={piiSummary}
        violations={violations}
        selectedViolationId={null}
        flashNonce={0}
        onSelectViolation={onSelect}
      />,
    );

    // XSS payload is rendered strictly as text, never an executable <script> tag
    expect(container.querySelector('script')).toBeNull();
    expect(screen.getByText(/<script>alert\('xss'\)<\/script>/)).toBeInTheDocument();

    // Redaction rendered with human entity label
    expect(screen.getByText('card number')).toBeInTheDocument();

    // Absence banner rendered with checked turns
    const absenceBtn = screen.getByRole('button', { name: /Escalation of complaint/i });
    expect(absenceBtn).toBeInTheDocument();
    fireEvent.click(absenceBtn);
    expect(onSelect).toHaveBeenCalledWith('v-abs-1');
  });

  it('displays human verdict labels and ErrorState with request id and retry', () => {
    render(<VerdictBadge verdict="NON_COMPLIANT" />);
    expect(screen.getByText('Non-compliant')).toBeInTheDocument();
    expect(screen.queryByText('NON_COMPLIANT')).toBeNull();

    const retry = vi.fn();
    render(
      <ErrorState
        resource="calls"
        error={new ApiClientError('database unavailable', 503, 'DATABASE_UNAVAILABLE', 'req-7f3a')}
        onRetry={retry}
      />,
    );
    expect(screen.getByText(/503 \(database unavailable\)/)).toBeInTheDocument();
    expect(screen.getByText(/Request id req-7f3a/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it('renders degraded AI banner when LLM status is unavailable and maps CallsPage filters to query params', async () => {
    sessionStorage.setItem('voxguard_dashboard_key', 'test-key');

    const mockCalls: CallSummaryItem[] = [
      {
        call_id: 'c-1',
        source_system: 'sample',
        external_call_id: 'sample-clean-001',
        agent_id: 'agent-01',
        customer_ref: null,
        is_demo: true,
        started_at: '2026-01-15T10:00:00Z',
        duration_seconds: 120,
        turn_count: 4,
        status: 'PARTIAL',
        verdict: 'NEEDS_REVIEW',
        risk_score: null,
        risk_level: null,
        ai_coverage: 'UNAVAILABLE',
        ai_evaluation_status: 'UNAVAILABLE',
        violation_count: 0,
      },
    ];

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/api/v1/system/status')) {
        return new Response(
          JSON.stringify({
            api_status: 'ok',
            database_connected: true,
            database_source: 'local',
            database_version: 'PostgreSQL 16.6',
            llm_provider: 'groq',
            llm_model: null,
            llm_status: 'unconfigured',
            llm_fallback_enabled: true,
            llm_recent_error_rate: null,
            queue_depth: 0,
            oldest_queued_age_seconds: null,
            jobs_by_status: {},
            analyses_by_status: {},
            latency_p50_ms: null,
            latency_p95_ms: null,
            recent_errors: [],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/api/v1/calls')) {
        return new Response(JSON.stringify({ items: mockCalls, next_cursor: null }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response('{}', { status: 404 });
    });

    render(
      <MemoryRouter initialEntries={['/calls']}>
        <AuthProvider>
          <AppShell>
            <Routes>
              <Route path="/calls" element={<CallsPage />} />
            </Routes>
          </AppShell>
        </AuthProvider>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText(/Contextual AI evaluation is currently unconfigured/i)).toBeInTheDocument();
    });
    expect(screen.getByText('sample-clean-001')).toBeInTheDocument();
    expect(screen.getByText('Not scored')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Needs attention' }));
    await waitFor(() => {
      const callUrls = fetchMock.mock.calls.map((c) => String(c[0]));
      expect(callUrls.some((u) => u.includes('needs_attention=true'))).toBe(true);
    });
  });
});
