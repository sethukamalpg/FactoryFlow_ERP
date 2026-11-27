// frontend/src/context/AuthContext.tsx
import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  signIn,
  signInWithGoogle,
  consumeGoogleRedirect,
  signUp,
  signOut as firebaseSignOut,
  resetPassword,
  onAuthChange,
  isFirebaseConfigured,
  type FirebaseUser,
} from "../lib/firebase";
import {
  getMyProfile,
  isRs256Jwt,
  login as apiLogin,
  logout as apiLogout,
  switchRole as apiSwitchRole,
  type UserRecord,
} from "../lib/api";

export type ErpProfile = UserRecord;

interface AuthContextType {
  firebaseUser: FirebaseUser | null;
  erpUser: ErpProfile | null;
  role: string;
  token: string | null;
  loading: boolean;
  error: string | null;
  isFirebaseReady: boolean;
  login: (email: string, pass: string) => Promise<ErpProfile>;
  loginWithGoogle: () => Promise<ErpProfile | null>;
  loginLocal: (username: string, pass: string) => Promise<ErpProfile>;
  register: (email: string, pass: string) => Promise<ErpProfile>;
  switchDemoRole: (targetRole: string) => Promise<ErpProfile>;
  logout: () => Promise<void>;
  sendReset: (email: string) => Promise<void>;
  clearError: () => void;
  refreshProfile: () => Promise<ErpProfile | null>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [firebaseUser, setFirebaseUser] = useState<FirebaseUser | null>(null);
  const [erpUser, setErpUser] = useState<ErpProfile | null>(null);
  const [token, setToken] = useState<string | null>(() => localStorage.getItem("ff_token"));
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchProfileWithToken = useCallback(async (authToken: string): Promise<ErpProfile> => {
    localStorage.setItem("ff_token", authToken);
    setToken(authToken);
    const profile = await getMyProfile();
    setErpUser(profile);
    return profile;
  }, []);

  useEffect(() => {
    let active = true;

    async function verifyStoredSession() {
      const existingToken = localStorage.getItem("ff_token");
      if (!existingToken) {
        if (active) setLoading(false);
        return;
      }
      try {
        const profile = await getMyProfile();
        if (active) {
          setErpUser(profile);
          setToken(existingToken);
        }
      } catch {
        localStorage.removeItem("ff_token");
        if (active) {
          setToken(null);
          setErpUser(null);
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    if (!isFirebaseConfigured) {
      verifyStoredSession();
      return () => {
        active = false;
      };
    }

    consumeGoogleRedirect().catch(() => null);

    const unsubscribe = onAuthChange(async (user) => {
      if (!active) return;
      setFirebaseUser(user);
      if (user) {
        try {
          const idToken = await user.getIdToken();
          await fetchProfileWithToken(idToken);
        } catch (err: unknown) {
          setError((err as Error).message);
          setErpUser(null);
          localStorage.removeItem("ff_token");
          setToken(null);
        } finally {
          if (active) setLoading(false);
        }
      } else {
        // Keep local HS256 evaluator session if valid; clear stale Firebase RS256 token
        const existingToken = localStorage.getItem("ff_token");
        if (existingToken && !isRs256Jwt(existingToken)) {
          await verifyStoredSession();
        } else {
          localStorage.removeItem("ff_token");
          setToken(null);
          setErpUser(null);
          if (active) setLoading(false);
        }
      }
    });

    return () => {
      active = false;
      unsubscribe();
    };
  }, [fetchProfileWithToken]);

  useEffect(() => {
    const handleAuthExpired = () => {
      localStorage.removeItem("ff_token");
      setToken(null);
      setErpUser(null);
      setFirebaseUser(null);
    };
    window.addEventListener("ff_auth_expired", handleAuthExpired);
    return () => window.removeEventListener("ff_auth_expired", handleAuthExpired);
  }, []);

  async function login(email: string, pass: string): Promise<ErpProfile> {
    setError(null);
    setLoading(true);
    try {
      const { user, token: idToken } = await signIn(email, pass);
      setFirebaseUser(user);
      return await fetchProfileWithToken(idToken);
    } catch (err: unknown) {
      setError((err as Error).message || "Login failed");
      throw err;
    } finally {
      setLoading(false);
    }
  }

  async function loginWithGoogle(): Promise<ErpProfile | null> {
    setError(null);
    setLoading(true);
    try {
      const res = await signInWithGoogle();
      if (!res) return null;
      setFirebaseUser(res.user);
      return await fetchProfileWithToken(res.token);
    } catch (err: unknown) {
      setError((err as Error).message || "Google sign-in failed");
      throw err;
    } finally {
      setLoading(false);
    }
  }

  async function loginLocal(username: string, pass: string): Promise<ErpProfile> {
    setError(null);
    setLoading(true);
    try {
      const res = await apiLogin(username, pass);
      return await fetchProfileWithToken(res.access_token);
    } catch (err: unknown) {
      setError((err as Error).message || "Login failed");
      throw err;
    } finally {
      setLoading(false);
    }
  }

  async function register(email: string, pass: string): Promise<ErpProfile> {
    setError(null);
    setLoading(true);
    try {
      const { user, token: idToken } = await signUp(email, pass);
      setFirebaseUser(user);
      return await fetchProfileWithToken(idToken);
    } catch (err: unknown) {
      setError((err as Error).message || "Registration failed");
      throw err;
    } finally {
      setLoading(false);
    }
  }

  async function switchDemoRole(targetRole: string): Promise<ErpProfile> {
    const res = await apiSwitchRole(targetRole);
    return await fetchProfileWithToken(res.access_token);
  }

  async function logout(): Promise<void> {
    setLoading(true);
    try {
      await apiLogout();
      if (isFirebaseConfigured && firebaseUser) {
        await firebaseSignOut();
      }
    } catch {
      /* ignore */
    } finally {
      localStorage.removeItem("ff_token");
      setToken(null);
      setErpUser(null);
      setFirebaseUser(null);
      setLoading(false);
    }
  }

  async function sendReset(email: string): Promise<void> {
    setError(null);
    await resetPassword(email);
  }

  return (
    <AuthContext.Provider
      value={{
        firebaseUser,
        erpUser,
        role: erpUser?.role ?? "",
        token,
        loading,
        error,
        isFirebaseReady: isFirebaseConfigured,
        login,
        loginWithGoogle,
        loginLocal,
        register,
        switchDemoRole,
        logout,
        sendReset,
        clearError: () => setError(null),
        refreshProfile: async () => {
          const currentToken = token || localStorage.getItem("ff_token");
          if (!currentToken) return null;
          return fetchProfileWithToken(currentToken);
        },
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
