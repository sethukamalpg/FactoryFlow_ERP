import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import {
  getCustomers,
  getInvoices,
  getLiveStockList,
  getOrders,
  getProductionRuns,
  getPurchases,
  resetDemoSection5,
  type CustomerRecord,
  type Lang,
  type LiveStockItem,
} from "../lib/api";
import { tr } from "../lib/i18n";
import { useAuth } from "./AuthContext";

export type OwnerTab = "overview" | "inventory" | "alerts";
export type ProductionTab = "studio" | "purchases" | "bom" | "history";
export type SalesmanTab = "new_order" | "my_orders" | "customer_sales";
export type AdminTab = "orders" | "invoices" | "payments" | "traceability" | "masters";
export type AuditorTab =
  | "sales_register"
  | "gst_summary"
  | "stock_ledger"
  | "variance_report"
  | "batch_costing"
  | "receivables"
  | "audit_trail"
  | "all_reports";

export interface ToastItem {
  id: string;
  tone: "success" | "error" | "warning" | "info";
  title: string;
  description?: string;
}

export interface SearchFocusTarget {
  category: "PRODUCT" | "CUSTOMER" | "INVOICE";
  entityId: string;
  queryText: string;
}

export interface LiveAlertItem {
  id: string;
  severity: "CRITICAL" | "WARNING";
  category: "LOW_STOCK" | "SHORTAGE" | "VARIANCE";
  title: string;
  detail: string;
  targetRole: "ADMIN" | "PRODUCTION";
}

export interface SearchResultItem {
  id: string;
  category: "PRODUCT" | "CUSTOMER" | "INVOICE";
  entityId: string;
  title: string;
  subtitle: string;
  metricPrimary: string;
  metricSecondary?: string;
  highlightWarning?: boolean;
}

export interface SummaryOrder {
  id: string;
  status: string;
  shortage_qty: number;
  customer_id: string;
  customer_name: string;
  order_date: string;
  lines: { item_id: string; sku?: string; item_name: string; ordered_qty: number; line_total: number }[];
  gst_preview?: { grand_total: number };
}

export interface SummaryInvoice {
  id: string;
  sales_order_id: string | null;
  invoice_number: string;
  customer_id: string;
  customer_name?: string;
  grand_total: number;
  amount_paid: number;
  balance_due: number;
  status: string;
  is_dispatched?: boolean;
  invoice_date?: string;
}

export interface SummaryProductionRun {
  id: string;
  batch_code?: string;
  good_output_packets: number;
  planned_packets: number;
  cost_per_packet: number;
  is_flagged?: boolean;
  variances?: { item_name?: string; variance_type: string; variance_pct: number; is_flagged: boolean }[];
}

interface ErpShellContextType {
  role: string;
  lang: Lang;
  setLang: (lang: Lang) => void;
  mobilePreview: boolean;
  setMobilePreview: React.Dispatch<React.SetStateAction<boolean>>;
  simOffline: boolean;
  setSimOffline: React.Dispatch<React.SetStateAction<boolean>>;
  isOffline: boolean;
  outboxCount: number;
  setOutboxCount: (n: number) => void;

  ownerTab: OwnerTab;
  setOwnerTab: (t: OwnerTab) => void;
  productionTab: ProductionTab;
  setProductionTab: (t: ProductionTab) => void;
  salesmanTab: SalesmanTab;
  setSalesmanTab: (t: SalesmanTab) => void;
  adminTab: AdminTab;
  setAdminTab: (t: AdminTab) => void;
  auditorTab: AuditorTab;
  setAuditorTab: (t: AuditorTab) => void;

  liveStock: LiveStockItem[];
  customers: CustomerRecord[];
  orders: SummaryOrder[];
  invoices: SummaryInvoice[];
  productionRuns: SummaryProductionRun[];
  purchasesCount: number;
  liveAlerts: LiveAlertItem[];
  dataVersion: number;
  refreshShellData: () => Promise<void>;
  resetDemoData: () => Promise<void>;

  toasts: ToastItem[];
  pushToast: (t: Omit<ToastItem, "id">) => void;
  dismissToast: (id: string) => void;

  searchFocus: SearchFocusTarget | null;
  clearSearchFocus: () => void;
  navigateFromSearch: (item: SearchResultItem) => void;
  switchRoleAndTab: (targetRole: string, onSwitchRole?: (r: string) => Promise<void>) => Promise<void>;
}

