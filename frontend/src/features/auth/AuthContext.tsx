import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useApi } from "../../api/ApiContext";
import { setAuthToken, setUnauthorizedHandler } from "../../api/http";
import type { User } from "../../api/types";
import { setSignedInPermissions } from "../../lib/permissions";

export interface Session {
  token: string;
  user: User;
}

interface AuthContextValue {
  user: User | null;
  /** True after the server rejected our token, so the login page can explain why. */
  sessionExpired: boolean;
  /** True after the person pressed Sign out, so the next sign-in does not return to their page. */
  signedOutByChoice: boolean;
  /** True after 30 minutes without activity signed the person out (see SessionTimeout). */
  signedOutIdle: boolean;
  login(email: string, password: string): Promise<User>;
  logout(): void;
  /** Signs out an unattended session; the next sign-in returns to the same page. */
  signOutIdle(): void;
  markPasswordChanged(): void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

interface AuthProviderProps {
  children: ReactNode;
  /** Lets tests start already signed in. */
  initialSession?: Session | null;
}

export function AuthProvider({ children, initialSession = null }: AuthProviderProps) {
  const api = useApi();
  const [user, setUser] = useState<User | null>(() => {
    // Set the token before the first render so child screens send it with their first request.
    if (initialSession) setAuthToken(initialSession.token);
    setSignedInPermissions(initialSession?.user.permissions);
    return initialSession?.user ?? null;
  });
  const [sessionExpired, setSessionExpired] = useState(false);
  const [signedOutByChoice, setSignedOutByChoice] = useState(false);
  const [signedOutIdle, setSignedOutIdle] = useState(false);

  const clearSession = useCallback(() => {
    setAuthToken(null);
    setSignedInPermissions(null);
    setUser(null);
  }, []);

  const logout = useCallback(() => {
    clearSession();
    setSignedOutByChoice(true);
  }, [clearSession]);

  const signOutIdle = useCallback(() => {
    clearSession();
    setSignedOutIdle(true);
  }, [clearSession]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      clearSession();
      setSessionExpired(true);
    });
    return () => setUnauthorizedHandler(null);
  }, [clearSession]);

  const login = useCallback(
    async (email: string, password: string) => {
      const result = await api.login(email, password);
      setAuthToken(result.token);
      // Menus and buttons follow this user's permissions (the API enforces the same list).
      setSignedInPermissions(result.user.permissions);
      setSessionExpired(false);
      setSignedOutByChoice(false);
      setSignedOutIdle(false);
      setUser(result.user);
      return result.user;
    },
    [api],
  );

  const markPasswordChanged = useCallback(() => {
    setUser((current) => (current ? { ...current, mustChangePassword: false } : current));
  }, []);

  const value = useMemo(
    () => ({ user, sessionExpired, signedOutByChoice, signedOutIdle, login, logout, signOutIdle, markPasswordChanged }),
    [user, sessionExpired, signedOutByChoice, signedOutIdle, login, logout, signOutIdle, markPasswordChanged],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside an AuthProvider.");
  return value;
}

/** For screens that only render when signed in. */
export function useCurrentUser(): User {
  const { user } = useAuth();
  if (!user) throw new Error("useCurrentUser was used while signed out.");
  return user;
}
