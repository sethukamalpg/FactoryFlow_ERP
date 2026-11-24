import { useEffect, useState } from "react";
import {
  approveInvoice,
  createCreditNote,
  createPayment,
  createUser,
  dispatchInvoice,
  downloadInvoicePdf,
  downloadReportBlob,
  getAuditLogs,
  getInvoices,
  getLiveStockList,
  getOrders,
  getOwnerDashboard,
  listUsers,
  toggleUserActive,
  type Lang,
  type UserRecord,
} from "../lib/api";


// ─── Shared Types ───────────────────────────────────────────────────────────
interface GstPreview {
  cgst_amount: number;
  sgst_amount: number;
  igst_amount: number;
  grand_total: number;
  is_intra_state: boolean;
  taxable_amount: number;
}

interface OrderLine {
  item_id: string;
  item_name: string;
  ordered_qty: number;
  unit_price: number;
  line_total: number;
  shortage_qty: number;
  is_shortage: boolean;
}

interface InvLine {
  id: string;
  item_name: string;
  qty: number;
  unit_price: number;
  taxable_amount: number;
  cgst_amount: number;
  sgst_amount: number;
  igst_amount: number;
  line_total: number;
  batch_code?: string;
}

interface Order {
  id: string;
  status: string;
  availability: string;
  shortage_qty: number;
  customer_name: string;
  customer_state_code: string;
  order_date: string;
  lines: OrderLine[];
  gst_preview?: GstPreview;
  invoices?: Invoice[];
}

interface Invoice {
    id: string;
    sales_order_id: string | null;
    invoice_number: string;
    grand_total: number;
    amount_paid: number;
    balance_due: number;
    status: string;
    lines: InvLine[];
}

