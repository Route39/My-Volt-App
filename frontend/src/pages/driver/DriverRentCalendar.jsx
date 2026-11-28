import { useState, useEffect } from "react";
import { ChevronLeft, ChevronRight, Calendar, CheckCircle2, Clock, AlertCircle, Sparkles, Loader2 } from "lucide-react";
import dapi from "../../lib/driverApi";
import { inr } from "../../lib/format";

export default function DriverRentCalendar() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [selectedDay, setSelectedDay] = useState(null);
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

  return (
    <div className="rounded-3xl bg-white border border-slate-100 p-4 shadow-sm space-y-4" data-testid="driver-calendar-card">
      {/* Header with Month Navigation */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Calendar className="w-5 h-5 text-red-600" />
          <h2 className="text-base font-extrabold text-slate-900">
            {data?.month_name || "Month"} {year}
          </h2>
        </div>
        <div className="flex items-center gap-1">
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

      {loading ? (
        <div className="py-12 flex justify-center">
          <Loader2 className="w-6 h-6 animate-spin text-red-500" />
        </div>
      ) : (
        <>
          {/* Days of Week Header */}
          <div className="grid grid-cols-7 gap-1 text-center text-[11px] font-bold text-slate-400 uppercase tracking-wider">
            <div>Mon</div>
            <div>Tue</div>
            <div>Wed</div>
            <div>Thu</div>
            <div>Fri</div>
            <div>Sat</div>
            <div>Sun</div>
          </div>

          {/* Days Grid */}
          <div className="grid grid-cols-7 gap-1.5">
            {/* Offset for first day of month */}
            {Array.from({ length: (new Date(year, month - 1, 1).getDay() + 6) % 7 }).map((_, i) => (
              <div key={`empty-${i}`} className="h-12 rounded-xl bg-transparent" />
            ))}

            {data?.days?.map((d) => {
              const isSelected = selectedDay?.date === d.date;
              const isPaid = d.status === "paid" || d.status === "verified";
              const isFree = d.status === "rent_free" || d.status === "joining" || d.is_free;
              const isPending = d.status === "pending";
              const isDue = d.status === "due";

              let bgStyle = "bg-slate-50 border-slate-100 text-slate-500";
              let dotColor = "bg-slate-300";

              if (isPaid) {
                bgStyle = "bg-emerald-50 border-emerald-200 text-emerald-900";
                dotColor = "bg-emerald-500";
              } else if (isFree) {
                bgStyle = "bg-purple-50 border-purple-200 text-purple-900";
                dotColor = "bg-purple-500";
              } else if (isPending) {
                bgStyle = "bg-amber-50 border-amber-200 text-amber-900";
                dotColor = "bg-amber-500";
              } else if (isDue) {
                bgStyle = "bg-rose-50 border-rose-200 text-rose-900";
                dotColor = "bg-rose-500";
              }

              return (
                <button
                  key={d.date}
                  type="button"
                  onClick={() => setSelectedDay(d)}
                  data-testid={`cal-day-${d.date}`}
                  className={`h-12 rounded-xl border p-1 flex flex-col items-center justify-between transition-all ${bgStyle} ${
                    isSelected ? "ring-2 ring-red-500 shadow-md font-extrabold" : "hover:border-slate-300"
                  }`}
                >
                  <span className="text-xs font-bold leading-none">{d.day}</span>
                  <div className={`w-2 h-2 rounded-full ${dotColor}`} />
                </button>
              );
            })}
          </div>

          {/* Legend */}
          <div className="flex items-center justify-around text-[10px] text-slate-500 pt-2 border-t border-slate-100 flex-wrap gap-2">
            <div className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-emerald-500" />
              <span>Paid</span>
            </div>
            <div className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-purple-500" />
              <span>No Rent (Free)</span>
            </div>
            <div className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-amber-500" />
              <span>Pending</span>
            </div>
            <div className="flex items-center gap-1">
              <span className="w-2 h-2 rounded-full bg-rose-500" />
              <span>Due</span>
            </div>
          </div>

          {/* Selected Day Detail Card */}
          {selectedDay && (
            <div className="rounded-2xl bg-slate-50 border border-slate-200/80 p-3.5 space-y-1.5 animate-in fade-in" data-testid="cal-selected-day-info">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-800">
                  {new Date(selectedDay.date + "T00:00:00").toLocaleDateString("en-IN", {
                    weekday: "short",
                    day: "numeric",
                    month: "short",
                    year: "numeric",
                  })}
                </span>
                <span
                  className={`text-[11px] font-extrabold px-2 py-0.5 rounded-full ${
                    selectedDay.status === "paid" || selectedDay.status === "verified"
                      ? "bg-emerald-100 text-emerald-800 border border-emerald-300"
                      : selectedDay.status === "rent_free" || selectedDay.is_free
                      ? "bg-purple-100 text-purple-800 border border-purple-300"
                      : selectedDay.status === "pending"
                      ? "bg-amber-100 text-amber-800 border border-amber-300"
                      : "bg-rose-100 text-rose-800 border border-rose-300"
                  }`}
                >
                  {selectedDay.status_label || selectedDay.status}
                </span>
              </div>
              <div className="flex items-center justify-between text-xs text-slate-600">
                <span>Daily Rent:</span>
                <span className="font-bold text-slate-900">
                  {selectedDay.is_free ? "₹0 (Waived)" : inr(selectedDay.daily_rate || 750)}
                </span>
              </div>
              {selectedDay.reason && (
                <div className="text-[11px] text-purple-700 bg-purple-100/50 p-2 rounded-xl font-medium mt-1">
                  🎉 {selectedDay.reason}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
