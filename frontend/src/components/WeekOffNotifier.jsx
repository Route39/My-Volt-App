import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { CalendarDays, X } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";

const fmtD = (d) => new Date(d + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", weekday: "short" });

export const WeekOffNotifier = () => {
  const navigate = useNavigate();
  const seen = useRef(null);
  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const { data } = await api.get("/week-off-requests", { params: { status: "pending" } });
        if (!active) return;
        const items = data?.items || [];
        if (seen.current === null) { seen.current = new Set(items.map((x) => x.id)); return; }
        const fresh = items.filter((x) => !seen.current.has(x.id));
        if (!fresh.length) return;
        fresh.forEach((x) => seen.current.add(x.id));
        window.dispatchEvent(new Event("myvolt:week-off"));
        fresh.slice(0, 3).forEach((r) => {
          toast.custom((t) => (
            <div className="w-[356px] max-w-[calc(100vw-24px)] rounded-xl border border-amber-200 bg-white p-3.5 shadow-lg" data-testid="week-off-popup">
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-amber-100 text-amber-700"><CalendarDays className="h-4 w-4" /></span>
                  <div className="min-w-0">
                    <div className="text-[11px] font-bold uppercase tracking-wide text-amber-700">Week-off Request</div>
                    <div className="truncate text-[13px] font-bold text-[#101820]">{r.driver_name} ({r.driver_code || r.city})</div>
                  </div>
                </div>
                <button type="button" onClick={() => toast.dismiss(t)} aria-label="Close" className="grid h-6 w-6 shrink-0 place-items-center rounded-md text-[#64748B] hover:bg-slate-100"><X className="h-4 w-4" /></button>
              </div>
              <div className="mt-1.5 pl-9 text-[12px] text-[#475569]">{(r.dates || []).map(fmtD).join(", ")}</div>
              <div className="mt-2.5 flex justify-end pl-9">
                <button type="button" onClick={() => { toast.dismiss(t); navigate("/week-off-requests"); }}
                  className="rounded-md bg-amber-500 px-2.5 py-1 text-xs font-semibold text-white hover:bg-amber-600">Review</button>
              </div>
            </div>
          ), { duration: 15000 });
        });
      } catch { /* ignore polling errors */ }
    };
    poll();
    const timer = setInterval(() => { if (!document.hidden) poll(); }, 15000);
    return () => { active = false; clearInterval(timer); };
  }, [navigate]);
  return null;
};
