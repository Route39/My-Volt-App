import { useState, useEffect, useRef } from "react";
import { X, Loader2, CheckCircle2, ShieldCheck, AlertTriangle, Ticket, Camera } from "lucide-react";
import { toast } from "sonner";
import dapi from "../../lib/driverApi";
import { inr, fmtDate } from "../../lib/format";
import { Capacitor } from "@capacitor/core";
import { Checkout } from "capacitor-razorpay";

const PLATFORMS = [
  { key: "rapido", label: "Rapido" },
  { key: "ola", label: "Ola" },
  { key: "uber", label: "Uber" },
];

function loadRazorpay() {
  return new Promise((resolve) => {
    if (window.Razorpay) return resolve(true);
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = () => resolve(true);
    s.onerror = () => resolve(false);
    document.body.appendChild(s);
  });
}

// Reusable Razorpay payment sheet. kind: deposit | daily | outstanding | extra_km | salary | commission | catchup
// Tomorrow's date in IST (YYYY-MM-DD) - earliest date allowed for the 2nd half payment
const tomorrowIST = () => new Date(Date.now() + 5.5 * 3600 * 1000 + 24 * 3600 * 1000).toISOString().slice(0, 10);

export default function PayModal({
  open,
  onClose,
  kind,
  title,
  amount,
  lines = [],
  driverName,
  driverPhone,
  vehicleLabel = "",
  onDone,
  extraParams = {},
  askNextDate = false,
  dismissible = true,
  allowZero = false,
  commissionPct = 50,
  createOrderFn = null,
  children = null,
  payDisabled = false,
}) {
  const [nextDate, setNextDate] = useState("");
  const [phase, setPhase] = useState("confirm"); // confirm | processing | success
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const showPlatformUploads = kind === "commission" || kind === "salary";
  const needsCustomAmount = kind === "salary" || kind === "commission" || (allowZero && !(Number(amount) > 0));
  const [customAmount, setCustomAmount] = useState("");
  const [platformFiles, setPlatformFiles] = useState({ rapido: null, ola: null, uber: null });
  const platformFilesRef = useRef(platformFiles);
  platformFilesRef.current = platformFiles;

  const revokeAllPlatformPreviews = (map) => {
    Object.values(map || {}).forEach((item) => {
      if (item?.previewUrl) URL.revokeObjectURL(item.previewUrl);
    });
  };

  const wasOpenRef = useRef(false);
  useEffect(() => {
    if (!open) {
      wasOpenRef.current = false;
      return;
    }
    if (wasOpenRef.current) return;
    wasOpenRef.current = true;
    setPhase("confirm");
    setResult(null);
    setError(null);
    setNextDate("");
    setCustomAmount(kind === "commission" || kind === "salary" ? "" : (Number(amount) > 0 ? String(amount) : ""));
    revokeAllPlatformPreviews(platformFilesRef.current);
    setPlatformFiles({ rapido: null, ola: null, uber: null });
  }, [open, amount, kind]);

  useEffect(() => {
    return () => revokeAllPlatformPreviews(platformFilesRef.current);
  }, []);

  const handlePlatformSelect = (platKey, file) => {
    if (!file) return;
    setPlatformFiles((prev) => {
      if (prev[platKey]?.previewUrl) URL.revokeObjectURL(prev[platKey].previewUrl);
      return {
        ...prev,
        [platKey]: { file, previewUrl: URL.createObjectURL(file) },
      };
    });
  };

  const handlePlatformRemove = (platKey) => {
    setPlatformFiles((prev) => {
      if (prev[platKey]?.previewUrl) URL.revokeObjectURL(prev[platKey].previewUrl);
      return { ...prev, [platKey]: null };
    });
  };

  // Nothing to pay (amount is 0) and no payment just completed -> close the popup.
  useEffect(() => {
    if (open && phase === "confirm" && kind !== "deposit" && !allowZero && !(Number(amount) > 0)) onClose();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, amount, phase, kind]);

  if (!open) return null;
  if (phase === "confirm" && kind !== "deposit" && !allowZero && !(Number(amount) > 0)) return null;

  const payableAmount = needsCustomAmount ? Number(customAmount) : Number(amount || 0);
  const close = () => {
    setPhase("confirm");
    setResult(null);
    setError(null);
    revokeAllPlatformPreviews(platformFilesRef.current);
    setPlatformFiles({ rapido: null, ola: null, uber: null });
    onClose();
  };

  const pay = async () => {
    if (!(payableAmount > 0)) {
      return toast.error("Please enter a valid payment amount.");
    }
    if (askNextDate && (!nextDate || nextDate < tomorrowIST())) {
      return toast.error("Select a date for the next half payment (from tomorrow).");
    }
    setError(null);
    setPhase("processing");
    try {
      let uploadedScreenshots;
      if (showPlatformUploads) {
        const entries = PLATFORMS.map((p) => [p.key, platformFiles[p.key]?.file]).filter(([, f]) => !!f);
        if (entries.length > 0) {
          uploadedScreenshots = {};
          for (const [platKey, file] of entries) {
            const fd = new FormData();
            fd.append("platform", platKey);
            fd.append("file", file);
            const up = await dapi.post("/driver/payments/platform-screenshot", fd);
            uploadedScreenshots[platKey] = up.data.file_id;
          }
        }
      }

      const order = createOrderFn
        ? await createOrderFn()
        : (
            await dapi.post("/driver/payments/create-order", {
              kind,
              amount: payableAmount,
              ...(showPlatformUploads ? { payment_type: kind } : {}),
              ...(uploadedScreenshots ? { platform_screenshots: uploadedScreenshots } : {}),
              ...extraParams,
              ...(askNextDate ? { next_payment_date: nextDate } : {}),
            })
          ).data;

      const tryReconcileOrder = async (paymentId) => {
        try {
          const { data: rec } = await dapi.post("/driver/payments/reconcile", { payment_id: paymentId });
          if (rec?.paid && rec?.payment) return rec.payment;
        } catch {
          // non-fatal fallback
        }
        return null;
      };

      const verifyWithRetry = async (payload) => {
        try {
          const { data } = await dapi.post("/driver/payments/verify", payload);
          return data;
        } catch (err1) {
          // Wait briefly and retry once in case UPI app resume raced with network
          await new Promise((r) => setTimeout(r, 1500));
          try {
            const { data } = await dapi.post("/driver/payments/verify", payload);
            return data;
          } catch (err2) {
            const reconciled = await tryReconcileOrder(payload.payment_id);
            if (reconciled) return reconciled;
            throw err2 || err1;
          }
        }
      };

      let verifyRes;
      if (order.gateway === "razorpay") {
        const isAndroidNative = Capacitor.isNativePlatform() && Capacitor.getPlatform() === "android";
        if (isAndroidNative) {
          verifyRes = await new Promise((resolve, reject) => {
            Checkout.open({
              key: order.key_id,
              amount: order.amount_paise,
              currency: "INR",
              name: "Route39 EV Rental",
              description: title,
              order_id: order.order_id,
              prefill: { name: driverName, contact: driverPhone },
              theme: { color: "#DC2626" },
            })
              .then(async (data) => {
                try {
                  let resObj = data?.response ?? data;
                  if (typeof resObj === "string") {
                    try {
                      resObj = JSON.parse(resObj);
                    } catch {
                      // keep raw object if parse fails
                    }
                  }
                  const payId = resObj?.razorpay_payment_id || data?.razorpay_payment_id;
                  const ordId = resObj?.razorpay_order_id || data?.razorpay_order_id || order.order_id;
                  const sig = resObj?.razorpay_signature || data?.razorpay_signature || "";
                  if (payId) {
                    const verifyData = await verifyWithRetry({
                      payment_id: order.payment_id,
                      razorpay_order_id: ordId,
                      razorpay_payment_id: payId,
                      razorpay_signature: sig,
                    });
                    resolve(verifyData);
                    return;
                  }
                  const reconciled = await tryReconcileOrder(order.payment_id);
                  if (reconciled) {
                    resolve(reconciled);
                    return;
                  }
                  reject(new Error("Could not verify Razorpay response"));
                } catch (err) {
                  reject(err);
                }
              })
              .catch(async (err) => {
                // Even if SDK reports cancelled/closed, check Razorpay first in case UPI payment captured
                const reconciled = await tryReconcileOrder(order.payment_id);
                if (reconciled) {
                  resolve(reconciled);
                  return;
                }
                let info = err;
                try {
                  const raw = err?.message ?? err?.response ?? err;
                  info = typeof raw === "string" ? JSON.parse(raw) : raw;
                } catch {
                  // not JSON, keep original error
                }
                const desc = String(info?.description ?? "").toLowerCase();
                const reason = String(info?.reason ?? "").toLowerCase();
                const userCancelled =
                  /cancel/.test(desc) ||
                  /cancel/.test(reason) ||
                  (info?.source === "customer" && (desc === "" || desc === "undefined"));
                reject(new Error(userCancelled ? "cancelled" : (err?.message || "cancelled")));
              });
          });
        } else {
          const ok = await loadRazorpay();
          if (!ok) throw new Error("Could not load Razorpay payment gateway");
          verifyRes = await new Promise((resolve, reject) => {
            const rz = new window.Razorpay({
              key: order.key_id,
              amount: order.amount_paise,
              currency: "INR",
              name: "Route39 EV Rental",
              description: title,
              order_id: order.order_id,
              prefill: { name: driverName, contact: driverPhone },
              theme: { color: "#DC2626" },
              handler: async (res) => {
                try {
                  const verified = await verifyWithRetry({
                    payment_id: order.payment_id,
                    razorpay_order_id: res.razorpay_order_id || order.order_id,
                    razorpay_payment_id: res.razorpay_payment_id,
                    razorpay_signature: res.razorpay_signature,
                  });
                  resolve(verified);
                } catch (e) {
                  reject(e);
                }
              },
              modal: {
                ondismiss: async () => {
                  // Reconcile silently on dismiss in case UPI intent/QR succeeded before modal closed
                  const reconciled = await tryReconcileOrder(order.payment_id);
                  if (reconciled) {
                    resolve(reconciled);
                    return;
                  }
                  reject(new Error("cancelled"));
                },
              },
            });
            rz.open();
          });
        }
      } else {
        const { data } = await dapi.post("/driver/payments/verify", {
          payment_id: order.payment_id,
          sandbox_token: order.sandbox_token,
        });
        verifyRes = data;
      }

      setResult(verifyRes);
      setPhase("success");
      toast.success("Payment successful ✓");
      onDone && onDone(verifyRes);
    } catch (e) {
      setPhase("confirm");
      if (e.message !== "cancelled") {
        const msg = e.response?.data?.detail || e.message || "Payment failed. Please try again.";
        setError(msg);
        toast.error(msg);
      }
    }
  };

  return (
    <div className="fixed inset-0 z-[80] flex items-center justify-center p-4" data-testid="pay-modal">
      <div
        className="absolute inset-0 bg-slate-900/50 backdrop-blur-sm"
        onClick={phase !== "processing" && kind !== "deposit" && (dismissible || phase === "success") ? close : undefined}
      />
      <div className="relative w-full max-w-sm max-h-[90vh] overflow-y-auto bg-white rounded-3xl p-6 shadow-2xl animate-[rise_.25s_ease]">
        {phase !== "processing" && kind !== "deposit" && (dismissible || phase === "success") && (
          <button onClick={close} data-testid="pay-close" className="absolute top-4 right-4 text-slate-400 hover:text-slate-700">
            <X className="w-5 h-5" />
          </button>
        )}

        {phase === "success" ? (
          <div className="text-center py-2" data-testid="pay-success">
            <div className={`w-16 h-16 rounded-full flex items-center justify-center mx-auto mb-4 ${result?.pending_verification || result?.txn_status === "pending" ? "bg-amber-100" : "bg-emerald-100"}`}>
              <CheckCircle2 className={`w-9 h-9 ${result?.pending_verification || result?.txn_status === "pending" ? "text-amber-600" : "text-emerald-600"}`} />
            </div>
            <h3 className="text-xl font-bold text-slate-900">
              {result?.pending_verification || result?.txn_status === "pending" ? "Payment Submitted" : "Payment Confirmed"}
            </h3>
            <div className="text-3xl font-extrabold text-slate-900 mt-2">{inr(result?.amount || payableAmount)}</div>
            <div className="mt-4 rounded-2xl bg-slate-50 p-4 text-left space-y-2 text-sm">
              <div className="flex justify-between gap-2">
                <span className="text-slate-500">Bank UTR / Ref</span>
                <span className="font-mono font-semibold text-slate-800 break-all text-right" data-testid="pay-txn">
                  {result?.utr || result?.transaction_id}
                </span>
              </div>
              {result?.razorpay_payment_id && result.razorpay_payment_id !== (result?.utr || result?.transaction_id) && (
                <div className="flex justify-between gap-2">
                  <span className="text-slate-500">Razorpay ID</span>
                  <span className="font-mono text-xs font-medium text-slate-700 break-all text-right">
                    {result.razorpay_payment_id}
                  </span>
                </div>
              )}
              <div className="flex justify-between">
                <span className="text-slate-500">Payment Method</span>
                <span className="font-semibold text-slate-800">{result?.method || "Razorpay"}</span>
              </div>
              {result?.payment_date && (
                <div className="flex justify-between">
                  <span className="text-slate-500">Payment Date</span>
                  <span className="font-medium text-slate-800">{fmtDate(result.payment_date)}</span>
                </div>
              )}
              <div className="flex justify-between">
                <span className="text-slate-500">Date &amp; Time</span>
                <span className="font-medium text-slate-800">{fmtDate(result?.paid_at, true)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Verification</span>
                <span className={`font-semibold uppercase ${result?.pending_verification || result?.txn_status === "pending" ? "text-amber-600" : "text-emerald-600"}`}>
                  {result?.pending_verification || result?.txn_status === "pending" ? "Pending Accounts" : "Verified"}
                </span>
              </div>
              {result?.account && (
                <div className="flex justify-between">
                  <span className="text-slate-500">Rental Status</span>
                  <span className="font-semibold text-emerald-600 uppercase">{result.account.status}</span>
                </div>
              )}
            </div>
            <div className={`mt-3 rounded-xl px-3 py-2 text-xs font-semibold border ${result?.pending_verification || result?.txn_status === "pending" ? "bg-amber-50 border-amber-200 text-amber-800" : "bg-emerald-50 border-emerald-200 text-emerald-700"}`} data-testid="pay-receipt-saved">
              {result?.pending_verification || result?.txn_status === "pending"
                ? "✓ Receipt saved to your calendar & sent to Accounts team for verification"
                : "✓ Receipt automatically saved to your calendar & admin ledger"}
            </div>
            {result?.platform_screenshots && Object.keys(result.platform_screenshots).length > 0 && (
              <div className="mt-2 flex flex-wrap justify-center gap-1.5" data-testid="pay-success-platforms">
                {Object.keys(result.platform_screenshots).map((pk) => (
                  <span key={pk} className="inline-flex items-center gap-1 rounded-full bg-blue-50 border border-blue-200 px-2.5 py-0.5 text-[11px] font-bold text-blue-800 capitalize">
                    {pk} ✓
                  </span>
                ))}
              </div>
            )}
            {kind === "outstanding" && result?.account?.status === "active" && (
              <div className="mt-4 text-sm text-emerald-600 font-semibold space-y-1" data-testid="pay-reactivated">
                <div>✓ Payment Confirmed</div>
              </div>
            )}
            <button
              onClick={close}
              data-testid="pay-continue"
              className="mt-5 w-full h-12 rounded-2xl bg-red-600 hover:bg-red-700 text-white font-semibold transition-colors"
            >
              Continue
            </button>
          </div>
        ) : (
          <>
            {vehicleLabel && (
              <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-red-50 text-red-700 rounded-full text-xs font-bold mb-2">
                <Ticket className="w-3.5 h-3.5" />
                <span>{vehicleLabel}</span>
              </div>
            )}
            <h3 className="text-lg font-bold text-slate-900">{title}</h3>
            {lines.length > 0 && (
              <div className={`mt-3 rounded-2xl bg-slate-50 px-4 py-3 space-y-2 ${showPlatformUploads ? "text-xs" : "text-sm"}`}>
                {lines.map((l, i) => (
                  <div
                    key={i}
                    className={`flex justify-between ${l.strong ? "text-slate-900 font-bold text-base pt-2 border-t border-slate-200" : "text-slate-600 font-medium"}`}
                  >
                    <span>{l.label}</span>
                    <span className="text-slate-900 font-semibold">{l.value}</span>
                  </div>
                ))}
              </div>
            )}
            {children}

            {needsCustomAmount && (
              <div className="mt-4 space-y-4">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1.5">
                    {kind === "commission"
                      ? "Commission Amount (₹)"
                      : kind === "salary"
                      ? "Earnings Amount (₹)"
                      : "Amount to Pay (₹)"}
                  </label>
                  <div className="relative">
                    <span className="absolute left-4 top-1/2 -translate-y-1/2 font-black text-slate-400 text-lg">₹</span>
                    <input
                      type="number"
                      min="1"
                      step="1"
                      required
                      value={customAmount}
                      onChange={(e) => setCustomAmount(e.target.value)}
                      placeholder={kind === "commission" ? "0" : kind === "salary" ? "0" : "0"}
                      className="w-full h-12 pl-9 pr-4 rounded-2xl border border-slate-200 bg-slate-50/50 text-xl font-black text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-red-500/30 focus:border-red-500 transition-colors"
                      data-testid="pay-amount-input"
                    />
                  </div>
                  <p className="mt-1.5 text-[11px] text-slate-500">
                    {kind === "commission"
                      ? `Type your ${commissionPct}/${100 - commissionPct} commission share to pay`
                      : kind === "salary"
                      ? "Type today's earned amount to pay"
                      : "Enter the exact payable amount"}
                  </p>
                </div>

                {showPlatformUploads && (
                  <div className="space-y-2" data-testid="commission-platform-uploads">
                    <div className="flex items-center justify-between">
                      <label className="text-xs font-bold text-slate-700">Ride Screenshots</label>
                      <span className="text-[11px] font-semibold text-red-600">Required *</span>
                    </div>
                    <p className="text-[11px] text-slate-500">Upload the screenshot of the app you drove (Rapido / Ola / Uber)</p>
                    <div className="grid grid-cols-3 gap-2.5">
                      {PLATFORMS.map((p) => {
                        const sel = platformFiles[p.key];
                        return (
                          <div
                            key={p.key}
                            className={`relative h-[78px] rounded-2xl border transition-all overflow-hidden ${
                              sel ? "border-emerald-400 bg-emerald-50/70" : "border-slate-200 bg-slate-50 hover:border-slate-300 hover:bg-slate-100/70"
                            }`}
                          >
                            {sel ? (
                              <>
                                <button
                                  type="button"
                                  onClick={() => handlePlatformRemove(p.key)}
                                  className="absolute top-1 right-1 z-10 w-5 h-5 rounded-full bg-slate-900/85 text-white flex items-center justify-center shadow"
                                  title={`Remove ${p.label}`}
                                  data-testid={`commission-remove-${p.key}`}
                                >
                                  <X className="w-3 h-3" />
                                </button>
                                <img
                                  src={sel.previewUrl}
                                  alt={p.label}
                                  className="w-full h-12 object-cover bg-white"
                                />
                                <div className="h-[26px] flex items-center justify-center text-[11px] font-bold text-emerald-800 px-1 truncate">
                                  {p.label} ✓
                                </div>
                              </>
                            ) : (
                              <label className="w-full h-full flex flex-col items-center justify-center gap-1 cursor-pointer text-slate-700" data-testid={`commission-upload-${p.key}`}>
                                <Camera className="w-4 h-4 text-slate-400" />
                                <span className="text-xs font-bold">{p.label}</span>
                                <input
                                  type="file"
                                  accept="image/*"
                                  className="hidden"
                                  onChange={(e) => {
                                    const file = e.target.files?.[0];
                                    if (file) handlePlatformSelect(p.key, file);
                                    e.target.value = "";
                                  }}
                                />
                              </label>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            )}

            {error && (
              <div className="mt-3 p-3 bg-red-50 border border-red-200 rounded-xl text-red-700 text-xs flex items-start gap-2" data-testid="pay-error-banner">
                <AlertTriangle className="w-4 h-4 text-red-600 shrink-0 mt-0.5" />
                <div className="font-semibold leading-relaxed">{error}</div>
              </div>
            )}

            <button
              onClick={pay}
              disabled={phase === "processing" || payDisabled || !(payableAmount > 0) || (askNextDate && !nextDate) || (showPlatformUploads && !Object.values(platformFiles).some(Boolean))}
              data-testid="pay-now-btn"
              className="mt-5 w-full h-12 rounded-2xl bg-red-600 hover:bg-red-700 text-white font-semibold flex items-center justify-center gap-2 transition-colors disabled:opacity-50"
            >
              {phase === "processing" ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" /> Processing…
                </>
              ) : needsCustomAmount && !(payableAmount > 0) ? (
                <>Enter Amount to Pay</>
              ) : (
                <>Pay {inr(payableAmount || 0)}</>
              )}
            </button>

            {askNextDate && (
              <div className="mt-4" data-testid="pay-next-date">
                <label className="block text-xs font-semibold text-slate-600 mb-1.5">Select date for next half payment</label>
                <input
                  type="date"
                  min={tomorrowIST()}
                  value={nextDate}
                  onChange={(e) => setNextDate(e.target.value)}
                  className="w-full h-11 rounded-xl border border-slate-200 px-3 text-sm text-slate-800 focus:outline-none focus:ring-2 focus:ring-red-500"
                />
                <div className="text-[11px] text-slate-400 mt-1">Pick a date from tomorrow onwards to enable the Pay button.</div>
              </div>
            )}

            <div className="mt-3 flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
              <ShieldCheck className="w-3.5 h-3.5" /> Secured by Razorpay · confirmed by server
            </div>
          </>
        )}
      </div>
    </div>
  );
}
