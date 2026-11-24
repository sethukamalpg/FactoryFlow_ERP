import { useEffect, useRef, useState } from "react";
import { createOrder, getCustomers, getOrders, getVariants, t, type Lang } from "../lib/api";

interface Props {
  lang: Lang;
  mobilePreview: boolean;
  isOffline: boolean;
}

interface Customer {
  id: string;
  name: string;
  state_code: string;
}

interface Variant {
  id: string;
  item_id: string;
  selling_price: number;
  item?: { name: string; sku: string };
}

interface OrderLine {
  item_id: string;
  ordered_qty: number;
  unit_price: number;
}

interface OutboxEntry {
  client_uuid: string;
  customer_id: string;
  lines: OrderLine[];
}

interface OrderResp {
  id: string;
  status: string;
  availability: string;
  shortage_qty: number;
  customer_name: string;
  order_date: string;
  gst_preview?: {
    cgst_amount: number;
    sgst_amount: number;
    igst_amount: number;
    grand_total: number;
    is_intra_state: boolean;
  };
}

const OUTBOX_KEY = "factoryflow_outbox";
function getOutbox(): OutboxEntry[] {
  try {
    return JSON.parse(localStorage.getItem(OUTBOX_KEY) || "[]");
  } catch {
    return [];
  }
}
function saveOutbox(q: OutboxEntry[]) {
  localStorage.setItem(OUTBOX_KEY, JSON.stringify(q));
}

