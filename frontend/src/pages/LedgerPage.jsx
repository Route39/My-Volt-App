import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { X, Download, Loader2, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { DriverSearch } from "@/components/DriverSearch";
import { TransactionsTable, ALL_COLS } from "@/components/TransactionsTable";
import { TxnFilters, EMPTY_FILTERS, toParams } from "@/components/TxnFilters";
import { PageHeader, Pager } from "@/components/kit";
import { api, downloadBlob } from "@/lib/api";
import { todayIso } from "@/lib/format";
import { loadFilterState, saveFilterState, hasSavedFilterState } from "@/lib/filterStorage";

const SIZE = 25;

const KEY = "ledger_state";
const LOCAL_LEDGER_KEY = "ledger";

export default function HistoryPage() {
  const nav = useNavigate();
  const [hasUrlFilters] = useState(() => {
    const u = new URLSearchParams(window.location.search);
    return Boolean(u.get("city") || u.get("date") || u.get("status"));
  });
  const [hasLocalInit] = useState(() => hasSavedFilterState(LOCAL_LEDGER_KEY));
  const [savedInit] = useState(() => loadFilterState(LOCAL_LEDGER_KEY, null));
  const [driver, setDriver] = useState(() => (!hasUrlFilters && savedInit?.driver ? savedInit.driver : null));
  const [filters, setFilters] = useState(() => {
    if (hasUrlFilters) {
      const u = new URLSearchParams(window.location.search);
      const d = u.get("date") || "";
      return { ...EMPTY_FILTERS, city: u.get("city") || "all", date_from: d, date_to: d, status: u.get("status") || "all" };
    }
    return savedInit?.filters ? { ...EMPTY_FILTERS, ...savedInit.filters } : EMPTY_FILTERS;
  });
  const [q, setQ] = useState(() => (!hasUrlFilters && savedInit?.q !== undefined ? savedInit.q : ""));
  const [sort, setSort] = useState(() => savedInit?.sort || { key: "submitted_at", dir: "desc" });
  const [page, setPage] = useState(() => (!hasUrlFilters && savedInit?.page ? Number(savedInit.page) : 1));
  const didMountFilterRef = useRef(false);
  const [dbLoaded, setDbLoaded] = useState(false);
  const [data, setData] = useState({ items: [], total: 0 });
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const params = { ...toParams(filters), q, driver_id: driver?.id, sort: sort.key, dir: sort.dir };
  const key = JSON.stringify(params);

  useEffect(() => {
    saveFilterState(LOCAL_LEDGER_KEY, { filters, driver, q, sort, page });
  }, [filters, driver, q, sort, page]);

  useEffect(() => {
    if (hasUrlFilters || hasLocalInit) {
      setDbLoaded(true);
      return;
    }
    let active = true;
    api.get(`/user/state/${KEY}`).then((r) => {
      if (!active) return;
      const v = r.data?.value;
      if (v && typeof v === "object") {
        if (v.filters) setFilters(v.filters);
        if (v.q !== undefined) setQ(v.q);
        if (v.page) setPage(v.page);
        if (v.sort) setSort(v.sort);
      }
    }).catch(() => {}).finally(() => {
      if (active) setDbLoaded(true);
    });
    return () => { active = false; };
  }, [hasUrlFilters, hasLocalInit]);

  useEffect(() => {
    if (!dbLoaded) return;
    const t = setTimeout(() => {
      api.put(`/user/state/${KEY}`, { value: { filters, q, sort, page } }).catch(() => {});
    }, 300);
    return () => clearTimeout(t);
  }, [dbLoaded, filters, q, sort, page]);

  useEffect(() => {
    if (!didMountFilterRef.current) {
      didMountFilterRef.current = true;
      return;
    }
    setPage(1);
  }, [key]);
  useEffect(() => {
    setLoading(true);
    const t = setTimeout(() => {
      api.get("/transactions", { params: { ...params, page, page_size: SIZE } }).then((r) => setData(r.data)).finally(() => setLoading(false));
    }, 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, page]);

  const exportXlsx = async () => {
    setExporting(true);
    try {
      const r = await api.get("/transactions", { params: { ...params, format: "xlsx" }, responseType: "blob" });
      downloadBlob(r.data, `route39_ledger_${todayIso()}.xlsx`);
    } catch {
      toast.error("Export failed");
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-4 fade-up">
      <PageHeader title="Payment Ledger" subtitle="Every rent payment with its recorded driver, vehicle, UTR and verification trail"
        actions={<Button variant="outline" className="h-9 w-full sm:w-auto" onClick={exportXlsx} disabled={exporting} data-testid="ledger-export">{exporting ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Download className="mr-1.5 h-4 w-4" />}Export Excel</Button>} />
      <div className="r-card space-y-2 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative w-full sm:w-[300px]">
            <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-[#94A3B8]" />
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search UTR, Txn ID, driver, vehicle…" className="h-9 pl-8" data-testid="ledger-search" />
            {loading && <Loader2 className="absolute right-2.5 top-2.5 h-4 w-4 animate-spin text-[#94A3B8]" />}
          </div>
          <div className="w-full sm:w-[340px]"><DriverSearch compact value={driver} onSelect={setDriver} placeholder="All drivers" testId="history-driver-search" /></div>
          {driver && <Button variant="ghost" size="icon" onClick={() => setDriver(null)} data-testid="history-clear-driver"><X className="h-4 w-4" /></Button>}
          <span className="ml-auto text-xs text-[#64748B]" data-testid="history-count">{data.total} transactions</span>
        </div>
        <TxnFilters value={filters} onChange={setFilters} showStatus range />
      </div>
      <TransactionsTable rows={data.items} cols={ALL_COLS} testId="history-table" sort={sort} onSort={setSort} loading={loading}
        onRowClick={(t) => { api.put("/user/state/txnNav", { value: { ids: ((data.items) || []).map((x) => x.id) } }).catch(() => {}).finally(() => nav(`/transactions/${t.id}`)); }} footer={<Pager page={page} pageSize={SIZE} total={data.total} onPage={setPage} testId="ledger-pager" />} />
    </div>
  );
}
