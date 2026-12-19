import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Loader2, Check, X, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { PageHeader, EmptyState } from "@/components/kit";

const TABS = [["pending", "Pending"], ["approved", "Approved"], ["rejected", "Rejected"], ["all", "All"]];
const PILL = { pending: "bg-amber-100 text-amber-800", approved: "bg-green-100 text-green-700", rejected: "bg-red-100 text-red-700" };
const fmtD = (d) => new Date(d + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", weekday: "short" });
const fmtDT = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "");

const ROW = { pending: "bg-amber-50", approved: "bg-green-50", rejected: "bg-red-50" };
const timeLeft = (r) => {
  if (r.status !== "pending" || !r.decision_deadline) return null;
  const ms = new Date(r.decision_deadline).getTime() - Date.now();
  if (ms <= 0) return { overdue: true, text: "Overdue" };
  const h = Math.floor(ms / 3600000), m = Math.floor((ms % 3600000) / 60000);
  return { overdue: false, text: `${h}h ${m}m left` };
};

export default function WeekOffRequestsPage() {
  const [tab, setTab] = useState("pending");
  const [items, setItems] = useState(null);
  const [busy, setBusy] = useState(null);
  const load = useCallback((silent) => {
    if (silent !== true) setItems(null);
    api.get("/week-off-requests", { params: { status: tab } })
      .then((r) => setItems(r.data.items || []))
      .catch(() => { setItems([]); toast.error("Could not load week-off requests"); });
  }, [tab]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const live = () => load(true);
    window.addEventListener("myvolt:week-off", live);
    const timer = setInterval(() => { if (!document.hidden) live(); }, 15000);
    return () => { window.removeEventListener("myvolt:week-off", live); clearInterval(timer); };
  }, [load]);

  const act = async (r, kind) => {
    let body = {};
    if (kind === "reject") {
      const reason = window.prompt("Reason for rejecting (optional)") ;
      if (reason === null) return;
      body = { reason };
    }
    setBusy(r.id + kind);
    try {
      const res = await api.post(`/week-off-requests/${r.id}/${kind}`, body);
      if (kind === "approve") {
        const sk = res.data.skipped || [];
        toast.success(sk.length ? `Approved. Skipped (already marked/paid): ${sk.join(", ")}` : "Week-off approved");
      } else toast.success("Week-off rejected");
      load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Action failed");
    } finally { setBusy(null); }
  };

  return (
    <div>
      <PageHeader title="Week-off Requests" subtitle="Approve driver week-offs. Until approved, rent stays due for that day."
        actions={<button onClick={load} className="inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-sm hover:bg-slate-50"><RefreshCw className="w-4 h-4" />Refresh</button>} />
      <div className="mb-4 flex flex-wrap gap-2">
        {TABS.map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)}
            className={`rounded-full border px-4 py-1.5 text-sm font-medium ${tab === k ? "border-red-600 bg-red-50 text-red-700" : "bg-white text-slate-600 hover:bg-slate-50"}`}>{l}</button>
        ))}
      </div>
      {items === null ? (
        <div className="flex justify-center py-16"><Loader2 className="w-6 h-6 animate-spin text-slate-400" /></div>
      ) : items.length === 0 ? (
        <EmptyState title="No week-off requests" />
      ) : (
        <div className="overflow-x-auto rounded-xl border bg-white">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
              <tr><th className="px-4 py-3">Driver</th><th className="px-4 py-3">City</th><th className="px-4 py-3">Dates</th><th className="px-4 py-3">Applied</th><th className="px-4 py-3">Status</th><th className="px-4 py-3 text-right">Action</th></tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.id} className={`border-t ${(r.overdue || timeLeft(r)?.overdue) ? "bg-red-100" : (ROW[r.status] || "")}`}>
                  <td className="px-4 py-3"><div className="font-semibold">{r.driver_name || "-"}</div><div className="text-xs text-slate-500">{r.driver_code || r.driver_id}</div></td>
                  <td className="px-4 py-3">{r.city || "-"}</td>
                  <td className="px-4 py-3"><div className="flex flex-wrap gap-1">{(r.dates || []).map((d) => <span key={d} className="rounded bg-slate-100 px-2 py-0.5 text-xs">{fmtD(d)}</span>)}</div>
                    {r.reject_reason && <div className="mt-1 text-xs text-red-600">Reason: {r.reject_reason}</div>}</td>
                  <td className="px-4 py-3 text-xs text-slate-500">{fmtDT(r.created_at)}{r.reviewed_by_name && <div>By {r.reviewed_by_name}</div>}</td>
                  <td className="px-4 py-3"><span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${PILL[r.status] || "bg-slate-100"}`}>{r.status}</span>
                    {(() => { const t = timeLeft(r); return t ? <div className={`mt-1 text-xs font-semibold ${t.overdue ? "text-red-600" : "text-amber-700"}`}>{t.text}</div> : null; })()}</td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    {r.status === "pending" && (<>
                      <button disabled={!!busy} onClick={() => act(r, "approve")} className="mr-2 inline-flex items-center gap-1 rounded-lg bg-green-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-green-700 disabled:opacity-50">
                        {busy === r.id + "approve" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}Approve</button>
                      <button disabled={!!busy} onClick={() => act(r, "reject")} className="inline-flex items-center gap-1 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-50">
                        {busy === r.id + "reject" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <X className="w-3.5 h-3.5" />}Reject</button>
                    </>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
