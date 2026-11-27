import React, { useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  BookOpen,
  Boxes,
  CheckCircle2,
  ClipboardCheck,
  CreditCard,
  Database,
  Factory,
  FileSpreadsheet,
  Flame,
  History,
  Info,
  Layers,
  Lock,
  LogOut,
  Menu,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  QrCode,
  Receipt,
  RotateCcw,
  ShieldCheck,
  ShoppingBag,
  Smartphone,
  TrendingUp,
  Truck,
  WifiOff,
  X,
} from "lucide-react";
import {
  type AdminTab,
  type AuditorTab,
  type OwnerTab,
  type ProductionTab,
  type SalesmanTab,
  useErpShell,
} from "../context/ErpShellContext";
import { tr } from "../lib/i18n";
import { GlobalSearchBar } from "./GlobalSearchBar";

interface NavItem {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  badge?: number;
}

const ROLE_ORDER = [
  { role: "OWNER", label: "Owner" },
  { role: "PRODUCTION", label: "Production" },
  { role: "SALESMAN", label: "Salesman" },
  { role: "ADMIN", label: "Admin" },
  { role: "AUDITOR", label: "Auditor" },
] as const;

export const Layout: React.FC<{
  children: React.ReactNode;
  userEmail?: string;
  userName?: string;
  isFirebaseVerified?: boolean;
  canSwitchRoles?: boolean;
  onRoleChange?: (role: string) => Promise<void>;
  onSignOut?: () => void;
}> = ({
  children,
  userEmail,
  userName,
  isFirebaseVerified = false,
  canSwitchRoles = true,
  onRoleChange,
  onSignOut,
}) => {
  const {
    role: activeRole,
    lang,
    setLang,
    mobilePreview,
    setMobilePreview,
    simOffline,
    setSimOffline,
    isOffline,
    outboxCount,
    ownerTab,
    setOwnerTab,
    productionTab,
    setProductionTab,
    salesmanTab,
    setSalesmanTab,
    adminTab,
    setAdminTab,
    auditorTab,
    setAuditorTab,
    orders,
    invoices,
    productionRuns,
    liveAlerts,
    toasts,
    dismissToast,
    resetDemoData,
  } = useErpShell();

  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [alertsDrawerOpen, setAlertsDrawerOpen] = useState(false);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);
  const [switching, setSwitching] = useState(false);

  const pendingOrdersCount = orders.filter(
    (o) => o.status === "SUBMITTED" || o.status === "SHORTAGE_WARNING"
  ).length;
  const openInvoicesCount = invoices.filter((i) => Number(i.balance_due) > 0 || !i.is_dispatched).length;

  async function handleRoleSwitch(targetRole: string) {
    if (!canSwitchRoles || targetRole === activeRole || switching || !onRoleChange) return;
    setSwitching(true);
    try {
      await onRoleChange(targetRole);
    } finally {
      setSwitching(false);
    }
  }

  const getNavItems = (): { items: NavItem[]; activeId: string; onSelect: (id: string) => void } => {
    switch (activeRole) {
      case "OWNER":
        return {
          activeId: ownerTab,
          onSelect: (id) => setOwnerTab(id as OwnerTab),
          items: [
            { id: "overview", label: tr("Executive Overview", lang), icon: BarChart3 },
            { id: "inventory", label: tr("Inventory Health", lang), icon: Boxes },
            { id: "alerts", label: tr("Live Alerts", lang), icon: AlertTriangle, badge: liveAlerts.length || undefined },
          ],
        };
      case "PRODUCTION":
        return {
          activeId: productionTab,
          onSelect: (id) => setProductionTab(id as ProductionTab),
          items: [
            { id: "studio", label: tr("Production Run Studio", lang), icon: Flame },
            { id: "purchases", label: tr("Purchases & Inward", lang), icon: Layers },
            { id: "bom", label: tr("BOM & Pack Variants", lang), icon: Package },
            {
              id: "history",
              label: tr("Batch Cost & Adjustments", lang),
              icon: History,
              badge: productionRuns.length || undefined,
            },
          ],
        };
      case "SALESMAN":
        return {
          activeId: salesmanTab,
          onSelect: (id) => setSalesmanTab(id as SalesmanTab),
          items: [
            { id: "new_order", label: tr("New Field Order", lang), icon: ShoppingBag },
            {
              id: "my_orders",
              label: tr("Order Status Timeline", lang),
              icon: Truck,
              badge: orders.length + outboxCount || undefined,
            },
            {
              id: "customer_sales",
              label: tr("Customer-Wise Sales", lang),
              icon: BarChart3,
            },
          ],
        };
      case "ADMIN":
        return {
          activeId: adminTab,
          onSelect: (id) => setAdminTab(id as AdminTab),
          items: [
            { id: "orders", label: tr("Order Approval Queue", lang), icon: ClipboardCheck, badge: pendingOrdersCount || undefined },
            { id: "invoices", label: tr("Invoices & Dispatch", lang), icon: Receipt, badge: openInvoicesCount || undefined },
            { id: "payments", label: tr("Payments & Credits", lang), icon: CreditCard },
            { id: "traceability", label: tr("Traceability & Audit", lang), icon: QrCode },
            { id: "masters", label: tr("Master Data & Users", lang), icon: Database },
          ],
        };
      case "AUDITOR":
        return {
          activeId: auditorTab,
          onSelect: (id) => setAuditorTab(id as AuditorTab),
          items: [
            { id: "sales_register", label: tr("Sales Register", lang), icon: FileSpreadsheet },
            { id: "gst_summary", label: tr("GST Summary", lang), icon: Receipt },
            { id: "stock_ledger", label: tr("Stock Ledger", lang), icon: BookOpen },
            { id: "variance_report", label: tr("Production Variances", lang), icon: AlertTriangle },
            { id: "batch_costing", label: tr("Batch Cost & Margin", lang), icon: TrendingUp },
            { id: "receivables", label: tr("Receivables Ageing", lang), icon: CreditCard },
            { id: "audit_trail", label: tr("Audit Trail & 18 Reports", lang), icon: ShieldCheck },
          ],
        };
      default:
        return { activeId: "", onSelect: () => {}, items: [] };
    }
  };

  const navConfig = getNavItems();

  const roleWorkspaceHeading: Record<string, string> = {
    OWNER: tr("Owner Dashboard", lang),
    PRODUCTION: tr("Production", lang),
    SALESMAN: tr("Sales", lang),
    ADMIN: tr("Admin", lang),
    AUDITOR: tr("Audit & Reports", lang),
  };

  const displayName = userName || userEmail?.split("@")[0] || activeRole;
  const initials = displayName
    .split(/[\s_]+/)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("");

  const renderSidebarContent = (isMobile = false) => (
    <div className="flex h-full flex-col border-r border-[#E7E5E4] bg-white">
      {/* Brand Header */}
      <div className="flex h-16 items-center justify-between border-b border-[#E7E5E4] px-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-[#D97706] text-white">
            <Factory className="h-5 w-5" />
          </div>
          {(!sidebarCollapsed || isMobile) && (
            <div className="min-w-0">
              <div className="font-display truncate whitespace-nowrap text-base font-bold leading-none tracking-tight text-[#1C1917]">
                FactoryFlow
              </div>
              <div className="mt-1 truncate text-[11px] text-[#78716C]">{tr("Tamil Nadu Unit · TN", lang)}</div>
            </div>
          )}
        </div>
        {isMobile ? (
          <button
            type="button"
            onClick={() => setMobileMenuOpen(false)}
            aria-label="Close navigation menu"
            className="rounded-lg p-1.5 text-[#57534E] hover:bg-stone-100"
          >
            <X className="h-5 w-5" />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => setSidebarCollapsed((c) => !c)}
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="rounded-lg p-1.5 text-[#57534E] transition-colors hover:bg-stone-100 hover:text-[#1C1917]"
          >
            {sidebarCollapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
          </button>
        )}
      </div>

      {/* Vertical Navigation */}
      <nav aria-label="Workspace navigation" className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
        {(!sidebarCollapsed || isMobile) && (
          <div className="px-2.5 pb-2 text-xs font-semibold uppercase tracking-wider text-[#78716C]">
            {roleWorkspaceHeading[activeRole] || activeRole}
          </div>
        )}
        {navConfig.items.map((item) => {
          const Icon = item.icon;
          const isActive = navConfig.activeId === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                navConfig.onSelect(item.id);
                if (isMobile) setMobileMenuOpen(false);
              }}
              title={sidebarCollapsed && !isMobile ? item.label : undefined}
              className={`group flex w-full items-center justify-between gap-2.5 whitespace-nowrap rounded-lg px-2.5 py-3 text-sm font-semibold transition-colors ${
                isActive ? "bg-[#FEF3C7]/80 text-[#92400E]" : "text-[#57534E] hover:bg-stone-100/80 hover:text-[#1C1917]"
              }`}
            >
              <span className="flex min-w-0 items-center gap-2.5">
                <Icon className={`h-5 w-5 shrink-0 ${isActive ? "text-[#D97706]" : "text-[#78716C] group-hover:text-[#1C1917]"}`} />
                {(!sidebarCollapsed || isMobile) && <span className="truncate">{item.label}</span>}
              </span>
              {(!sidebarCollapsed || isMobile) && item.badge !== undefined && (
                <span
                  className={`rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold tabular-nums ${
                    isActive ? "bg-[#D97706] text-white" : "bg-stone-100 text-[#57534E]"
                  }`}
                >
                  {item.badge}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* Bottom Sticky Operator Footer */}
      <div className="space-y-2.5 border-t border-[#E7E5E4] p-3">
        {!sidebarCollapsed || isMobile ? (
          <>
            <div className="px-2 py-1">
              <div className="truncate text-xs font-semibold text-[#1C1917]">{displayName}</div>
              <div className="mt-0.5 truncate text-[11px] text-[#78716C]">
                {userEmail || `${activeRole.toLowerCase()}@factoryflow.in`} · {activeRole}
              </div>
              {isFirebaseVerified && (
                <div className="mt-1 inline-flex items-center gap-1 text-[11px] font-medium text-[#059669]">
                  <CheckCircle2 className="h-3 w-3" />
                  {tr("Firebase Active", lang)}
                </div>
              )}
            </div>

            {/* Language Switch */}
            <div className="grid grid-cols-2 rounded-lg border border-[#E7E5E4] bg-[#F5F5F4] p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setLang("en")}
                className={`rounded-md py-1 font-medium transition-colors ${
                  lang === "en" ? "bg-white text-[#1C1917] shadow-2xs" : "text-[#57534E] hover:text-[#1C1917]"
                }`}
              >
                English
              </button>
              <button
                type="button"
                onClick={() => setLang("ta")}
                className={`rounded-md py-1 font-medium transition-colors ${
                  lang === "ta" ? "bg-white text-[#1C1917] shadow-2xs" : "text-[#57534E] hover:text-[#1C1917]"
                }`}
              >
                தமிழ்
              </button>
            </div>

            {onSignOut && (
              <button
                type="button"
                onClick={onSignOut}
                className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] py-1.5 text-xs font-semibold text-[#57534E] transition-colors hover:border-red-200 hover:bg-red-50 hover:text-[#DC2626]"
              >
                <LogOut className="h-3.5 w-3.5" />
                {tr("Sign out", lang)}
              </button>
            )}
          </>
        ) : (
          <div className="space-y-2">
            <div
              className="mx-auto flex h-9 w-9 items-center justify-center rounded-lg bg-stone-100 text-xs font-bold text-[#1C1917]"
              title={`${displayName} (${activeRole})`}
            >
              {initials}
            </div>
            {onSignOut && (
              <button
                type="button"
                onClick={onSignOut}
                title="Sign out"
                aria-label="Sign out"
                className="mx-auto flex h-9 w-9 items-center justify-center rounded-lg text-[#57534E] hover:bg-red-50 hover:text-[#DC2626]"
              >
                <LogOut className="h-4 w-4" />
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#FAF9F6] text-[#1C1917]">
      {/* Desktop Sidebar */}
      <aside className={`hidden shrink-0 transition-[width] duration-200 lg:block ${sidebarCollapsed ? "w-[68px]" : "w-[264px]"}`}>
        <div className="sticky top-0 h-screen">{renderSidebarContent(false)}</div>
      </aside>

      {/* Mobile Drawer Sidebar */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="fixed inset-0 bg-stone-900/40" onClick={() => setMobileMenuOpen(false)} />
          <div className="relative z-10 h-full w-[264px] max-w-[85vw]">{renderSidebarContent(true)}</div>
        </div>
      )}

      {/* Right Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Sticky Single-Row Top Bar */}
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-2.5 border-b border-[#E7E5E4] bg-white/95 px-4 backdrop-blur lg:px-5">
          <div className="flex min-w-0 items-center gap-2.5">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open navigation menu"
              className="rounded-lg p-2 text-[#57534E] hover:bg-stone-100 lg:hidden"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="min-w-0">
              <div className="font-display truncate whitespace-nowrap text-base font-bold text-[#1C1917]">
                {roleWorkspaceHeading[activeRole] || activeRole}
              </div>
              <div className="hidden items-center gap-1.5 truncate text-[11px] text-[#78716C] xl:flex">
                <span>{tr("FactoryFlow", lang)}</span>
              </div>
            </div>
          </div>

          {/* Center Role Switcher (Evaluator Mode) */}
          {canSwitchRoles && (
            <div
              role="tablist"
              aria-label="Switch active ERP role"
              className="hidden shrink-0 items-center gap-0.5 rounded-lg border border-[#E7E5E4] bg-[#F5F5F4] p-1 md:flex"
            >
              {ROLE_ORDER.map(({ role, label }) => {
                const active = activeRole === role;
                return (
                  <button
                    key={role}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    disabled={switching}
                    onClick={() => handleRoleSwitch(role)}
                    className={`shrink-0 whitespace-nowrap rounded-md px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                      active
                        ? role === "AUDITOR"
                          ? "bg-slate-800 text-white shadow-xs"
                          : "bg-[#1C1917] text-white shadow-xs"
                        : "text-[#57534E] hover:bg-white/70 hover:text-[#1C1917]"
                    }`}
                  >
                    {tr(label, lang)}
                  </button>
                );
              })}
            </div>
          )}

          {/* Right Controls */}
          <div className="flex shrink-0 items-center gap-2">
            <GlobalSearchBar />

            {activeRole === "SALESMAN" && (
              <>
                <button
                  type="button"
                  onClick={() => setSimOffline((v) => !v)}
                  className={`inline-flex shrink-0 items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-semibold whitespace-nowrap transition-colors ${
                    simOffline
                      ? "border-[#D97706] bg-[#D97706] text-white"
                      : "border-[#E7E5E4] bg-white text-[#57534E] hover:bg-stone-100"
                  }`}
                >
                  <WifiOff className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">{simOffline ? tr("Online Sync", lang) : tr("Simulate Offline", lang)}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setMobilePreview((v) => !v)}
                  className={`inline-flex shrink-0 items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-semibold whitespace-nowrap transition-colors ${
                    mobilePreview
                      ? "border-[#1C1917] bg-[#1C1917] text-white"
                      : "border-[#E7E5E4] bg-white text-[#57534E] hover:bg-stone-100"
                  }`}
                >
                  <Smartphone className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">{tr("Mobile", lang)}</span>
                </button>
              </>
            )}

            <button
              type="button"
              onClick={() => setAlertsDrawerOpen((o) => !o)}
              aria-label={`Active alerts: ${liveAlerts.length}`}
              className={`flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                liveAlerts.length > 0
                  ? "border-red-200 bg-red-50 text-[#DC2626] hover:bg-red-100"
                  : "border-emerald-200 bg-emerald-50 text-[#059669] hover:bg-emerald-100"
              }`}
            >
              {liveAlerts.length > 0 ? (
                <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              ) : (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
              )}
              <span className="font-mono tabular-nums">{liveAlerts.length}</span>
              <span className="hidden sm:inline">{liveAlerts.length === 1 ? tr("Alert", lang) : tr("Alerts", lang)}</span>
            </button>

            {canSwitchRoles && (
              <button
                type="button"
                onClick={() => setConfirmResetOpen(true)}
                aria-label="Reset Demo Data"
                title={tr("Reset Demo", lang)}
                className="flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-[#E7E5E4] bg-white px-2.5 py-1.5 text-xs font-medium text-[#57534E] transition-colors hover:bg-stone-100 hover:text-[#1C1917]"
              >
                <RotateCcw className="h-3.5 w-3.5 shrink-0" />
                <span className="hidden xl:inline">{tr("Reset Demo", lang)}</span>
              </button>
            )}
          </div>
        </header>

        {/* Mobile Role Switcher */}
        {canSwitchRoles && (
          <div className="overflow-x-auto border-b border-[#E7E5E4] bg-white px-3 py-2 md:hidden">
            <div className="flex min-w-max items-center gap-1">
              {ROLE_ORDER.map(({ role, label }) => {
                const active = activeRole === role;
                return (
                  <button
                    key={role}
                    type="button"
                    onClick={() => handleRoleSwitch(role)}
                    className={`shrink-0 whitespace-nowrap rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
                      active
                        ? role === "AUDITOR"
                          ? "bg-slate-800 text-white"
                          : "bg-[#1C1917] text-white"
                        : "bg-stone-100 text-[#57534E]"
                    }`}
                  >
                    {tr(label, lang)}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Persistent Auditor Read-Only Lock Banner */}
        {activeRole === "AUDITOR" && (
          <div
            role="status"
            className="flex items-center justify-between gap-4 border-b border-slate-700 bg-slate-800 px-4 py-2.5 text-slate-100 lg:px-6"
          >
            <div className="flex items-center gap-2.5 text-xs font-semibold tracking-wide sm:text-sm">
              <Lock className="h-4 w-4 shrink-0 text-amber-400" />
              <span>{tr("AUDITOR MODE — STRICTLY READ-ONLY (WRITE ACTIONS LOCKED)", lang)}</span>
            </div>
            <span className="hidden font-mono text-xs text-slate-300 sm:inline">
              {tr("Read-Only Mode", lang)}
            </span>
          </div>
        )}

        {/* Offline Banner (Desktop) */}
        {isOffline && !mobilePreview && (
          <div className="flex items-center gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs font-medium text-[#92400E] lg:px-6">
            <WifiOff className="h-3.5 w-3.5 shrink-0" />
            <span>
              {tr("You are offline. Orders are saved on this device and will auto-sync when connectivity returns.", lang)}
            </span>
          </div>
        )}

        {/* Main Viewport */}
        <main className="mx-auto w-full max-w-[1440px] flex-1 p-4 pb-24 sm:p-6 lg:p-8">
          {mobilePreview ? (
            <div className="mx-auto max-w-[390px] overflow-hidden rounded-[2.25rem] border-[6px] border-[#1C1917] bg-white shadow-xl">
              <div className="flex h-5 items-center justify-center bg-[#1C1917]">
                <div className="h-1 w-12 rounded-full bg-stone-600" />
              </div>
              {isOffline && (
                <div className="border-b border-amber-200 bg-amber-50 px-3 py-1.5 text-[11px] font-medium text-[#92400E]">
                  Offline mode: Orders queued locally.
                </div>
              )}
              <div className="max-h-[calc(100vh-8rem)] overflow-y-auto bg-[#FAF9F6] p-3.5">{children}</div>
            </div>
          ) : (
            children
          )}
        </main>
      </div>

      {/* Live Alerts Slide-Over Drawer */}
      {alertsDrawerOpen && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="fixed inset-0 bg-stone-900/30" onClick={() => setAlertsDrawerOpen(false)} />
          <div className="relative z-10 flex h-full w-full max-w-md flex-col border-l border-[#E7E5E4] bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-[#E7E5E4] px-5 py-4">
              <div>
                <h2 className="font-display text-base font-bold text-[#1C1917]">{tr("Active Factory Alerts", lang)}</h2>
                <p className="mt-0.5 text-xs text-[#78716C]">{tr("Variances >3%, stock shortages, and reorder flags", lang)}</p>
              </div>
              <button
                type="button"
                onClick={() => setAlertsDrawerOpen(false)}
                aria-label="Close alerts panel"
                className="rounded-lg p-1.5 text-[#57534E] hover:bg-stone-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="flex-1 space-y-3 overflow-y-auto p-5">
              {liveAlerts.length === 0 ? (
                <div className="rounded-xl border border-[#E7E5E4] bg-[#FAF9F6] p-6 text-center">
                  <CheckCircle2 className="mx-auto h-8 w-8 text-[#059669]" />
                  <div className="font-display mt-2 text-sm font-semibold text-[#1C1917]">{tr("All Systems Nominal", lang)}</div>
                  <p className="mt-1 text-xs text-[#78716C]">
                    No active alerts. All systems running normally.
                  </p>
                </div>
              ) : (
                liveAlerts.map((alert) => (
                  <div
                    key={alert.id}
                    className={`rounded-xl border p-4 ${
                      alert.severity === "CRITICAL" ? "border-red-200 bg-red-50/60" : "border-amber-200 bg-amber-50/60"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="text-xs font-bold text-[#1C1917]">{alert.title}</div>
                      <span
                        className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                          alert.severity === "CRITICAL" ? "bg-[#DC2626] text-white" : "bg-[#D97706] text-white"
                        }`}
                      >
                        {alert.category.replace("_", " ")}
                      </span>
                    </div>
                    <p className="mt-1.5 text-xs leading-relaxed text-[#57534E]">{alert.detail}</p>
                    <button
                      type="button"
                      onClick={async () => {
                        if (canSwitchRoles && activeRole !== alert.targetRole && onRoleChange) {
                          await onRoleChange(alert.targetRole);
                        }
                        if (alert.targetRole === "ADMIN") setAdminTab("orders");
                        if (alert.targetRole === "PRODUCTION") {
                          setProductionTab(alert.category === "VARIANCE" ? "history" : "purchases");
                        }
                        setAlertsDrawerOpen(false);
                      }}
                      className="mt-2.5 text-xs font-semibold text-[#B45309] underline underline-offset-2 hover:text-[#92400E]"
                    >
                      Inspect in {alert.targetRole} workspace →
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* Confirm Reset Dialog */}
      {confirmResetOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/40 p-4">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="reset-dialog-title"
            className="w-full max-w-md rounded-xl border border-[#E7E5E4] bg-white p-6 shadow-xl"
          >
            <h2 id="reset-dialog-title" className="font-display text-lg font-bold text-[#1C1917]">
              {tr("Reset Opening Factory State?", lang)}
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-[#57534E]">
              This resets all demo data back to opening stock.
            </p>
            <div className="mt-5 flex items-center justify-end gap-2.5">
              <button
                type="button"
                onClick={() => setConfirmResetOpen(false)}
                className="rounded-lg border border-[#E7E5E4] bg-white px-4 py-2 text-sm font-medium text-[#57534E] hover:bg-stone-100"
              >
                {tr("Cancel", lang)}
              </button>
              <button
                type="button"
                onClick={() => {
                  resetDemoData();
                  setConfirmResetOpen(false);
                }}
                className="rounded-lg bg-[#DC2626] px-4 py-2 text-sm font-semibold text-white hover:bg-red-700"
              >
                {tr("Reset Opening State", lang)}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Bottom-Center Toast Stack */}
      <div
        aria-live="polite"
        className="pointer-events-none fixed bottom-4 left-1/2 z-50 flex w-[calc(100vw-2rem)] max-w-md -translate-x-1/2 flex-col gap-2"
      >
        {toasts.slice(-2).map((toast) => (
          <div
            key={toast.id}
            className={`pointer-events-auto flex items-start gap-3 rounded-xl border bg-white p-3.5 shadow-lg ${
              toast.tone === "error"
                ? "border-red-300"
                : toast.tone === "warning"
                ? "border-amber-300"
                : toast.tone === "success"
                ? "border-emerald-300"
                : "border-[#E7E5E4]"
            }`}
          >
            <div className="mt-0.5 shrink-0">
              {toast.tone === "error" && <AlertTriangle className="h-4 w-4 text-[#DC2626]" />}
              {toast.tone === "warning" && <AlertTriangle className="h-4 w-4 text-[#D97706]" />}
              {toast.tone === "success" && <CheckCircle2 className="h-4 w-4 text-[#059669]" />}
              {toast.tone === "info" && <Info className="h-4 w-4 text-slate-600" />}
            </div>
            <div className="min-w-0 flex-1">
              <div className="text-xs font-bold text-[#1C1917]">{toast.title}</div>
              {toast.description && <div className="mt-0.5 text-xs leading-snug text-[#57534E]">{toast.description}</div>}
            </div>
            <button
              type="button"
              onClick={() => dismissToast(toast.id)}
              aria-label="Dismiss notification"
              className="text-[#78716C] hover:text-[#1C1917]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
};
