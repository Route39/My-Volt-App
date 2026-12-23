import { useEffect, useState } from "react";
import { api, errMsg } from "@/lib/api";
import { useUser } from "@/context/UserContext";
import { fmtDate } from "@/lib/format";

const when = (ts) => new Date(ts).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" });

export const ChangeHistory = ({ driverId, date, inactive, refreshKey }) => {
  const { user } = useUser();
  const isAdmin = user?.role === "admin";
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!isAdmin || !driverId) return undefined;
    let live = true;
    api.get(`/drivers/${driverId}/change-history`)
      .then((r) => { if (live) { setRows(r.data); setErr(""); } })
      .catch((e) => { if (live) setErr(errMsg(e)); });
    return () => { live = false; };
  }, [isAdmin, driverId, refreshKey]);
  if (!isAdmin || !driverId) return null;
  const list = (rows || []).filter((x) => !date || x.payment_date === date || `${x.prev} ${x.new}`.includes(date) || (inactive && /inactive|rejoin|relieved/i.test(x.action)));
  return (
    <section data-testid="change-history">
      <h3 className="mb-2 text-sm font-semibold">Change History</h3>
      <div className="max-h-80 divide-y overflow-y-auto rounded-md border bg-white">
        {err && <div className="p-3 text-xs text-red-600">{err}</div>}
        {!err && !list.length && <div className="p-3 text-xs text-muted-foreground">{rows ? "No changes recorded" : "Loading..."}</div>}
        {list.map((x) => (
          <div key={x.id} className="p-3 text-xs">
            <div className="font-semibold">{x.action}{x.payment_date ? ` · ${fmtDate(x.payment_date)}` : ""}</div>
            <div className="break-words">{[x.prev, x.new].filter(Boolean).join(" → ")}</div>
            <div className="text-muted-foreground">{x.user_name} ({x.user_role}) · {when(x.ts)}</div>
          </div>
        ))}
      </div>
    </section>
  );
};
