// api.ts — centralized fetch client matching backend router.py endpoints
import { auth, getIdToken } from "./firebase";

const BASE =
  (import.meta.env.VITE_API_URL as string) ||
  (import.meta.env.VITE_API_BASE_URL as string) ||
  "/api";

function storedToken(): string | null {
  return localStorage.getItem("ff_token");
}

function isRs256Jwt(tok: string | null): boolean {
  if (!tok || !tok.includes(".")) return false;
  try {
    const hdr = JSON.parse(atob(tok.split(".")[0])) as { alg?: string };
    return hdr.alg === "RS256";
  } catch {
    return false;
  }
}

async function resolveToken(forceRefresh = false): Promise<string | null> {
  if (auth.currentUser) {
    try {
      const fresh = await getIdToken(forceRefresh);
      if (fresh) {
        localStorage.setItem("ff_token", fresh);
        return fresh;
      }
    } catch {
      /* fallback to stored token */
    }
  }
  return storedToken();
}

function buildHeaders(tok: string | null, extra: Record<string, string> = {}): Record<string, string> {
  const h: Record<string, string> = { "Content-Type": "application/json", ...extra };
  if (tok) h["Authorization"] = `Bearer ${tok}`;
  return h;
}

function formatApiError(payload: unknown, fallback: string): string {
  if (payload && typeof payload === "object" && "detail" in payload) {
    const d = (payload as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) {
      return d
        .map((e: { msg?: string; loc?: unknown[] }) => `${e.loc?.slice(1).join(".") || "field"}: ${e.msg || "invalid"}`)
        .join("; ");
    }
  }
  return fallback;
}

async function rawFetch(path: string, init: RequestInit = {}): Promise<Response> {
  let tok = await resolveToken(false);
  let res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: buildHeaders(tok, (init.headers as Record<string, string>) || {}),
  });

  if (res.status === 401 && auth.currentUser) {
    const refreshed = await resolveToken(true);
    if (refreshed && refreshed !== tok) {
      res = await fetch(`${BASE}${path}`, {
        ...init,
        headers: buildHeaders(refreshed, (init.headers as Record<string, string>) || {}),
      });
    }
  }

  if (res.status === 401) {
    localStorage.removeItem("ff_token");
    window.dispatchEvent(new CustomEvent("ff_auth_expired"));
  }
  return res;
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await rawFetch(path, {
    method,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    const errPayload = await r.json().catch(() => null);
    throw Object.assign(new Error(formatApiError(errPayload, r.statusText)), { status: r.status });
  }
  if (r.headers.get("content-type")?.includes("application/json")) return r.json();
  return r.blob() as unknown as T;
}

const get = <T>(p: string) => req<T>("GET", p);
const post = <T>(p: string, b?: unknown) => req<T>("POST", p, b);
const patch = <T>(p: string, b?: unknown) => req<T>("PATCH", p, b);

export { isRs256Jwt };

// ---------------------------------------------------------------------------
// Auth & User Management
// ---------------------------------------------------------------------------
export interface UserRecord {
  id: string;
  username: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
}

export const login = (username: string, password: string) =>
  post<{ access_token: string; token_type: string; role: string; full_name: string }>("/auth/login", {
    username,
    password,
  });

export const getMyProfile = () => get<UserRecord>("/auth/me");

export const switchRole = (role: string) =>
  post<{ access_token: string; token_type: string; user: { id: string; username: string; role: string } }>(
    `/demo/switch-role/${role.toLowerCase()}`
  );

export const resetDemoSection5 = () => post<{ status: string; message: string }>("/demo/reset-section5");

export const logout = async () => {
  try {
    if (storedToken()) {
      await post("/auth/logout");
    }
  } catch {
    /* ignore */
  }
  localStorage.removeItem("ff_token");
};

export const listUsers = () => get<UserRecord[]>("/auth/users");
export const createUser = (body: {
  username: string;
  email: string;
  password: string;
  full_name: string;
  role: string;
}) => post<UserRecord>("/auth/users", body);
export const toggleUserActive = (userId: string) => patch<UserRecord>(`/auth/users/${userId}/toggle-active`);

// ---------------------------------------------------------------------------
// Master Data (Items, Variants, Customers, Suppliers, BOMs)
// ---------------------------------------------------------------------------
export interface ItemRecord {
  id: string;
  sku: string;
  name: string;
  item_type: "RAW_MATERIAL" | "PACKAGING" | "FINISHED_GOOD";
  base_unit: string;
  display_unit: string;
  conversion_factor: number;
  gst_rate: number;
  reorder_level?: number;
  is_active: boolean;
}

