import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Loader2, Check, X, Eraser, Search, Users, UserCheck, UserX, Clock, CalendarX } from "lucide-react";
import { api } from "@/lib/api";
import { todayIso } from "@/lib/format";
import { PageHeader, EmptyState } from "@/components/kit";

const META = {
  present:  { label: "Present",    cls: "bg-green-50 text-green-700 ring-green-200",    dot: "bg-green-500" },
  half_day: { label: "Half Day",   cls: "bg-amber-50 text-amber-700 ring-amber-200",    dot: "bg-amber-500" },
  absent:   { label: "Absent",     cls: "bg-red-50 text-red-700 ring-red-200",          dot: "bg-red-500" },
  week_off: { label: "Week Off",   cls: "bg-purple-50 text-purple-700 ring-purple-200", dot: "bg-purple-500" },
  unmarked: { label: "Not marked", cls: "bg-slate-50 text-slate-600 ring-slate-200",    dot: "bg-slate-400" },
};
const KEYS = ["present", "half_day", "absent", "week_off", "unmarked"];
const FILTERS = [["all", "All"], ["unmarked", "Not marked"], ["present", "Present"], ["half_day", "Half Day"], ["absent", "Absent"], ["week_off", "Week Off"]];
const MAX_DAYS = 31;

const shift = (s, n) => { const d = new Date(s + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const rangeDays = (from, to) => {
  const out = [], today = todayIso();
  for (let s = from; s <= to && out.length < MAX_DAYS; s = shift(s, 1)) if (s <= today) out.push(s);
  return out;
};
const initials = (n = "") => n.split(" ").filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";
const rowPct = (r) => { const w = r.present + r.absent + r.unmarked; return w ? Math.round((r.present * 100) / w) : 0; };
const Avatar = ({ name }) => (
  <div className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-gradient-to-br from-red-500 to-orange-400 text-xs font-bold text-white">{initials(name)}</div>
);
const chip = (on) => `h-10 rounded-full border px-4 text-sm font-medium transition ${on ? "border-red-600 bg-red-600 text-white shadow-sm" : "bg-white text-slate-700 hover:bg-slate-50"}`;
const dateCls = "h-10 rounded-xl border bg-white px-3 text-sm outline-none focus:ring-2 focus:ring-red-200";

export default function AttendancePage() {
  const today = todayIso();
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const range = from !== to;
  const day = from;
  const [data, setData] = useState(null);
  const [q, setQ] = useState("");
  const [city, setCity] = useState("");
  const [filter, setFilter] = useState("all");
  const [sel, setSel] = useState(new Set());
  const [busy, setBusy] = useState(null);
  const [half, setHalf] = useState(null);

  const presets = [
    ["Today", today, today],
    ["Yesterday", shift(today, -1), shift(today, -1)],
    ["This Month", today.slice(0, 8) + "01", today],
  ];
  const setRange = (f, t) => { setFrom(f); setTo(t); };
  const onFrom = (v) => { if (!v) return; setFrom(v); if (v > to) setTo(v); };
  const onTo = (v) => { if (!v) return; setTo(v); if (v < from) setFrom(v); };

  const load = useCallback(() => {
    setData(null); setSel(new Set());
    const fail = (e) => { setData({ items: [], counts: {}, days: 0 }); toast.error(e?.response?.data?.detail || "Could not load attendance"); };
    if (!range) {
      api.get("/attendance", { params: { date: from } }).then((r) => setData(r.data)).catch(fail);
      return;
    }
    const days = rangeDays(from, to);
    Promise.all(days.map((d) => api.get("/attendance", { params: { date: d } }).then((r) => r.data.items || [])))
      .then((lists) => {
        const map = {};
        lists.forEach((items) => items.forEach((i) => {
          if (!map[i.driver_id]) map[i.driver_id] = { ...i, present: 0, half_day: 0, absent: 0, week_off: 0, unmarked: 0 };
          map[i.driver_id][KEYS.includes(i.status) ? i.status : "unmarked"] += 1;
        }));
        const rows = Object.values(map), counts = {};
        KEYS.forEach((k) => { counts[k] = rows.reduce((s, r) => s + r[k], 0); });
        setData({ items: rows, counts, days: days.length });
      }).catch(fail);
  }, [from, to, range]);
  useEffect(() => { load(); }, [load]);

  const all = data?.items || [];
  const cities = useMemo(() => [...new Set(all.map((i) => i.city).filter(Boolean))].sort(), [all]);
  const items = all.filter((i) => !city || i.city === city);
  const shown = items.filter((i) =>
    (filter === "all" || (range ? i[filter] > 0 : i.status === filter)) &&
    `${i.name} ${i.driver_code || ""} ${i.mobile || ""}`.toLowerCase().includes(q.toLowerCase()));
  const allSel = shown.length > 0 && shown.every((i) => sel.has(i.driver_id));
  const toggle = (id) => setSel((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const toggleAll = () => setSel(allSel ? new Set() : new Set(shown.map((i) => i.driver_id)));

  const mark = async (ids, status, extra = {}) => {
    if (!ids.length) { toast.error("Select drivers first"); return; }
    setBusy(status + (ids.length === 1 ? ids[0] : ""));
    try {
      const r = await api.post("/attendance", { date: day, driver_ids: ids, status, ...extra });
      toast.success(`${r.data.matched} driver(s) marked ${status === "clear" ? "cleared" : status}`);
      load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Could not mark attendance");
    } finally { setBusy(null); }
  };

  const c = {};
  KEYS.forEach((k) => { c[k] = range ? items.reduce((s, r) => s + r[k], 0) : items.filter((i) => (KEYS.includes(i.status) ? i.status : "unmarked") === k).length; });
  const future = !range && day > today;
  const canMark = !range && !future;
  const total = KEYS.reduce((s, k) => s + c[k], 0);
  const work = total - c.week_off;
  const pct = work ? Math.round((c.present * 100) / work) : 0;
  const unit = range ? "driver-days" : "";
  const cards = [
    ["Drivers", items.length, Users, "bg-slate-100 text-slate-700", ""],
    ["Present", c.present, UserCheck, "bg-green-100 text-green-700", `${pct}% attendance`],
    ["Absent", c.absent, UserX, "bg-red-100 text-red-700", unit],
    ["Not marked", c.unmarked, Clock, "bg-slate-100 text-slate-500", unit],
    ["Week Off", c.week_off, CalendarX, "bg-purple-100 text-purple-700", unit],
  ];
  const th = "px-3 py-3";

  return (
    <div>
      <PageHeader title="Driver Attendance" subtitle="Only Present drivers pay rent. Not marked = Absent (no rent)." />

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <button onClick={() => setCity("")} className={chip(!city)}>All Cities</button>
        {cities.map((x) => <button key={x} onClick={() => setCity(x)} className={chip(city === x)}>{x}</button>)}
      </div>
      <div className="mb-5 flex flex-wrap items-center gap-2">
        {presets.map(([l, f, t]) => <button key={l} onClick={() => setRange(f, t)} className={chip(from === f && to === t)}>{l}</button>)}
        <input type="date" value={from} max={today} onChange={(e) => onFrom(e.target.value)} className={dateCls} />
        <span className="text-slate-400">→</span>
        <input type="date" value={to} max={today} onChange={(e) => onTo(e.target.value)} className={dateCls} />
      </div>

      {range && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-blue-200 bg-blue-50 px-4 py-2.5 text-sm text-blue-800">
          <span>Summary <b>{from}</b> → <b>{to}</b> · {data?.days ?? "…"} day(s) (max {MAX_DAYS}). Pick a single day to mark attendance.</span>
          <button onClick={() => setRange(today, today)} className="rounded-lg border border-blue-300 bg-white px-3 py-1 font-semibold hover:bg-blue-100">Mark today</button>
        </div>
      )}

      <div className="mb-3 grid grid-cols-2 gap-3 lg:grid-cols-5">
        {cards.map(([l, v, Icon, cls, sub]) => (
          <div key={l} className="flex items-center gap-3 rounded-2xl border bg-white p-4 shadow-sm">
            <div className={`grid h-11 w-11 place-items-center rounded-xl ${cls}`}><Icon className="h-5 w-5" /></div>
            <div>
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">{l}</div>
              <div className="text-2xl font-bold text-slate-900">{v}</div>
              {sub && <div className={`text-xs ${l === "Present" ? "font-medium text-green-700" : "text-slate-400"}`}>{sub}</div>}
            </div>
          </div>
        ))}
      </div>
      {total > 0 && (
        <div className="mb-5 flex h-2 overflow-hidden rounded-full bg-slate-100">
          {KEYS.map((k) => <div key={k} className={META[k].dot} style={{ width: `${(c[k] * 100) / total}%` }} />)}
        </div>
      )}

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="relative"><Search className="absolute left-3 top-3 h-4 w-4 text-slate-400" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, ID, phone" className="h-10 w-64 rounded-xl border bg-white pl-9 pr-3 text-sm outline-none focus:ring-2 focus:ring-red-200" /></div>
        {FILTERS.map(([k, l]) => (
          <button key={k} onClick={() => setFilter(k)} className={chip(filter === k)}>
            {l}{!range && k !== "all" && <span className={`ml-1.5 rounded-full px-1.5 text-xs ${filter === k ? "bg-white/25" : "bg-slate-100"}`}>{c[k]}</span>}
          </button>
        ))}
      </div>

      {canMark && (
        <div className="sticky top-2 z-10 mb-3 flex flex-wrap items-center gap-2 rounded-xl border bg-white/95 p-2.5 text-sm shadow-sm backdrop-blur">
          <span className="px-1 font-semibold">{sel.size} selected</span>
          <button disabled={!!busy} onClick={() => mark([...sel], "present")} className="inline-flex items-center gap-1 rounded-lg bg-green-600 px-3 py-1.5 font-semibold text-white shadow-sm hover:bg-green-700 disabled:opacity-50"><Check className="h-4 w-4" />Mark Present</button>
          <button disabled={!!busy} onClick={() => mark([...sel], "absent")} className="inline-flex items-center gap-1 rounded-lg bg-red-600 px-3 py-1.5 font-semibold text-white shadow-sm hover:bg-red-700 disabled:opacity-50"><X className="h-4 w-4" />Mark Absent</button>
          <button disabled={!!busy} onClick={() => { if (!sel.size) { toast.error("Select drivers first"); return; } setHalf({ ids: [...sel], amount: "" }); }} className="inline-flex items-center gap-1 rounded-lg bg-amber-500 px-3 py-1.5 font-semibold text-white shadow-sm hover:bg-amber-600 disabled:opacity-50">½ Mark Half Day</button>
          <button disabled={!!busy} onClick={() => mark([...sel], "clear")} className="inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-slate-600 hover:bg-slate-50 disabled:opacity-50"><Eraser className="h-4 w-4" />Clear</button>
        </div>
      )}

      {data === null ? (
        <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-slate-400" /></div>
      ) : shown.length === 0 ? (
        <EmptyState title={future ? "Future dates cannot be marked" : "No drivers"} hint="Supervisors only see drivers assigned to them." />
      ) : (
        <div className="overflow-x-auto rounded-2xl border bg-white shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
              {range ? (
                <tr><th className="px-4 py-3">Driver</th><th className={th}>City</th><th className={th}>Supervisor</th>
                  <th className={`${th} text-center`}>P</th><th className={`${th} text-center`}>A</th><th className={`${th} text-center`}>WO</th><th className={`${th} text-center`}>Not marked</th><th className="px-4 py-3">Attendance</th></tr>
              ) : (
                <tr><th className="w-10 px-4 py-3"><input type="checkbox" checked={allSel} onChange={toggleAll} disabled={future} /></th>
                  <th className={th}>Driver</th><th className={th}>City</th><th className={th}>Supervisor</th><th className={th}>Status</th><th className="px-4 py-3 text-right">Mark</th></tr>
              )}
            </thead>
            <tbody className="divide-y">
              {shown.map((i) => {
                const driver = (
                  <div className="flex items-center gap-3"><Avatar name={i.name} />
                    <div><div className="font-semibold text-slate-900">{i.name}</div><div className="text-xs text-slate-500">{i.driver_code} · {i.mobile}</div></div></div>
                );
                if (range) {
                  const p = rowPct(i);
                  return (
                    <tr key={i.driver_id} className="hover:bg-slate-50">
                      <td className="px-4 py-3">{driver}</td><td className={th}>{i.city}</td><td className={`${th} text-slate-500`}>{i.supervisor_name || "-"}</td>
                      <td className={`${th} text-center font-semibold text-green-700`}>{i.present}{i.half_day ? ` +${i.half_day}½` : ""}</td>
                      <td className={`${th} text-center font-semibold text-red-700`}>{i.absent}</td>
                      <td className={`${th} text-center font-semibold text-purple-700`}>{i.week_off}</td>
                      <td className={`${th} text-center text-slate-500`}>{i.unmarked}</td>
                      <td className="px-4 py-3"><div className="flex items-center gap-2">
                        <div className="h-2 w-24 overflow-hidden rounded-full bg-slate-100"><div className={`h-full ${p >= 80 ? "bg-green-500" : p >= 50 ? "bg-amber-500" : "bg-red-500"}`} style={{ width: `${p}%` }} /></div>
                        <span className="text-xs font-semibold text-slate-600">{p}%</span></div></td>
                    </tr>
                  );
                }
                const m = META[i.status] || META.unmarked, on = sel.has(i.driver_id);
                return (
                  <tr key={i.driver_id} className={on ? "bg-red-50/50" : "hover:bg-slate-50"}>
                    <td className="px-4 py-3"><input type="checkbox" checked={on} onChange={() => toggle(i.driver_id)} disabled={future} /></td>
                    <td className={th}>{driver}</td>
                    <td className={th}>{i.city}</td>
                    <td className={`${th} text-slate-500`}>{i.supervisor_name || "-"}</td>
                    <td className={th}>
                      <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ${m.cls}`}><span className={`h-1.5 w-1.5 rounded-full ${m.dot}`} />{m.label}{i.half_amount ? ` · ₹${i.half_amount}` : ""}</span>
                      {i.marked_by_name && <div className="mt-1 text-[11px] text-slate-400">by {i.marked_by_name}</div>}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-right">
                      {canMark && i.status !== "week_off" && (
                        <div className="inline-flex overflow-hidden rounded-lg border shadow-sm">
                          <button disabled={!!busy || i.status === "present"} onClick={() => mark([i.driver_id], "present")}
                            className={`px-3 py-1.5 text-xs font-semibold ${i.status === "present" ? "bg-green-600 text-white" : "bg-white text-green-700 hover:bg-green-50"}`}>P</button>
                          <button disabled={!!busy || i.status === "half_day"} onClick={() => setHalf({ ids: [i.driver_id], amount: "" })}
                            className={`border-l px-3 py-1.5 text-xs font-semibold ${i.status === "half_day" ? "bg-amber-500 text-white" : "bg-white text-amber-700 hover:bg-amber-50"}`}>H</button>
                          <button disabled={!!busy || i.status === "absent"} onClick={() => mark([i.driver_id], "absent")}
                            className={`border-l px-3 py-1.5 text-xs font-semibold ${i.status === "absent" ? "bg-red-600 text-white" : "bg-white text-red-700 hover:bg-red-50"}`}>A</button>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {half && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-4" onClick={() => setHalf(null)}>
          <div className="w-full max-w-sm rounded-2xl bg-white p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
            <div className="text-lg font-bold text-slate-900">Mark Half Day</div>
            <div className="mt-1 text-sm text-slate-500">{half.ids.length} driver(s) · {day}. Enter the rent for this half day.</div>
            <input autoFocus type="number" min="1" step="1" value={half.amount}
              onChange={(e) => setHalf({ ...half, amount: e.target.value })}
              placeholder="Amount ₹ (empty = half of daily rent)"
              className="mt-4 h-11 w-full rounded-xl border px-3 text-sm outline-none focus:ring-2 focus:ring-amber-200" />
            <div className="mt-4 flex justify-end gap-2">
              <button onClick={() => setHalf(null)} className="rounded-lg border px-4 py-2 text-sm text-slate-600 hover:bg-slate-50">Cancel</button>
              <button disabled={!!busy}
                onClick={async () => {
                  const a = half.amount === "" ? undefined : Number(half.amount);
                  if (a !== undefined && !(a > 0)) { toast.error("Enter a valid amount"); return; }
                  await mark(half.ids, "half_day", a !== undefined ? { amount: a } : {});
                  setHalf(null);
                }}
                className="rounded-lg bg-amber-500 px-4 py-2 text-sm font-semibold text-white hover:bg-amber-600 disabled:opacity-50">Save Half Day</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
