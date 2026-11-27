import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Package,
  RefreshCw,
  TrendingUp,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  getInventorySummary,
  getInvoices,
  getOwnerDashboard,
  getProductionRuns,
  getVariants,
  type Lang,
  type StockSummaryItem,
  type VariantRecord,
} from "../lib/api";
import { useErpShell } from "../context/ErpShellContext";
import { tr } from "../lib/i18n";

interface RunCostItem {
  id: string;
  batch_code?: string;
  variant_name?: string;
  good_output_packets: number;
  cost_per_packet: number;
  selling_price: number;
  gross_margin_pct: number;
  labour_cost: number;
  overhead_cost: number;
  cost_breakdown?: {
    raw_materials_cost: number;
    pouches_cost: number;
    cartons_cost: number;
    labour_cost: number;
    overhead_cost: number;
  };
}

function formatINR(val: number): string {
  return `₹${Number(val || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export default function OwnerView({
  lang,
  canSwitchRoles = true,
  onSwitchRole,
}: {
  lang: Lang;
  canSwitchRoles?: boolean;
  onSwitchRole?: (role: string) => Promise<void>;
}) {
  const {
    ownerTab,
    liveAlerts,
    orders,
    searchFocus,
    clearSearchFocus,
    setAdminTab,
    setProductionTab,
    dataVersion,
  } = useErpShell();

  const [kpi, setKpi] = useState<Record<string, unknown>>({});
  const [stockSummary, setStockSummary] = useState<StockSummaryItem[]>([]);
  const [variants, setVariants] = useState<VariantRecord[]>([]);
  const [runs, setRuns] = useState<RunCostItem[]>([]);
  const [invoicedTotal, setInvoicedTotal] = useState(0);
  const [invoicedCount, setInvoicedCount] = useState(0);
  const [refreshing, setRefreshing] = useState(false);

  const loadAll = async () => {
    setRefreshing(true);
    try {
      const [dash, sum, vars, prodRuns, invRes] = await Promise.all([
        getOwnerDashboard().catch(() => ({})),
        getInventorySummary().catch(() => ({ items: [] })),
        getVariants().catch(() => ({ items: [] })),
        getProductionRuns().catch(() => ({ items: [] })),
        getInvoices().catch(() => ({ items: [] })),
      ]);
      setKpi(dash);
      setStockSummary(sum.items || []);
      setVariants(vars.items || []);
      setRuns((prodRuns.items || []) as RunCostItem[]);
      const activeInvoices = (invRes.items || []).filter((i) => i.status !== "CANCELLED_BY_CN");
      setInvoicedCount(activeInvoices.length);
      setInvoicedTotal(activeInvoices.reduce((s, i) => s + Number(i.grand_total || 0), 0));
    } finally {
      setRefreshing(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [dataVersion]);

  async function jump(targetRole: string, after?: () => void) {
    if (canSwitchRoles && onSwitchRole) {
      await onSwitchRole(targetRole);
    }
    after?.();
  }

  const fgSnaps = stockSummary.filter((s) => s.item_type === "FINISHED_GOOD");
  const rawAndPkgSnaps = stockSummary.filter((s) => s.item_type !== "FINISHED_GOOD");
  const totalFinishedGoodsPkts = fgSnaps.reduce((s, r) => s + Number(r.closing_qty_display || 0), 0);

  const pendingOrdersCount = orders.filter((o) => o.status === "SUBMITTED" || o.status === "SHORTAGE_WARNING").length;

  const latestBatch = kpi.latest_batch as
    | {
        batch_code?: string;
        product_name?: string;
        cost_per_packet?: number;
        selling_price?: number;
        gross_margin_pct?: number;
        good_output_packets?: number;
      }
    | undefined;
  const latestRunObj = runs[0];

  const costBreakdownData = latestRunObj?.cost_breakdown
    ? [
        { name: tr("Raw Materials", lang), amount: Number(latestRunObj.cost_breakdown.raw_materials_cost || 0), fill: "#D97706" },
        {
          name: tr("Packaging", lang),
          amount: Number(latestRunObj.cost_breakdown.pouches_cost || 0) + Number(latestRunObj.cost_breakdown.cartons_cost || 0),
          fill: "#059669",
        },
        { name: tr("Labour", lang), amount: Number(latestRunObj.cost_breakdown.labour_cost || 0), fill: "#1C1917" },
        { name: tr("Gas / Power", lang), amount: Number(latestRunObj.cost_breakdown.overhead_cost || 0), fill: "#78716C" },
      ]
    : [
        { name: tr("Raw Materials", lang), amount: 3320, fill: "#D97706" },
        { name: tr("Packaging", lang), amount: 650, fill: "#059669" },
        { name: tr("Labour", lang), amount: 1200, fill: "#1C1917" },
        { name: tr("Gas / Power", lang), amount: 600, fill: "#78716C" },
      ];

  const inventoryHealthData = rawAndPkgSnaps.map((s) => {
    const reorder = Number(s.reorder_level_display || 0);
    const onHand = Number(s.closing_qty_display || 0);
    const pct = reorder > 0 ? Math.round((onHand / reorder) * 100) : 100;
    const shortName = s.name
      .replace("Cooking Oil", "Oil")
      .replace("Spice Mix", "Spices")
      .replace("200g Pouches", "200g Pouch")
      .replace("500g Pouches", "500g Pouch")
      .replace("Master Cartons", "Cartons");
    return {
      name: tr(shortName, lang),
      fullName: tr(s.name, lang),
      onHand,
      reorder,
      unit: s.display_unit,
      healthPct: pct,
      isLow: s.is_low_stock,
    };
  });

  if (ownerTab === "inventory") {
    return (
      <div className="space-y-6">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div>
            <h1 className="font-display text-3xl font-bold tracking-tight text-[#1C1917]">
              {tr("Inventory Health", lang)}
            </h1>
          </div>
          <div className="flex items-center gap-2">
            {searchFocus && (
              <button
                type="button"
                onClick={clearSearchFocus}
                className="rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 text-xs font-semibold text-[#57534E] hover:bg-stone-50"
              >
                {tr("Clear Highlight", lang)}
              </button>
            )}
            <button
              type="button"
              onClick={() => jump("PRODUCTION", () => setProductionTab("purchases"))}
              className="inline-flex shrink-0 items-center gap-2 whitespace-nowrap rounded-lg bg-[#D97706] px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-[#B45309]"
            >
              {tr("Record Material Purchase", lang)}
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="overflow-hidden rounded-xl border border-[#E7E5E4] bg-white">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-[#E7E5E4] bg-[#FAF9F6] text-xs font-semibold text-[#57534E]">
                  <th className="px-4 py-3">{tr("SKU & Item", lang)}</th>
                  <th className="px-4 py-3">{tr("Category", lang)}</th>
                  <th className="px-4 py-3 text-right">{tr("On Hand", lang)}</th>
                  <th className="px-4 py-3 text-right">{tr("Inward (+)", lang)}</th>
                  <th className="px-4 py-3 text-right">{tr("Outward (−)", lang)}</th>
                  <th className="px-4 py-3 text-right">{tr("Reorder Point", lang)}</th>
                  <th className="px-4 py-3 text-right">{tr("FIFO Valuation", lang)}</th>
                  <th className="px-4 py-3">{tr("Status", lang)}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E7E5E4] text-sm">
                {stockSummary.map((s) => {
                  const conv = Number(s.conversion_factor || 1);
                  const inward =
                    (Number(s.receipts_qty_base) + Number(s.production_output_qty_base) + Number(s.returns_qty_base)) / conv;
                  const outward = (Number(s.issues_qty_base) + Number(s.dispatch_qty_base)) / conv;
                  const isFocused = searchFocus?.category === "PRODUCT" && searchFocus.entityId === s.item_id;
                  return (
                    <tr
                      key={s.item_id}
                      className={`transition-colors ${isFocused ? "bg-amber-50/90" : "hover:bg-stone-50/70"}`}
                    >
                      <td className="px-4 py-3">
                        <div className="font-semibold text-[#1C1917]">{tr(s.name, lang)}</div>
                        <div className="font-mono text-xs text-[#78716C]">{s.sku}</div>
                      </td>
                      <td className="px-4 py-3 text-xs text-[#57534E]">{s.item_type.replace("_", " ")}</td>
                      <td className="px-4 py-3 text-right font-mono font-semibold tabular-nums text-[#1C1917]">
                        {Number(s.closing_qty_display).toFixed(2)} {s.display_unit}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-xs tabular-nums text-[#059669]">
                        +{inward.toFixed(2)}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-xs tabular-nums text-[#57534E]">
                        −{outward.toFixed(2)}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-xs tabular-nums text-[#78716C]">
                        {Number(s.reorder_level_display).toFixed(1)} {s.display_unit}
                      </td>
                      <td className="px-4 py-3 text-right font-mono font-semibold tabular-nums text-[#1C1917]">
                        {formatINR(Number(s.valuation))}
                      </td>
                      <td className="px-4 py-3">
                        {s.is_low_stock ? (
                          <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#DC2626]">
                            <AlertTriangle className="h-3.5 w-3.5" />
                            {tr("Reorder Needed", lang)}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#059669]">
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            {tr("Healthy", lang)}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    );
  }

  if (ownerTab === "alerts") {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="font-display text-3xl font-bold tracking-tight text-[#1C1917]">Live Alerts</h1>
        </div>

        {liveAlerts.length === 0 ? (
          <div className="rounded-xl border border-[#E7E5E4] bg-white p-10 text-center">
            <CheckCircle2 className="mx-auto h-10 w-10 text-[#059669]" />
            <h2 className="font-display mt-3 text-lg font-bold text-[#1C1917]">No Active Exceptions</h2>
            <p className="mx-auto mt-1 max-w-md text-sm text-[#57534E]">
              All raw material inventories are above reorder thresholds and no unfulfilled order shortages exist.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {liveAlerts.map((alert) => (
              <div
                key={alert.id}
                className={`flex flex-col justify-between gap-4 rounded-xl border bg-white p-5 sm:flex-row sm:items-center ${
                  alert.severity === "CRITICAL" ? "border-red-200" : "border-amber-200"
                }`}
              >
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span
                      className={`rounded px-2 py-0.5 font-mono text-[11px] font-bold ${
                        alert.severity === "CRITICAL" ? "bg-[#DC2626] text-white" : "bg-[#D97706] text-white"
                      }`}
                    >
                      {alert.category.replace("_", " ")}
                    </span>
                    <h3 className="font-display text-sm font-bold text-[#1C1917]">{alert.title}</h3>
                  </div>
                  <p className="text-sm text-[#57534E]">{alert.detail}</p>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    jump(alert.targetRole, () => {
                      if (alert.targetRole === "ADMIN") setAdminTab("orders");
                      if (alert.targetRole === "PRODUCTION") {
                        setProductionTab(alert.category === "VARIANCE" ? "history" : "purchases");
                      }
                    })
                  }
                  className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3.5 py-2 text-xs font-semibold text-[#1C1917] hover:bg-stone-100"
                >
                  Open {alert.targetRole} View
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
        <div>
          <h1 className="font-display text-3xl font-bold tracking-tight text-[#1C1917] sm:text-4xl">
            {tr("Dashboard", lang)}
          </h1>
        </div>

        <button
          type="button"
          onClick={loadAll}
          disabled={refreshing}
          className="inline-flex items-center gap-1.5 self-start rounded-lg border border-[#E7E5E4] bg-white px-3.5 py-2 text-xs font-semibold text-[#57534E] transition-colors hover:bg-stone-50 hover:text-[#1C1917] md:self-auto"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
          {tr("Refresh Metrics", lang)}
        </button>
      </div>

      {/* 6 KPI Cards — Clean 3-column desktop grid */}
      <section aria-label="Key Performance Indicators" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <div className="rounded-xl border border-[#E7E5E4] bg-white p-5">
          <div className="text-sm font-semibold text-[#78716C]">{tr("Total Sales Revenue (Invoiced)", lang)}</div>
          <div className="mt-2 font-mono text-3xl font-bold tabular-nums text-[#1C1917] sm:text-4xl">
            {formatINR(invoicedTotal)}
          </div>
          <div className="mt-2 flex items-center justify-between text-xs text-[#57534E]">
            <span>
              {invoicedCount} GST {tr("Invoices", lang)}
            </span>
            <span className="font-mono text-[#78716C]">
              {formatINR(Number(kpi.today_orders_value ?? 0))}
            </span>
          </div>
        </div>

        <div className="rounded-xl border border-[#E7E5E4] bg-white p-5">
          <div className="text-sm font-semibold text-[#78716C]">{tr("Orders Pending Approval", lang)}</div>
          <div className="mt-2 font-mono text-3xl font-bold tabular-nums text-[#1C1917] sm:text-4xl">
            {pendingOrdersCount}
          </div>
          <div className="mt-2 flex items-center justify-between text-xs">
            <span className="text-[#57534E]">{Number(kpi.orders_count ?? orders.length)}</span>
            <button
              type="button"
              onClick={() => jump("ADMIN", () => setAdminTab("orders"))}
              className="font-semibold text-[#D97706] hover:text-[#B45309]"
            >
              {tr("Review Queue →", lang)}
            </button>
          </div>
        </div>

        <div className="rounded-xl border border-[#E7E5E4] bg-white p-5">
          <div className="text-sm font-semibold text-[#78716C]">{tr("Finished Goods On Hand", lang)}</div>
          <div className="mt-2 font-mono text-3xl font-bold tabular-nums text-[#1C1917] sm:text-4xl">
            {new Intl.NumberFormat("en-IN").format(totalFinishedGoodsPkts)}{" "}
            <span className="text-sm font-medium text-[#78716C]">pkts</span>
          </div>
          <div className="mt-2 truncate font-mono text-xs tabular-nums text-[#57534E]">
            {fgSnaps.map((s) => `${tr(s.name, lang)}: ${Number(s.closing_qty_display).toFixed(0)}`).join(" · ") || "—"}
          </div>
        </div>

        <div className="rounded-xl border border-[#E7E5E4] bg-white p-5">
          <div className="flex items-center justify-between">
            <span className="text-sm font-semibold text-[#78716C]">{tr("Latest Cost / Packet (FIFO)", lang)}</span>
            {latestBatch && (
              <span className="font-mono text-xs font-semibold text-[#059669]">
                {Number(latestBatch.gross_margin_pct ?? 0).toFixed(1)}% {tr("Gross Margin", lang)}
              </span>
            )}
          </div>
          <div className="mt-2 font-mono text-3xl font-bold tabular-nums text-[#1C1917] sm:text-4xl">
            {latestBatch ? `${formatINR(Number(latestBatch.cost_per_packet ?? 0))} / pkt` : "—"}
          </div>
          <div className="mt-2 flex items-center justify-between text-xs text-[#57534E]">
            <span className="truncate font-mono">{latestBatch?.batch_code ?? "—"}</span>
            <button
              type="button"
              onClick={() => jump("PRODUCTION", () => setProductionTab("studio"))}
              className="shrink-0 font-semibold text-[#D97706] hover:text-[#B45309]"
            >
              {tr("Production →", lang)}
            </button>
          </div>
        </div>

        <div className="rounded-xl border border-[#E7E5E4] bg-white p-5">
          <div className="text-sm font-semibold text-[#78716C]">{tr("Outstanding Receivables", lang)}</div>
          <div className="mt-2 font-mono text-3xl font-bold tabular-nums text-[#1C1917] sm:text-4xl">
            {formatINR(Number(kpi.total_pending_receivables ?? 0))}
          </div>
          <div className="mt-2 flex items-center justify-between text-xs text-[#57534E]">
            <span>{tr("Open credit balance", lang)}</span>
            <button
              type="button"
              onClick={() => jump("ADMIN", () => setAdminTab("payments"))}
              className="font-semibold text-[#D97706] hover:text-[#B45309]"
            >
              {tr("Collect →", lang)}
            </button>
          </div>
        </div>

        <div
          className={`rounded-xl border p-5 ${
            liveAlerts.length > 0 ? "border-red-200 bg-red-50/50" : "border-[#E7E5E4] bg-white"
          }`}
        >
          <div className="text-sm font-semibold text-[#78716C]">{tr("Active Exceptions & Alerts", lang)}</div>
          <div
            className={`mt-2 font-mono text-3xl font-bold tabular-nums sm:text-4xl ${
              liveAlerts.length > 0 ? "text-[#DC2626]" : "text-[#059669]"
            }`}
          >
            {liveAlerts.length}
          </div>
          <div className="mt-2 text-xs text-[#57534E]">
            {liveAlerts.length > 0
              ? `${Number(kpi.flagged_variances ?? 0)} ${tr("variances", lang)} · ${Number(kpi.low_stock_alerts ?? 0)} ${tr("low-stock items", lang)}`
              : tr("Healthy operations · Zero active exceptions", lang)}
          </div>
        </div>
      </section>

      {/* Two-Column Analytics Charts */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="flex flex-col rounded-xl border border-[#E7E5E4] bg-white p-5">
          <div className="mb-4 flex items-start justify-between gap-3">
            <div>
              <h2 className="font-display text-lg font-bold text-[#1C1917]">{tr("Batch Cost Breakdown", lang)}</h2>
              <p className="mt-0.5 text-xs text-[#78716C]">
                {latestRunObj
                  ? `${latestRunObj.batch_code ?? tr("Latest", lang)} · ${tr(latestRunObj.variant_name ?? "Murukku 200g", lang)} (FIFO)`
                  : tr("Murukku 200 g (40 kg dough)", lang)}
              </p>
            </div>
            <BarChart3 className="h-4 w-4 shrink-0 text-[#78716C]" />
          </div>
          <div className="h-[240px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={costBreakdownData} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E7E5E4" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 12, fill: "#57534E" }} axisLine={{ stroke: "#E7E5E4" }} tickLine={false} />
                <YAxis
                  tick={{ fontSize: 11, fill: "#78716C", fontFamily: "JetBrains Mono" }}
                  axisLine={false}
                  tickLine={false}
                  tickFormatter={(v) => `₹${v}`}
                />
                <Tooltip
                  formatter={(value: unknown) => [formatINR(Number(value)), tr("Cost", lang)]}
                  contentStyle={{
                    borderRadius: "10px",
                    border: "1px solid #E7E5E4",
                    fontSize: "12px",
                    fontFamily: "JetBrains Mono",
                  }}
                />
                <Bar dataKey="amount" radius={[6, 6, 0, 0]} maxBarSize={56}>
                  {costBreakdownData.map((entry) => (
                    <Cell key={entry.name} fill={entry.fill} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="flex flex-col rounded-xl border border-[#E7E5E4] bg-white p-5">
          <div className="mb-4 flex items-start justify-between gap-3">
            <div>
              <h2 className="font-display text-lg font-bold text-[#1C1917]">{tr("Raw & Packaging Health vs Reorder Level", lang)}</h2>
              <p className="mt-0.5 text-xs text-[#78716C]">
                100% = {tr("Reorder Point", lang)}
              </p>
            </div>
            <Package className="h-4 w-4 shrink-0 text-[#78716C]" />
          </div>
          <div className="h-[240px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={inventoryHealthData} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E7E5E4" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#57534E" }} axisLine={{ stroke: "#E7E5E4" }} tickLine={false} />
                <YAxis
                  tick={{ fontSize: 11, fill: "#78716C", fontFamily: "JetBrains Mono" }}
                  axisLine={false}
                  tickLine={false}
                  tickFormatter={(v) => `${v}%`}
                />
                <Tooltip
                  formatter={(value: unknown, _name, props) => {
                    const p = props?.payload;
                    if (!p) return [`${value}%`, tr("Coverage", lang)];
                    return [`${value}% (${p.onHand} ${p.unit} / ${p.reorder} ${p.unit})`, p.fullName];
                  }}
                  contentStyle={{ borderRadius: "10px", border: "1px solid #E7E5E4", fontSize: "12px" }}
                />
                <Legend wrapperStyle={{ fontSize: "12px" }} />
                <ReferenceLine
                  y={100}
                  stroke="#D97706"
                  strokeDasharray="4 4"
                  label={{ value: tr("Reorder 100%", lang), position: "insideTopRight", fill: "#B45309", fontSize: 10 }}
                />
                <Bar name={tr("Stock Coverage (% of Reorder)", lang)} dataKey="healthPct" fill="#059669" radius={[6, 6, 0, 0]} maxBarSize={44}>
                  {inventoryHealthData.map((entry) => (
                    <Cell key={entry.name} fill={entry.isLow ? "#DC2626" : entry.healthPct < 150 ? "#D97706" : "#059669"} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </section>

      {/* Bottom Split: Live Alert Feed + Finished Goods Stock & Pricing */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="rounded-xl border border-[#E7E5E4] bg-white p-5 lg:col-span-5">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="font-display text-lg font-bold text-[#1C1917]">{tr("Live Alert Feed", lang)}</h2>
            <span className="font-mono text-xs text-[#78716C]">{liveAlerts.length}</span>
          </div>

          {liveAlerts.length === 0 ? (
            <div className="rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] p-6 text-center">
              <CheckCircle2 className="mx-auto h-7 w-7 text-[#059669]" />
              <div className="mt-2 text-sm font-semibold text-[#1C1917]">{tr("Factory Running Cleanly", lang)}</div>
              <p className="mt-1 text-xs text-[#78716C]">
                {tr("Variances >3%, low-stock warnings, and order stock shortages surface here automatically.", lang)}
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {liveAlerts.slice(0, 5).map((alert) => (
                <div
                  key={alert.id}
                  className={`rounded-lg border p-3.5 ${
                    alert.severity === "CRITICAL" ? "border-red-200 bg-red-50/50" : "border-amber-200 bg-amber-50/50"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-[#1C1917]">{alert.title}</span>
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                        alert.severity === "CRITICAL" ? "bg-[#DC2626] text-white" : "bg-[#D97706] text-white"
                      }`}
                    >
                      {tr(alert.category.replace("_", " "), lang)}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-[#57534E]">{alert.detail}</p>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-[#E7E5E4] bg-white p-5 lg:col-span-7">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="font-display text-lg font-bold text-[#1C1917]">{tr("Finished Goods Stock & Pricing", lang)}</h2>
              <p className="mt-0.5 text-xs text-[#78716C]">GST 5%</p>
            </div>
            <TrendingUp className="h-4 w-4 text-[#78716C]" />
          </div>

          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-[#E7E5E4] text-xs font-semibold text-[#78716C]">
                  <th className="py-2.5 pr-3">{tr("Product", lang)}</th>
                  <th className="px-3 py-2.5 text-right">{tr("Available", lang)}</th>
                  <th className="px-3 py-2.5 text-right">{tr("Selling Price", lang)}</th>
                  <th className="px-3 py-2.5 text-right">{tr("FIFO Valuation", lang)}</th>
                  <th className="py-2.5 pl-3 text-right">{tr("Reorder Pt", lang)}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E7E5E4] text-sm">
                {fgSnaps.map((s) => {
                  const v = variants.find((vr) => vr.item_id === s.item_id);
                  const sp = Number(v?.selling_price ?? 0);
                  return (
                    <tr key={s.item_id} className="hover:bg-stone-50/70">
                      <td className="py-3 pr-3">
                        <div className="font-semibold text-[#1C1917]">{tr(s.name, lang)}</div>
                        <div className="font-mono text-xs text-[#78716C]">{s.sku}</div>
                      </td>
                      <td className="px-3 py-3 text-right font-mono font-bold tabular-nums text-[#1C1917]">
                        {Number(s.closing_qty_display).toFixed(0)} {s.display_unit}
                      </td>
                      <td className="px-3 py-3 text-right font-mono tabular-nums text-[#1C1917]">
                        {sp > 0 ? formatINR(sp) : "—"}
                      </td>
                      <td className="px-3 py-3 text-right font-mono tabular-nums text-[#57534E]">
                        {formatINR(Number(s.valuation))}
                      </td>
                      <td className="py-3 pl-3 text-right font-mono text-xs tabular-nums text-[#78716C]">
                        {Number(s.reorder_level_display).toFixed(0)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {latestBatch && (
            <div className="mt-4 border-t border-[#E7E5E4] pt-4">
              <div className="mb-1.5 text-xs font-semibold text-[#78716C]">{tr("Most Recent Production Batch", lang)}</div>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="font-mono font-semibold text-[#1C1917]">
                  {latestBatch.batch_code} · {latestBatch.product_name} ({latestBatch.good_output_packets} good pkts)
                </div>
                <div className="font-mono font-bold text-[#D97706]">
                  {formatINR(Number(latestBatch.cost_per_packet ?? 0))}/pkt (FIFO)
                </div>
              </div>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
