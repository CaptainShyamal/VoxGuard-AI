import { useState } from 'react';
import type { ReactNode } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Database,
  FileCheck2,
  Keyboard,
  KeyRound,
  LayoutGrid,
  LogOut,
  PhoneCall,
  ShieldAlert,
} from 'lucide-react';
import { NavLink, useLocation, useSearchParams } from 'react-router-dom';
import type { DemoScope } from '../api/types';
import { useAuth } from '../auth/AuthContext';

const NAV_ITEMS = [
  { to: '/', label: 'Overview', icon: LayoutGrid, end: true },
  { to: '/calls', label: 'Calls', icon: PhoneCall, end: false },
  { to: '/policies', label: 'Policies', icon: FileCheck2, end: false },
  { to: '/incidents', label: 'Incidents', icon: ShieldAlert, end: false },
  { to: '/analytics', label: 'Analytics', icon: BarChart3, end: false },
  { to: '/system', label: 'System', icon: Activity, end: false },
];

function pageTitleForPath(pathname: string): string {
  if (pathname === '/') return 'Overview';
  if (pathname.startsWith('/calls/')) return 'Call details';
  if (pathname.startsWith('/calls')) return 'Calls';
  if (pathname.startsWith('/policies')) return 'Policies';
  if (pathname.startsWith('/incidents')) return 'Incidents';
  if (pathname.startsWith('/analytics')) return 'Analytics';
  if (pathname.startsWith('/system')) return 'System';
  return 'VoxGuard AI';
}

export function useDemoScope(): [DemoScope, (next: DemoScope) => void] {
  const [searchParams, setSearchParams] = useSearchParams();
  const raw = searchParams.get('demo');
  const scope: DemoScope = raw === 'real' || raw === 'demo' ? raw : 'all';

  const setScope = (next: DemoScope) => {
    const nextParams = new URLSearchParams(searchParams);
    if (next === 'all') nextParams.delete('demo');
    else nextParams.set('demo', next);
    setSearchParams(nextParams, { replace: true });
  };

  return [scope, setScope];
}

