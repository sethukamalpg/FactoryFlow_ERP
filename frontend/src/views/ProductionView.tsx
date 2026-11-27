import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Flame,
  GitBranch,
  History,
  Layers,
  RotateCcw,
} from "lucide-react";
import {
  completeProductionRun,
  createProductionRun,
  createPurchase,
  createStockAdjustment,
  getItems,
  getProductionDemandPlan,
  getProductionRuns,
  getPurchases,
  getScaledBom,
  getStockAdjustments,
  getSuppliers,
  getVariants,
  patchProductionRunCosts,
  startProductionRun,
  type ItemRecord,
  type Lang,
  type ProductionDemandPlanResponse,
  type ScaledBomResponse,
  type SupplierRecord,
  type VariantRecord,
} from "../lib/api";
import { tr } from "../lib/i18n";
import { useErpShell } from "../context/ErpShellContext";

interface Variance {
  variance_type: string;
  planned_qty: number;
  actual_qty: number;
  variance_pct: number;
  is_flagged: boolean;
  item_name?: string;
}

interface RunResp {
  id: string;
  status?: string;
  batch_code?: string;
  expiry_date?: string;
  good_output_packets: number;
  planned_packets: number;
  damaged_pouches: number;
  cartons_used: number;
  scrap_qty_base?: number;
  labour_cost: number;
  overhead_cost: number;
  cost_breakdown?: {
    raw_materials_cost: number;
    pouches_cost: number;
    cartons_cost: number;
    labour_cost: number;
    overhead_cost: number;
    total_cost: number;
  };
  cost_per_packet: number;
  total_batch_cost: number;
  selling_price: number;
  gross_margin_pct: number;
  is_flagged: boolean;
  variances: Variance[];
  variant_name: string;
  run_date: string;
}

interface PurchaseResp {
  id: string;
  supplier_name?: string;
  supplier_invoice_no?: string;
  purchase_date: string;
  grand_total: number;
}

interface AdjustmentResp {
  id: string;
  item_id: string;
  qty_delta_base: number;
  reason?: string;
  created_at: string;
}

