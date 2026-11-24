import { useEffect, useState } from "react";
import {
  createProductionRun,
  createPurchase,
  getItems,
  getProductionRuns,
  getSuppliers,
  getVariants,
  t,
  type Lang,
} from "../lib/api";

interface Props {
  lang: Lang;
}

interface Supplier {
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
  batch_code?: string;
  expiry_date?: string;
  good_output_packets: number;
  planned_packets: number;
  cost_per_packet: number;
  total_batch_cost: number;
  unit_cost_base: number;
  selling_price: number;
  gross_margin_pct: number;
  is_flagged: boolean;
  variances: Variance[];
  variant_name: string;
  run_date: string;
}

export default function ProductionView({ lang }: Props) {
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [variants, setVariants] = useState<Variant[]>([]);
  const [runs, setRuns] = useState<RunResp[]>([]);

  // Purchase form
  const [supId, setSupId] = useState("");
  const [itemSku, setItemSku] = useState("RM-FLOUR");
  const [qty, setQty] = useState("60");
  const [rate, setRate] = useState("45.00");
  const [purMsg, setPurMsg] = useState("");
  const [purLoad, setPurLoad] = useState(false);

  // Production form
  const [varId, setVarId] = useState("");
  const [planned, setPlanned] = useState(200);
  const [goodOut, setGoodOut] = useState(188);
  const [damaged, setDamaged] = useState(6);
  const [cartons, setCartons] = useState(9);
  const [labour, setLabour] = useState("1200.00");
  const [overhead, setOverhead] = useState("600.00");
  const [flourQty, setFlourQty] = useState("40");
  const [oilQty, setOilQty] = useState("10.5");
  const [spiceQty, setSpiceQty] = useState("1.2");
  const [prodMsg, setProdMsg] = useState("");
  const [prodLoad, setProdLoad] = useState(false);
  const [lastRun, setLastRun] = useState<RunResp | null>(null);

  // Raw Material SKU -> Item ID map
  const [rmItems, setRmItems] = useState<Record<string, string>>({});

  useEffect(() => {
    getSuppliers().then(r => {
      const sups = r.items as Supplier[];
      setSuppliers(sups);
      if (sups[0]) setSupId(sups[0].id);
    }).catch(() => {});

    getVariants().then(r => {
      const vs = r.items as Variant[];
      setVariants(vs);
      if (vs[0]) setVarId(vs[0].id);
    }).catch(() => {});

    getProductionRuns().then(r => setRuns(r.items as RunResp[])).catch(() => {});

    getItems(1, 50)
      .then(data => {
        const m: Record<string, string> = {};
        data.items?.forEach(it => {
          m[it.sku] = it.id;
        });
        setRmItems(m);
      })
      .catch(() => {});
  }, []);

  function handleFillSection5() {
    setPlanned(200);
    setGoodOut(188);
    setDamaged(6);
    setCartons(9);
    setLabour("1200.00");
    setOverhead("600.00");
    setFlourQty("40");
    setOilQty("10.5");
    setSpiceQty("1.2");
    setProdMsg("Standard batch values applied.");
  }

  async function handlePurchaseSubmit() {
    const targetItemId = rmItems[itemSku];
    if (!supId || !targetItemId || !qty || !rate) {
      setPurMsg("Please complete all purchase fields.");
      return;
    }
    setPurLoad(true);
    setPurMsg("");
    try {
      await createPurchase({
        supplier_id: supId,
        purchase_date: new Date().toISOString().slice(0, 10),
        lines: [
          {
            item_id: targetItemId,
            qty_display: Number(qty),
            rate_per_display_unit: Number(rate),
          },
        ],
      });
      setPurMsg("✅ Purchase recorded! FIFO cost layer and inventory ledger credited.");
      setQty("");
      setRate("");
    } catch (e: unknown) {
      setPurMsg(`❌ ${(e as Error).message}`);
    } finally {
      setPurLoad(false);
    }
  }

  async function handleProductionSubmit() {
    if (!varId) {
      setProdMsg("Please select a product variant.");
      return;
    }
    const actualRM: { item_id: string; actual_qty_display: number }[] = [];
    if (rmItems["RM-FLOUR"] && Number(flourQty) > 0)
      actualRM.push({ item_id: rmItems["RM-FLOUR"], actual_qty_display: Number(flourQty) });
    if (rmItems["RM-OIL"] && Number(oilQty) > 0)
      actualRM.push({ item_id: rmItems["RM-OIL"], actual_qty_display: Number(oilQty) });
    if (rmItems["RM-SPICE"] && Number(spiceQty) > 0)
      actualRM.push({ item_id: rmItems["RM-SPICE"], actual_qty_display: Number(spiceQty) });

    if (actualRM.length === 0) {
      setProdMsg("Raw materials not yet resolved. Ensure inventory master data exists.");
      return;
    }
    setProdLoad(true);
    setProdMsg("");
    try {
      const r = (await createProductionRun({
        product_variant_id: varId,
        planned_packets: planned,
        good_output_packets: goodOut,
        damaged_pouches: damaged,
        cartons_used: cartons,
        actual_raw_materials: actualRM,
        labour_cost: labour,
        overhead_cost: overhead,
      })) as RunResp;
      setLastRun(r);
      setProdMsg(`✅ Production batch ${r.batch_code ?? ""} completed successfully!`);
      getProductionRuns().then(d => setRuns(d.items as RunResp[])).catch(() => {});
    } catch (e: unknown) {
      setProdMsg(`❌ ${(e as Error).message}`);
    } finally {
      setProdLoad(false);
    }
  }

  const displayRun = lastRun ?? runs[0] ?? null;

  return (
    <div className="space-y-8">
      
      {/* Title */}
      <div>
        <h2 className="text-lg font-bold text-slate-900 tracking-tight">
          {t("Production Run", lang)} & Inventory Inward
        </h2>
        <p className="text-xs text-slate-500">
          Weight-scaled recipe execution, FIFO batch cost calculation, and tolerance variance auditing.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
        
        {/* Left Column: Purchase Inward + Production Execution */}
        <div className="lg:col-span-7 space-y-6">
          
          {/* Card 1: Raw Material Inward Purchase */}
          <div className="bg-white border border-slate-200 rounded-xl p-6 shadow-xs space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Step 2: Inward Purchase (Raw Material / Packaging)
                </h3>
                <p className="text-xs text-slate-500">Records inward goods and creates new FIFO cost layers</p>
              </div>
              <span className="text-[10px] font-bold bg-slate-100 text-slate-600 px-2 py-0.5 rounded">
                Raw Material Purchase
              </span>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Supplier</label>
                <select
                  value={supId}
                  onChange={e => setSupId(e.target.value)}
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
                >
                  {suppliers.map(s => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.state_code})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Item SKU</label>
                <select
                  value={itemSku}
                  onChange={e => setItemSku(e.target.value)}
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
                >
                  <option value="RM-FLOUR">Flour (RM-FLOUR) - kg</option>
                  <option value="RM-OIL">Cooking Oil (RM-OIL) - L</option>
                  <option value="RM-SPICE">Spice Mix (RM-SPICE) - kg</option>
                  <option value="PKG-POUCH-200">200g Pouches (PKG-POUCH-200) - pcs</option>
                  <option value="PKG-CARTON">Master Cartons (PKG-CARTON) - pcs</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Inward Quantity</label>
                <input
                  type="number"
                  step="any"
                  value={qty}
                  placeholder="e.g. 60"
                  onChange={e => setQty(e.target.value)}
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Rate per Unit (₹)</label>
                <input
                  type="number"
                  step="any"
                  value={rate}
                  placeholder="e.g. 45.00"
                  onChange={e => setRate(e.target.value)}
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                />
              </div>
            </div>

            {purMsg && (
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs font-medium text-slate-800">
                {purMsg}
              </div>
            )}

            <button
              type="button"
              onClick={handlePurchaseSubmit}
              disabled={purLoad}
              className="bg-slate-900 hover:bg-slate-800 disabled:opacity-50 text-white font-medium text-xs px-4 py-2 rounded-lg shadow-xs transition"
            >
              {purLoad ? "Recording Purchase…" : "Record Purchase Inward"}
            </button>
          </div>

          {/* Card 2: Production Run Batch Execution */}
          <div className="bg-white border border-slate-200 rounded-xl p-6 shadow-xs space-y-5">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Step 3: Execute Production Batch
                </h3>
                <p className="text-xs text-slate-500">Atomic FIFO material issue, dough scaling & batch costing</p>
              </div>
              <button
                type="button"
                onClick={handleFillSection5}
                className="text-[11px] font-semibold text-indigo-700 bg-indigo-50 hover:bg-indigo-100 border border-indigo-200 px-2.5 py-1 rounded-lg transition"
              >
                Use standard batch values
              </button>
            </div>

            {/* Target Variant */}
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Target Product Variant</label>
              <select
                value={varId}
                onChange={e => setVarId(e.target.value)}
                className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
              >
                {variants.map(v => (
                  <option key={v.id} value={v.id}>
                    {v.item?.name ?? "Murukku"} ({v.item?.sku ?? "SKU"}) — MRP ₹{Number(v.selling_price).toFixed(2)}
                  </option>
                ))}
              </select>
            </div>

            {/* Output Packets & Packaging */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Planned Pkts</label>
                <input
                  type="number"
                  value={planned}
                  onChange={e => setPlanned(parseInt(e.target.value) || 0)}
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Good Output</label>
                <input
                  type="number"
                  value={goodOut}
                  onChange={e => setGoodOut(parseInt(e.target.value) || 0)}
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Damaged Pouches</label>
                <input
                  type="number"
                  value={damaged}
                  onChange={e => setDamaged(parseInt(e.target.value) || 0)}
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Cartons Used</label>
                <input
                  type="number"
                  value={cartons}
                  onChange={e => setCartons(parseInt(e.target.value) || 0)}
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                />
              </div>
            </div>

            {/* Actual Raw Materials */}
            <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 space-y-3">
              <span className="text-xs font-semibold text-slate-700 uppercase tracking-wider block">
                Actual Ingredients Consumed
              </span>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-[11px] text-slate-500 mb-1">Flour (kg)</label>
                  <input
                    type="number"
                    step="any"
                    value={flourQty}
                    onChange={e => setFlourQty(e.target.value)}
                    className="w-full bg-white border border-slate-300 rounded-lg px-3 py-1.5 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-500 mb-1">Cooking Oil (L)</label>
                  <input
                    type="number"
                    step="any"
                    value={oilQty}
                    onChange={e => setOilQty(e.target.value)}
                    className="w-full bg-white border border-slate-300 rounded-lg px-3 py-1.5 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-500 mb-1">Spice Mix (kg)</label>
                  <input
                    type="number"
                    step="any"
                    value={spiceQty}
                    onChange={e => setSpiceQty(e.target.value)}
                    className="w-full bg-white border border-slate-300 rounded-lg px-3 py-1.5 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                  />
                </div>
              </div>
            </div>

            {/* Direct Costs */}
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Direct Labour Cost (₹)</label>
                <input
                  type="number"
                  step="any"
                  value={labour}
                  onChange={e => setLabour(e.target.value)}
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Overhead Cost (₹)</label>
                <input
                  type="number"
                  step="any"
                  value={overhead}
                  onChange={e => setOverhead(e.target.value)}
                  className="w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-xs text-slate-900 tabular-nums focus:outline-none focus:ring-2 focus:ring-indigo-600"
                />
              </div>
            </div>

            {prodMsg && (
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs font-medium text-slate-800">
                {prodMsg}
              </div>
            )}

            <button
              type="button"
              onClick={handleProductionSubmit}
              disabled={prodLoad}
              className="bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white font-medium text-xs px-5 py-2.5 rounded-lg shadow-xs transition"
            >
              {prodLoad ? "Processing Production Run…" : "Execute Production Run"}
            </button>
          </div>

        </div>

        {/* Right Column: Latest Batch Sheet & Variances */}
        <div className="lg:col-span-5 space-y-6">
          
          {displayRun ? (
            <div className="bg-white border border-slate-200 rounded-xl p-6 shadow-xs space-y-5">
              <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    Latest Batch Sheet
                  </h3>
                  <p className="text-xs text-slate-500 font-mono mt-0.5">{displayRun.batch_code}</p>
                </div>
                <span
                  className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                    displayRun.is_flagged
                      ? "bg-rose-50 text-rose-700 border border-rose-200"
                      : "bg-emerald-50 text-emerald-700 border border-emerald-200"
                  }`}
                >
                  {displayRun.is_flagged ? "Variance Flagged (>3%)" : "Within Tolerance"}
                </span>
              </div>

              {/* Cost Metrics 2x2 Grid */}
              <div className="grid grid-cols-2 gap-3">
                <div className="bg-slate-50 rounded-xl p-3 border border-slate-100">
                  <span className="text-[11px] text-slate-500 block">Total Batch Cost</span>
                  <span className="text-base font-bold text-slate-900 tabular-nums">
                    ₹{Number(displayRun.total_batch_cost).toFixed(2)}
                  </span>
                  <span className="text-[10px] text-slate-400 block mt-0.5">
                    {displayRun.good_output_packets} good pkts
                  </span>
                </div>

                <div className="bg-indigo-50/60 rounded-xl p-3 border border-indigo-100">
                  <span className="text-[11px] text-indigo-700 font-medium block">FIFO Cost / Packet</span>
                  <span className="text-base font-bold text-indigo-900 tabular-nums">
                    ₹{Number(displayRun.cost_per_packet).toFixed(2)}
                  </span>
                  <span className="text-[10px] text-indigo-600/80 block mt-0.5">
                    Target: ₹30.90
                  </span>
                </div>

                <div className="bg-slate-50 rounded-xl p-3 border border-slate-100">
                  <span className="text-[11px] text-slate-500 block">Selling Price (MRP)</span>
                  <span className="text-base font-bold text-slate-900 tabular-nums">
                    ₹{Number(displayRun.selling_price).toFixed(2)}
                  </span>
                </div>

                <div className="bg-slate-50 rounded-xl p-3 border border-slate-100">
                  <span className="text-[11px] text-slate-500 block">Gross Margin %</span>
                  <span className="text-base font-bold text-emerald-700 tabular-nums">
                    {Number(displayRun.gross_margin_pct).toFixed(2)}%
                  </span>
                </div>
              </div>

              {/* Variances Table */}
              <div>
                <h4 className="text-xs font-semibold text-slate-700 uppercase tracking-wider mb-2">
                  BOM Tolerance Audit
                </h4>
                <div className="border border-slate-200 rounded-xl overflow-hidden">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="bg-slate-50 text-slate-500 uppercase text-[10px] font-medium border-b border-slate-200">
                        <th className="px-3 py-2">Item / Metric</th>
                        <th className="px-3 py-2 text-right">Planned</th>
                        <th className="px-3 py-2 text-right">Actual</th>
                        <th className="px-3 py-2 text-right">Variance %</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 text-[11px]">
                      {displayRun.variances?.map((v, i) => (
                        <tr key={i} className="hover:bg-slate-50/60">
                          <td className="px-3 py-2 font-medium text-slate-800">
                            {v.item_name ?? v.variance_type.replace(/_/g, " ")}
                          </td>
                          <td className="px-3 py-2 text-right text-slate-500 tabular-nums">
                            {Number(v.planned_qty).toFixed(1)}
                          </td>
                          <td className="px-3 py-2 text-right text-slate-800 font-semibold tabular-nums">
                            {Number(v.actual_qty).toFixed(1)}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            <span
                              className={`font-semibold ${
                                v.is_flagged ? "text-rose-600" : "text-emerald-700"
                              }`}
                            >
                              {v.variance_pct > 0 ? `+${v.variance_pct}%` : `${v.variance_pct}%`}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

            </div>
          ) : (
            <div className="bg-white border border-slate-200 rounded-xl p-8 text-center text-slate-400 text-xs">
              Execute a production run batch to view the real-time FIFO costing breakdown and tolerance report.
            </div>
          )}

        </div>

      </div>

    </div>
  );
}
