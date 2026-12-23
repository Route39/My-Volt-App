import DateRangeFilter from "@/components/DateRangeFilter";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { CalendarSearch, FileSpreadsheet, ChevronRight, RefreshCw, Search, UserX, Users, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { DriverSearch } from "@/components/DriverSearch";
import { DriverCard } from "@/components/DriverCard";
import { RentSummary } from "@/components/RentSummary";
import { RentCalendar } from "@/components/RentCalendar";
import { PaymentDialog } from "@/components/PaymentDialog";
import { DayDialog } from "@/components/DayDialog";
import { MonthlySheetDialog } from "@/components/MonthlySheetDialog";
import { TransactionsTable, HISTORY_COLS } from "@/components/TransactionsTable";
import { VehicleAssignDialog, AssignmentHistory } from "@/components/Vehicles";
import { DriverFormDialog } from "@/components/DriverDialogs";
import { StatusPill } from "@/components/StatusPill";
import { ChangeHistory } from "@/components/ChangeHistory";
import { useUser } from "@/context/UserContext";
import { PageHeader, StatCard, EmptyState, DateStepper } from "@/components/kit";
import { api, errMsg } from "@/lib/api";
import { fmtDate, inr, todayIso, FLEET_CITIES, normalizeCity } from "@/lib/format";
import { getCachedFilterState, hasCachedFilterState, fetchFilterState, saveFilterState, flushFilterState, clearFilterState } from "@/lib/filterStorage";
import { toast } from "sonner";

const parseMonth = (s) => {
  const [y, m] = (s || "").split("-").map(Number);
  const now = new Date();
  return y && m ? { y, m: m - 1 } : { y: now.getFullYear(), m: now.getMonth() };
};

const SCHEME_TABS = [
  ["all", "All Drivers"],
  ["rent", "Rental Basis"],
  ["commission", "Commission (50/50)"],
  ["salary", "Salary Basis"],
];

const STATUS_PILLS = [
  ["all", "All"],
  ["pending_all", "Pending / Not paid"],
  ["unpaid", "Not paid"],
  ["verified", "Paid Today"],
  ["pending", "Awaiting Verification"],
  ["rejected", "Rejected"],
  ["issues", "Week Off / Issues"],
];

const PlanBadge = ({ r }) => {
  if (r.payment_type === "commission") {
    return (
      <span className="inline-flex rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-bold text-blue-700">
        Comm ({r.commission_pct || 50}%)
      </span>
    );
  }
  if (r.payment_type === "salary") {
    return (
      <span className="inline-flex rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-bold text-emerald-700">
        Salary{r.salary ? ` · ${inr(r.salary)}` : ""}
      </span>
    );
  }
  return <span className="font-semibold text-slate-900">Rent · {inr(r.daily_rent)}</span>;
};

const CAL_DIR_KEY = "calendar_dir_state";
const DEFAULT_CAL_DIR = { schemeFilter: "all", statusFilter: "pending_all", cityFilter: "all", dirSearch: "" };

export default function CalendarPage() {
  const [params, setParams] = useSearchParams();
  const nav = useNavigate();
  const { hasRole } = useUser();
  const driverId = params.get("driver");
  const ym = parseMonth(params.get("month"));
  const [cal, setCal] = useState(null);
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(false);
  const [entry, setEntry] = useState(null);
  const [dayOpen, setDayOpen] = useState(null);
  const [changeVehicle, setChangeVehicle] = useState(false);
  const [editDriver, setEditDriver] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [syncingRzp, setSyncingRzp] = useState(false);
  const [selected, setSelected] = useState(null);

  const [board, setBoard] = useState(null);
  const [boardLoading, setBoardLoading] = useState(true);
  const [showDirectory, setShowDirectory] = useState(!driverId);
  const [hydrated, setHydrated] = useState(() => hasCachedFilterState(CAL_DIR_KEY));
  const [savedDirInit] = useState(() => getCachedFilterState(CAL_DIR_KEY, DEFAULT_CAL_DIR));
  const [boardDate, setBoardDate] = useState(() => todayIso());
  const [cr, setCr] = useState({ from: "", to: "" });
  const [schemeFilter, setSchemeFilter] = useState(savedDirInit.schemeFilter);
  const [statusFilter, setStatusFilter] = useState(savedDirInit.statusFilter);
  const [cityFilter, setCityFilter] = useState(savedDirInit.cityFilter);
  const [dirSearch, setDirSearch] = useState(savedDirInit.dirSearch);
  const boardReqRef = useRef(0);
  const calReqRef = useRef(0);

  useEffect(() => {
    if (hydrated) return;
    let active = true;
    fetchFilterState(CAL_DIR_KEY).then((v) => {
      if (!active) return;
      if (v) {
        if (v.schemeFilter) setSchemeFilter(v.schemeFilter);
        if (v.statusFilter) setStatusFilter(v.statusFilter);
        if (v.cityFilter) setCityFilter(v.cityFilter);
        if (v.dirSearch !== undefined) setDirSearch(v.dirSearch);
      }
      setHydrated(true);
    });
    return () => { active = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    saveFilterState(CAL_DIR_KEY, { schemeFilter, statusFilter, cityFilter, dirSearch });
  }, [hydrated, schemeFilter, statusFilter, cityFilter, dirSearch]);

  useEffect(() => () => flushFilterState(CAL_DIR_KEY), []);

  useEffect(() => {
    if (!driverId) setShowDirectory(true);
  }, [driverId]);

  const monthKey = `${ym.y}-${String(ym.m + 1).padStart(2, "0")}`;

  const loadBoard = useCallback(async () => {
    const reqId = ++boardReqRef.current;
    setBoardLoading(true);
    try {
      const r = await api.get("/board", { params: { date: boardDate, ...(cr.from && cr.to ? { date_from: cr.from, date_to: cr.to } : {}), page_size: 2000 } });
      if (reqId === boardReqRef.current) setBoard(r.data);
    } catch {
      // non-fatal
    } finally {
      if (reqId === boardReqRef.current) setBoardLoading(false);
    }
  }, [boardDate, cr.from, cr.to]);

  const load = useCallback(async ({ silent = false } = {}) => {
    if (!driverId) return setCal(null);
    const reqId = ++calReqRef.current;
    if (!silent) setLoading(true);
    try {
      const [y, m] = monthKey.split("-").map(Number);
      const [c, h] = await Promise.all([
        api.get(`/drivers/${driverId}/calendar`, { params: { year: y, month: m } }),
        api.get("/transactions", { params: { driver_id: driverId } }),
      ]);
      if (reqId !== calReqRef.current) return;
      setCal(c.data);
      setHistory(h.data);
    } catch (e) {
      if (!silent && reqId === calReqRef.current) toast.error(errMsg(e));
    } finally {
      if (!silent && reqId === calReqRef.current) setLoading(false);
    }
  }, [driverId, monthKey]);

  const refreshAll = useCallback((silent = false) => {
    load({ silent });
    loadBoard();
  }, [load, loadBoard]);

  useEffect(() => {
    loadBoard();
  }, [loadBoard]);

  const hasOpenModal = Boolean(dayOpen || editDriver || changeVehicle || entry || sheetOpen);

  useEffect(() => {
    const onFocus = () => { if (!document.hidden && !hasOpenModal) refreshAll(); };
    const onDriverPay = () => { if (!hasOpenModal) refreshAll(); };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    window.addEventListener("myvolt:driver-payment", onDriverPay);
    return () => {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
      window.removeEventListener("myvolt:driver-payment", onDriverPay);
    };
  }, [refreshAll, hasOpenModal]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (showDirectory || !driverId || hasOpenModal) return undefined;
    const id = setInterval(() => {
      if (!document.hidden) load({ silent: true });
    }, 15000);
    return () => clearInterval(id);
  }, [showDirectory, driverId, load, hasOpenModal]);

  const syncDriverRazorpay = async () => {
    if (!driverId || syncingRzp) return;
    setSyncingRzp(true);
    try {
      const { data } = await api.post("/admin/razorpay/reconcile", null, { params: { driver_id: driverId, days: 45 } });
      await refreshAll();
      if (data?.reconciled > 0) {
        toast.success(`Synced ${data.reconciled} Razorpay payment(s) for ${driver?.name || "driver"}`);
      } else {
        toast.success("All Razorpay payments for this driver are already up to date");
      }
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setSyncingRzp(false);
    }
  };

  const go = (id, month = monthKey) => {
    setParams({ driver: id, month });
    setShowDirectory(false);
  };

  const onDayClick = (day) => {
    setSelected(day.date);
    if (day.is_joining && !day.txns.length) {
      return toast.info("Joining date is rent-free — rent starts on the next day");
    }
    if (day.status === "inactive" && !day.txns.length) {
      return hasRole("admin") ? setDayOpen(day) : toast.info(day.reason || "Driver was inactive on this date");
    }
    if (day.txns.length || day.day_status?.no_ride) return setDayOpen(day);
    if (!hasRole("staff", "accounts", "admin")) return toast.info("No payment entered for this date");
    setEntry({ mode: "new", date: day.date });
  };

  const onRemoveStatus = async (day) => {
    try {
      await api.delete(`/drivers/${driver.id}/day-status/${day.date}`);
      toast.success("Day status removed");
      setDayOpen(null);
      refreshAll();
    } catch (e) {
      toast.error(errMsg(e));
    }
  };

  const driver = cal?.driver;
  const boardRows = useMemo(() => board?.rows || [], [board]);
  const cityBoardRows = useMemo(
    () => boardRows.filter((r) => cityFilter === "all" || normalizeCity(r.city) === normalizeCity(cityFilter)),
    [boardRows, cityFilter]
  );
  const k = useMemo(() => {
    if (!board) return {};
    if (cityFilter === "all") return board.kpis || {};
    const rows = cityBoardRows;
    const pend = ["unpaid", "partial", "pending", "rejected"];
    const rental = rows.filter((r) => r.payment_type === "rent");
    const comm = rows.filter((r) => r.payment_type === "commission");
    const sal = rows.filter((r) => r.payment_type === "salary");
    const rentalEl = rental.filter((r) => r.eligible);
    return {
      total_drivers: rows.length,
      active_drivers: rows.filter((r) => r.driver_status === "Active").length,
      paid: rows.filter((r) => r.status === "verified").length,
      verified: rentalEl.reduce((s, r) => s + Math.min(r.verified || 0, r.expected || 0), 0),
      verified_all: rows.reduce((s, r) => s + (r.verified || 0), 0),
      rental_total: rental.length,
      rental_pending: rentalEl.filter((r) => pend.includes(r.status)).length,
      rental_outstanding: rentalEl.reduce((s, r) => s + (r.outstanding || 0), 0),
      commission_total: comm.length,
      commission_pending: comm.filter((r) => r.eligible && pend.includes(r.status)).length,
      salary_total: sal.length,
      salary_pending: sal.filter((r) => r.eligible && pend.includes(r.status)).length,
    };
  }, [board, cityFilter, cityBoardRows]);

  const isTodayBoard = boardDate === todayIso();

  const dirCities = useMemo(() => {
    const set = new Set([...FLEET_CITIES, ...boardRows.map((r) => r.city).filter(Boolean)]);
    return [...set].sort();
  }, [boardRows]);

  const filteredDirRows = useMemo(() => {
    const q = dirSearch.trim().toLowerCase();
    return boardRows.filter((r) => {
      if (schemeFilter !== "all" && r.payment_type !== schemeFilter) return false;
      if (cityFilter !== "all" && normalizeCity(r.city) !== normalizeCity(cityFilter)) return false;
      if (statusFilter === "pending_all") {
        if (!["unpaid", "partial", "pending", "rejected"].includes(r.status)) return false;
      } else if (statusFilter === "issues") {
        if (!["week_off", "ev_issue", "other_issue"].includes(r.status)) return false;
      } else if (statusFilter !== "all" && r.status !== statusFilter) {
        return false;
      }
      if (q) {
        const hay = `${r.name || ""} ${r.driver_code || ""} ${r.mobile || ""} ${r.current_vehicle_id || ""} ${r.vehicle_no || ""} ${r.city || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [boardRows, schemeFilter, cityFilter, statusFilter, dirSearch]);

  const openReportPreset = (scheme, status) => {
    setSchemeFilter(scheme);
    setStatusFilter(status);
    setShowDirectory(true);
  };

  const monthTracking = useMemo(() => {
    if (!cal?.days) return null;
    const today = todayIso();
    let paidDays = 0;
    let unpaidDays = 0;
    let pendingDays = 0;
    let weekOffs = 0;
    let issueDays = 0;
    cal.days.forEach((d) => {
      if (d.status === "verified" || d.status === "partial") paidDays += 1;
      else if (d.status === "pending") pendingDays += 1;
      else if (d.status === "week_off") weekOffs += 1;
      else if (d.status === "ev_issue" || d.status === "other_issue") issueDays += 1;
      else if (d.status === "rejected" || (d.status === "none" && !d.is_joining && !d.rent_free && !d.disabled && d.date <= today)) unpaidDays += 1;
    });
    return { paidDays, unpaidDays, pendingDays, weekOffs, issueDays, collected: cal.month_summary?.verified || 0 };
  }, [cal]);

  return (
    <div className="space-y-4 fade-up">
      <PageHeader
        title="Rent Calendar"
        subtitle="Track Rental, Commission & Salary drivers, inspect pending reports, and manage daily calendars."
        actions={
          <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center">
            <Button
              variant={showDirectory ? "default" : "outline"}
              className="h-9 shrink-0"
              onClick={() => setShowDirectory((v) => !v)}
              data-testid="calendar-toggle-directory"
            >
              <Users className="mr-1.5 h-4 w-4" />
              {showDirectory && driverId ? "Back to Calendar" : "Pending / Drivers List"}
            </Button>
            {!showDirectory && driverId && hasRole("staff", "accounts", "admin") && (
              <Button
                variant="outline"
                className="h-9 shrink-0"
                onClick={syncDriverRazorpay}
                disabled={syncingRzp}
                data-testid="calendar-sync-razorpay-button"
              >
                <RefreshCw className={`mr-1.5 h-4 w-4 text-indigo-600 ${syncingRzp ? "animate-spin" : ""}`} />
                {syncingRzp ? "Syncing…" : "Sync Razorpay"}
              </Button>
            )}
            {hasRole("staff", "accounts", "admin") && (
              <Button variant="outline" className="h-9 shrink-0" onClick={() => setSheetOpen(true)} data-testid="calendar-monthly-sheet-button">
                <FileSpreadsheet className="mr-1.5 h-4 w-4 text-[#047857]" />Monthly Excel
              </Button>
            )}
            <div className="w-full sm:w-[360px]">
              <DriverSearch value={driver && driver.id === driverId ? driver : null} onSelect={(d) => go(d.id)} />
            </div>
          </div>
        }
      />

      {/* 5 Interactive Top Fleet & Pending Report KPI Cards */}
      <section className="grid grid-cols-1 gap-3 w375:grid-cols-2 lg:grid-cols-5" data-testid="calendar-top-kpis">
        <StatCard
          label="Active Drivers"
          value={board ? (k.active_drivers ?? k.total_drivers ?? 0) : "—"}
          hint={board ? `${k.total_drivers ?? 0} total · ${k.rental_total ?? 0} Rent · ${k.commission_total ?? 0} Comm · ${k.salary_total ?? 0} Salary` : "Loading…"}
          testId="cal-kpi-total-drivers"
          active={showDirectory && schemeFilter === "all" && statusFilter === "all"}
          onClick={() => openReportPreset("all", "all")}
        />
        <StatCard
          label="Rental Pending Report"
          value={board ? (k.rental_pending ?? 0) : "—"}
          tone="st-unpaid"
          hint={board ? `${inr(k.rental_outstanding || 0)} outstanding` : ""}
          testId="cal-kpi-rental-pending"
          active={showDirectory && schemeFilter === "rent" && statusFilter === "pending_all"}
          onClick={() => openReportPreset("rent", "pending_all")}
        />
        <StatCard
          label="Commission Pending"
          value={board ? (k.commission_pending ?? 0) : "—"}
          tone="st-pending"
          hint={board ? `of ${k.commission_total ?? 0} · 50/50 Split` : ""}
          testId="cal-kpi-commission-pending"
          active={showDirectory && schemeFilter === "commission" && statusFilter === "pending_all"}
          onClick={() => openReportPreset("commission", "pending_all")}
        />
        <StatCard
          label="Salary Pending"
          value={board ? (k.salary_pending ?? 0) : "—"}
          tone="st-partial"
          hint={board ? `of ${k.salary_total ?? 0} · Daily Collection` : ""}
          testId="cal-kpi-salary-pending"
          active={showDirectory && schemeFilter === "salary" && statusFilter === "pending_all"}
          onClick={() => openReportPreset("salary", "pending_all")}
        />
        <StatCard
          label={isTodayBoard ? "Paid Today (Verified)" : "Paid (Verified)"}
          value={board ? (k.paid ?? 0) : "—"}
          tone="st-verified"
          hint={board ? `${inr(k.verified_all ?? k.verified ?? 0)} collected${isTodayBoard ? " today" : ` on ${boardDate}`}` : ""}
          testId="cal-kpi-paid-today"
          active={showDirectory && schemeFilter === "all" && statusFilter === "verified"}
          onClick={() => openReportPreset("all", "verified")}
        />
      </section>

      {/* Drivers & Pending Reports Directory */}
      {(showDirectory || !driverId) && (
        <section className="r-card overflow-hidden" data-testid="calendar-directory-panel">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b bg-[#F8FAFB] px-3 py-2.5">
            <div className="flex flex-wrap items-center gap-1.5" data-testid="calendar-scheme-tabs">
              {SCHEME_TABS.map(([key, label]) => {
                const count =
                  key === "all" ? (k.total_drivers ?? cityBoardRows.length)
                  : key === "rent" ? (k.rental_total ?? 0)
                  : key === "commission" ? (k.commission_total ?? 0)
                  : (k.salary_total ?? 0);
                const active = schemeFilter === key;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setSchemeFilter(key)}
                    data-testid={`cal-scheme-tab-${key}`}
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
            <div className="flex flex-wrap items-center gap-3">
              <DateRangeFilter from={cr.from} to={cr.to} onChange={setCr} testId="cal-range" /><DateStepper value={boardDate} onChange={(d) => { setBoardDate(d); setCr({ from: "", to: "" }); }} />
              <span className="text-xs font-medium text-[#64748B]">
                Showing {filteredDirRows.length} driver{filteredDirRows.length !== 1 ? "s" : ""} · Click any row to open calendar
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 border-b p-3">
            <div className="relative w-full sm:w-[260px]">
              <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-[#94A3B8]" />
              <Input
                value={dirSearch}
                onChange={(e) => setDirSearch(e.target.value)}
                placeholder="Search name, ID, phone, vehicle…"
                className="h-9 pl-8 pr-8"
                data-testid="cal-dir-search"
              />
              {dirSearch && (
                <button
                  type="button"
                  onClick={() => setDirSearch("")}
                  className="absolute right-2.5 top-2.5 text-[#94A3B8] hover:text-slate-700"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
            <Select value={cityFilter} onValueChange={setCityFilter}>
              <SelectTrigger className="h-9 w-full w425:w-[150px]" data-testid="cal-dir-city"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All cities</SelectItem>
                {dirCities.map((c) => <SelectItem key={c} value={c}>{c}</SelectItem>)}
              </SelectContent>
            </Select>
            <div className="flex flex-wrap items-center gap-1" data-testid="cal-status-pills">
              {STATUS_PILLS.map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setStatusFilter(key)}
                  data-testid={`cal-status-pill-${key}`}
                  className={`rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
                    statusFilter === key
                      ? "border-[#17212B] bg-[#17212B] text-white"
                      : "border-[#E5E7EB] bg-white text-[#475569] hover:bg-slate-50"
                  }`}
                >
                  {key === "verified" ? (isTodayBoard ? "Paid Today" : "Paid") : label}
                </button>
              ))}
            </div>
            {(!isTodayBoard || schemeFilter !== "all" || statusFilter !== "all" || cityFilter !== "all" || dirSearch) && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-8 ml-auto"
                data-testid="cal-dir-filters-clear"
                onClick={() => {
                  setBoardDate(todayIso());
                  setSchemeFilter("all");
                  setStatusFilter("all");
                  setCityFilter("all");
                  setDirSearch("");
                  clearFilterState(CAL_DIR_KEY);
                }}
              >
                <X className="mr-1 h-3.5 w-3.5" />Clear
              </Button>
            )}
          </div>

          <div className="max-h-[420px] overflow-auto">
            <table className="data-table w-full min-w-[820px] whitespace-nowrap" data-testid="cal-directory-table">
              <thead>
                <tr>
                  <th>Driver</th>
                  <th>Plan</th>
                  <th>Vehicle</th>
                  <th>City</th>
                  <th>{cr.from && cr.to ? `Status (${cr.from} → ${cr.to})` : isTodayBoard ? "Today Status" : `Status (${boardDate})`}</th>
                  <th className="num">{isTodayBoard ? "Paid Today" : "Paid"}</th>
                  <th className="num">Due</th>
                  <th>UTR</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {boardLoading && !boardRows.length && (
                  <tr><td colSpan={9} className="py-8 text-center text-sm text-muted-foreground">Loading fleet status…</td></tr>
                )}
                {filteredDirRows.map((r) => (
                  <tr
                    key={r.id}
                    className={`clickable ${driverId === r.id ? "bg-[#FEF2F2]/60" : ""}`}
                    onClick={() => go(r.id, boardDate.slice(0, 7))}
                    data-testid={`cal-dir-row-${r.id}`}
                  >
                    <td>
                      <div className="font-medium text-foreground">{r.name}</div>
                      <div className="font-mono text-[11px] text-[#64748B]">{r.driver_code} · {r.mobile}</div>
                    </td>
                    <td><PlanBadge r={r} /></td>
                    <td>
                      <div className="font-mono text-xs font-semibold">{r.current_vehicle_id || "—"}</div>
                      {r.vehicle_no && <div className="font-mono text-[11px] text-[#64748B]">{r.vehicle_no}</div>}
                    </td>
                    <td>{r.city}</td>
                    <td><StatusPill status={r.status} /></td>
                    <td className="num font-semibold text-[#047857]">{r.verified ? inr(r.verified) : "—"}</td>
                    <td className={`num font-semibold ${r.outstanding ? "text-[#B91C1C]" : "text-[#64748B]"}`}>
                      {r.outstanding ? inr(r.outstanding) : "—"}
                    </td>
                    <td className="font-mono text-xs text-[#64748B]">{r.utr || "—"}</td>
                    <td className="text-right">
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#B91C1C]">
                        Calendar <ChevronRight className="h-4 w-4" />
                      </span>
                    </td>
                  </tr>
                ))}
                {!boardLoading && !filteredDirRows.length && (
                  <tr>
                    <td colSpan={9}>
                      <EmptyState title="No drivers match this filter" hint="Try selecting All Drivers or clearing search filters" testId="cal-directory-empty" />
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Selected Driver Full Calendar + Tracking View */}
      {cal && !showDirectory && (
        <div className="grid gap-4 w1200:grid-cols-[300px_1fr] w1440:grid-cols-[340px_1fr] w1920:grid-cols-[380px_1fr] w1200:grid-rows-[auto_1fr]">
          <DriverCard
            driver={driver}
            onChangeVehicle={hasRole("staff", "accounts", "admin") ? () => setChangeVehicle(true) : null}
            onEdit={hasRole("staff", "accounts", "admin") ? () => setEditDriver(true) : null}
          />
          <div className="order-last space-y-4 w1200:order-none w1200:col-start-1 w1200:row-start-2">
            <RentSummary title="Monthly financial summary" summary={cal.month_summary} prefix="month" paymentType={driver?.payment_type} />
            <RentSummary
              title={
                driver?.payment_type === "commission"
                  ? "Since commission start"
                  : driver?.payment_type === "salary"
                  ? "Since salary start"
                  : "Since rent start"
              }
              subtitle={
                driver?.payment_type === "commission"
                  ? `Commission collections from ${cal.rent_calc_start || driver?.rent_start_date || driver?.joining_date || "start"} to today`
                  : driver?.payment_type === "salary"
                  ? `Daily collections from ${cal.rent_calc_start || driver?.rent_start_date || driver?.joining_date || "start"} to today`
                  : cal.rent_calc_start && driver?.joining_date && cal.rent_calc_start > driver.joining_date
                  ? `Rent counted from ${cal.rent_calc_start} to today (joining date ${driver.joining_date} is rent-free)`
                  : `Rent counted from ${cal.rent_calc_start || driver?.rent_start_date || driver?.joining_date || "start"} to today`
              }
              summary={cal.overall_summary}
              prefix="overall"
              paymentType={driver?.payment_type}
            />
          </div>
          <div className="min-w-0 space-y-4 w1200:col-start-2 w1200:row-span-2 w1200:row-start-1">
            {driver?.status === "Inactive" && (
              <div
                className="flex flex-wrap items-start gap-3 rounded-lg border border-slate-300 bg-slate-100 px-4 py-3 text-slate-800"
                data-testid="cal-inactive-banner"
              >
                <UserX className="mt-0.5 h-5 w-5 shrink-0 text-slate-700" />
                <div className="min-w-0 flex-1 text-sm">
                  <div className="font-semibold">
                    Driver Marked Inactive
                    {driver.relieving_date ? ` · Effective ${fmtDate(driver.relieving_date)}` : ""}
                  </div>
                  <div className="mt-0.5 text-xs text-slate-600">
                    {driver.relieving_reason ? `Reason: ${driver.relieving_reason} · ` : ""}
                    No rent is charged from this date onwards. Driver App shows Inactive Account.
                  </div>
                </div>
              </div>
            )}
            {monthTracking && (
              <div className="grid grid-cols-3 gap-2 sm:grid-cols-6" data-testid="cal-month-tracking-strip">
                <div className="r-card px-3 py-2">
                  <div className="text-[10px] font-bold uppercase text-[#64748B]">Paid Days</div>
                  <div className="text-base font-bold text-[#047857]">{monthTracking.paidDays}</div>
                </div>
                <div className="r-card px-3 py-2">
                  <div className="text-[10px] font-bold uppercase text-[#64748B]">Not paid Days</div>
                  <div className={`text-base font-bold ${monthTracking.unpaidDays > 0 ? "text-[#B91C1C]" : "text-slate-700"}`}>{monthTracking.unpaidDays}</div>
                </div>
                <div className="r-card px-3 py-2">
                  <div className="text-[10px] font-bold uppercase text-[#64748B]">Pending Verif.</div>
                  <div className="text-base font-bold text-amber-700">{monthTracking.pendingDays}</div>
                </div>
                <div className="r-card px-3 py-2">
                  <div className="text-[10px] font-bold uppercase text-[#64748B]">Week Offs</div>
                  <div className="text-base font-bold text-slate-800">{monthTracking.weekOffs}</div>
                </div>
                <div className="r-card px-3 py-2">
                  <div className="text-[10px] font-bold uppercase text-[#64748B]">EV / Issues</div>
                  <div className="text-base font-bold text-blue-700">{monthTracking.issueDays}</div>
                </div>
                <div className="r-card px-3 py-2">
                  <div className="text-[10px] font-bold uppercase text-[#64748B]">Month Paid</div>
                  <div className="text-base font-bold text-[#047857]">{inr(monthTracking.collected)}</div>
                </div>
              </div>
            )}
            <RentCalendar
              ym={ym}
              loading={loading}
              days={cal.days}
              onDayClick={onDayClick}
              selectedDate={selected}
              weekOffsUsed={cal.week_offs_used || 0}
              weekOffLimit={cal.week_off_limit || 3}
              onMonthChange={(v) => go(driverId, `${v.y}-${String(v.m + 1).padStart(2, "0")}`)}
            />
            <section>
              <h3 className="mb-2 text-sm font-semibold">Payment history <span className="font-normal text-muted-foreground">· {history.length} transactions</span></h3>
              <TransactionsTable
                rows={history}
                cols={HISTORY_COLS}
                testId="driver-history-table"
                onRowClick={(t) => {
                  api.put("/user/state/txnNav", { value: { ids: ((history) || []).map((x) => x.id) } })
                    .catch(() => {})
                    .finally(() => nav(`/transactions/${t.id}`));
                }}
              />
            </section>
            <ChangeHistory driverId={driver.id} refreshKey={cal} />
            <AssignmentHistory items={driver.assignments || []} />
          </div>
        </div>
      )}

      {!cal && !showDirectory && !loading && (
        <div className="r-card p-8 text-center">
          <CalendarSearch className="mx-auto h-7 w-7 text-[var(--r39-green)]" />
          <p className="mt-3 text-sm font-medium">Select a driver from above to view their calendar.</p>
        </div>
      )}

      <VehicleAssignDialog open={changeVehicle} onOpenChange={setChangeVehicle} driver={driver} onSaved={refreshAll} />
      <DriverFormDialog open={editDriver} onOpenChange={setEditDriver} driver={driver} onSaved={refreshAll} />
      <MonthlySheetDialog
        open={sheetOpen}
        onOpenChange={setSheetOpen}
        defaultScope={driver ? "driver" : "city"}
        defaultDriver={driver}
        defaultCity={driver?.city || "Coimbatore"}
        defaultMonth={monthKey}
        onApplied={refreshAll}
      />
      <PaymentDialog
        open={!!entry}
        onOpenChange={(o) => !o && setEntry(null)}
        mode={entry?.mode}
        driver={driver}
        date={entry?.date}
        txn={entry?.txn}
        weekOffsUsed={cal?.week_offs_used || 0}
        weekOffLimit={cal?.week_off_limit || 3}
        onDone={refreshAll}
      />
      <DayDialog
        open={!!dayOpen}
        onOpenChange={(o) => !o && setDayOpen(null)}
        day={dayOpen}
        driverId={driver?.id}
        onRemoveStatus={onRemoveStatus}
        onDelete={refreshAll}
        onAddSplit={() => { setEntry({ mode: "split", date: dayOpen.date }); setDayOpen(null); }}
        onEdit={async (t) => {
          const { data } = await api.get(`/transactions/${t.id}`);
          setEntry({ mode: "edit", date: dayOpen.date, txn: data });
          setDayOpen(null);
        }}
        onResubmit={async (t) => {
          const { data } = await api.get(`/transactions/${t.id}`);
          setEntry({ mode: "resubmit", date: dayOpen.date, txn: data });
          setDayOpen(null);
        }}
      />
    </div>
  );
}
