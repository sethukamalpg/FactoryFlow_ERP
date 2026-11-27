import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, Package, Receipt, Search, Users, X } from "lucide-react";
import { type SearchResultItem, useErpShell } from "../context/ErpShellContext";
import { tr } from "../lib/i18n";

export const GlobalSearchBar: React.FC = () => {
  const { lang, liveStock, customers, invoices, navigateFromSearch } = useErpShell();

  const [query, setQuery] = useState("");
  const [desktopOpen, setDesktopOpen] = useState(false);
  const [mobileModalOpen, setMobileModalOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);

  const containerRef = useRef<HTMLDivElement>(null);
  const desktopInputRef = useRef<HTMLInputElement>(null);
  const mobileInputRef = useRef<HTMLInputElement>(null);

  const grouped = useMemo(() => {
    const q = query.trim().toLowerCase();
    const limit = q ? 6 : 3;

    const products: SearchResultItem[] = liveStock
      .filter((s) => !q || s.name.toLowerCase().includes(q) || s.sku.toLowerCase().includes(q))
      .slice(0, limit)
      .map((s) => ({
        id: `prod-${s.item_id}`,
        category: "PRODUCT",
        entityId: s.item_id,
        title: s.name,
        subtitle: `${s.sku} · ${s.item_type.replace("_", " ")}`,
        metricPrimary: `${Number(s.qty_display).toFixed(2)} ${s.display_unit}`,
        metricSecondary: s.is_low_stock ? "Low stock" : undefined,
        highlightWarning: s.is_low_stock,
      }));

    const custResults: SearchResultItem[] = customers
      .filter((c) => !q || c.name.toLowerCase().includes(q) || c.state_code.toLowerCase().includes(q))
      .slice(0, limit)
      .map((c) => ({
        id: `cust-${c.id}`,
        category: "CUSTOMER",
        entityId: c.id,
        title: c.name,
        subtitle: `${c.state_code} · ${c.customer_type}`,
        metricPrimary: c.state_code === "TN" ? "CGST+SGST" : "IGST 5%",
      }));

    const invResults: SearchResultItem[] = invoices
      .filter(
        (i) =>
          !q ||
          i.invoice_number.toLowerCase().includes(q) ||
          (i.customer_name || "").toLowerCase().includes(q)
      )
      .slice(0, limit)
      .map((i) => ({
        id: `inv-${i.id}`,
        category: "INVOICE",
        entityId: i.id,
        title: i.invoice_number,
        subtitle: `${i.customer_name || "Customer"} · ${i.status}`,
        metricPrimary: `₹${Number(i.grand_total).toFixed(2)}`,
        metricSecondary: Number(i.balance_due) > 0 ? `Due ₹${Number(i.balance_due).toFixed(0)}` : "Paid",
        highlightWarning: Number(i.balance_due) > 0,
      }));

    return {
      products,
      customers: custResults,
      invoices: invResults,
      totalCount: products.length + custResults.length + invResults.length,
    };
  }, [liveStock, customers, invoices, query]);

  const flatResults = useMemo<SearchResultItem[]>(
    () => [...grouped.products, ...grouped.customers, ...grouped.invoices],
    [grouped]
  );

  useEffect(() => {
    setActiveIndex(0);
  }, [query, flatResults.length]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (window.innerWidth >= 1024) {
          setDesktopOpen(true);
          desktopInputRef.current?.focus();
        } else {
          setMobileModalOpen(true);
          window.setTimeout(() => mobileInputRef.current?.focus(), 30);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    if (!desktopOpen) return;
    const handlePointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setDesktopOpen(false);
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    return () => document.removeEventListener("mousedown", handlePointerDown);
  }, [desktopOpen]);

  const handleSelect = (result: SearchResultItem) => {
    navigateFromSearch(result);
    setDesktopOpen(false);
    setMobileModalOpen(false);
    setQuery("");
    desktopInputRef.current?.blur();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Escape") {
      setDesktopOpen(false);
      setMobileModalOpen(false);
      desktopInputRef.current?.blur();
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (flatResults.length > 0) setActiveIndex((idx) => (idx + 1) % flatResults.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (flatResults.length > 0) setActiveIndex((idx) => (idx - 1 + flatResults.length) % flatResults.length);
    } else if (e.key === "Enter" && flatResults.length > 0) {
      e.preventDefault();
      const target = flatResults[activeIndex] ?? flatResults[0];
      if (target) handleSelect(target);
    }
  };

  const renderGroup = (heading: string, icon: React.ReactNode, items: SearchResultItem[], indexOffset: number) => {
    if (items.length === 0) return null;
    return (
      <div className="py-1.5">
        <div className="flex items-center gap-1.5 px-3.5 py-1 text-[11px] font-semibold text-[#78716C]">
          {icon}
          <span>{heading}</span>
        </div>
        <div role="group" aria-label={heading}>
          {items.map((item, localIdx) => {
            const globalIdx = indexOffset + localIdx;
            const isHighlighted = globalIdx === activeIndex;
            return (
              <button
                key={item.id}
                type="button"
                role="option"
                aria-selected={isHighlighted}
                onMouseEnter={() => setActiveIndex(globalIdx)}
                onClick={() => handleSelect(item)}
                className={`flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left transition-colors ${
                  isHighlighted ? "bg-[#FEF3C7]/60" : "hover:bg-stone-50"
                }`}
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs font-semibold text-[#1C1917]">{item.title}</div>
                  <div className="mt-0.5 truncate text-[11px] text-[#78716C]">{item.subtitle}</div>
                </div>
                <div className="flex shrink-0 items-center gap-2 text-right">
                  <div>
                    <div
                      className={`font-mono text-xs font-bold tabular-nums ${
                        item.highlightWarning ? "text-[#D97706]" : "text-[#1C1917]"
                      }`}
                    >
                      {item.metricPrimary}
                    </div>
                    {item.metricSecondary && (
                      <div className="font-mono text-[10px] tabular-nums text-[#78716C]">{item.metricSecondary}</div>
                    )}
                  </div>
                  <ArrowRight
                    className={`h-3.5 w-3.5 shrink-0 transition-opacity ${
                      isHighlighted ? "text-[#D97706] opacity-100" : "text-[#A8A29E] opacity-0"
                    }`}
                  />
                </div>
              </button>
            );
          })}
        </div>
      </div>
    );
  };

  const renderResultsBody = () => (
    <div role="listbox" aria-label="Global search results" className="max-h-[380px] divide-y divide-[#E7E5E4] overflow-y-auto">
      {grouped.totalCount === 0 ? (
        <div className="p-6 text-center">
          <div className="text-xs font-semibold text-[#1C1917]">No matches for &ldquo;{query.trim()}&rdquo;</div>
          <p className="mt-1 text-[11px] text-[#78716C]">
            Try searching a product (Murukku, Flour), customer (Retailer A, KA), or invoice (INV-2026-27-0001).
          </p>
          <button
            type="button"
            onClick={() => setQuery("")}
            className="mt-3 rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] px-3 py-1.5 text-xs font-semibold text-[#1C1917] hover:bg-stone-100"
          >
            Clear search
          </button>
        </div>
      ) : (
        <>
          {renderGroup(tr("Products & Inventory", lang), <Package className="h-3.5 w-3.5 text-[#D97706]" />, grouped.products, 0)}
          {renderGroup(tr("Customers", lang), <Users className="h-3.5 w-3.5 text-[#059669]" />, grouped.customers, grouped.products.length)}
          {renderGroup(
            tr("GST Invoices", lang),
            <Receipt className="h-3.5 w-3.5 text-[#1C1917]" />,
            grouped.invoices,
            grouped.products.length + grouped.customers.length
          )}
        </>
      )}
    </div>
  );

  return (
    <>
      <div ref={containerRef} className="relative hidden w-44 shrink-0 lg:block xl:w-56">
        <div className="relative flex items-center">
          <Search aria-hidden="true" className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-[#78716C]" />
          <input
            ref={desktopInputRef}
            type="text"
            role="combobox"
            aria-label="Global search products, customers, or invoices"
            aria-expanded={desktopOpen}
            aria-autocomplete="list"
            placeholder={tr("Search items, customers, INV...", lang)}
            value={query}
            onFocus={() => setDesktopOpen(true)}
            onChange={(e) => {
              setQuery(e.target.value);
              setDesktopOpen(true);
            }}
            onKeyDown={handleKeyDown}
            className="w-full rounded-lg border border-[#E7E5E4] bg-[#FAF9F6] py-1.5 pl-8 pr-12 text-xs text-[#1C1917] transition-colors placeholder:text-[#78716C] focus:border-transparent focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#D97706]"
          />
          {query ? (
            <button
              type="button"
              onClick={() => {
                setQuery("");
                desktopInputRef.current?.focus();
              }}
              aria-label="Clear global search"
              className="absolute right-2 rounded p-0.5 text-[#78716C] hover:text-[#1C1917]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          ) : (
            <kbd className="pointer-events-none absolute right-2 hidden items-center rounded border border-[#E7E5E4] bg-white px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#78716C] xl:inline-flex">
              ⌘K
            </kbd>
          )}
        </div>

        {desktopOpen && (
          <div className="absolute right-0 z-50 mt-2 w-[420px] overflow-hidden rounded-xl border border-[#E7E5E4] bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-[#E7E5E4] bg-[#FAF9F6] px-3.5 py-2 text-[11px] text-[#78716C]">
              <span>
                {query.trim()
                  ? `${grouped.totalCount} result${grouped.totalCount === 1 ? "" : "s"}`
                  : tr("Quick Jump · Products, Customers & Invoices", lang)}
              </span>
              <span className="font-mono">↑↓ · ↵</span>
            </div>
            {renderResultsBody()}
          </div>
        )}
      </div>

      <button
        type="button"
        onClick={() => {
          setMobileModalOpen(true);
          window.setTimeout(() => mobileInputRef.current?.focus(), 30);
        }}
        aria-label="Open global search"
        className="flex shrink-0 items-center justify-center rounded-lg border border-[#E7E5E4] bg-white p-1.5 text-[#57534E] hover:bg-stone-100 hover:text-[#1C1917] lg:hidden"
      >
        <Search className="h-4 w-4" />
      </button>

      {mobileModalOpen && (
        <div className="fixed inset-0 z-50 flex items-start justify-center bg-stone-900/40 p-3 pt-16 lg:hidden">
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Global search"
            className="w-full max-w-lg overflow-hidden rounded-xl border border-[#E7E5E4] bg-white shadow-2xl"
          >
            <div className="flex items-center gap-2 border-b border-[#E7E5E4] px-3.5 py-3">
              <Search className="h-4 w-4 shrink-0 text-[#78716C]" />
              <input
                ref={mobileInputRef}
                type="text"
                role="combobox"
                aria-expanded={mobileModalOpen}
                aria-autocomplete="list"
                aria-label="Global search products, customers, or invoices"
                placeholder="Search products, customers, or INV..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={handleKeyDown}
                className="flex-1 bg-transparent text-sm text-[#1C1917] placeholder:text-[#78716C] focus:outline-none"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  aria-label="Clear search query"
                  className="p-1 text-[#78716C] hover:text-[#1C1917]"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
              <button
                type="button"
                onClick={() => setMobileModalOpen(false)}
                aria-label="Close global search"
                className="rounded-md border border-[#E7E5E4] px-2 py-1 text-xs font-semibold text-[#57534E]"
              >
                Esc
              </button>
            </div>
            {renderResultsBody()}
          </div>
        </div>
      )}
    </>
  );
};
