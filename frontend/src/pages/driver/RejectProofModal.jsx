import { useEffect, useState } from "react";
import { AlertTriangle, Camera, CheckCircle2, Loader2, Upload, X } from "lucide-react";
import dapi from "../../lib/driverApi";
import { fmtDate, inr } from "../../lib/format";

/**
 * Modal allowing drivers to submit a completed payment screenshot
 * strictly for a date whose previous payment was rejected by Accounts.
 */
export default function RejectProofModal({ target, onClose, onSubmitted }) {
  const [file, setFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState("");
  const [amount, setAmount] = useState("");
  const [utr, setUtr] = useState("");
  const [remarks, setRemarks] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (!target) return;
    const defAmt = target.amount || target.rejected_amount || target.daily_rent || target.daily_rate || "";
    setAmount(defAmt ? String(defAmt) : "");
    setUtr("");
    setRemarks("");
    setFile(null);
    setErr("");
    setDone(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target?.payment_date, target?.date, target?.id, target?.rejected_txn_id]);

  useEffect(() => {
    if (!file) {
      setPreviewUrl("");
      return undefined;
    }
    const u = URL.createObjectURL(file);
    setPreviewUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);

  if (!target) return null;

  const targetDate = target.payment_date || target.date;
  const targetTxnId = target.id || target.rejected_txn_id || "";
  const targetReason = target.reason || target.rejection_reason || "Payment rejected by Accounts";

  const onFilePick = (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    if (!f.type.startsWith("image/")) {
      setErr("Please choose a valid payment screenshot image (PNG / JPG / WEBP).");
      return;
    }
    if (f.size > 10 * 1024 * 1024) {
      setErr("Screenshot must be smaller than 10 MB.");
      return;
    }
    setErr("");
    setFile(f);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!file) {
      setErr("Please upload your completed payment screenshot.");
      return;
    }
    const numAmt = Number(amount);
    if (!Number.isFinite(numAmt) || numAmt <= 0) {
      setErr("Please enter the valid paid amount.");
      return;
    }
    setBusy(true);
    setErr("");
    try {
      const fd = new FormData();
      fd.append("payment_date", targetDate);
      if (targetTxnId) fd.append("rejected_txn_id", targetTxnId);
      fd.append("amount", String(numAmt));
      if (utr.trim()) fd.append("utr", utr.trim().toUpperCase());
      if (remarks.trim()) fd.append("remarks", remarks.trim());
      fd.append("screenshot", file);
      const res = await dapi.post("/driver/payments/reject-proof", fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setDone(true);
      onSubmitted?.(res.data);
    } catch (ex) {
      setErr(ex?.response?.data?.detail || "Could not submit payment screenshot. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[90] flex items-center justify-center p-4" data-testid="reject-proof-modal">
      <div
        className="absolute inset-0 bg-slate-900/60 backdrop-blur-sm"
        onClick={!busy ? onClose : undefined}
      />
      <div className="relative w-full max-w-sm max-h-[90vh] overflow-y-auto rounded-3xl bg-white p-5 shadow-2xl animate-[rise_.2s_ease]">
        {!busy && (
          <button
            type="button"
            onClick={onClose}
            data-testid="reject-proof-close"
            className="absolute top-4 right-4 rounded-full p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="w-5 h-5" />
          </button>
        )}

        {done ? (
          <div className="py-3 text-center space-y-3" data-testid="reject-proof-success">
            <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-emerald-100">
              <CheckCircle2 className="h-8 w-8 text-emerald-600" />
            </div>
            <h3 className="text-lg font-extrabold text-slate-900">Payment Proof Sent to Accounts</h3>
            <p className="text-xs text-slate-600 leading-relaxed">
              Your completed payment screenshot for <b>{fmtDate(targetDate)}</b> ({inr(Number(amount))}) has been submitted to Accounts Verification. Your calendar will turn green as soon as Accounts approves it.
            </p>
            <button
              type="button"
              onClick={onClose}
              data-testid="reject-proof-done-btn"
              className="w-full h-11 rounded-2xl bg-red-600 hover:bg-red-700 text-white font-bold text-sm transition-colors"
            >
              Done
            </button>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="pr-6">
              <div className="inline-flex items-center gap-1.5 rounded-full bg-red-100 px-2.5 py-0.5 text-[11px] font-extrabold uppercase tracking-wide text-red-700">
                <AlertTriangle className="w-3.5 h-3.5" /> Rejected Payment Proof
              </div>
              <h3 className="mt-2 text-lg font-extrabold text-slate-900">
                Send Payment Screenshot
              </h3>
              <p className="text-xs text-slate-500 mt-0.5">
                Date: <span className="font-bold text-slate-700">{fmtDate(targetDate)}</span>
              </p>
            </div>

            <div className="rounded-2xl border border-red-200 bg-red-50/80 p-3 text-xs text-red-900">
              <div className="font-bold text-red-700">Accounts Rejection Reason:</div>
              <div className="mt-0.5 font-medium">{targetReason}</div>
            </div>

            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1.5">
                Payment Completed Screenshot <span className="text-red-500">*</span>
              </label>
              <label
                className={`block cursor-pointer rounded-2xl border-2 border-dashed p-3 text-center transition-colors ${
                  file ? "border-emerald-400 bg-emerald-50/40" : "border-slate-300 bg-slate-50 hover:border-red-400"
                }`}
              >
                <input
                  type="file"
                  accept="image/*"
                  onChange={onFilePick}
                  className="sr-only"
                  data-testid="reject-proof-file-input"
                />
                {previewUrl ? (
                  <div className="space-y-2">
                    <img
                      src={previewUrl}
                      alt="Payment screenshot preview"
                      className="mx-auto max-h-40 rounded-xl object-contain bg-white border border-emerald-200"
                    />
                    <div className="text-[11px] font-bold text-emerald-700 flex items-center justify-center gap-1">
                      <Camera className="w-3.5 h-3.5" /> Screenshot attached · Tap to replace
                    </div>
                  </div>
                ) : (
                  <div className="py-4 flex flex-col items-center justify-center text-slate-500">
                    <Upload className="w-6 h-6 text-red-500 mb-1.5" />
                    <span className="text-xs font-bold text-slate-700">Tap to upload GPay / PhonePe / Bank Receipt</span>
                    <span className="text-[11px] text-slate-400 mt-0.5">PNG, JPG, WEBP up to 10 MB</span>
                  </div>
                )}
              </label>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Exact Paid Amount (₹) <span className="text-red-500">*</span>
                </label>
                <input
                  type="number"
                  min="1"
                  step="1"
                  required
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                  className="w-full h-11 rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm font-extrabold text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-red-500/30"
                  data-testid="reject-proof-amount-input"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  UTR / Ref No. <span className="text-slate-400 font-normal">(optional)</span>
                </label>
                <input
                  type="text"
                  value={utr}
                  onChange={(e) => setUtr(e.target.value.toUpperCase())}
                  placeholder="Auto / 12-digit UTR"
                  className="w-full h-11 rounded-xl border border-slate-200 bg-slate-50 px-3 font-mono text-xs font-semibold text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-red-500/30"
                  data-testid="reject-proof-utr-input"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Note for Accounts <span className="text-slate-400 font-normal">(optional)</span>
              </label>
              <input
                type="text"
                value={remarks}
                onChange={(e) => setRemarks(e.target.value)}
                placeholder="e.g. Paid balance via UPI"
                className="w-full h-10 rounded-xl border border-slate-200 bg-slate-50 px-3 text-xs text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-red-500/30"
                data-testid="reject-proof-remarks-input"
              />
            </div>

            {err && (
              <div className="rounded-xl bg-red-50 border border-red-200 px-3 py-2 text-xs font-semibold text-red-700" data-testid="reject-proof-error">
                {err}
              </div>
            )}

            <button
              type="submit"
              disabled={busy || !file}
              data-testid="submit-reject-proof-btn"
              className="w-full h-12 rounded-2xl bg-red-600 hover:bg-red-700 disabled:opacity-50 text-white font-bold text-sm flex items-center justify-center gap-2 transition-colors shadow-sm"
            >
              {busy ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" /> Uploading to Accounts...
                </>
              ) : (
                <>
                  <Upload className="w-4 h-4" /> Send Payment Proof to Accounts
                </>
              )}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
