import { useEffect, useState } from "react";
import { Loader2, Pencil } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api, errMsg } from "@/lib/api";
import { inr, fmtDate } from "@/lib/format";

const Stat = ({ label, value, sub, tone = "text-foreground" }) => (
  <div className="rounded-lg border bg-white p-3">
    <div className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{label}</div>
    <div className={`mt-1 text-lg font-bold ${tone}`}>{value}</div>
    {sub ? <div className="text-[11px] text-muted-foreground">{sub}</div> : null}
  </div>
);

const Section = ({ title, count, children }) => (
  <div className="space-y-2">
    <div className="flex items-center justify-between">
      <h3 className="text-sm font-semibold">{title}</h3>
      {count !== undefined && <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-semibold">{count}</span>}
    </div>
    <div className="overflow-x-auto rounded-lg border">{children}</div>
  </div>
);

const Empty = ({ cols, text }) => (
  <tr><td colSpan={cols} className="py-5 text-center text-xs text-muted-foreground">{text}</td></tr>
);

const PALETTE = ["bg-sky-600", "bg-violet-600", "bg-emerald-600", "bg-orange-500", "bg-pink-600", "bg-teal-600", "bg-indigo-600", "bg-amber-600"];
const isoD = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const initials = (n) => (n || "?").split(" ").filter(Boolean).map((w) => w[0]).join("").slice(0, 2).toUpperCase();

const RideCalendar = ({ data }) => {
  const drivers = data.drivers || [];
  const daily = data.daily || [];
  const keys = [...new Set(drivers.map((d) => d.driver_code || d.driver_name))];
  daily.forEach((r) => { const k = r.driver_code || r.driver_name; if (!keys.includes(k)) keys.push(k); });
  const color = (k) => PALETTE[Math.max(0, keys.indexOf(k)) % PALETTE.length];
  const pay = {};
  daily.forEach((r) => { (pay[r.date] = pay[r.date] || []).push(r); });
  const todayS = isoD(new Date());
  const start = data.summary?.joining_date || todayS;
  const whoOn = (ds) => drivers.find((d) => d.from && d.from <= ds && ds <= (d.to || todayS));
  const months = [];
  const cur = new Date(`${start}T00:00:00`); cur.setDate(1);
  const end = new Date(`${todayS}T00:00:00`);
  while (cur <= end) { months.push(new Date(cur)); cur.setMonth(cur.getMonth() + 1); }
  months.reverse();
  const names = {};
  drivers.forEach((d) => { names[d.driver_code || d.driver_name] = d.driver_name; });
  daily.forEach((r) => { names[r.driver_code || r.driver_name] = r.driver_name; });
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Day-wise Rides</h3>
        <div className="flex flex-wrap items-center gap-3 text-[11px] text-muted-foreground">
          {keys.map((k) => (
            <span key={k} className="flex items-center gap-1"><span className={`inline-block h-3 w-3 rounded ${color(k)}`} />{names[k]}</span>
          ))}
          <span className="flex items-center gap-1"><span className="inline-block h-3 w-3 rounded bg-slate-500 opacity-40" />Pending</span>
          <span className="flex items-center gap-1"><span className="inline-block h-3 w-3 rounded bg-rose-100 ring-1 ring-rose-300" />Not paid</span>
        </div>
      </div>
      <div className="max-h-[380px] space-y-3 overflow-y-auto rounded-lg border bg-white p-3">
        {months.map((m) => {
          const y = m.getFullYear(), mo = m.getMonth();
          const days = new Date(y, mo + 1, 0).getDate();
          const lead = (new Date(y, mo, 1).getDay() + 6) % 7;
          let total = 0, paidDays = 0;
          const cells = [];
          for (let i = 0; i < lead; i++) cells.push(<div key={`b${i}`} />);
          for (let d = 1; d <= days; d++) {
            const ds = isoD(new Date(y, mo, d));
            const p = pay[ds];
            const drv = whoOn(ds);
            const k = p ? (p[0].driver_code || p[0].driver_name) : drv ? (drv.driver_code || drv.driver_name) : null;
            const amt = p ? p.reduce((a, r) => a + r.amount, 0) : 0;
            let cls = "bg-slate-50 text-slate-300";
            let st = "No driver";
            if (ds < start || ds > todayS) { cls = "bg-transparent text-slate-200"; st = ""; }
            else if (p && p.every((r) => r.status === "approved")) { cls = `${color(k)} text-white`; st = "Verified"; }
            else if (p) { cls = `${color(k)} text-white opacity-40`; st = "Pending"; }
            else if (drv) { cls = "bg-rose-50 text-rose-600 ring-1 ring-rose-200"; st = "Not paid"; }
            if (p) { total += amt; paidDays += 1; }
            cells.push(
              <div key={ds} className={`flex h-9 flex-col items-center justify-center rounded text-[9px] leading-tight ${cls}`}
                title={st ? `${ds} · ${k ? names[k] : "—"} · ${st}${p ? ` · ${inr(amt)}` : ""}` : ""}>
                <span className="opacity-80">{d}</span>
                {k && st && st !== "No driver" ? <span className="text-[10px] font-bold">{initials(names[k])}</span> : null}
              </div>
            );
          }
          return (
            <div key={`${y}-${mo}`}>
              <div className="mb-1 flex items-center justify-between text-xs">
                <span className="font-semibold">{m.toLocaleString("en-IN", { month: "long", year: "numeric" })}</span>
                <span className="text-muted-foreground">{paidDays} paid days · <span className="font-semibold text-foreground">{inr(total)}</span></span>
              </div>
              <div className="grid grid-cols-7 gap-1">
                {["M", "T", "W", "T", "F", "S", "S"].map((w, i) => <div key={`w${i}`} className="text-center text-[9px] font-semibold text-muted-foreground">{w}</div>)}
                {cells}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};

export const VehicleDetailsDialog = ({ open, onOpenChange, vehicle, onEdit }) => {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open || !vehicle) return;
    let active = true;
    setData(null);
    setError("");
    api.get(`/vehicles/${encodeURIComponent(vehicle.vehicle_id)}/details`)
      .then(({ data: d }) => active && setData(d))
      .catch((e) => active && setError(errMsg(e)));
    return () => { active = false; };
  }, [open, vehicle?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const s = data?.summary;
  const v = data?.vehicle || vehicle;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[860px] max-h-[90vh] overflow-y-auto" data-testid="vehicle-details-dialog">
        <DialogHeader>
          <DialogTitle className="flex flex-wrap items-center gap-2">
            <span className="font-mono">{v?.vehicle_id}</span>
            <span className="font-mono text-sm text-muted-foreground">{v?.reg_no}</span>
          </DialogTitle>
          <DialogDescription>
            {v?.city} · Supervisor: <span className="font-semibold text-foreground">{v?.supervisor_name || "Not assigned"}</span>
          </DialogDescription>
        </DialogHeader>
        {error ? (
          <div className="py-8 text-center text-sm text-red-600">{error}</div>
        ) : !data ? (
          <div className="flex justify-center py-10"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
        ) : (
          <div className="space-y-5">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <Stat label="Total Revenue" value={inr(s.total_revenue)} sub={`Since ${fmtDate(s.joining_date)}${s.pending_revenue ? ` · ${inr(s.pending_revenue)} pending` : ""}`} tone="text-emerald-700" />
              <Stat label="Paid Days" value={s.paid_days} sub={`${s.drivers_count} driver(s)`} />
              <Stat label="EV Issue Days" value={s.ev_issue_days} tone="text-amber-700" />
              <Stat label="Vehicle Issues" value={s.vehicle_issue_count} sub={inr(s.vehicle_issue_amount)} tone="text-red-700" />
            </div>
            <Section title="Driver History" count={data.drivers.length}>
              <table className="data-table w-full whitespace-nowrap text-xs">
                <thead><tr><th>DRIVER</th><th>FROM</th><th>TO</th><th className="text-right">AMOUNT</th><th>ASSIGNED BY</th></tr></thead>
                <tbody>
                  {data.drivers.map((d, i) => (
                    <tr key={`${d.driver_id}-${i}`}>
                      <td><div className="font-medium">{d.driver_name}</div><div className="font-mono text-[11px] text-muted-foreground">{d.driver_code}</div></td>
                      <td>{d.from ? fmtDate(d.from) : "—"}</td>
                      <td>{d.current ? <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">Current</span> : fmtDate(d.to)}</td>
                      <td className="text-right font-semibold">{inr(d.amount)}</td>
                      <td className="text-muted-foreground">{d.assigned_by || "—"}</td>
                    </tr>
                  ))}
                  {!data.drivers.length && <Empty cols={5} text="No driver has taken this vehicle yet" />}
                </tbody>
              </table>
            </Section>
            <RideCalendar data={data} />
            <Section title="EV Issues (breakdown days on Rent Calendar)" count={(data.ev_issues || []).length}>
              <table className="data-table w-full whitespace-nowrap text-xs">
                <thead><tr><th>DATE</th><th>DRIVER</th><th>REPLACEMENT</th><th>REASON</th><th>MARKED BY</th></tr></thead>
                <tbody>
                  {(data.ev_issues || []).map((e, i) => (
                    <tr key={`${e.date}-${i}`}>
                      <td>{fmtDate(e.date)}</td>
                      <td>{e.driver_name} <span className="font-mono text-[11px] text-muted-foreground">{e.driver_code}</span></td>
                      <td>{e.replacement_given ? `Yes${e.replacement_vehicle_id ? ` · ${e.replacement_vehicle_id}` : ""}` : "No (did not ride)"}</td>
                      <td className="max-w-[240px] truncate whitespace-normal">{e.reason || "—"}</td>
                      <td className="text-muted-foreground">{e.marked_by || "—"}</td>
                    </tr>
                  ))}
                  {!(data.ev_issues || []).length && <Empty cols={5} text="No EV issues" />}
                </tbody>
              </table>
            </Section>
            <Section title="Vehicle Issues (payments)" count={(data.vehicle_issues || []).length}>
              <table className="data-table w-full whitespace-nowrap text-xs">
                <thead><tr><th>DATE</th><th>DRIVER</th><th className="text-right">AMOUNT</th><th>STATUS</th><th>REASON</th></tr></thead>
                <tbody>
                  {(data.vehicle_issues || []).map((e, i) => (
                    <tr key={`${e.date}-${i}`}>
                      <td>{fmtDate(e.date)}</td>
                      <td>{e.driver_name} <span className="font-mono text-[11px] text-muted-foreground">{e.driver_code}</span></td>
                      <td className="text-right font-semibold">{inr(e.amount)}</td>
                      <td className="capitalize">{e.status}</td>
                      <td className="max-w-[240px] truncate whitespace-normal">{e.reason || "—"}</td>
                    </tr>
                  ))}
                  {!(data.vehicle_issues || []).length && <Empty cols={5} text="No vehicle issues" />}
                </tbody>
              </table>
            </Section>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => onOpenChange(false)}>Close</Button>
              {onEdit && <Button onClick={() => onEdit(v)}><Pencil className="mr-1.5 h-4 w-4" />Edit Vehicle</Button>}
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
};
