import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  MapPin,
  Minus,
  Package,
  Plus,
  Send,
  ShoppingBag,
  Trash2,
  WifiOff,
} from "lucide-react";
import {
  createOrder,
  getCustomers,
  getOrders,
  getReportData,
  getVariants,
  type CustomerRecord,
  type Lang,
  type VariantRecord,
} from "../lib/api";
import { useErpShell } from "../context/ErpShellContext";
import { tr } from "../lib/i18n";
import murukku200Img from "../assets/images/murukku_200g_1795187459283.jpg";
import murukku500Img from "../assets/images/murukku_500g_1795187458541.jpg";
import madrasMixtureImg from "../assets/images/madras_mixture_1795187454213.jpg";

interface Props {
  lang: Lang;
  mobilePreview: boolean;
  isOffline: boolean;
}

interface OrderLine {
  item_id: string;
  label: string;
  ordered_qty: number;
  unit_price: number;
  gst_rate: number;
}

interface OutboxEntry {
  client_uuid: string;
  customer_id: string;
  customer_name?: string;
  notes?: string;
  lines: { item_id: string; ordered_qty: number; unit_price: number }[];
}

interface OrderResp {
  id: string;
  status: string;
  availability: string;
  shortage_qty: number;
  customer_name: string;
  order_date: string;
  lines?: { item_name?: string; item_sku?: string; ordered_qty: number; unit_price: number }[];
  gst_preview?: {
    taxable_amount: number;
    cgst_amount: number;
    sgst_amount: number;
    igst_amount: number;
    grand_total: number;
    is_intra_state: boolean;
  };
}

