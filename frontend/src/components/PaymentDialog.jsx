import { useEffect, useRef, useState } from "react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { toast } from "sonner";
import { AlertTriangle, ImagePlus, Loader2, X } from "lucide-react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { AuthImage } from "@/components/AuthImage";
import { VehicleSelect, useVehicles } from "@/components/Vehicles";
import { UtrStatusLine, useUtrCheck } from "@/components/UtrCheck";
import { api, errMsg } from "@/lib/api";
import { fmtDate, inr } from "@/lib/format";
import CombinedRentForm from "@/components/CombinedRentForm";

const TITLES = { new: "ADD RENT PAYMENT", split: "ADD SPLIT PAYMENT", edit: "EDIT RENT PAYMENT", resubmit: "CORRECT & RESUBMIT", correct: "ADMIN CORRECTION" };
const METHODS = ["UPI", "Bank Transfer", "Cash", "Razorpay"];
const TYPES = ["image/jpeg", "image/png", "image/webp"];

const Screenshot = ({ file, existingId, uploading, scanning, onPick, onClear }) => {
  const ref = useRef();
  const pick = (f) => f && onPick(f);
  return (
    <div>
      <input ref={ref} type="file" accept=".jpg,.jpeg,.png,.webp" className="hidden" data-testid="payment-screenshot-input" onChange={(e) => { pick(e.target.files[0]); e.target.value = ""; }} />
      {file || existingId ? (
        <div className="relative flex items-center gap-3 rounded-md border p-2">
          {file ? <img src={file.preview} alt="Preview" className="h-20 w-16 rounded object-cover" data-testid="payment-screenshot-preview" /> : <AuthImage fileId={existingId} className="h-20 w-16 rounded" />}
          <div className="min-w-0 flex-1 text-xs">
            <div className="truncate font-medium">{file ? file.name : "Current screenshot"}</div>
            <div className="text-muted-foreground">{uploading ? "Uploading…" : scanning ? "Scanning payment screenshot…" : file ? "Uploaded" : "Kept unless replaced"}</div>
          </div>
          {uploading || scanning ? <Loader2 className="h-4 w-4 animate-spin" /> : (
            <div className="flex gap-1">
              <Button type="button" variant="outline" size="sm" onClick={() => ref.current.click()} data-testid="payment-screenshot-replace">Replace</Button>
              {file && <Button type="button" variant="ghost" size="icon" onClick={onClear} data-testid="payment-screenshot-clear"><X className="h-4 w-4" /></Button>}
            </div>
          )}
        </div>
      ) : (
        <button
          type="button"
          data-testid="payment-screenshot-dropzone"
          onClick={() => ref.current.click()}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => { e.preventDefault(); pick(e.dataTransfer.files[0]); }}
          className="flex w-full flex-col items-center gap-1 rounded-md border border-dashed px-3 py-5 text-sm text-muted-foreground transition-colors hover:border-[var(--r39-green)] hover:bg-[var(--r39-green-bg)]"
        >
          <ImagePlus className="h-5 w-5" />
          <span>Click or drop payment screenshot (optional)</span>
          <span className="text-[11px]">Upload if available · JPG, PNG, WEBP</span>
        </button>
      )}
    </div>
  );
};

