import React, { useMemo, useState } from "react";
import { ArrowRight, BookOpen, CheckCircle2, ChevronDown, ChevronUp, Circle, Sparkles, X } from "lucide-react";
import { useErpShell } from "../context/ErpShellContext";
import { tr } from "../lib/i18n";

interface WalkthroughStep {
  number: number;
  title: string;
  story: string;
  expectedMetric: string;
  completed: boolean;
  targetRole: string;
  onGo: () => void;
}

const ROLE_LABELS: Record<string, string> = {
  OWNER: "Owner",
  PRODUCTION: "Production",
  SALESMAN: "Salesman",
  ADMIN: "Admin",
  AUDITOR: "Auditor",
};

export const WalkthroughDrawer: React.FC<{
  canSwitchRoles: boolean;
  onRoleChange: (role: string) => Promise<void>;
}> = ({ canSwitchRoles, onRoleChange }) => {
  const {
    role,
    lang,
    liveStock,
    orders,
    invoices,
    productionRuns,
    purchasesCount,
    setOwnerTab,
    setProductionTab,
    setSalesmanTab,
    setAdminTab,
    setAuditorTab,
  } = useErpShell();

  const [open, setOpen] = useState(false);

  const flourSnap = liveStock.find((s) => s.sku === "RM-FLOUR");
  const hasFlourPurchase = purchasesCount > 0 || (flourSnap ? Number(flourSnap.qty_display) >= 120 : false);
  const hasMurukkuBatch = productionRuns.some((r) => r.good_output_packets === 188 || r.planned_packets === 200);
  const retailerAOrder = orders.find((o) => o.customer_name.includes("Retailer") || o.lines.some((l) => l.ordered_qty === 150));
  const retailerAInv = invoices.find((i) => i.sales_order_id === retailerAOrder?.id || Number(i.grand_total) === 7875);
  const retailerADispatched = Boolean(retailerAInv?.is_dispatched);
  const hasPartialPayment = Boolean(retailerAInv && Number(retailerAInv.amount_paid) >= 4000);
  const distributorShortage = orders.some((o) => o.status === "SHORTAGE_WARNING" && Number(o.shortage_qty) > 0);

  async function jump(targetRole: string, after: () => void) {
    if (role !== targetRole && canSwitchRoles) {
      await onRoleChange(targetRole);
    }
    after();
  }

  const steps: WalkthroughStep[] = useMemo(
    () => [
      {
        number: 1,
        title: "Inspect Opening Stock Ledger",
        story: "Verify opening balances: 100 kg Flour (@ ₹42/kg), 30 L Oil, 5 kg Spice, 500 Pouches, 30 Cartons, 50 pkts Murukku 200g.",
        expectedMetric: "6 opening stock items seeded",
        completed: liveStock.length >= 6,
        targetRole: "OWNER",
        onGo: () => jump("OWNER", () => setOwnerTab("inventory")),
      },
      {
        number: 2,
        title: "Purchase 60 kg Flour @ ₹45/kg",
        story: "Creates FIFO Layer 2 in Production Inward Purchases while raising Flour total available stock to 160 kg.",
        expectedMetric: "160 kg Flour · Layer 1 ₹42, Layer 2 ₹45",
        completed: hasFlourPurchase,
        targetRole: "PRODUCTION",
        onGo: () => jump("PRODUCTION", () => setProductionTab("purchases")),
      },
      {
        number: 3,
        title: "Execute Murukku 200g Batch (188 Good Pkts)",
        story: "Log 40 kg Flour, 10.5 L Oil, 1.2 kg Spice, 188 good pkts, 6 damaged pouches, 9 cartons, ₹1,200 labour, ₹600 overhead.",
        expectedMetric: "FG Stock 238 pkts · FIFO Cost ₹30.90/pkt",
        completed: hasMurukkuBatch,
        targetRole: "PRODUCTION",
        onGo: () => jump("PRODUCTION", () => setProductionTab("studio")),
      },
      {
        number: 4,
        title: "Inspect >3% BOM Variances & Cost Sheet",
        story: "Oil (+5.0%) & Yield (-6.0%) variances trigger Crimson tolerance flags in the Batch Sheet and Owner Alert Feed.",
        expectedMetric: "Variances >3% automatically flagged",
        completed: hasMurukkuBatch,
        targetRole: "PRODUCTION",
        onGo: () => jump("PRODUCTION", () => setProductionTab("history")),
      },
      {
        number: 5,
        title: "Salesman Orders 150 Pkts for Retailer A (TN)",
        story: "Submit 150 pkts Murukku 200g for Retailer A (Tamil Nadu intra-state CGST 2.5% + SGST 2.5%).",
        expectedMetric: "Taxable ₹7,500 + GST ₹375 = ₹7,875.00",
        completed: Boolean(retailerAOrder),
        targetRole: "SALESMAN",
        onGo: () => jump("SALESMAN", () => setSalesmanTab("new_order")),
      },
      {
        number: 6,
        title: "Admin Approves, Generates Invoice & Dispatches",
        story: "Approve Retailer A order -> post GST Invoice INV-2026-27-0001 -> FEFO Dispatch 150 pkts leaving 88 pkts.",
        expectedMetric: "INV-2026-27-0001 · Stock 88 pkts",
        completed: retailerADispatched,
        targetRole: "ADMIN",
        onGo: () => jump("ADMIN", () => setAdminTab("invoices")),
      },
      {
        number: 7,
        title: "Record ₹4,000 Partial Payment",
        story: "Post ₹4,000 receipt against INV-2026-27-0001. Balance due becomes ₹3,875.00.",
        expectedMetric: "Paid ₹4,000 · Balance ₹3,875.00",
        completed: hasPartialPayment,
        targetRole: "ADMIN",
        onGo: () => jump("ADMIN", () => setAdminTab("payments")),
      },
      {
        number: 8,
        title: "Distributor B (KA) 120 Pkts → Shortage Block",
        story: "Inter-state Karnataka order requests 120 pkts when only 88 exist -> IGST 5% preview & 32 pkt deficit flagged.",
        expectedMetric: "IGST ₹300 · SHORTAGE 32 pkts",
        completed: distributorShortage,
        targetRole: "ADMIN",
        onGo: () => jump("ADMIN", () => setAdminTab("orders")),
      },
      {
        number: 9,
        title: "Verify Auditor Read-Only Vault & Exports",
        story: "Review all 18 statutory reports, Stock Equation, Batch Traceability, and export CSV/XLSX/PDF files.",
        expectedMetric: "Read-only lock · 18 exportable reports",
        completed: role === "AUDITOR",
        targetRole: "AUDITOR",
        onGo: () => jump("AUDITOR", () => setAuditorTab("stock_ledger")),
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [liveStock.length, hasFlourPurchase, hasMurukkuBatch, retailerAOrder, retailerADispatched, hasPartialPayment, distributorShortage, role]
  );

  const completedCount = steps.filter((s) => s.completed).length;

  return (
    <div className="no-print fixed bottom-4 right-4 z-40 flex flex-col items-end">
      {open && (
        <section
          aria-label="Guided Factory Walkthrough"
          className="mb-3 flex max-h-[72vh] w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-2xl border border-[#E7E5E4] bg-white shadow-2xl sm:w-[430px]"
        >
          <div className="flex items-center justify-between gap-3 bg-[#1C1917] px-5 py-4 text-white">
            <div>
              <div className="flex items-center gap-2">
                <BookOpen className="h-4 w-4 text-[#F59E0B]" />
                <h2 className="font-display text-sm font-bold">{tr("9-Step Section 5 Benchmark Guide", lang)}</h2>
              </div>
              <p className="mt-0.5 font-mono text-[11px] text-stone-300">
                {completedCount}/9 {tr("live database milestones verified", lang)}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="Close walkthrough panel"
              className="rounded-lg p-1.5 text-stone-300 hover:bg-stone-800 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="h-1.5 w-full bg-stone-200">
            <div
              className="h-full bg-[#D97706] transition-all duration-300"
              style={{ width: `${Math.round((completedCount / 9) * 100)}%` }}
            />
          </div>

          <div className="flex-1 divide-y divide-[#E7E5E4] overflow-y-auto">
            {steps.map((step) => (
              <div key={step.number} className={`space-y-1.5 p-4 ${step.completed ? "bg-emerald-50/25" : "bg-white"}`}>
                <div className="flex items-start gap-2.5">
                  <div className="mt-0.5 shrink-0">
                    {step.completed ? (
                      <CheckCircle2 className="h-4 w-4 text-[#059669]" />
                    ) : (
                      <Circle className="h-4 w-4 text-[#A8A29E]" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="font-display text-xs font-bold text-[#1C1917]">
                      {step.number}. {tr(step.title, lang)}
                    </div>
                    <p className="mt-1 text-xs leading-relaxed text-[#57534E]">{tr(step.story, lang)}</p>
                    <div className="mt-1 font-mono text-[11px] font-medium text-[#B45309]">
                      {tr("Check", lang)}: {tr(step.expectedMetric, lang)}
                    </div>
                    <div className="mt-2">
                      <button
                        type="button"
                        onClick={step.onGo}
                        className="inline-flex items-center gap-1 rounded-md border border-[#E7E5E4] bg-[#FAF9F6] px-2.5 py-1 text-[11px] font-semibold text-[#1C1917] hover:bg-stone-100"
                      >
                        {tr("Go to", lang)} {tr(ROLE_LABELS[step.targetRole] ?? step.targetRole, lang)}
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="inline-flex items-center gap-2 rounded-full border border-stone-700 bg-[#1C1917] px-4 py-2.5 text-xs font-bold text-white shadow-lg transition-transform hover:bg-stone-800 active:scale-[0.98]"
      >
        <Sparkles className="h-3.5 w-3.5 text-[#F59E0B]" />
        <span>{tr("Section 5 Benchmark Guide", lang)}</span>
        <span className="font-mono tabular-nums text-[#F59E0B]">({completedCount}/9)</span>
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronUp className="h-3.5 w-3.5" />}
      </button>
    </div>
  );
};