export interface VariantRecord {
  id: string;
  item_id: string;
  bom_id?: string | null;
  pack_weight_g: number;
  packets_per_carton: number;
  selling_price: number;
  shelf_life_days?: number;
  is_active: boolean;
  item?: ItemRecord | null;
}

export interface CustomerRecord {
  id: string;
  name: string;
  customer_type: "RETAILER" | "DISTRIBUTOR" | "DIRECT";
  state_code: string;
  gstin?: string | null;
  phone?: string | null;
  email?: string | null;
  address?: string | null;
  credit_limit: number;
  is_active: boolean;
}

export interface SupplierRecord {
  id: string;
  name: string;
  state_code: string;
  gstin?: string | null;
  contact_name?: string | null;
  phone?: string | null;
  email?: string | null;
  is_active: boolean;
}

export interface ScaledBomResponse {
  product_variant_id: string;
  variant_sku: string;
  variant_name: string;
  pack_weight_g: number;
  planned_packets: number;
  packets_per_carton: number;
  cartons_required: number;
  bom_id: string;
  bom_name: string;
  bom_version_id: string;
  version_number: number;
  base_yield_weight_g: number;
  scaling_factor: number;
  ingredients: {
    item_id: string;
    sku: string;
    name: string;
    base_unit: string;
    display_unit: string;
    conversion_factor: number;
    standard_batch_qty: number;
    scaled_required_qty: number;
    scaled_required_qty_display: number;
  }[];
  packaging: {
    item_id: string;
    sku: string;
    name: string;
    base_unit: string;
    qty_per_packet: number;
    scaled_required_qty: number;
  }[];
}

export const getItems = (p = 1, pageSize = 200) =>
  get<{ items: ItemRecord[]; total: number }>(`/items?page=${p}&page_size=${pageSize}`);
export const createItem = (body: Partial<ItemRecord>) => post<ItemRecord>("/items", body);
export const updateItem = (id: string, body: Partial<ItemRecord>) => patch<ItemRecord>(`/items/${id}`, body);

export const getVariants = (p = 1, pageSize = 100) =>
  get<{ items: VariantRecord[]; total: number }>(`/product-variants?page=${p}&page_size=${pageSize}`);
export const createVariant = (body: Record<string, unknown>) => post<VariantRecord>("/product-variants", body);
export const getScaledBom = (variantId: string, plannedPackets: number) =>
  get<ScaledBomResponse>(`/product-variants/${variantId}/scaled-bom?planned_packets=${plannedPackets}`);

export const getCustomers = (p = 1, pageSize = 100) =>
  get<{ items: CustomerRecord[]; total: number }>(`/customers?page=${p}&page_size=${pageSize}`);
export const createCustomer = (body: Record<string, unknown>) => post<CustomerRecord>("/customers", body);
export const getCustomerReceivables = (customerId: string) =>
  get<{ customer_id: string; total_invoiced: number; total_paid: number; total_outstanding: number }>(
    `/customers/${customerId}/receivables`
  );

export const getSuppliers = (p = 1, pageSize = 100) =>
  get<{ items: SupplierRecord[]; total: number }>(`/suppliers?page=${p}&page_size=${pageSize}`);
export const createSupplier = (body: Record<string, unknown>) => post<SupplierRecord>("/suppliers", body);

export const getBoms = (p = 1, pageSize = 50) =>
  get<{ items: unknown[]; total: number }>(`/boms?page=${p}&page_size=${pageSize}`);
export const createBom = (body: Record<string, unknown>) => post<unknown>("/boms", body);

// ---------------------------------------------------------------------------
// Inventory, Adjustments & Ledger
// ---------------------------------------------------------------------------
export interface LiveStockItem {
  item_id: string;
  sku: string;
  name: string;
  item_type: string;
  base_unit: string;
  display_unit: string;
  conversion_factor: number;
  qty_base: number;
  qty_display: number;
  reorder_level: number;
  is_low_stock: boolean;
}

export interface StockSummaryItem {
  item_id: string;
  sku: string;
  name: string;
  item_type: string;
  base_unit: string;
  display_unit: string;
  conversion_factor: number;
  opening_qty_base: number;
  receipts_qty_base: number;
  production_output_qty_base: number;
  returns_qty_base: number;
  issues_qty_base: number;
  dispatch_qty_base: number;
  adjustments_qty_base: number;
  closing_qty_base: number;
  opening_qty_display: number;
  closing_qty_display: number;
  reorder_level_base: number;
  reorder_level_display: number;
  is_low_stock: boolean;
  valuation: number;
}

export const getLiveStock = (itemId: string) => get<LiveStockItem>(`/inventory/stock/${itemId}`);
export const getLiveStockList = (search?: string) =>
  get<{ items: LiveStockItem[]; total: number }>(
    `/inventory/stock${search ? `?search=${encodeURIComponent(search)}` : ""}`
  );
