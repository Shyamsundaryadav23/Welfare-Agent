import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, tokenStore, UNAUTHORIZED_EVENT } from "@/services/api";
import type { Role, User } from "@/types/api";

type AuthState =
  | { status: "loading"; user: null }
  | { status: "anonymous"; user: null }
  | { status: "authenticated"; user: User };

interface AuthContextValue {
  state: AuthState;
  login: (email: string, password: string) => Promise<void>;
  register: (body: { email: string; password: string; display_name: string; attributes: Record<string, unknown> }) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [state, setState] = useState<AuthState>({ status: tokenStore.get() ? "loading" : "anonymous", user: null });

  const logout = useCallback(() => {
    tokenStore.clear();
    qc.clear(); // never leave one user's cached data around for the next
    setState({ status: "anonymous", user: null });
  }, [qc]);

  useEffect(() => {
    if (!tokenStore.get()) return;
    let cancelled = false;
    api.me().then(
      (user) => !cancelled && setState({ status: "authenticated", user }),
      () => { if (!cancelled) { tokenStore.clear(); setState({ status: "anonymous", user: null }); } },
    );
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    const onUnauthorized = () => { qc.clear(); setState({ status: "anonymous", user: null }); };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [qc]);

  const establishSession = useCallback(async (accessToken: string) => {
    tokenStore.set(accessToken);
    try {
      const user = await api.me();
      qc.clear();
      setState({ status: "authenticated", user });
    } catch (error) {
      tokenStore.clear();
      throw error;
    }
  }, [qc]);

  const login = useCallback(async (email: string, password: string) => {
    const { access_token } = await api.login(email, password);
    await establishSession(access_token);
  }, [establishSession]);

  const register = useCallback(async (body: { email: string; password: string; display_name: string; attributes: Record<string, unknown> }) => {
    const { access_token } = await api.registerCitizen(body);
    await establishSession(access_token);
  }, [establishSession]);

  const value = useMemo(() => ({ state, login, register, logout }), [state, login, register, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}

/** UI convenience only. The backend enforces every permission independently. */
export function useHasRole(...roles: Role[]): boolean {
  const { state } = useAuth();
  return state.status === "authenticated" && roles.includes(state.user.role);
}
