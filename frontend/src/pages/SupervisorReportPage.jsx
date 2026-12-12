import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, errMsg } from "@/lib/api";
import { todayIso, inr, FLEET_CITIES } from "@/lib/format";

const BADGE = { Paid: "bg-green-100 text-green-700", Unpaid: "bg-red-100 text-red-700", "Partly paid": "bg-amber-100 text-amber-700", Pending: "bg-blue-100 text-blue-700", "No rent due": "bg-gray-100 text-gray-600" };
const MONEY = new Set([6, 8, 10]);
const CITIES = (FLEET_CITIES || []).map((c) => (typeof c === "string" ? c : c.value || c.name || c.label));

export default function SupervisorReportPage() {
  const today = todayIso();
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [city, setCity] = useState("all");
  const [sup, setSup] = useState("all");
  const [pay, setPay] = useState("all");
  const [staff, setStaff] = useState([]);
  const [data, setData] = useState({ title: "", columns: [], rows: [] });
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.get("/users/staff").then(({ data }) => setStaff(data || [])).catch(() => setStaff([])); }, []);

  const params = () => ({ date_from: from, date_to: to, city: city === "all" ? "" : city, supervisor_id: sup === "all" ? "" : sup, pay: pay === "all" ? "" : pay });

  const load = async () => {
    setBusy(true);
    try { const r = await api.get("/supervisor-report", { params: params() }); setData(r.data); }
    catch (e) { toast.error(errMsg(e)); }
    finally { setBusy(false); }
  };
  useEffect(() => { load(); }, [from, to, city, sup, pay]); // eslint-disable-line react-hooks/exhaustive-deps

  const exportXlsx = async () => {
    try {
      const r = await api.get("/supervisor-report", { params: { ...params(), format: "xlsx" }, responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      const el = document.createElement("a");
      el.href = url; el.download = `supervisor_report_${from}_${to}.xlsx`; el.click();
      URL.revokeObjectURL(url);
    } catch (e) { toast.error(errMsg(e)); }
  };

  const quick = (k) => { setTo(today); setFrom(k === "today" ? today : today.slice(0, 8) + "01"); };
  const tot = data.rows.reduce((t, r) => ({ paid: t.paid + r[6], unpaid: t.unpaid + r[8], pending: t.pending + r[10] }), { paid: 0, unpaid: 0, pending: 0 });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Supervisor Report</h1>
          <p className="text-sm text-muted-foreground">{data.title || "Drivers, supervisors and rent status"} · {data.rows.length} drivers</p>
        </div>
        <Button onClick={exportXlsx} variant="outline" data-testid="supervisor-report-export"><Download className="mr-2 h-4 w-4" />Export Excel</Button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" onClick={() => quick("today")}>Today</Button>
        <Button size="sm" variant="outline" onClick={() => quick("month")}>This month</Button>
        <Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="w-40" />
        <span className="text-sm text-muted-foreground">to</span>
        <Input type="date" value={to} onChange={(e) => setTo(e.target.value)} className="w-40" />
        <Select value={sup} onValueChange={setSup}>
          <SelectTrigger className="w-48"><SelectValue placeholder="All supervisors" /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All supervisors</SelectItem>
            <SelectItem value="none">No supervisor</SelectItem>
            {staff.map((s) => <SelectItem key={s.id} value={s.id}>{s.name}</SelectItem>)}
          </SelectContent>
        </Select>
        <Select value={city} onValueChange={setCity}>
          <SelectTrigger className="w-40"><SelectValue placeholder="All cities" /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All cities</SelectItem>
            {CITIES.map((c) => <SelectItem key={c} value={c}>{c}</SelectItem>)}
          </SelectContent>
        </Select>
        <Select value={pay} onValueChange={setPay}>
          <SelectTrigger className="w-40"><SelectValue placeholder="All" /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">Paid + Unpaid</SelectItem>
            <SelectItem value="paid">Paid only</SelectItem>
            <SelectItem value="unpaid">Unpaid only</SelectItem>
            <SelectItem value="pending">Pending verification</SelectItem>
          </SelectContent>
        </Select>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-xl border bg-card p-4"><div className="text-xs font-semibold uppercase text-muted-foreground">Paid</div><div className="text-2xl font-semibold text-green-700">{inr(tot.paid)}</div></div>
        <div className="rounded-xl border bg-card p-4"><div className="text-xs font-semibold uppercase text-muted-foreground">Unpaid</div><div className="text-2xl font-semibold text-red-700">{inr(tot.unpaid)}</div></div>
        <div className="rounded-xl border bg-card p-4"><div className="text-xs font-semibold uppercase text-muted-foreground">Pending verification</div><div className="text-2xl font-semibold text-blue-700">{inr(tot.pending)}</div></div>
      </div>

      <div className="overflow-x-auto rounded-xl border bg-card">
        <table className="w-full text-sm">
          <thead><tr className="border-b text-left text-xs uppercase text-muted-foreground">{data.columns.map((c) => <th key={c} className="px-3 py-3 font-semibold">{c}</th>)}</tr></thead>
          <tbody>
            {busy && <tr><td colSpan={12} className="px-3 py-6 text-center text-muted-foreground">Loading…</td></tr>}
            {!busy && data.rows.length === 0 && <tr><td colSpan={12} className="px-3 py-6 text-center text-muted-foreground">No drivers for these filters</td></tr>}
            {!busy && data.rows.map((r) => (
              <tr key={r[0] + r[1]} className="border-b last:border-0">
                {r.map((v, i) => (
                  <td key={i} className={`px-3 py-2.5 ${i === 0 ? "font-mono font-semibold" : ""}`}>
                    {i === 11 ? <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${BADGE[v] || ""}`}>{v}</span> : MONEY.has(i) ? inr(v) : v}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