// ═══════════════════════════════════════════════════════════════════════════
// 1. ADMIN VIEW (Operations, Orders, Invoicing & FEFO Dispatches)
// ═══════════════════════════════════════════════════════════════════════════
export function AdminView({ lang: _lang }: { lang: Lang }) {
  const [orders, setOrders] = useState<Order[]>([]);
  const [loadError, setLoadError] = useState("");
  const [msg, setMsg] = useState<Record<string, string>>({});
  const [payAmt, setPayAmt] = useState<Record<string, string>>({});
  const [traceCode, setTraceCode] = useState("");
  const [traceData, setTraceData] = useState<unknown>(null);
  const [loading, setLoading] = useState<Record<string, boolean>>({});
  const [vehicleNumber, setVehicleNumber] = useState<Record<string, string>>({});
  const [driverName, setDriverName] = useState<Record<string, string>>({});

  function load() {
    setLoadError("");
    Promise.all([getOrders(), getInvoices()])
      .then(([orderResult, invoiceResult]) => {
        const invoicesByOrder = new Map<string, Invoice[]>();
        for (const invoice of invoiceResult.items as Invoice[]) {
          if (!invoice.sales_order_id) continue;
          const invoices = invoicesByOrder.get(invoice.sales_order_id) ?? [];
          invoices.push(invoice);
          invoicesByOrder.set(invoice.sales_order_id, invoices);
        }
        setOrders((orderResult.items as Order[]).map(order => ({
          ...order,
          invoices: invoicesByOrder.get(order.id) ?? [],
        })));
      })
      .catch((error: Error) => setLoadError(error.message || "Unable to load the operations queue."));
  }
  useEffect(load, []);

  function setFeedback(id: string, m: string) {
    setMsg(p => ({ ...p, [id]: m }));
  }
  function setSpin(id: string, v: boolean) {
    setLoading(p => ({ ...p, [id]: v }));
  }

  async function handleApprove(orderId: string) {
    setSpin(orderId, true);
    try {
      await approveInvoice(orderId);
      setFeedback(orderId, "✅ Tax invoice approved & posted to GST ledger.");
      load();
    } catch (e: unknown) {
      setFeedback(orderId, `❌ ${(e as Error).message}`);
    } finally {
      setSpin(orderId, false);
    }
  }

  async function handleDownloadPdf(invoiceId: string, num: string) {
    try {
      const blob = await downloadInvoicePdf(invoiceId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${num}.pdf`;
      a.click();
    } catch (e: unknown) {
      alert((e as Error).message);
    }
  }

  async function handleDispatch(invoiceId: string) {
    if (!vehicleNumber[invoiceId]?.trim()) {
      setFeedback(invoiceId, "Enter a vehicle number before dispatch.");
      return;
    }
    if (!driverName[invoiceId]?.trim()) {
      setFeedback(invoiceId, "Enter a driver name before dispatch.");
      return;
    }
    setSpin(invoiceId, true);
    try {
      await dispatchInvoice(invoiceId, {
        vehicle_number: vehicleNumber[invoiceId].trim(),
        driver_name: driverName[invoiceId].trim(),
      });
      setFeedback(invoiceId, "✅ FEFO batch dispatch completed.");
      load();
    } catch (e: unknown) {
      setFeedback(invoiceId, `❌ ${(e as Error).message}`);
    } finally {
      setSpin(invoiceId, false);
    }
  }

  async function handlePayment(invoiceId: string) {
    const amt = payAmt[invoiceId];
    if (!amt) return;
    setSpin(invoiceId + "pay", true);
    try {
      await createPayment({
        invoice_id: invoiceId,
        amount: Number(amt),
        mode: "BANK_TRANSFER",
      });
      setFeedback(invoiceId, `✅ Receipt of ₹${amt} posted.`);
      load();
    } catch (e: unknown) {
      setFeedback(invoiceId, `❌ ${(e as Error).message}`);
    } finally {
      setSpin(invoiceId + "pay", false);
    }
  }

  async function handleCreditNote(invoiceId: string) {
    setSpin(invoiceId + "cn", true);
    try {
      await createCreditNote(invoiceId, {
        reason: "Customer Return & Restock",
        restock_items: true,
      });
      setFeedback(invoiceId, "✅ Credit Note issued & inventory restocked.");
      load();
    } catch (e: unknown) {
      setFeedback(invoiceId, `❌ ${(e as Error).message}`);
    } finally {
      setSpin(invoiceId + "cn", false);
    }
  }

  async function handleTraceability() {
    if (!traceCode.trim()) return;
    try {
      const BASE = (import.meta.env.VITE_API_URL as string) || "/api";
      const tok = localStorage.getItem("ff_token");
      const r = await fetch(`${BASE}/traceability/batch/${traceCode.trim()}`, {
        headers: tok ? { Authorization: `Bearer ${tok}` } : {},
      });
      setTraceData(await r.json());
    } catch {
      setTraceData({ error: "Batch code not found or invalid format." });
    }
  }

  return (
    <div className="space-y-8">
      {/* View Title */}
      <div>
        <h2 className="text-lg font-bold text-slate-900 tracking-tight">
          Factory Operations & Invoicing Queue
        </h2>
        <p className="text-xs text-slate-500">
          Manage incoming field sales orders, approve statutory GST tax invoices, dispatch via FEFO, and record customer payments.
        </p>
      </div>

      {/* Orders List */}
      <div className="space-y-4">
        {loadError && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-700">
            {loadError}
          </div>
        )}
        {orders.length === 0 ? (
          <div className="bg-white border border-slate-200 rounded-xl p-8 text-center text-slate-400 text-xs">
            No active orders in the queue. Book an order from the Sales workspace.
          </div>
        ) : (
          orders.map(o => {
            const inv = o.invoices?.[0];
            const isShortage = o.status === "SHORTAGE_WARNING";
            const feedback = msg[o.id] ?? msg[inv?.id ?? ""];

            return (
              <div
                key={o.id}
                className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-4 hover:border-slate-300 transition"
              >
                {/* Header row */}
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div className="flex items-center gap-3">
                    <span className="text-sm font-bold text-slate-900">{o.customer_name}</span>
                    <span className="text-xs text-slate-400">·</span>
                    <span className="text-xs text-slate-500">{o.order_date}</span>
                    <span className="text-xs text-slate-400">·</span>
                    <span className="text-[11px] font-mono text-slate-400">{o.id.slice(0, 8)}…</span>
                  </div>

                  <div className="flex items-center gap-2">
                    {isShortage ? (
                      <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-700 border border-amber-200">
                        Shortage Warning ({o.shortage_qty} pkts deficit)
                      </span>
                    ) : (
                      <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                        Available in Stock
                      </span>
                    )}

                    {inv && (
                      <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 font-mono">
                        {inv.invoice_number}
                      </span>
                    )}
                  </div>
                </div>

                {/* Tax Breakdown */}
                {o.gst_preview && (
                  <div className="bg-slate-50 rounded-lg p-3 text-xs flex flex-wrap items-center justify-between gap-3 text-slate-600">
                    <div className="flex items-center gap-4">
                      <span>
                        Taxable: <strong className="text-slate-900 tabular-nums">₹{Number(o.gst_preview.taxable_amount || 0).toFixed(2)}</strong>
                      </span>
                      <span>
                        GST:{" "}
                        <strong className="text-slate-900 tabular-nums">
                          {o.gst_preview.is_intra_state
                            ? `CGST ₹${Number(o.gst_preview.cgst_amount || 0).toFixed(2)} + SGST ₹${Number(o.gst_preview.sgst_amount || 0).toFixed(2)}`
                            : `IGST ₹${Number(o.gst_preview.igst_amount || 0).toFixed(2)}`}
                        </strong>
                      </span>
                    </div>
                    <div>
                      Grand Total:{" "}
                      <strong className="text-indigo-700 text-sm tabular-nums">
                        ₹{Number(o.gst_preview.grand_total || 0).toFixed(2)}
                      </strong>
                    </div>
                  </div>
                )}

                {/* Actions Toolbar */}
                <div className="flex flex-wrap items-center gap-2.5 pt-1">
                  {!inv ? (
                    <button
                      type="button"
                      onClick={() => handleApprove(o.id)}
                      disabled={loading[o.id]}
                      className="bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white font-medium text-xs px-3.5 py-1.5 rounded-lg shadow-xs transition flex items-center gap-1.5"
                    >
                      {loading[o.id] ? "Posting Invoice…" : "Approve & Post GST Invoice"}
                    </button>
                  ) : (
                    <>
                      {/* PDF Download */}
                      <button
                        type="button"
                        onClick={() => handleDownloadPdf(inv.id, inv.invoice_number)}
                        className="bg-white hover:bg-slate-50 border border-slate-300 text-slate-700 font-medium text-xs px-3 py-1.5 rounded-lg shadow-xs transition flex items-center gap-1.5"
                      >
                        <svg className="w-3.5 h-3.5 text-slate-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 10v6m0 0l-3-3m3 3l3-3m2 8H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                        </svg>
                        GST Invoice PDF
                      </button>

                      {/* FEFO Dispatch */}
                      <div className="flex flex-wrap items-center gap-1.5">
                        <input
                          value={vehicleNumber[inv.id] ?? ""}
                          onChange={e => setVehicleNumber(p => ({ ...p, [inv.id]: e.target.value }))}
                          placeholder="Vehicle number"
                          className="w-32 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                        />
                        <input
                          value={driverName[inv.id] ?? ""}
                          onChange={e => setDriverName(p => ({ ...p, [inv.id]: e.target.value }))}
                          placeholder="Driver name"
                          className="w-32 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                        />
                      </div>
                      <button
                        type="button"
                        onClick={() => handleDispatch(inv.id)}
                        disabled={loading[inv.id]}
                        className="bg-white hover:bg-slate-50 border border-slate-300 text-slate-700 font-medium text-xs px-3 py-1.5 rounded-lg shadow-xs transition disabled:opacity-50 flex items-center gap-1.5"
                      >
                        <svg className="w-3.5 h-3.5 text-slate-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 17a2 2 0 11-4 0 2 2 0 014 0zM19 17a2 2 0 11-4 0 2 2 0 014 0z" />
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 16V6a1 1 0 00-1-1H4a1 1 0 00-1 1v10a1 1 0 001 1h1m8-1a1 1 0 01-1 1H9m4-1V8a1 1 0 011-1h2.586a1 1 0 01.707.293l3.414 3.414a1 1 0 01.293.707V16a1 1 0 01-1 1h-1m-6-1a1 1 0 001 1h1M5 17a2 2 0 104 0m-4 0a2 2 0 114 0m6 0a2 2 0 104 0m-4 0a2 2 0 114 0" />
                        </svg>
                        {loading[inv.id] ? "Dispatching…" : "FEFO Dispatch"}
                      </button>

                      {/* Payment Input */}
                      <div className="flex items-center gap-1.5 pl-2 border-l border-slate-200">
                        <input
                          type="number"
                          placeholder="₹ Amount"
                          value={payAmt[inv.id] ?? ""}
                          onChange={e => setPayAmt(p => ({ ...p, [inv.id]: e.target.value }))}
                          className="bg-white border border-slate-300 rounded-lg px-2.5 py-1 text-xs text-slate-900 w-24 tabular-nums focus:outline-none focus:ring-1 focus:ring-indigo-600"
                        />
                        <button
                          type="button"
                          onClick={() => handlePayment(inv.id)}
                          disabled={loading[inv.id + "pay"]}
                          className="bg-slate-900 hover:bg-slate-800 disabled:opacity-50 text-white font-medium text-xs px-3 py-1.5 rounded-lg shadow-xs transition"
                        >
                          Record Receipt
                        </button>
                        {inv.balance_due !== undefined && (
                          <span className="text-xs text-slate-500 font-medium pl-1">
                            Balance Due:{" "}
                            <strong className="text-slate-900 tabular-nums">
                              ₹{Number(inv.balance_due).toFixed(2)}
                            </strong>
                          </span>
                        )}
                      </div>

                      {/* Credit Note */}
                      <button
                        type="button"
                        onClick={() => handleCreditNote(inv.id)}
                        disabled={loading[inv.id + "cn"]}
                        className="text-rose-600 hover:text-rose-700 bg-rose-50 hover:bg-rose-100 border border-rose-200 text-xs font-medium px-2.5 py-1.5 rounded-lg transition ml-auto"
                      >
                        Issue Credit Note
                      </button>
                    </>
                  )}
                </div>

                {feedback && (
                  <div className="text-xs text-slate-700 bg-slate-50 border border-slate-200 rounded-lg p-2.5">
                    {feedback}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Batch Traceability Lookup Card */}
      <div className="bg-white border border-slate-200 rounded-xl p-6 shadow-xs space-y-4">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">Food-Safety Batch Traceability</h3>
          <p className="text-xs text-slate-500">
            Backward-lookup finished good batches to raw material harvest suppliers & forward-lookup to customer dispatches.
          </p>
        </div>

        <div className="flex gap-2">
          <input
            value={traceCode}
            onChange={e => setTraceCode(e.target.value)}
            placeholder="Enter batch code (e.g. BAT-FG-MURUKKU-...)"
            className="flex-1 bg-white border border-slate-300 rounded-lg px-3.5 py-2 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
          />
          <button
            type="button"
            onClick={handleTraceability}
            className="bg-slate-900 hover:bg-slate-800 text-white font-medium text-xs px-4 py-2 rounded-lg shadow-xs transition"
          >
            Trace Batch
          </button>
        </div>

        {Boolean(traceData) && (
          <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 overflow-x-auto max-h-60">
            <pre className="text-xs text-slate-800 font-mono">
              {typeof traceData === "object" ? JSON.stringify(traceData, null, 2) : String(traceData)}
            </pre>
          </div>
        )}
      </div>
    </div>
  );
}

// ═══════════════════════════════════════════════════════════════════════════
// 2. AUDITOR VIEW (Read-only reports)
// ═══════════════════════════════════════════════════════════════════════════
const AUDITOR_REPORTS = [
  { id: "sales-register", label: "Sales Register" },
  { id: "gst-summary", label: "GST Summary (TN vs Inter)" },
  { id: "purchase-register", label: "Purchase Register" },
  { id: "stock-ledger", label: "Stock Ledger" },
  { id: "production-variance", label: "Production Variance" },
  { id: "customer-receivables", label: "Customer Receivables" },
] as const;

export function AuditorView({ lang: _lang }: { lang: Lang }) {
  const [tab, setTab] = useState<string>(AUDITOR_REPORTS[0].id);
  const [data, setData] = useState<Record<string, unknown[]>>({});
  const [loading, setLoading] = useState(false);

  async function loadReport(r: string) {
    setTab(r);
    setLoading(true);
    try {
      const BASE = (import.meta.env.VITE_API_URL as string) || "/api";
      const tok = localStorage.getItem("ff_token");
      const res = await fetch(`${BASE}/reports/${r}?export=json`, {
        headers: tok ? { Authorization: `Bearer ${tok}` } : {},
      });
      const j = await res.json();
      setData(p => ({ ...p, [r]: Array.isArray(j.data) ? j.data : [j.data] }));
    } catch {
      setData(p => ({ ...p, [r]: [] }));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadReport(AUDITOR_REPORTS[0].id);
  }, []);

  const rows = data[tab] ?? [];
  const cols =
    rows.length > 0 && typeof rows[0] === "object" && rows[0] !== null
      ? Object.keys(rows[0])
      : [];

  async function handleDownload(fmt: "xlsx" | "csv" | "pdf") {
    try {
      const blob = await downloadReportBlob(tab, fmt);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${tab}.${fmt}`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e: unknown) {
      alert(`Export failed: ${(e as Error).message}`);
    }
  }

  return (
    <div className="space-y-6">
      
      {/* Strict Audit Banner */}
      <div className="bg-slate-100 border border-slate-300 rounded-xl p-4 flex items-center justify-between gap-3 text-xs text-slate-700">
        <div className="flex items-center gap-2.5">
          <svg className="w-5 h-5 text-slate-600 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z" />
          </svg>
          <div>
            <span className="font-semibold text-slate-900">Read-only audit workspace:</span>{" "}
            Transactional data is protected against edits and deletions.
          </div>
        </div>
        <span className="text-[10px] font-bold bg-slate-200 text-slate-700 px-2 py-0.5 rounded-full shrink-0">
          RBAC: AUDITOR
        </span>
      </div>

      {/* Report Switcher & Export Bar */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs space-y-4">
        
        {/* Top: 6 Report Tabs */}
        <div className="flex flex-wrap items-center gap-1.5 border-b border-slate-100 pb-3">
          {AUDITOR_REPORTS.map(r => {
            const active = tab === r.id;
            return (
              <button
                key={r.id}
                type="button"
                onClick={() => loadReport(r.id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  active
                    ? "bg-indigo-50 text-indigo-700 font-semibold shadow-xs"
                    : "text-slate-600 hover:text-slate-900 hover:bg-slate-50"
                }`}
              >
                {r.label}
              </button>
            );
          })}
        </div>

        {/* Bottom: Export Buttons */}
        <div className="flex items-center justify-between flex-wrap gap-2">
          <span className="text-xs text-slate-500 font-medium">
            Active Dataset: <strong className="text-slate-800">{tab}</strong> ({rows.length} rows)
          </span>

          <div className="flex items-center gap-2">
            {(["xlsx", "csv", "pdf"] as const).map(fmt => (
              <button
                key={fmt}
                type="button"
                onClick={() => handleDownload(fmt)}
                className="bg-white hover:bg-slate-50 border border-slate-300 text-slate-700 font-medium text-xs px-3 py-1.5 rounded-lg shadow-xs transition flex items-center gap-1.5"
              >
                <svg className="w-3.5 h-3.5 text-slate-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
                </svg>
                Export .{fmt.toUpperCase()}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Report Table */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-xs">
        {loading ? (
          <div className="p-12 text-center text-xs text-slate-400">Loading statutory ledger data…</div>
        ) : cols.length > 0 ? (
          <div className="overflow-x-auto max-h-[60vh]">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 sticky top-0">
                <tr className="text-slate-500 uppercase tracking-wider text-[11px]">
                  {cols.map(c => (
                    <th key={c} className="px-4 py-3 font-semibold whitespace-nowrap">
                      {c.replace(/_/g, " ")}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.slice(0, 150).map((row, i) => (
                  <tr key={i} className="hover:bg-slate-50/70 transition">
                    {cols.map(c => {
                      const val = (row as Record<string, unknown>)[c];
                      const isNum = typeof val === "number";
                      return (
                        <td
                          key={c}
                          className={`px-4 py-2.5 text-slate-800 whitespace-nowrap ${
                            isNum ? "tabular-nums font-medium text-slate-900" : ""
                          }`}
                        >
                          {String(val ?? "—")}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-12 text-center text-xs text-slate-400">
            No records found for this report filter.
          </div>
        )}
      </div>

    </div>
  );
}

// ═══════════════════════════════════════════════════════════════════════════
// 3. OWNER VIEW (Executive KPI Dashboard)
// ═══════════════════════════════════════════════════════════════════════════
export function OwnerView({ lang: _lang }: { lang: Lang }) {
  const [kpi, setKpi] = useState<Record<string, unknown>>({});

  useEffect(() => {
    getOwnerDashboard().then(setKpi).catch(() => {});
  }, []);

  const stock = kpi.stock_totals as Record<string, number> | undefined;
  const batch = kpi.latest_batch as
    | {
        batch_code?: string;
        product_name?: string;
        run_date?: string;
        cost_per_packet?: number;
        selling_price?: number;
        gross_margin_pct?: number;
      }
    | undefined;

  const shortageAlerts = Number(kpi.shortage_alerts ?? 0);
  const flaggedVariances = Number(kpi.flagged_variances ?? 0);

  return (
    <div className="space-y-8">
      
      {/* Title */}
      <div>
        <h2 className="text-lg font-bold text-slate-900 tracking-tight">
          Executive Factory Dashboard
        </h2>
        <p className="text-xs text-slate-500">
          Real-time summary of sales orders, live inventory balances, and unit gross margins.
        </p>
      </div>

      {/* 4 KPI Cards Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        
        {/* Card 1: Today's Orders */}
        <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-1">
          <span className="text-xs font-medium text-slate-500">Today's Orders</span>
          <div className="text-2xl font-bold text-slate-900 tabular-nums">
            {Number(kpi.orders_count ?? 0)}
          </div>
          <span className="text-xs text-slate-500 block">
            Booked: <strong className="text-slate-800 tabular-nums">₹{Number(kpi.orders_value ?? 0).toFixed(2)}</strong>
          </span>
        </div>

        {/* Card 2: Pending Receivables */}
        <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-1">
          <span className="text-xs font-medium text-slate-500">Customer Receivables</span>
          <div className="text-2xl font-bold text-slate-900 tabular-nums">
            ₹{Number(kpi.total_pending_receivables ?? 0).toFixed(2)}
          </div>
          <span className="text-xs text-slate-500 block">Outstanding balance due</span>
        </div>

        {/* Card 3: Stock Shortages */}
        <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-1">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500">Stock Shortages</span>
            {shortageAlerts > 0 ? (
              <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-50 text-amber-700 border border-amber-200">
                Action Required
              </span>
            ) : (
              <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                Healthy
              </span>
            )}
          </div>
          <div className={`text-2xl font-bold tabular-nums ${shortageAlerts > 0 ? "text-amber-600" : "text-slate-900"}`}>
            {shortageAlerts}
          </div>
          <span className="text-xs text-slate-500 block">Orders awaiting inventory</span>
        </div>

        {/* Card 4: Flagged Variances */}
        <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-1">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500">BOM Variances</span>
            {flaggedVariances > 0 ? (
              <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-rose-50 text-rose-700 border border-rose-200">
                Tolerance Exceeded
              </span>
            ) : (
              <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                Normal
              </span>
            )}
          </div>
          <div className={`text-2xl font-bold tabular-nums ${flaggedVariances > 0 ? "text-rose-600" : "text-slate-900"}`}>
            {flaggedVariances}
          </div>
          <span className="text-xs text-slate-500 block">Batches flagged (&gt;3% tolerance)</span>
        </div>

      </div>

      {/* Two Column Layout: Stock Ledger Summary + Latest Batch Cost */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        
        {/* Live Stock Ledger Summary */}
        <div className="bg-white border border-slate-200 rounded-xl p-6 shadow-xs space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">Live Stock Balances</h3>
              <p className="text-xs text-slate-500">Continuous perpetual inventory from stock_ledger</p>
            </div>
            <span className="text-[10px] font-bold bg-slate-100 text-slate-600 px-2 py-0.5 rounded">
              Perpetual Ledger
            </span>
          </div>

          {stock ? (
            <div className="grid grid-cols-3 gap-3">
              {Object.entries(stock).map(([k, v]) => (
                <div key={k} className="bg-slate-50 border border-slate-100 rounded-xl p-3.5 space-y-1">
                  <span className="text-[11px] font-medium text-slate-500 uppercase tracking-wider block">
                    {k.replace(/_/g, " ")}
                  </span>
                  <span className="text-lg font-bold text-slate-900 tabular-nums block">
                    {Number(v).toFixed(1)}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-400">Loading inventory positions…</p>
          )}
        </div>

        {/* Latest Batch Sheet & Profitability */}
        <div className="bg-white border border-slate-200 rounded-xl p-6 shadow-xs space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">Latest Batch Profitability</h3>
              <p className="text-xs text-slate-500 font-mono mt-0.5">{batch?.batch_code ?? "—"}</p>
            </div>
            <span className="text-[10px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 px-2 py-0.5 rounded">
              Gross Margin: {Number(batch?.gross_margin_pct ?? 0).toFixed(2)}%
            </span>
          </div>

          {batch ? (
            <div className="space-y-3 text-xs">
              <div className="flex items-center justify-between py-1.5 border-b border-slate-100">
                <span className="text-slate-500">Product Variant</span>
                <span className="font-semibold text-slate-900">{batch.product_name ?? "Murukku 200g"}</span>
              </div>
              <div className="flex items-center justify-between py-1.5 border-b border-slate-100">
                <span className="text-slate-500">FIFO Unit Cost</span>
                <span className="font-bold text-slate-900 tabular-nums">
                  ₹{Number(batch.cost_per_packet ?? 0).toFixed(2)} / packet
                </span>
              </div>
              <div className="flex items-center justify-between py-1.5 border-b border-slate-100">
                <span className="text-slate-500">Selling Price (MRP)</span>
                <span className="font-bold text-slate-900 tabular-nums">
                  ₹{Number(batch.selling_price ?? 0).toFixed(2)} / packet
                </span>
              </div>
              <div className="flex items-center justify-between py-1.5">
                <span className="text-slate-500">Net Margin per Packet</span>
                <span className="font-bold text-emerald-700 tabular-nums">
                  ₹{(Number(batch.selling_price ?? 0) - Number(batch.cost_per_packet ?? 0)).toFixed(2)}
                </span>
              </div>
            </div>
          ) : (
            <p className="text-xs text-slate-400">No production batches executed yet.</p>
          )}
        </div>

      </div>

    </div>
  );
}


// ═══════════════════════════════════════════════════════════════════════════
// 4. ADMINISTRATION VIEW (User Management + Audit Logs) — ADMIN & OWNER only
// ═══════════════════════════════════════════════════════════════════════════
const ROLES = ["SALESMAN", "ADMIN", "PRODUCTION", "AUDITOR", "OWNER"] as const;

export function AdminManagementView({ lang: _lang }: { lang: Lang }) {
  const [users, setUsers] = useState<UserRecord[]>([]);
  const [auditLogs, setAuditLogs] = useState<unknown[]>([]);
  const [stockItems, setStockItems] = useState<unknown[]>([]);
  const [tab, setTab] = useState<"users" | "audit" | "stock">("users");
  const [loadError, setLoadError] = useState("");
  const [msg, setMsg] = useState("");
  const [loading, setLoading] = useState(false);

  // New user form
  const [newUsername, setNewUsername] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newFullName, setNewFullName] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRole, setNewRole] = useState<string>("SALESMAN");
  const [showCreate, setShowCreate] = useState(false);

  function loadUsers() {
    listUsers()
      .then(setUsers)
      .catch((e: Error) => setLoadError(e.message));
  }

  function loadAuditLogs() {
    getAuditLogs().then(r => setAuditLogs((r as { items: unknown[] }).items)).catch(() => {});
  }

  function loadStock() {
    getLiveStockList().then(r => setStockItems(r.items)).catch(() => {});
  }

  useEffect(() => {
    loadUsers();
    loadAuditLogs();
    loadStock();
  }, []);

  async function handleCreateUser(e: React.FormEvent) {
    e.preventDefault();
    setMsg("");
    setLoading(true);
    try {
      await createUser({ username: newUsername, email: newEmail, password: newPassword, full_name: newFullName, role: newRole });
      setMsg("✅ User account created successfully.");
      setNewUsername(""); setNewEmail(""); setNewPassword(""); setNewFullName(""); setNewRole("SALESMAN");
      setShowCreate(false);
      loadUsers();
    } catch (err: unknown) {
      setMsg(`❌ ${(err as Error).message}`);
    } finally {
      setLoading(false);
    }
  }

  async function handleToggleActive(userId: string) {
    try {
      await toggleUserActive(userId);
      loadUsers();
    } catch (err: unknown) {
      setMsg(`❌ ${(err as Error).message}`);
    }
  }

  const auditRows = auditLogs as Record<string, unknown>[];
  const auditCols = auditRows.length > 0 ? Object.keys(auditRows[0]) : [];
  const stockRows = stockItems as Record<string, unknown>[];

  return (
    <div className="space-y-6">

      {/* Header */}
      <div>
        <h2 className="text-lg font-bold text-slate-900 tracking-tight">Administration</h2>
        <p className="text-xs text-slate-500">User accounts, role permissions, audit trail and live inventory positions.</p>
      </div>

      {/* Tab switcher */}
      <div className="flex gap-2 border-b border-slate-200 pb-0">
        {(["users", "audit", "stock"] as const).map(t => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`px-4 py-2 text-xs font-semibold rounded-t-lg border border-b-0 transition ${
              tab === t ? "bg-white text-indigo-700 border-slate-200 -mb-px" : "text-slate-500 border-transparent hover:text-slate-700"
            }`}
          >
            {t === "users" ? "User Accounts" : t === "audit" ? "Audit Log" : "Live Stock"}
          </button>
        ))}
      </div>

      {loadError && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">{loadError}</div>
      )}

      {/* User management tab */}
      {tab === "users" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <span className="text-xs text-slate-500">{users.length} operator accounts</span>
            <button
              onClick={() => setShowCreate(v => !v)}
              className="bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold px-3.5 py-1.5 rounded-lg shadow-xs transition"
            >
              {showCreate ? "Cancel" : "+ Create Account"}
            </button>
          </div>

          {showCreate && (
            <form onSubmit={handleCreateUser} className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-3">
              <h3 className="text-sm font-semibold text-slate-900 border-b border-slate-100 pb-2">New Operator Account</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Username</label>
                  <input value={newUsername} onChange={e => setNewUsername(e.target.value)} required placeholder="e.g. salesman2"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-100" />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Full Name</label>
                  <input value={newFullName} onChange={e => setNewFullName(e.target.value)} required placeholder="e.g. Field Salesman 2"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-100" />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Email</label>
                  <input type="email" value={newEmail} onChange={e => setNewEmail(e.target.value)} required placeholder="user@factoryflow.in"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-100" />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Password</label>
                  <input type="password" value={newPassword} onChange={e => setNewPassword(e.target.value)} required placeholder="Minimum 8 characters"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-100" />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Role</label>
                  <select value={newRole} onChange={e => setNewRole(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-100">
                    {ROLES.map(r => <option key={r} value={r}>{r}</option>)}
                  </select>
                </div>
              </div>
              {msg && <div className="text-xs text-slate-700 bg-slate-50 border border-slate-200 rounded-lg p-2.5">{msg}</div>}
              <button type="submit" disabled={loading}
                className="bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white font-semibold text-xs px-5 py-2 rounded-lg transition">
                {loading ? "Creating…" : "Create Account"}
              </button>
            </form>
          )}

          {msg && !showCreate && (
            <div className="text-xs text-slate-700 bg-slate-50 border border-slate-200 rounded-lg p-2.5">{msg}</div>
          )}

          <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-xs">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200">
                <tr className="text-slate-500 uppercase tracking-wider text-[11px]">
                  <th className="px-4 py-3 font-semibold">Full Name</th>
                  <th className="px-4 py-3 font-semibold">Username</th>
                  <th className="px-4 py-3 font-semibold">Email</th>
                  <th className="px-4 py-3 font-semibold">Role</th>
                  <th className="px-4 py-3 font-semibold text-center">Status</th>
                  <th className="px-4 py-3 font-semibold text-center">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {users.length === 0 ? (
                  <tr><td colSpan={6} className="px-4 py-8 text-center text-slate-400">No users found</td></tr>
                ) : users.map(u => (
                  <tr key={u.id} className="hover:bg-slate-50/70 transition">
                    <td className="px-4 py-2.5 font-medium text-slate-900">{u.full_name}</td>
                    <td className="px-4 py-2.5 font-mono text-slate-600">{u.username}</td>
                    <td className="px-4 py-2.5 text-slate-500">{u.email}</td>
                    <td className="px-4 py-2.5">
                      <span className={`inline-block px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                        u.role === "ADMIN" ? "bg-purple-50 text-purple-700 border border-purple-200" :
                        u.role === "OWNER" ? "bg-indigo-50 text-indigo-700 border border-indigo-200" :
                        u.role === "AUDITOR" ? "bg-blue-50 text-blue-700 border border-blue-200" :
                        u.role === "PRODUCTION" ? "bg-amber-50 text-amber-700 border border-amber-200" :
                        "bg-emerald-50 text-emerald-700 border border-emerald-200"
                      }`}>{u.role}</span>
                    </td>
                    <td className="px-4 py-2.5 text-center">
                      <span className={`inline-block px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                        u.is_active ? "bg-emerald-50 text-emerald-700 border border-emerald-200" : "bg-slate-100 text-slate-500 border border-slate-200"
                      }`}>{u.is_active ? "Active" : "Inactive"}</span>
                    </td>
                    <td className="px-4 py-2.5 text-center">
                      <button onClick={() => handleToggleActive(u.id)}
                        className={`text-[11px] font-semibold px-2.5 py-1 rounded-lg border transition ${
                          u.is_active
                            ? "text-rose-600 border-rose-200 hover:bg-rose-50"
                            : "text-emerald-600 border-emerald-200 hover:bg-emerald-50"
                        }`}>
                        {u.is_active ? "Deactivate" : "Activate"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Audit log tab */}
      {tab === "audit" && (
        <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-xs">
          <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-900">Immutable Audit Trail</span>
            <span className="text-[10px] font-bold bg-slate-100 text-slate-600 px-2 py-0.5 rounded">Read-only ledger</span>
          </div>
          {auditRows.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-400">No audit log entries yet.</div>
          ) : (
            <div className="overflow-x-auto max-h-[60vh]">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 sticky top-0">
                  <tr className="text-slate-500 uppercase tracking-wider text-[11px]">
                    {auditCols.map(c => <th key={c} className="px-3 py-2.5 font-semibold whitespace-nowrap">{c.replace(/_/g, " ")}</th>)}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {auditRows.slice(0, 100).map((row, i) => (
                    <tr key={i} className="hover:bg-slate-50/60 transition">
                      {auditCols.map(c => (
                        <td key={c} className="px-3 py-2 text-slate-700 whitespace-nowrap max-w-[200px] truncate">
                          {String(row[c] ?? "—")}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Live stock tab */}
      {tab === "stock" && (
        <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-xs">
          <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-900">Live Inventory Positions</span>
            <span className="text-[10px] font-bold bg-indigo-50 text-indigo-700 border border-indigo-200 px-2 py-0.5 rounded">Perpetual Ledger</span>
          </div>
          {stockRows.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-400">No inventory data loaded yet.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200">
                  <tr className="text-slate-500 uppercase tracking-wider text-[11px]">
                    <th className="px-4 py-3 font-semibold">SKU</th>
                    <th className="px-4 py-3 font-semibold">Name</th>
                    <th className="px-4 py-3 font-semibold">Type</th>
                    <th className="px-4 py-3 font-semibold text-right">Qty (Display)</th>
                    <th className="px-4 py-3 font-semibold">Unit</th>
                    <th className="px-4 py-3 font-semibold text-right">Qty (Base)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {stockRows.map((row, i) => {
                    const qtyDisplay = Number(row.qty_display ?? 0);
                    const isLow = qtyDisplay < 10;
                    return (
                      <tr key={i} className={`hover:bg-slate-50/60 transition ${isLow ? "bg-amber-50/40" : ""}`}>
                        <td className="px-4 py-2.5 font-mono text-slate-600 font-medium">{String(row.sku ?? "")}</td>
                        <td className="px-4 py-2.5 font-medium text-slate-900">{String(row.name ?? "")}</td>
                        <td className="px-4 py-2.5">
                          <span className="text-[11px] font-semibold bg-slate-100 text-slate-600 px-2 py-0.5 rounded">
                            {String(row.item_type ?? "").replace(/_/g, " ")}
                          </span>
                        </td>
                        <td className={`px-4 py-2.5 text-right tabular-nums font-bold ${isLow ? "text-amber-600" : "text-slate-900"}`}>
                          {qtyDisplay.toFixed(2)} {isLow ? "⚠️" : ""}
                        </td>
                        <td className="px-4 py-2.5 text-slate-500">{String(row.display_unit ?? "")}</td>
                        <td className="px-4 py-2.5 text-right tabular-nums text-slate-600">{Number(row.qty_base ?? 0).toFixed(2)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