function formatINR(val: number): string {
  return `₹${Number(val || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export default function ProductionView({ lang }: { lang: Lang }) {
  const {
    role,
    productionTab,
    setProductionTab,
    liveStock,
    pushToast,
    refreshShellData,
    searchFocus,
    dataVersion,
  } = useErpShell();

  const [suppliers, setSuppliers] = useState<SupplierRecord[]>([]);
  const [items, setItems] = useState<ItemRecord[]>([]);
  const [variants, setVariants] = useState<VariantRecord[]>([]);
  const [runs, setRuns] = useState<RunResp[]>([]);
  const [purchases, setPurchases] = useState<PurchaseResp[]>([]);
  const [adjustments, setAdjustments] = useState<AdjustmentResp[]>([]);
  const [demandPlan, setDemandPlan] = useState<ProductionDemandPlanResponse | null>(null);

  // Purchase Form
  const [supId, setSupId] = useState("");
  const [purItemId, setPurItemId] = useState("");
  const [purInvNo, setPurInvNo] = useState("SUP-INV-2026-01");
  const [qty, setQty] = useState("60");
  const [rate, setRate] = useState("45.00");
  const [purLoad, setPurLoad] = useState(false);

  // Production Run Studio
  const [varId, setVarId] = useState("");
  const [planned, setPlanned] = useState(200);
  const [goodOut, setGoodOut] = useState(188);
  const [damaged, setDamaged] = useState(6);
  const [cartons, setCartons] = useState(9);
  const [scrapQty, setScrapQty] = useState("0");
  const [labour, setLabour] = useState("1200.00");
  const [overhead, setOverhead] = useState("600.00");
  const [scaledBom, setScaledBom] = useState<ScaledBomResponse | null>(null);
  const [actualRMValues, setActualRMValues] = useState<Record<string, string>>({});
  const [prodLoad, setProdLoad] = useState(false);
  const [lastRun, setLastRun] = useState<RunResp | null>(null);

  // 2-step & overhead edit
  const [completingRunId, setCompletingRunId] = useState<string | null>(null);
  const [editOverheadsId, setEditOverheadsId] = useState<string | null>(null);
  const [editLabour, setEditLabour] = useState("");
  const [editOverhead, setEditOverhead] = useState("");

  // Stock adjustment
  const [adjItemId, setAdjItemId] = useState("");
  const [adjDelta, setAdjDelta] = useState("");
  const [adjUnitCost, setAdjUnitCost] = useState("");
  const [adjReason, setAdjReason] = useState("");
  const [adjLoading, setAdjLoading] = useState(false);

  const purchasableItems = items.filter((i) => i.item_type === "RAW_MATERIAL" || i.item_type === "PACKAGING");
  const selectedPurItem = purchasableItems.find((i) => i.id === purItemId);

  const loadAll = () => {
    if (role !== "PRODUCTION" && role !== "ADMIN" && role !== "OWNER") return;
    getSuppliers()
      .then((r) => {
        setSuppliers(r.items);
        setSupId((prev) => prev || (r.items[0]?.id ?? ""));
      })
      .catch(() => {});

    getVariants()
      .then((r) => {
        setVariants(r.items);
        const preferred = r.items.find((v) => Number(v.pack_weight_g) === 200) ?? r.items[0];
        setVarId((prev) => prev || (preferred?.id ?? ""));
      })
      .catch(() => {});

    getItems(1, 200)
      .then((r) => {
        setItems(r.items);
        const raw = r.items.filter((i) => i.item_type === "RAW_MATERIAL" || i.item_type === "PACKAGING");
        const flour = raw.find((i) => i.sku === "RM-FLOUR") ?? raw[0];
        if (flour) setPurItemId((prev) => prev || flour.id);
        if (r.items[0]) setAdjItemId((prev) => prev || r.items[0].id);
      })
      .catch(() => {});

    getProductionRuns()
      .then((d) => setRuns(d.items as RunResp[]))
      .catch(() => {});
    getPurchases()
      .then((d) => setPurchases((d.items || []) as PurchaseResp[]))
      .catch(() => {});
    getStockAdjustments()
      .then((d) => setAdjustments((d.items || []) as AdjustmentResp[]))
      .catch(() => {});
    getProductionDemandPlan()
      .then((d) => setDemandPlan(d))
      .catch(() => {});
  };

  useEffect(() => {
    loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataVersion, role]);

  useEffect(() => {
    if (!varId || planned <= 0) return;
    getScaledBom(varId, planned)
      .then((bom) => {
        setScaledBom(bom);
        setCartons(Math.max(1, Math.round(bom.cartons_required || Math.floor(planned / 20))));
        const nextMap: Record<string, string> = {};
        bom.ingredients.forEach((ing) => {
          nextMap[ing.item_id] = String(Number(ing.scaled_required_qty_display).toFixed(2));
        });
        setActualRMValues(nextMap);
      })
      .catch(() => setScaledBom(null));
  }, [varId, planned]);

  function handleResetToBom() {
    if (!scaledBom) return;
    const nextMap: Record<string, string> = {};
    scaledBom.ingredients.forEach((ing) => {
      nextMap[ing.item_id] = String(Number(ing.scaled_required_qty_display).toFixed(2));
    });
    setActualRMValues(nextMap);
    setGoodOut(planned);
    setDamaged(0);
    setCartons(Math.max(1, Math.round(scaledBom.cartons_required)));
    pushToast({ tone: "info", title: "Recipe Reset", description: "Restored standard scaled BOM quantities." });
  }

  async function handlePurchaseSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!supId || !purItemId || Number(qty) <= 0 || Number(rate) <= 0) {
      pushToast({ tone: "error", title: "Incomplete Purchase", description: "Enter positive inward qty and rate." });
      return;
    }
    setPurLoad(true);
    try {
      await createPurchase({
        supplier_id: supId,
        supplier_invoice_no: purInvNo.trim() || undefined,
        purchase_date: new Date().toISOString().slice(0, 10),
        lines: [{ item_id: purItemId, qty_display: Number(qty), rate_per_display_unit: Number(rate) }],
      });
      pushToast({
        tone: "success",
        title: "Purchase Inward Recorded",
        description: `${qty} ${selectedPurItem?.display_unit ?? "units"} ${selectedPurItem?.name ?? ""} added to FIFO layer & stock ledger.`,
      });
      setQty("");
      setRate("");
      setPurInvNo("");
      await refreshShellData();
      getPurchases()
        .then((d) => setPurchases((d.items || []) as PurchaseResp[]))
        .catch(() => {});
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Purchase Failed", description: (err as Error).message });
    } finally {
      setPurLoad(false);
    }
  }

  function buildActualMaterials() {
    if (!scaledBom) return [];
    return scaledBom.ingredients
      .map((ing) => ({
        item_id: ing.item_id,
        actual_qty_display: Number(actualRMValues[ing.item_id] ?? 0),
      }))
      .filter((x) => x.actual_qty_display > 0);
  }

  async function handleProductionSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!varId || planned <= 0) {
      pushToast({ tone: "error", title: "Invalid Batch", description: "Select variant and positive planned packets." });
      return;
    }
    const actualRM = buildActualMaterials();
    if (actualRM.length === 0) {
      pushToast({ tone: "error", title: "Missing Raw Materials", description: "Raw material quantities must be positive." });
      return;
    }
    setProdLoad(true);
    try {
      const r = (await createProductionRun({
        product_variant_id: varId,
        planned_packets: planned,
        good_output_packets: goodOut,
        damaged_pouches: damaged,
        cartons_used: cartons,
        scrap_qty_base: Number(scrapQty) || 0,
        actual_raw_materials: actualRM,
        labour_cost: labour,
        overhead_cost: overhead,
      })) as RunResp;
      setLastRun(r);
      pushToast({
        tone: r.is_flagged ? "warning" : "success",
        title: `Batch ${r.batch_code ?? ""} Completed`,
        description: `FIFO Cost: ${formatINR(Number(r.cost_per_packet))}/pkt · ${r.good_output_packets} good pkts stocked.`,
      });
      await refreshShellData();
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Batch Failed", description: (err as Error).message });
    } finally {
      setProdLoad(false);
    }
  }

  async function handleStartBatch() {
    if (!varId || planned <= 0) return;
    const actualRM = buildActualMaterials();
    if (actualRM.length === 0) return;
    setProdLoad(true);
    try {
      const r = (await startProductionRun({
        product_variant_id: varId,
        planned_packets: planned,
        actual_raw_materials: actualRM,
      })) as RunResp;
      setLastRun(r);
      setCompletingRunId(r.id);
      pushToast({
        tone: "info",
        title: `Batch ${r.batch_code ?? ""} Started`,
        description: "Raw materials issued FIFO. Complete batch when output packets are counted.",
      });
      await refreshShellData();
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Start Failed", description: (err as Error).message });
    } finally {
      setProdLoad(false);
    }
  }

  async function handleCompleteBatch(runId: string) {
    setProdLoad(true);
    try {
      const r = (await completeProductionRun(runId, {
        good_output_packets: goodOut,
        damaged_pouches: damaged,
        cartons_used: cartons,
        scrap_qty_base: Number(scrapQty) || 0,
        labour_cost: labour,
        overhead_cost: overhead,
      })) as RunResp;
      setLastRun(r);
      setCompletingRunId(null);
      pushToast({
        tone: r.is_flagged ? "warning" : "success",
        title: `Batch ${r.batch_code ?? ""} Completed`,
        description: `${r.good_output_packets} good pkts stocked @ ${formatINR(Number(r.cost_per_packet))}/pkt.`,
      });
      await refreshShellData();
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Completion Failed", description: (err as Error).message });
    } finally {
      setProdLoad(false);
    }
  }

  async function handleSaveOverheads(runId: string) {
    try {
      const r = (await patchProductionRunCosts(runId, {
        labour_cost: Number(editLabour) || 0,
        overhead_cost: Number(editOverhead) || 0,
      })) as RunResp;
      setLastRun(r);
      setEditOverheadsId(null);
      pushToast({
        tone: "success",
        title: "Overheads Recalculated",
        description: `Updated cost/pkt on ${r.batch_code}: ${formatINR(Number(r.cost_per_packet))}`,
      });
      await refreshShellData();
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Update Failed", description: (err as Error).message });
    }
  }

  async function handleStockAdjustment(e: React.FormEvent) {
    e.preventDefault();
    if (!adjItemId || !adjDelta || Number(adjDelta) === 0 || adjReason.trim().length < 3) {
      pushToast({ tone: "error", title: "Invalid Adjustment", description: "Enter non-zero delta and reason (min 3 chars)." });
      return;
    }
    setAdjLoading(true);
    try {
      await createStockAdjustment({
        item_id: adjItemId,
        qty_delta_display: Number(adjDelta),
        unit_cost_display: Number(adjDelta) > 0 && adjUnitCost ? Number(adjUnitCost) : undefined,
        reason: adjReason.trim(),
        client_uuid: crypto.randomUUID(),
      });
      pushToast({ tone: "success", title: "Stock Adjustment Posted", description: "Ledger updated immutably." });
      setAdjDelta("");
      setAdjUnitCost("");
      setAdjReason("");
      await refreshShellData();
      loadAll();
    } catch (err: unknown) {
      pushToast({ tone: "error", title: "Adjustment Failed", description: (err as Error).message });
    } finally {
      setAdjLoading(false);
    }
  }

  const displayRun = lastRun ?? runs[0] ?? null;
  const inProgressRuns = runs.filter((r) => r.status === "IN_PROGRESS");

  // Live preview variance against scaled BOM (>3% threshold)
  const yieldVariancePct = planned > 0 ? ((goodOut - planned) / planned) * 100 : 0;
  const yieldFlagged = Math.abs(yieldVariancePct) > 3;

  const supObj = suppliers.find((s) => s.id === supId);
  const purTaxable = (Number(qty) || 0) * (Number(rate) || 0);
  const purGst = purTaxable * (Number(selectedPurItem?.gst_rate ?? 0) / 100);

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight text-[#1C1917] sm:text-3xl">
            {tr("Factory Floor & Production Costing", lang)}
          </h1>
          <p className="mt-1 text-sm text-[#57534E]">
            {tr("Log material receipts, inspect FIFO cost layers, execute scaled Murukku batches, and catch >3% variances.", lang)}
          </p>
        </div>

        <div className="inline-flex w-fit max-w-full items-center gap-1 overflow-x-auto rounded-xl border border-[#E7E5E4] bg-white p-1">
          {[
            { id: "studio", label: tr("Production Run Studio", lang), icon: Flame },
            { id: "purchases", label: tr("Purchases & Inward", lang), icon: Layers },
            { id: "bom", label: tr("BOM & Pack Variants", lang), icon: GitBranch },
            { id: "history", label: `${tr("Batch History", lang)} (${runs.length})`, icon: History },
          ].map((tItem) => {
            const Icon = tItem.icon;
            const active = productionTab === tItem.id;
            return (
              <button
                key={tItem.id}
                type="button"
                onClick={() => setProductionTab(tItem.id as typeof productionTab)}
                className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors ${
                  active ? "bg-[#1C1917] text-white" : "text-[#57534E] hover:bg-stone-100 hover:text-[#1C1917]"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {tItem.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* SECTION 6: ORDER-BASED PRODUCTION DEMAND PLANNER */}
      {productionTab === "studio" && demandPlan && (
        <div className="rounded-xl border border-[#E7E5E4] bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-50 text-[#D97706]">
                <CalendarClock className="h-4 w-4" />
              </div>
              <div>
                <h2 className="font-display text-sm font-bold text-[#1C1917]">
                  {tr("Pending Order Demand Planner", lang)}
                </h2>
                <p className="text-xs text-[#78716C]">
                  {tr("Open Order Demand vs Live Finished Stock", lang)} · {tr("Open Orders", lang)}:{" "}
                  <span className="font-mono font-bold text-[#1C1917]">{demandPlan.total_open_orders}</span>
                </p>
              </div>
            </div>
            {demandPlan.variants_needing_production === 0 && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold text-[#059669]">
                <CheckCircle2 className="h-3.5 w-3.5" />
                {tr("Stock Covers Pending Orders", lang)}
              </span>
            )}
          </div>

          {demandPlan.variants_needing_production > 0 && (
            <div className="mt-3 grid grid-cols-1 gap-2.5 md:grid-cols-2">
              {demandPlan.items
                .filter((d) => d.recommended_batches > 0)
                .map((d) => (
                  <div
                    key={d.product_variant_id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50/60 px-3.5 py-2.5 text-xs"
                  >
                    <div>
                      <div className="font-semibold text-[#1C1917]">
                        {tr(d.name, lang)}{" "}
                        <span className="font-mono text-[11px] text-[#78716C]">({d.sku})</span>
                      </div>
                      <div className="mt-0.5 font-mono text-[11px] text-[#92400E]">
                        {tr("To fulfill pending orders", lang)}: {tr("Make", lang)}{" "}
                        <span className="font-bold">
                          {d.recommended_batches} {tr("batches", lang)}
                        </span>{" "}
                        ({d.recommended_packets} {tr("pkts", lang)} · {tr("SHORTAGE", lang)} {d.net_deficit_packets}{" "}
                        {tr("pkts", lang)})
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setVarId(d.product_variant_id);
                        const qtyToLoad = Math.max(d.recommended_packets, d.packets_per_batch);
                        setPlanned(qtyToLoad);
                        setGoodOut(qtyToLoad);
                      }}
                      className="rounded-lg bg-[#D97706] px-3 py-1.5 text-xs font-bold text-white transition-colors hover:bg-[#B45309]"
                    >
                      {tr("Load Recommended Qty", lang)}
                    </button>
                  </div>
                ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 1: PRODUCTION RUN STUDIO */}
      {productionTab === "studio" && (
        <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-12">
          <form onSubmit={handleProductionSubmit} className="space-y-6 rounded-xl border border-[#E7E5E4] bg-white p-6 xl:col-span-7">
            <div className="flex flex-col justify-between gap-3 border-b border-[#E7E5E4] pb-4 sm:flex-row sm:items-center">
              <div>
                <h2 className="font-display text-lg font-bold text-[#1C1917]">
                  {tr("Atomic Production Run Entry", lang)}
                </h2>
                <p className="mt-0.5 text-xs text-[#78716C]">
                  {tr("Deducts raw materials, pouches, and cartons while crediting finished goods FIFO in one transaction.", lang)}
                </p>
              </div>
              <button
                type="button"
                onClick={handleResetToBom}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3 py-1.5 text-xs font-semibold text-[#1C1917] hover:bg-stone-100"
              >
                <RotateCcw className="h-3.5 w-3.5 text-[#D97706]" />
                {tr("Reset to Recipe", lang)}
              </button>
            </div>

            {/* Pack Variant Cards + Planned Pkts */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-12">
              <div className="sm:col-span-8">
                <span className="mb-1.5 block text-xs font-semibold text-[#57534E]">
                  {tr("Pack Variant", lang)}
                </span>
                <div className="grid grid-cols-2 gap-2">
                  {variants.map((v) => {
                    const active = v.id === varId;
                    return (
                      <button
                        key={v.id}
                        type="button"
                        onClick={() => setVarId(v.id)}
                        className={`rounded-lg border px-3 py-2 text-left transition-colors ${
                          active ? "border-[#D97706] bg-amber-50/70 text-[#1C1917]" : "border-[#E7E5E4] bg-white text-[#57534E] hover:bg-stone-50"
                        }`}
                      >
                        <div className="text-xs font-bold">
                          {tr(v.item?.name ?? `${Number(v.pack_weight_g)}g`, lang)}
                        </div>
                        <div className="font-mono text-[11px] text-[#78716C]">
                          {v.item?.sku ?? "FG"} · {tr("MRP", lang)} {formatINR(Number(v.selling_price))}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="sm:col-span-4">
                <label htmlFor="prod-planned" className="mb-1.5 block text-xs font-semibold text-[#57534E]">
                  {tr("Planned Packets", lang)}
                </label>
                <input
                  id="prod-planned"
                  type="number"
                  min="1"
                  value={planned}
                  onChange={(e) => setPlanned(parseInt(e.target.value, 10) || 0)}
                  className="w-full rounded-lg border border-[#E7E5E4] bg-white px-3 py-2.5 font-mono text-sm font-bold tabular-nums text-[#1C1917] focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                />
              </div>
            </div>

            {/* Raw Material Actuals */}
            <div>
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-[#78716C]">
                  {tr("1. Actual Raw Materials Issued", lang)}
                </h3>
                <span className="text-xs text-[#78716C]">
                  {tr("Variance > ±3% triggers crimson flag", lang)}
                </span>
              </div>

              {scaledBom && scaledBom.ingredients.length > 0 ? (
                <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
                  {scaledBom.ingredients.map((ing) => {
                    const std = Number(ing.scaled_required_qty_display);
                    const actual = Number(actualRMValues[ing.item_id] ?? 0);
                    const vPct = std > 0 ? ((actual - std) / std) * 100 : 0;
                    const flagged = Math.abs(vPct) > 3;
                    const snap = liveStock.find((s) => s.item_id === ing.item_id);
                    const avail = Number(snap?.qty_display ?? 0);

                    return (
                      <div key={ing.item_id} className="space-y-1.5">
                        <label htmlFor={`raw-${ing.item_id}`} className="flex items-center justify-between text-xs font-semibold text-[#1C1917]">
                          <span>{tr(ing.name, lang)}</span>
                          <span className="font-mono text-[11px] text-[#78716C]">
                            {tr("Std", lang)} {std.toFixed(1)} {ing.display_unit}
                          </span>
                        </label>
                        <div className="relative">
                          <input
                            id={`raw-${ing.item_id}`}
                            type="number"
                            step="any"
                            min="0"
                            value={actualRMValues[ing.item_id] ?? ""}
                            onChange={(e) => setActualRMValues((prev) => ({ ...prev, [ing.item_id]: e.target.value }))}
                            className={`w-full rounded-lg border px-3 py-2 pr-10 font-mono text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 ${
                              flagged
                                ? "border-red-400 bg-red-50/40 text-[#DC2626] focus:ring-red-400"
                                : "border-[#E7E5E4] bg-white text-[#1C1917] focus:ring-[#D97706]"
                            }`}
                          />
                          <span className="absolute right-3 top-1/2 -translate-y-1/2 font-mono text-xs text-[#78716C]">
                            {ing.display_unit}
                          </span>
                        </div>
                        <div className="flex items-center justify-between font-mono text-[11px]">
                          <span className="text-[#78716C]">{tr("Avail", lang)}: {avail.toFixed(1)}</span>
                          <span className={flagged ? "font-bold text-[#DC2626]" : "text-[#059669]"}>
                            {vPct > 0 ? `+${vPct.toFixed(1)}%` : `${vPct.toFixed(1)}%`}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="text-xs text-[#78716C]">{tr("Loading scaled BOM recipe...", lang)}</div>
              )}
            </div>

            {/* Output & Packaging */}
            <div>
              <h3 className="mb-2.5 text-xs font-bold uppercase tracking-wider text-[#78716C]">
                {tr("2. Output, Wastage & Packaging", lang)}
              </h3>
              <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-4">
                <div>
                  <label htmlFor="prod-good" className="mb-1 block text-xs font-semibold text-[#1C1917]">
                    {tr("Good Output", lang)}
                  </label>
                  <input
                    id="prod-good"
                    type="number"
                    value={goodOut}
                    onChange={(e) => setGoodOut(parseInt(e.target.value, 10) || 0)}
                    className={`w-full rounded-lg border px-3 py-2 font-mono text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 ${
                      yieldFlagged
                        ? "border-red-400 bg-red-50/40 text-[#DC2626] focus:ring-red-400"
                        : "border-[#E7E5E4] bg-white text-[#1C1917] focus:ring-[#D97706]"
                    }`}
                  />
                  <div className={`mt-1 font-mono text-[11px] ${yieldFlagged ? "font-bold text-[#DC2626]" : "text-[#059669]"}`}>
                    {tr("Yield", lang)}: {yieldVariancePct > 0 ? `+${yieldVariancePct.toFixed(1)}%` : `${yieldVariancePct.toFixed(1)}%`}
                  </div>
                </div>
                <div>
                  <label htmlFor="prod-dmg" className="mb-1 block text-xs font-semibold text-[#1C1917]">
                    {tr("Damaged Pouches", lang)}
                  </label>
                  <input
                    id="prod-dmg"
                    type="number"
                    value={damaged}
                    onChange={(e) => setDamaged(parseInt(e.target.value, 10) || 0)}
                    className="w-full rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 font-mono text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                  />
                </div>
                <div>
                  <label htmlFor="prod-ctn" className="mb-1 block text-xs font-semibold text-[#1C1917]">
                    {tr("Cartons Used", lang)}
                  </label>
                  <input
                    id="prod-ctn"
                    type="number"
                    value={cartons}
                    onChange={(e) => setCartons(parseInt(e.target.value, 10) || 0)}
                    className="w-full rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 font-mono text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                  />
                </div>
                <div>
                  <label htmlFor="prod-scrap" className="mb-1 block text-xs font-semibold text-[#1C1917]">
                    {tr("Scrap (g/ml)", lang)}
                  </label>
                  <input
                    id="prod-scrap"
                    type="number"
                    step="any"
                    value={scrapQty}
                    onChange={(e) => setScrapQty(e.target.value)}
                    className="w-full rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 font-mono text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                  />
                </div>
              </div>
            </div>

            {/* Labour & Overheads */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="prod-labour" className="mb-1 block text-xs font-semibold text-[#1C1917]">
                  {tr("Direct Labour Cost (₹)", lang)}
                </label>
                <input
                  id="prod-labour"
                  type="number"
                  step="any"
                  value={labour}
                  onChange={(e) => setLabour(e.target.value)}
                  className="w-full rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 font-mono text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                />
              </div>
              <div>
                <label htmlFor="prod-oh" className="mb-1 block text-xs font-semibold text-[#1C1917]">
                  {tr("Power, Gas & Overhead (₹)", lang)}
                </label>
                <input
                  id="prod-oh"
                  type="number"
                  step="any"
                  value={overhead}
                  onChange={(e) => setOverhead(e.target.value)}
                  className="w-full rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 font-mono text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                />
              </div>
            </div>

            <div className="flex flex-wrap gap-2.5 border-t border-[#E7E5E4] pt-4">
              {completingRunId ? (
                <button
                  type="button"
                  onClick={() => handleCompleteBatch(completingRunId)}
                  disabled={prodLoad}
                  className="rounded-lg bg-[#059669] px-5 py-2.5 text-xs font-bold text-white transition-colors hover:bg-emerald-700 disabled:opacity-50"
                >
                  {prodLoad ? tr("Completing...", lang) : tr("Complete Active Batch", lang)}
                </button>
              ) : (
                <>
                  <button
                    type="submit"
                    disabled={prodLoad}
                    className="rounded-lg bg-[#D97706] px-5 py-2.5 text-xs font-bold text-white transition-colors hover:bg-[#B45309] disabled:opacity-50"
                  >
                    {prodLoad ? tr("Processing...", lang) : tr("Execute Production Run", lang)}
                  </button>
                  <button
                    type="button"
                    onClick={handleStartBatch}
                    disabled={prodLoad}
                    className="rounded-lg border border-[#E7E5E4] bg-white px-4 py-2.5 text-xs font-semibold text-[#57534E] transition-colors hover:bg-stone-100 disabled:opacity-50"
                  >
                    {tr("Start 2-Step Batch (Issue RM Only)", lang)}
                  </button>
                </>
              )}
            </div>
          </form>

          {/* Right Column: Latest Batch Cost Sheet */}
          <div className="space-y-4 xl:col-span-5">
            {inProgressRuns.length > 0 && (
              <div className="space-y-2 rounded-xl border border-amber-200 bg-amber-50/70 p-4">
                <div className="text-xs font-bold text-[#92400E]">
                  {tr("In-Progress WIP Batches", lang)} ({inProgressRuns.length})
                </div>
                {inProgressRuns.map((run) => (
                  <div key={run.id} className="flex items-center justify-between gap-2 rounded-lg border border-amber-200 bg-white p-3 text-xs">
                    <div>
                      <div className="font-mono font-bold text-[#1C1917]">{run.batch_code}</div>
                      <div className="text-[#57534E]">
                        {run.planned_packets} {tr("pkts planned", lang)}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleCompleteBatch(run.id)}
                      className="rounded-lg bg-[#059669] px-3 py-1.5 font-bold text-white hover:bg-emerald-700"
                    >
                      {tr("Complete Batch", lang)}
                    </button>
                  </div>
                ))}
              </div>
            )}

            {displayRun ? (
              <div className="space-y-5 rounded-xl border border-[#E7E5E4] bg-white p-5">
                <div className="flex items-start justify-between gap-2 border-b border-[#E7E5E4] pb-3">
                  <div>
                    <h2 className="font-display text-base font-bold text-[#1C1917]">
                      {tr("Latest Batch Cost Sheet", lang)}
                    </h2>
                    <div className="mt-0.5 font-mono text-xs text-[#78716C]">
                      {displayRun.batch_code} · {tr(displayRun.variant_name, lang)}
                    </div>
                  </div>
                  {displayRun.is_flagged ? (
                    <span className="inline-flex items-center gap-1 text-xs font-bold text-[#DC2626]">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      {tr("Variance >3%", lang)}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-xs font-bold text-[#059669]">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      {tr("On Spec", lang)}
                    </span>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div className="rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] p-3">
                    <div className="text-[11px] text-[#78716C]">{tr("FIFO Cost / Packet", lang)}</div>
                    <div className="mt-1 font-mono text-xl font-bold tabular-nums text-[#D97706]">
                      {formatINR(Number(displayRun.cost_per_packet))}
                    </div>
                    <div className="mt-0.5 font-mono text-[11px] text-[#57534E]">
                      {displayRun.good_output_packets} {tr("good pkts", lang)}
                    </div>
                  </div>
                  <div className="rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] p-3">
                    <div className="text-[11px] text-[#78716C]">
                      {tr("Gross Margin @ MRP", lang)} {formatINR(Number(displayRun.selling_price))}
                    </div>
                    <div className="mt-1 font-mono text-xl font-bold tabular-nums text-[#059669]">
                      {Number(displayRun.gross_margin_pct).toFixed(2)}%
                    </div>
                    <div className="mt-0.5 font-mono text-[11px] text-[#57534E]">
                      {tr("Batch Total", lang)} {formatINR(Number(displayRun.total_batch_cost))}
                    </div>
                  </div>
                </div>

                {/* Variances Table */}
                <div className="overflow-hidden rounded-lg border border-[#E7E5E4]">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-[#E7E5E4] bg-[#FAF9F6] text-[#57534E]">
                        <th className="px-3 py-2 font-semibold">{tr("Metric / Item", lang)}</th>
                        <th className="px-3 py-2 text-right font-semibold">{tr("Std", lang)}</th>
                        <th className="px-3 py-2 text-right font-semibold">{tr("Actual", lang)}</th>
                        <th className="px-3 py-2 text-right font-semibold">{tr("Var %", lang)}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E7E5E4]">
                      {displayRun.variances?.map((v, i) => (
                        <tr key={i} className={v.is_flagged ? "bg-red-50/40" : ""}>
                          <td className="px-3 py-2 font-semibold text-[#1C1917]">
                            {tr(v.item_name ?? v.variance_type.replace(/_/g, " "), lang)}
                          </td>
                          <td className="px-3 py-2 text-right font-mono tabular-nums text-[#78716C]">
                            {Number(v.planned_qty).toFixed(1)}
                          </td>
                          <td className="px-3 py-2 text-right font-mono font-semibold tabular-nums text-[#1C1917]">
                            {Number(v.actual_qty).toFixed(1)}
                          </td>
                          <td
                            className={`px-3 py-2 text-right font-mono font-bold tabular-nums ${
                              v.is_flagged ? "text-[#DC2626]" : "text-[#059669]"
                            }`}
                          >
                            {v.variance_pct > 0 ? `+${v.variance_pct}%` : `${v.variance_pct}%`}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : (
              <div className="rounded-xl border border-[#E7E5E4] bg-white p-8 text-center text-xs text-[#78716C]">
                {tr("Execute a production batch to inspect real-time FIFO unit economics and tolerance deviations.", lang)}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: PURCHASES & INWARD */}
      {productionTab === "purchases" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <form onSubmit={handlePurchaseSubmit} className="space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-6 lg:col-span-5">
            <h2 className="font-display text-lg font-bold text-[#1C1917]">
              {tr("Record Material Purchase Inward", lang)}
            </h2>
            <p className="text-xs text-[#78716C]">
              {tr("Creates FIFO cost layers and credits the stock ledger immediately.", lang)}
            </p>

            <div>
              <label htmlFor="pur-sup" className="mb-1 block text-xs font-semibold text-[#57534E]">
                {tr("Supplier", lang)}
              </label>
              <select
                id="pur-sup"
                value={supId}
                onChange={(e) => setSupId(e.target.value)}
                className="w-full rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3 py-2 text-xs font-medium text-[#1C1917] focus:outline-none focus:ring-2 focus:ring-[#D97706]"
              >
                {suppliers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.state_code})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="pur-item" className="mb-1 block text-xs font-semibold text-[#57534E]">
                {tr("Raw / Packaging Item", lang)}
              </label>
              <select
                id="pur-item"
                value={purItemId}
                onChange={(e) => setPurItemId(e.target.value)}
                className="w-full rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3 py-2 text-xs font-medium text-[#1C1917] focus:outline-none focus:ring-2 focus:ring-[#D97706]"
              >
                {purchasableItems.map((it) => (
                  <option key={it.id} value={it.id}>
                    {tr(it.name, lang)} ({it.sku}) - {it.display_unit}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="pur-qty" className="mb-1 block text-xs font-semibold text-[#57534E]">
                  {tr("Inward Qty", lang)} ({selectedPurItem?.display_unit ?? "unit"})
                </label>
                <input
                  id="pur-qty"
                  type="number"
                  step="any"
                  value={qty}
                  onChange={(e) => setQty(e.target.value)}
                  className="w-full rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 font-mono text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                />
              </div>
              <div>
                <label htmlFor="pur-rate" className="mb-1 block text-xs font-semibold text-[#57534E]">
                  {tr("Rate", lang)} / {selectedPurItem?.display_unit ?? "unit"} (₹)
                </label>
                <input
                  id="pur-rate"
                  type="number"
                  step="any"
                  value={rate}
                  onChange={(e) => setRate(e.target.value)}
                  className="w-full rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 font-mono text-sm font-semibold tabular-nums focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                />
              </div>
            </div>

            <div>
              <label htmlFor="pur-inv" className="mb-1 block text-xs font-semibold text-[#57534E]">
                {tr("Supplier Invoice No (Optional)", lang)}
              </label>
              <input
                id="pur-inv"
                type="text"
                value={purInvNo}
                onChange={(e) => setPurInvNo(e.target.value)}
                className="w-full rounded-lg border border-[#E7E5E4] bg-white px-3 py-2 font-mono text-xs focus:outline-none focus:ring-2 focus:ring-[#D97706]"
              />
            </div>

            {purTaxable > 0 && (
              <div className="space-y-1 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] p-3 font-mono text-xs text-[#57534E]">
                <div className="flex justify-between">
                  <span>{tr("Taxable Value", lang)}</span>
                  <span>{formatINR(purTaxable)}</span>
                </div>
                <div className="flex justify-between">
                  <span>
                    {tr("Input GST", lang)} ({supObj?.state_code === "TN" ? "CGST+SGST" : "IGST"} {Number(selectedPurItem?.gst_rate ?? 0)}%)
                  </span>
                  <span>{formatINR(purGst)}</span>
                </div>
                <div className="flex justify-between border-t border-[#E7E5E4] pt-1 font-bold text-[#1C1917]">
                  <span>{tr("Total Invoice", lang)}</span>
                  <span className="text-[#D97706]">{formatINR(purTaxable + purGst)}</span>
                </div>
              </div>
            )}

            <button
              type="submit"
              disabled={purLoad}
              className="w-full rounded-lg bg-[#D97706] px-4 py-2.5 text-sm font-bold text-white transition-colors hover:bg-[#B45309] disabled:opacity-50"
            >
              {purLoad ? tr("Recording Purchase...", lang) : tr("Record Purchase Inward", lang)}
            </button>
          </form>

          <div className="space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-6 lg:col-span-7">
            <h2 className="font-display text-lg font-bold text-[#1C1917]">
              {tr("Current Stock Levels & Recent Purchases", lang)} ({purchases.length})
            </h2>
            <div className="overflow-x-auto rounded-lg border border-[#E7E5E4]">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E7E5E4] bg-[#FAF9F6] text-[#57534E]">
                    <th className="px-3 py-2.5 font-semibold">{tr("SKU / Material", lang)}</th>
                    <th className="px-3 py-2.5 text-right font-semibold">{tr("On Hand", lang)}</th>
                    <th className="px-3 py-2.5 text-right font-semibold">{tr("Reorder", lang)}</th>
                    <th className="px-3 py-2.5 font-semibold">{tr("Status", lang)}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E7E5E4]">
                  {liveStock.map((s) => {
                    const focused = searchFocus?.category === "PRODUCT" && searchFocus.entityId === s.item_id;
                    return (
                      <tr key={s.item_id} className={focused ? "bg-amber-50/90" : ""}>
                        <td className="px-3 py-2">
                          <div className="font-semibold text-[#1C1917]">{tr(s.name, lang)}</div>
                          <div className="font-mono text-[11px] text-[#78716C]">{s.sku}</div>
                        </td>
                        <td className="px-3 py-2 text-right font-mono font-bold tabular-nums">
                          {Number(s.qty_display).toFixed(2)} {s.display_unit}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-[#78716C] tabular-nums">
                          {Number(s.reorder_level).toFixed(1)}
                        </td>
                        <td className="px-3 py-2">
                          {s.is_low_stock ? (
                            <span className="font-semibold text-[#DC2626]">{tr("Reorder", lang)}</span>
                          ) : (
                            <span className="font-semibold text-[#059669]">{tr("Healthy", lang)}</span>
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
      )}

      {/* TAB 3: BOM & PACK VARIANTS */}
      {productionTab === "bom" && (
        <div className="space-y-6 rounded-xl border border-[#E7E5E4] bg-white p-6">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E7E5E4] pb-4">
            <div>
              <h2 className="font-display text-lg font-bold text-[#1C1917]">
                {tr("Scaled BOM & Pack Variant Engineering", lang)}
              </h2>
              <p className="text-xs text-[#78716C]">
                {scaledBom
                  ? `${scaledBom.bom_name} v${scaledBom.version_number} · ${scaledBom.base_yield_weight_g} g · ×${Number(
                      scaledBom.scaling_factor
                    ).toFixed(2)}`
                  : tr("Select variant in Studio", lang)}
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {variants.map((v) => (
              <div key={v.id} className="rounded-xl border border-[#E7E5E4] bg-[#FAF9F6] p-4">
                <div className="flex items-center justify-between">
                  <div className="font-display text-sm font-bold text-[#1C1917]">
                    {tr(v.item?.name ?? "Variant", lang)}
                  </div>
                  <span className="font-mono text-xs font-bold text-[#D97706]">
                    {formatINR(Number(v.selling_price))}/pkt
                  </span>
                </div>
                <div className="mt-2 grid grid-cols-3 gap-2 font-mono text-xs text-[#57534E]">
                  <div>{tr("Weight", lang)}: {Number(v.pack_weight_g)} g</div>
                  <div>{tr("Pkts/Carton", lang)}: {Number(v.packets_per_carton)}</div>
                  <div>{tr("Shelf", lang)}: {v.shelf_life_days ?? 60}d</div>
                </div>
              </div>
            ))}
          </div>

          {scaledBom && (
            <div className="overflow-x-auto rounded-lg border border-[#E7E5E4]">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E7E5E4] bg-[#FAF9F6] text-[#57534E]">
                    <th className="px-4 py-2.5 font-semibold">{tr("Ingredient / Packaging", lang)}</th>
                    <th className="px-4 py-2.5 text-right font-semibold">{tr("Base Batch Qty", lang)}</th>
                    <th className="px-4 py-2.5 text-right font-semibold">
                      {tr("Scaled Qty", lang)} ({planned} {tr("pkts", lang)})
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E7E5E4]">
                  {scaledBom.ingredients.map((ing) => (
                    <tr key={ing.item_id}>
                      <td className="px-4 py-2.5 font-semibold text-[#1C1917]">
                        {tr(ing.name, lang)} <span className="font-mono text-[#78716C]">({ing.sku})</span>
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono tabular-nums text-[#57534E]">
                        {Number(ing.standard_batch_qty).toFixed(0)} {ing.base_unit}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono font-bold tabular-nums text-[#1C1917]">
                        {Number(ing.scaled_required_qty_display).toFixed(2)} {ing.display_unit}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* TAB 4: BATCH HISTORY & STOCK ADJUSTMENTS */}
      {productionTab === "history" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-6 lg:col-span-7">
            <h2 className="font-display text-lg font-bold text-[#1C1917]">
              {tr("Production Batch Cost History", lang)} ({runs.length})
            </h2>
            {runs.length === 0 ? (
              <p className="text-xs text-[#78716C]">{tr("No completed production batches yet.", lang)}</p>
            ) : (
              <div className="space-y-3">
                {runs.map((run) => (
                  <div key={run.id} className="space-y-2.5 rounded-xl border border-[#E7E5E4] bg-[#FAF9F6] p-4 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-mono font-bold text-[#1C1917]">{run.batch_code}</span>
                        <span className="ml-2 text-[#57534E]">
                          · {tr(run.variant_name, lang)} · {run.good_output_packets}/{run.planned_packets} {tr("pkts", lang)}
                        </span>
                      </div>
                      <span className="font-mono font-bold text-[#D97706]">
                        {formatINR(Number(run.cost_per_packet))}/pkt ({Number(run.gross_margin_pct).toFixed(1)}% {tr("margin", lang)})
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E7E5E4] pt-2">
                      <span className="font-mono text-[#57534E]">
                        {tr("Labour", lang)} {formatINR(Number(run.labour_cost))} · {tr("Overhead", lang)} {formatINR(Number(run.overhead_cost))}
                      </span>
                      {editOverheadsId === run.id ? (
                        <div className="flex items-center gap-1.5">
                          <input
                            type="number"
                            value={editLabour}
                            onChange={(e) => setEditLabour(e.target.value)}
                            className="w-20 rounded border border-[#E7E5E4] bg-white px-2 py-1 font-mono text-xs"
                          />
                          <input
                            type="number"
                            value={editOverhead}
                            onChange={(e) => setEditOverhead(e.target.value)}
                            className="w-20 rounded border border-[#E7E5E4] bg-white px-2 py-1 font-mono text-xs"
                          />
                          <button
                            type="button"
                            onClick={() => handleSaveOverheads(run.id)}
                            className="rounded bg-[#059669] px-2.5 py-1 font-bold text-white"
                          >
                            {tr("Save", lang)}
                          </button>
                          <button type="button" onClick={() => setEditOverheadsId(null)} className="text-[#78716C]">
                            {tr("Cancel", lang)}
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            setEditOverheadsId(run.id);
                            setEditLabour(String(run.labour_cost));
                            setEditOverhead(String(run.overhead_cost));
                          }}
                          className="font-semibold text-[#D97706] hover:underline"
                        >
                          {tr("Edit Overheads →", lang)}
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <form onSubmit={handleStockAdjustment} className="space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-6 lg:col-span-5">
            <div>
              <h2 className="font-display text-lg font-bold text-[#1C1917]">
                {tr("Stock Adjustment", lang)} ({adjustments.length})
              </h2>
              <p className="text-xs text-[#78716C]">
                {tr("Post physical stock-take corrections (+ or −) to immutable ledger.", lang)}
              </p>
            </div>
            <div>
              <label htmlFor="adj-item" className="mb-1 block text-xs font-semibold text-[#57534E]">
                {tr("Item", lang)}
              </label>
              <select
                id="adj-item"
                value={adjItemId}
                onChange={(e) => setAdjItemId(e.target.value)}
                className="w-full rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3 py-2 text-xs font-medium focus:outline-none focus:ring-2 focus:ring-[#D97706]"
              >
                {items.map((it) => (
                  <option key={it.id} value={it.id}>
                    {tr(it.name, lang)} ({it.sku}) - {it.display_unit}
                  </option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="adj-delta" className="mb-1 block text-xs font-semibold text-[#57534E]">
                  {tr("Delta (+/−)", lang)}
                </label>
                <input
                  id="adj-delta"
                  type="number"
                  step="any"
                  value={adjDelta}
                  onChange={(e) => setAdjDelta(e.target.value)}
                  placeholder={tr("e.g. -2 or +5", lang)}
                  className="w-full rounded-lg border border-[#E7E5E4] px-3 py-2 font-mono text-xs tabular-nums focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                />
              </div>
              <div>
                <label htmlFor="adj-cost" className="mb-1 block text-xs font-semibold text-[#57534E]">
                  {tr("Unit Cost (if +)", lang)}
                </label>
                <input
                  id="adj-cost"
                  type="number"
                  step="any"
                  value={adjUnitCost}
                  onChange={(e) => setAdjUnitCost(e.target.value)}
                  placeholder={tr("Optional", lang)}
                  className="w-full rounded-lg border border-[#E7E5E4] px-3 py-2 font-mono text-xs tabular-nums focus:outline-none focus:ring-2 focus:ring-[#D97706]"
                />
              </div>
            </div>
            <div>
              <label htmlFor="adj-reason" className="mb-1 block text-xs font-semibold text-[#57534E]">
                {tr("Audit Reason", lang)}
              </label>
              <input
                id="adj-reason"
                type="text"
                value={adjReason}
                onChange={(e) => setAdjReason(e.target.value)}
                placeholder={tr("Physical stock take / spillage", lang)}
                className="w-full rounded-lg border border-[#E7E5E4] px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-[#D97706]"
              />
            </div>
            <button
              type="submit"
              disabled={adjLoading}
              className="w-full rounded-lg bg-[#1C1917] px-4 py-2.5 text-xs font-bold text-white hover:bg-stone-800 disabled:opacity-50"
            >
              {adjLoading ? tr("Posting...", lang) : tr("Post Adjustment to Ledger", lang)}
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
