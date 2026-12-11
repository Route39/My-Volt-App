import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { ChevronLeft, ChevronRight, ImagePlus, Loader2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { VehicleSelect } from "@/components/Vehicles";
import { UtrStatusLine, useUtrCheck } from "@/components/UtrCheck";
import { api, errMsg } from "@/lib/api";
import { fmtDate, inr, todayIso } from "@/lib/format";

const METHODS = ["UPI", "Bank Transfer", "Cash", "Razorpay"];
const TYPES = ["image/jpeg", "image/png", "image/webp"];
const PAID = ["verified", "approved"];
const PEND = ["pending", "partial"];
const WEEK = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const shiftMonth = (ym, d) => {
  const [y, m] = ym.split("-").map(Number);
  const t = new Date(y, m - 1 + d, 1);
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}`;
};

// mode="combine" (Other Issue tab, min 2 days) | mode="pay" (Rent Payment tab, 1+ days)
export default function CombinedRentForm({ driver, date, vehicles = [], onCancel, onDone, mode = "combine" }) {
  const single = mode === "pay";
  const minDays = single ? 1 : 2;
  const rent = Number(driver?.daily_rent) || 0;
  const [month, setMonth] = useState((date || todayIso()).slice(0, 7));
  const [cal, setCal] = useState(null);
  const [loading, setLoading] = useState(false);
  const [picked, setPicked] = useState(date ? [date] : []);
  const [amount, setAmount] = useState(String(rent));
  const [utr, setUtr] = useState("");
  const [method, setMethod] = useState("UPI");
  const [vehicleId, setVehicleId] = useState(driver?.current_vehicle_id || null);
  const [remarks, setRemarks] = useState("");
  const [file, setFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const fileRef = useRef(null);

  useEffect(() => {
    if (!driver?.id || !month) return;
    const [y, m] = month.split("-").map(Number);
    let live = true;
    setLoading(true);
    api.get(`/drivers/${driver.id}/calendar`, { params: { year: y, month: m } })
      .then(({ data }) => live && setCal(data))
      .catch(() => live && setCal(null))
      .finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [driver?.id, month]);

  const sorted = useMemo(() => [...picked].sort(), [picked]);
  const expected = Math.round(rent * sorted.length);
  const utrCheck = useUtrCheck(utr, { enabled: true });
  useEffect(() => { setAmount(String(expected)); }, [expected]);

  const today = todayIso();
  const days = cal?.days || [];
  const isUnpaid = (d) => (d.status === "none" || d.status === "rejected") && !d.disabled && !d.rent_free && !d.adjusted && !d.day_status && d.date <= today;
  const unpaid = days.filter(isUnpaid).map((d) => d.date);
  const toggle = (ds) => setPicked((p) => (p.includes(ds) ? (single && ds === date ? p : p.filter((x) => x !== ds)) : [...p, ds]));
  const [y, m] = month.split("-").map(Number);
  const lead = (new Date(y, m - 1, 1).getDay() + 6) % 7;
  const label = new Date(y, m - 1, 1).toLocaleDateString("en-IN", { month: "long", year: "numeric" });

  const pickFile = async (f) => {
    if (!f) return;
    if (!TYPES.includes(f.type)) return toast.error("Only JPG, PNG or WEBP images are allowed");
    const preview = URL.createObjectURL(f);
    setFile({ name: f.name, preview, id: null });
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", f);
      const { data } = await api.post("/upload", fd);
      setFile({ name: f.name, preview, id: data.file_id });
    } catch (e) {
      setFile(null);
      toast.error(errMsg(e));
    } finally {
      setUploading(false);
    }
  };

  const submit = async (e) => {
    e.preventDefault();
    if (submitting || uploading) return;
    setError("");
    if (sorted.length < minDays) return setError(single ? "Select at least 1 date" : "Pick at least 2 dates to combine");
    const amt = Number(amount);
    if (!(amt > 0)) return setError("Enter the payment amount");
    const utrClean = utr.replace(/[^A-Za-z0-9]/g, "");
    if (utrClean.length < 12 || utrClean.length > 17) return setError("UTR must be 12 to 17 letters/digits (e.g. MBX0007EF2B267298)");
    if (utrCheck.duplicate) return setError(utrCheck.message || "Duplicate UTR — enter a unique UTR");
    const common = { driver_id: driver.id, amount: amt, utr: utr.trim(), method, remarks, file_id: file?.id || null, vehicle_id: vehicleId };
    setSubmitting(true);
    try {
      const { data } = sorted.length === 1
        ? await api.post("/transactions", { ...common, payment_date: sorted[0], payment_type: "rent", is_split: false })
        : await api.post("/transactions/combined", { ...common, dates: sorted, anchor_date: date });
      toast.success("Pending Accounts Verification", { description: `${driver.name} · ${sorted.length} day(s) · ${inr(amt)}` });
      onDone?.(data);
    } catch (e2) {
      setError(errMsg(e2));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-4" data-testid="combined-rent-form">
      <div className="rounded-md border p-3">
        <div className="mb-2 flex items-center justify-between">
          <button type="button" onClick={() => setMonth(shiftMonth(month, -1))} className="rounded p-1 hover:bg-muted"><ChevronLeft className="h-4 w-4" /></button>
          <div className="flex items-center gap-2 text-sm font-semibold">{label}{loading && <Loader2 className="h-3 w-3 animate-spin" />}</div>
          <button type="button" onClick={() => setMonth(shiftMonth(month, 1))} className="rounded p-1 hover:bg-muted"><ChevronRight className="h-4 w-4" /></button>
        </div>
        <div className="grid grid-cols-7 gap-1 text-center text-[11px] text-muted-foreground">
          {WEEK.map((w) => <div key={w}>{w}</div>)}
        </div>
        <div className="mt-1 grid grid-cols-7 gap-1">
          {Array.from({ length: lead }).map((_, i) => <div key={`b${i}`} />)}
          {days.map((d) => {
            const sel = picked.includes(d.date);
            const un = isUnpaid(d);
            const paid = PAID.includes(d.status);
            const pend = PEND.includes(d.status);
            const cls = sel ? "border-red-600 bg-red-600 text-white"
              : paid ? "border-green-300 bg-green-50 text-green-700"
              : pend ? "border-amber-300 bg-amber-50 text-amber-700"
              : un ? "border-red-300 bg-red-50 text-red-700 hover:bg-red-100"
              : "border-transparent text-muted-foreground/50";
            return (
              <button key={d.date} type="button" disabled={!un && !sel} onClick={() => toggle(d.date)}
                title={paid ? `Paid ${inr(d.amount)}` : pend ? `Pending verification ${inr(d.amount)}` : un ? "Not paid · tap to select" : (d.reason || d.status)}
                className={`h-11 rounded-md border text-xs font-medium leading-tight disabled:cursor-default ${cls}`}>
                {Number(d.date.slice(8))}
                {(paid || pend) && <div className="text-[9px]">{paid ? "Paid" : "Pending"}</div>}
                {un && !sel && <div className="text-[9px]">Unpaid</div>}
              </button>
            );
          })}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]">
          <span className="text-green-700">● Paid {days.filter((d) => PAID.includes(d.status)).length}</span>
          <span className="text-amber-700">● Pending {days.filter((d) => PEND.includes(d.status)).length}</span>
          <span className="text-red-700">● Not paid {unpaid.length}</span>
          <button type="button" className="ml-auto font-medium text-red-600" onClick={() => setPicked((p) => [...new Set([...p, ...unpaid])])}>Select all unpaid</button>
        </div>
        <div className="mt-2 rounded bg-[var(--surface)] px-2 py-1.5 text-xs">
          <b>{sorted.length} day(s)</b> × {inr(rent)} = <b>{inr(expected)}</b>
          <div className="mt-1 flex flex-wrap gap-1">
            {sorted.map((ds) => (
              <span key={ds} className="rounded border px-1.5 py-0.5">
                {fmtDate(ds)}{!(single && ds === date) && <button type="button" className="ml-1 text-red-600" onClick={() => toggle(ds)}>×</button>}
              </span>
            ))}
          </div>
        </div>
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="cmb-amt">Payment amount (₹)</Label>
        <Input id="cmb-amt" type="number" min="1" step="1" required value={amount} onChange={(e) => setAmount(e.target.value)} className="h-11 text-base font-semibold" data-testid="combined-amount-input" />
        {Number(amount) !== expected && <p className="text-[11px] font-semibold text-red-600">Expected {inr(expected)} for {sorted.length} day(s)</p>}
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="cmb-utr">UTR / Transaction ref.</Label>
        <Input id="cmb-utr" required value={utr} onChange={(e) => setUtr(e.target.value.toUpperCase())} placeholder="e.g. MBX0007EF2B267298 (12–17 chars)" className="h-11 font-mono" data-testid="combined-utr-input" />
        <UtrStatusLine utr={utr} status={utrCheck} testId="combined-utr-status" />
        <p className="text-[11px] text-muted-foreground">Same UTR will be recorded across all {sorted.length} selected date(s)</p>
      </div>

      <div className="space-y-1.5">
        <Label>Vehicle ID used for this payment</Label>
        <VehicleSelect vehicles={vehicles.filter((v) => v.status !== "Inactive" || v.vehicle_id === vehicleId)} driver={driver}
          value={vehicleId} onChange={setVehicleId} testId="combined-vehicle-select" placeholder="Select vehicle" />
      </div>

      <div className="space-y-1.5">
        <Label>Payment method</Label>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {METHODS.map((mt) => (
            <button type="button" key={mt} onClick={() => setMethod(mt)}
              className={`h-10 rounded-md border px-1 text-xs font-medium transition-colors ${method === mt ? "border-[var(--r39-green)] bg-[var(--r39-green-bg)] text-[var(--r39-green-text)]" : "hover:bg-muted"}`}>{mt}</button>
          ))}
        </div>
      </div>

      <div className="space-y-1.5">
        <Label>Payment screenshot <span className="font-normal text-muted-foreground">(optional)</span></Label>
        <input ref={fileRef} type="file" accept=".jpg,.jpeg,.png,.webp" className="hidden" onChange={(e) => { pickFile(e.target.files[0]); e.target.value = ""; }} />
        {file ? (
          <div className="flex items-center gap-3 rounded-md border p-2">
            <img src={file.preview} alt="" className="h-16 w-14 rounded object-cover" />
            <div className="min-w-0 flex-1 truncate text-xs font-medium">{file.name}</div>
            <Button type="button" variant="ghost" size="icon" onClick={() => setFile(null)}><X className="h-4 w-4" /></Button>
          </div>
        ) : (
          <button type="button" onClick={() => fileRef.current?.click()} disabled={uploading}
            className="flex w-full flex-col items-center gap-1 rounded-md border border-dashed px-3 py-4 text-sm text-muted-foreground hover:bg-muted">
            {uploading ? <Loader2 className="h-5 w-5 animate-spin" /> : <ImagePlus className="h-5 w-5" />}
            <span>{uploading ? "Uploading…" : "Click to add payment screenshot"}</span>
          </button>
        )}
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="cmb-rem">Remarks <span className="text-muted-foreground">(optional)</span></Label>
        <Textarea id="cmb-rem" rows={2} value={remarks} onChange={(e) => setRemarks(e.target.value)} placeholder="e.g. Driver paid pending days together" />
      </div>

      {error && <div className="st-rejected st-pill rounded-md p-2.5 text-sm">{error}</div>}
      <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" onClick={onCancel} disabled={submitting}>CANCEL</Button>
        <Button type="submit" disabled={submitting || uploading || sorted.length < minDays} className="h-10" data-testid="combined-submit-button">
          {submitting && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
          SUBMIT {sorted.length > 1 ? `${sorted.length} DAYS ` : ""}FOR VERIFICATION
        </Button>
      </div>
    </form>
  );
}
