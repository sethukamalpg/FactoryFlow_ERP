import React, { useEffect, useState } from "react";
import EvaluatorShell, { useShell } from "./components/EvaluatorShell";
import SalesmanView from "./views/SalesmanView";
import ProductionView from "./views/ProductionView";
import { AdminView, AdminManagementView, AuditorView, OwnerView } from "./views/AdminAuditorOwnerViews";
import { login } from "./lib/api";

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
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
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
    setUsername(user);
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
    if (!username.trim() || !password) {
      setMsg("Enter your username or email and password.");
      return;
    }

    setLoading(true);
    try {
      const res = await login(username.trim(), password);
      localStorage.setItem("ff_token", res.access_token);
      onAuth(res.role);
    } catch (error: unknown) {
      setMsg((error as Error).message);
    } finally {
      setLoading(false);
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
            <label className="mb-1.5 block text-xs font-semibold text-slate-700">Username or email</label>
            <input
              type="text"
              autoComplete="username"
              value={username}
              onChange={event => setUsername(event.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-600 focus:ring-2 focus:ring-indigo-100 transition"
              placeholder="admin, salesman, or email"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-semibold text-slate-700">Password</label>
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={event => setPassword(event.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-600 focus:ring-2 focus:ring-indigo-100 transition"
              placeholder="Enter password"
            />
          </div>
          {msg && <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-700">{msg}</div>}
          <button
            type="submit"
            disabled={loading}
            className="w-full rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:opacity-50 shadow-md shadow-indigo-100"
          >
            {loading ? "Signing in..." : "Sign in"}
          </button>
        </form>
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
      <AppBody />
    </EvaluatorShell>
  );
}
