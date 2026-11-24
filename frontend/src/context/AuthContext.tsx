// frontend/src/context/AuthContext.tsx
import React, { createContext, useContext, useEffect, useState } from "react";
import {
  signIn,
  signUp,
  signOut as firebaseSignOut,
  resetPassword,
  onAuthChange,
  isFirebaseConfigured,
  type FirebaseUser,
} from "../lib/firebase";

export interface ErpProfile {
  id: string;
  username: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
}

interface AuthContextType {
  firebaseUser: FirebaseUser | null;
  erpUser: ErpProfile | null;
  role: string;
  token: string | null;
  loading: boolean;
  error: string | null;
  isFirebaseReady: boolean;
  login: (email: string, pass: string) => Promise<ErpProfile>;
  register: (email: string, pass: string) => Promise<ErpProfile>;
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

  async function fetchErpProfile(authToken: string): Promise<ErpProfile> {
    const res = await fetch("/api/auth/me", {
      headers: {
        Authorization: `Bearer ${authToken}`,
        "Content-Type": "application/json",
      },
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "Failed to load ERP profile" }));
      throw new Error(err.detail || "Authentication verification failed");
    }
    const profile = (await res.json()) as ErpProfile;
    setErpUser(profile);
    return profile;
  }

  // Subscribe to Firebase Auth state
  useEffect(() => {
    if (!isFirebaseConfigured) {
      // In development without Firebase keys yet, preserve local session if present
      const existingToken = localStorage.getItem("ff_token");
      if (existingToken) {
        fetchErpProfile(existingToken)
          .catch(() => {
            localStorage.removeItem("ff_token");
            setToken(null);
            setErpUser(null);
          })
          .finally(() => setLoading(false));
      } else {
        setLoading(false);
      }
      return;
    }

    const unsubscribe = onAuthChange(async (user) => {
      setFirebaseUser(user);
      if (user) {
        try {
          const idToken = await user.getIdToken();
          localStorage.setItem("ff_token", idToken);
          setToken(idToken);
          await fetchErpProfile(idToken);
        } catch (err: unknown) {
          setError((err as Error).message);
          setErpUser(null);
        }
      } else {
        localStorage.removeItem("ff_token");
        setToken(null);
        setErpUser(null);
      }
      setLoading(false);
    });

    return () => unsubscribe();
  }, []);

  // Listen for global auth expiration events from api client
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
      setToken(idToken);
      localStorage.setItem("ff_token", idToken);
      const profile = await fetchErpProfile(idToken);
      return profile;
    } catch (err: unknown) {
      const msg = (err as Error).message || "Login failed";
      setError(msg);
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
      setToken(idToken);
      localStorage.setItem("ff_token", idToken);
      const profile = await fetchErpProfile(idToken);
      return profile;
    } catch (err: unknown) {
      const msg = (err as Error).message || "Registration failed";
      setError(msg);
      throw err;
    } finally {
      setLoading(false);
    }
  }

  async function logout(): Promise<void> {
    setLoading(true);
    try {
      if (isFirebaseConfigured) {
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
        role: erpUser?.role ?? "OWNER",
        token,
        loading,
        error,
        isFirebaseReady: isFirebaseConfigured,
        login,
        register,
        logout,
        sendReset,
        clearError: () => setError(null),
        refreshProfile: async () => {
          const currentToken = token || localStorage.getItem("ff_token");
          if (!currentToken) return null;
          return fetchErpProfile(currentToken);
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