export const getInventorySummary = (itemType?: string) =>
  get<{ items: StockSummaryItem[]; total: number }>(
    `/inventory/summary${itemType ? `?item_type=${encodeURIComponent(itemType)}` : ""}`
  );
export const createStockAdjustment = (body: {
  item_id: string;
  qty_delta_display?: number;
  qty_delta_base?: number;
  unit_cost_display?: number;
  reason: string;
  client_uuid?: string;
}) => post<unknown>("/inventory/adjustments", body);
export const getStockAdjustments = (p = 1) =>
  get<{ items: unknown[]; total: number }>(`/inventory/adjustments?page=${p}&page_size=50`);
export const getStockLedger = (itemId?: string, p = 1) =>
  get<{ items: unknown[]; total: number }>(
    `/inventory/ledger?page=${p}&page_size=100${itemId ? `&item_id=${encodeURIComponent(itemId)}` : ""}`
  );

// ---------------------------------------------------------------------------
// Purchases
// ---------------------------------------------------------------------------
export const getPurchases = (p = 1, pageSize = 50) =>
  get<{ items: unknown[]; total: number }>(`/purchases?page=${p}&page_size=${pageSize}`);
export const createPurchase = (body: unknown) => post<unknown>("/purchases", body);

// ---------------------------------------------------------------------------
// Production
// ---------------------------------------------------------------------------
export const createProductionRun = (body: unknown) => post<unknown>("/production-runs", body);
export const startProductionRun = (body: unknown) => post<unknown>("/production-runs/start", body);
export const completeProductionRun = (runId: string, body: unknown) =>
  post<unknown>(`/production-runs/${runId}/complete`, body);
export const patchProductionRunCosts = (runId: string, body: { labour_cost: number; overhead_cost: number }) =>
  patch<unknown>(`/production-runs/${runId}/costs`, body);
export const getProductionRuns = (p = 1, pageSize = 50) =>
  get<{ items: unknown[]; total: number }>(`/production-runs?page=${p}&page_size=${pageSize}`);

export interface DemandPlanVariantItem {
  product_variant_id: string;
  item_id: string;
  sku: string;
  name: string;
  pack_weight_g: number;
  base_yield_weight_g: number;
  packets_per_batch: number;
  open_order_qty: number;
  live_fg_stock: number;
  in_progress_qty: number;
  net_deficit_packets: number;
  recommended_batches: number;
  recommended_packets: number;
  open_order_count: number;
}

export interface ProductionDemandPlanResponse {
  items: DemandPlanVariantItem[];
  total_open_orders: number;
  variants_needing_production: number;
}

export const getProductionDemandPlan = () =>
  get<ProductionDemandPlanResponse>("/production-runs/demand-plan");

// ---------------------------------------------------------------------------
// Sales Orders, Invoices, Dispatches & Payments
// ---------------------------------------------------------------------------
export const createOrder = (body: unknown) => post<unknown>("/orders", body);
export const getOrders = (p = 1, pageSize = 50) =>
  get<{ items: unknown[]; total: number }>(`/orders?page=${p}&page_size=${pageSize}`);
export const updateOrder = (orderId: string, body: unknown) => patch<unknown>(`/orders/${orderId}`, body);
export const rejectOrder = (orderId: string, reason: string) =>
  post<unknown>(`/orders/${orderId}/reject`, { reason });
export const approveInvoice = (orderId: string) => post<unknown>(`/orders/${orderId}/approve-invoice`);
export const partialFulfillOrder = (orderId: string) =>
  post<{ invoice: unknown; backorder?: unknown; fulfilled_qty: number; backorder_qty: number }>(
    `/orders/${orderId}/partial-fulfill`
  );
export const checkOrderAvailability = (orderId: string) => get<unknown>(`/orders/${orderId}/availability`);

export const getInvoices = (p = 1, pageSize = 50) =>
  get<{
    items: {
      id: string;
      sales_order_id: string | null;
      invoice_number: string;
      customer_id: string;
      customer_name?: string;
      customer_phone?: string | null;
      customer_email?: string | null;
      taxable_amount: number;
      cgst_amount: number;
      sgst_amount: number;
      igst_amount: number;
      grand_total: number;
      amount_paid: number;
      balance_due: number;
      status: string;
      is_dispatched?: boolean;
      invoice_date?: string;
      lines: unknown[];
    }[];
    total: number;
  }>(`/invoices?page=${p}&page_size=${pageSize}`);

export const dispatchInvoice = (invoiceId: string, body: unknown) =>
  post<unknown>(`/invoices/${invoiceId}/dispatch`, body);
