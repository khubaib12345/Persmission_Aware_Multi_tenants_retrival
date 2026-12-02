import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ApiFailure, api, setAuthSession, type MeResponse, type TenantSummary } from "./api";

const TOKEN_KEY = "securerag.token";
const TENANT_KEY = "securerag.tenant";

/**
 * Adopt a developer-issued token for a seeded identity and reload.
 *
 * This is not a client-side role switch: the token is issued by the backend
 * (`/dev/impersonate`), audited there, and every subsequent request runs the
 * normal verification, membership and policy path.
 */
export function adoptDevelopmentToken(token: string) {
  sessionStorage.setItem(TOKEN_KEY, token);
  sessionStorage.removeItem(TENANT_KEY);
  window.location.assign("/");
}

type AuthState = {
  token: string | null;
  me: MeResponse | null;
  tenantId: string | null;
  loading: boolean;
  error: string | null;
  login: (email: string) => Promise<void>;
  logout: () => Promise<void>;
  selectTenant: (tenantId: string) => Promise<void>;
  refresh: () => Promise<void>;
  can: (permission: string) => boolean;
  activeTenant: TenantSummary | null;
};

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [tenantId, setTenantId] = useState<string | null>(null);
  const [me, setMe] = useState<MeResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadMe = useCallback(async (nextToken: string, nextTenant: string | null) => {
    setAuthSession(nextToken, nextTenant);
    const payload = await api.get<MeResponse>("/auth/me", { tenant: true });
    setMe(payload);
    if (!nextTenant && payload.memberships.length > 0) {
      const preferred = sessionStorage.getItem(TENANT_KEY) ?? payload.memberships[0].id;
      const valid = payload.memberships.some((membership) => membership.id === preferred);
      const chosen = valid ? preferred : payload.memberships[0].id;
      sessionStorage.setItem(TENANT_KEY, chosen);
      setTenantId(chosen);
      setAuthSession(nextToken, chosen);
      const refreshed = await api.get<MeResponse>("/auth/me", { tenant: true });
      setMe(refreshed);
    }
  }, []);

  useEffect(() => {
    const stored = sessionStorage.getItem(TOKEN_KEY);
    const storedTenant = sessionStorage.getItem(TENANT_KEY);
    if (!stored) {
      setLoading(false);
      return;
    }
    setToken(stored);
    setTenantId(storedTenant);
    loadMe(stored, storedTenant)
      .catch(() => {
        sessionStorage.removeItem(TOKEN_KEY);
        sessionStorage.removeItem(TENANT_KEY);
        setToken(null);
        setMe(null);
      })
      .finally(() => setLoading(false));
  }, [loadMe]);

  const login = useCallback(
    async (email: string) => {
      setError(null);
      setLoading(true);
      try {
        const response = await api.post<{ access_token: string }>(
          "/auth/dev-login",
          { email },
          { tenant: false },
        );
        sessionStorage.setItem(TOKEN_KEY, response.access_token);
        sessionStorage.removeItem(TENANT_KEY);
        setToken(response.access_token);
        setAuthSession(response.access_token, null);
        await loadMe(response.access_token, null);
      } catch (err) {
        const message =
          err instanceof ApiFailure ? err.error.message : "Unable to sign in. Check the API.";
        setError(message);
        throw err;
      } finally {
        setLoading(false);
      }
    },
    [loadMe],
  );

  const logout = useCallback(async () => {
    try {
      await api.post("/auth/logout", undefined, { tenant: true });
    } catch {
      /* logout is best effort */
    }
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(TENANT_KEY);
    setAuthSession(null, null);
    setToken(null);
    setTenantId(null);
    setMe(null);
  }, []);

  const selectTenant = useCallback(
    async (nextTenantId: string) => {
      if (!token) return;
      await api.post(`/tenants/${nextTenantId}/switch`, undefined, { tenant: false });
      sessionStorage.setItem(TENANT_KEY, nextTenantId);
      setTenantId(nextTenantId);
      setAuthSession(token, nextTenantId);
      await loadMe(token, nextTenantId);
    },
    [loadMe, token],
  );

  const refresh = useCallback(async () => {
    if (!token) return;
    await loadMe(token, tenantId);
  }, [loadMe, tenantId, token]);

  const can = useCallback(
    (permission: string) => Boolean(me?.permissions.includes(permission)),
    [me],
  );

  const activeTenant = useMemo(
    () => me?.memberships.find((membership) => membership.id === tenantId) ?? null,
    [me, tenantId],
  );

  const value: AuthState = {
    token,
    me,
    tenantId,
    loading,
    error,
    login,
    logout,
    selectTenant,
    refresh,
    can,
    activeTenant,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
