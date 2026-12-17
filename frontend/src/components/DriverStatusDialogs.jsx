import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Pencil, Trash2, Plus } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, errMsg } from "@/lib/api";
import { todayIso } from "@/lib/format";

const F = ({ label, children }) => <div className="space-y-1"><Label className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{label}</Label>{children}</div>;

// mode: "inactive" | "rejoin" — step 1 asks date, step 2 asks reason
export const InactiveRejoinDialog = ({ open, onOpenChange, driver, mode, onSaved }) => {
  const [step, setStep] = useState(1);
  const [date, setDate] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setStep(1); setDate(todayIso()); setReason(""); } }, [open]);
  if (!driver) return null;
  const isRejoin = mode === "rejoin";
  const minDate = isRejoin ? driver.relieving_date || undefined : driver.joining_date || undefined;
  const next = () => {
    if (!date) return toast.error("Select a date");
    if (isRejoin && driver.relieving_date && date <= driver.relieving_date) return toast.error(`Rejoin date must be after ${driver.relieving_date}`);
    if (!isRejoin && driver.joining_date && date < driver.joining_date) return toast.error(`Date cannot be before joining date ${driver.joining_date}`);
    setStep(2);
  };
  const save = async () => {
    if (reason.trim().length < 2) return toast.error("Enter a reason");
    setBusy(true);
    try {
      await api.post(`/drivers/${driver.id}/${isRejoin ? "rejoin" : "mark-inactive"}`, { date, reason: reason.trim() });
      toast.success(isRejoin ? `${driver.name} rejoined from ${date}` : `${driver.name} marked inactive from ${date}`);
      onOpenChange(false);
      onSaved && onSaved();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle>{isRejoin ? "Rejoin Driver" : "Mark Inactive"} — {driver.name}</DialogTitle>
          <DialogDescription>Step {step} of 2 · {step === 1 ? (isRejoin ? "Rent starts again from this date" : "No rent from this date") : "Enter the reason"}</DialogDescription>
        </DialogHeader>
        {step === 1 ? (
          <F label={isRejoin ? "REJOIN DATE" : "INACTIVE FROM DATE"}>
            <Input type="date" min={minDate} value={date} onChange={(e) => setDate(e.target.value)} data-testid="status-dlg-date" />
            {isRejoin && driver.relieving_date && <p className="text-[11px] text-muted-foreground">Inactive since {driver.relieving_date} ({driver.relieving_reason || "—"})</p>}
          </F>
        ) : (
          <F label={isRejoin ? "REJOIN REASON *" : "INACTIVE REASON *"}>
            <p className="text-[11px] text-muted-foreground">Date: <b>{date}</b></p>
            <Input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Enter reason" data-testid="status-dlg-reason" />
          </F>
        )}
        <div className="flex justify-end gap-2 pt-2">
          {step === 2 && <Button variant="outline" onClick={() => setStep(1)} disabled={busy}>Back</Button>}
          {step === 1
            ? <Button onClick={next} data-testid="status-dlg-next">Next</Button>
            : <Button onClick={save} disabled={busy} className={isRejoin ? "bg-[#047857] hover:bg-[#065F46] text-white" : ""} variant={isRejoin ? "default" : "destructive"} data-testid="status-dlg-save">
                {busy ? "Saving…" : isRejoin ? "Rejoin" : "Mark Inactive"}
              </Button>}
        </div>
      </DialogContent>
    </Dialog>
  );
};

const BLANK = { relieving_date: "", relieving_reason: "", rejoin_date: "", rejoin_reason: "" };

