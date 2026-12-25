import DateRangeFilter from "@/components/DateRangeFilter";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Loader2, Search, ChevronRight, FileSpreadsheet, Download, X, MapPin, ChevronDown } from "lucide-react";
import { DropdownMenu, DropdownMenuCheckboxItem, DropdownMenuContent, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { PageHeader, StatCard, Progress, DateStepper, SortTh, Pager, SkeletonRows, EmptyState } from "@/components/kit";
import { StatusPill } from "@/components/StatusPill";
import { MonthlySheetDialog } from "@/components/MonthlySheetDialog";
import { api, downloadBlob, errMsg } from "@/lib/api";
import { inr, normalizeCity, todayIso, FLEET_CITIES } from "@/lib/format";
import { getCachedFilterState, hasCachedFilterState, fetchFilterState, saveFilterState, flushFilterState, clearFilterState } from "@/lib/filterStorage";

const STATUSES = [
  ["all", "All statuses"],
  ["active_all", "Active drivers"],
  ["pending_all", "All Pending / Not paid"],
  ["outstanding_rental", "Outstanding (Rental)"],
  ["verified", "Verified (Paid)"],
  ["pending", "Pending Verification"],
  ["unpaid", "Not paid"],
  ["rejected", "Rejected"],
  ["partial", "Partial"],
  ["non_billable", "Off / Free / Not started"],
  ["issues", "Week Off / Issues"],
  ["week_off", "Week Off"],
  ["ev_issue", "EV Issue"],
  ["other_issue", "Other Issue"],
  ["inactive", "Inactive"],
  ["not_started", "Not started"],
  ["rent_free", "Rent free"],
];

const Kpis = ({ k, day, status, paymentType, onToggleStatus }) => {
  const isCollectionPlan = paymentType === "salary" || paymentType === "commission";
  const p = k.progress || {};
  const pct = k.collection_pct ?? (k.expected ? (k.verified / k.expected) * 100 : 0);
  const toggle = (target) => onToggleStatus(status === target ? "all" : target);
  const activeCount = k.active_drivers ?? k.eligible ?? 0;
  const activeIsSelected = (k.inactive_drivers || 0) > 0 ? status === "active_all" : status === "all";
  return (
    <div className="grid grid-cols-1 gap-3 w375:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 w1600:grid-cols-9" data-testid="board-kpis">
      <StatCard
        label="Active drivers"
        value={activeCount}
        hint={`${k.eligible} payable${k.non_billable_active ? ` · ${k.non_billable_active} off/free` : ""} · ${k.total_drivers ?? activeCount} total`}
        testId="kpi-eligible"
        active={activeIsSelected}
        onClick={() => ((k.inactive_drivers || 0) > 0 ? toggle("active_all") : onToggleStatus("all"))}
      />
      <StatCard
        label="Paid"
        value={k.paid}
        tone="st-verified"
        hint={`${(p.paid_pct ?? 0).toFixed(1)}%${k.partial ? ` · +${k.partial} partial` : " of payable"}`}
        testId="kpi-paid"
        active={status === "verified"}
        onClick={() => toggle("verified")}
      />
      <StatCard
        label="Not paid"
        value={k.unpaid}
        tone="st-unpaid"
        hint={`${(p.unpaid_pct ?? 0).toFixed(1)}% · ${k.unpaid_amount ? `${inr(k.unpaid_amount)} · ` : ""}${day === todayIso() ? "Not entered today" : "Not entered"}`}
        testId="kpi-unpaid"
        active={status === "unpaid"}
        onClick={() => toggle("unpaid")}
      />
      <StatCard
        label="Pending"
        value={k.pending}
        tone="st-pending"
        hint={`${(p.pending_pct ?? 0).toFixed(1)}% · ${k.pending_amount ? `${inr(k.pending_amount)} ` : ""}Awaiting Accounts`}
        testId="kpi-pending"
        active={status === "pending"}
        onClick={() => toggle("pending")}
      />
      <StatCard
        label="Partial"
        value={k.partial || 0}
        tone="st-pending"
        hint={`${(p.partial_pct ?? 0).toFixed(1)}% · ${k.partial_amount ? `${inr(k.partial_amount)} paid · ` : ""}Part paid`}
        testId="kpi-partial"
        active={status === "partial"}
        onClick={() => toggle("partial")}
      />
      <StatCard
        label="Rejected"
        value={k.rejected}
        tone="st-rejected"
        hint={`${(p.rejected_pct ?? 0).toFixed(1)}% · Needs retry`}
        testId="kpi-rejected"
        active={status === "rejected"}
        onClick={() => toggle("rejected")}
      />
      <StatCard
        label="Expected rent"
        value={inr(k.expected)}
        hint={`${k.rental_eligible ?? 0} rental driver${(k.rental_eligible ?? 0) === 1 ? "" : "s"}`}
        testId="kpi-expected"
      />
      <StatCard
        label="Verified collection"
        value={isCollectionPlan ? inr(k.verified_all ?? k.verified) : inr(k.verified)}
        tone="st-verified"
        hint={
          isCollectionPlan
            ? `${k.paid} paid`
            : `${pct.toFixed(1)}% collected${k.other_verified > 0 ? ` (+${inr(k.other_verified)} other)` : ""}`
        }
        testId="kpi-verified"
      >
        {!isCollectionPlan && <Progress value={pct} testId="kpi-progress" />}
      </StatCard>
      <StatCard
        label="Outstanding"
        value={inr(k.outstanding)}
        tone="st-rejected"
        hint={
          paymentType === "salary"
            ? (k.view_pending ? `${k.view_pending} salary pending` : "Clear")
            : paymentType === "commission"
            ? (k.view_pending ? `${k.view_pending} commission pending` : "Clear")
            : ((k.rental_pending_view ?? k.rental_pending)
                ? `${k.rental_pending_view ?? k.rental_pending} rental pending${k.rental_pending_amount ? ` (${inr(k.rental_pending_amount)} in review)` : ""}`
                : "Clear")
        }
        testId="kpi-outstanding"
        active={status === "outstanding_rental" || status === "pending_all"}
        onClick={() => toggle(isCollectionPlan ? "pending_all" : "outstanding_rental")}
      />
    </div>
  );
};

const DailyProgressReport = ({ k, day, status, onToggleStatus }) => {
  if (!k) return null;
  const p = k.progress || {};
  const activeTotal = k.active_drivers ?? 0;
  const billableTotal = k.eligible ?? 0;
  const nonBillable = k.non_billable_active ?? 0;
  const inactiveTotal = k.inactive_drivers ?? 0;
  const accounted = (k.paid || 0) + (k.partial || 0) + (k.pending || 0) + (k.unpaid || 0) + (k.rejected || 0) + nonBillable;
  const toggle = (target) => onToggleStatus(status === target ? "all" : target);
  const segWidth = (n) => (activeTotal > 0 && n > 0 ? `${((n / activeTotal) * 100).toFixed(3)}%` : "0%");

  const segments = [
    ["verified", "Paid", k.paid || 0, p.paid_pct ?? 0, "bg-emerald-500", "border-emerald-200 bg-emerald-50 text-emerald-800"],
    ["partial", "Partial", k.partial || 0, p.partial_pct ?? 0, "bg-teal-400", "border-teal-200 bg-teal-50 text-teal-800"],
    ["pending", "Pending", k.pending || 0, p.pending_pct ?? 0, "bg-amber-400", "border-amber-200 bg-amber-50 text-amber-800"],
    ["unpaid", "Not paid", k.unpaid || 0, p.unpaid_pct ?? 0, "bg-rose-400", "border-rose-200 bg-rose-50 text-rose-800"],
    ["rejected", "Rejected", k.rejected || 0, p.rejected_pct ?? 0, "bg-red-600", "border-red-300 bg-red-50 text-red-800"],
    ["non_billable", "Off / Free / Not started", nonBillable, p.active_non_billable_pct ?? 0, "bg-slate-400", "border-slate-200 bg-slate-100 text-slate-700"],
  ];

  return (
    <section className="r-card space-y-2.5 p-3.5" data-testid="board-progress-report">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-bold uppercase tracking-wide text-[#101820]">100% Exact Driver Progress</span>
          <span className="font-mono text-[11px] text-[#64748B]">{day}</span>
          <span className="text-[#475569]">
            <b>{billableTotal}</b> payable · <b className="text-emerald-700">{(p.paid_pct ?? 0).toFixed(1)}% Paid</b> · <b>{(p.submitted_pct ?? 0).toFixed(1)}% Submitted</b>
          </span>
        </div>
        <span
          data-testid="board-progress-reconcile"
          className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-bold text-emerald-800"
        >
          {accounted} / {activeTotal} Active (100%)
        </span>
      </div>

      <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-100" data-testid="board-progress-bar">
        {segments.map(([key, label, count, , barCls]) =>
          count > 0 ? (
            <button
              key={key}
              type="button"
              onClick={() => toggle(key)}
              title={`${label}: ${count} driver${count === 1 ? "" : "s"}`}
              style={{ width: segWidth(count) }}
              className={`${barCls} h-full transition-opacity hover:opacity-85`}
            />
          ) : null
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {segments
          .filter(([key, , count]) => count > 0 || key !== "non_billable")
          .map(([key, label, count, segPct, dotCls, pillCls]) => {
            const isActive = status === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => toggle(key)}
                data-testid={`progress-chip-${key}`}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold transition-all ${
                  isActive ? "ring-2 ring-[#B91C1C] ring-offset-1 " + pillCls : pillCls + " opacity-95 hover:opacity-100"
                }`}
              >
                <span className={`h-2 w-2 rounded-full ${dotCls}`} />
                <span>{label}</span>
                <span className="font-mono font-bold">{count}</span>
                <span className="text-[10px] opacity-80">({Number(segPct).toFixed(1)}%)</span>
              </button>
            );
          })}
        {inactiveTotal > 0 && (
          <button
            type="button"
            onClick={() => toggle("inactive")}
            data-testid="progress-chip-inactive"
            className={`inline-flex items-center gap-1.5 rounded-full border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-600 transition-all hover:bg-slate-100 ${
              status === "inactive" ? "ring-2 ring-[#B91C1C] ring-offset-1" : ""
            }`}
          >
            <span className="h-2 w-2 rounded-full bg-slate-500" />
            <span>Inactive</span>
            <span className="font-mono font-bold">{inactiveTotal}</span>
          </button>
        )}
      </div>
    </section>
  );
};

const PlanTabs = ({ k, paymentType, onChange }) => {
  const tabs = [
    ["all", "All Plans", k?.all_total_drivers ?? k?.total_drivers ?? 0],
    ["rent", "Rental Basis", k?.rental_total ?? 0],
    ["commission", "Commission (50/50)", k?.commission_total ?? 0],
    ["salary", "Salary Basis", k?.salary_total ?? 0],
  ];
  return (
    <div className="flex flex-wrap items-center gap-1.5 border-b px-3 py-2.5 bg-[#F8FAFB]" data-testid="board-plan-tabs">
      {tabs.map(([key, label, count]) => {
        const active = paymentType === key;
        return (
          <button
            key={key}
            type="button"
            onClick={() => onChange(key)}
            data-testid={`board-plan-tab-${key}`}
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold transition-colors ${
              active
                ? "border-[#B91C1C] bg-[#FEF2F2] text-[#B91C1C]"
                : "border-[#E5E7EB] bg-white text-[#475569] hover:bg-slate-50"
            }`}
          >
            <span>{label}</span>
            <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold ${active ? "bg-[#B91C1C] text-white" : "bg-slate-100 text-slate-600"}`}>
              {count}
            </span>
          </button>
        );
      })}
    </div>
  );
};

const StatusMultiSelect = ({ value, onChange }) => {
  const picked = (value || "").split(",").filter((x) => x && x !== "all");
  const toggle = (key) => {
    if (key === "all") return onChange("all");
    const next = picked.includes(key) ? picked.filter((x) => x !== key) : [...picked, key];
    return onChange(next.join(",") || "all");
  };
  const one = STATUSES.find(([k]) => k === picked[0]);
  const label = picked.length === 0 ? "All statuses" : picked.length === 1 ? (one ? one[1] : picked[0]) : `${picked.length} statuses`;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button" data-testid="board-filter-status" className="flex h-9 w-full items-center justify-between rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-sm w425:w-[calc(50%-4px)] sm:w-[175px]">
          <span className="truncate">{label}</span>
          <ChevronDown className="h-4 w-4 shrink-0 opacity-50" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-[60vh] w-56 overflow-y-auto">
        {STATUSES.map(([k, l]) => (
          <DropdownMenuCheckboxItem key={k} checked={k === "all" ? picked.length === 0 : picked.includes(k)} onSelect={(e) => e.preventDefault()} onCheckedChange={() => toggle(k)}>
            <span aria-hidden="true" className={`pointer-events-none absolute left-[7px] h-4 w-4 rounded-sm border ${(k === "all" ? picked.length === 0 : picked.includes(k)) ? "border-[#B91C1C]" : "border-[#94A3B8]"}`} />
            {l}
          </DropdownMenuCheckboxItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
};

const Filters = ({ f, setF, staff, cities, searching, hasFilters, onClear }) => {
  const set = (key) => (v) => setF((prev) => ({ ...prev, [key]: v?.target ? v.target.value : v }));
  const sel = (key, items, testId, w = "w-full w425:w-[calc(50%-4px)] sm:w-[155px]") => (
    <Select value={f[key]} onValueChange={set(key)}>
      <SelectTrigger className={`h-9 ${w}`} data-testid={testId}><SelectValue /></SelectTrigger>
      <SelectContent>{items.map(([v, l]) => <SelectItem key={v} value={v}>{l}</SelectItem>)}</SelectContent>
    </Select>
  );
  return (
    <div className="flex w-full flex-wrap items-center gap-2 w1200:w-auto">
      <div className="relative w-full sm:w-[270px]">
        <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-[#94A3B8]" />
        <Input value={f.q} onChange={set("q")} placeholder="Name, Driver ID, mobile, vehicle…" className="h-9 pl-8 pr-8" data-testid="board-search" />
        {searching ? (
          <Loader2 className="absolute right-2.5 top-2.5 h-4 w-4 animate-spin text-[#94A3B8]" />
        ) : f.q ? (
          <button
            type="button"
            onClick={() => setF((prev) => ({ ...prev, q: "" }))}
            className="absolute right-2.5 top-2.5 text-[#94A3B8] hover:text-slate-700"
            title="Clear search"
            data-testid="board-search-clear"
          >
            <X className="h-4 w-4" />
          </button>
        ) : null}
      </div>
      {sel("city", [["all", "All cities"], ...cities.map((c) => [c, c])], "board-filter-city")}
      <StatusMultiSelect value={f.status} onChange={set("status")} />
      {sel("staff_id", [["all", "All staff"], ...staff.map((s) => [s.id, s.name])], "board-filter-staff")}
      {sel("active", [["all", "All drivers"], ["active", "Active only"], ["inactive", "Inactive only"]], "board-filter-active", "w-full w425:w-[calc(50%-4px)] sm:w-[130px]")}
      {hasFilters && (
        <Button type="button" variant="ghost" size="sm" className="h-9" onClick={onClear} data-testid="board-filters-clear">
          <X className="mr-1 h-4 w-4" />Clear
        </Button>
      )}
    </div>
  );
};

const COLS = [
  ["name", "Driver"],
  ["driver_code", "Driver ID"],
  ["mobile", "Mobile"],
  ["city", "City"],
  ["current_vehicle_id", "Vehicle ID"],
  ["vehicle_no", "Reg. No."],
  ["payment_type", "Plan / Rate"],
  ["expected", "Expected", 1],
  ["submitted", "Submitted", 1],
  ["verified", "Verified", 1],
  ["outstanding", "Outstanding", 1],
  ["status", "Status"],
  ["staff", "Staff"],
];

const splitVeh = (no) => {
  const m = (no || "").trim().match(/^(\S+)\s+-\s+(.+)$/);
  return m ? [m[1], m[2].trim()] : ["", (no || "").trim()];
};

const PlanCell = ({ r }) => {
  if (r.payment_type === "commission") {
    return (
      <span className="inline-flex items-center rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-bold text-blue-700">
        Comm ({r.commission_pct || 50}%)
      </span>
    );
  }
  if (r.payment_type === "salary") {
    return (
      <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-bold text-emerald-700">
        Salary{r.salary ? ` · ${inr(r.salary)}` : ""}
      </span>
    );
  }
  return <span className="font-semibold text-slate-900">Rent · {inr(r.daily_rent)}</span>;
};

const DEFAULT_BOARD_FILTERS = { q: "", city: "all", status: "all", payment_type: "all", staff_id: "all", active: "all" };
const BOARD_FILTER_KEY = "board_state";

export default function AllDriversPage() {
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const [hasUrlFilters] = useState(() =>
    Boolean(params.get("date") || params.get("q") || params.get("city") || params.get("status") || params.get("payment_type"))
  );
  const [savedInit] = useState(() => (hasUrlFilters ? null : getCachedFilterState(BOARD_FILTER_KEY, null)));
  const [hydrated, setHydrated] = useState(() => hasUrlFilters || hasCachedFilterState(BOARD_FILTER_KEY));
  const [day, setDay] = useState(() => params.get("date") || todayIso());
  const [f, setF] = useState(() => {
    const base = { ...DEFAULT_BOARD_FILTERS, ...(savedInit?.f || {}) };
    if (params.has("q")) base.q = params.get("q") || "";
    if (params.has("city")) base.city = params.get("city") || "all";
    if (params.has("status")) base.status = params.get("status") || "all";
    if (params.has("payment_type")) base.payment_type = params.get("payment_type") || "all";
    return base;
  });
  const [sort, setSort] = useState(() => savedInit?.sort || { key: "name", dir: "asc" });
  const [page, setPage] = useState(() => Number(savedInit?.page) || 1);
  const prevFilterSigRef = useRef(null);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [staff, setStaff] = useState([]);
  const [cities, setCities] = useState(FLEET_CITIES);

  useEffect(() => {
    api.get("/users/staff").then((r) => setStaff(r.data)).catch(() => {});
    api.get("/drivers").then((r) => {
      const merged = [...new Set([...FLEET_CITIES, ...r.data.map((d) => normalizeCity(d.city)).filter(Boolean)])].sort();
      setCities(merged);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (hydrated) return;
    let active = true;
    fetchFilterState(BOARD_FILTER_KEY).then((v) => {
      if (!active) return;
      if (v) {
        if (v.f) {
          setF((prev) => ({
            ...DEFAULT_BOARD_FILTERS,
            ...v.f,
            ...(params.has("q") ? { q: prev.q } : {}),
            ...(params.has("city") ? { city: prev.city } : {}),
            ...(params.has("status") ? { status: prev.status } : {}),
            ...(params.has("payment_type") ? { payment_type: prev.payment_type } : {}),
          }));
        }
        if (v.sort) setSort(v.sort);
        if (v.page) setPage(Number(v.page) || 1);
      }
      setHydrated(true);
    });
    return () => { active = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    const next = JSON.stringify({ f, day, sort });
    if (prevFilterSigRef.current === null) {
      prevFilterSigRef.current = next;
      return;
    }
    if (prevFilterSigRef.current !== next) {
      prevFilterSigRef.current = next;
      setPage(1);
    }
  }, [hydrated, f, day, sort]);

  useEffect(() => {
    if (!hydrated) return;
    saveFilterState(BOARD_FILTER_KEY, { f, sort, page });
  }, [hydrated, f, sort, page]);

  useEffect(() => () => flushFilterState(BOARD_FILTER_KEY), []);

  useEffect(() => {
    const onFocus = () => { if (!document.hidden) setRefreshKey((k) => k + 1); };
    const onPayment = () => setRefreshKey((k) => k + 1);
    window.addEventListener("focus", onFocus);
    window.addEventListener("myvolt:driver-payment", onPayment);
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("myvolt:driver-payment", onPayment);
      document.removeEventListener("visibilitychange", onFocus);
    };
  }, []);

  const rFrom = params.get("from") || "", rTo = params.get("to") || "";
  const params_ = { date: day, ...(rFrom && rTo ? { date_from: rFrom, date_to: rTo } : {}), ...Object.fromEntries(Object.entries(f).filter(([, v]) => v && v !== "all")), sort: sort.key, dir: sort.dir };
  const key = JSON.stringify({ ...params_, page, refreshKey });
  useEffect(() => {
    if (!hydrated) return;
    let active = true;
    setLoading(true);
    const t = setTimeout(() => {
      api.get("/board", { params: { ...params_, page, page_size: 25 } })
        .then((r) => { if (active) setData(r.data); })
        .catch((e) => { if (active) toast.error(errMsg(e)); })
        .finally(() => { if (active) setLoading(false); });
    }, 200);
    return () => { active = false; clearTimeout(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrated, key]);

  const hasFilters = !!(f.q || f.city !== "all" || f.status !== "all" || f.payment_type !== "all" || f.staff_id !== "all" || f.active !== "all" || day !== todayIso() || !!rFrom || !!rTo);
  const clearFilters = () => {
    const tdy = todayIso();
    prevFilterSigRef.current = JSON.stringify({ f: DEFAULT_BOARD_FILTERS, day: tdy, sort });
    setDay(tdy);
    setF(DEFAULT_BOARD_FILTERS);
    setPage(1);
    setParams({}, { replace: true });
    clearFilterState(BOARD_FILTER_KEY);
  };

  const exportXlsx = async () => {
    setExporting(true);
    try {
      const r = await api.get("/board", { params: { ...params_, format: "xlsx" }, responseType: "blob" });
      downloadBlob(r.data, `all_drivers_${rFrom && rTo ? `${rFrom}_to_${rTo}` : day}.xlsx`);
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-4 fade-up">
      <PageHeader title="ALL DRIVERS" subtitle="Daily fleet rent, commission & salary collection overview." actions={<div className="flex flex-wrap items-center gap-2"><DateRangeFilter from={rFrom} to={rTo} testId="board-range" onChange={({ from, to }) => setParams((prev) => { const n = new URLSearchParams(prev); if (from) n.set("from", from); else n.delete("from"); if (to) n.set("to", to); else n.delete("to"); return n; }, { replace: true })} /><DateStepper value={day} onChange={(d) => { setDay(d); setParams((prev) => { const n = new URLSearchParams(prev); n.set("date", d); n.delete("from"); n.delete("to"); return n; }, { replace: true }); }} /></div>} />
      {data ? <Kpis k={data.kpis} day={day} status={f.status} paymentType={f.payment_type} onToggleStatus={(s) => setF((prev) => ({ ...prev, status: s }))} /> : <div className="h-[92px]" />}
      {data && <DailyProgressReport k={data.kpis} day={day} status={f.status} onToggleStatus={(s) => setF((prev) => ({ ...prev, status: s }))} />}
      {data?.kpis?.by_city?.length > 1 && (
        <section className="r-card p-3" data-testid="board-city-summary">
          <div className="mb-2 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-[#101820]">
              <MapPin className="h-3.5 w-3.5 text-[#B91C1C]" />
              <span>City-wise Summary · {day}</span>
            </div>
            {f.city !== "all" && (
              <button
                type="button"
                onClick={() => setF((prev) => ({ ...prev, city: "all" }))}
                className="text-xs font-semibold text-[#B91C1C] hover:underline"
              >
                Show all cities
              </button>
            )}
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {data.kpis.by_city.map((c) => {
              const selCity = normalizeCity(f.city) === normalizeCity(c.city);
              return (
                <button
                  key={c.city}
                  type="button"
                  onClick={() => setF((prev) => ({ ...prev, city: selCity ? "all" : c.city }))}
                  data-testid={`board-city-card-${c.city}`}
                  className={`rounded-lg border p-2.5 text-left transition-all ${
                    selCity ? "border-[#B91C1C] bg-[#FEF2F2]" : "border-[#E5E7EB] bg-white hover:border-slate-300"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-xs font-bold uppercase text-[#101820]">{c.city}</span>
                    <span className="text-[11px] font-semibold text-[#64748B]">{c.payable} payable · {c.active} active</span>
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-x-2.5 gap-y-0.5 text-[11px] font-medium">
                    <span className="text-emerald-700">Paid {c.paid}</span>
                    <span className="text-amber-700">Pending {c.pending}</span>
                    <span className="text-rose-700">Not paid {c.unpaid}</span>
                    {c.rejected > 0 && <span className="text-red-700">Rej {c.rejected}</span>}
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[11px] text-[#475569]">
                    <span>Exp <b>{inr(c.expected)}</b></span>
                    <span className="text-[#B91C1C]">Out <b>{inr(c.outstanding)}</b></span>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      )}
      <section className="r-card overflow-hidden">
        <PlanTabs k={data?.kpis} paymentType={f.payment_type} onChange={(pt) => setF((prev) => ({ ...prev, payment_type: pt }))} />
        <div className="flex flex-wrap items-center justify-between gap-2 border-b p-3">
          <Filters f={f} setF={setF} staff={staff} cities={cities} searching={loading} hasFilters={hasFilters} onClear={clearFilters} />
          <div className="flex w-full flex-wrap gap-2 sm:w-auto">
            <Button variant="outline" className="h-9 flex-1 sm:flex-none" onClick={exportXlsx} disabled={exporting} data-testid="board-export-button">
              {exporting ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Download className="mr-1.5 h-4 w-4" />}
              Export Excel
            </Button>
            <Button variant="outline" className="h-9 flex-1 sm:flex-none" onClick={() => setSheetOpen(true)} data-testid="board-monthly-sheet-button">
              <FileSpreadsheet className="mr-1.5 h-4 w-4 text-[#047857]" />Monthly Excel Sheet
            </Button>
          </div>
        </div>
        <div className="max-h-[62vh] overflow-auto">
          <table className="data-table w-full min-w-[1180px] whitespace-nowrap" data-testid="board-table">
            <thead>
              <tr>
                {COLS.map(([k, l, n]) => <SortTh key={k} k={k} label={l} sort={sort} onSort={setSort} className={n ? "num" : ""} />)}
                <th />
              </tr>
            </thead>
            <tbody>
              {!data && <SkeletonRows cols={COLS.length + 1} />}
              {data?.rows.map((r) => {
                const vid = r.current_vehicle_id || splitVeh(r.vehicle_no)[0] || "—";
                const reg = splitVeh(r.vehicle_no)[1] || r.vehicle_no || "—";
                return (
                  <tr key={r.id} className="clickable" onClick={() => nav(`/calendar?driver=${r.id}&month=${day.slice(0, 7)}`)} data-testid={`board-row-${r.id}`}>
                    <td className="font-medium">{r.name}</td>
                    <td className="font-mono text-xs">{r.driver_code}</td>
                    <td className="font-mono text-xs text-[#64748B]">{r.mobile}</td>
                    <td>{r.city}</td>
                    <td className="font-mono text-xs font-semibold">{vid}</td>
                    <td className="font-mono text-xs text-[#64748B]">{reg}</td>
                    <td><PlanCell r={r} /></td>
                    <td className="num">{r.expected ? inr(r.expected) : "—"}</td>
                    <td className="num">{r.submitted ? inr(r.submitted) : "—"}</td>
                    <td className="num">
                      {r.verified ? (
                        <div>
                          <div className="font-semibold text-[#047857]">{inr(r.verified)}</div>
                          {r.utr && <div className="font-mono text-[10px] text-[#64748B]">{r.utr}</div>}
                        </div>
                      ) : "—"}
                    </td>
                    <td className={`num font-semibold ${r.outstanding ? "text-[#B91C1C]" : "text-[#64748B]"}`}>{r.outstanding ? inr(r.outstanding) : "—"}</td>
                    <td><StatusPill status={r.status} testId={`board-status-${r.id}`} /></td>
                    <td className="text-[#64748B]">{r.staff || "—"}</td>
                    <td><ChevronRight className="h-4 w-4 text-[#94A3B8]" /></td>
                  </tr>
                );
              })}
              {data && !data.rows.length && <tr><td colSpan={COLS.length + 1}><EmptyState title="No drivers match these filters" testId="board-empty" /></td></tr>}
            </tbody>
          </table>
        </div>
        {data && <Pager page={page} pageSize={25} total={data.total} onPage={setPage} testId="board-pager" />}
      </section>
      <MonthlySheetDialog
        open={sheetOpen}
        onOpenChange={setSheetOpen}
        defaultScope="city"
        defaultCity={f.city !== "all" ? f.city : "Coimbatore"}
        defaultMonth={day.slice(0, 7)}
        onApplied={() => setRefreshKey((k) => k + 1)}
      />
    </div>
  );
}
