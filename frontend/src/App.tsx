import React, { useEffect, useState } from "react";
import EvaluatorShell, { useShell } from "./components/EvaluatorShell";
import { ErrorBoundary } from "./components/ErrorBoundary";
import SalesmanView from "./views/SalesmanView";
import ProductionView from "./views/ProductionView";
import { AdminView, AdminManagementView, AuditorView, OwnerView } from "./views/AdminAuditorOwnerViews";
import { login, getMyProfile } from "./lib/api";
import { signIn, signUp, resetPassword, isFirebaseConfigured } from "./lib/firebase";

function AppBody() {
  const { lang, mobilePreview, isOffline, role } = useShell();
  const [adminTab, setAdminTab] = useState<"operations" | "admin">("operations");

  switch (role.toUpperCase()) {
    case "SALESMAN":
      return <SalesmanView lang={lang} mobilePreview={mobilePreview} isOffline={isOffline} />;
    case "ADMIN":
      return (
        <div className="space-y-0">
          <div className="flex gap-1 mb-6 border-b border-slate-200">
            <button
              onClick={() => setAdminTab("operations")}
              className={`px-4 py-2.5 text-xs font-semibold transition rounded-t-lg ${adminTab === "operations" ? "bg-white border border-b-white border-slate-200 text-indigo-700 -mb-px" : "text-slate-500 hover:text-slate-700"}`}
            >
              Operations &amp; Invoicing
            </button>
            <button
              onClick={() => setAdminTab("admin")}
              className={`px-4 py-2.5 text-xs font-semibold transition rounded-t-lg ${adminTab === "admin" ? "bg-white border border-b-white border-slate-200 text-indigo-700 -mb-px" : "text-slate-500 hover:text-slate-700"}`}
            >
              Administration
            </button>
          </div>
          {adminTab === "operations" ? <AdminView lang={lang} /> : <AdminManagementView lang={lang} />}
        </div>
      );
    case "PRODUCTION":
      return <ProductionView lang={lang} />;
    case "AUDITOR":
      return <AuditorView lang={lang} />;
    case "OWNER":
      return <OwnerView lang={lang} />;
    default:
      return <div className="p-8 text-center text-slate-500">Your account has no assigned workspace.</div>;
  }
}