export default function SalesmanView({ lang, mobilePreview, isOffline }: Props) {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [variants, setVariants] = useState<Variant[]>([]);
  const [orders, setOrders] = useState<OrderResp[]>([]);
  const [selCust, setSelCust] = useState("");
  const [qty, setQty] = useState(0);
  const [selVar, setSelVar] = useState("");
  const [msg, setMsg] = useState("");
  const [loading, setLoading] = useState(false);
  const [outbox, setOutbox] = useState<OutboxEntry[]>(getOutbox);
  const flushing = useRef(false);

  useEffect(() => {
    getCustomers().then(r => {
      const cs = r.items as Customer[];
      setCustomers(cs);
      if (cs[0]) setSelCust(cs[0].id);
    }).catch(() => {});

    getVariants().then(r => {
      const vs = r.items as Variant[];
      setVariants(vs);
      if (vs[0]) setSelVar(vs[0].id);
    }).catch(() => {});

    getOrders().then(r => setOrders(r.items as OrderResp[])).catch(() => {});
  }, []);

  // Auto-flush outbox when reconnecting
  useEffect(() => {
    if (!isOffline && navigator.onLine && outbox.length > 0 && !flushing.current) {
      flushing.current = true;
      (async () => {
        const remaining: OutboxEntry[] = [];
        for (const entry of outbox) {
          try {
            const BASE = (import.meta.env.VITE_API_URL as string) || "/api";
            const tok = localStorage.getItem("ff_token");
            const response = await fetch(`${BASE}/orders`, {
              method: "POST",
              headers: {
                "Content-Type": "application/json",
                "Idempotency-Key": entry.client_uuid,
                ...(tok ? { Authorization: `Bearer ${tok}` } : {}),
              },
              body: JSON.stringify({
                customer_id: entry.customer_id,
                client_uuid: entry.client_uuid,
                lines: entry.lines,
              }),
            });
            if (!response.ok) throw new Error("Order could not be synced");
          } catch {
            remaining.push(entry);
          }
        }
        saveOutbox(remaining);
        setOutbox(remaining);
        getOrders().then(r => setOrders(r.items as OrderResp[])).catch(() => {});
        flushing.current = false;
      })();
    }
  }, [isOffline, outbox]);

  const cust = customers.find(c => c.id === selCust);
  const vari = variants.find(v => v.id === selVar);
  const isIntra = cust?.state_code === "TN";
  const taxable = qty * (vari?.selling_price ?? 0);
  const gstAmt = taxable * 0.05;
  const cgst = isIntra ? gstAmt / 2 : 0;
  const sgst = isIntra ? gstAmt / 2 : 0;
  const igst = !isIntra ? gstAmt : 0;
  const grandTotal = taxable + gstAmt;

  async function submit() {
    if (!selCust || !selVar || qty <= 0) {
      setMsg("Please select customer, product variant, and quantity.");
      return;
    }
    const line: OrderLine = {
      item_id: vari!.item_id,
      ordered_qty: qty,
      unit_price: vari!.selling_price,
    };
    if (isOffline || !navigator.onLine) {
      const entry: OutboxEntry = {
        client_uuid: crypto.randomUUID(),
        customer_id: selCust,
        lines: [line],
      };
      const q = [...outbox, entry];
      saveOutbox(q);
      setOutbox(q);
      setMsg("📥 Offline mode: Order queued in local device outbox.");
      return;
    }
    setLoading(true);
    setMsg("");
    try {
      await createOrder({
        customer_id: selCust,
        client_uuid: crypto.randomUUID(),
        lines: [line],
      });
      setMsg("✅ Order booked successfully!");
      setQty(0);
      getOrders().then(r => setOrders(r.items as OrderResp[])).catch(() => {});
    } catch (e: unknown) {
      setMsg(`❌ ${(e as Error).message}`);
    } finally {
      setLoading(false);
    }
  }

  const containerClass = mobilePreview ? "max-w-[375px] mx-auto space-y-6" : "space-y-6";

  return (
    <div className={containerClass}>
      
      {/* View Header */}
      <div>
        <h2 className="text-lg font-bold text-slate-900 tracking-tight">
          {t("Submit Order", lang)}
        </h2>
        <p className="text-xs text-slate-500">
          Mobile-first 3-tap sales order booking with real-time Tamil Nadu GST tax calculation.
        </p>
      </div>

      {/* Outbox Pending Alert */}
      {outbox.length > 0 && (
        <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 flex items-center justify-between text-xs text-amber-800 shadow-xs">
          <div className="flex items-center gap-2.5">
            <span className="w-2 h-2 rounded-full bg-amber-500 animate-ping" />
            <span>
              <strong>Offline Outbox ({outbox.length} pending):</strong> Orders are securely stored on device with UUIDs and will auto-flush when online.
            </span>
          </div>
          <span className="text-[11px] font-semibold text-amber-900 bg-amber-100/80 px-2 py-0.5 rounded-md">
            Idempotency Armed
          </span>
        </div>
      )}

      {/* Main Order Form Card */}
      <div className="bg-white border border-slate-200 rounded-xl p-6 shadow-xs space-y-6">
        
        {/* Step 1: Select Customer */}
        <div className="space-y-2">
          <label className="block text-xs font-semibold text-slate-700 uppercase tracking-wider">
            1. Select Customer
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {customers.map(c => {
              const active = selCust === c.id;
              const isTN = c.state_code === "TN";
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setSelCust(c.id)}
                  className={`p-3.5 rounded-xl border text-left transition flex items-center justify-between ${
                    active
                      ? "bg-indigo-50/70 border-indigo-600 text-slate-900 shadow-xs ring-1 ring-indigo-600"
                      : "bg-white border-slate-200 hover:border-slate-300 text-slate-700"
                  }`}
                >
                  <div>
                    <div className="text-sm font-semibold text-slate-900">{c.name}</div>
                    <div className="text-xs text-slate-500 mt-0.5">
                      State: {c.state_code} · {isTN ? "Intra-State (CGST + SGST)" : "Inter-State (IGST)"}
                    </div>
                  </div>
                  <span
                    className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                      isTN
                        ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                        : "bg-blue-50 text-blue-700 border border-blue-200"
                    }`}
                  >
                    {isTN ? "2.5% + 2.5%" : "5.0% IGST"}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Step 2: Select Variant */}
        <div className="space-y-2">
          <label className="block text-xs font-semibold text-slate-700 uppercase tracking-wider">
            2. Product Variant
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {variants.map(v => {
              const active = selVar === v.id;
              return (
                <button
                  key={v.id}
                  type="button"
                  onClick={() => setSelVar(v.id)}
                  className={`p-3.5 rounded-xl border text-left transition flex items-center justify-between ${
                    active
                      ? "bg-indigo-50/70 border-indigo-600 text-slate-900 shadow-xs ring-1 ring-indigo-600"
                      : "bg-white border-slate-200 hover:border-slate-300 text-slate-700"
                  }`}
                >
                  <div>
                    <div className="text-sm font-semibold text-slate-900">
                      {v.item?.name ?? "Murukku Packet"}
                    </div>
                    <div className="text-xs text-slate-500 mt-0.5">
                      SKU: {v.item?.sku ?? "FG-MURUKKU"}
                    </div>
                  </div>
                  <div className="text-right">
                    <span className="text-sm font-bold text-slate-900 tabular-nums">
                      ₹{Number(v.selling_price).toFixed(2)}
                    </span>
                    <span className="text-xs text-slate-400 block">/ pkt</span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* Step 3: Quantity with Quick-Tap Increments */}
        <div className="space-y-2">
          <label className="block text-xs font-semibold text-slate-700 uppercase tracking-wider">
            3. Quantity (Packets)
          </label>
          
          <div className="flex flex-wrap items-center gap-2">
            {[10, 50, 100, 120, 150].map(inc => (
              <button
                key={inc}
                type="button"
                onClick={() => setQty(inc)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
                  qty === inc
                    ? "bg-slate-900 text-white border-slate-900 shadow-xs"
                    : "bg-white border-slate-200 hover:bg-slate-50 text-slate-700"
                }`}
              >
                {inc} pkts
              </button>
            ))}
            <div className="flex-1 min-w-[120px]">
              <input
                type="number"
                min="0"
                value={qty || ""}
                placeholder="Custom qty"
                onChange={e => setQty(Math.max(0, parseInt(e.target.value) || 0))}
                className="w-full bg-white border border-slate-300 rounded-lg px-3 py-1.5 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
              />
            </div>
          </div>
        </div>

        {/* Live Tax & Price Breakdown */}
        {qty > 0 && (
          <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 space-y-2">
            <div className="text-xs font-semibold text-slate-700 uppercase tracking-wider">
              Live GST Summary
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              <div>
                <span className="text-slate-500 block">Taxable Value</span>
                <span className="font-semibold text-slate-900 tabular-nums">
                  ₹{taxable.toFixed(2)}
                </span>
              </div>
              <div>
                <span className="text-slate-500 block">
                  {isIntra ? "CGST (2.5%)" : "IGST (5%)"}
                </span>
                <span className="font-semibold text-slate-900 tabular-nums">
                  ₹{(isIntra ? cgst : igst).toFixed(2)}
                </span>
              </div>
              {isIntra && (
                <div>
                  <span className="text-slate-500 block">SGST (2.5%)</span>
                  <span className="font-semibold text-slate-900 tabular-nums">
                    ₹{sgst.toFixed(2)}
                  </span>
                </div>
              )}
              <div>
                <span className="text-slate-500 block font-semibold text-indigo-700">
                  Grand Total
                </span>
                <span className="font-bold text-indigo-700 text-sm tabular-nums">
                  ₹{grandTotal.toFixed(2)}
                </span>
              </div>
            </div>
          </div>
        )}

        {msg && (
          <div className="p-3 rounded-lg bg-slate-100 text-slate-800 text-xs font-medium">
            {msg}
          </div>
        )}

        {/* Submit Button */}
        <button
          type="button"
          onClick={submit}
          disabled={loading || qty <= 0}
          className="w-full sm:w-auto bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white font-medium text-xs px-6 py-2.5 rounded-lg shadow-xs transition flex items-center justify-center gap-2"
        >
          {loading ? (
            <>
              <svg className="animate-spin w-3.5 h-3.5 text-white" fill="none" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
              </svg>
              Booking Order…
            </>
          ) : (
            `Book Order (₹${grandTotal.toFixed(2)})`
          )}
        </button>
      </div>

      {/* Orders Queue Table */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-xs">
        <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-900">Recent Field Orders</h3>
          <span className="text-xs text-slate-500">{orders.length} Total</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-100 text-slate-500 uppercase tracking-wider text-[11px] bg-slate-50/50">
                <th className="px-6 py-3 font-medium">Order ID</th>
                <th className="px-6 py-3 font-medium">Customer</th>
                <th className="px-6 py-3 font-medium">Date</th>
                <th className="px-6 py-3 font-medium text-center">Stock Availability</th>
                <th className="px-6 py-3 font-medium text-right">Order Value</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {orders.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-6 py-8 text-center text-slate-400">
                    No orders booked yet. Create a sales order using the form above.
                  </td>
                </tr>
              ) : (
                orders.map(o => {
                  const isShortage = o.status === "SHORTAGE_WARNING";
                  return (
                    <tr key={o.id} className="hover:bg-slate-50/60 transition">
                      <td className="px-6 py-3 font-medium text-slate-900 font-mono text-[11px]">
                        {o.id.slice(0, 8)}…
                      </td>
                      <td className="px-6 py-3 text-slate-800 font-medium">{o.customer_name}</td>
                      <td className="px-6 py-3 text-slate-500">{o.order_date}</td>
                      <td className="px-6 py-3 text-center">
                        {isShortage ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-amber-700 border border-amber-200">
                            Shortage Warning ({o.shortage_qty} pkts deficit)
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                            Available in Stock
                          </span>
                        )}
                      </td>
                      <td className="px-6 py-3 text-right font-semibold text-slate-900 tabular-nums">
                        ₹{(Number(o.gst_preview?.grand_total) || 0).toFixed(2)}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

    </div>
  );
}