export const InactivePeriodsDialog = ({ open, onOpenChange, driver, onSaved }) => {
  const [periods, setPeriods] = useState([]);
  const [editing, setEditing] = useState(null); // { idx: number | "new", ...fields }
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open && driver) { setPeriods(driver.inactive_periods || []); setEditing(null); } }, [open, driver]);
  if (!driver) return null;
  const setE = (k) => (e) => setEditing((p) => ({ ...p, [k]: e.target.value }));
  const done = (data) => { setPeriods(data?.inactive_periods || []); setEditing(null); onSaved && onSaved(); };
  const save = async () => {
    const { idx, ...body } = editing;
    if (!body.relieving_date || !body.rejoin_date) return toast.error("Select both dates");
    if (body.rejoin_date <= body.relieving_date) return toast.error("Rejoin date must be after inactive date");
    if (body.relieving_reason.trim().length < 2) return toast.error("Enter inactive reason");
    setBusy(true);
    try {
      const { data } = idx === "new"
        ? await api.post(`/drivers/${driver.id}/inactive-periods`, body)
        : await api.put(`/drivers/${driver.id}/inactive-periods/${idx}`, body);
      toast.success("Inactive period saved");
      done(data);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const remove = async (idx) => {
    const p = periods[idx];
    if (!window.confirm(`Delete inactive period ${p.relieving_date} → ${p.rejoin_date}? Rent will be charged for these days again.`)) return;
    setBusy(true);
    try {
      const { data } = await api.delete(`/drivers/${driver.id}/inactive-periods/${idx}`);
      toast.success("Inactive period deleted");
      done(data);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Inactive Periods — {driver.name}</DialogTitle>
          <DialogDescription>No rent is charged from the inactive date up to the day before the rejoin date.</DialogDescription>
        </DialogHeader>
        {driver.status === "Inactive" && driver.relieving_date && (
          <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            Currently inactive since <b>{driver.relieving_date}</b> ({driver.relieving_reason || "—"}). Use the Rejoin button to end it.
          </div>
        )}
        <div className="space-y-2">
          {!periods.length && <div className="text-sm text-muted-foreground py-2">No past inactive periods.</div>}
          {periods.map((p, idx) => (
            <div key={idx} className="flex items-start justify-between gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
              <div className="space-y-0.5">
                <div><b>{p.relieving_date}</b> → <b>{p.rejoin_date}</b></div>
                <div className="text-slate-600">Inactive: {p.relieving_reason || "—"}</div>
                <div className="text-slate-600">Rejoin: {p.rejoin_reason || "—"}</div>
                {p.edited_by && <div className="text-[10px] text-slate-400">Edited by {p.edited_by}</div>}
              </div>
              <div className="flex shrink-0">
                <Button size="icon" variant="ghost" className="h-7 w-7" title="Edit" disabled={busy} onClick={() => setEditing({ idx, relieving_date: p.relieving_date || "", relieving_reason: p.relieving_reason || "", rejoin_date: p.rejoin_date || "", rejoin_reason: p.rejoin_reason || "" })}><Pencil className="h-3.5 w-3.5" /></Button>
                <Button size="icon" variant="ghost" className="h-7 w-7 text-slate-400 hover:text-red-600" title="Delete" disabled={busy} onClick={() => remove(idx)}><Trash2 className="h-3.5 w-3.5" /></Button>
              </div>
            </div>
          ))}
        </div>
        {editing ? (
          <div className="grid grid-cols-2 gap-2 rounded-lg border border-slate-200 p-3">
            <div className="col-span-2 text-xs font-semibold uppercase tracking-wider text-slate-700">{editing.idx === "new" ? "Add in-between period" : "Edit period"}</div>
            <F label="INACTIVE DATE"><Input type="date" min={driver.joining_date || undefined} value={editing.relieving_date} onChange={setE("relieving_date")} /></F>
            <F label="REJOIN DATE"><Input type="date" min={editing.relieving_date || undefined} value={editing.rejoin_date} onChange={setE("rejoin_date")} /></F>
            <div className="col-span-2"><F label="INACTIVE REASON *"><Input value={editing.relieving_reason} onChange={setE("relieving_reason")} placeholder="Reason" /></F></div>
            <div className="col-span-2"><F label="REJOIN REASON"><Input value={editing.rejoin_reason} onChange={setE("rejoin_reason")} placeholder="Reason" /></F></div>
            <div className="col-span-2 flex justify-end gap-2 pt-1">
              <Button variant="outline" onClick={() => setEditing(null)} disabled={busy}>Cancel</Button>
              <Button onClick={save} disabled={busy}>{busy ? "Saving…" : "Save"}</Button>
            </div>
          </div>
        ) : (
          <Button variant="outline" onClick={() => setEditing({ idx: "new", ...BLANK })} disabled={busy}><Plus className="mr-1.5 h-4 w-4" /> Add in-between period</Button>
        )}
      </DialogContent>
    </Dialog>
  );
};
