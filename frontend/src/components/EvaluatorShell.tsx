import React, { createContext, useContext, useEffect, useState } from "react";
import { switchRole, type Lang } from "../lib/api";

interface ShellCtx {
  lang: Lang;
  mobilePreview: boolean;
  isOffline: boolean;
  role: string;
}

const Ctx = createContext<ShellCtx>({
  lang: "en",
  mobilePreview: false,
  isOffline: false,
  role: "OWNER",
});

export const useShell = () => useContext(Ctx);

const NAV_ITEMS = [
  { role: "SALESMAN", label: "Sales & Orders", tamilLabel: "விற்பனை" },
  { role: "ADMIN", label: "Operations & Invoicing", tamilLabel: "செயல்பாடுகள்" },
  { role: "PRODUCTION", label: "Production & Stock", tamilLabel: "உற்பத்தி" },
  { role: "AUDITOR", label: "Audit & Reports", tamilLabel: "தணிக்கை" },
  { role: "OWNER", label: "Executive Dashboard", tamilLabel: "மேலாண்மை" },
] as const;

export default function EvaluatorShell({
  children,
  initialRole = "OWNER",
  onRoleChange,
  onSignOut,
}: {
  children: React.ReactNode;
  initialRole?: string;
  onRoleChange?: (newRole: string) => void;
  onSignOut?: () => void;
}) {
  const [lang, setLang] = useState<Lang>("en");
  const [mobilePreview, setMobilePreview] = useState(false);
  const [isOffline, setIsOffline] = useState(false);
  const [mobileMenu, setMobileMenu] = useState(false);
  const [switching, setSwitching] = useState(false);
  const role = (initialRole || "OWNER").toUpperCase();
  const activeLabel = NAV_ITEMS.find(item => item.role === role)?.label ?? role;

  async function handleSwitchRole(targetRole: string) {
    if (targetRole === role || switching) return;
    setSwitching(true);
    try {
      const res = await switchRole(targetRole);
      localStorage.setItem("ff_token", res.access_token);
      onRoleChange?.(targetRole);
    } catch {
      // Fallback: notify parent directly
      onRoleChange?.(targetRole);
    } finally {
      setSwitching(false);
    }
  }

  useEffect(() => {
    const update = () => setIsOffline(!navigator.onLine);
    update();
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);

  return (
    <Ctx.Provider value={{ lang, mobilePreview, isOffline, role }}>
      <div className="min-h-screen bg-slate-50 text-slate-900 lg:flex">
        {mobileMenu && (
          <button
            aria-label="Close menu"
            className="fixed inset-0 z-30 bg-slate-950/30 lg:hidden"
            onClick={() => setMobileMenu(false)}
          />
        )}

        <aside className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-slate-200 bg-white transition-transform lg:static lg:translate-x-0 ${mobileMenu ? "translate-x-0" : "-translate-x-full"}`}>
          <div className="flex h-16 items-center gap-3 border-b border-slate-100 px-5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-xs font-bold text-white">FF</div>
            <div>
              <div className="text-sm font-bold">FactoryFlow ERP</div>
              <div className="text-[10px] text-slate-500">Snack manufacturing system</div>
            </div>
          </div>

          <nav className="flex-1 space-y-1 px-3 py-5">
            <div className="px-3 pb-2 text-[10px] font-bold uppercase tracking-wider text-slate-400">Workspace</div>
            {NAV_ITEMS.map(item => {
              const active = role === item.role;
              return (
                <button
                  key={item.role}
                  onClick={() => handleSwitchRole(item.role)}
                  disabled={switching}
                  className={`w-full flex items-center rounded-lg px-3 py-2.5 text-xs font-semibold text-left transition ${
                    active
                      ? "bg-indigo-50 text-indigo-700 shadow-xs"
                      : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                  }`}
                >
                  <span className="flex-1">{lang === "ta" ? item.tamilLabel : item.label}</span>
                  {active ? (
                    <span className="h-1.5 w-1.5 rounded-full bg-indigo-600" />
                  ) : (
                    <span className="text-[10px] text-slate-400 opacity-0 group-hover:opacity-100">Switch</span>
                  )}
                </button>
              );
            })}
          </nav>

          <div className="space-y-3 border-t border-slate-100 p-3">
            <div className="rounded-xl border border-slate-100 bg-slate-50 p-3">
              <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Signed in as</div>
              <div className="mt-1 flex items-center justify-between gap-2">
                <span className="truncate text-xs font-semibold">{role.toLowerCase()}@factoryflow.in</span>
                <span className="rounded bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-700">{role}</span>
              </div>
            </div>
            <div className="flex rounded-lg bg-slate-100 p-0.5 text-xs">
              <button onClick={() => setLang("en")} className={`flex-1 rounded-md py-1.5 ${lang === "en" ? "bg-white font-semibold shadow-sm" : "text-slate-500"}`}>English</button>
              <button onClick={() => setLang("ta")} className={`flex-1 rounded-md py-1.5 ${lang === "ta" ? "bg-white font-semibold shadow-sm" : "text-slate-500"}`}>தமிழ்</button>
            </div>
            {onSignOut && (
              <button onClick={onSignOut} className="w-full rounded-lg py-2 text-xs font-medium text-slate-500 hover:bg-rose-50 hover:text-rose-600">
                Sign out
              </button>
            )}
          </div>
        </aside>

        <div className="min-w-0 flex-1">
          <header className="sticky top-0 z-20 flex h-16 items-center justify-between border-b border-slate-200 bg-white px-4 lg:px-6">
            <div className="flex items-center gap-3">
              <button aria-label="Open menu" onClick={() => setMobileMenu(true)} className="rounded-lg border border-slate-200 p-2 lg:hidden">
                <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor"><path strokeWidth="2" d="M4 6h16M4 12h16M4 18h16" /></svg>
              </button>
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Workspace</div>
                <h1 className="text-sm font-semibold text-slate-900">{lang === "ta" ? (NAV_ITEMS.find(item => item.role === role)?.tamilLabel ?? role) : activeLabel}</h1>
              </div>
            </div>
            {role === "SALESMAN" && (
              <button
                onClick={() => setMobilePreview(value => !value)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${mobilePreview ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 bg-white text-slate-600"}`}
              >
                Mobile view
              </button>
            )}
          </header>

          {isOffline && (
            <div className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-800">
              You are offline. Orders will be kept on this device and synced when the connection returns.
            </div>
          )}

          <main className="mx-auto max-w-7xl p-4 sm:p-6 lg:p-8">
            {mobilePreview ? (
              <div className="mx-auto max-w-[375px] rounded-3xl border-4 border-slate-800 bg-white shadow-xl">
                <div className="h-5 rounded-t-[19px] bg-slate-800" />
                <div className="max-h-[calc(100vh-7rem)] overflow-y-auto bg-slate-50 p-3">{children}</div>
              </div>
            ) : children}
          </main>
        </div>
      </div>
    </Ctx.Provider>
  );
}
