'use client';

/**
 * AuthProvider — React context for authentication state.
 *
 * Provides:
 * - user object (null if not logged in)
 * - isLoading (true while checking auth on mount)
 * - login / logout / register helpers
 * - Token management via interceptors
 */

import React, { createContext, useContext, useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import * as authApi from '@/lib/api/auth';
import { installAuthInterceptors } from './auth-interceptor';
import { sessionCache } from '@/lib/cache';

// ── Types ───────────────────────────────────────────────────────────────────

export interface AuthUser {
  id: string;
  name: string;
  email: string;
  is_verified: boolean;
  is_active: boolean;
  organization?: string | null;
  role?: string | null;
  phone?: string | null;
  date_of_birth?: string | null;
  gender?: string | null;
}

interface AuthContextValue {
  user: AuthUser | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: authApi.RegisterPayload) => Promise<authApi.RegisterResponse>;
  updateUser: (user: AuthUser) => void;
  logout: () => Promise<void>;
  deleteAccount: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

// Install interceptors once at module level
let interceptorsInstalled = false;

// ── Provider ────────────────────────────────────────────────────────────────

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const router = useRouter();

  // Install interceptors on first render
  useEffect(() => {
    if (!interceptorsInstalled) {
      installAuthInterceptors();
      interceptorsInstalled = true;
    }
  }, []);

  const refreshUser = useCallback(async () => {
    try {
      setUser(await authApi.getMe());
    } catch {
      setUser(null);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    localStorage.removeItem("cortex_access_token");
    localStorage.removeItem("cortex_refresh_token");
    refreshUser();
  }, [refreshUser]);

  const login = useCallback(async (email: string, password: string) => {
    // Drop any cached data from a previously logged-in account so one user
    // never sees another user's jobs/conversations from the in-memory cache.
    sessionCache.clear();
    await authApi.login({ email, password });
    const me = await authApi.getMe();
    setUser(me);
  }, []);

  const register = useCallback(async (payload: authApi.RegisterPayload) => {
    const result = await authApi.register(payload);
    return result;
  }, []);

  const updateUser = useCallback((updatedUser: AuthUser) => {
    setUser(updatedUser);
  }, []);

  const logout = useCallback(async () => {
    await authApi.logout();
    sessionCache.clear();
    setUser(null);
    router.push('/login');
  }, [router]);

  const deleteAccount = useCallback(async () => {
    await authApi.deleteAccount();
    sessionCache.clear();
    setUser(null);
    router.push('/login');
  }, [router]);

  const value: AuthContextValue = {
    user,
    isLoading,
    isAuthenticated: !!user,
    login,
    register,
    updateUser,
    logout,
    deleteAccount,
    refreshUser,
  };

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

// ── Hook ────────────────────────────────────────────────────────────────────

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return ctx;
}
