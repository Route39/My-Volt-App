import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, Trash2, X } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";

export const NotificationBell = () => {
  const [data, setData] = useState({ items: [], unread: 0 });
  const [open, setOpen] = useState(false);
  const seqRef = useRef(0);
  const nav = useNavigate();

  const load = useCallback(() => {
    const reqSeq = ++seqRef.current;
    api.get("/notifications").then((r) => {
      if (reqSeq === seqRef.current) setData(r.data);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    window.addEventListener("myvolt:driver-payment", load);
    return () => {
      clearInterval(t);
      window.removeEventListener("myvolt:driver-payment", load);
    };
  }, [load]);

  const openItem = async (n) => {
    await api.post(`/notifications/${n.id}/read`);
    setOpen(false);
    load();
    if (n.type === "week_off_request") {
      nav("/week-off-requests");
    } else if (n.type === "driver_payment_received" && n.txn_id) {
      nav(`/transactions/${n.txn_id}`);
    } else if (n.driver_id && n.payment_date) {
      nav(`/calendar?driver=${n.driver_id}&month=${n.payment_date.slice(0, 7)}`);
    }
  };

  const removeItem = async (e, nid) => {
    e.stopPropagation();
    seqRef.current += 1;
    setData((prev) => {
      const nextItems = (prev.items || []).filter((x) => x.id !== nid);
      return { items: nextItems, unread: nextItems.filter((x) => !x.read).length };
    });
    await api.delete(`/notifications/${nid}`).catch(() => {});
  };

  const clearAll = async () => {
    seqRef.current += 1;
    setData({ items: [], unread: 0 });
    await api.delete("/notifications").catch(() => {});
  };

  return (
    <Popover open={open} onOpenChange={(o) => { setOpen(o); if (o) load(); }}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="icon" className="relative h-9 w-9" data-testid="notification-bell">
          <Bell className="h-4 w-4" />
          {data.unread > 0 && (
            <span data-testid="notification-unread-count" className="absolute -right-0.5 -top-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-[oklch(0.56_0.19_25)] px-1 text-[10px] font-semibold text-white">
              {data.unread}
            </span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[360px] p-0" data-testid="notification-panel">
        <div className="flex items-center justify-between gap-2 border-b px-3 py-2">
          <div className="flex items-center gap-1.5">
            <span className="text-sm font-semibold">Notifications</span>
            {data.unread > 0 && (
              <span className="rounded-full bg-red-50 px-1.5 py-0.5 text-[10px] font-semibold text-[#B91C1C]">
                {data.unread}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            {data.unread > 0 && (
              <button
                type="button"
                className="text-xs font-medium text-[var(--r39-green-text)] hover:underline"
                data-testid="notification-read-all"
                onClick={async () => { await api.post("/notifications/read-all"); load(); }}
              >
                Mark all read
              </button>
            )}
            {data.items.length > 0 && (
              <button
                type="button"
                className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium text-[#64748B] transition-colors hover:bg-red-50 hover:text-[#B91C1C]"
                data-testid="notification-clear-all"
                onClick={clearAll}
              >
                <Trash2 className="h-3 w-3" />
                Clear
              </button>
            )}
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="Close notifications"
              data-testid="notification-panel-close"
              className="grid h-6 w-6 place-items-center rounded text-[#64748B] transition-colors hover:bg-slate-100 hover:text-[#101820]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
        <div className="max-h-[360px] overflow-y-auto">
          {data.items.map((n) => (
            <div
              key={n.id}
              role="button"
              tabIndex={0}
              onClick={() => openItem(n)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  openItem(n);
                }
              }}
              data-testid={`notification-item-${n.id}`}
              className={`flex w-full cursor-pointer items-start justify-between gap-2 border-b px-3 py-2.5 text-left text-[13px] transition-colors hover:bg-muted ${n.read ? "text-muted-foreground" : ""}`}
            >
              <div className="flex min-w-0 gap-2">
                {!n.read && <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.type === "driver_payment_received" ? "bg-emerald-500" : "bg-[oklch(0.56_0.19_25)]"}`} />}
                <div className="min-w-0">
                  <div className="break-words">{n.message}</div>
                  <div className="mt-0.5 text-[11px] text-muted-foreground">{fmtDateTime(n.created_at)}</div>
                </div>
              </div>
              <button
                type="button"
                onClick={(e) => removeItem(e, n.id)}
                aria-label="Remove notification"
                data-testid={`notification-remove-${n.id}`}
                className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded text-[#94A3B8] transition-colors hover:bg-red-50 hover:text-[#B91C1C]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
          {!data.items.length && <div className="p-6 text-center text-sm text-muted-foreground">No notifications</div>}
        </div>
      </PopoverContent>
    </Popover>
  );
};
