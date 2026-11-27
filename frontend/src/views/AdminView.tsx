import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  ClipboardCheck,
  CreditCard,
  Database,
  Edit3,
  FileDown,
  Printer,
  QrCode,
  Receipt,
  Truck,
  X,
  XCircle,
} from "lucide-react";
import {
  approveInvoice,
  checkOrderAvailability,
  createCreditNote,
  createCustomer,
  createItem,
  createPayment,
  createSupplier,
  createUser,
  createVariant,
  dispatchInvoice,
  downloadInvoicePdf,
  getAuditLogs,
  getBoms,
  getBatchTraceability,
  getCustomers,
  getDispatches,
  getInventorySummary,
  getInvoices,
  getItems,
  getOrders,
  getSuppliers,
  getVariants,
  listUsers,
  partialFulfillOrder,
  rejectOrder,
  toggleUserActive,
  updateOrder,
  type CustomerRecord,
  type ItemRecord,
  type Lang,
  type StockSummaryItem,
  type SupplierRecord,
  type UserRecord,
  type VariantRecord,
} from "../lib/api";
import { tr } from "../lib/i18n";
import { useErpShell } from "../context/ErpShellContext";

interface OrderLine {
  id: string;
  item_id: string;
  sku?: string;
  item_name: string;
  ordered_qty: number;
  unit_price: number;
  line_total: number;
  available_qty?: number;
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

interface Invoice {
  id: string;
  sales_order_id: string | null;
  invoice_number: string;
  customer_id: string;
  customer_name?: string;
  taxable_amount?: number;
  cgst_amount?: number;
  sgst_amount?: number;
  igst_amount?: number;
  grand_total: number;
  amount_paid: number;
  balance_due: number;
  status: string;
  is_dispatched?: boolean;
  invoice_date?: string;
  lines: InvLine[];
}

interface Order {
  id: string;
  status: string;
  availability: string;
  shortage_qty: number;
  customer_id: string;
  customer_name: string;
  customer_state_code: string;
  order_date: string;
  notes?: string;
  lines: OrderLine[];
  gst_preview?: {
    taxable_amount: number;
    cgst_amount: number;
    sgst_amount: number;
    igst_amount: number;
    grand_total: number;
    is_intra_state: boolean;
  };
  invoices?: Invoice[];
}

function formatINR(val: number): string {
  return `₹${Number(val || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export default function AdminView({ lang }: { lang: Lang }) {
  const {
    adminTab,
    setAdminTab,
    liveStock,
    pushToast,
    refreshShellData,
    searchFocus,
    clearSearchFocus,
    dataVersion,
  } = useErpShell();

  const [orders, setOrders] = useState<Order[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [dispatches, setDispatches] = useState<Record<string, unknown>[]>([]);
  const [loadingMap, setLoadingMap] = useState<Record<string, boolean>>({});

  // Order inline edit / reject
  const [editingOrderId, setEditingOrderId] = useState<string | null>(null);
  const [editLines, setEditLines] = useState<Record<string, { qty: string; price: string }>>({});
  const [rejectingOrderId, setRejectingOrderId] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState("");

  // Modals: Print Invoice Preview, Dispatch, Payment, Credit Note
  const [viewInvoice, setViewInvoice] = useState<Invoice | null>(null);
  const [dispatchTarget, setDispatchTarget] = useState<Invoice | null>(null);
  const [vehicleNo, setVehicleNo] = useState("TN-45-A-1234");
  const [driverName, setDriverName] = useState("Ravi Kumar");

  const [paymentTarget, setPaymentTarget] = useState<Invoice | null>(null);
  const [payAmount, setPayAmount] = useState("");
  const [payMode, setPayMode] = useState("UPI");
  const [payRef, setPayRef] = useState("");

  const [creditTarget, setCreditTarget] = useState<Invoice | null>(null);
  const [cnCondition, setCnCondition] = useState("SALEABLE");
  const [cnReason, setCnReason] = useState("Customer Return / Trade Adjustment");

  // Traceability & Audit
  const [traceCode, setTraceCode] = useState("");
  const [traceData, setTraceData] = useState<Record<string, unknown> | null>(null);
  const [traceError, setTraceError] = useState("");
  const [auditLogs, setAuditLogs] = useState<Record<string, unknown>[]>([]);
  const [stockSummary, setStockSummary] = useState<StockSummaryItem[]>([]);

  // Masters & Users
  const [users, setUsers] = useState<UserRecord[]>([]);
  const [items, setItems] = useState<ItemRecord[]>([]);
  const [variants, setVariants] = useState<VariantRecord[]>([]);
  const [customers, setCustomers] = useState<CustomerRecord[]>([]);
  const [suppliers, setSuppliers] = useState<SupplierRecord[]>([]);
  const [bomsCount, setBomsCount] = useState(0);

  const [showCreateUser, setShowCreateUser] = useState(false);
  const [newUsername, setNewUsername] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newFullName, setNewFullName] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRole, setNewRole] = useState("SALESMAN");

  const [custName, setCustName] = useState("");
  const [custState, setCustState] = useState("TN");
  const [supName, setSupName] = useState("");
  const [itemSku, setItemSku] = useState("");
  const [itemName, setItemName] = useState("");
  const [itemType, setItemType] = useState<"RAW_MATERIAL" | "PACKAGING" | "FINISHED_GOOD">("FINISHED_GOOD");
  const [itemUnit, setItemUnit] = useState("pkt");

  const loadAll = () => {
    Promise.all([getOrders(), getInvoices()])
      .then(([ordRes, invRes]) => {
        const invList = (invRes.items || []) as Invoice[];
        setInvoices(invList);
        const byOrd = new Map<string, Invoice[]>();
        for (const i of invList) {
          if (!i.sales_order_id) continue;
          const arr = byOrd.get(i.sales_order_id) ?? [];
          arr.push(i);
          byOrd.set(i.sales_order_id, arr);
        }
        setOrders(
          ((ordRes.items || []) as Order[]).map((o) => ({
            ...o,
            invoices: byOrd.get(o.id) ?? [],
          }))
        );
      })
      .catch(() => {});

    getDispatches()
      .then((r) => setDispatches((r.items || []) as Record<string, unknown>[]))
      .catch(() => {});
    getAuditLogs()
      .then((r) => setAuditLogs((r.items || []) as Record<string, unknown>[]))
      .catch(() => {});
    getInventorySummary()
      .then((r) => setStockSummary(r.items || []))
      .catch(() => {});
    listUsers()
      .then(setUsers)
      .catch(() => {});
    getItems(1, 200)
      .then((r) => setItems(r.items || []))
      .catch(() => {});
    getVariants()
      .then((r) => setVariants(r.items || []))
      .catch(() => {});
    getCustomers()
      .then((r) => setCustomers(r.items || []))
      .catch(() => {});
    getSuppliers()
      .then((r) => setSuppliers(r.items || []))
      .catch(() => {});
    getBoms()
      .then((r) => setBomsCount(r.total || 0))
      .catch(() => {});
  };

  useEffect(() => {
    loadAll();
  }, [dataVersion]);

  useEffect(() => {
    if (searchFocus?.category === "INVOICE") {
      const found = invoices.find((i) => i.id === searchFocus.entityId);
      if (found) {
        setViewInvoice(found);
        clearSearchFocus();
      }
    }
  }, [searchFocus, invoices, clearSearchFocus]);

  function spin(id: string, v: boolean) {
    setLoadingMap((p) => ({ ...p, [id]: v }));
  }

  function startEditOrder(o: Order) {
    const initial: Record<string, { qty: string; price: string }> = {};
    o.lines.forEach((l) => {
      initial[l.id] = { qty: String(Number(l.ordered_qty)), price: String(Number(l.unit_price)) };
    });
    setEditLines(initial);
    setEditingOrderId(o.id);
  }

  async function saveOrderEdit(o: Order) {
    spin(o.id, true);
    try {
      await updateOrder(o.id, {
        lines: o.lines.map((l) => ({
          line_id: l.id,
          item_id: l.item_id,
          ordered_qty: Number(editLines[l.id]?.qty ?? l.ordered_qty),
          unit_price: Number(editLines[l.id]?.price ?? l.unit_price),
        })),
      });
      setEditingOrderId(null);
      pushToast({ tone: "success", title: "Order Updated", description: "Stock availability recalculated." });
      await refreshShellData();
      loadAll();
    } catch (e: unknown) {
      pushToast({ tone: "error", title: "Edit Failed", description: (e as Error).message });
    } finally {
      spin(o.id, false);
    }
  }

  async function handleRejectOrder(orderId: string) {
    if (rejectReason.trim().length < 3) {
      pushToast({ tone: "error", title: "Reason Required", description: "Enter min 3 characters for rejection." });
      return;
    }
    spin(orderId, true);
    try {
      await rejectOrder(orderId, rejectReason.trim());
      setRejectingOrderId(null);
      setRejectReason("");
      pushToast({ tone: "info", title: "Order Rejected", description: "Order moved to cancelled status." });
      await refreshShellData();
      loadAll();
    } catch (e: unknown) {
      pushToast({ tone: "error", title: "Reject Failed", description: (e as Error).message });
    } finally {
      spin(orderId, false);
    }
  }

  async function handleCheckAvailability(orderId: string) {
    spin(orderId, true);
    try {
      const avail = (await checkOrderAvailability(orderId)) as { can_fulfill: boolean; total_shortage_qty: number };
      pushToast({
        tone: avail.can_fulfill ? "success" : "warning",
        title: avail.can_fulfill ? "Stock Available" : `Shortage: ${avail.total_shortage_qty} pkts deficit`,
        description: avail.can_fulfill
          ? "Ready to approve & generate GST invoice."
          : "Execute production batch or partial-fulfill.",
      });
      await refreshShellData();
      loadAll();
    } catch (e: unknown) {
      pushToast({ tone: "error", title: "Check Failed", description: (e as Error).message });
    } finally {
      spin(orderId, false);
    }
  }

  async function handleApprove(orderId: string) {
    spin(orderId, true);
    try {
      await approveInvoice(orderId);
      pushToast({ tone: "success", title: "Tax Invoice Approved", description: "Posted to GST ledger." });
      await refreshShellData();
      loadAll();
      setAdminTab("invoices");
    } catch (e: unknown) {
      pushToast({ tone: "error", title: "Approval Blocked", description: (e as Error).message });
    } finally {
      spin(orderId, false);
    }
  }

  async function handlePartialFulfill(orderId: string) {
    spin(orderId, true);
    try {
      const res = await partialFulfillOrder(orderId);
      pushToast({
        tone: "success",
        title: `Partial Invoice (${res.fulfilled_qty} pkts)`,
        description: `Backorder created for remaining ${res.backorder_qty} pkts.`,
      });
      await refreshShellData();
      loadAll();
      setAdminTab("invoices");
    } catch (e: unknown) {
      pushToast({ tone: "error", title: "Partial Fulfill Failed", description: (e as Error).message });
    } finally {
      spin(orderId, false);
    }
  }

  async function handleDownloadPdf(inv: Invoice) {
    try {
      const blob = await downloadInvoicePdf(inv.id);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${inv.invoice_number}.pdf`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e: unknown) {
      pushToast({ tone: "error", title: "PDF Download Failed", description: (e as Error).message });
    }
  }

  async function submitDispatch(e: React.FormEvent) {
    e.preventDefault();
    if (!dispatchTarget || !vehicleNo.trim() || !driverName.trim()) return;
    spin(dispatchTarget.id, true);
    try {
      await dispatchInvoice(dispatchTarget.id, {
        vehicle_number: vehicleNo.trim(),
        driver_name: driverName.trim(),
      });
      pushToast({
        tone: "success",
        title: `Dispatched ${dispatchTarget.invoice_number}`,
        description: `FEFO batches deducted via ${vehicleNo.trim()}.`,
      });
      setDispatchTarget(null);
      await refreshShellData();
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Dispatch Failed", description: (err as Error).message });
    } finally {
      spin(dispatchTarget.id, false);
    }
  }

  async function submitPayment(e: React.FormEvent) {
    e.preventDefault();
    if (!paymentTarget || Number(payAmount) <= 0) return;
    spin(paymentTarget.id, true);
    try {
      await createPayment({
        invoice_id: paymentTarget.id,
        amount: Number(payAmount),
        mode: payMode,
        reference_no: payRef.trim() || undefined,
      });
      pushToast({
        tone: "success",
        title: `Receipt ${formatINR(Number(payAmount))} Posted`,
        description: `Against ${paymentTarget.invoice_number} (${payMode}).`,
      });
      setPaymentTarget(null);
      await refreshShellData();
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Payment Failed", description: (err as Error).message });
    } finally {
      spin(paymentTarget.id, false);
    }
  }

  async function submitCreditNote(e: React.FormEvent) {
    e.preventDefault();
    if (!creditTarget) return;
    const restock = Boolean(creditTarget.is_dispatched) && cnCondition === "SALEABLE";
    spin(creditTarget.id, true);
    try {
      await createCreditNote(creditTarget.id, {
        reason: cnReason.trim() || "Invoice Adjustment",
        return_condition: cnCondition,
        restock_items: restock,
      });
      pushToast({
        tone: "info",
        title: `Credit Note Issued (${creditTarget.invoice_number})`,
        description: restock ? "Saleable items returned to FIFO layers." : "Adjusted without restocking.",
      });
      setCreditTarget(null);
      await refreshShellData();
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Credit Note Failed", description: (err as Error).message });
    } finally {
      spin(creditTarget.id, false);
    }
  }

  async function handleTraceability() {
    if (!traceCode.trim()) return;
    setTraceError("");
    setTraceData(null);
    try {
      const data = await getBatchTraceability(traceCode.trim());
      setTraceData(data);
    } catch (e: unknown) {
      setTraceError((e as Error).message || "Batch code not found.");
    }
  }

  async function handleCreateUser(e: React.FormEvent) {
    e.preventDefault();
    try {
      await createUser({
        username: newUsername,
        email: newEmail,
        password: newPassword,
        full_name: newFullName,
        role: newRole,
      });
      pushToast({ tone: "success", title: "Operator Created", description: `${newUsername} (${newRole}) active.` });
      setNewUsername("");
      setNewEmail("");
      setNewFullName("");
      setNewPassword("");
      setShowCreateUser(false);
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "User Error", description: (err as Error).message });
    }
  }

  async function handleQuickAddCustomer(e: React.FormEvent) {
    e.preventDefault();
    try {
      await createCustomer({
        name: custName.trim(),
        customer_type: custState === "TN" ? "RETAILER" : "DISTRIBUTOR",
        state_code: custState,
      });
      setCustName("");
      pushToast({ tone: "success", title: "Customer Added" });
      await refreshShellData();
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Customer Error", description: (err as Error).message });
    }
  }

  async function handleQuickAddSupplier(e: React.FormEvent) {
    e.preventDefault();
    try {
      await createSupplier({ name: supName.trim(), state_code: "TN" });
      setSupName("");
      pushToast({ tone: "success", title: "Supplier Added" });
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Supplier Error", description: (err as Error).message });
    }
  }

  async function handleQuickAddItem(e: React.FormEvent) {
    e.preventDefault();
    try {
      const created = await createItem({
        sku: itemSku.trim(),
        name: itemName.trim(),
        item_type: itemType,
        base_unit: itemUnit === "kg" ? "g" : itemUnit === "L" ? "ml" : "pcs",
        display_unit: itemUnit,
        conversion_factor: itemUnit === "kg" || itemUnit === "L" ? 1000 : 1,
        gst_rate: 5,
      });
      if (itemType === "FINISHED_GOOD") {
        await createVariant({
          item_id: created.id,
          pack_weight_g: 500,
          packets_per_carton: 12,
          selling_price: 120,
        });
      }
      setItemSku("");
      setItemName("");
      pushToast({ tone: "success", title: `Created ${created.sku}` });
      await refreshShellData();
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Item Error", description: (err as Error).message });
    }
  }

  const pendingOrdersCount = orders.filter((o) => o.status === "SUBMITTED" || o.status === "SHORTAGE_WARNING").length;
  const traceIngredients = (traceData?.consumed_ingredients as Record<string, unknown>[] | undefined) ?? [];
  const traceCustomers = (traceData?.downstream_customers as Record<string, unknown>[] | undefined) ?? [];
  const auditCols = auditLogs.length > 0 ? Object.keys(auditLogs[0]) : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight text-[#1C1917] sm:text-3xl">
            {tr("Order-to-Cash & Billing Desk", lang)}
          </h1>
          <p className="mt-1 text-sm text-[#57534E]">
            {tr("Verify live finished-goods stock, post GST tax invoices, run FEFO dispatches, collect receipts, and audit batch recall.", lang)}
          </p>
        </div>

        <div className="inline-flex w-fit max-w-full items-center gap-1 overflow-x-auto rounded-xl border border-[#E7E5E4] bg-white p-1">
          {[
            { id: "orders", label: `${tr("Order Queue", lang)} (${pendingOrdersCount})`, icon: ClipboardCheck },
            { id: "invoices", label: `${tr("GST Invoices", lang)} (${invoices.length})`, icon: Receipt },
            { id: "payments", label: tr("Payments & Dispatches", lang), icon: CreditCard },
            { id: "traceability", label: tr("Traceability & Audit", lang), icon: QrCode },
            { id: "masters", label: tr("Master Data & Users", lang), icon: Database },
          ].map((tab) => {
            const Icon = tab.icon;
            const active = adminTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setAdminTab(tab.id as typeof adminTab)}
                className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-2 text-xs font-semibold transition-colors ${
                  active ? "bg-[#1C1917] text-white" : "text-[#57534E] hover:bg-stone-100 hover:text-[#1C1917]"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {tab.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* TAB 1: ORDER APPROVAL QUEUE */}
      {adminTab === "orders" && (
        <div className="space-y-4">
          {orders.length === 0 ? (
            <div className="rounded-xl border border-[#E7E5E4] bg-white p-10 text-center">
              <ClipboardCheck className="mx-auto h-9 w-9 text-[#D97706]" />
              <h2 className="font-display mt-3 text-lg font-bold text-[#1C1917]">
                {tr("No Field Orders in Queue", lang)}
              </h2>
              <p className="mt-1 text-sm text-[#57534E]">
                {tr("Switch to Salesman to submit a field order.", lang)}
              </p>
            </div>
          ) : (
            orders.map((order) => {
              const inv = order.invoices?.[0];
              const isShortage = order.status === "SHORTAGE_WARNING";
              const isCancelled = order.status === "CANCELLED";
              const isEditable = !inv && !isCancelled;
              const isEditing = editingOrderId === order.id;
              const isRejecting = rejectingOrderId === order.id;
              const focusedCustomer = searchFocus?.category === "CUSTOMER" && searchFocus.entityId === order.customer_id;

              return (
                <div
                  key={order.id}
                  className={`space-y-4 rounded-xl border bg-white p-5 ${
                    focusedCustomer ? "border-[#D97706] bg-amber-50/40" : isShortage && isEditable ? "border-red-300" : "border-[#E7E5E4]"
                  }`}
                >
                  <div className="flex flex-col justify-between gap-3 md:flex-row md:items-start">
                    <div>
                      <div className="flex flex-wrap items-center gap-2.5">
                        <span className="font-mono text-base font-bold text-[#1C1917]">#{order.id.slice(0, 8)}</span>
                        <span className="font-mono text-xs text-[#78716C]">· {order.order_date}</span>
                        {isShortage && isEditable && (
                          <span className="inline-flex items-center gap-1 rounded bg-[#DC2626] px-2.5 py-0.5 font-mono text-xs font-bold text-white">
                            <AlertTriangle className="h-3.5 w-3.5" />
                            {tr("SHORTAGE", lang)}: −{Number(order.shortage_qty).toFixed(0)} {tr("PKT", lang)}
                          </span>
                        )}
                      </div>
                      <div className="mt-1 text-sm font-semibold text-[#1C1917]">
                        {order.customer_name}{" "}
                        <span className="font-mono text-xs font-normal text-[#57534E]">
                          · {order.customer_state_code} ({order.customer_state_code === "TN" ? "CGST + SGST" : "IGST 5%"})
                        </span>
                      </div>
                    </div>

                    <div className="text-left md:text-right">
                      <div className="font-mono text-lg font-bold tabular-nums text-[#1C1917]">
                        {formatINR(Number(inv ? inv.grand_total : order.gst_preview?.grand_total ?? 0))}
                      </div>
                      <div
                        className={`font-mono text-xs font-bold ${
                          isShortage || isCancelled
                            ? "text-[#DC2626]"
                            : inv?.is_dispatched
                            ? "text-[#059669]"
                            : "text-[#D97706]"
                        }`}
                      >
                        {inv ? `${inv.invoice_number} (${inv.status})` : order.status}
                      </div>
                    </div>
                  </div>

                  {/* Lines vs Live Stock */}
                  <div className="overflow-x-auto rounded-lg border border-[#E7E5E4]">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead>
                        <tr className="border-b border-[#E7E5E4] bg-[#FAF9F6] font-semibold text-[#57534E]">
                          <th className="px-3 py-2">{tr("Snack SKU", lang)}</th>
                          <th className="px-3 py-2 text-right">{tr("Requested Qty", lang)}</th>
                          <th className="px-3 py-2 text-right">{tr("Live FG Stock", lang)}</th>
                          <th className="px-3 py-2 text-right">{tr("Delta", lang)}</th>
                          <th className="px-3 py-2 text-right">{tr("Rate", lang)}</th>
                          <th className="px-3 py-2 text-right">{tr("Line Total", lang)}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E7E5E4]">
                        {order.lines.map((line) => {
                          const stockItem = liveStock.find((s) => s.item_id === line.item_id);
                          const avail = Number(stockItem?.qty_display ?? line.available_qty ?? 0);
                          const delta = avail - Number(line.ordered_qty);
                          return (
                            <tr key={line.id}>
                              <td className="px-3 py-2.5 font-semibold text-[#1C1917]">{tr(line.item_name, lang)}</td>
                              <td className="px-3 py-2.5 text-right font-mono font-bold tabular-nums">
                                {isEditing ? (
                                  <input
                                    type="number"
                                    min="1"
                                    value={editLines[line.id]?.qty ?? line.ordered_qty}
                                    onChange={(e) =>
                                      setEditLines((p) => ({ ...p, [line.id]: { ...p[line.id], qty: e.target.value } }))
                                    }
                                    className="w-20 rounded border border-[#D97706] px-2 py-1 text-right font-mono text-xs font-bold"
                                  />
                                ) : (
                                  `${Number(line.ordered_qty).toFixed(0)} pkt`
                                )}
                              </td>
                              <td className="px-3 py-2.5 text-right font-mono font-semibold tabular-nums text-[#1C1917]">
                                {avail.toFixed(0)} pkt
                              </td>
                              <td
                                className={`px-3 py-2.5 text-right font-mono font-bold tabular-nums ${
                                  inv?.is_dispatched ? "text-[#059669]" : delta < 0 ? "text-[#DC2626]" : "text-[#059669]"
                                }`}
                              >
                                {inv?.is_dispatched
                                  ? tr("Dispatched", lang)
                                  : delta < 0
                                  ? `${delta.toFixed(0)} ${tr("SHORT", lang)}`
                                  : `+${delta.toFixed(0)}`}
                              </td>
                              <td className="px-3 py-2.5 text-right font-mono tabular-nums text-[#57534E]">
                                {isEditing ? (
                                  <input
                                    type="number"
                                    step="any"
                                    value={editLines[line.id]?.price ?? line.unit_price}
                                    onChange={(e) =>
                                      setEditLines((p) => ({ ...p, [line.id]: { ...p[line.id], price: e.target.value } }))
                                    }
                                    className="w-20 rounded border border-[#D97706] px-2 py-1 text-right font-mono text-xs"
                                  />
                                ) : (
                                  formatINR(Number(line.unit_price))
                                )}
                              </td>
                              <td className="px-3 py-2.5 text-right font-mono font-semibold tabular-nums text-[#1C1917]">
                                {formatINR(Number(line.line_total))}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>

                  {isRejecting && (
                    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-red-200 bg-red-50/70 p-3 text-xs">
                      <input
                        type="text"
                        value={rejectReason}
                        onChange={(e) => setRejectReason(e.target.value)}
                        placeholder={tr("Rejection reason (min 3 chars)", lang)}
                        className="min-w-[200px] flex-1 rounded-lg border border-red-300 bg-white px-3 py-1.5"
                      />
                      <button
                        type="button"
                        onClick={() => handleRejectOrder(order.id)}
                        className="rounded-lg bg-[#DC2626] px-3 py-1.5 font-bold text-white"
                      >
                        {tr("Confirm Reject", lang)}
                      </button>
                      <button type="button" onClick={() => setRejectingOrderId(null)} className="text-[#57534E] hover:underline">
                        {tr("Cancel", lang)}
                      </button>
                    </div>
                  )}

                  {/* Actions */}
                  {!isCancelled && (
                    <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                      {order.gst_preview && (
                        <div className="font-mono text-xs text-[#57534E]">
                          {tr("Taxable", lang)} {formatINR(Number(order.gst_preview.taxable_amount))} +{" "}
                          {order.gst_preview.is_intra_state
                            ? `CGST ${formatINR(Number(order.gst_preview.cgst_amount))} + SGST ${formatINR(
                                Number(order.gst_preview.sgst_amount)
                              )}`
                            : `IGST ${formatINR(Number(order.gst_preview.igst_amount))}`}
                        </div>
                      )}

                      <div className="flex flex-wrap items-center gap-2">
                        {isEditable && !isEditing && (
                          <>
                            <button
                              type="button"
                              onClick={() => startEditOrder(order)}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-[#E7E5E4] bg-white px-3 py-1.5 text-xs font-semibold text-[#57534E] hover:bg-stone-100"
                            >
                              <Edit3 className="h-3.5 w-3.5" />
                              {tr("Edit Qty", lang)}
                            </button>
                            <button
                              type="button"
                              onClick={() => handleCheckAvailability(order.id)}
                              disabled={loadingMap[order.id]}
                              className="rounded-lg border border-[#E7E5E4] bg-white px-3 py-1.5 text-xs font-semibold text-[#57534E] hover:bg-stone-100"
                            >
                              {tr("Check Stock", lang)}
                            </button>
                            {isShortage && (
                              <button
                                type="button"
                                onClick={() => handlePartialFulfill(order.id)}
                                disabled={loadingMap[order.id]}
                                className="rounded-lg bg-[#D97706] px-3.5 py-1.5 text-xs font-bold text-white hover:bg-[#B45309]"
                              >
                                {tr("Partial Fulfill Available", lang)}
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => handleApprove(order.id)}
                              disabled={loadingMap[order.id]}
                              className="inline-flex items-center gap-1.5 rounded-lg bg-[#059669] px-3.5 py-1.5 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                            >
                              <Check className="h-3.5 w-3.5" />
                              {loadingMap[order.id] ? tr("Posting...", lang) : tr("Approve & Post GST Invoice", lang)}
                            </button>
                            <button
                              type="button"
                              onClick={() => setRejectingOrderId(order.id)}
                              className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-white px-3 py-1.5 text-xs font-semibold text-[#DC2626] hover:bg-red-50"
                            >
                              <XCircle className="h-3.5 w-3.5" />
                              {tr("Reject", lang)}
                            </button>
                          </>
                        )}

                        {isEditing && (
                          <>
                            <button
                              type="button"
                              onClick={() => setEditingOrderId(null)}
                              className="rounded-lg border border-[#E7E5E4] px-3 py-1.5 text-xs font-semibold text-[#57534E]"
                            >
                              {tr("Cancel", lang)}
                            </button>
                            <button
                              type="button"
                              onClick={() => saveOrderEdit(order)}
                              className="rounded-lg bg-[#D97706] px-3.5 py-1.5 text-xs font-bold text-white hover:bg-[#B45309]"
                            >
                              {tr("Save Changes", lang)}
                            </button>
                          </>
                        )}

                        {inv && (
                          <>
                            <button
                              type="button"
                              onClick={() => setViewInvoice(inv)}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3 py-1.5 text-xs font-semibold text-[#1C1917] hover:bg-stone-100"
                            >
                              <Receipt className="h-3.5 w-3.5 text-[#D97706]" />
                              {tr("View", lang)} {inv.invoice_number}
                            </button>
                            {!inv.is_dispatched && inv.status !== "CANCELLED_BY_CN" && (
                              <button
                                type="button"
                                onClick={() => setDispatchTarget(inv)}
                                className="inline-flex items-center gap-1.5 rounded-lg bg-[#1C1917] px-3.5 py-1.5 text-xs font-bold text-white hover:bg-stone-800"
                              >
                                <Truck className="h-3.5 w-3.5" />
                                {tr("FEFO Dispatch", lang)}
                              </button>
                            )}
                          </>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}

      {/* TAB 2: GST INVOICES & DISPATCH */}
      {adminTab === "invoices" && (
        <div className="overflow-hidden rounded-xl border border-[#E7E5E4] bg-white">
          {invoices.length === 0 ? (
            <div className="p-10 text-center">
              <Receipt className="mx-auto h-9 w-9 text-[#D97706]" />
              <h2 className="font-display mt-3 text-lg font-bold text-[#1C1917]">
                {tr("No GST Invoices Posted Yet", lang)}
              </h2>
              <p className="mt-1 text-sm text-[#57534E]">
                {tr("Approve a field order to issue sequential GST tax invoices.", lang)}
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-[#E7E5E4] bg-[#FAF9F6] text-xs font-semibold text-[#57534E]">
                    <th className="px-4 py-3">{tr("Invoice No", lang)}</th>
                    <th className="px-4 py-3">{tr("Customer", lang)}</th>
                    <th className="px-4 py-3 text-right">{tr("Taxable", lang)}</th>
                    <th className="px-4 py-3 text-right">{tr("GST Split", lang)}</th>
                    <th className="px-4 py-3 text-right">{tr("Grand Total", lang)}</th>
                    <th className="px-4 py-3 text-right">{tr("Outstanding", lang)}</th>
                    <th className="px-4 py-3">{tr("Status", lang)}</th>
                    <th className="px-4 py-3 text-right">{tr("Actions", lang)}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E7E5E4] text-sm">
                  {invoices.map((inv) => (
                    <tr key={inv.id} className="hover:bg-stone-50/70">
                      <td className="px-4 py-3">
                        <button
                          type="button"
                          onClick={() => setViewInvoice(inv)}
                          className="font-mono font-bold text-[#D97706] underline underline-offset-2 hover:text-[#B45309]"
                        >
                          {inv.invoice_number}
                        </button>
                        <div className="font-mono text-xs text-[#78716C]">{inv.invoice_date ?? ""}</div>
                      </td>
                      <td className="px-4 py-3 font-semibold text-[#1C1917]">{inv.customer_name ?? tr("Customer", lang)}</td>
                      <td className="px-4 py-3 text-right font-mono tabular-nums">{formatINR(Number(inv.taxable_amount ?? 0))}</td>
                      <td className="px-4 py-3 text-right font-mono text-xs tabular-nums text-[#57534E]">
                        {Number(inv.igst_amount ?? 0) > 0
                          ? `IGST ${formatINR(Number(inv.igst_amount))}`
                          : `C ${formatINR(Number(inv.cgst_amount ?? 0))} / S ${formatINR(Number(inv.sgst_amount ?? 0))}`}
                      </td>
                      <td className="px-4 py-3 text-right font-mono font-bold tabular-nums text-[#1C1917]">
                        {formatINR(Number(inv.grand_total))}
                      </td>
                      <td
                        className={`px-4 py-3 text-right font-mono font-bold tabular-nums ${
                          Number(inv.balance_due) > 0 ? "text-[#D97706]" : "text-[#059669]"
                        }`}
                      >
                        {formatINR(Number(inv.balance_due))}
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-mono text-xs font-bold text-[#1C1917]">{inv.status}</div>
                        <div className={`text-[11px] font-medium ${inv.is_dispatched ? "text-[#059669]" : "text-[#78716C]"}`}>
                          {inv.is_dispatched ? tr("Dispatched", lang) : tr("Pending Dispatch", lang)}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => handleDownloadPdf(inv)}
                            className="inline-flex items-center gap-1 rounded-lg border border-[#E7E5E4] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#1C1917] hover:bg-stone-100"
                          >
                            <FileDown className="h-3.5 w-3.5 text-[#D97706]" />
                            PDF
                          </button>
                          <button
                            type="button"
                            onClick={() => setViewInvoice(inv)}
                            className="rounded-lg border border-[#E7E5E4] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#1C1917] hover:bg-stone-100"
                          >
                            {tr("Print View", lang)}
                          </button>
                          {!inv.is_dispatched && inv.status !== "CANCELLED_BY_CN" && (
                            <button
                              type="button"
                              onClick={() => setDispatchTarget(inv)}
                              className="rounded-lg bg-[#1C1917] px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-stone-800"
                            >
                              {tr("Dispatch", lang)}
                            </button>
                          )}
                          {Number(inv.balance_due) > 0 && inv.status !== "CANCELLED_BY_CN" && (
                            <button
                              type="button"
                              onClick={() => {
                                setPaymentTarget(inv);
                                setPayAmount(String(Number(inv.balance_due)));
                                setPayRef(`UPI-${Date.now().toString().slice(-6)}`);
                              }}
                              className="rounded-lg bg-[#059669] px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                            >
                              {tr("Record Payment", lang)}
                            </button>
                          )}
                          {inv.status !== "CANCELLED_BY_CN" && (
                            <button
                              type="button"
                              onClick={() => setCreditTarget(inv)}
                              className="rounded-lg border border-amber-300 bg-amber-50/70 px-2.5 py-1.5 text-xs font-semibold text-[#B45309] hover:bg-amber-100"
                            >
                              {tr("Credit Note", lang)}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: PAYMENTS & DISPATCHES */}
      {adminTab === "payments" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <div className="space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-5">
            <h2 className="font-display text-base font-bold text-[#1C1917]">
              {tr("Invoices & Collection Status", lang)}
            </h2>
            <div className="divide-y divide-[#E7E5E4]">
              {invoices.length === 0 ? (
                <p className="py-6 text-center text-xs text-[#78716C]">{tr("No invoices yet.", lang)}</p>
              ) : (
                invoices.map((inv) => (
                  <div key={inv.id} className="flex items-center justify-between gap-3 py-3 text-xs">
                    <div>
                      <div className="font-mono font-bold text-[#1C1917]">
                        {inv.invoice_number} · {inv.customer_name}
                      </div>
                      <div className="font-mono text-[#57534E]">
                        {tr("Total", lang)} {formatINR(Number(inv.grand_total))} · {tr("Paid", lang)} {formatINR(Number(inv.amount_paid))}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span
                        className={`font-mono font-bold ${
                          Number(inv.balance_due) > 0 ? "text-[#D97706]" : "text-[#059669]"
                        }`}
                      >
                        {tr("Due", lang)} {formatINR(Number(inv.balance_due))}
                      </span>
                      {Number(inv.balance_due) > 0 && inv.status !== "CANCELLED_BY_CN" && (
                        <button
                          type="button"
                          onClick={() => {
                            setPaymentTarget(inv);
                            setPayAmount(String(Number(inv.balance_due)));
                            setPayRef(`NEFT-${Date.now().toString().slice(-6)}`);
                          }}
                          className="rounded-lg bg-[#059669] px-2.5 py-1 font-bold text-white"
                        >
                          {tr("Collect", lang)}
                        </button>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-5">
            <h2 className="font-display text-base font-bold text-[#1C1917]">
              {tr("FEFO Dispatch Log", lang)} ({dispatches.length})
            </h2>
            <div className="divide-y divide-[#E7E5E4]">
              {dispatches.length === 0 ? (
                <p className="py-6 text-center text-xs text-[#78716C]">{tr("No FEFO dispatches recorded yet.", lang)}</p>
              ) : (
                dispatches.map((d, idx) => (
                  <div key={String(d.id ?? idx)} className="flex items-center justify-between gap-3 py-3 text-xs">
                    <div>
                      <div className="font-mono font-bold text-[#1C1917]">{String(d.vehicle_number ?? tr("Vehicle", lang))}</div>
                      <div className="text-[#57534E]">
                        {tr("Driver", lang)}: {String(d.driver_name ?? "—")} · {String(d.dispatch_date ?? "")}
                      </div>
                    </div>
                    <span className="font-mono text-[11px] font-semibold text-[#059669]">{tr("Dispatched", lang)}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 4: FOOD-SAFETY TRACEABILITY & IMMUTABLE AUDIT LOG */}
      {adminTab === "traceability" && (
        <div className="space-y-6">
          <div className="space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-6">
            <div>
              <h2 className="font-display text-base font-bold text-[#1C1917]">
                {tr("Food-Safety Batch Recall Traceability", lang)}
              </h2>
              <p className="text-xs text-[#78716C]">
                {tr("Trace consumed raw material lots backward and customer GST dispatches forward by Batch Code.", lang)}
              </p>
            </div>
            <div className="flex gap-2">
              <input
                value={traceCode}
                onChange={(e) => setTraceCode(e.target.value)}
                placeholder={tr("Enter batch code (e.g. BAT-FG-MURUKKU-...)", lang)}
                className="flex-1 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3.5 py-2 font-mono text-xs focus:outline-none focus:ring-2 focus:ring-[#D97706]"
              />
              <button
                type="button"
                onClick={handleTraceability}
                className="rounded-lg bg-[#D97706] px-4 py-2 text-xs font-bold text-white hover:bg-[#B45309]"
              >
                {tr("Trace Batch", lang)}
              </button>
            </div>

            {traceError && <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-[#DC2626]">{traceError}</div>}

            {traceData && (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-4 py-2.5 text-xs">
                  <div className="font-mono font-bold text-[#1C1917]">
                    {tr(String(traceData.product_name ?? ""), lang)} ({String(traceData.batch_code ?? "")})
                  </div>
                  <div className="font-mono text-[#57534E]">
                    {tr("Produced", lang)}: {Number(traceData.total_packets_produced ?? 0).toFixed(0)} {tr("pkts", lang)} · {tr("Mfg", lang)}{" "}
                    {String(traceData.manufacturing_date ?? "—")}
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                  <div className="space-y-2 rounded-xl border border-[#E7E5E4] bg-[#FAF9F6] p-4">
                    <div className="text-xs font-bold text-[#92400E]">
                      {tr("Upstream Raw Materials Consumed", lang)} ({traceIngredients.length})
                    </div>
                    {traceIngredients.map((ing, i) => (
                      <div key={i} className="flex items-center justify-between rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 text-xs">
                        <div>
                          <div className="font-semibold text-[#1C1917]">{tr(String(ing.name ?? ing.sku), lang)}</div>
                          <div className="font-mono text-[10px] text-[#78716C]">
                            {String(ing.sku ?? "")} · ₹{Number(ing.unit_cost_base ?? 0).toFixed(4)}/{String(ing.base_unit ?? "g")}
                          </div>
                        </div>
                        <span className="font-mono font-bold tabular-nums text-[#1C1917]">
                          {Number(ing.qty_consumed_base ?? 0).toFixed(2)} {String(ing.base_unit ?? "")}
                        </span>
                      </div>
                    ))}
                  </div>

                  <div className="space-y-2 rounded-xl border border-[#E7E5E4] bg-[#FAF9F6] p-4">
                    <div className="text-xs font-bold text-[#059669]">
                      {tr("Downstream Customer Dispatches", lang)} ({traceCustomers.length})
                    </div>
                    {traceCustomers.length === 0 ? (
                      <p className="text-xs text-[#78716C]">{tr("Batch has not been dispatched yet.", lang)}</p>
                    ) : (
                      traceCustomers.map((dc, i) => (
                        <div key={i} className="flex items-center justify-between rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 text-xs">
                          <div>
                            <div className="font-semibold text-[#1C1917]">
                              {String(dc.customer_name ?? "")} ({String(dc.customer_state_code ?? "")})
                            </div>
                            <div className="font-mono text-[10px] text-[#78716C]">
                              {String(dc.invoice_number ?? "")} · {String(dc.dispatch_date ?? "")}
                            </div>
                          </div>
                          <span className="font-mono font-bold tabular-nums text-[#059669]">
                            {Number(dc.qty_received_packets ?? 0).toFixed(0)} {tr("pkts", lang)}
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Audit Trail Table */}
          <div className="overflow-hidden rounded-xl border border-[#E7E5E4] bg-white">
            <div className="border-b border-[#E7E5E4] px-5 py-3.5">
              <h2 className="font-display text-sm font-bold text-[#1C1917]">
                {tr("Immutable Audit Trail", lang)} ({auditLogs.length})
              </h2>
            </div>
            <div className="max-h-[50vh] overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="sticky top-0 border-b border-[#E7E5E4] bg-[#FAF9F6] text-[#57534E]">
                  <tr>
                    {auditCols.map((c) => (
                      <th key={c} className="whitespace-nowrap px-3.5 py-2.5 font-semibold">
                        {c.replace(/_/g, " ")}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E7E5E4]">
                  {auditLogs.slice(0, 80).map((row, i) => (
                    <tr key={i} className="hover:bg-stone-50/70">
                      {auditCols.map((c) => (
                        <td key={c} className="max-w-[220px] truncate whitespace-nowrap px-3.5 py-2 font-mono text-[11px] text-[#1C1917]">
                          {row[c] !== null && row[c] !== undefined
                            ? typeof row[c] === "object"
                              ? JSON.stringify(row[c])
                              : String(row[c])
                            : "—"}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 5: MASTER DATA & USERS */}
      {adminTab === "masters" && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <div className="rounded-xl border border-[#E7E5E4] bg-white p-4">
              <div className="text-xs text-[#78716C]">{tr("Items (RM/Pkg/FG)", lang)}</div>
              <div className="mt-1 font-mono text-2xl font-bold text-[#1C1917]">{items.length}</div>
            </div>
            <div className="rounded-xl border border-[#E7E5E4] bg-white p-4">
              <div className="text-xs text-[#78716C]">{tr("Pack Variants", lang)}</div>
              <div className="mt-1 font-mono text-2xl font-bold text-[#1C1917]">{variants.length}</div>
            </div>
            <div className="rounded-xl border border-[#E7E5E4] bg-white p-4">
              <div className="text-xs text-[#78716C]">{tr("Customers / Suppliers", lang)}</div>
              <div className="mt-1 font-mono text-2xl font-bold text-[#1C1917]">
                {customers.length} / {suppliers.length}
              </div>
            </div>
            <div className="rounded-xl border border-[#E7E5E4] bg-white p-4">
              <div className="text-xs text-[#78716C]">{tr("Active BOM Recipes", lang)}</div>
              <div className="mt-1 font-mono text-2xl font-bold text-[#1C1917]">{bomsCount}</div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <form onSubmit={handleQuickAddCustomer} className="space-y-2.5 rounded-xl border border-[#E7E5E4] bg-white p-4 text-xs">
              <h3 className="font-display font-bold text-[#1C1917]">{tr("+ Quick Add Customer", lang)}</h3>
              <input
                value={custName}
                onChange={(e) => setCustName(e.target.value)}
                required
                placeholder={tr("Customer Name", lang)}
                className="w-full rounded-lg border border-[#E7E5E4] px-3 py-1.5"
              />
              <select
                value={custState}
                onChange={(e) => setCustState(e.target.value)}
                className="w-full rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3 py-1.5"
              >
                <option value="TN">TN (Tamil Nadu - CGST/SGST)</option>
                <option value="KA">KA (Karnataka - IGST)</option>
                <option value="KL">KL (Kerala - IGST)</option>
                <option value="MH">MH (Maharashtra - IGST)</option>
              </select>
              <button type="submit" className="w-full rounded-lg bg-[#D97706] py-2 font-bold text-white hover:bg-[#B45309]">
                {tr("Add Customer", lang)}
              </button>
            </form>

            <form onSubmit={handleQuickAddSupplier} className="space-y-2.5 rounded-xl border border-[#E7E5E4] bg-white p-4 text-xs">
              <h3 className="font-display font-bold text-[#1C1917]">{tr("+ Quick Add Supplier", lang)}</h3>
              <input
                value={supName}
                onChange={(e) => setSupName(e.target.value)}
                required
                placeholder={tr("Supplier Name", lang)}
                className="w-full rounded-lg border border-[#E7E5E4] px-3 py-1.5"
              />
              <button type="submit" className="w-full rounded-lg bg-[#D97706] py-2 font-bold text-white hover:bg-[#B45309]">
                {tr("Add Supplier", lang)}
              </button>
            </form>

            <form onSubmit={handleQuickAddItem} className="space-y-2.5 rounded-xl border border-[#E7E5E4] bg-white p-4 text-xs">
              <h3 className="font-display font-bold text-[#1C1917]">{tr("+ Quick Add Item / Variant", lang)}</h3>
              <input
                value={itemSku}
                onChange={(e) => setItemSku(e.target.value)}
                required
                placeholder="SKU (e.g. FG-MIXTURE-200)"
                className="w-full rounded-lg border border-[#E7E5E4] px-3 py-1.5 font-mono"
              />
              <input
                value={itemName}
                onChange={(e) => setItemName(e.target.value)}
                required
                placeholder={tr("Item Name", lang)}
                className="w-full rounded-lg border border-[#E7E5E4] px-3 py-1.5"
              />
              <div className="flex gap-2">
                <select
                  value={itemType}
                  onChange={(e) => setItemType(e.target.value as "RAW_MATERIAL" | "PACKAGING" | "FINISHED_GOOD")}
                  className="flex-1 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-2 py-1.5"
                >
                  <option value="FINISHED_GOOD">{tr("Finished Good", lang)}</option>
                  <option value="RAW_MATERIAL">{tr("Raw Material", lang)}</option>
                  <option value="PACKAGING">{tr("Packaging", lang)}</option>
                </select>
                <select
                  value={itemUnit}
                  onChange={(e) => setItemUnit(e.target.value)}
                  className="w-20 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-2 py-1.5"
                >
                  <option value="pkt">pkt</option>
                  <option value="kg">kg</option>
                  <option value="L">L</option>
                  <option value="pcs">pcs</option>
                </select>
              </div>
              <button type="submit" className="w-full rounded-lg bg-[#D97706] py-2 font-bold text-white hover:bg-[#B45309]">
                {tr("Create Item", lang)}
              </button>
            </form>
          </div>

          {/* Operator User Management */}
          <div className="space-y-3 rounded-xl border border-[#E7E5E4] bg-white p-5">
            <div className="flex items-center justify-between">
              <h3 className="font-display text-sm font-bold text-[#1C1917]">
                {tr("Operator Accounts", lang)} ({users.length})
              </h3>
              <button
                type="button"
                onClick={() => setShowCreateUser((v) => !v)}
                className="rounded-lg bg-[#1C1917] px-3 py-1.5 text-xs font-bold text-white"
              >
                {showCreateUser ? tr("Cancel", lang) : tr("+ Create Operator", lang)}
              </button>
            </div>

            {showCreateUser && (
              <form onSubmit={handleCreateUser} className="grid grid-cols-1 gap-2.5 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] p-4 text-xs sm:grid-cols-3">
                <input
                  value={newUsername}
                  onChange={(e) => setNewUsername(e.target.value)}
                  required
                  placeholder={tr("Username", lang)}
                  className="rounded-lg border border-[#E7E5E4] bg-white px-3 py-1.5"
                />
                <input
                  value={newFullName}
                  onChange={(e) => setNewFullName(e.target.value)}
                  required
                  placeholder={tr("Full Name", lang)}
                  className="rounded-lg border border-[#E7E5E4] bg-white px-3 py-1.5"
                />
                <input
                  type="email"
                  value={newEmail}
                  onChange={(e) => setNewEmail(e.target.value)}
                  required
                  placeholder="operator@factoryflow.in"
                  className="rounded-lg border border-[#E7E5E4] bg-white px-3 py-1.5"
                />
                <input
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  required
                  placeholder="Password (min 8 chars)"
                  className="rounded-lg border border-[#E7E5E4] bg-white px-3 py-1.5"
                />
                <select
                  value={newRole}
                  onChange={(e) => setNewRole(e.target.value)}
                  className="rounded-lg border border-[#E7E5E4] bg-white px-3 py-1.5"
                >
                  {["SALESMAN", "ADMIN", "PRODUCTION", "AUDITOR", "OWNER"].map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
                <button type="submit" className="rounded-lg bg-[#D97706] font-bold text-white hover:bg-[#B45309]">
                  {tr("Save Operator", lang)}
                </button>
              </form>
            )}

            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E7E5E4] bg-[#FAF9F6] text-[#57534E]">
                    <th className="px-3 py-2.5">{tr("Name", lang)}</th>
                    <th className="px-3 py-2.5">{tr("Username", lang)}</th>
                    <th className="px-3 py-2.5">{tr("Role", lang)}</th>
                    <th className="px-3 py-2.5">{tr("Status", lang)}</th>
                    <th className="px-3 py-2.5 text-right">{tr("Action", lang)}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E7E5E4]">
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td className="px-3 py-2 font-semibold text-[#1C1917]">{u.full_name}</td>
                      <td className="px-3 py-2 font-mono text-[#57534E]">{u.username}</td>
                      <td className="px-3 py-2 font-mono font-bold text-[#D97706]">{u.role}</td>
                      <td className="px-3 py-2 font-semibold">{u.is_active ? tr("Active", lang) : tr("Inactive", lang)}</td>
                      <td className="px-3 py-2 text-right">
                        <button
                          type="button"
                          onClick={() => toggleUserActive(u.id).then(loadAll)}
                          className="rounded border border-[#E7E5E4] px-2.5 py-1 text-[11px] font-semibold hover:bg-stone-100"
                        >
                          {u.is_active ? tr("Deactivate", lang) : tr("Activate", lang)}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Stock Equation Summary */}
          <div className="overflow-hidden rounded-xl border border-[#E7E5E4] bg-white">
            <div className="border-b border-[#E7E5E4] px-5 py-3.5">
              <h3 className="font-display text-sm font-bold text-[#1C1917]">
                {tr("Stock Equation Summary (Opening + Receipts − Issues + Adj = Closing)", lang)}
              </h3>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E7E5E4] bg-[#FAF9F6] text-[#57534E]">
                    <th className="px-3 py-2.5">{tr("Item", lang)}</th>
                    <th className="px-3 py-2.5 text-right">{tr("Opening", lang)}</th>
                    <th className="px-3 py-2.5 text-right">{tr("Closing", lang)}</th>
                    <th className="px-3 py-2.5 text-right">{tr("FIFO Value", lang)}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E7E5E4]">
                  {stockSummary.map((r) => (
                    <tr key={r.item_id}>
                      <td className="px-3 py-2 font-semibold text-[#1C1917]">
                        {tr(r.name, lang)} <span className="font-mono text-[#78716C]">({r.sku})</span>
                      </td>
                      <td className="px-3 py-2 text-right font-mono tabular-nums">
                        {Number(r.opening_qty_display).toFixed(2)} {r.display_unit}
                      </td>
                      <td className="px-3 py-2 text-right font-mono font-bold tabular-nums">
                        {Number(r.closing_qty_display).toFixed(2)} {r.display_unit}
                      </td>
                      <td className="px-3 py-2 text-right font-mono font-semibold tabular-nums">
                        {formatINR(Number(r.valuation))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 1: PRINT-READY GST TAX INVOICE */}
      {viewInvoice && (
        <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-stone-900/50 p-4">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="gst-inv-modal-title"
            className="my-8 w-full max-w-2xl overflow-hidden rounded-xl border border-[#E7E5E4] bg-white shadow-2xl"
          >
            <div className="no-print flex items-center justify-between border-b border-[#E7E5E4] bg-[#FAF9F6] px-6 py-3.5">
              <div className="font-display text-sm font-bold text-[#1C1917]">
                {tr("GST Tax Invoice", lang)} · {viewInvoice.invoice_number}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleDownloadPdf(viewInvoice)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[#E7E5E4] bg-white px-3 py-1.5 text-xs font-semibold text-[#1C1917] hover:bg-stone-100"
                >
                  <FileDown className="h-3.5 w-3.5" />
                  {tr("Download PDF", lang)}
                </button>
                <button
                  type="button"
                  onClick={() => window.print()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#D97706] px-3.5 py-1.5 text-xs font-bold text-white hover:bg-[#B45309]"
                >
                  <Printer className="h-3.5 w-3.5" />
                  {tr("Print", lang)}
                </button>
                <button
                  type="button"
                  onClick={() => setViewInvoice(null)}
                  aria-label="Close invoice preview"
                  className="rounded-lg p-1.5 text-[#57534E] hover:bg-stone-200"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            <div id="printable-gst-invoice" className="space-y-5 p-6 text-sm sm:p-8">
              <div className="flex flex-col justify-between gap-4 border-b border-[#E7E5E4] pb-4 sm:flex-row">
                <div>
                  <div className="font-mono text-[11px] font-bold uppercase tracking-wider text-[#D97706]">
                    {tr("Tax Invoice (Rule 46 CGST Rules)", lang)}
                  </div>
                  <h2 id="gst-inv-modal-title" className="font-display mt-0.5 text-xl font-bold text-[#1C1917]">
                    {tr("FactoryFlow Snacks Private Limited", lang)}
                  </h2>
                  <div className="mt-1 font-mono text-xs text-[#57534E]">
                    {tr("Coimbatore, Tamil Nadu · GSTIN: 33AAAAA0000A1Z5", lang)}
                  </div>
                </div>
                <div className="space-y-1 font-mono text-xs sm:text-right">
                  <div className="text-base font-bold text-[#1C1917]">{viewInvoice.invoice_number}</div>
                  <div className="text-[#57534E]">
                    {tr("Customer", lang)}: {viewInvoice.customer_name}
                  </div>
                  <div className="text-[#57534E]">
                    {tr("Date", lang)}: {viewInvoice.invoice_date ?? "—"}
                  </div>
                </div>
              </div>

              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E7E5E4] bg-[#FAF9F6] text-[#57534E]">
                    <th className="px-3 py-2">{tr("Item", lang)}</th>
                    <th className="px-3 py-2 text-right">{tr("Qty", lang)}</th>
                    <th className="px-3 py-2 text-right">{tr("Rate", lang)}</th>
                    <th className="px-3 py-2 text-right">{tr("Taxable", lang)}</th>
                    <th className="px-3 py-2 text-right">{tr("Total", lang)}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E7E5E4]">
                  {viewInvoice.lines?.map((ln) => (
                    <tr key={ln.id}>
                      <td className="px-3 py-2 font-semibold text-[#1C1917]">{tr(ln.item_name, lang)}</td>
                      <td className="px-3 py-2 text-right font-mono tabular-nums">{Number(ln.qty).toFixed(0)}</td>
                      <td className="px-3 py-2 text-right font-mono tabular-nums">{formatINR(Number(ln.unit_price))}</td>
                      <td className="px-3 py-2 text-right font-mono tabular-nums">{formatINR(Number(ln.taxable_amount))}</td>
                      <td className="px-3 py-2 text-right font-mono font-bold tabular-nums">{formatINR(Number(ln.line_total))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <div className="ml-auto max-w-xs space-y-1.5 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] p-4 font-mono text-xs">
                <div className="flex justify-between">
                  <span>{tr("Taxable Value", lang)}</span>
                  <span>{formatINR(Number(viewInvoice.taxable_amount ?? 0))}</span>
                </div>
                {Number(viewInvoice.igst_amount ?? 0) > 0 ? (
                  <div className="flex justify-between">
                    <span>IGST (5%)</span>
                    <span>{formatINR(Number(viewInvoice.igst_amount))}</span>
                  </div>
                ) : (
                  <>
                    <div className="flex justify-between">
                      <span>CGST (2.5%)</span>
                      <span>{formatINR(Number(viewInvoice.cgst_amount ?? 0))}</span>
                    </div>
                    <div className="flex justify-between">
                      <span>SGST (2.5%)</span>
                      <span>{formatINR(Number(viewInvoice.sgst_amount ?? 0))}</span>
                    </div>
                  </>
                )}
                <div className="flex justify-between border-t border-[#E7E5E4] pt-2 text-sm font-bold text-[#1C1917]">
                  <span>{tr("Grand Total", lang)}</span>
                  <span className="text-[#D97706]">{formatINR(Number(viewInvoice.grand_total))}</span>
                </div>
                <div className="flex justify-between text-[#059669]">
                  <span>{tr("Paid", lang)}</span>
                  <span>{formatINR(Number(viewInvoice.amount_paid))}</span>
                </div>
                <div className="flex justify-between font-bold text-[#1C1917]">
                  <span>{tr("Balance Due", lang)}</span>
                  <span>{formatINR(Number(viewInvoice.balance_due))}</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 2: FEFO DISPATCH */}
      {dispatchTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/40 p-4">
          <form
            onSubmit={submitDispatch}
            role="dialog"
            aria-modal="true"
            className="w-full max-w-md space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-6 shadow-xl"
          >
            <h2 className="font-display text-lg font-bold text-[#1C1917]">
              {tr("FEFO Dispatch", lang)} · {dispatchTarget.invoice_number}
            </h2>
            <p className="text-xs text-[#57534E]">
              {tr("Allocates earliest-expiry finished good FIFO layers and records delivery vehicle.", lang)}
            </p>
            <div>
              <label className="mb-1 block text-xs font-semibold text-[#57534E]">{tr("Vehicle Number", lang)}</label>
              <input
                value={vehicleNo}
                onChange={(e) => setVehicleNo(e.target.value)}
                required
                className="w-full rounded-lg border border-[#E7E5E4] px-3 py-2 font-mono text-xs"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-[#57534E]">{tr("Driver Name", lang)}</label>
              <input
                value={driverName}
                onChange={(e) => setDriverName(e.target.value)}
                required
                className="w-full rounded-lg border border-[#E7E5E4] px-3 py-2 text-xs"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setDispatchTarget(null)}
                className="rounded-lg border border-[#E7E5E4] px-4 py-2 text-xs font-semibold text-[#57534E]"
              >
                {tr("Cancel", lang)}
              </button>
              <button type="submit" className="rounded-lg bg-[#D97706] px-4 py-2 text-xs font-bold text-white hover:bg-[#B45309]">
                {tr("Confirm FEFO Dispatch", lang)}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* MODAL 3: PAYMENT RECEIPT */}
      {paymentTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/40 p-4">
          <form
            onSubmit={submitPayment}
            role="dialog"
            aria-modal="true"
            className="w-full max-w-md space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-6 shadow-xl"
          >
            <h2 className="font-display text-lg font-bold text-[#1C1917]">
              {tr("Record Payment", lang)} · {paymentTarget.invoice_number}
            </h2>
            <div>
              <label className="mb-1 block text-xs font-semibold text-[#57534E]">
                {tr("Amount", lang)} ({tr("Balance Due", lang)}: {formatINR(Number(paymentTarget.balance_due))})
              </label>
              <input
                type="number"
                step="any"
                min="0.01"
                value={payAmount}
                onChange={(e) => setPayAmount(e.target.value)}
                required
                className="w-full rounded-lg border border-[#E7E5E4] px-3 py-2 font-mono text-sm font-bold tabular-nums"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs font-semibold text-[#57534E]">{tr("Mode", lang)}</label>
                <select
                  value={payMode}
                  onChange={(e) => setPayMode(e.target.value)}
                  className="w-full rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3 py-2 text-xs"
                >
                  <option value="UPI">UPI</option>
                  <option value="BANK_TRANSFER">{tr("Bank / NEFT", lang)}</option>
                  <option value="CASH">{tr("Cash", lang)}</option>
                  <option value="CHEQUE">{tr("Cheque", lang)}</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-[#57534E]">{tr("Reference #", lang)}</label>
                <input
                  value={payRef}
                  onChange={(e) => setPayRef(e.target.value)}
                  className="w-full rounded-lg border border-[#E7E5E4] px-3 py-2 font-mono text-xs"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPaymentTarget(null)}
                className="rounded-lg border border-[#E7E5E4] px-4 py-2 text-xs font-semibold text-[#57534E]"
              >
                {tr("Cancel", lang)}
              </button>
              <button type="submit" className="rounded-lg bg-[#059669] px-4 py-2 text-xs font-bold text-white hover:bg-emerald-700">
                {tr("Post Receipt", lang)}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* MODAL 4: CREDIT NOTE */}
      {creditTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/40 p-4">
          <form
            onSubmit={submitCreditNote}
            role="dialog"
            aria-modal="true"
            className="w-full max-w-md space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-6 shadow-xl"
          >
            <h2 className="font-display text-lg font-bold text-[#1C1917]">
              {tr("Issue Credit Note", lang)} · {creditTarget.invoice_number}
            </h2>
            <div>
              <label className="mb-1 block text-xs font-semibold text-[#57534E]">{tr("Return Condition", lang)}</label>
              <select
                value={cnCondition}
                onChange={(e) => setCnCondition(e.target.value)}
                className="w-full rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3 py-2 text-xs"
              >
                <option value="SALEABLE">{tr("Saleable Return (Restock to FIFO)", lang)}</option>
                <option value="DAMAGED">{tr("Damaged Goods (No Restock)", lang)}</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-[#57534E]">{tr("Reason", lang)}</label>
              <input
                value={cnReason}
                onChange={(e) => setCnReason(e.target.value)}
                required
                className="w-full rounded-lg border border-[#E7E5E4] px-3 py-2 text-xs"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setCreditTarget(null)}
                className="rounded-lg border border-[#E7E5E4] px-4 py-2 text-xs font-semibold text-[#57534E]"
              >
                {tr("Cancel", lang)}
              </button>
              <button type="submit" className="rounded-lg bg-[#D97706] px-4 py-2 text-xs font-bold text-white hover:bg-[#B45309]">
                {tr("Issue Credit Note", lang)}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