interface CustSalesRow {
  customer: string;
  state: string;
  invoices_count: number;
  gross_sales: number;
  collected: number;
  outstanding: number;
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

function resolveSnackImage(v: VariantRecord): string | null {
  const name = `${v.item?.sku ?? ""} ${v.item?.name ?? ""}`.toLowerCase();
  if (name.includes("mixture")) return madrasMixtureImg;
  if (Number(v.pack_weight_g) >= 450 || name.includes("500")) return murukku500Img;
  if (Number(v.pack_weight_g) === 200 || name.includes("murukku")) return murukku200Img;
  return null;
}

function formatINR(val: number): string {
  return `₹${Number(val || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export default function SalesmanView({ lang, mobilePreview, isOffline }: Props) {
  const {
    salesmanTab,
    setSalesmanTab,
    liveStock,
    pushToast,
    refreshShellData,
    setOutboxCount,
    dataVersion,
  } = useErpShell();

  const [customers, setCustomers] = useState<CustomerRecord[]>([]);
  const [variants, setVariants] = useState<VariantRecord[]>([]);
  const [orders, setOrders] = useState<OrderResp[]>([]);
  const [custSales, setCustSales] = useState<CustSalesRow[]>([]);

  const [selCust, setSelCust] = useState("");
  const [quantities, setQuantities] = useState<Record<string, number>>({});
  const [notes, setNotes] = useState("");
  const [loading, setLoading] = useState(false);
  const [outbox, setOutbox] = useState<OutboxEntry[]>(getOutbox);
  const flushing = useRef(false);

  const loadData = () => {
    getCustomers()
      .then((r) => {
        setCustomers(r.items);
        setSelCust((prev) => prev || (r.items[0]?.id ?? ""));
      })
      .catch(() => {});

    getVariants()
      .then((r) => setVariants(r.items))
      .catch(() => {});

    getOrders()
      .then((r) => setOrders(r.items as OrderResp[]))
      .catch(() => {});
  };

  useEffect(() => {
    loadData();
  }, [dataVersion]);

  useEffect(() => {
    setOutboxCount(outbox.length);
  }, [outbox.length, setOutboxCount]);

  useEffect(() => {
    if (salesmanTab === "customer_sales") {
      getReportData("customer-wise-sales")
        .then((r) => setCustSales((r.data || []) as unknown as CustSalesRow[]))
        .catch(() => {});
    }
  }, [salesmanTab, dataVersion]);

  async function flushOutbox(currentOutbox: OutboxEntry[]) {
    if (flushing.current || currentOutbox.length === 0) return;
    flushing.current = true;
    const remaining: OutboxEntry[] = [];
    let synced = 0;
    for (const entry of currentOutbox) {
      try {
        await createOrder({
          customer_id: entry.customer_id,
          client_uuid: entry.client_uuid,
          notes: entry.notes,
          lines: entry.lines,
        });
        synced += 1;
      } catch {
        remaining.push(entry);
      }
    }
    if (remaining.length !== currentOutbox.length) {
      saveOutbox(remaining);
      setOutbox(remaining);
      pushToast({
        tone: "success",
        title: `Synced ${synced} Offline Order${synced === 1 ? "" : "s"}`,
        description: "Queued orders posted to server with UUID idempotency.",
      });
      await refreshShellData();
      getOrders()
        .then((r) => setOrders(r.items as OrderResp[]))
        .catch(() => {});
    }
    flushing.current = false;
  }

  useEffect(() => {
    if (!isOffline && navigator.onLine && outbox.length > 0) {
      flushOutbox(outbox);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOffline]);

  const cust = customers.find((c) => c.id === selCust);
  const isIntra = cust?.state_code === "TN";

  const activeLines: OrderLine[] = variants
    .filter((v) => (quantities[v.item_id] || 0) > 0)
    .map((v) => ({
      item_id: v.item_id,
      label: v.item?.name ?? `${Number(v.pack_weight_g)}g Packet`,
      ordered_qty: quantities[v.item_id] || 0,
      unit_price: Number(v.selling_price),
      gst_rate: Number(v.item?.gst_rate ?? 5),
    }));

  const totals = activeLines.reduce(
    (acc, ln) => {
      const taxable = ln.ordered_qty * ln.unit_price;
      const gst = taxable * (ln.gst_rate / 100);
      return {
        taxable: acc.taxable + taxable,
        gst: acc.gst + gst,
        pkts: acc.pkts + ln.ordered_qty,
      };
    },
    { taxable: 0, gst: 0, pkts: 0 }
  );

  const cgst = isIntra ? totals.gst / 2 : 0;
  const sgst = isIntra ? totals.gst / 2 : 0;
  const igst = !isIntra ? totals.gst : 0;
  const grandTotal = totals.taxable + totals.gst;

  function adjustQty(itemId: string, delta: number) {
    setQuantities((prev) => ({
      ...prev,
      [itemId]: Math.max(0, (prev[itemId] || 0) + delta),
    }));
  }

  function setExactQty(itemId: string, val: number) {
    setQuantities((prev) => ({
      ...prev,
      [itemId]: Math.max(0, Math.floor(val || 0)),
    }));
  }

  async function submitOrder() {
    if (!selCust || activeLines.length === 0) {
      pushToast({ tone: "error", title: "Select Customer & Quantities", description: "Choose a customer and enter packet quantities." });
      return;
    }

    const payloadLines = activeLines.map(({ item_id, ordered_qty, unit_price }) => ({
      item_id,
      ordered_qty,
      unit_price,
    }));

    if (isOffline || !navigator.onLine) {
      const entry: OutboxEntry = {
        client_uuid: crypto.randomUUID(),
        customer_id: selCust,
        customer_name: cust?.name,
        notes: notes.trim() || undefined,
        lines: payloadLines,
      };
      const q = [...outbox, entry];
      saveOutbox(q);
      setOutbox(q);
      setQuantities({});
      setNotes("");
      pushToast({
        tone: "warning",
        title: "Offline Mode: Order Queued",
        description: `Saved ${cust?.name ?? "order"} (${totals.pkts} pkts) locally with UUID idempotency.`,
      });
      return;
    }

    setLoading(true);
    try {
      const res = (await createOrder({
        customer_id: selCust,
        client_uuid: crypto.randomUUID(),
        notes: notes.trim() || undefined,
        lines: payloadLines,
      })) as OrderResp;

      if (res.status === "SHORTAGE_WARNING") {
        pushToast({
          tone: "warning",
          title: `Booked with Shortage (${res.shortage_qty} pkts deficit)`,
          description: "Admin review queue has been alerted.",
        });
      } else {
        pushToast({
          tone: "success",
          title: "Field Order Submitted",
          description: `${cust?.name ?? "Order"} · ${totals.pkts} pkts · ${formatINR(grandTotal)}`,
        });
      }
      setQuantities({});
      setNotes("");
      await refreshShellData();
      getOrders()
        .then((r) => setOrders(r.items as OrderResp[]))
        .catch(() => {});
      setSalesmanTab("my_orders");
    } catch (e: unknown) {
      pushToast({ tone: "error", title: "Order Failed", description: (e as Error).message });
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight text-[#1C1917] sm:text-3xl">
            {tr("Submit Order", lang)}
          </h1>
          <p className="mt-1 text-sm text-[#57534E]">
            {tr("Field sales capture with visual pack cards, real-time TN/IGST tax split, and offline outbox sync.", lang)}
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-[#E7E5E4] bg-white p-1">
          {(
            [
              ["new_order", tr("New Order", lang)],
              ["my_orders", `${tr("Order Status Timeline", lang)} (${orders.length})`],
              ["customer_sales", tr("Customer-Wise Sales", lang)],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setSalesmanTab(id)}
              className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
                salesmanTab === id ? "bg-[#1C1917] text-white" : "text-[#57534E] hover:text-[#1C1917]"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Offline Outbox Banner */}
      {outbox.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs text-[#92400E]">
          <div className="flex items-center gap-2.5">
            <WifiOff className="h-4 w-4 shrink-0 text-[#D97706]" />
            <span>
              <strong>Offline Outbox ({outbox.length} queued):</strong> Waiting for connectivity to post idempotently.
            </span>
          </div>
          <div className="flex items-center gap-2">
            {!isOffline && navigator.onLine && (
              <button
                type="button"
                onClick={() => flushOutbox(outbox)}
                className="rounded-lg bg-[#D97706] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#B45309]"
              >
                {tr("Sync Now", lang)}
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                saveOutbox([]);
                setOutbox([]);
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-[#92400E] hover:bg-amber-100"
            >
              <Trash2 className="h-3 w-3" />
              {tr("Discard", lang)}
            </button>
          </div>
        </div>
      )}

      {salesmanTab === "new_order" && (
        <div className="space-y-6">
          {/* Step 1: Select Customer */}
          <div>
            <div className="mb-2 flex items-center justify-between">
              <h2 className="font-display text-sm font-bold text-[#1C1917]">{tr("1. Select Customer", lang)}</h2>
              <span className="font-mono text-[11px] text-[#78716C]">{tr("Factory State: TN", lang)}</span>
            </div>
            <div className={`grid gap-3 ${mobilePreview ? "grid-cols-1" : "grid-cols-1 md:grid-cols-2 lg:grid-cols-3"}`}>
              {customers.map((c) => {
                const active = c.id === selCust;
                const isTN = c.state_code === "TN";
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => setSelCust(c.id)}
                    className={`rounded-xl border p-3.5 text-left transition-colors ${
                      active ? "border-[#D97706] bg-amber-50/70" : "border-[#E7E5E4] bg-white hover:bg-stone-50"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="font-display text-sm font-bold leading-snug text-[#1C1917]">{c.name}</div>
                      <span
                        className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[11px] font-bold ${
                          isTN ? "bg-emerald-50 text-[#059669]" : "bg-amber-100 text-[#B45309]"
                        }`}
                      >
                        {c.state_code}
                      </span>
                    </div>
                    <div className="mt-1 flex items-center gap-1 text-xs text-[#57534E]">
                      <MapPin className="h-3 w-3 shrink-0 text-[#78716C]" />
                      <span>
                        {c.customer_type} · {isTN ? "CGST 2.5% + SGST 2.5%" : "Inter-State IGST 5%"}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Step 2: Visual Snack Product Cards */}
          <div>
            <div className="mb-2 flex items-center justify-between">
              <h2 className="font-display text-sm font-bold text-[#1C1917]">{tr("2. Pick Snack Quantities", lang)}</h2>
              <span className="text-[11px] text-[#78716C]">GST 5%</span>
            </div>

            <div className={`grid gap-4 ${mobilePreview ? "grid-cols-1" : "grid-cols-1 md:grid-cols-2 xl:grid-cols-3"}`}>
              {variants.map((v) => {
                const qty = quantities[v.item_id] || 0;
                const price = Number(v.selling_price || 0);
                const stockRow = liveStock.find((s) => s.item_id === v.item_id);
                const avail = Number(stockRow?.qty_display ?? 0);
                const exceeds = qty > avail && stockRow !== undefined;
                const photo = resolveSnackImage(v);

                return (
                  <div
                    key={v.id}
                    className={`overflow-hidden rounded-xl border bg-white transition-colors ${
                      qty > 0 ? "border-[#D97706]" : "border-[#E7E5E4]"
                    }`}
                  >
                    <div className="relative aspect-[4/3] w-full overflow-hidden bg-[#F5F5F4]">
                      {photo ? (
                        <img
                          src={photo}
                          alt={v.item?.name ?? `${Number(v.pack_weight_g)}g Pack`}
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <div className="flex h-full w-full flex-col items-center justify-center bg-[#FAF9F6] text-[#78716C]">
                          <Package className="h-8 w-8 text-[#D97706]" />
                          <span className="mt-1 text-xs font-semibold text-[#1C1917]">
                            {v.item?.name ?? `${Number(v.pack_weight_g)}g Pack`}
                          </span>
                        </div>
                      )}
                      <div className="absolute inset-x-0 bottom-0 flex items-end justify-between bg-gradient-to-t from-black/75 via-black/35 to-transparent px-3.5 py-2.5 text-white">
                        <div>
                          <div className="font-display text-sm font-bold leading-tight">
                            {tr(v.item?.name ?? `${Number(v.pack_weight_g)}g Packet`, lang)}
                          </div>
                          <div className="font-mono text-[11px] text-stone-200">
                            {tr("Live Stock:", lang)} {avail.toFixed(0)} pkt
                          </div>
                        </div>
                        <div className="font-mono text-base font-bold tabular-nums">{formatINR(price)}</div>
                      </div>
                    </div>

                    <div className="space-y-2.5 p-3.5">
                      <div className="flex items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => adjustQty(v.item_id, -10)}
                          aria-label={`Decrease ${v.item?.name ?? "item"} by 10`}
                          className="flex h-10 w-10 items-center justify-center rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] text-[#1C1917] transition hover:bg-stone-100 active:scale-95"
                        >
                          <Minus className="h-4 w-4" />
                        </button>

                        <input
                          type="number"
                          min="0"
                          aria-label={`Quantity for ${v.item?.name ?? "item"}`}
                          value={qty === 0 ? "" : qty}
                          placeholder="0"
                          onChange={(e) => setExactQty(v.item_id, parseInt(e.target.value, 10))}
                          className="w-24 rounded-lg border border-[#E7E5E4] py-2 text-center font-mono text-base font-bold tabular-nums text-[#1C1917] focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                        />

                        <button
                          type="button"
                          onClick={() => adjustQty(v.item_id, 10)}
                          aria-label={`Increase ${v.item?.name ?? "item"} by 10`}
                          className="flex h-10 w-10 items-center justify-center rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] text-[#1C1917] transition hover:bg-stone-100 active:scale-95"
                        >
                          <Plus className="h-4 w-4" />
                        </button>
                      </div>

                      <div className="grid grid-cols-3 gap-1.5">
                        {[50, 100, 150].map((preset) => (
                          <button
                            key={preset}
                            type="button"
                            onClick={() => adjustQty(v.item_id, preset)}
                            className="rounded-md border border-[#E7E5E4] bg-[#FAF9F6] py-1.5 font-mono text-xs font-semibold text-[#57534E] transition-colors hover:border-[#D97706] hover:text-[#B45309]"
                          >
                            +{preset}
                          </button>
                        ))}
                      </div>

                      {exceeds && (
                        <div className="flex items-center gap-1.5 text-[11px] font-semibold text-[#DC2626]">
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                          <span>Exceeds live stock by {(qty - avail).toFixed(0)} pkt (Shortage warning)</span>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Step 3: Live GST Summary & Submit */}
          <div className="space-y-3 rounded-xl border border-[#E7E5E4] bg-white p-5">
            <div>
              <label htmlFor="field-order-note" className="mb-1 block text-xs font-semibold text-[#57534E]">
                {tr("Delivery / Route Note (Optional)", lang)}
              </label>
              <input
                id="field-order-note"
                type="text"
                placeholder="e.g. Morning tempo dispatch before 11 AM"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                className="w-full rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3 py-2 text-xs text-[#1C1917] focus:outline-none focus:ring-2 focus:ring-[#D97706]"
              />
            </div>

            <div className="space-y-1.5 border-t border-[#E7E5E4] pt-3 text-xs">
              <div className="flex justify-between text-[#57534E]">
                <span>{tr("Taxable Value", lang)} ({totals.pkts} pkts)</span>
                <span className="font-mono font-semibold tabular-nums">{formatINR(totals.taxable)}</span>
              </div>
              {isIntra ? (
                <>
                  <div className="flex justify-between text-[#57534E]">
                    <span>{tr("CGST (2.5% · Tamil Nadu)", lang)}</span>
                    <span className="font-mono tabular-nums">{formatINR(cgst)}</span>
                  </div>
                  <div className="flex justify-between text-[#57534E]">
                    <span>{tr("SGST (2.5% · Tamil Nadu)", lang)}</span>
                    <span className="font-mono tabular-nums">{formatINR(sgst)}</span>
                  </div>
                </>
              ) : (
                <div className="flex justify-between text-[#57534E]">
                  <span>IGST (5.0% · {cust?.state_code ?? ""})</span>
                  <span className="font-mono tabular-nums">{formatINR(igst)}</span>
                </div>
              )}
              <div className="flex justify-between border-t border-[#E7E5E4] pt-2 text-base font-bold text-[#1C1917]">
                <span>{tr("Grand Total", lang)}</span>
                <span className="font-mono tabular-nums text-[#D97706]">{formatINR(grandTotal)}</span>
              </div>
            </div>

            <button
              type="button"
              disabled={loading || totals.pkts === 0}
              onClick={submitOrder}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-[#D97706] px-4 py-3 text-sm font-bold text-white transition-colors hover:bg-[#B45309] disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Send className="h-4 w-4" />
              {loading
                ? tr("Submitting Order...", lang)
                : isOffline
                ? `${tr("Queue Offline Order", lang)} · ${formatINR(grandTotal)}`
                : `${tr("Submit Order", lang)} · ${formatINR(grandTotal)}`}
            </button>
          </div>
        </div>
      )}

      {salesmanTab === "my_orders" && (
        <div className="space-y-4">
          {orders.length === 0 ? (
            <div className="rounded-xl border border-[#E7E5E4] bg-white p-10 text-center">
              <ShoppingBag className="mx-auto h-9 w-9 text-[#D97706]" />
              <h2 className="font-display mt-3 text-base font-bold text-[#1C1917]">{tr("No Field Orders Submitted Yet", lang)}</h2>
              <p className="mt-1 text-xs text-[#57534E]">
                Place an order for Retailer A or Distributor B to track live approval, GST invoicing, and dispatch status.
              </p>
              <button
                type="button"
                onClick={() => setSalesmanTab("new_order")}
                className="mt-4 rounded-lg bg-[#D97706] px-4 py-2 text-xs font-bold text-white hover:bg-[#B45309]"
              >
                {tr("Create New Order", lang)}
              </button>
            </div>
          ) : (
            orders.map((order) => {
              const isShortage = order.status === "SHORTAGE_WARNING";
              const isCancelled = order.status === "CANCELLED";
              const stepsDone =
                order.status === "DISPATCHED" ? 4 : order.status === "INVOICED" ? 3 : order.status === "APPROVED" ? 2 : 1;

              return (
                <div key={order.id} className="space-y-3 rounded-xl border border-[#E7E5E4] bg-white p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-sm font-bold text-[#1C1917]">#{order.id.slice(0, 8)}</span>
                        <span className="font-mono text-xs text-[#78716C]">· {order.order_date}</span>
                      </div>
                      <div className="mt-0.5 text-sm font-semibold text-[#1C1917]">{order.customer_name}</div>
                    </div>
                    <div className="text-right">
                      <div className="font-mono text-base font-bold tabular-nums text-[#1C1917]">
                        {formatINR(Number(order.gst_preview?.grand_total ?? 0))}
                      </div>
                      <div
                        className={`font-mono text-xs font-bold ${
                          isShortage || isCancelled
                            ? "text-[#DC2626]"
                            : order.status === "DISPATCHED"
                            ? "text-[#059669]"
                            : "text-[#D97706]"
                        }`}
                      >
                        {isShortage ? `SHORTAGE (${order.shortage_qty} pkts deficit)` : order.status}
                      </div>
                    </div>
                  </div>

                  {!isCancelled && (
                    <div className="grid grid-cols-4 gap-1.5 text-[11px] font-medium">
                      {["Submitted", "Approved", "Invoiced", "Dispatched"].map((label, idx) => {
                        const done = idx < stepsDone;
                        return (
                          <div key={label} className="space-y-1">
                            <div className={`h-1.5 rounded-full ${done ? "bg-[#059669]" : "bg-stone-200"}`} />
                            <div className={`truncate ${done ? "font-semibold text-[#059669]" : "text-[#78716C]"}`}>{tr(label, lang)}</div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}

      {salesmanTab === "customer_sales" && (
        <div className="overflow-hidden rounded-xl border border-[#E7E5E4] bg-white">
          <div className="border-b border-[#E7E5E4] px-5 py-4">
            <h2 className="font-display text-base font-bold text-[#1C1917]">{tr("Customer-Wise Sales Summary", lang)}</h2>
            <p className="text-xs text-[#78716C]">{tr("Customer-Wise Sales", lang)}</p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-[#E7E5E4] bg-[#FAF9F6] text-xs font-semibold text-[#57534E]">
                  <th className="px-4 py-3">{tr("Customer", lang)}</th>
                  <th className="px-4 py-3">State</th>
                  <th className="px-4 py-3 text-right">{tr("Invoices", lang)}</th>
                  <th className="px-4 py-3 text-right">{tr("Gross Billed", lang)}</th>
                  <th className="px-4 py-3 text-right">{tr("Collected", lang)}</th>
                  <th className="px-4 py-3 text-right">{tr("Outstanding", lang)}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E7E5E4]">
                {custSales.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-10 text-center text-xs text-[#78716C]">
                      <CheckCircle2 className="mx-auto mb-2 h-6 w-6 text-[#78716C]" />
                      No customer sales records posted yet.
                    </td>
                  </tr>
                ) : (
                  custSales.map((row, idx) => (
                    <tr key={`${row.customer}-${idx}`} className="hover:bg-stone-50/70">
                      <td className="px-4 py-3 font-semibold text-[#1C1917]">{row.customer}</td>
                      <td className="px-4 py-3 font-mono text-xs text-[#57534E]">{row.state}</td>
                      <td className="px-4 py-3 text-right font-mono tabular-nums">{row.invoices_count}</td>
                      <td className="px-4 py-3 text-right font-mono tabular-nums">{formatINR(Number(row.gross_sales))}</td>
                      <td className="px-4 py-3 text-right font-mono font-semibold tabular-nums text-[#059669]">
                        {formatINR(Number(row.collected))}
                      </td>
                      <td className="px-4 py-3 text-right font-mono font-bold tabular-nums text-[#DC2626]">
                        {formatINR(Number(row.outstanding))}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