export const PaymentDialog = ({ open, onOpenChange, mode = "new", driver, date, txn, onDone, weekOffsUsed = 0, weekOffLimit = 3 }) => {
  const [form, setForm] = useState({ amount: "", utr: "", method: "UPI", remarks: "", reason: "", vehicle_id: null, payment_type: "rent", earnings: "", payment_date: "" });
  const payDue = (t, e) => Math.round((Number(e) || 0) * (t === "commission" ? 0.5 : 1));
  const setType = (t) => t && setForm((f) => ({ ...f, payment_type: t, amount: t === "rent" ? String(driver?.daily_rent ?? f.amount) : (Number(f.earnings) > 0 ? String(payDue(t, f.earnings)) : f.amount) }));
  const setEarnings = (v) => setForm((f) => ({ ...f, earnings: v, amount: Number(v) > 0 ? String(payDue(f.payment_type, v)) : f.amount }));
  const vehicles = useVehicles(open);
  const [file, setFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [action, setAction] = useState("payment");
  const [evReplacement, setEvReplacement] = useState(null);
  const [issueReason, setIssueReason] = useState("");
  const [otherChoice, setOtherChoice] = useState(null);
  const editing = mode === "edit" || mode === "resubmit" || mode === "correct";
  const initKeyRef = useRef("");
  const targetDate = form.payment_date || date || "";
  const isLegacyMonth = Boolean(targetDate && targetDate >= "2026-10-01" && targetDate < "2026-12-01");

  useEffect(() => {
    if (!open) {
      initKeyRef.current = "";
      return;
    }
    const key = `${txn?.id || ""}|${driver?.id || ""}|${date || ""}`;
    if (initKeyRef.current === key) return;
    initKeyRef.current = key;
    setForm({
      amount: String(txn?.amount ?? driver?.daily_rent ?? ""),
      utr: txn?.utr || "",
      method: txn?.method || "UPI",
      payment_type: txn?.payment_type || "rent",
      earnings: txn?.earnings ? String(txn.earnings) : "",
      payment_date: txn?.payment_date || date || "",
      remarks: txn?.remarks || "",
      reason: "",
      vehicle_id: txn ? txn.vehicle_id : (driver?.current_vehicle_id || null),
    });
    setFile(null);
    setScanning(false);
    setError("");
    setAction("payment");
    setEvReplacement(null);
    setIssueReason("");
  }, [open, txn?.id, driver?.id, date]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target ? e.target.value : e }));

  const onPick = async (f) => {
    if (!TYPES.includes(f.type)) return toast.error("Only JPG, JPEG, PNG or WEBP images are allowed");
    const preview = URL.createObjectURL(f);
    setFile({ name: f.name, preview, id: null });
    setUploading(true);
    let fileId = null;
    try {
      const fd = new FormData();
      fd.append("file", f);
      const { data } = await api.post("/upload", fd);
      fileId = data.file_id;
      setFile({ name: f.name, preview, id: fileId });
    } catch (e) {
      setFile(null);
      toast.error(errMsg(e));
      return;
    } finally {
      setUploading(false);
    }
    if (form.method === "Cash") return;      // cash: screenshot is optional, nothing to scan
    // scan the screenshot: must be a real payment receipt; the UTR / transaction id is filled in (still editable)
    setScanning(true);
    try {
      const { data: scan } = await api.post("/upload/scan", { file_id: fileId });
      if (!scan.scanned) {
        toast.info("Could not read the screenshot automatically. Please enter the UTR manually.");
      } else if (!scan.is_payment) {
        setFile(null);
        toast.error("This does not look like a payment screenshot. Please upload a clear screenshot of the payment.");
      } else if (scan.utr) {
        setForm((f) => ({ ...f, utr: scan.utr }));
        toast.success(`Payment screenshot verified. UTR ${scan.utr} filled in.`);
      } else {
        toast.info("Payment screenshot detected, but the transaction ID could not be read. Please enter it manually.");
      }
    } catch (e2) {
      toast.info("Could not scan the screenshot. Please enter the UTR manually.");
    } finally {
      setScanning(false);
    }
  };

  const submit = async (e) => {
    e.preventDefault();
    if (submitting || uploading || scanning) return;
    setError("");
    const utrClean = form.utr.trim().replace(/[^A-Za-z0-9]/g, "");
    if (!isLegacyMonth && (form.method !== "Cash" || utrClean.length > 0) && (utrClean.length < 12 || utrClean.length > 17)) {
      setError("UTR must be 12 to 17 letters/digits (e.g. MBX0007EF2B267298)");
      return;
    }
    const body = {
      amount: Number(form.amount),
      utr: form.utr.trim(),
      method: form.method,
      remarks: form.remarks,
      file_id: file?.id || txn?.file_id || null,
      vehicle_id: form.vehicle_id,
      payment_type: action === "vehicle_issue" ? "vehicle_issue" : (form.payment_type || "rent"),
      earnings: form.payment_type === "rent" ? null : (Number(form.earnings) || null),
      ...(mode === "edit" && form.payment_date ? { payment_date: form.payment_date } : {}),
    };
    setSubmitting(true);
    try {
      let savedData = null;
      if (mode === "edit") {
        const { data: resData } = await api.put(`/transactions/${txn.id}/edit`, { ...body, reason: form.reason });
        savedData = resData;
      } else if (mode === "resubmit") {
        const { data: resData } = await api.put(`/transactions/${txn.id}/resubmit`, body);
        savedData = resData;
      } else if (mode === "correct") {
        const { data: resData } = await api.put(`/transactions/${txn.id}/correct`, { ...body, reason: form.reason });
        savedData = resData;
      } else {
        const { data: resData } = await api.post("/transactions", { ...body, driver_id: driver.id, payment_date: date, is_split: mode === "split" });
        savedData = resData;
        if (action === "ev_issue" && evReplacement === true) {
          await api.post(`/drivers/${driver.id}/day-status`, {
            date,
            type: "ev_issue",
            replacement_given: true,
            replacement_vehicle_id: form.vehicle_id || driver?.current_vehicle_id || null,
            reason: form.remarks.trim() || "EV Issue · Replacement vehicle given",
          });
        }
      }
      toast.success(
        mode === "edit"
          ? "Payment updated"
          : mode === "correct"
            ? "Correction saved — sent back for verification"
            : isLegacyMonth
              ? "Marked as Paid"
              : "Pending Accounts Verification",
        {
          description: `${driver.name} · ${fmtDate(form.payment_date || date)} · ${inr(body.amount)}`,
        }
      );
      onOpenChange(false);
      onDone?.(savedData);
    } catch (e2) {
      setError(errMsg(e2));
    } finally {
      setSubmitting(false);
    }
  };

  const submitDayStatus = async (e) => {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setSubmitting(true);
    try {
      await api.post(`/drivers/${driver.id}/day-status`, {
        date,
        type: action,
        replacement_given: action === "ev_issue" ? false : null,
        reason: issueReason.trim(),
      });
      const label = action === "week_off" ? "Week Off marked" : action === "ev_issue" ? "EV Issue (No Ride) marked" : "Issue marked";
      toast.success(label, { description: `${driver.name} · ${fmtDate(date)} · ₹0 rent` });
      onOpenChange(false);
      onDone?.();
    } catch (e2) {
      setError(errMsg(e2));
    } finally {
      setSubmitting(false);
    }
  };

  const showActionTabs = mode === "new";
  const weekOffFull = !isLegacyMonth && weekOffsUsed >= weekOffLimit;
  const showPaymentForm = !showActionTabs || action === "payment" || action === "vehicle_issue" || (action === "ev_issue" && evReplacement === true);
  const utrCheck = useUtrCheck(form.utr, { excludeId: txn?.id || null, enabled: open && showPaymentForm && !isLegacyMonth && form.method !== "Cash" });
  const dialogTitle = !showActionTabs
    ? TITLES[mode]
    : action === "week_off"
      ? "MARK WEEK OFF"
      : action === "ev_issue"
        ? "VEHICLE / EV ISSUE"
        : action === "other_issue"
          ? "MARK OTHER ISSUE"
          : action === "vehicle_issue"
            ? "VEHICLE ISSUE CHARGE"
          : TITLES[mode];

  return (
    <Dialog open={open} onOpenChange={(o) => !submitting && onOpenChange(o)}>
      <DialogContent className="max-h-[94vh] overflow-y-auto sm:max-w-[540px]" data-testid="payment-dialog">
        <DialogHeader>
          <DialogTitle className="text-base tracking-wide" data-testid="payment-dialog-title">{dialogTitle}</DialogTitle>
          <DialogDescription className="sr-only">Record payment or mark day issue</DialogDescription>
        </DialogHeader>
        <div className="grid grid-cols-2 gap-3 rounded-md bg-[var(--surface)] p-3 text-sm sm:grid-cols-4">
          <div><div className="text-[11px] text-muted-foreground">Driver</div><div className="truncate font-medium" data-testid="payment-dialog-driver">{driver?.name}</div></div>
          <div><div className="text-[11px] text-muted-foreground">Driver ID</div><div className="truncate font-mono text-xs font-medium" data-testid="payment-dialog-driver-code">{driver?.driver_code}</div></div>
          <div><div className="text-[11px] text-muted-foreground">Date</div><div className="font-medium" data-testid="payment-dialog-date">{fmtDate(form.payment_date || date)}</div></div>
          <div><div className="text-[11px] text-muted-foreground">Daily rent</div><div className="font-medium">{inr(driver?.daily_rent)}</div></div>
          <div className="col-span-2 sm:col-span-4"><span className="text-[11px] text-muted-foreground">Current vehicle </span><span className="font-mono text-xs font-medium" data-testid="payment-dialog-current-vehicle">{driver?.current_vehicle_id || "None"}{driver?.vehicle_no ? ` · ${driver.vehicle_no}` : ""}</span></div>
        </div>
        {isLegacyMonth && (
          <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900" data-testid="payment-legacy-banner">
            Oct / Nov Historical Mode — No restrictions: UTR, screenshot, vehicle &amp; week-off limits are optional. Goes to Accounts for verification.
          </div>
        )}
        {showActionTabs && (
          <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-5" data-testid="day-action-tabs">
            {[
              ["payment", "Rent Payment"],
              ["week_off", isLegacyMonth ? "Week Off" : `Week Off (${weekOffsUsed}/${weekOffLimit})`],
              ["ev_issue", "EV Issue"],
              ["other_issue", "Other Issue"],
              ["vehicle_issue", "Vehicle Issue"],
            ].map(([k, label]) => (
              <button
                key={k}
                type="button"
                data-testid={`day-action-${k}`}
                onClick={() => { setAction(k); setError(""); if (k !== "ev_issue") setEvReplacement(null); setOtherChoice(null); setForm((f) => ({ ...f, payment_type: k === "vehicle_issue" ? "vehicle_issue" : "rent", amount: k === "vehicle_issue" ? "" : String(driver?.daily_rent ?? f.amount), earnings: "" })); }}
                className={`rounded-md border px-2 py-2 text-xs font-medium transition-colors ${
                  action === k ? "border-[var(--r39-green)] bg-[var(--r39-green-bg)] text-[var(--r39-green-text)]" : "hover:bg-muted"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        {mode === "resubmit" && txn?.rejection_reason && (
          <div className="st-rejected st-pill flex gap-2 rounded-md p-3 text-sm" data-testid="payment-dialog-rejection">
            <AlertTriangle className="h-4 w-4 shrink-0" /><span><b>Rejected:</b> {txn.rejection_reason}</span>
          </div>
        )}
        {showActionTabs && action === "week_off" && (
          <form onSubmit={submitDayStatus} className="space-y-4">
            <div className={`rounded-md p-3 text-sm ${weekOffFull ? "st-rejected st-pill" : "st-week_off st-pill"}`}>
              <div className="font-semibold">
                {weekOffFull
                  ? `Week off limit reached (${weekOffLimit}/${weekOffLimit} days used this month).`
                  : `Week off quota: ${weekOffsUsed} of ${weekOffLimit} used this month`}
              </div>
              <div className="mt-0.5 text-xs">
                {weekOffFull
                  ? "You cannot add another Week Off this month."
                  : "Marking Week Off waives ₹0 rent for this date and closes it."}
              </div>
            </div>
            {!weekOffFull && (
              <div className="space-y-1.5">
                <Label htmlFor="weekoff-reason">Note <span className="text-muted-foreground">(optional)</span></Label>
                <Textarea id="weekoff-reason" rows={2} value={issueReason} onChange={(e) => setIssueReason(e.target.value)} placeholder="e.g. Scheduled weekly off" data-testid="weekoff-reason-input" />
              </div>
            )}
            {error && <div className="st-rejected st-pill rounded-md p-2.5 text-sm" data-testid="payment-dialog-error">{error}</div>}
            <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row sm:justify-end">
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={submitting}>CANCEL</Button>
              <Button type="submit" disabled={submitting || weekOffFull} className="h-10" data-testid="weekoff-submit-button">
                {submitting && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                MARK WEEK OFF & CLOSE
              </Button>
            </div>
          </form>
        )}
        {showActionTabs && action === "ev_issue" && (
          <div className="space-y-3 rounded-md border p-3">
            <Label className="block text-sm font-semibold">Was another / replacement vehicle given to the driver?</Label>
            <div className="grid gap-2 sm:grid-cols-2">
              <button
                type="button"
                data-testid="ev-replacement-yes"
                onClick={() => {
                  setEvReplacement(true);
                  setError("");
                  setForm((f) => ({ ...f, remarks: f.remarks || "EV Issue · Replacement vehicle given" }));
                }}
                className={`rounded-md border p-2.5 text-left text-xs font-medium transition-colors ${
                  evReplacement === true ? "border-[var(--r39-green)] bg-[var(--r39-green-bg)] text-[var(--r39-green-text)]" : "hover:bg-muted"
                }`}
              >
                <div className="font-semibold">Yes — Replacement vehicle given</div>
                <div className="mt-0.5 text-[11px] opacity-80">Record UTR &amp; rent payment below</div>
              </button>
              <button
                type="button"
                data-testid="ev-replacement-no"
                onClick={() => { setEvReplacement(false); setError(""); }}
                className={`rounded-md border p-2.5 text-left text-xs font-medium transition-colors ${
                  evReplacement === false ? "border-[#3B82F6] bg-[#EFF6FF] text-[#1D4ED8]" : "hover:bg-muted"
                }`}
              >
                <div className="font-semibold">No — Not given (Did not ride)</div>
                <div className="mt-0.5 text-[11px] opacity-80">Close date as EV Issue (₹0 rent)</div>
              </button>
            </div>
            {evReplacement === null && (
              <div className="flex justify-end pt-1">
                <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>CANCEL</Button>
              </div>
            )}
          </div>
        )}
        {showActionTabs && action === "ev_issue" && evReplacement === false && (
          <form onSubmit={submitDayStatus} className="space-y-4">
            <div className="st-ev_issue st-pill rounded-md p-3 text-xs">
              Driver did not ride this day — <b>₹0 rent</b> will be charged and this date will be closed as <b>EV Issue (No Ride)</b>.
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="ev-issue-reason">Vehicle issue details <span className="text-muted-foreground">(optional)</span></Label>
              <Textarea id="ev-issue-reason" rows={2} value={issueReason} onChange={(e) => setIssueReason(e.target.value)} placeholder="e.g. Battery fault / motor repair, no spare EV available" data-testid="ev-issue-reason-input" />
            </div>
            {error && <div className="st-rejected st-pill rounded-md p-2.5 text-sm" data-testid="payment-dialog-error">{error}</div>}
            <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row sm:justify-end">
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={submitting}>CANCEL</Button>
              <Button type="submit" disabled={submitting} className="h-10" data-testid="ev-issue-submit-button">
                {submitting && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                MARK EV ISSUE (NO RIDE) & CLOSE
              </Button>
            </div>
          </form>
        )}
        {showActionTabs && action === "other_issue" && (
          <div className="space-y-3 rounded-md border p-3">
            <Label className="block text-sm font-semibold">How do you want to handle this date?</Label>
            <div className="grid gap-2 sm:grid-cols-2">
              <button
                type="button"
                data-testid="other-issue-combine"
                onClick={() => { setOtherChoice("combine"); setError(""); }}
                className={`rounded-md border p-2.5 text-left text-xs font-medium transition-colors ${
                  otherChoice === "combine" ? "border-[var(--r39-green)] bg-[var(--r39-green-bg)] text-[var(--r39-green-text)]" : "hover:bg-muted"
                }`}
              >
                <div className="font-semibold">Combine days rent</div>
                <div className="mt-0.5 text-[11px] opacity-80">Pick unpaid dates &amp; record one payment</div>
              </button>
              <button
                type="button"
                data-testid="other-issue-close"
                onClick={() => { setOtherChoice("close"); setError(""); }}
                className={`rounded-md border p-2.5 text-left text-xs font-medium transition-colors ${
                  otherChoice === "close" ? "border-[#3B82F6] bg-[#EFF6FF] text-[#1D4ED8]" : "hover:bg-muted"
                }`}
              >
                <div className="font-semibold">Close as Other Issue</div>
                <div className="mt-0.5 text-[11px] opacity-80">₹0 rent · reason required</div>
              </button>
            </div>
            {otherChoice === null && (
              <div className="flex justify-end pt-1">
                <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>CANCEL</Button>
              </div>
            )}
          </div>
        )}
        {showActionTabs && action === "other_issue" && otherChoice === "combine" && (
          <CombinedRentForm driver={driver} date={date} vehicles={vehicles}
            onCancel={() => onOpenChange(false)} onDone={(d) => { onOpenChange(false); onDone?.(d); }} />
        )}
        {showActionTabs && action === "other_issue" && otherChoice === "close" && (
          <form onSubmit={submitDayStatus} className="space-y-4">
            <div className="st-other_issue st-pill rounded-md p-3 text-xs">
              This date will be closed as <b>Other Issue</b> with <b>₹0 rent</b>.
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="other-issue-reason">
                {isLegacyMonth ? <>Reason for issue <span className="text-muted-foreground">(optional)</span></> : "Reason for issue (required)"}
              </Label>
              <Textarea id="other-issue-reason" rows={2} required={!isLegacyMonth} minLength={isLegacyMonth ? undefined : 2} value={issueReason} onChange={(e) => setIssueReason(e.target.value)} placeholder="e.g. Medical leave / personal emergency" data-testid="other-issue-reason-input" />
            </div>
            {error && <div className="st-rejected st-pill rounded-md p-2.5 text-sm" data-testid="payment-dialog-error">{error}</div>}
            <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row sm:justify-end">
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={submitting}>CANCEL</Button>
              <Button type="submit" disabled={submitting} className="h-10" data-testid="other-issue-submit-button">
                {submitting && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                MARK ISSUE & CLOSE
              </Button>
            </div>
          </form>
        )}
        {showPaymentForm && (
        <form onSubmit={submit} className="space-y-4">
          {action === "vehicle_issue" && (
            <div className="st-ev_issue st-pill rounded-md p-3 text-xs" data-testid="vehicle-issue-banner">
              Driver pays a <b>vehicle issue charge</b>. This day&apos;s <b>rent is still due</b>. Goes to Accounts Verification as <b>Vehicle Issue</b>.
            </div>
          )}
          {mode === "edit" && (
            <div className="space-y-1.5">
              <Label htmlFor="edit-pay-date">Payment date</Label>
              <Input id="edit-pay-date" type="date" required value={form.payment_date} onChange={set("payment_date")} className="h-11" data-testid="payment-date-input" />
            </div>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="amt">Payment amount (₹)</Label>
              <Input id="amt" type="number" min="1" step="1" required autoFocus value={form.amount} onChange={set("amount")} className="h-11 text-base font-semibold" data-testid="payment-amount-input" />
            </div>
            <div className="space-y-1.5">
              <Label>Payment type</Label>
              <Select value={form.payment_type} onValueChange={setType} disabled={action === "vehicle_issue"}>
                <SelectTrigger className="h-11 w-full text-base" data-testid="payment-type-select"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="rent">Rent Payment</SelectItem>
                  <SelectItem value="commission">Commission (50%)</SelectItem>
                  <SelectItem value="salary">Salary (full collection)</SelectItem>
                  {form.payment_type === "vehicle_issue" && <SelectItem value="vehicle_issue">Vehicle Issue</SelectItem>}
                </SelectContent>
              </Select>
            </div>
          </div>
          {(form.payment_type === "commission" || form.payment_type === "salary") && (
            <div className="space-y-1.5">
              <Label htmlFor="earn">
                {form.payment_type === "commission" ? "Today's earnings (₹)" : "Today's total collection (₹)"}
                {isLegacyMonth && <span className="font-normal text-muted-foreground"> (optional)</span>}
              </Label>
              <Input id="earn" type="number" min="1" step="1" required={!isLegacyMonth} value={form.earnings} onChange={(e) => setEarnings(e.target.value)} className="h-11 text-base" data-testid="payment-earnings-input" />
              {Number(form.earnings) > 0 && <p className="text-xs text-muted-foreground">Payable to Route39: {inr(payDue(form.payment_type, form.earnings))}</p>}
            </div>
          )}
          <div className="space-y-1.5">
            <Label htmlFor="utr">
              UTR / Transaction ref.
              {(isLegacyMonth || form.method === "Cash") && <span className="font-normal text-muted-foreground"> (optional)</span>}
            </Label>
            <Input id="utr" required={!isLegacyMonth && form.method !== "Cash"} value={form.utr} maxLength={17} onChange={(e) => setForm((f) => ({ ...f, utr: e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 17) }))} placeholder={isLegacyMonth ? "Optional (leave empty if unavailable)" : "e.g. 432198765012"} className="h-11 font-mono" data-testid="payment-utr-input" />
            {(!isLegacyMonth || form.utr.trim().length > 0) && (
              <UtrStatusLine utr={form.utr} status={utrCheck} testId="payment-utr-status" />
            )}
          </div>
          <div className="space-y-1.5">
            <Label>{action === "ev_issue" && evReplacement ? "Replacement Vehicle ID" : "Vehicle ID used for this payment"}</Label>
            <VehicleSelect
              vehicles={vehicles.filter((v) => v.status !== "Inactive" || v.vehicle_id === form.vehicle_id)}
              driver={driver}
              value={form.vehicle_id}
              allowNone={isLegacyMonth}
              onChange={(v) => setForm((f) => ({ ...f, vehicle_id: v }))}
              testId="payment-vehicle-select"
              placeholder={isLegacyMonth ? "Optional (auto-uses driver vehicle)" : (editing && !txn?.vehicle_id ? "Vehicle ID not recorded — select" : "Select vehicle")}
            />
          </div>
          <div className="space-y-1.5">
            <Label>Payment method</Label>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {METHODS.map((m) => (
                <button type="button" key={m} onClick={() => set("method")(m)} data-testid={`payment-method-${m.replace(" ", "-").toLowerCase()}`}
                  className={`h-10 rounded-md border px-1 text-xs font-medium leading-tight transition-colors w375:text-sm ${form.method === m ? "border-[var(--r39-green)] bg-[var(--r39-green-bg)] text-[var(--r39-green-text)]" : "hover:bg-muted"}`}>
                  {m}
                </button>
              ))}
            </div>
          </div>
          <div className="space-y-1.5">
            <Label>Payment screenshot <span className="font-normal text-muted-foreground">(optional)</span></Label>
            <Screenshot file={file} existingId={editing ? txn?.file_id : null} uploading={uploading} scanning={scanning} onPick={onPick} onClear={() => setFile(null)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="rem">{action === "vehicle_issue" ? "Vehicle issue reason (required)" : <>Remarks <span className="text-muted-foreground">(optional)</span></>}</Label>
            <Textarea id="rem" rows={2} required={action === "vehicle_issue"} placeholder={action === "vehicle_issue" ? "e.g. Side mirror broken / body damage / battery misuse" : undefined} value={form.remarks} onChange={set("remarks")} data-testid="payment-remarks-input" />
          </div>
          {mode === "edit" && (
            <div className="space-y-1.5">
              <Label htmlFor="edit-reason">Reason for edit <span className="text-muted-foreground">(optional)</span></Label>
              <Textarea id="edit-reason" rows={2} value={form.reason} onChange={set("reason")} placeholder="Why is this being changed?" data-testid="payment-edit-reason-input" />
            </div>
          )}
          {mode === "correct" && (
            <div className="space-y-1.5">
              <Label htmlFor="reason">Reason for correction (required)</Label>
              <Textarea id="reason" rows={2} required minLength={5} value={form.reason} onChange={set("reason")} data-testid="payment-correction-reason-input" />
              <p className="text-[11px] text-muted-foreground">Logged in the audit trail. The payment goes back to Accounts for re-verification.</p>
            </div>
          )}
          {error && <div className="st-rejected st-pill rounded-md p-2.5 text-sm" data-testid="payment-dialog-error">{error}</div>}
          <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row sm:justify-end">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={submitting} data-testid="payment-cancel-button">CANCEL</Button>
            <Button type="submit" disabled={submitting || uploading || scanning || (!isLegacyMonth && (utrCheck.checking || !utrCheck.valid))} className="h-10" data-testid="payment-submit-button">
              {submitting && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              {mode === "edit" ? "SAVE CHANGES" : mode === "correct" ? "SAVE CORRECTION" : mode === "resubmit" ? "RESUBMIT FOR VERIFICATION" : isLegacyMonth ? "MARK PAID" : "SUBMIT FOR VERIFICATION"}
            </Button>
          </div>
        </form>
        )}
      </DialogContent>
    </Dialog>
  );
};
