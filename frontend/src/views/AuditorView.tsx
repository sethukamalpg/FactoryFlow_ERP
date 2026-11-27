import { useEffect, useState } from "react";
import { Download, Search } from "lucide-react";
import { downloadReportBlob, getReportData, type Lang } from "../lib/api";
import { type AuditorTab, useErpShell } from "../context/ErpShellContext";
import { tr } from "../lib/i18n";

const ALL_18_REPORTS = [
  { id: "sales-register", label: "Sales Register", tab: "sales_register" as AuditorTab },
  { id: "customer-wise-sales", label: "Customer Sales", tab: "sales_register" as AuditorTab },
  { id: "product-wise-sales", label: "Product Sales", tab: "sales_register" as AuditorTab },
  { id: "gst-summary", label: "GST Summary", tab: "gst_summary" as AuditorTab },
  { id: "purchase-register", label: "Purchase Register", tab: "stock_ledger" as AuditorTab },
  { id: "raw-material-stock", label: "Raw Material Stock", tab: "stock_ledger" as AuditorTab },
  { id: "packaging-material-stock", label: "Packaging Stock", tab: "stock_ledger" as AuditorTab },
  { id: "finished-goods-stock", label: "Finished Goods Stock", tab: "stock_ledger" as AuditorTab },
  { id: "stock-summary", label: "Stock Equation", tab: "stock_ledger" as AuditorTab },
  { id: "stock-ledger", label: "Stock Ledger", tab: "stock_ledger" as AuditorTab },
  { id: "production-report", label: "Production Report", tab: "batch_costing" as AuditorTab },
  { id: "planned-vs-actual-consumption", label: "Planned vs Actual", tab: "variance_report" as AuditorTab },
  { id: "production-variance", label: "Production Variance", tab: "variance_report" as AuditorTab },
  { id: "yield-variance", label: "Yield Variance", tab: "variance_report" as AuditorTab },
  { id: "wastage-report", label: "Wastage Report", tab: "variance_report" as AuditorTab },
  { id: "cost-per-packet", label: "Cost / Packet", tab: "batch_costing" as AuditorTab },
  { id: "payment-collection", label: "Payment Collection", tab: "receivables" as AuditorTab },
  { id: "customer-receivables", label: "Receivables & Ageing", tab: "receivables" as AuditorTab },
] as const;

const SIDEBAR_TAB_DEFAULT_REPORT: Record<AuditorTab, string> = {
  sales_register: "sales-register",
  gst_summary: "gst-summary",
  stock_ledger: "stock-ledger",
  variance_report: "production-variance",
  batch_costing: "cost-per-packet",
  receivables: "customer-receivables",
  audit_trail: "stock-summary",
  all_reports: "sales-register",
};

