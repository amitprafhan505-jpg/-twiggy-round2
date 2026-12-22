import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api, getApiBaseUrl } from '../api/client';
import { ApiError, OnboardingInput, UserMe } from '../types';

const TOKEN_STORAGE_KEY = 'twiggy.session.token';
const EVAL_MODE = import.meta.env.VITE_ENABLE_EVAL_MODE !== 'false';

interface AuthContextValue {
  token: string | null;
  user: UserMe | null;
  loading: boolean;
  evalMode: boolean;
  apiBaseUrl: string;
  signInWithEvalProfile: (input: OnboardingInput) => Promise<void>;
  updateProfile: (profile: Partial<OnboardingInput> & { address?: string | null; name?: string }) => Promise<void>;
  refreshUser: () => Promise<void>;
  logout: () => Promise<void>;
  handleUnauthorized: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function readStoredToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

function storeToken(token: string | null): void {
  try {
    if (token) sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    else sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // Session storage can be unavailable in hardened browser contexts.
  }
}

function tokenExpired(token: string): boolean {
  try {
    const payload = token.split('.')[1];
    if (!payload) return false;
    const normalized = payload.replace(/-/g, '+').replace(/_/g, '/');
    const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, '=');
    const decoded = JSON.parse(atob(padded)) as { exp?: number };
    return typeof decoded.exp === 'number' && decoded.exp * 1000 <= Date.now();
  } catch {
    return false;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() => {
    const stored = readStoredToken();
    return stored && !tokenExpired(stored) ? stored : null;
  });
  const [user, setUser] = useState<UserMe | null>(null);
  const [loading, setLoading] = useState(() => Boolean(readStoredToken()));

  const clearSession = useCallback(() => {
    storeToken(null);
    setToken(null);
    setUser(null);
  }, []);

  const refreshUser = useCallback(async () => {
    const current = readStoredToken();
    if (!current) {
      setUser(null);
      return;
    }
    try {
      setUser(await api.getMe(current));
    } catch (error) {
      if (error instanceof ApiError && (error.status === 401 || error.code === 'TOKEN_REVOKED' || error.code === 'AUTH_REQUIRED')) {
        clearSession();
      } else {
        throw error;
      }
    }
  }, [clearSession]);

  useEffect(() => {
    let cancelled = false;
    async function bootstrap() {
      const stored = readStoredToken();
      if (!stored || tokenExpired(stored)) {
        storeToken(null);
        setToken(null);
        setUser(null);
        setLoading(false);
        return;
      }
      try {
        const me = await api.getMe(stored);
        if (!cancelled) {
          setToken(stored);
          setUser(me);
        }
      } catch (error) {
        if (!cancelled) {
          if (error instanceof ApiError && (error.status === 401 || error.code === 'TOKEN_REVOKED' || error.code === 'AUTH_REQUIRED')) {
            clearSession();
          }
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, [clearSession]);

  const signInWithEvalProfile = useCallback(
    async (input: OnboardingInput) => {
      const response = await api.issueEvalToken(input);
      storeToken(response.token);
      setToken(response.token);
      setUser(await api.getMe(response.token));
    },
    [],
  );

  const updateProfile = useCallback(
    async (profile: Partial<OnboardingInput> & { address?: string | null; name?: string }) => {
      const current = readStoredToken();
      if (!current) throw new ApiError(401, 'AUTH_REQUIRED', 'You must be signed in to update your profile.');
      setUser(await api.updateProfile(current, profile));
    },
    [],
  );

  const logout = useCallback(async () => {
    const current = readStoredToken();
    if (current) {
      try {
        await api.logout(current);
      } catch {
        // Local logout still proceeds if the backend is unreachable.
      }
    }
    clearSession();
  }, [clearSession]);

  const handleUnauthorized = useCallback(() => {
    clearSession();
  }, [clearSession]);

  const value = useMemo<AuthContextValue>(
    () => ({
      token,
      user,
      loading,
      evalMode: EVAL_MODE,
      apiBaseUrl: getApiBaseUrl(),
      signInWithEvalProfile,
      updateProfile,
      refreshUser,
      logout,
      handleUnauthorized,
    }),
    [token, user, loading, signInWithEvalProfile, updateProfile, refreshUser, logout, handleUnauthorized],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within AuthProvider');
  return context;
}
