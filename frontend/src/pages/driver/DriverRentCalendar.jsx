import { useState, useEffect, useRef } from "react";
import { ChevronLeft, ChevronRight, Calendar, Clock, AlertCircle, Sparkles, Loader2, LayoutGrid, ListFilter, Wallet, CheckCircle2, FileText, X, ShieldCheck, Upload } from "lucide-react";
import dapi from "../../lib/driverApi";
import { inr, fmtDateTime } from "../../lib/format";

export default function DriverRentCalendar({ onPayDay = null, onUploadRejectedProof = null, onSelectDay = null, onUnpaidDatesChange = null, compact = false, refreshKey = 0 }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [selectedDay, setSelectedDay] = useState(null);
  const scrollerRef = useRef(null);
  const selectedDateRef = useRef(null);
  const onSelectDayRef = useRef(onSelectDay);
  onSelectDayRef.current = onSelectDay;
  const onUnpaidDatesChangeRef = useRef(onUnpaidDatesChange);
  onUnpaidDatesChangeRef.current = onUnpaidDatesChange;
  const [statusFilter, setStatusFilter] = useState("all"); // "all", "week_off", "paid", "due"
  const [viewMode, setViewMode] = useState("filter"); // "filter" (clean filter list) vs "grid"
  const [inlineReceipt, setInlineReceipt] = useState({ loading: false, url: null });
  const [receiptModal, setReceiptModal] = useState(null);
  const MIN_YEAR = 2026;
  const MIN_MONTH = 12;
  const istNowStr = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const [istY, istM] = istNowStr.split("-").map(Number);
  const isBeforeMin = istY < MIN_YEAR || (istY === MIN_YEAR && istM < MIN_MONTH);
  const [year, setYear] = useState(isBeforeMin ? MIN_YEAR : istY);
  const [month, setMonth] = useState(isBeforeMin ? MIN_MONTH : istM);
  const canGoPrev = year > MIN_YEAR || (year === MIN_YEAR && month > MIN_MONTH);

  const selectDay = (d) => {
    selectedDateRef.current = d?.date || null;
    setSelectedDay(d);
    if (d) onSelectDayRef.current?.(d);
  };

  useEffect(() => {
    let active = true;
    setLoading(true);
    dapi.get(`/driver/calendar?year=${year}&month=${month}`)
      .then((res) => {
        if (!active) return;
        setData(res.data);
        if (Array.isArray(res.data.unpaid_dates)) onUnpaidDatesChangeRef.current?.(res.data.unpaid_dates);
        // Preserve previously selected date when refreshing after payment, otherwise default to today
        const todayIso = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
        const prevDate = selectedDateRef.current;
        const found =
          (prevDate && res.data.days.find((d) => d.date === prevDate)) ||
          res.data.days.find((d) => d.date === todayIso) ||
          res.data.days[res.data.days.length - 1];
        selectedDateRef.current = found?.date || null;
        setSelectedDay(found);
        if (found) onSelectDayRef.current?.(found);
      })
      .catch((e) => {
        if (active) console.error(e);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [year, month, refreshKey]);

  useEffect(() => {
    let active = true;
    let objectUrl = null;
    const isPaidDay = selectedDay && (selectedDay.status === "paid" || selectedDay.status === "verified" || selectedDay.status === "partial" || selectedDay.status === "pending");
    if (!isPaidDay || !selectedDay?.receipt_url) {
      setInlineReceipt({ loading: false, url: null });
      return undefined;
    }
    const apiPath = selectedDay.receipt_url.replace(/^\/api/, "");
    setInlineReceipt({ loading: true, url: null });
    dapi.get(apiPath, { responseType: "blob" })
      .then((res) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(res.data);
        setInlineReceipt({ loading: false, url: objectUrl });
      })
      .catch(() => {
        if (active) setInlineReceipt({ loading: false, url: null });
      });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedDay?.date, selectedDay?.receipt_url, selectedDay?.status]);

  useEffect(() => {
    return () => {
      if (receiptModal?.url) URL.revokeObjectURL(receiptModal.url);
    };
  }, [receiptModal?.url]);

  const openReceiptModal = async (day, customUrl = null, customTitle = null) => {
    const targetUrl = customUrl || day?.receipt_url;
    if (!targetUrl) return;
    const title = customTitle || `${day.payment_type === "commission" ? "Commission Receipt" : day.payment_type === "salary" ? "Collection Receipt" : "Rent Receipt"} · ${day.date}`;
    if (!customUrl && inlineReceipt.url) {
      setReceiptModal({
        loading: false,
        url: null,
        sharedUrl: inlineReceipt.url,
        title,
        utr: day.utr,
        amount: day.amount,
      });
      return;
    }
    const apiPath = targetUrl.replace(/^\/api/, "");
    setReceiptModal({ loading: true, url: null, sharedUrl: null, title, utr: day.utr, amount: day.amount });
    try {
      const res = await dapi.get(apiPath, { responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      setReceiptModal({ loading: false, url, sharedUrl: null, title, utr: day.utr, amount: day.amount });
    } catch {
      setReceiptModal(null);
    }
  };

  const prevMonth = () => {
    if (!canGoPrev) return;
    if (month === 1) {
      setYear(year - 1);
      setMonth(12);
    } else {
      setMonth(month - 1);
    }
  };

  const nextMonth = () => {
    if (month === 12) {
      setYear(year + 1);
      setMonth(1);
    } else {
      setMonth(month + 1);
    }
  };

  const days = data?.days || [];
  const isDayPaid = (d) => d.status === "paid" || d.status === "verified" || (d.status === "pending" && d.is_paid !== false);
  const isDayDue = (d) => d.status === "due" || d.status === "partial" || (d.status === "pending" && d.is_paid === false);
  const isDayWeekOff = (d) => Boolean(d.is_week_off || (d.reason || "").toLowerCase().includes("week off") || (d.status_label || "").toLowerCase().includes("week-off"));
  const weekOffDaysCount = days.filter(isDayWeekOff).length;
  const paidDaysCount = days.filter(isDayPaid).length;
  const dueDaysCount = days.filter(isDayDue).length;
  const rejectedDaysCount = days.filter((d) => d.status === "rejected").length;

  const matchesFilter = (d, filter = statusFilter) => {
    if (filter === "all") return true;
    if (filter === "week_off") return isDayWeekOff(d);
    if (filter === "paid") return isDayPaid(d);
    if (filter === "due") return isDayDue(d);
    if (filter === "rejected") return d.status === "rejected";
    return true;
  };

  const handleFilterChange = (nextFilter) => {
    setStatusFilter(nextFilter);
    if (nextFilter === "all") return;
    if (selectedDay && matchesFilter(selectedDay, nextFilter)) return;
    const todayIso = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
    const matching = days.filter((d) => matchesFilter(d, nextFilter));
    if (!matching.length) return;
    const target =
      matching.find((d) => d.date === todayIso) ||
      (nextFilter === "paid" ? matching[matching.length - 1] : matching[0]);
    if (target) selectDay(target);
  };

  useEffect(() => {
    if (loading || viewMode !== "filter" || !selectedDay?.date) return;
    const scroller = scrollerRef.current;
    if (!scroller) return;
    const chip = scroller.querySelector(`[data-testid="date-chip-${selectedDay.date}"]`);
    if (!chip) return;
    const targetLeft = chip.offsetLeft - (scroller.clientWidth - chip.offsetWidth) / 2;
    scroller.scrollTo({ left: Math.max(0, targetLeft), behavior: "smooth" });
  }, [selectedDay?.date, statusFilter, viewMode, loading]);

  return (
    <div className="rounded-3xl bg-white border border-slate-100 p-4 shadow-sm space-y-3.5" data-testid="driver-calendar-card">
      {/* Header with Month Navigation & View Toggle */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Calendar className="w-5 h-5 text-red-600" />
          <h2 className="text-base font-extrabold text-slate-900">
            {data?.month_name || "Month"} {year}
          </h2>
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={() => setViewMode(viewMode === "filter" ? "grid" : "filter")}
            className="p-1.5 px-2.5 rounded-xl text-xs font-bold text-slate-600 hover:bg-slate-100 flex items-center gap-1 transition-colors border border-slate-200"
            data-testid="toggle-cal-view-mode"
          >
            {viewMode === "filter" ? <LayoutGrid className="w-3.5 h-3.5" /> : <ListFilter className="w-3.5 h-3.5" />}
            <span>{viewMode === "filter" ? "Grid" : "Filter"}</span>
          </button>
          <button
            onClick={prevMonth}
            disabled={!canGoPrev}
            className="p-1.5 rounded-full hover:bg-slate-100 text-slate-600 transition-colors disabled:opacity-30 disabled:pointer-events-none"
            data-testid="cal-prev-month"
          >
            <ChevronLeft className="w-5 h-5" />
          </button>
          <button
            onClick={nextMonth}
            className="p-1.5 rounded-full hover:bg-slate-100 text-slate-600 transition-colors"
            data-testid="cal-next-month"
          >
            <ChevronRight className="w-5 h-5" />
          </button>
        </div>
      </div>

      {/* Filter Tabs / Pills */}
      <div className="flex flex-wrap items-center gap-1.5 text-xs" data-testid="cal-filter-tabs">
        <button
          onClick={() => handleFilterChange("all")}
          className={`px-3 py-1.5 rounded-full font-bold whitespace-nowrap transition-colors flex items-center gap-1 ${
            statusFilter === "all" ? "bg-slate-900 text-white shadow-sm" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
          }`}
          data-testid="filter-tab-all"
        >
          All ({days.length})
        </button>
        <button
          onClick={() => handleFilterChange("week_off")}
          className={`px-3 py-1.5 rounded-full font-bold whitespace-nowrap transition-colors flex items-center gap-1.5 ${
            statusFilter === "week_off"
              ? "bg-purple-700 text-white shadow-sm"
              : "bg-purple-50 text-purple-700 hover:bg-purple-100 border border-purple-200"
          }`}
          data-testid="filter-tab-week-off"
        >
          <Calendar className="w-3.5 h-3.5" /> Week-off ({weekOffDaysCount})
        </button>
        <button
          onClick={() => handleFilterChange("paid")}
          className={`px-3 py-1.5 rounded-full font-bold whitespace-nowrap transition-colors flex items-center gap-1 ${
            statusFilter === "paid"
              ? "bg-emerald-600 text-white shadow-sm"
              : "bg-emerald-50 text-emerald-700 hover:bg-emerald-100 border border-emerald-200"
          }`}
          data-testid="filter-tab-paid"
        >
          Paid ({paidDaysCount})
        </button>
        <button
          onClick={() => handleFilterChange("due")}
          className={`px-3 py-1.5 rounded-full font-bold whitespace-nowrap transition-colors flex items-center gap-1 ${
            statusFilter === "due"
              ? "bg-rose-600 text-white shadow-sm"
              : "bg-rose-50 text-rose-700 hover:bg-rose-100 border border-rose-200"
          }`}
          data-testid="filter-tab-due"
        >
          Due ({dueDaysCount})
        </button>
        {rejectedDaysCount > 0 && (
          <button
            onClick={() => handleFilterChange("rejected")}
            className={`px-3 py-1.5 rounded-full font-bold whitespace-nowrap transition-colors flex items-center gap-1 ${
              statusFilter === "rejected"
                ? "bg-red-700 text-white shadow-sm"
                : "bg-red-100 text-red-800 hover:bg-red-200 border border-red-300"
            }`}
            data-testid="filter-tab-rejected"
          >
            Rejected ({rejectedDaysCount})
          </button>
        )}
      </div>

      {loading ? (
        <div className="py-10 flex justify-center">
          <Loader2 className="w-6 h-6 animate-spin text-red-500" />
        </div>
      ) : viewMode === "filter" ? (
        /* Filter-like Horizontal Date List View */
        <div className="space-y-3" data-testid="cal-filter-view">
          <div ref={scrollerRef} className="flex gap-2 overflow-x-auto pb-2 pt-1 pr-4 no-scrollbar" data-testid="date-chips-scroller">
            {days.map((d) => {
              const isSel = selectedDay?.date === d.date;
              const isMatch = matchesFilter(d);
              const isDimmed = statusFilter !== "all" && !isMatch && !isSel;
              const isPreLaunch = d.status === "pre_launch" || d.status === "before_joining";
              const isInactive = d.status === "inactive";
              const isWeekOff = !isPreLaunch && !isInactive && isDayWeekOff(d);
              const isFree = !isPreLaunch && !isInactive && (isWeekOff || ((d.status === "rent_free" || d.is_free) && !d.attendance_pending));
              const isPaid = isDayPaid(d);
              const isDue = d.status === "due";
              const isRejected = d.status === "rejected";
              const isPending = d.status === "pending" && !isPaid;
              return (
                <button
                  key={d.date}
                  onClick={() => selectDay(d)}
                  data-testid={`date-chip-${d.date}`}
                  data-filter-match={isMatch ? "true" : "false"}
                  className={`shrink-0 w-14 py-2 px-1 rounded-2xl flex flex-col items-center justify-between text-center transition-all ${
                    isDimmed ? "opacity-50" : "opacity-100"
                  } ${
                    isSel
                      ? isPaid
                        ? "bg-emerald-600 text-white ring-2 ring-emerald-700 shadow-md scale-105"
                        : isWeekOff
                        ? "bg-purple-600 text-white ring-2 ring-purple-700 shadow-md scale-105"
                        : isInactive
                        ? "bg-slate-600 text-white ring-2 ring-slate-700 shadow-md scale-105"
                        : "bg-slate-900 text-white ring-2 ring-red-500 shadow-md scale-105"
                      : (isPreLaunch || isInactive)
                      ? "bg-slate-100 text-slate-500 border border-slate-200 opacity-75"
                      : isFree
                      ? "bg-purple-50 text-purple-950 border border-purple-200 hover:bg-purple-100"
                      : isPaid
                      ? "bg-emerald-100 text-emerald-950 border-2 border-emerald-400 hover:bg-emerald-200"
                      : isRejected
                      ? "bg-rose-100 text-rose-900 border-2 border-rose-400 hover:bg-rose-200"
                      : isPending
                      ? "bg-amber-50 text-amber-900 border border-amber-300 hover:bg-amber-100"
                      : isDue
                      ? "bg-rose-50 text-rose-950 border border-rose-200 hover:bg-rose-100"
                      : "bg-slate-50 text-slate-700 border border-slate-200 hover:bg-slate-100"
                  }`}
                >
                  <span className="text-[10px] font-semibold opacity-75 uppercase">{d.weekday}</span>
                  <span className="text-base font-black my-0.5">{d.day}</span>
                  {isPaid && d.amount > 0 ? (
                    <span className={`text-[9px] font-extrabold leading-none ${isSel ? "text-emerald-100" : "text-emerald-800"}`}>
                      {inr(d.amount)}
                    </span>
                  ) : isWeekOff ? (
                    <span className={`text-[9px] font-extrabold leading-none uppercase ${isSel ? "text-purple-100" : "text-purple-700"}`}>
                      OFF
                    </span>
                  ) : (
                    <span
                      className={`w-2 h-2 rounded-full ${
                        isFree ? "bg-purple-500" : isPaid ? "bg-emerald-500" : isRejected ? "bg-red-600" : isPending ? "bg-amber-500" : isDue ? "bg-rose-500" : "bg-slate-300"
                      }`}
                    />
                  )}
                </button>
              );
            })}
          </div>
        </div>
      ) : (
        /* Full Month Grid View */
        <>
          <div className="grid grid-cols-7 gap-1 text-center text-[11px] font-bold text-slate-400 uppercase tracking-wider">
            <div>Mon</div>
            <div>Tue</div>
            <div>Wed</div>
            <div>Thu</div>
            <div>Fri</div>
            <div>Sat</div>
            <div>Sun</div>
          </div>

          <div className="grid grid-cols-7 gap-1.5">
            {Array.from({ length: (new Date(year, month - 1, 1).getDay() + 6) % 7 }).map((_, i) => (
              <div key={`empty-${i}`} className="h-11 rounded-xl bg-transparent" />
            ))}

            {days.map((d) => {
              const isSel = selectedDay?.date === d.date;
              const isBeforeJoining = d.status === "before_joining" || d.status === "pre_launch";
              const isInactive = d.status === "inactive";
              const isWeekOff = !isBeforeJoining && !isInactive && isDayWeekOff(d);
              const isFree = !isBeforeJoining && !isInactive && (isWeekOff || ((d.status === "rent_free" || d.is_free) && !d.attendance_pending));
              const isPaid = isDayPaid(d);
              const isDue = d.status === "due";
              const isRejected = d.status === "rejected";
              const isPending = d.status === "pending" && !isPaid;

              return (
                <button
                  key={d.date}
                  onClick={() => selectDay(d)}
                  data-testid={`cal-day-${d.date}`}
                  className={`h-11 rounded-xl relative flex flex-col items-center justify-center font-bold text-xs transition-all ${
                    isSel ? (isPaid ? "ring-2 ring-emerald-600 scale-105 shadow-md z-10" : isWeekOff ? "ring-2 ring-purple-600 scale-105 shadow-md z-10" : isInactive ? "ring-2 ring-slate-600 scale-105 shadow-md z-10" : "ring-2 ring-red-500 scale-105 shadow-md z-10") : ""
                  } ${
                    (isBeforeJoining || isInactive)
                      ? "bg-slate-100 text-slate-500 border border-slate-200 opacity-75"
                      : isFree
                      ? "bg-purple-100 text-purple-900 border border-purple-300"
                      : isPaid
                      ? "bg-emerald-100 text-emerald-950 border-2 border-emerald-400"
                      : isRejected
                      ? "bg-red-100 text-red-900 border-2 border-red-400"
                      : isPending
                      ? "bg-amber-100 text-amber-900 border border-amber-300"
                      : isDue
                      ? "bg-rose-100 text-rose-900 border border-rose-300"
                      : "bg-slate-50 text-slate-600 border border-slate-100"
                  }`}
                >
                  <span>{d.day}</span>
                  {isPaid && d.amount > 0 ? (
                    <span className="text-[9px] font-extrabold text-emerald-800 leading-none">
                      {inr(d.amount)}
                    </span>
                  ) : isWeekOff ? (
                    <span className="text-[9px] font-extrabold text-purple-700 leading-none uppercase">
                      OFF
                    </span>
                  ) : (
                    <span
                      className={`w-1.5 h-1.5 rounded-full mt-0.5 ${
                        isFree ? "bg-purple-600" : isPaid ? "bg-emerald-600" : isRejected ? "bg-red-600" : isPending ? "bg-amber-500" : isDue ? "bg-rose-600" : "bg-transparent"
                      }`}
                    />
                  )}
                </button>
              );
            })}
          </div>

          {/* Legend */}
          <div className="flex items-center justify-between text-[11px] text-slate-500 pt-2 border-t border-slate-100 flex-wrap gap-2">
            <div className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-emerald-500" />
              <span>Paid</span>
            </div>
            <div className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-purple-500" />
              <span>Week-off</span>
            </div>
            <div className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-rose-500" />
              <span>Due</span>
            </div>
          </div>
        </>
      )}

      {/* Selected Day Inspector (shared across Filter & Grid views) */}
      {!loading && selectedDay && (() => {
        const showCompact = compact && ["paid", "verified", "partial", "pending", "rejected", "rent_free", "joining"].includes(selectedDay.status);
        if (compact && !showCompact) return null;
        return (
        <div className={compact ? "space-y-2 animate-in fade-in" : "rounded-2xl bg-slate-50 border border-slate-200/90 p-4 space-y-2.5 animate-in fade-in"} data-testid="cal-selected-day-info">
          {!compact && (
            <>
          <div className="flex items-center justify-between">
            <div>
              <div className="text-xs font-bold text-slate-500">Selected Date</div>
              <div className="text-sm font-extrabold text-slate-900">
                {new Date(selectedDay.date + "T00:00:00").toLocaleDateString("en-IN", {
                  weekday: "long",
                  day: "numeric",
                  month: "long",
                  year: "numeric",
                })}
              </div>
            </div>
            <span
              className={`text-xs font-black px-3 py-1 rounded-full uppercase tracking-wider ${
                selectedDay.status === "paid" || selectedDay.status === "verified"
                  ? "bg-emerald-100 text-emerald-800 border border-emerald-300"
                  : selectedDay.status === "pre_launch" || selectedDay.status === "before_joining" || selectedDay.status === "inactive"
                  ? "bg-slate-100 text-slate-600 border border-slate-200"
                  : selectedDay.status === "rent_free" || selectedDay.is_free
                  ? "bg-purple-100 text-purple-800 border border-purple-300"
                  : selectedDay.status === "pending"
                  ? "bg-amber-100 text-amber-800 border border-amber-300"
                  : selectedDay.status === "rejected"
                  ? "bg-red-100 text-red-800 border border-red-300"
                  : "bg-rose-100 text-rose-800 border border-rose-300"
              }`}
            >
              {selectedDay.status_label || selectedDay.status}
            </span>
          </div>

          <div className="flex items-center justify-between text-xs pt-1 border-t border-slate-200">
            <span className="text-slate-600 font-medium">Daily Rent / Plan:</span>
            <span className="font-black text-sm text-slate-900">
              {selectedDay.status === "before_joining" ? (
                <span className="text-slate-500 font-bold">₹0 ({selectedDay.reason || "Before Joining"})</span>
              ) : selectedDay.status === "inactive" ? (
                <span className="text-slate-500 font-bold">₹0 (Relieved / Inactive)</span>
              ) : selectedDay.status === "pre_launch" ? (
                <span className="text-slate-500 font-bold">₹0 (Not Active)</span>
              ) : selectedDay.payment_type === "salary" ? (
                <span className="text-emerald-700 font-extrabold">Salary Plan (Enter Earnings)</span>
              ) : selectedDay.payment_type === "commission" ? (
                <span className="text-blue-700 font-extrabold">
                  Commission ({selectedDay.commission_pct || 50}/{100 - (selectedDay.commission_pct || 50)} · Enter Amount)
                </span>
              ) : selectedDay.is_free ? (
                <span className="text-purple-700 font-extrabold">
                  {isDayWeekOff(selectedDay) ? "₹0 (Week-off)" : selectedDay.attendance_pending ? "Attendance not marked yet" : "₹0 (No Rent)"}
                </span>
              ) : (
                inr(selectedDay.daily_rate ?? 0)
              )}
            </span>
          </div>
            </>
          )}

          {selectedDay.status === "before_joining" ? (
            <div className="rounded-xl bg-slate-100 border border-slate-200 p-2.5 text-xs text-slate-600 font-medium">
              {selectedDay.reason || "Before driver's rent start date."}
            </div>
          ) : selectedDay.status === "inactive" ? (
            <div className="rounded-xl bg-slate-100 border border-slate-200 p-2.5 text-xs text-slate-600 font-medium" data-testid="cal-day-inactive">
              {selectedDay.reason || "Relieved / Inactive period — ₹0 rent."}
            </div>
          ) : selectedDay.status === "pre_launch" ? (
            <div className="rounded-xl bg-slate-100 border border-slate-200 p-2.5 text-xs text-slate-600 font-medium">
              Before 1 Dec 2026.
            </div>
          ) : selectedDay.is_free && !(selectedDay.status === "paid" || selectedDay.status === "verified") ? (
            (selectedDay.is_week_off || (selectedDay.reason || "").toLowerCase().includes("week off")) ? (
              <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-3 space-y-1" data-testid="cal-day-week-off">
                <div className="text-xs font-bold text-emerald-900 flex items-center gap-1.5">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                  <span>You are on Week-off — No need to pay (₹0)</span>
                </div>
                <div className="text-[11px] text-emerald-800 font-medium">
                  This day is marked as Week-off on your calendar.
                </div>
              </div>
            ) : (
              <div className="rounded-xl bg-purple-100/70 border border-purple-200 p-2.5 space-y-1">
                <div className="text-xs font-bold text-purple-900 flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-purple-700" />
                  {selectedDay.attendance_pending ? "Attendance not marked yet — rent will show once you are marked Present" : (selectedDay.reason || "No Rent Day — ₹0 Due")}
                </div>
              </div>
            )
          ) : (selectedDay.status === "paid" || selectedDay.status === "verified" || selectedDay.status === "partial") && selectedDay.amount > 0 ? (
            <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-3 space-y-2.5 text-xs text-emerald-950" data-testid="cal-day-paid-receipt">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-emerald-800 font-extrabold text-sm">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                  <span>
                    {selectedDay.status === "partial"
                      ? "Partial Payment"
                      : selectedDay.payment_type === "commission"
                      ? "Commission Paid"
                      : selectedDay.payment_type === "salary"
                      ? "Collection Paid"
                      : "Rent Paid"} · {inr(selectedDay.amount)}
                  </span>
                </div>
                {selectedDay.receipt_url && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 border border-emerald-300 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                    <ShieldCheck className="w-3 h-3" /> Receipt Auto-Uploaded ✓
                  </span>
                )}
              </div>

              <div className="grid grid-cols-2 gap-2 rounded-lg bg-white/80 border border-emerald-200/70 p-2.5 text-[11px]">
                <div>
                  <div className="text-slate-500 font-medium">Bank UTR</div>
                  <div className="font-mono font-bold text-slate-900 break-all" data-testid="cal-day-utr">
                    {selectedDay.utr || "—"}
                  </div>
                </div>
                <div>
                  <div className="text-slate-500 font-medium">Method</div>
                  <div className="font-semibold text-slate-900">{selectedDay.method || "Razorpay"}</div>
                </div>
                {selectedDay.paid_at && (
                  <div className="col-span-2 pt-1 border-t border-emerald-100 flex items-center justify-between">
                    <span className="text-slate-500 font-medium">Paid At</span>
                    <span className="font-semibold text-slate-800">{fmtDateTime(selectedDay.paid_at)}</span>
                  </div>
                )}
              </div>

              {selectedDay.receipt_url && (
                <div className="space-y-2">
                  {inlineReceipt.url && (
                    <button
                      type="button"
                      onClick={() => openReceiptModal(selectedDay)}
                      className="block w-full rounded-xl border border-emerald-200 bg-white overflow-hidden hover:opacity-95 transition-opacity"
                      title="Tap to view full receipt"
                    >
                      <img
                        src={inlineReceipt.url}
                        alt={`Receipt ${selectedDay.date}`}
                        className="w-full max-h-44 object-contain bg-slate-50"
                      />
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => openReceiptModal(selectedDay)}
                    data-testid="cal-day-view-receipt-btn"
                    className="w-full py-2 px-3 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs flex items-center justify-center gap-1.5 transition-colors shadow-sm"
                  >
                    <FileText className="w-3.5 h-3.5" />
                    <span>View Receipt Screenshot</span>
                  </button>
                </div>
              )}

              {selectedDay.platform_screenshot_urls && Object.keys(selectedDay.platform_screenshot_urls).length > 0 && (
                <div className="pt-2 border-t border-emerald-200/80 space-y-1.5" data-testid="cal-day-platform-screenshots">
                  <div className="text-[11px] font-bold text-emerald-900">Ride Platform Screenshots</div>
                  <div className="flex flex-wrap gap-1.5">
                    {["rapido", "ola", "uber"].map((plat) =>
                      selectedDay.platform_screenshot_urls[plat] ? (
                        <button
                          key={plat}
                          type="button"
                          onClick={() =>
                            openReceiptModal(
                              selectedDay,
                              selectedDay.platform_screenshot_urls[plat],
                              `${plat.charAt(0).toUpperCase() + plat.slice(1)} Screenshot · ${selectedDay.date}`
                            )
                          }
                          data-testid={`cal-day-platform-btn-${plat}`}
                          className="flex-1 min-w-[85px] py-1.5 px-2.5 rounded-xl bg-white border border-emerald-300 hover:bg-emerald-100 text-[11px] font-bold text-emerald-900 capitalize transition-colors"
                        >
                          {plat} ✓
                        </button>
                      ) : null
                    )}
                  </div>
                </div>
              )}

              {selectedDay.status === "partial" && selectedDay.daily_rate > selectedDay.amount && onPayDay && (
                <button
                  type="button"
                  onClick={() => onPayDay({ ...selectedDay, daily_rate: Math.max(0, selectedDay.daily_rate - selectedDay.amount) })}
                  data-testid="cal-day-pay-btn"
                  className="w-full py-2 px-3 rounded-xl bg-red-600 hover:bg-red-700 text-white font-bold text-xs flex items-center justify-center gap-1.5 transition-colors shadow-sm"
                >
                  <Wallet className="w-3.5 h-3.5" />
                  <span>Pay Remaining ({inr(selectedDay.daily_rate - selectedDay.amount)})</span>
                </button>
              )}
            </div>
          ) : selectedDay.status === "rejected" ? (
            <div className="rounded-xl bg-red-50 border border-red-300 p-3 space-y-2.5 text-xs text-red-900" data-testid="cal-day-rejected-alert">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-red-700 font-extrabold text-sm">
                  <AlertCircle className="w-4 h-4 text-red-600 shrink-0" />
                  <span>Payment Rejected</span>
                </div>
                {selectedDay.rejected_amount > 0 && (
                  <span className="font-bold text-red-700 bg-red-100 px-2 py-0.5 rounded-full">
                    {inr(selectedDay.rejected_amount)}
                  </span>
                )}
              </div>
              <div className="text-xs text-red-800">
                Accounts Team Reason: <span className="font-bold underline">{selectedDay.reason || selectedDay.rejection_reason || "Payment invalid"}</span>
              </div>
              <div className="text-[11px] text-slate-600">
                Pay the exact amount online OR upload your completed payment screenshot for Accounts verification.
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {onPayDay && (
                  <button
                    type="button"
                    onClick={() => onPayDay({
                      ...selectedDay,
                      daily_rate: selectedDay.rejected_amount || selectedDay.daily_rate || 0,
                    })}
                    data-testid="cal-day-pay-btn"
                    className="w-full py-2.5 px-3 rounded-xl bg-red-600 hover:bg-red-700 text-white font-bold text-xs flex items-center justify-center gap-1.5 transition-colors shadow-sm"
                  >
                    <Wallet className="w-4 h-4 shrink-0" />
                    <span>
                      {selectedDay.payment_type === "commission"
                        ? "Pay Commission Now"
                        : selectedDay.payment_type === "salary"
                        ? "Pay Collection Now"
                        : `Pay Exact Amount (${inr(selectedDay.rejected_amount || selectedDay.daily_rate || 0)})`}
                    </span>
                  </button>
                )}
                {onUploadRejectedProof && (
                  <button
                    type="button"
                    onClick={() => onUploadRejectedProof(selectedDay)}
                    data-testid="cal-day-upload-proof-btn"
                    className="w-full py-2.5 px-3 rounded-xl bg-white hover:bg-red-100 text-red-700 border border-red-400 font-bold text-xs flex items-center justify-center gap-1.5 transition-colors shadow-sm"
                  >
                    <Upload className="w-4 h-4 shrink-0" />
                    <span>Send Paid Screenshot</span>
                  </button>
                )}
              </div>
            </div>
          ) : selectedDay.status === "pending" ? (
            <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-3 space-y-2.5 text-xs text-emerald-950" data-testid="cal-day-pending-receipt">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-emerald-800 font-extrabold text-sm">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                  <span>Paid · {inr(selectedDay.amount || 0)}</span>
                </div>
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 border border-amber-300 px-2 py-0.5 text-[10px] font-bold text-amber-900">
                  Paid · Pending Accounts
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2 rounded-lg bg-white/85 border border-amber-200/80 p-2.5 text-[11px]">
                <div>
                  <div className="text-slate-500 font-medium">Bank UTR</div>
                  <div className="font-mono font-bold text-slate-900 break-all" data-testid="cal-day-utr">
                    {selectedDay.utr || "—"}
                  </div>
                </div>
                <div>
                  <div className="text-slate-500 font-medium">Method</div>
                  <div className="font-semibold text-slate-900">{selectedDay.method || "Razorpay"}</div>
                </div>
              </div>
              {selectedDay.receipt_url && (
                <div className="space-y-2">
                  {inlineReceipt.url && (
                    <button
                      type="button"
                      onClick={() => openReceiptModal(selectedDay)}
                      className="block w-full rounded-xl border border-amber-200 bg-white overflow-hidden hover:opacity-95 transition-opacity"
                    >
                      <img src={inlineReceipt.url} alt={`Submitted proof ${selectedDay.date}`} className="w-full max-h-40 object-contain bg-slate-50" />
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => openReceiptModal(selectedDay)}
                    data-testid="cal-day-view-receipt-btn"
                    className="w-full py-2 px-3 rounded-xl bg-amber-600 hover:bg-amber-700 text-white font-bold text-xs flex items-center justify-center gap-1.5 transition-colors shadow-sm"
                  >
                    <FileText className="w-3.5 h-3.5" />
                    <span>View Submitted Receipt / Proof</span>
                  </button>
                </div>
              )}
              {selectedDay.platform_screenshot_urls && Object.keys(selectedDay.platform_screenshot_urls).length > 0 && (
                <div className="pt-2 border-t border-amber-200/80 flex flex-wrap gap-1.5">
                  {["rapido", "ola", "uber"].map((plat) =>
                    selectedDay.platform_screenshot_urls[plat] ? (
                      <button
                        key={plat}
                        type="button"
                        onClick={() =>
                          openReceiptModal(
                            selectedDay,
                            selectedDay.platform_screenshot_urls[plat],
                            `${plat.charAt(0).toUpperCase() + plat.slice(1)} Screenshot · ${selectedDay.date}`
                          )
                        }
                        className="flex-1 min-w-[85px] py-1.5 px-2.5 rounded-xl bg-white border border-amber-300 hover:bg-amber-100 text-[11px] font-bold text-amber-900 capitalize transition-colors"
                      >
                        {plat} ✓
                      </button>
                    ) : null
                  )}
                </div>
              )}
            </div>
          ) : selectedDay.status === "due" ? (
            <div className="rounded-xl bg-rose-50 border border-rose-200 p-3 space-y-2 text-xs text-rose-800 font-semibold">
              <div>
                {selectedDay.payment_type === "commission"
                  ? "Commission payment is due for this date. Type your payable amount & upload optional Rapido / Ola / Uber screenshots."
                  : selectedDay.payment_type === "salary"
                  ? "Enter today's earnings amount & upload optional Rapido / Ola / Uber screenshots to pay via Razorpay."
                  : `Payment is due for this date (${inr(selectedDay.daily_rate || 0)}). Pay online to clear dues.`}
              </div>
              {onPayDay && (
                <button
                  type="button"
                  onClick={() => onPayDay(selectedDay)}
                  data-testid="cal-day-pay-btn"
                  className="w-full py-2.5 px-3 rounded-xl bg-red-600 hover:bg-red-700 text-white font-bold text-xs flex items-center justify-center gap-1.5 transition-colors shadow-sm"
                >
                  <Wallet className="w-4 h-4" />
                  <span>
                    {selectedDay.payment_type === "commission"
                      ? "Pay Commission Now"
                      : selectedDay.payment_type === "salary"
                      ? "Pay Collection Now"
                      : `Pay Rent Now (${inr(selectedDay.daily_rate || 0)})`}
                  </span>
                </button>
              )}
            </div>
          ) : selectedDay.reason ? (
            <div className="text-[11px] text-slate-600 bg-slate-200/50 p-2 rounded-xl">
              {selectedDay.reason}
            </div>
          ) : null}
        </div>
        );
      })()}

      {receiptModal && (
        <div
          className="fixed inset-0 z-[95] flex items-center justify-center p-4 bg-slate-900/75 backdrop-blur-sm"
          onClick={() => setReceiptModal(null)}
          data-testid="cal-receipt-modal"
        >
          <div className="relative w-full max-w-sm rounded-3xl bg-white p-4 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between pb-2 border-b border-slate-100">
              <div>
                <div className="text-sm font-bold text-slate-900">{receiptModal.title}</div>
                <div className="text-[11px] text-slate-500">
                  {receiptModal.amount ? `${inr(receiptModal.amount)} · ` : ""}
                  {receiptModal.utr ? <span className="font-mono">UTR {receiptModal.utr}</span> : null}
                </div>
              </div>
              <button onClick={() => setReceiptModal(null)} className="p-1.5 rounded-full hover:bg-slate-100 text-slate-500">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="mt-3 flex items-center justify-center min-h-[260px] bg-slate-50 rounded-2xl overflow-hidden">
              {receiptModal.loading ? (
                <Loader2 className="w-6 h-6 animate-spin text-emerald-600" />
              ) : (
                <img src={receiptModal.url || receiptModal.sharedUrl} alt="Razorpay Receipt" className="w-full max-h-[65vh] object-contain" />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