export default function AuditorView({ lang }: { lang: Lang }) {
  const { auditorTab, setAuditorTab, searchFocus, clearSearchFocus, pushToast } = useErpShell();

  const [reportId, setReportId] = useState<string>(SIDEBAR_TAB_DEFAULT_REPORT[auditorTab] || "sales-register");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(false);

  // Sync sidebar auditorTab -> active report when user clicks sidebar
  useEffect(() => {
    const mapped = SIDEBAR_TAB_DEFAULT_REPORT[auditorTab];
    if (mapped) {
      setReportId(mapped);
    }
  }, [auditorTab]);

  useEffect(() => {
    if (searchFocus) {
      setQuery(searchFocus.queryText);
      clearSearchFocus();
    }
  }, [searchFocus, clearSearchFocus]);

  async function fetchReport(r = reportId, s = startDate, e = endDate) {
    setLoading(true);
    try {
      const res = await getReportData(r, s || undefined, e || undefined);
      setRows(Array.isArray(res.data) ? res.data : [res.data]);
    } catch {
      setRows([]);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    fetchReport(reportId, startDate, endDate);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reportId]);

  const filteredRows = query.trim()
    ? rows.filter((r) => JSON.stringify(r).toLowerCase().includes(query.trim().toLowerCase()))
    : rows;
  const cols = rows.length > 0 && typeof rows[0] === "object" && rows[0] !== null ? Object.keys(rows[0]) : [];

  async function handleExport(fmt: "csv" | "xlsx" | "pdf") {
    try {
      const blob = await downloadReportBlob(reportId, fmt, startDate || undefined, endDate || undefined);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${reportId}.${fmt}`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      pushToast({ tone: "success", title: `Exported ${reportId}.${fmt}` });
    } catch (e: unknown) {
      pushToast({ tone: "error", title: "Export Failed", description: (e as Error).message });
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight text-[#1C1917] sm:text-3xl">
            {tr("Statutory Audit & Reports Vault", lang)}
          </h1>
          <p className="mt-1 text-sm text-[#57534E]">
            {tr("Immutable read-only inspection across all 18 statutory registers with CSV, XLSX, and PDF exports.", lang)}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {(["xlsx", "csv", "pdf"] as const).map((fmt) => (
            <button
              key={fmt}
              type="button"
              onClick={() => handleExport(fmt)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#E7E5E4] bg-white px-3.5 py-2 text-xs font-bold text-[#1C1917] transition-colors hover:border-[#D97706] hover:bg-amber-50/70"
            >
              <Download className="h-3.5 w-3.5 text-[#D97706]" />
              {tr("Export", lang)} .{fmt.toUpperCase()}
            </button>
          ))}
        </div>
      </div>

      {/* 18-Report Switcher */}
      <div className="space-y-4 rounded-xl border border-[#E7E5E4] bg-white p-4">
        <div className="flex flex-wrap gap-1.5">
          {ALL_18_REPORTS.map((r) => {
            const active = reportId === r.id;
            return (
              <button
                key={r.id}
                type="button"
                onClick={() => {
                  setReportId(r.id);
                  setAuditorTab(r.tab);
                }}
                className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                  active ? "bg-[#1C1917] text-white" : "bg-[#FAF9F6] text-[#57534E] hover:bg-stone-100 hover:text-[#1C1917]"
                }`}
              >
                {tr(r.label, lang)}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2.5 border-t border-[#E7E5E4] pt-3 text-xs">
          <div className="relative min-w-[200px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#78716C]" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={tr("Filter visible register rows...", lang)}
              className="w-full rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] py-1.5 pl-8 pr-3 text-xs focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#D97706]"
            />
          </div>
          <input
            type="date"
            aria-label="Start date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-2.5 py-1.5 text-xs"
          />
          <span className="text-[#78716C]">{tr("to", lang)}</span>
          <input
            type="date"
            aria-label="End date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className="rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-2.5 py-1.5 text-xs"
          />
          <button
            type="button"
            onClick={() => fetchReport(reportId, startDate, endDate)}
            className="rounded-lg bg-[#D97706] px-3.5 py-1.5 text-xs font-bold text-white hover:bg-[#B45309]"
          >
            {tr("Apply Dates", lang)}
          </button>
          {(startDate || endDate || query) && (
            <button
              type="button"
              onClick={() => {
                setStartDate("");
                setEndDate("");
                setQuery("");
                fetchReport(reportId, "", "");
              }}
              className="text-xs font-semibold text-[#57534E] hover:underline"
            >
              {tr("Reset", lang)}
            </button>
          )}
          <span className="ml-auto font-mono text-[11px] text-[#78716C] tabular-nums">
            {filteredRows.length} {tr("rows", lang)}
          </span>
        </div>
      </div>

      {/* Report Table */}
      <div className="overflow-hidden rounded-xl border border-[#E7E5E4] bg-white">
        {loading ? (
          <div className="p-12 text-center text-xs font-medium text-[#78716C]">
            {tr("Loading immutable register...", lang)}
          </div>
        ) : cols.length > 0 && filteredRows.length > 0 ? (
          <div className="max-h-[62vh] overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="sticky top-0 border-b border-[#E7E5E4] bg-[#FAF9F6]">
                <tr className="text-[11px] font-semibold uppercase tracking-wider text-[#57534E]">
                  {cols.map((c) => (
                    <th key={c} className="whitespace-nowrap px-4 py-3">
                      {c.replace(/_/g, " ")}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E7E5E4]">
                {filteredRows.slice(0, 200).map((row, i) => (
                  <tr key={i} className="transition-colors hover:bg-stone-50/70">
                    {cols.map((c) => {
                      const val = row[c];
                      const isNum = typeof val === "number";
                      const formatted =
                        val === null || val === undefined
                          ? "—"
                          : typeof val === "object"
                          ? JSON.stringify(val)
                          : String(val);
                      return (
                        <td
                          key={c}
                          className={`whitespace-nowrap px-4 py-2.5 text-[#1C1917] ${
                            isNum ? "font-mono font-semibold tabular-nums" : ""
                          }`}
                        >
                          {formatted}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-12 text-center text-xs text-[#78716C]">
            {tr("No matching records found in", lang)} {reportId}.
          </div>
        )}
      </div>
    </div>
  );
}
