import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

import { ApiClientError, getMe, login, logout } from "../services/api";
import type { AuthUser, LoginPayload } from "../types/auth";

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  backendUnavailable: boolean;
  loginAction: (payload: LoginPayload) => Promise<AuthUser>;
  logoutAction: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [backendUnavailable, setBackendUnavailable] = useState(false);

  const refreshUser = useCallback(async () => {
    try {
      const current = await getMe();
      setUser(current);
      setBackendUnavailable(false);
    } catch (err) {
      setUser(null);
      if (err instanceof ApiClientError && err.status === 0) {
        setBackendUnavailable(true);
      } else {
        setBackendUnavailable(false);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    getMe()
      .then((current) => {
        if (active) {
          setUser(current);
          setBackendUnavailable(false);
        }
      })
      .catch((err) => {
        if (active) {
          setUser(null);
          setBackendUnavailable(err instanceof ApiClientError && err.status === 0);
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  const loginAction = useCallback(async (payload: LoginPayload) => {
    const authenticated = await login(payload);
    setUser(authenticated);
    setBackendUnavailable(false);
    return authenticated;
  }, []);

  const logoutAction = useCallback(async () => {
    try {
      await logout();
    } finally {
      setUser(null);
    }
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        backendUnavailable,
        loginAction,
        logoutAction,
        refreshUser,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
