import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { CheckCircle2, X } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { fmtDate, fmtGroupDates, inr } from "@/lib/format";

export const DriverPaymentNotifier = () => {
  const navigate = useNavigate();
  const seenIdsRef = useRef(null);
  const activeToastIdsRef = useRef(new Set());

  useEffect(() => {
    let active = true;

    const dismissOne = (toastId) => {
      activeToastIdsRef.current.delete(toastId);
      toast.dismiss(toastId);
    };

    const clearAll = () => {
      const ids = Array.from(activeToastIdsRef.current);
      activeToastIdsRef.current.clear();
      ids.forEach((id) => toast.dismiss(id));
    };

    const poll = async () => {
      try {
        const { data } = await api.get("/payments/recent-app", { params: { limit: 15 } });
        if (!active) return;
        const items = data?.items || [];
        if (seenIdsRef.current === null) {
          seenIdsRef.current = new Set(items.map((x) => x.id));
          return;
        }
        const fresh = items.filter((x) => !seenIdsRef.current.has(x.id));
        if (fresh.length > 0) {
          fresh.forEach((x) => seenIdsRef.current.add(x.id));
          window.dispatchEvent(new Event("myvolt:driver-payment"));
          fresh.slice(0, 3).forEach((p) => {
            const tid = toast.custom(
              (t) => (
                <div
                  className="w-[356px] max-w-[calc(100vw-24px)] rounded-xl border border-emerald-200 bg-white p-3.5 shadow-lg"
                  data-testid="driver-payment-popup"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-emerald-100 text-emerald-700">
                        <CheckCircle2 className="h-4 w-4" />
                      </span>
                      <div className="min-w-0">
                        <div className="text-[11px] font-bold uppercase tracking-wide text-emerald-700">
                          Payment Received
                        </div>
                        <div className="truncate text-[13px] font-bold text-[#101820]">
                          {p.driver_name} paid {inr(p.amount)}
                        </div>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => dismissOne(t)}
                      aria-label="Close payment popup"
                      data-testid="payment-popup-close"
                      className="grid h-6 w-6 shrink-0 place-items-center rounded-md text-[#64748B] transition-colors hover:bg-slate-100 hover:text-[#101820]"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                  <div className="mt-1.5 pl-9 text-[12px] text-[#475569]">
                    For {fmtGroupDates(p.group_dates, p.payment_date)} · UTR <span className="font-mono">{p.utr || "—"}</span> ({p.method || "Razorpay"})
                  </div>
                  <div className="mt-2.5 flex items-center justify-end gap-2 pl-9">
                    <button
                      type="button"
                      onClick={clearAll}
                      data-testid="payment-popup-clear"
                      className="rounded-md border border-[#E5E7EB] bg-white px-2.5 py-1 text-xs font-semibold text-[#475569] transition-colors hover:border-red-200 hover:bg-red-50 hover:text-[#B91C1C]"
                    >
                      Clear
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        dismissOne(t);
                        navigate(`/transactions/${p.id}`);
                      }}
                      data-testid="payment-popup-view"
                      className="rounded-md bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white transition-colors hover:bg-emerald-700"
                    >
                      View
                    </button>
                  </div>
                </div>
              ),
              {
                duration: 12000,
                onDismiss: (t) => activeToastIdsRef.current.delete(t.id),
                onAutoClose: (t) => activeToastIdsRef.current.delete(t.id),
              }
            );
            activeToastIdsRef.current.add(tid);
          });
        }
      } catch {
        // ignore transient polling errors
      }
    };

    poll();
    const timer = setInterval(() => { if (!document.hidden) poll(); }, 30000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [navigate]);

  return null;
};
