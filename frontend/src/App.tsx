import React, { useState } from "react";
import { Factory } from "lucide-react";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Layout } from "./components/Layout";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { ErpShellProvider, useErpShell } from "./context/ErpShellContext";
import type { Lang } from "./lib/api";
import { tr } from "./lib/i18n";
import AdminView from "./views/AdminView";
import AuditorView from "./views/AuditorView";
import OwnerView from "./views/OwnerView";
import ProductionView from "./views/ProductionView";
import SalesmanView from "./views/SalesmanView";

const DEMO_ENABLED = (import.meta.env.VITE_ENABLE_DEMO as string) !== "false";

function AppBody({ onSwitchRole }: { onSwitchRole: (role: string) => Promise<void> }) {
  const { lang, mobilePreview, isOffline, role } = useErpShell();

  switch (role.toUpperCase()) {
    case "SALESMAN":
      return <SalesmanView lang={lang} mobilePreview={mobilePreview} isOffline={isOffline} />;
    case "ADMIN":
      return <AdminView lang={lang} />;
    case "PRODUCTION":
      return <ProductionView lang={lang} />;
    case "AUDITOR":
      return <AuditorView lang={lang} />;
    case "OWNER":
      return <OwnerView lang={lang} canSwitchRoles={DEMO_ENABLED} onSwitchRole={onSwitchRole} />;
    default:
      return <div className="p-8 text-center text-[#57534E]">Your account has no assigned workspace.</div>;
  }
}

const DEMO_PRESETS = [
  { label: "Owner", username: "owner" },
  { label: "Production", username: "production" },
  { label: "Salesman", username: "salesman" },
  { label: "Admin", username: "admin" },
  { label: "Auditor", username: "auditor" },
] as const;

