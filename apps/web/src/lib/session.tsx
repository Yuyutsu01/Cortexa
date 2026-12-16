"use client";

/**
 * Session state: the authenticated user, their organizations, and the
 * currently selected workspace. Shared across the dashboard via context.
 */

import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import {
  authApi,
  getToken,
  orgApi,
  setToken,
  setUnauthorizedHandler,
  type OrganizationWithRole,
  type User,
} from "./api";

const ACTIVE_ORG_KEY = "cortexa.activeOrg";

type SessionStatus = "loading" | "authenticated" | "anonymous";

interface SessionValue {
  status: SessionStatus;
  user: User | null;
  organizations: OrganizationWithRole[];
  activeOrg: OrganizationWithRole | null;
  setActiveOrgId: (id: string) => void;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, fullName?: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshOrganizations: () => Promise<OrganizationWithRole[]>;
}

const SessionContext = createContext<SessionValue | null>(null);

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<SessionStatus>("loading");
  const [user, setUser] = useState<User | null>(null);
  const [organizations, setOrganizations] = useState<OrganizationWithRole[]>([]);
  const [activeOrgId, setActiveOrgIdState] = useState<string | null>(null);

  const clearSession = useCallback(() => {
    setToken(null);
    setUser(null);
    setOrganizations([]);
    setStatus("anonymous");
  }, []);

  const refreshOrganizations = useCallback(async () => {
    const orgs = await orgApi.list();
    setOrganizations(orgs);
    setActiveOrgIdState((current) => {
      const stored = current ?? window.localStorage.getItem(ACTIVE_ORG_KEY);
      if (stored && orgs.some((o) => o.id === stored)) return stored;
      return orgs[0]?.id ?? null;
    });
    return orgs;
  }, []);

  const bootstrap = useCallback(async () => {
    if (!getToken()) {
      setStatus("anonymous");
      return;
    }
    try {
      const me = await authApi.me();
      setUser(me);
      await refreshOrganizations();
      setStatus("authenticated");
    } catch {
      clearSession();
    }
  }, [clearSession, refreshOrganizations]);

  useEffect(() => {
    setUnauthorizedHandler(clearSession);
    void bootstrap();
    return () => setUnauthorizedHandler(null);
  }, [bootstrap, clearSession]);

  const setActiveOrgId = useCallback((id: string) => {
    window.localStorage.setItem(ACTIVE_ORG_KEY, id);
    setActiveOrgIdState(id);
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      const token = await authApi.login(email, password);
      setToken(token.access_token);
      await bootstrap();
    },
    [bootstrap]
  );

  const register = useCallback(
    async (email: string, password: string, fullName?: string) => {
      await authApi.register(email, password, fullName);
      await login(email, password);
    },
    [login]
  );

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } catch {
      // Token may already be invalid; clearing local state is what matters.
    }
    clearSession();
  }, [clearSession]);

  const activeOrg = useMemo(
    () => organizations.find((o) => o.id === activeOrgId) ?? null,
    [organizations, activeOrgId]
  );

  const value = useMemo<SessionValue>(
    () => ({
      status,
      user,
      organizations,
      activeOrg,
      setActiveOrgId,
      login,
      register,
      logout,
      refreshOrganizations,
    }),
    [
      status,
      user,
      organizations,
      activeOrg,
      setActiveOrgId,
      login,
      register,
      logout,
      refreshOrganizations,
    ]
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession must be used inside <SessionProvider>");
  return ctx;
}

export function canManage(role: string | undefined | null): boolean {
  return role === "owner" || role === "admin";
}

/** Owners, admins and members can change workspace data; viewers are read-only. */
export function canWrite(role: string | undefined | null): boolean {
  return role === "owner" || role === "admin" || role === "member";
}