export function AppShell({ children }: { children: ReactNode }): JSX.Element {
  const { systemStatus, signOut } = useAuth();
  const location = useLocation();
  const [demoScope, setDemoScope] = useDemoScope();
  const [helpOpen, setHelpOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  const pageTitle = pageTitleForPath(location.pathname);
  const dbLabel =
    systemStatus?.database_source === 'supabase'
      ? 'Supabase'
      : systemStatus?.database_source === 'local'
        ? 'Local database'
        : 'PostgreSQL';

  const llmDegraded =
    systemStatus !== null &&
    systemStatus.llm_status !== 'healthy' &&
    systemStatus.llm_provider !== 'disabled';
  const llmDisabled = systemStatus !== null && systemStatus.llm_status === 'disabled';

  const preserveSearch = location.search;

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <aside
        aria-label="Primary navigation"
        className="fixed bottom-0 left-0 top-0 z-20 flex w-14 flex-col border-r border-line bg-panel xl:w-[216px]"
      >
        <div className="flex h-10 items-center border-b border-line px-3 xl:px-4">
          <span className="truncate text-sm font-semibold tracking-tight text-ink">
            <span className="xl:hidden">VG</span>
            <span className="hidden xl:inline">VoxGuard AI</span>
          </span>
        </div>

        <nav className="flex-1 space-y-0.5 py-2">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={{ pathname: item.to, search: preserveSearch }}
                end={item.end}
                title={item.label}
                className={({ isActive }) =>
                  `relative flex h-9 items-center gap-2.5 px-4 text-sm transition-colors duration-100 ${
                    isActive
                      ? 'font-medium text-ink'
                      : 'font-normal text-ink-muted hover:bg-canvas hover:text-ink'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    {isActive ? (
                      <span
                        aria-hidden="true"
                        className="absolute bottom-1.5 left-0 top-1.5 w-0.5 bg-accent"
                      />
                    ) : null}
                    <Icon className="h-4 w-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                    <span className="hidden truncate xl:inline">{item.label}</span>
                  </>
                )}
              </NavLink>
            );
          })}
        </nav>

        <div className="border-t border-line p-2 text-xs text-ink-muted">
          <button
            type="button"
            onClick={() => setHelpOpen((v) => !v)}
            title="Keyboard shortcuts"
            className="flex w-full items-center gap-2 rounded px-2 py-1.5 hover:bg-canvas hover:text-ink"
          >
            <Keyboard className="h-4 w-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
            <span className="hidden xl:inline">Shortcuts</span>
          </button>
        </div>
      </aside>

      <div className="pl-14 xl:pl-[216px]">
        <header className="sticky top-0 z-20 flex h-10 items-center justify-between border-b border-line bg-panel px-4 lg:px-6">
          <h1 className="text-sm font-semibold text-ink">{pageTitle}</h1>

          <div className="flex items-center gap-3 text-xs">
            <span
              className="hidden items-center gap-1.5 rounded-sm border border-line bg-canvas px-2 py-0.5 text-ink-muted sm:inline-flex"
              title={systemStatus?.database_version ?? 'Database connection status'}
            >
              <Database className="h-3 w-3" strokeWidth={1.5} aria-hidden="true" />
              <span>{dbLabel}</span>
            </span>

            <label className="flex items-center gap-1.5 text-ink-muted">
              <span className="hidden sm:inline">Data</span>
              <select
                aria-label="Demo data filter"
                value={demoScope}
                onChange={(e) => setDemoScope(e.target.value as DemoScope)}
                className="h-7 rounded border border-line bg-panel px-2 text-xs text-ink"
              >
                <option value="all">All calls</option>
                <option value="real">Production only</option>
                <option value="demo">Demo only</option>
              </select>
            </label>

            <div className="relative">
              <button
                type="button"
                onClick={() => setMenuOpen((v) => !v)}
                aria-label="API key and session menu"
                className="inline-flex h-7 items-center gap-1.5 rounded border border-line bg-panel px-2 text-xs text-ink hover:bg-canvas"
              >
                <KeyRound className="h-3.5 w-3.5 text-ink-muted" strokeWidth={1.5} aria-hidden="true" />
                <span className="hidden sm:inline">Session</span>
              </button>
              {menuOpen ? (
                <div className="absolute right-0 top-8 z-30 w-48 rounded border border-line bg-panel p-1.5 shadow-floating">
                  <div className="px-2 py-1 text-xs text-ink-muted">Dashboard key active</div>
                  <button
                    type="button"
                    onClick={() => {
                      setMenuOpen(false);
                      signOut();
                    }}
                    className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-xs text-sev-critical hover:bg-canvas"
                  >
                    <LogOut className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                    <span>Sign out</span>
                  </button>
                </div>
              ) : null}
            </div>
          </div>
        </header>

        {helpOpen ? (
          <div className="border-b border-line bg-panel px-6 py-2.5 text-xs text-ink-muted">
            <div className="flex max-w-[1600px] flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-4">
                <span>
                  <kbd className="rounded-sm border border-line bg-canvas px-1.5 py-0.5 font-mono text-ink">/</kbd>{' '}
                  Focus search
                </span>
                <span>
                  <kbd className="rounded-sm border border-line bg-canvas px-1.5 py-0.5 font-mono text-ink">j</kbd>{' '}
                  /{' '}
                  <kbd className="rounded-sm border border-line bg-canvas px-1.5 py-0.5 font-mono text-ink">k</kbd>{' '}
                  Select row
                </span>
                <span>
                  <kbd className="rounded-sm border border-line bg-canvas px-1.5 py-0.5 font-mono text-ink">Enter</kbd>{' '}
                  Open selected call
                </span>
                <span>
                  <kbd className="rounded-sm border border-line bg-canvas px-1.5 py-0.5 font-mono text-ink">Esc</kbd>{' '}
                  Close inspector
                </span>
              </div>
              <button
                type="button"
                onClick={() => setHelpOpen(false)}
                className="font-medium text-accent hover:underline"
              >
                Dismiss
              </button>
            </div>
          </div>
        ) : null}

        {llmDegraded || llmDisabled ? (
          <div
            role="status"
            className="flex items-center gap-2 border-b border-line px-4 py-2 text-xs text-ink lg:px-6"
            style={{ backgroundColor: 'rgba(154, 106, 0, 0.08)' }}
          >
            <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-sev-medium" strokeWidth={1.75} aria-hidden="true" />
            <span>
              Contextual AI evaluation is currently {systemStatus?.llm_status ?? 'unavailable'}.
              Deterministic rules remain enforced; calls with enabled contextual policies complete as Partial / Needs review rather than Compliant.
            </span>
          </div>
        ) : null}

        <main className="mx-auto max-w-[1600px] p-6">{children}</main>
      </div>
    </div>
  );
}