const ErpShellContext = createContext<ErpShellContextType | undefined>(undefined);

export function ErpShellProvider({
  children,
  onSwitchRole,
}: {
  children: React.ReactNode;
  onSwitchRole: (targetRole: string) => Promise<void>;
}) {
  const { erpUser } = useAuth();
  const role = (erpUser?.role ?? "OWNER").toUpperCase();

  const [lang, setLangState] = useState<Lang>(() => {
    const saved = localStorage.getItem("ff_lang");
    return saved === "ta" ? "ta" : "en";
  });
  const setLang = useCallback((next: Lang) => {
    localStorage.setItem("ff_lang", next);
    setLangState(next);
  }, []);
  const [mobilePreview, setMobilePreview] = useState(false);
  const [networkOffline, setNetworkOffline] = useState(false);
  const [simOffline, setSimOffline] = useState(false);
  const [outboxCount, setOutboxCount] = useState(() => {
    try {
      const raw = JSON.parse(localStorage.getItem("factoryflow_outbox") || "[]");
      return Array.isArray(raw) ? raw.length : 0;
    } catch {
      return 0;
    }
  });

  const [ownerTab, setOwnerTab] = useState<OwnerTab>("overview");
  const [productionTab, setProductionTab] = useState<ProductionTab>("studio");
  const [salesmanTab, setSalesmanTab] = useState<SalesmanTab>("new_order");
  const [adminTab, setAdminTab] = useState<AdminTab>("orders");
  const [auditorTab, setAuditorTab] = useState<AuditorTab>("sales_register");

  const [liveStock, setLiveStock] = useState<LiveStockItem[]>([]);
  const [customers, setCustomers] = useState<CustomerRecord[]>([]);
  const [orders, setOrders] = useState<SummaryOrder[]>([]);
  const [invoices, setInvoices] = useState<SummaryInvoice[]>([]);
  const [productionRuns, setProductionRuns] = useState<SummaryProductionRun[]>([]);
  const [purchasesCount, setPurchasesCount] = useState(0);
  const [dataVersion, setDataVersion] = useState(0);

  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [searchFocus, setSearchFocus] = useState<SearchFocusTarget | null>(null);

  useEffect(() => {
    const update = () => setNetworkOffline(!navigator.onLine);
    update();
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const pushToast = useCallback((toast: Omit<ToastItem, "id">) => {
    const id = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
    setToasts((prev) => [...prev.slice(-3), { ...toast, id }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4800);
  }, []);

  const refreshShellData = useCallback(async () => {
    if (!erpUser) return;
    const r = erpUser.role.toUpperCase();

    const tasks: Promise<void>[] = [
      getLiveStockList()
        .then((res) => setLiveStock(res.items || []))
        .catch(() => {}),
    ];

    if (r !== "PRODUCTION") {
      tasks.push(
        getCustomers()
          .then((res) => setCustomers(res.items || []))
          .catch(() => {}),
        getOrders()
          .then((res) => setOrders((res.items || []) as SummaryOrder[]))
          .catch(() => {}),
        getInvoices()
          .then((res) => setInvoices((res.items || []) as SummaryInvoice[]))
          .catch(() => {})
      );
    }

    if (r !== "SALESMAN") {
      tasks.push(
        getProductionRuns()
          .then((res) => setProductionRuns((res.items || []) as SummaryProductionRun[]))
          .catch(() => {}),
        getPurchases()
          .then((res) => setPurchasesCount(Number(res.total ?? (res.items || []).length)))
          .catch(() => {})
      );
    }

    await Promise.all(tasks);
    setDataVersion((v) => v + 1);
  }, [erpUser]);

  useEffect(() => {
    refreshShellData();
  }, [refreshShellData]);

  const liveAlerts = useMemo<LiveAlertItem[]>(() => {
    const list: LiveAlertItem[] = [];
    for (const s of liveStock) {
      if (s.is_low_stock) {
        list.push({
          id: `low-${s.item_id}`,
          severity: "WARNING",
          category: "LOW_STOCK",
          title: `${tr("Low Stock", lang)}: ${tr(s.name, lang)} (${s.sku})`,
          detail: `${tr("On hand", lang)} ${Number(s.qty_display).toFixed(2)} ${s.display_unit} · ${tr("is at/below reorder point", lang)} (${Number(s.reorder_level).toFixed(1)}).`,
          targetRole: "PRODUCTION",
        });
      }
    }
    for (const o of orders) {
      if (o.status === "SHORTAGE_WARNING") {
        list.push({
          id: `short-${o.id}`,
          severity: "CRITICAL",
          category: "SHORTAGE",
          title: `${tr("Order Shortage", lang)}: ${o.customer_name}`,
          detail: `${tr("Order", lang)} #${o.id.slice(0, 8)} ${tr("has a deficit of", lang)} ${Number(o.shortage_qty).toFixed(0)} ${tr("pkts", lang)}.`,
          targetRole: "ADMIN",
        });
      }
    }
    for (const run of productionRuns.slice(0, 5)) {
      const flagged = (run.variances || []).filter((v) => v.is_flagged);
      if (flagged.length > 0) {
        list.push({
          id: `var-${run.id}`,
          severity: "WARNING",
          category: "VARIANCE",
          title: `${tr("BOM Variance Flagged", lang)}: ${run.batch_code ?? run.id.slice(0, 8)}`,
          detail: flagged
            .map((v) => `${tr(v.item_name ?? v.variance_type, lang)}: ${v.variance_pct > 0 ? "+" : ""}${v.variance_pct}%`)
            .join(" · "),
          targetRole: "PRODUCTION",
        });
      }
    }
    return list;
  }, [liveStock, orders, productionRuns, lang]);

  const resetDemoData = useCallback(async () => {
    try {
      await resetDemoSection5();
      localStorage.removeItem("factoryflow_outbox");
      setOutboxCount(0);
      await refreshShellData();
      pushToast({
        tone: "success",
        title: tr("Opening Factory State Restored", lang),
        description: tr("Pre-seeded Section 5 Tamil Nadu balances and master data are active.", lang),
      });
    } catch (e: unknown) {
      pushToast({
        tone: "error",
        title: tr("Reset Failed", lang),
        description: (e as Error).message,
      });
    }
  }, [refreshShellData, pushToast, lang]);

  const navigateFromSearch = useCallback(
    async (item: SearchResultItem) => {
      setSearchFocus({
        category: item.category,
        entityId: item.entityId,
        queryText: item.title,
      });
      if (item.category === "PRODUCT") {
        if (role === "OWNER") {
          setOwnerTab("inventory");
        } else if (role === "AUDITOR") {
          setAuditorTab("stock_ledger");
        } else if (role === "PRODUCTION") {
          setProductionTab("purchases");
        } else {
          await onSwitchRole("OWNER");
          setOwnerTab("inventory");
        }
      } else if (item.category === "CUSTOMER") {
        if (role === "AUDITOR") {
          setAuditorTab("receivables");
        } else if (role === "SALESMAN") {
          setSalesmanTab("customer_sales");
        } else if (role === "ADMIN") {
          setAdminTab("orders");
        } else {
          await onSwitchRole("ADMIN");
          setAdminTab("orders");
        }
      } else if (item.category === "INVOICE") {
        if (role === "AUDITOR") {
          setAuditorTab("sales_register");
        } else if (role === "ADMIN") {
          setAdminTab("invoices");
        } else {
          await onSwitchRole("ADMIN");
          setAdminTab("invoices");
        }
      }
    },
    [role, onSwitchRole]
  );

  const switchRoleAndTab = useCallback(
    async (targetRole: string, fn?: (r: string) => Promise<void>) => {
      await (fn ? fn(targetRole) : onSwitchRole(targetRole));
    },
    [onSwitchRole]
  );

  return (
    <ErpShellContext.Provider
      value={{
        role,
        lang,
        setLang,
        mobilePreview,
        setMobilePreview,
        simOffline,
        setSimOffline,
        isOffline: simOffline || networkOffline,
        outboxCount,
        setOutboxCount,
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
        liveStock,
        customers,
        orders,
        invoices,
        productionRuns,
        purchasesCount,
        liveAlerts,
        dataVersion,
        refreshShellData,
        resetDemoData,
        toasts,
        pushToast,
        dismissToast,
        searchFocus,
        clearSearchFocus: () => setSearchFocus(null),
        navigateFromSearch,
        switchRoleAndTab,
      }}
    >
      {children}
    </ErpShellContext.Provider>
  );
}

export function useErpShell() {
  const ctx = useContext(ErpShellContext);
  if (!ctx) throw new Error("useErpShell must be used inside ErpShellProvider");
  return ctx;
}
