"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { authApi } from "./api";
import { AuthScreen } from "./AuthScreen";
import {
  AUTH_EXPIRED_EVENT,
  clearAuthSession,
  clearUserBrowserData,
  getAuthToken,
  getStoredAuthUser,
  setAuthSession,
} from "@/lib/authStorage";
import type { AuthResponse, AuthUser } from "@/types/auth";

type AuthContextValue = {
  user: AuthUser;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [validating, setValidating] = useState(true);

  const signOutLocally = useCallback(() => {
    const current = getStoredAuthUser();
    if (current) clearUserBrowserData(current.id);
    clearAuthSession();
    setUser(null);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function validateSession() {
      const token = getAuthToken();
      const storedUser = getStoredAuthUser();
      if (!token || !storedUser) {
        clearAuthSession();
        if (!cancelled) setValidating(false);
        return;
      }
      try {
        const currentUser = await authApi.me();
        if (!cancelled) setUser(currentUser);
      } catch {
        if (!cancelled) signOutLocally();
      } finally {
        if (!cancelled) setValidating(false);
      }
    }
    void validateSession();
    return () => {
      cancelled = true;
    };
  }, [signOutLocally]);

  useEffect(() => {
    window.addEventListener(AUTH_EXPIRED_EVENT, signOutLocally);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, signOutLocally);
  }, [signOutLocally]);

  const authenticate = useCallback((response: AuthResponse) => {
    setAuthSession(response);
    setUser(response.user);
  }, []);

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } finally {
      signOutLocally();
    }
  }, [signOutLocally]);

  const value = useMemo(() => (user ? { user, logout } : null), [user, logout]);

  if (validating) {
    return (
      <main className="auth-loading" role="status">
        <span className="brand-seal" aria-hidden="true">RAG</span>
        <p>正在验证登录状态…</p>
      </main>
    );
  }
  if (!user || !value) {
    return <AuthScreen onAuthenticated={authenticate} />;
  }
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
