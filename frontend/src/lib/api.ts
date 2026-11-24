// api.ts — typed fetch client matching router.py endpoints exactly
const BASE = (import.meta.env.VITE_API_URL as string) || "/api";

function token(): string | null {
  return localStorage.getItem("ff_token");
}

function headers(extra: Record<string, string> = {}): Record<string, string> {
  const h: Record<string, string> = { "Content-Type": "application/json", ...extra };
  const t = token();
  if (t) h["Authorization"] = `Bearer ${t}`;
  return h;
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(`${BASE}${path}`, {
    method,
    headers: headers(),
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (r.status === 401) {
    localStorage.removeItem("ff_token");
    window.dispatchEvent(new CustomEvent("ff_auth_expired"));
  }
  if (!r.ok) {
    const err = await r.json().catch(() => ({ detail: r.statusText }));
    throw Object.assign(new Error(err.detail ?? r.statusText), { status: r.status });
  }
  if (r.headers.get("content-type")?.includes("application/json")) return r.json();
  return r.blob() as unknown as T;
}

const get  = <T>(p: string)                 => req<T>("GET", p);
const post = <T>(p: string, b?: unknown)    => req<T>("POST", p, b);
const patch = <T>(p: string, b?: unknown)   => req<T>("PATCH", p, b);

// Auth
export const login = (username: string, password: string) =>
  post<{ access_token: string; token_type: string; role: string; full_name: string }>("/auth/login", { username, password });

export const getMyProfile = () =>
  get<{ id: string; username: string; email: string; full_name: string; role: string; is_active: boolean }>("/auth/me");

export const switchRole = (role: string) =>
  post<{ access_token: string; token_type: string; user: { id: string; username: string; role: string } }>(`/demo/switch-role/${role.toLowerCase()}`);

export const logout = async () => {
  try {
    await post("/auth/logout");
  } catch { /* ignore */ }
  localStorage.removeItem("ff_token");
};

// User management (ADMIN + OWNER)
export interface UserRecord {
  id: string;
  username: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
}
export const listUsers = () => get<UserRecord[]>("/auth/users");
export const createUser = (body: { username: string; email: string; password: string; full_name: string; role: string }) =>
  post<UserRecord>("/auth/users", body);
export const toggleUserActive = (userId: string) => patch<UserRecord>(`/auth/users/${userId}/toggle-active`);

// Master data
export const getItems     = (p = 1, pageSize = 50) => get<{ items: { id: string; sku: string; name: string }[]; total: number }>(`/items?page=${p}&page_size=${pageSize}`);
export const getVariants  = (p = 1) => get<{ items: unknown[]; total: number }>(`/product-variants?page=${p}`);
export const getCustomers = (p = 1) => get<{ items: unknown[]; total: number }>(`/customers?page=${p}`);
export const getSuppliers = (p = 1) => get<{ items: unknown[]; total: number }>(`/suppliers?page=${p}`);

// Inventory
export const getLiveStock = (itemId: string) => get<{ qty_base: number; qty_display: number; display_unit: string }>(`/inventory/stock/${itemId}`);
export const getLiveStockList = (search?: string) =>
  get<{ items: { item_id: string; sku: string; name: string; item_type: string; qty_base: number; qty_display: number; display_unit: string }[]; total: number }>(
    `/inventory/stock${search ? `?search=${encodeURIComponent(search)}` : ""}`
  );

// Purchases
export const createPurchase = (body: unknown) => post<unknown>("/purchases", body);

// Production
export const createProductionRun = (body: unknown) => post<unknown>("/production-runs", body);
export const getProductionRuns   = (p = 1)         => get<{ items: unknown[]; total: number }>(`/production-runs?page=${p}`);

// Sales Orders
export const createOrder   = (body: unknown) => post<unknown>("/orders", body);
export const getOrders     = (p = 1)         => get<{ items: unknown[]; total: number }>(`/orders?page=${p}`);
export const approveInvoice = (orderId: string) => post<unknown>(`/orders/${orderId}/approve-invoice`);

// Invoices
export const getInvoices = (p = 1) => get<{
  items: {
    id: string;
    sales_order_id: string | null;
    invoice_number: string;
    grand_total: number;
    amount_paid: number;
    balance_due: number;
    status: string;
    lines: unknown[];
  }[];
  total: number;
}>(`/invoices?page=${p}`);
export const dispatchInvoice   = (invoiceId: string, body: unknown) => post<unknown>(`/invoices/${invoiceId}/dispatch`, body);
export const downloadInvoicePdf = (invoiceId: string) =>
  fetch(`${BASE}/invoices/${invoiceId}/pdf`, { headers: headers() }).then(r => r.blob());
export const createCreditNote  = (invoiceId: string, body: unknown) => post<unknown>(`/invoices/${invoiceId}/credit-note`, body);

// Payments
export const createPayment = (body: unknown) => post<unknown>("/payments", body);

// Reports & Dashboard
export const getOwnerDashboard = () => get<Record<string, unknown>>("/dashboard/owner");
export const getReportUrl = (reportType: string, exportFmt: "json"|"csv"|"xlsx"|"pdf" = "json") =>
  `${BASE}/reports/${reportType}?export=${exportFmt}`;
export const downloadReportBlob = async (reportType: string, exportFmt: "csv" | "xlsx" | "pdf") => {
  const r = await fetch(`${BASE}/reports/${reportType}?export=${exportFmt}`, {
    headers: headers(),
  });
  if (!r.ok) {
    const err = await r.json().catch(() => ({ detail: r.statusText }));
    throw new Error(err.detail ?? r.statusText);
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
  "Murukku 200g":       { en: "Murukku 200g",        ta: "முறுக்கு 200g" },
  "Murukku 500g":       { en: "Murukku 500g",        ta: "முறுக்கு 500g" },
  "Flour":              { en: "Flour",               ta: "மாவு" },
  "Cooking Oil":        { en: "Cooking Oil",          ta: "சமையல் எண்ணெய்" },
  "Spice Mix":          { en: "Spice Mix",            ta: "மசாலா கலவை" },
  "Stock":              { en: "Stock",               ta: "கையிருப்பு" },
  "Submit Order":       { en: "Submit Order",         ta: "ஆர்டர் செய்" },
  "Shortage":           { en: "Shortage",             ta: "பற்றாக்குறை" },
  "Variance Flagged":   { en: "Variance Flagged",     ta: "வேறுபாடு எச்சரிக்கை" },
  "Invoice":            { en: "Invoice",              ta: "விலைப்பட்டியல்" },
  "Purchase":           { en: "Purchase",             ta: "கொள்முதல்" },
  "Production":         { en: "Production",           ta: "உற்பத்தி" },
  "Production Run":     { en: "Production Run",       ta: "உற்பத்தி செயல்முறை" },
  "Dispatch":           { en: "Dispatch",             ta: "அனுப்புதல்" },
  "Payment":            { en: "Payment",              ta: "கட்டணம்" },
  "Dashboard":          { en: "Dashboard",            ta: "டாஷ்போர்டு" },
  "Reports":            { en: "Reports",              ta: "அறிக்கைகள்" },
  "Offline":            { en: "📡 Simulate Offline",  ta: "📡 இணைப்பின்மை" },
};

export function t(key: string, lang: Lang = "en"): string {
  return DICT[key]?.[lang] ?? key;
}
export type { Lang };
