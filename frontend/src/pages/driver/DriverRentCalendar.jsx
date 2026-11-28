import { useState, useEffect } from "react";
import { ChevronLeft, ChevronRight, Calendar, CheckCircle2, Clock, AlertCircle, Sparkles, Loader2, LayoutGrid, ListFilter, ImagePlus } from "lucide-react";
import dapi from "../../lib/driverApi";
import { inr } from "../../lib/format";

export default function DriverRentCalendar({ onPayDay = null }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [selectedDay, setSelectedDay] = useState(null);
  const [statusFilter, setStatusFilter] = useState("all"); // "all", "rent_free", "paid", "due"
  const [viewMode, setViewMode] = useState("filter"); // "filter" (clean filter list) vs "grid"
  const now = new Date();
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState(now.getMonth() + 1);

  const fetchCal = async (y, m) => {
    setLoading(true);
    try {
      const res = await dapi.get(`/driver/calendar?year=${y}&month=${m}`);
      setData(res.data);
      // Default selected day to today if in current month
      const todayIso = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
      const found = res.data.days.find((d) => d.date === todayIso) || res.data.days[res.data.days.length - 1];
      setSelectedDay(found);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchCal(year, month);
  }, [year, month]);

  const prevMonth = () => {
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
  const freeDaysCount = days.filter((d) => d.status === "rent_free" || d.is_free).length;
  const paidDaysCount = days.filter((d) => d.status === "paid" || d.status === "verified").length;
  const dueDaysCount = days.filter((d) => d.status === "due").length;
  const rejectedDaysCount = days.filter((d) => d.status === "rejected").length;

  const filteredDays = days.filter((d) => {
    if (statusFilter === "all") return true;
    if (statusFilter === "rent_free") return d.status === "rent_free" || d.is_free;
    if (statusFilter === "paid") return d.status === "paid" || d.status === "verified";
    if (statusFilter === "due") return d.status === "due";
    if (statusFilter === "rejected") return d.status === "rejected";
    return true;
  });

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
            className="p-1.5 rounded-full hover:bg-slate-100 text-slate-600 transition-colors"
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
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1 text-xs no-scrollbar" data-testid="cal-filter-tabs">
        <button
          onClick={() => setStatusFilter("all")}
          className={`px-3 py-1.5 rounded-full font-bold whitespace-nowrap transition-colors flex items-center gap-1 ${
            statusFilter === "all" ? "bg-slate-900 text-white shadow-sm" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
          }`}
          data-testid="filter-tab-all"
        >
          All ({days.length})
        </button>
        <button
          onClick={() => setStatusFilter("rent_free")}
          className={`px-3 py-1.5 rounded-full font-bold whitespace-nowrap transition-colors flex items-center gap-1.5 ${
            statusFilter === "rent_free"
              ? "bg-purple-700 text-white shadow-sm"
              : "bg-purple-50 text-purple-700 hover:bg-purple-100 border border-purple-200"
          }`}
          data-testid="filter-tab-free"
        >
          <Sparkles className="w-3.5 h-3.5" /> Free Rent ({freeDaysCount})
        </button>
        <button
          onClick={() => setStatusFilter("paid")}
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
          onClick={() => setStatusFilter("due")}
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
            onClick={() => setStatusFilter("rejected")}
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
          <div className="flex gap-2 overflow-x-auto pb-2 pt-1 no-scrollbar" data-testid="date-chips-scroller">
            {filteredDays.map((d) => {
              const isSel = selectedDay?.date === d.date;
              const isFree = d.status === "rent_free" || d.is_free;
              const isPaid = d.status === "paid" || d.status === "verified";
              const isDue = d.status === "due";
              const isRejected = d.status === "rejected";
              const isPending = d.status === "pending";
              return (
                <button
                  key={d.date}
                  onClick={() => setSelectedDay(d)}
                  data-testid={`date-chip-${d.date}`}
                  className={`shrink-0 w-14 py-2 px-1 rounded-2xl flex flex-col items-center justify-between text-center transition-all ${
                    isSel
                      ? "bg-slate-900 text-white ring-2 ring-red-500 shadow-md scale-105"
                      : isFree
                      ? "bg-purple-50 text-purple-950 border border-purple-200 hover:bg-purple-100"
                      : isPaid
                      ? "bg-emerald-50 text-emerald-950 border border-emerald-200 hover:bg-emerald-100"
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
                  <span
                    className={`w-2 h-2 rounded-full ${
                      isFree ? "bg-purple-500" : isPaid ? "bg-emerald-500" : isRejected ? "bg-red-600" : isPending ? "bg-amber-500" : isDue ? "bg-rose-500" : "bg-slate-300"
                    }`}
                  />
                </button>
              );
            })}
          </div>

          {/* Selected Day Inspector */}
          {selectedDay && (
            <div className="rounded-2xl bg-slate-50 border border-slate-200/90 p-4 space-y-2.5 animate-in fade-in" data-testid="cal-selected-day-info">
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
                    <span className="text-slate-500 font-bold">₹0 (Before Joining)</span>
                  ) : selectedDay.payment_type === "salary" ? (
                    <span className="text-emerald-700 font-extrabold">Salary Plan (₹0 Rent)</span>
                  ) : selectedDay.payment_type === "commission" ? (
                    <span className="text-blue-700 font-extrabold">Commission Plan</span>
                  ) : selectedDay.is_free ? (
                    <span className="text-purple-700 font-extrabold">₹0 (Waived · Free)</span>
                  ) : (
                    inr(selectedDay.daily_rate ?? 0)
                  )}
                </span>
              </div>

              {selectedDay.status === "before_joining" ? (
                <div className="rounded-xl bg-slate-100 border border-slate-200 p-2.5 text-xs text-slate-600 font-medium">
                  Driver had not yet joined Route39 on this date. Vehicle rent starts strictly on the day after joining date.
                </div>
              ) : selectedDay.is_free ? (
                <div className="rounded-xl bg-purple-100/70 border border-purple-200 p-2.5 space-y-1">
                  <div className="text-xs font-bold text-purple-900 flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-purple-700" />
                    {selectedDay.reason || "App Launch Celebration - Free Rent Day!"}
                  </div>
                  <div className="text-[11px] text-purple-800 font-medium">
                    ⏰ Time window: 12:00 AM midnight to 11:59 PM (resumes 12:00 AM next day).
                  </div>
                </div>
              ) : selectedDay.status === "rejected" ? (
                <div className="rounded-xl bg-red-50 border border-red-300 p-3 space-y-2 text-xs text-red-900" data-testid="cal-day-rejected-alert">
                  <div className="flex items-center gap-1.5 text-red-700 font-extrabold text-sm">
                    <AlertCircle className="w-4 h-4 text-red-600 shrink-0" />
                    <span>Payment Receipt Rejected</span>
                  </div>
                  <div className="text-xs text-red-800">
                    Accounts Team Reason: <span className="font-bold underline">{selectedDay.reason || selectedDay.rejection_reason || "Receipt invalid"}</span>
                  </div>
                  <div className="text-[11px] text-slate-600">
                    Please upload a fresh, valid UPI payment screenshot for this date to clear your dues.
                  </div>
                  {onPayDay && (
                    <button
                      type="button"
                      onClick={() => onPayDay(selectedDay)}
                      data-testid="cal-day-reupload-btn"
                      className="w-full py-2.5 px-3 rounded-xl bg-red-600 hover:bg-red-700 text-white font-bold text-xs flex items-center justify-center gap-1.5 transition-colors shadow-sm"
                    >
                      <ImagePlus className="w-4 h-4" />
                      <span>Re-upload Payment Screenshot</span>
                    </button>
                  )}
                </div>
              ) : selectedDay.status === "pending" ? (
                <div className="rounded-xl bg-amber-50 border border-amber-200 p-2.5 text-xs text-amber-800 font-semibold flex items-center gap-2">
                  <Clock className="w-4 h-4 text-amber-600 shrink-0" />
                  <span>Payment screenshot submitted · Pending Accounts verification.</span>
                </div>
              ) : selectedDay.status === "due" ? (
                <div className="rounded-xl bg-rose-50 border border-rose-200 p-3 space-y-2 text-xs text-rose-800 font-semibold">
                  <div>Payment is due for this date ({inr(selectedDay.daily_rate || 750)}). Upload payment receipt screenshot to clear dues.</div>
                  {onPayDay && (
                    <button
                      type="button"
                      onClick={() => onPayDay(selectedDay)}
                      data-testid="cal-day-upload-btn"
                      className="w-full py-2.5 px-3 rounded-xl bg-red-600 hover:bg-red-700 text-white font-bold text-xs flex items-center justify-center gap-1.5 transition-colors shadow-sm"
                    >
                      <ImagePlus className="w-4 h-4" />
                      <span>Upload Payment Screenshot</span>
                    </button>
                  )}
                </div>
              ) : selectedDay.reason ? (
                <div className="text-[11px] text-slate-600 bg-slate-200/50 p-2 rounded-xl">
                  {selectedDay.reason}
                </div>
              ) : null}
            </div>
          )}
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
              <div key={`empty-${i}`} className="h-10 rounded-xl bg-transparent" />
            ))}

            {days.map((d) => {
              const isSel = selectedDay?.date === d.date;
              const isBeforeJoining = d.status === "before_joining";
              const isFree = d.status === "rent_free" || d.is_free;
              const isPaid = d.status === "paid" || d.status === "verified";
              const isDue = d.status === "due";
              const isRejected = d.status === "rejected";
              const isPending = d.status === "pending";

              return (
                <button
                  key={d.date}
                  onClick={() => setSelectedDay(d)}
                  data-testid={`cal-day-${d.date}`}
                  className={`h-10 rounded-xl relative flex flex-col items-center justify-center font-bold text-xs transition-all ${
                    isSel ? "ring-2 ring-red-500 scale-105 shadow-md z-10" : ""
                  } ${
                    isBeforeJoining
                      ? "bg-slate-50 text-slate-400 border border-slate-100 opacity-60"
                      : isFree
                      ? "bg-purple-100 text-purple-900 border border-purple-300"
                      : isPaid
                      ? "bg-emerald-100 text-emerald-900 border border-emerald-300"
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
                  <span
                    className={`w-1.5 h-1.5 rounded-full mt-0.5 ${
                      isFree ? "bg-purple-600" : isPaid ? "bg-emerald-600" : isRejected ? "bg-red-600" : isPending ? "bg-amber-500" : isDue ? "bg-rose-600" : "bg-transparent"
                    }`}
                  />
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
              <span>No Rent (Free)</span>
            </div>
            <div className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-rose-500" />
              <span>Due</span>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
