import { useState } from 'react';
import { KeyRound } from 'lucide-react';
import { ApiClientError } from '../api/client';
import { useAuth } from '../auth/AuthContext';

export function SignInPage(): JSX.Element {
  const { signIn } = useAuth();
  const [keyInput, setKeyInput] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!keyInput.trim()) {
      setErrorMsg('Enter the dashboard API key.');
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    try {
      await signIn(keyInput);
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
            <input
              id="dashboard-api-key"
              type="password"
              autoComplete="current-password"
              value={keyInput}
              onChange={(e) => setKeyInput(e.target.value)}
              placeholder="Paste DASHBOARD_API_KEY"
              className="mt-1 h-9 w-full rounded border border-line bg-panel px-3 font-mono text-sm text-ink"
            />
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
      </div>
    </div>
  );
}