export const downloadInvoicePdf = async (invoiceId: string) => {
  const r = await rawFetch(`/invoices/${invoiceId}/pdf`, { method: "GET" });
  if (!r.ok) {
    const errPayload = await r.json().catch(() => null);
    throw new Error(formatApiError(errPayload, "Failed to download PDF"));
  }
  return r.blob();
};
export const createCreditNote = (invoiceId: string, body: unknown) =>
  post<unknown>(`/invoices/${invoiceId}/credit-note`, body);
export const getDispatches = (p = 1) => get<{ items: unknown[]; total: number }>(`/dispatches?page=${p}&page_size=50`);
export const getBatchTraceability = (batchNumber: string) =>
  get<Record<string, unknown>>(`/traceability/batch/${encodeURIComponent(batchNumber)}`);

export const createPayment = (body: unknown) => post<unknown>("/payments", body);

// ---------------------------------------------------------------------------
// Reports & Dashboard
// ---------------------------------------------------------------------------
export const getOwnerDashboard = () => get<Record<string, unknown>>("/dashboard/owner");

function reportQueryString(exportFmt: string, startDate?: string, endDate?: string): string {
  const params = new URLSearchParams({ export: exportFmt });
  if (startDate) params.set("start_date", startDate);
  if (endDate) params.set("end_date", endDate);
  return params.toString();
}

export const getReportUrl = (reportType: string, exportFmt: "json" | "csv" | "xlsx" | "pdf" = "json", startDate?: string, endDate?: string) =>
  `${BASE}/reports/${reportType}?${reportQueryString(exportFmt, startDate, endDate)}`;

export const getReportData = (reportType: string, startDate?: string, endDate?: string) =>
  get<{ report: string; data: Record<string, unknown>[]; count: number; filters?: { start_date?: string; end_date?: string } }>(
    `/reports/${reportType}?${reportQueryString("json", startDate, endDate)}`
  );

export const downloadReportBlob = async (
  reportType: string,
  exportFmt: "csv" | "xlsx" | "pdf",
  startDate?: string,
  endDate?: string
) => {
  const r = await rawFetch(`/reports/${reportType}?${reportQueryString(exportFmt, startDate, endDate)}`, {
    method: "GET",
  });
  if (!r.ok) {
    const errPayload = await r.json().catch(() => null);
    throw new Error(formatApiError(errPayload, r.statusText));
  }
  return r.blob();
};

// Audit Logs
export const getAuditLogs = (p = 1) => get<{ items: unknown[]; total: number }>(`/audit-logs?page=${p}&page_size=50`);

// ---------------------------------------------------------------------------
// EN | தமிழ் dictionary
// ---------------------------------------------------------------------------
type Lang = "en" | "ta";

const DICT: Record<string, Record<Lang, string>> = {
  "Murukku 200g": { en: "Murukku 200g", ta: "முறுக்கு 200g" },
  "Murukku 500g": { en: "Murukku 500g", ta: "முறுக்கு 500g" },
  Flour: { en: "Flour", ta: "மாவு" },
  "Cooking Oil": { en: "Cooking Oil", ta: "சமையல் எண்ணெய்" },
  "Spice Mix": { en: "Spice Mix", ta: "மசாலா கலவை" },
  Stock: { en: "Stock", ta: "கையிருப்பு" },
  "Submit Order": { en: "Submit Order", ta: "ஆர்டர் செய்" },
  Shortage: { en: "Shortage", ta: "பற்றாக்குறை" },
  "Variance Flagged": { en: "Variance Flagged", ta: "வேறுபாடு எச்சரிக்கை" },
  Invoice: { en: "Invoice", ta: "விலைப்பட்டியல்" },
  Purchase: { en: "Purchase", ta: "கொள்முதல்" },
  Production: { en: "Production", ta: "உற்பத்தி" },
  "Production Run": { en: "Production Run", ta: "உற்பத்தி செயல்முறை" },
  Dispatch: { en: "Dispatch", ta: "அனுப்புதல்" },
  Payment: { en: "Payment", ta: "கட்டணம்" },
  Dashboard: { en: "Dashboard", ta: "டாஷ்போர்டு" },
  Reports: { en: "Reports", ta: "அறிக்கைகள்" },
  "Low Stock": { en: "Low Stock", ta: "குறைந்த கையிருப்பு" },
  "Customer Sales": { en: "Customer Sales", ta: "வாடிக்கையாளர் விற்பனை" },
  Offline: { en: "Simulate Offline", ta: "இணைப்பின்மை" },
};

export function t(key: string, lang: Lang = "en"): string {
  return DICT[key]?.[lang] ?? key;
}
export type { Lang };