function LoginScreen() {
  const { login, loginWithGoogle, loginLocal, register, sendReset, isFirebaseReady, error: authError } = useAuth();
  const [lang, setLang] = useState<Lang>(() => (localStorage.getItem("ff_lang") === "ta" ? "ta" : "en"));
  const toggleLang = (next: Lang) => {
    localStorage.setItem("ff_lang", next);
    setLang(next);
  };
  const [isSignUp, setIsSignUp] = useState(false);
  const [showForgot, setShowForgot] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [resetEmail, setResetEmail] = useState("");
  const [resetMsg, setResetMsg] = useState("");
  const [resetLoading, setResetLoading] = useState(false);
  const [msg, setMsg] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleQuickLogin(user: string) {
    setMsg("");
    setSubmitting(true);
    try {
      await loginLocal(user, "FactoryFlow@123");
    } catch (error: unknown) {
      setMsg((error as Error).message || "Login failed.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleGoogleLogin() {
    setMsg("");
    setSubmitting(true);
    try {
      await loginWithGoogle();
    } catch (error: unknown) {
      const errMsg = (error as Error).message || "Google sign-in failed.";
      if (!errMsg.includes("auth/popup-closed-by-user")) {
        setMsg(errMsg);
      }
    } finally {
      setSubmitting(false);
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

    setSubmitting(true);
    try {
      if (isFirebaseReady && trimmedEmail.includes("@")) {
        if (isSignUp) {
          await register(trimmedEmail, password);
        } else {
          try {
            await login(trimmedEmail, password);
          } catch (fbErr: unknown) {
            const fbMsg = (fbErr as Error).message || "";
            if (
              fbMsg.includes("auth/invalid-credential") ||
              fbMsg.includes("auth/user-not-found") ||
              fbMsg.includes("auth/wrong-password")
            ) {
              await loginLocal(trimmedEmail, password);
            } else {
              throw fbErr;
            }
          }
        }
      } else {
        await loginLocal(trimmedEmail, password);
      }
    } catch (error: unknown) {
      const errMsg = (error as Error).message || "Authentication failed";
      if (
        errMsg.includes("auth/invalid-credential") ||
        errMsg.includes("auth/user-not-found") ||
        errMsg.includes("auth/wrong-password")
      ) {
        setMsg("Invalid email or password. Please check your credentials.");
      } else if (errMsg.includes("auth/email-already-in-use")) {
        setMsg("This email is already registered. Please sign in instead.");
      } else if (errMsg.includes("auth/weak-password")) {
        setMsg("Password must be at least 6 characters.");
      } else {
        setMsg(errMsg);
      }
    } finally {
      setSubmitting(false);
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
      if (isFirebaseReady) {
        await sendReset(resetEmail.trim());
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
    <div className="flex min-h-screen items-center justify-center bg-[#FAF9F6] px-4 py-10 text-[#1C1917]">
      <div className="grid w-full max-w-4xl overflow-hidden rounded-2xl border border-[#E7E5E4] bg-white shadow-lg lg:grid-cols-12">

        {/* Left Brand Panel */}
        <div className="flex flex-col justify-between border-b border-[#E7E5E4] bg-[#1C1917] px-8 py-10 text-white lg:col-span-5 lg:border-b-0 lg:border-r">
          <div>
            <div className="flex items-center gap-3">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-[#D97706] text-white">
                <Factory className="h-6 w-6" />
              </div>
              <div>
                <div className="font-display text-2xl font-bold tracking-tight">FactoryFlow</div>
                <div className="text-sm text-stone-400">Tamil Nadu</div>
              </div>
            </div>

            <h1 className="font-display mt-10 text-3xl font-bold leading-tight tracking-tight">
              {tr("Manufacturing ERP", lang)}
            </h1>
            <p className="mt-4 text-base leading-relaxed text-stone-300">
              {tr("Stock · Production · Sales · Audit", lang)}
            </p>

            <div className="mt-8 space-y-3 text-sm text-stone-400">
              <div className="flex items-center gap-2">
                <span className="h-1.5 w-1.5 rounded-full bg-[#D97706]" />
                {tr("Live inventory & FIFO costing", lang)}
              </div>
              <div className="flex items-center gap-2">
                <span className="h-1.5 w-1.5 rounded-full bg-[#D97706]" />
                {tr("GST invoicing & dispatch", lang)}
              </div>
              <div className="flex items-center gap-2">
                <span className="h-1.5 w-1.5 rounded-full bg-[#D97706]" />
                {tr("Audit vault & reports", lang)}
              </div>
            </div>
          </div>

          <div className="mt-10 border-t border-stone-800 pt-5">
            <div className="text-xs text-stone-500">FactoryFlow · Tamil Nadu Unit</div>
          </div>
        </div>

        {/* Right Sign-In Form */}
        <div className="flex flex-col justify-center px-8 py-10 lg:col-span-7">

          {/* Header row */}
          <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="font-display text-2xl font-bold text-[#1C1917]">
                {isSignUp ? tr("Create Account", lang) : tr("Sign In", lang)}
              </h2>
              <p className="mt-1 text-sm text-[#78716C]">
                {tr("Enter your credentials to continue", lang)}
              </p>
            </div>
            {/* Language toggle */}
            <div className="inline-flex rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] p-0.5 text-sm">
              <button
                type="button"
                onClick={() => toggleLang("en")}
                className={`rounded px-3 py-1 font-semibold transition-colors ${lang === "en" ? "bg-[#1C1917] text-white" : "text-[#57534E] hover:text-[#1C1917]"}`}
              >
                EN
              </button>
              <button
                type="button"
                onClick={() => toggleLang("ta")}
                className={`rounded px-3 py-1 font-semibold transition-colors ${lang === "ta" ? "bg-[#1C1917] text-white" : "text-[#57534E] hover:text-[#1C1917]"}`}
              >
                தமிழ்
              </button>
            </div>
          </div>

          {/* Quick role access */}
          {DEMO_ENABLED && (
            <div className="mb-6 rounded-xl border border-[#E7E5E4] bg-[#FAF9F6] p-4">
              <div className="mb-3 flex items-center justify-between">
                <span className="text-sm font-semibold text-[#1C1917]">
                  {tr("Quick Login", lang)}
                </span>
                <span className="rounded bg-stone-200 px-2 py-0.5 font-mono text-xs text-[#57534E]">FactoryFlow@123</span>
              </div>
              <div className="flex flex-wrap gap-2">
                {DEMO_PRESETS.map((p) => (
                  <button
                    key={p.username}
                    type="button"
                    onClick={() => handleQuickLogin(p.username)}
                    disabled={submitting}
                    className="rounded-lg border border-[#E7E5E4] bg-white px-4 py-2 text-sm font-semibold text-[#1C1917] transition-colors hover:border-[#D97706] hover:bg-[#FEF3C7]/60 hover:text-[#92400E] disabled:opacity-50"
                  >
                    {tr(p.label, lang)}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Login form */}
          <form onSubmit={handleSubmit} className="space-y-5">
            <div>
              <label htmlFor="ff-login-email" className="mb-2 block text-sm font-semibold text-[#57534E]">
                {tr("Username or Email", lang)}
              </label>
              <input
                id="ff-login-email"
                type="text"
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="owner / production / salesman"
                className="w-full rounded-xl border border-[#E7E5E4] bg-white px-4 py-3 text-base text-[#1C1917] focus:border-transparent focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                required
              />
            </div>

            <div>
              <div className="mb-2 flex items-center justify-between">
                <label htmlFor="ff-login-password" className="text-sm font-semibold text-[#57534E]">
                  {tr("Password", lang)}
                </label>
                {!isSignUp && (
                  <button
                    type="button"
                    onClick={() => setShowForgot((v) => !v)}
                    className="text-sm font-semibold text-[#D97706] hover:text-[#B45309]"
                  >
                    {tr("Forgot password?", lang)}
                  </button>
                )}
              </div>
              <div className="relative">
                <input
                  id="ff-login-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete={isSignUp ? "new-password" : "current-password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full rounded-xl border border-[#E7E5E4] bg-white px-4 py-3 pr-16 text-base text-[#1C1917] focus:border-transparent focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  className="absolute inset-y-0 right-0 px-4 text-sm font-semibold text-[#78716C] hover:text-[#1C1917]"
                >
                  {showPassword ? tr("Hide", lang) : tr("Show", lang)}
                </button>
              </div>
            </div>

            {(msg || authError) && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm font-medium text-[#DC2626]">
                {msg || authError}
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-xl bg-[#D97706] px-4 py-3 text-base font-bold text-white transition-colors hover:bg-[#B45309] disabled:opacity-50"
            >
              {submitting ? tr("Signing in...", lang) : isSignUp ? tr("Create Account", lang) : tr("Sign In", lang)}
            </button>

            {isFirebaseReady && (
              <>
                <button
                  type="button"
                  onClick={handleGoogleLogin}
                  disabled={submitting}
                  className="flex w-full items-center justify-center gap-3 rounded-xl border border-[#E7E5E4] bg-white px-4 py-3 text-base font-semibold text-[#1C1917] transition-colors hover:bg-stone-50 disabled:opacity-50"
                >
                  <svg className="h-5 w-5" viewBox="0 0 24 24" aria-hidden="true">
                    <path fill="#4285F4" d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17Z" />
                    <path fill="#34A853" d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24Z" />
                    <path fill="#FBBC05" d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14Z" />
                    <path fill="#EA4335" d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96Z" />
                  </svg>
                  {tr("Continue with Google", lang)}
                </button>
                <div className="text-center">
                  <button
                    type="button"
                    onClick={() => { setIsSignUp((v) => !v); setMsg(""); }}
                    className="text-sm font-medium text-[#57534E] hover:text-[#D97706]"
                  >
                    {isSignUp ? tr("Already have an account? Sign In", lang) : tr("New operator? Register", lang)}
                  </button>
                </div>
              </>
            )}
          </form>

          {showForgot && (
            <form onSubmit={handlePasswordReset} className="mt-5 space-y-3 rounded-xl border border-[#E7E5E4] bg-[#FAF9F6] p-5">
              <div className="flex items-center justify-between text-sm font-bold text-[#1C1917]">
                <span>{tr("Reset Password", lang)}</span>
                <button type="button" onClick={() => setShowForgot(false)} className="text-[#78716C] hover:text-[#1C1917]">
                  {tr("Close", lang)}
                </button>
              </div>
              <input
                type="email"
                value={resetEmail}
                onChange={(e) => setResetEmail(e.target.value)}
                placeholder="name@factoryflow.in"
                className="w-full rounded-xl border border-[#E7E5E4] bg-white px-4 py-3 text-sm focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                required
              />
              {resetMsg && <div className="text-sm font-medium text-[#57534E]">{resetMsg}</div>}
              <button
                type="submit"
                disabled={resetLoading}
                className="rounded-xl bg-[#1C1917] px-4 py-2.5 text-sm font-bold text-white hover:bg-stone-800 disabled:opacity-50"
              >
                {resetLoading ? tr("Sending...", lang) : tr("Send Reset Link", lang)}
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}

function AuthenticatedApp() {
  const { erpUser, firebaseUser, loading, logout, switchDemoRole } = useAuth();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#FAF9F6]">
        <div className="rounded-xl border border-[#E7E5E4] bg-white px-6 py-4 text-sm font-semibold text-[#57534E]">
          Verifying FactoryFlow session...
        </div>
      </div>
    );
  }

  if (!erpUser) {
    return <LoginScreen />;
  }

  const handleSwitchRole = async (targetRole: string) => {
    await switchDemoRole(targetRole);
  };

  return (
    <ErrorBoundary fallbackTitle="FactoryFlow Error">
      <ErpShellProvider onSwitchRole={handleSwitchRole}>
        <Layout
          userEmail={erpUser.email}
          userName={erpUser.full_name}
          isFirebaseVerified={Boolean(firebaseUser)}
          canSwitchRoles={DEMO_ENABLED}
          onRoleChange={handleSwitchRole}
          onSignOut={logout}
        >
          <ErrorBoundary key={erpUser.role}>
            <AppBody key={erpUser.role} onSwitchRole={handleSwitchRole} />
          </ErrorBoundary>
        </Layout>
      </ErpShellProvider>
    </ErrorBoundary>
  );
}

export default function App() {
  return (
    <ErrorBoundary fallbackTitle="Application Error">
      <AuthProvider>
        <AuthenticatedApp />
      </AuthProvider>
    </ErrorBoundary>
  );
}
