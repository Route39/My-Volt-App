import { useState } from "react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";

const todayIst = () => new Date(Date.now() + 330 * 60000).toISOString().slice(0, 10);
const errMsg = (e) => {
  const d = e?.response?.data?.detail;
  return typeof d === "string" ? d : "Something went wrong";
};
const inp = "w-full rounded-md border px-3 py-2 text-sm";

export const DriverStatusActions = ({ driver, onChanged }) => {
  const [mode, setMode] = useState(null); // inactive | rejoin | history
  const [step, setStep] = useState(1);
  const [dt, setDt] = useState("");
  const [reason, setReason] = useState("");
  const [periods, setPeriods] = useState([]);
  const [busy, setBusy] = useState(false);
  const isInactive = driver?.status === "Inactive";
  const hasHistory = (driver?.inactive_periods || []).length > 0;

  const open = (m) => {
    setMode(m); setStep(1); setDt(todayIst()); setReason("");
    if (m === "history") {
      setPeriods((driver.inactive_periods || []).map((p) => ({
        relieving_date: p.relieving_date || "", relieving_reason: p.relieving_reason || "",
        rejoin_date: p.rejoin_date || "", rejoin_reason: p.rejoin_reason || "",
      })));
    }
  };
  const finish = (msg) => {
    toast.success(msg); setMode(null);
    if (onChanged) onChanged(); else window.location.reload();
  };

  const nextStep = () => {
    if (!dt) return toast.error("Please select a date");
    if (mode === "rejoin" && driver.relieving_date && dt < driver.relieving_date)
      return toast.error(`Rejoin date cannot be before inactive date (${driver.relieving_date})`);
    setStep(2);
  };

  const saveStatus = async () => {
    if (reason.trim().length < 2) return toast.error("Please enter a reason");
    setBusy(true);
    try {
      const res = await api.get(`/drivers/${driver.id}`);
      const d = res.data?.driver || res.data;
      const { _id, current_vehicle_id, inactive_periods, ...rest } = d;
      const body = mode === "inactive"
        ? { ...rest, status: "Inactive", relieving_date: dt, relieving_reason: reason.trim() }
        : { ...rest, status: "Active", rejoin_date: dt, rejoin_reason: reason.trim() };
      await api.put(`/drivers/${driver.id}`, body);
      finish(mode === "inactive" ? `Marked Inactive from ${dt}` : `Rejoined from ${dt} - rent starts again`);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };

  const saveHistory = async () => {
    setBusy(true);
    try {
      await api.put(`/drivers/${driver.id}/inactive-periods`, { periods });
      finish("Inactive history updated");
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };

  const setP = (i, k, v) => setPeriods((ps) => ps.map((p, j) => (j === i ? { ...p, [k]: v } : p)));
  const btn = "h-7 px-2 text-xs";

  return (
    <>
      {isInactive ? (
        <Button size="sm" variant="outline" className={`${btn} border-green-300 text-green-700`} onClick={() => open("rejoin")} data-testid="driver-rejoin-button">Rejoin</Button>
      ) : (
        <Button size="sm" variant="outline" className={`${btn} border-red-300 text-red-700`} onClick={() => open("inactive")} data-testid="driver-mark-inactive-button">Mark Inactive</Button>
      )}
      {hasHistory && (
        <Button size="sm" variant="outline" className={btn} onClick={() => open("history")} data-testid="driver-inactive-history-button">History</Button>
      )}

      <Dialog open={!!mode} onOpenChange={(o) => !o && setMode(null)}>
        <DialogContent className={mode === "history" ? "max-w-3xl" : "max-w-md"}>
          <DialogHeader>
            <DialogTitle>
              {mode === "inactive" && `Mark Inactive - ${driver?.name || ""}`}
              {mode === "rejoin" && `Rejoin - ${driver?.name || ""}`}
              {mode === "history" && `Inactive History - ${driver?.name || ""}`}
            </DialogTitle>
          </DialogHeader>

          {mode !== "history" && step === 1 && (
            <div className="space-y-3">
              <label className="text-xs font-semibold">{mode === "inactive" ? "INACTIVE FROM DATE *" : "REJOIN DATE *"}</label>
              <input type="date" className={inp} value={dt} onChange={(e) => setDt(e.target.value)} />
              <p className="text-xs text-muted-foreground">
                {mode === "inactive" ? "No rent will be charged from this date." : "Rent will start again from this date."}
              </p>
              <div className="flex justify-end"><Button onClick={nextStep}>Next</Button></div>
            </div>
          )}

          {mode !== "history" && step === 2 && (
            <div className="space-y-3">
              <p className="text-sm">Date: <b>{dt}</b></p>
              <label className="text-xs font-semibold">{mode === "inactive" ? "INACTIVE REASON *" : "REJOIN REASON *"}</label>
              <textarea className={inp} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Enter reason" autoFocus />
              <div className="flex justify-between">
                <Button variant="outline" onClick={() => setStep(1)}>Back</Button>
                <Button onClick={saveStatus} disabled={busy}>{busy ? "Saving..." : "Save"}</Button>
              </div>
            </div>
          )}

          {mode === "history" && (
            <div className="space-y-3">
              {periods.map((p, i) => (
                <div key={i} className="grid grid-cols-2 gap-2 rounded-md border p-3 md:grid-cols-4">
                  <div><label className="text-[10px] font-semibold">INACTIVE FROM</label>
                    <input type="date" className={inp} value={p.relieving_date} onChange={(e) => setP(i, "relieving_date", e.target.value)} /></div>
                  <div><label className="text-[10px] font-semibold">INACTIVE REASON</label>
                    <input className={inp} value={p.relieving_reason} onChange={(e) => setP(i, "relieving_reason", e.target.value)} /></div>
                  <div><label className="text-[10px] font-semibold">REJOINED ON</label>
                    <input type="date" className={inp} value={p.rejoin_date} onChange={(e) => setP(i, "rejoin_date", e.target.value)} /></div>
                  <div><label className="text-[10px] font-semibold">REJOIN REASON</label>
                    <input className={inp} value={p.rejoin_reason} onChange={(e) => setP(i, "rejoin_reason", e.target.value)} /></div>
                  <div className="col-span-full flex justify-end">
                    <Button size="sm" variant="outline" className="h-7 text-xs text-red-700" onClick={() => setPeriods((ps) => ps.filter((_, j) => j !== i))}>Remove</Button>
                  </div>
                </div>
              ))}
              <p className="text-xs text-muted-foreground">No rent is charged from "Inactive from" up to the day before "Rejoined on".</p>
              <div className="flex justify-end"><Button onClick={saveHistory} disabled={busy}>{busy ? "Saving..." : "Save Changes"}</Button></div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
};
