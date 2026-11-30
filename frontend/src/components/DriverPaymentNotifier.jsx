import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { fmtDate, inr } from "@/lib/format";

export const DriverPaymentNotifier = () => {
  const navigate = useNavigate();
  const seenIdsRef = useRef(null);

  useEffect(() => {
    let active = true;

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
          const latest = fresh[0];
          toast.success(
            `Payment Received: ${latest.driver_name} paid ${inr(latest.amount)}`,
            {
              description: `For ${fmtDate(latest.payment_date)} · UTR ${latest.utr} (${latest.method || "Razorpay"})`,
              duration: 9000,
              action: {
                label: "View",
                onClick: () => navigate(`/transactions/${latest.id}`),
              },
            }
          );
        }
      } catch {
        // ignore transient polling errors
      }
    };

    poll();
    const timer = setInterval(poll, 10000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [navigate]);

  return null;
};
