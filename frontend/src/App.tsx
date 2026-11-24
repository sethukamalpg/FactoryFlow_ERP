import React, { useState } from "react";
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
        <div className="mb-7 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-600 text-sm font-bold text-white">FF</div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">FactoryFlow ERP</h1>
            <p className="text-xs text-slate-500">Production and inventory workspace</p>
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
              className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-600 focus:ring-2 focus:ring-indigo-100"
              placeholder="operator@factoryflow.in"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-semibold text-slate-700">Password</label>
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={event => setPassword(event.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm outline-none focus:border-indigo-600 focus:ring-2 focus:ring-indigo-100"
              placeholder="Enter password"
            />
          </div>
          {msg && <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-700">{msg}</div>}
          <button
            type="submit"
            disabled={loading}
            className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:opacity-50"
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

  if (!authed) return <LoginScreen onAuth={role => { setInitRole(role); setAuthed(true); }} />;

  return (
    <EvaluatorShell initialRole={initRole} onSignOut={() => { localStorage.removeItem("ff_token"); setAuthed(false); }}>
      <AppBody />
    </EvaluatorShell>
  );
}
