import { useState } from 'react';
import { Eye, EyeOff, KeyRound } from 'lucide-react';
import { ApiClientError } from '../api/client';
import { useAuth } from '../auth/AuthContext';

const LOCAL_EVALUATION_KEY = 'change-me-dashboard';

export function SignInPage(): JSX.Element {
  const { signIn } = useAuth();
  const [keyInput, setKeyInput] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const authenticate = async (candidateKey: string) => {
    if (!candidateKey.trim()) {
      setErrorMsg('Enter the dashboard API key.');
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    try {
      await signIn(candidateKey);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(
          `Sign-in failed. The API returned ${err.status || 'network error'} (${err.message}). Request id ${err.requestId}.`,
        );
      } else {
        setErrorMsg('Sign-in failed. Verify the API server is reachable.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await authenticate(keyInput);
  };

  const handleLocalDefaultSignIn = async () => {
    setKeyInput(LOCAL_EVALUATION_KEY);
    await authenticate(LOCAL_EVALUATION_KEY);
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4">
      <div className="w-full max-w-sm rounded border border-line bg-panel p-6">
        <div className="flex items-center gap-2 text-ink">
          <KeyRound className="h-4 w-4 text-accent" strokeWidth={1.75} aria-hidden="true" />
          <h1 className="text-base font-semibold">VoxGuard AI</h1>
        </div>
        <p className="mt-1.5 text-sm text-ink-muted">
          Enter the dashboard API key configured on the backend to inspect calls, policies, and incidents.
        </p>

        <form onSubmit={handleSubmit} className="mt-4 space-y-3">
          <div>
            <label htmlFor="dashboard-api-key" className="block text-xs font-medium text-ink">
              Dashboard API key
            </label>
            <div className="relative mt-1">
              <input
                id="dashboard-api-key"
                type={showKey ? 'text' : 'password'}
                autoComplete="current-password"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
                placeholder="Paste DASHBOARD_API_KEY"
                className="h-9 w-full rounded border border-line bg-panel pl-3 pr-9 font-mono text-sm text-ink"
              />
              <button
                type="button"
                onClick={() => setShowKey((prev) => !prev)}
                aria-label={showKey ? 'Hide key' : 'Show key'}
                className="absolute inset-y-0 right-0 flex items-center px-2.5 text-ink-muted hover:text-ink"
              >
                {showKey ? (
                  <EyeOff className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                ) : (
                  <Eye className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                )}
              </button>
            </div>
          </div>

          {errorMsg ? (
            <p role="alert" className="text-xs text-sev-critical">
              {errorMsg}
            </p>
          ) : null}

          <button
            type="submit"
            disabled={submitting}
            className="h-9 w-full rounded bg-accent px-3 text-sm font-medium text-panel hover:opacity-90 disabled:opacity-50"
          >
            {submitting ? 'Verifying key' : 'Sign in'}
          </button>
        </form>

        <div className="mt-4 border-t border-line pt-4">
          <p className="text-xs leading-relaxed text-ink-muted">
            Local evaluation stacks seeded from{' '}
            <code className="font-mono text-ink">.env.example</code> use{' '}
            <code className="font-mono text-ink">{LOCAL_EVALUATION_KEY}</code> in development mode.
          </p>
          <button
            type="button"
            disabled={submitting}
            onClick={() => {
              void handleLocalDefaultSignIn();
            }}
            className="mt-2.5 h-8 w-full rounded border border-line bg-canvas px-3 text-xs font-medium text-ink hover:bg-panel disabled:opacity-50"
          >
            Sign in with local default
          </button>
        </div>
      </div>
    </div>
  );
}