function LoginScreen({ onAuth }: { onAuth: (role: string) => void }) {
  const [isSignUp, setIsSignUp] = useState(false);
  const [showForgot, setShowForgot] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [resetEmail, setResetEmail] = useState("");
  const [resetMsg, setResetMsg] = useState("");
  const [resetLoading, setResetLoading] = useState(false);
  const [msg, setMsg] = useState("");
  const [loading, setLoading] = useState(false);

  const DEMO_PRESETS = [
    { label: "Admin", username: "admin", role: "ADMIN", color: "bg-purple-50 text-purple-700 border-purple-200" },
    { label: "Salesman", username: "salesman", role: "SALESMAN", color: "bg-emerald-50 text-emerald-700 border-emerald-200" },
    { label: "Production", username: "production", role: "PRODUCTION", color: "bg-amber-50 text-amber-700 border-amber-200" },
    { label: "Auditor", username: "auditor", role: "AUDITOR", color: "bg-blue-50 text-blue-700 border-blue-200" },
    { label: "Owner", username: "owner", role: "OWNER", color: "bg-indigo-50 text-indigo-700 border-indigo-200" },
  ];

  async function handleQuickLogin(user: string) {
    setEmail(user);
    setPassword("FactoryFlow@123");
    setMsg("");
    setLoading(true);
    try {
      const res = await login(user, "FactoryFlow@123");
      localStorage.setItem("ff_token", res.access_token);
      onAuth(res.role);
    } catch (error: unknown) {
      setMsg((error as Error).message);
    } finally {
      setLoading(false);
    }
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setMsg("");
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !password) {
      setMsg("Please enter both email/username and password.");
      return;
    }

    setLoading(true);
    try {
      if (isFirebaseConfigured) {
        let token = "";
        if (isSignUp) {
          const res = await signUp(trimmedEmail, password);
          token = res.token;
        } else {
          const res = await signIn(trimmedEmail, password);
          token = res.token;
        }
        localStorage.setItem("ff_token", token);
        const profile = await getMyProfile();
        onAuth(profile.role);
      } else {
        const res = await login(trimmedEmail, password);
        localStorage.setItem("ff_token", res.access_token);
        onAuth(res.role);
      }
    } catch (error: unknown) {
      const errMsg = (error as Error).message || "Authentication failed";
      if (errMsg.includes("auth/invalid-credential") || errMsg.includes("auth/user-not-found") || errMsg.includes("auth/wrong-password")) {
        setMsg("Invalid email or password. Please check your credentials.");
      } else if (errMsg.includes("auth/email-already-in-use")) {
        setMsg("This email is already registered. Please sign in instead.");
      } else if (errMsg.includes("auth/weak-password")) {
        setMsg("Password should be at least 6 characters.");
      } else {
        setMsg(errMsg);
      }
    } finally {
      setLoading(false);
    }
  }

  async function handlePasswordReset(e: React.FormEvent) {
    e.preventDefault();
    if (!resetEmail.trim()) {
      setResetMsg("Please enter your registered email address.");
      return;
    }
    setResetLoading(true);
    setResetMsg("");
    try {
      if (isFirebaseConfigured) {
        await resetPassword(resetEmail.trim());
        setResetMsg("Password reset link sent! Check your inbox.");
      } else {
        setResetMsg("Firebase project keys are not configured yet.");
      }
    } catch (err: unknown) {
      setResetMsg((err as Error).message || "Failed to send reset email.");
    } finally {
      setResetLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-100 flex items-center justify-center px-4 py-10">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-7 shadow-xl shadow-slate-200/60">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-600 text-sm font-bold text-white shadow-md shadow-indigo-100">FF</div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">FactoryFlow ERP</h1>
            <p className="text-xs text-slate-500">Snack Manufacturing Enterprise System</p>
          </div>
        </div>

        {/* Auth mode status indicator */}
        <div className="mb-4 flex items-center justify-between text-[11px] px-3 py-1.5 rounded-lg bg-slate-50 border border-slate-200 text-slate-600">
          <div className="flex items-center gap-1.5">
            <span className={`h-2 w-2 rounded-full ${isFirebaseConfigured ? "bg-emerald-500" : "bg-amber-500"}`} />
            <span>Auth: {isFirebaseConfigured ? "Firebase Authentication" : "Local Evaluation Mode"}</span>
          </div>
          {isFirebaseConfigured && <span className="font-semibold text-emerald-700">Active</span>}
        </div>

        {/* 1-Click Evaluator Quick Login */}
        <div className="mb-5 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
          <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-2 flex items-center justify-between">
            <span>Evaluator 1-Click Login</span>
            <span className="text-[10px] text-slate-400 font-mono">FactoryFlow@123</span>
          </div>
          <div className="grid grid-cols-3 gap-1.5">
            {DEMO_PRESETS.map(p => (
              <button
                key={p.role}
                type="button"
                onClick={() => handleQuickLogin(p.username)}
                disabled={loading}
                className={`px-2 py-1.5 rounded-lg border text-xs font-semibold text-center transition hover:scale-105 active:scale-95 disabled:opacity-50 ${p.color}`}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="mb-1.5 block text-xs font-semibold text-slate-700">Email or Username</label>
            <input
              type="text"
              autoComplete="username"
              value={email}
              onChange={event => setEmail(event.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-600 focus:ring-2 focus:ring-indigo-100 transition"
              placeholder="operator@factoryflow.in"
              required
            />
          </div>

          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="block text-xs font-semibold text-slate-700">Password</label>
              <button
                type="button"
                onClick={() => setShowForgot(v => !v)}
                className="text-[11px] font-medium text-indigo-600 hover:text-indigo-800"
              >
                Forgot password?
              </button>
            </div>
            <div className="relative">
              <input
                type={showPassword ? "text" : "password"}
                autoComplete={isSignUp ? "new-password" : "current-password"}
                value={password}
                onChange={event => setPassword(event.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 pr-10 text-sm outline-none focus:border-indigo-600 focus:ring-2 focus:ring-indigo-100 transition"
                placeholder="Enter password"
                required
              />
              <button
                type="button"
                aria-label="Toggle password visibility"
                onClick={() => setShowPassword(v => !v)}
                className="absolute inset-y-0 right-0 flex items-center px-3 text-slate-400 hover:text-slate-600"
              >
                {showPassword ? "🙈" : "👁️"}
              </button>
            </div>
          </div>

          {msg && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-700">
              {msg}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:opacity-50 shadow-md shadow-indigo-100"
          >
            {loading ? "Authenticating..." : isSignUp ? "Create Account with Firebase" : "Sign in"}
          </button>

          <div className="text-center pt-2">
            <button
              type="button"
              onClick={() => {
                setIsSignUp(v => !v);
                setMsg("");
              }}
              className="text-xs text-slate-500 hover:text-indigo-600 transition"
            >
              {isSignUp ? "Already have an account? Sign In" : "Need an account? Register with Firebase"}
            </button>
          </div>
        </form>

        {showForgot && (
          <div className="mt-5 pt-4 border-t border-slate-200">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700 mb-1.5">Reset Password</h3>
            <p className="text-[11px] text-slate-500 mb-3">Enter your registered email to receive a password reset link.</p>
            <form onSubmit={handlePasswordReset} className="space-y-2.5">
              <input
                type="email"
                value={resetEmail}
                onChange={e => setResetEmail(e.target.value)}
                placeholder="name@factoryflow.in"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs outline-none focus:border-indigo-600"
                required
              />
              {resetMsg && (
                <div className={`p-2 rounded text-xs ${resetMsg.includes("sent") ? "bg-emerald-50 text-emerald-700 border border-emerald-200" : "bg-rose-50 text-rose-700 border border-rose-200"}`}>
                  {resetMsg}
                </div>
              )}
              <div className="flex gap-2">
                <button
                  type="submit"
                  disabled={resetLoading}
                  className="bg-slate-900 text-white rounded-lg px-3 py-1.5 text-xs font-semibold hover:bg-slate-800 disabled:opacity-50"
                >
                  {resetLoading ? "Sending..." : "Send Reset Email"}
                </button>
                <button
                  type="button"
                  onClick={() => setShowForgot(false)}
                  className="text-slate-500 text-xs px-2 py-1.5 hover:text-slate-700"
                >
                  Cancel
                </button>
              </div>
            </form>
          </div>
        )}
      </div>
    </div>
  );
}

export default function App() {
  const [authed, setAuthed] = useState(() => !!localStorage.getItem("ff_token"));
  const [initRole, setInitRole] = useState(() => {
    try {
      const token = localStorage.getItem("ff_token");
      if (token) {
        const payload = JSON.parse(atob(token.split(".")[1])) as { role?: string };
        return payload.role ?? "OWNER";
      }
    } catch {
      localStorage.removeItem("ff_token");
    }
    return "OWNER";
  });

  useEffect(() => {
    const handleAuthExpired = () => {
      setAuthed(false);
    };
    window.addEventListener("ff_auth_expired", handleAuthExpired);
    return () => window.removeEventListener("ff_auth_expired", handleAuthExpired);
  }, []);

  if (!authed) return <LoginScreen onAuth={role => { setInitRole(role); setAuthed(true); }} />;

  return (
    <EvaluatorShell
      key={initRole}
      initialRole={initRole}
      onRoleChange={role => setInitRole(role)}
      onSignOut={() => { localStorage.removeItem("ff_token"); setAuthed(false); }}
    >
      <ErrorBoundary>
        <AppBody />
      </ErrorBoundary>
    </EvaluatorShell>
  );
}
