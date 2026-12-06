import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api, setRuntimeApiKey, setUnauthorizedHandler } from '../api/client';
import type { SystemStatus } from '../api/types';

const STORAGE_KEY = 'voxguard_dashboard_key';

interface AuthContextValue {
  apiKey: string;
  authenticated: boolean;
  systemStatus: SystemStatus | null;
  signIn: (key: string) => Promise<void>;
  signOut: () => void;
  refreshStatus: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }): JSX.Element {
  const [apiKey, setApiKey] = useState<string>(() => {
    try {
      const stored = sessionStorage.getItem(STORAGE_KEY) ?? '';
      if (stored) setRuntimeApiKey(stored);
      return stored;
    } catch {
      return '';
    }
  });
  const [authenticated, setAuthenticated] = useState<boolean>(false);
  const [systemStatus, setSystemStatus] = useState<SystemStatus | null>(null);

  const signOut = useCallback(() => {
    setRuntimeApiKey('');
    setApiKey('');
    setAuthenticated(false);
    setSystemStatus(null);
    try {
      sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      // ignore storage errors
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(signOut);
    return () => setUnauthorizedHandler(null);
  }, [signOut]);

  const refreshStatus = useCallback(async () => {
    if (!apiKey) return;
    const status = await api.getSystemStatus();
    setSystemStatus(status);
  }, [apiKey]);

  useEffect(() => {
    let active = true;
    if (!apiKey) {
      setAuthenticated(false);
      return;
    }
    setRuntimeApiKey(apiKey);
    api
      .verifyDashboardKey(apiKey)
      .then((status) => {
        if (!active) return;
        setSystemStatus(status);
        setAuthenticated(true);
      })
      .catch(() => {
        if (!active) return;
        signOut();
      });
    return () => {
      active = false;
    };
  }, [apiKey, signOut]);

  const signIn = useCallback(async (key: string) => {
    const trimmed = key.trim();
    const status = await api.verifyDashboardKey(trimmed);
    setRuntimeApiKey(trimmed);
    try {
      sessionStorage.setItem(STORAGE_KEY, trimmed);
    } catch {
      // ignore storage errors
    }
    setApiKey(trimmed);
    setSystemStatus(status);
    setAuthenticated(true);
  }, []);

  return (
    <AuthContext.Provider value={{ apiKey, authenticated, systemStatus, signIn, signOut, refreshStatus }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
