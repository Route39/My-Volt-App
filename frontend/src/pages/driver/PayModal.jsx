import { useState, useEffect, useRef } from "react";
import { X, Loader2, CheckCircle2, ShieldCheck, Camera, ImagePlus, AlertTriangle, Zap, Check } from "lucide-react";
import { toast } from "sonner";
import dapi from "../../lib/driverApi";
import { inr, fmtDate } from "../../lib/format";
import { Capacitor } from "@capacitor/core";
import { Camera as CapCamera, CameraResultType, CameraSource } from "@capacitor/camera";
import { Checkout } from "capacitor-razorpay";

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

// Reusable payment sheet. kind: deposit | daily | outstanding
// Tomorrow's date in IST (YYYY-MM-DD) - earliest date allowed for the 2nd half payment
const tomorrowIST = () => new Date(Date.now() + 5.5 * 3600 * 1000 + 24 * 3600 * 1000).toISOString().slice(0, 10);

export default function PayModal({ open, onClose, kind, title, amount, lines = [], driverName, driverPhone, onDone, extraParams = {}, askNextDate = false, dismissible = true, allowZero = false, createOrderFn = null, children = null, payDisabled = false }) {
  const [nextDate, setNextDate] = useState("");
  const [phase, setPhase] = useState("confirm"); // confirm | processing | success
  const [result, setResult] = useState(null);
  const [receipt, setReceipt] = useState(null);        // chosen receipt screenshot (File)
  const [receiptPreview, setReceiptPreview] = useState(null);
  const [utrInput, setUtrInput] = useState("");
  const [payMode, setPayMode] = useState("screenshot"); // "screenshot" | "gateway"
  const [uploadError, setUploadError] = useState(null);
  const [uploading, setUploading] = useState(false);
  const camRef = useRef(null);                          // browser: opens the camera
  const galRef = useRef(null);                          // browser: opens the phone's gallery / files

  useEffect(() => {
    if (!receipt) { setReceiptPreview(null); return undefined; }
    const url = URL.createObjectURL(receipt);
    setReceiptPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [receipt]);

  // Nothing to pay (amount is 0) and no payment just completed -> close the popup.
  useEffect(() => {
    if (open && phase === "confirm" && kind !== "deposit" && !allowZero && !(Number(amount) > 0)) onClose();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, amount, phase, kind]);

  if (!open) return null;
  if (phase === "confirm" && kind !== "deposit" && !allowZero && !(Number(amount) > 0)) return null;

  const close = () => { setPhase("confirm"); setResult(null); onClose(); };

  // source: "camera" = Take Photo, "photos" = Upload Screenshot (from the phone)
  const pickReceipt = async (source) => {
    if (Capacitor.isNativePlatform()) {            // Android + iOS app
      try {
        const image = await CapCamera.getPhoto({
          quality: 80, width: 1600, allowEditing: false, saveToGallery: false,
          resultType: CameraResultType.DataUrl,
          source: source === "camera" ? CameraSource.Camera : CameraSource.Photos,
        });
        if (!image?.dataUrl) return;
        const [head, b64] = image.dataUrl.split(",");
        const mime = (head.match(/:(.*?);/) || [])[1] || "image/jpeg";
        const bin = atob(b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        const ext = image.format || "jpeg";
        setReceipt(new File([bytes], `receipt_${Date.now()}.${ext}`, { type: mime }));
      } catch (e) {
        if (!/cancel/i.test(e?.message || "")) toast.error("Could not open the camera/gallery. Please allow permission and try again.");
      }
    } else {                                        // mobile browser / desktop
      const el = source === "camera" ? camRef.current : galRef.current;
      if (el) { el.value = ""; el.click(); }
    }
  };

  const onReceiptFile = (e) => {
    const f = e.target.files && e.target.files[0];
    if (f) setReceipt(f);
  };

  const submitReceipt = async () => {
    if (!receipt) return toast.error("Please add the payment receipt screenshot.");
    if (askNextDate && (!nextDate || nextDate < tomorrowIST())) {
      return toast.error("Select a date for the next half payment (from tomorrow).");
    }
    setUploading(true);
    setUploadError(null);
    try {
      const order = createOrderFn
        ? await createOrderFn()
        : (await dapi.post("/driver/payments/create-order", { kind, ...extraParams, ...(askNextDate ? { next_payment_date: nextDate } : {}) })).data;
      const fd = new FormData();
      fd.append("payment_id", order.payment_id);
      fd.append("image", receipt);
      if (utrInput.trim()) {
        fd.append("utr_input", utrInput.trim());
      }
      const { data: done } = await dapi.post("/driver/payments/receipt", fd);
      setReceipt(null);
      setUtrInput("");
      setUploadError(null);
      setResult(done);
      setPhase("success");          // shows the same "Payment Confirmed" screen with the transaction id
      toast.success("Payment submitted ✓");
      onDone && onDone(done);       // continues the flow exactly like a normal successful payment
    } catch (e) {
      const msg = e.response?.data?.detail || "Could not upload the receipt. Please try again.";
      setUploadError(msg);
      toast.error(msg);
    } finally { setUploading(false); }
  };

  // Razorpay payment is commented out in the UI (replaced by receipt upload); kept for later use.
  // eslint-disable-next-line no-unused-vars
  const pay = async () => {
    if (askNextDate && (!nextDate || nextDate < tomorrowIST())) {
      return toast.error("Select a date for the next half payment (from tomorrow).");
    }
    setPhase("processing");
    try {
      const order = createOrderFn
        ? await createOrderFn()
        : (await dapi.post("/driver/payments/create-order", { kind, ...extraParams, ...(askNextDate ? { next_payment_date: nextDate } : {}) })).data;
      let verifyRes;
      if (order.gateway === "razorpay") {
        const isAndroidNative = Capacitor.isNativePlatform() && Capacitor.getPlatform() === "android";
        if (isAndroidNative) {
          verifyRes = await new Promise(async (resolve, reject) => {
            try {
              const data = await Checkout.open({
                key: order.key_id, amount: order.amount_paise, currency: "INR",
                name: "MyEVRental", description: title, order_id: order.order_id,
                prefill: { name: driverName, contact: driverPhone },
                theme: { color: "#10b981" }
              });
              
              let resObj = data.response;
              if (typeof resObj === "string") {
                try { resObj = JSON.parse(resObj); } catch(e) {}
              }
              
              const verifyData = await dapi.post("/driver/payments/verify", {
                payment_id: order.payment_id,
                razorpay_order_id: resObj.razorpay_order_id,
                razorpay_payment_id: resObj.razorpay_payment_id,
                razorpay_signature: resObj.razorpay_signature,
              });
              resolve(verifyData.data);
            } catch (err) {
              reject(new Error(err.message || "cancelled"));
            }
          });
        } else {
          const ok = await loadRazorpay();
          if (!ok) throw new Error("Could not load payment gateway");
          verifyRes = await new Promise((resolve, reject) => {
            const rz = new window.Razorpay({
              key: order.key_id, amount: order.amount_paise, currency: "INR",
              name: "MyEVRental", description: title, order_id: order.order_id,
              prefill: { name: driverName, contact: driverPhone },
              theme: { color: "#10b981" },
              handler: async (res) => {
                try {
                  const { data } = await dapi.post("/driver/payments/verify", {
                    payment_id: order.payment_id,
                    razorpay_order_id: res.razorpay_order_id,
                    razorpay_payment_id: res.razorpay_payment_id,
                    razorpay_signature: res.razorpay_signature,
                  });
                  resolve(data);
                } catch (e) { reject(e); }
              },
              modal: { ondismiss: () => reject(new Error("cancelled")) },
            });
            rz.open();
          });
        }
      } else {
        // Sandbox: gateway not yet configured. Confirmation is still server-verified via a
        // server-issued token (never a frontend success flag). Plug in Razorpay keys to go live.
        const { data } = await dapi.post("/driver/payments/verify", {
          payment_id: order.payment_id, sandbox_token: order.sandbox_token,
        });
        verifyRes = data;
      }
      setResult(verifyRes);
      setPhase("success");
      toast.success("Payment successful ✓");
      onDone && onDone(verifyRes);
    } catch (e) {
      setPhase("confirm");
      if (e.message !== "cancelled") toast.error(e.response?.data?.detail || "Payment failed. Please try again.");
    }
  };

  return (
    <div className="fixed inset-0 z-[80] flex items-end sm:items-center justify-center" data-testid="pay-modal">
      <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm" onClick={phase !== "processing" && kind !== "deposit" && (dismissible || phase === "success") ? close : undefined} />
      <div className="relative w-full sm:max-w-sm max-h-[90vh] overflow-y-auto bg-white rounded-t-3xl sm:rounded-3xl p-6 shadow-2xl animate-[rise_.25s_ease]">
        {phase !== "processing" && kind !== "deposit" && (dismissible || phase === "success") && (
          <button onClick={close} data-testid="pay-close" className="absolute top-4 right-4 text-slate-400 hover:text-slate-700"><X className="w-5 h-5" /></button>
        )}

        {phase === "success" ? (
          <div className="text-center py-2" data-testid="pay-success">
            <div className="w-16 h-16 rounded-full bg-red-100 flex items-center justify-center mx-auto mb-4">
              <CheckCircle2 className="w-9 h-9 text-red-600" />
            </div>
            <h3 className="text-xl font-bold text-slate-900">Payment Confirmed</h3>
            <div className="text-3xl font-extrabold text-slate-900 mt-2">{inr(result?.amount || amount)}</div>
            <div className="mt-4 rounded-2xl bg-slate-50 p-4 text-left space-y-2 text-sm">
              <div className="flex justify-between"><span className="text-slate-500">Transaction ID</span><span className="font-semibold text-slate-800" data-testid="pay-txn">{result?.scanned_txn_id !== undefined ? (result.scanned_txn_id || "Not detected") : result?.transaction_id}</span></div>
              <div className="flex justify-between"><span className="text-slate-500">Date &amp; Time</span><span className="font-medium text-slate-800">{fmtDate(result?.paid_at, true)}</span></div>
              {result?.account && <div className="flex justify-between"><span className="text-slate-500">Rental Status</span><span className="font-semibold text-red-600 uppercase">{result.account.status}</span></div>}
            </div>
            {kind === "outstanding" && result?.account?.status === "active" && (
              <div className="mt-4 text-sm text-red-600 font-semibold space-y-1" data-testid="pay-reactivated">
                <div>✓ Payment Confirmed</div>
              </div>
            )}
            <button onClick={close} data-testid="pay-continue" className="mt-5 w-full h-12 rounded-2xl bg-red-500 hover:bg-red-600 text-white font-semibold transition-colors">Continue</button>
          </div>
        ) : (
          <>
            <h3 className="text-lg font-bold text-slate-900">{title}</h3>
            <div className="mt-4 rounded-2xl bg-slate-50 p-4 space-y-2.5 text-sm">
              {lines.map((l, i) => (
                <div key={i} className={`flex justify-between ${l.strong ? "text-slate-900 font-bold text-base pt-2 border-t border-slate-200" : "text-slate-600"}`}>
                  <span>{l.label}</span><span>{l.value}</span>
                </div>
              ))}
            </div>
            {children}

            {/* Payment Method Selector Tabs */}
            <div className="mt-4 flex rounded-xl bg-slate-100 p-1 text-xs font-bold" data-testid="pay-method-tabs">
              <button
                type="button"
                onClick={() => setPayMode("screenshot")}
                className={`flex-1 py-2 rounded-lg transition-all flex items-center justify-center gap-1.5 ${
                  payMode === "screenshot" ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800"
                }`}
                data-testid="pay-tab-screenshot"
              >
                <Camera className="w-3.5 h-3.5 text-red-600" /> Upload UPI Slip
              </button>
              <button
                type="button"
                onClick={() => setPayMode("gateway")}
                className={`flex-1 py-2 rounded-lg transition-all flex items-center justify-center gap-1.5 ${
                  payMode === "gateway" ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800"
                }`}
                data-testid="pay-tab-gateway"
              >
                <Zap className="w-3.5 h-3.5 text-amber-500" /> Pay Online (Gateway)
              </button>
            </div>

            {payMode === "gateway" ? (
              /* Online Gateway Payment */
              <div className="mt-4 p-4 rounded-2xl bg-slate-50 border border-slate-200 text-center space-y-3" data-testid="pay-gateway-section">
                <div className="w-12 h-12 rounded-2xl bg-red-100 text-red-600 flex items-center justify-center mx-auto">
                  <Zap className="w-6 h-6" />
                </div>
                <div>
                  <div className="font-bold text-sm text-slate-900">Instant Online Payment</div>
                  <div className="text-xs text-slate-500 mt-0.5">Pay via Google Pay, PhonePe, Paytm, UPI, or Cards with instant automatic verification</div>
                </div>
                <button
                  onClick={pay}
                  disabled={phase === "processing" || payDisabled || (askNextDate && !nextDate)}
                  data-testid="pay-now-btn"
                  className="w-full h-12 rounded-2xl bg-gradient-to-r from-red-600 to-red-700 hover:from-red-700 hover:to-red-800 text-white font-extrabold text-sm flex items-center justify-center gap-2 shadow-lg shadow-red-500/25 transition-all disabled:opacity-70"
                >
                  {phase === "processing" ? <><Loader2 className="w-4 h-4 animate-spin" /> Connecting to Gateway…</> : <>Pay {inr(amount)} Online Now</>}
                </button>
              </div>
            ) : (
              /* Multilingual Screenshot Upload */
              <div className="mt-4" data-testid="pay-receipt-section">
                <div className="flex items-center justify-between text-[11px] font-bold text-slate-700 mb-1.5 flex-wrap gap-1">
                  <span>Payment receipt screenshot *</span>
                  <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-[10px] font-extrabold">
                    தமிழ் · ಕನ್ನಡ · हिंदी · English
                  </span>
                </div>

                {receiptPreview && <img src={receiptPreview} alt="Receipt preview" className="w-full h-40 object-contain rounded-xl border border-slate-200 bg-slate-50 mb-2" />}
                
                <div className="flex gap-2">
                  <button type="button" onClick={() => pickReceipt("camera")} disabled={uploading} data-testid="pay-take-photo"
                    className="flex-1 h-11 rounded-xl border border-slate-200 bg-white text-sm font-semibold text-slate-700 flex items-center justify-center gap-2 hover:bg-slate-50 disabled:opacity-60">
                    <Camera className="w-4 h-4" /> Take Photo
                  </button>
                  <button type="button" onClick={() => pickReceipt("photos")} disabled={uploading} data-testid="pay-upload-screenshot"
                    className="flex-1 h-11 rounded-xl border border-slate-200 bg-white text-sm font-semibold text-slate-700 flex items-center justify-center gap-2 hover:bg-slate-50 disabled:opacity-60">
                    <ImagePlus className="w-4 h-4" /> Upload Screenshot
                  </button>
                </div>
                <input ref={camRef} type="file" accept="image/*" capture="environment" className="hidden" onChange={onReceiptFile} />
                <input ref={galRef} type="file" accept="image/*" className="hidden" onChange={onReceiptFile} />

                <div className="mt-3">
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    UPI Ref / UTR Number (Optional or Confirm)
                  </label>
                  <input
                    type="text"
                    maxLength={16}
                    placeholder="e.g. 412345678901 (12 digits)"
                    value={utrInput}
                    onChange={(e) => setUtrInput(e.target.value.replace(/\s+/g, ''))}
                    className="w-full h-11 rounded-xl border border-slate-200 px-3 text-sm font-mono text-slate-900 focus:outline-none focus:ring-2 focus:ring-red-500 uppercase tracking-wider"
                    data-testid="pay-utr-input"
                  />
                  <p className="text-[10px] text-slate-500 mt-1 leading-relaxed">
                    ✓ Verified automatically in all languages across Chennai, Bangalore &amp; all cities. Duplicate screenshots are blocked.
                  </p>
                </div>

                {uploadError && (
                  <div className="mt-3 p-3 bg-red-50 border border-red-200 rounded-xl text-red-700 text-xs flex items-start gap-2" data-testid="pay-error-banner">
                    <AlertTriangle className="w-4 h-4 text-red-600 shrink-0 mt-0.5" />
                    <div className="font-semibold leading-relaxed">{uploadError}</div>
                  </div>
                )}

                <button onClick={submitReceipt} disabled={uploading || !receipt || payDisabled || (askNextDate && !nextDate)} data-testid="pay-submit-receipt"
                  className="mt-3 w-full h-12 rounded-2xl bg-red-500 hover:bg-red-600 text-white font-semibold flex items-center justify-center gap-2 transition-colors disabled:opacity-70">
                  {uploading ? <><Loader2 className="w-4 h-4 animate-spin" /> Verifying Receipt…</> : <>Submit Receipt</>}
                </button>
              </div>
            )}
            {askNextDate && (
              <div className="mt-4" data-testid="pay-next-date">
                <label className="block text-xs font-semibold text-slate-600 mb-1.5">Select date for next half payment</label>
                <input type="date" min={tomorrowIST()} value={nextDate} onChange={(e) => setNextDate(e.target.value)}
                  className="w-full h-11 rounded-xl border border-slate-200 px-3 text-sm text-slate-800 focus:outline-none focus:ring-2 focus:ring-red-500" />
                <div className="text-[11px] text-slate-400 mt-1">Pick a date from tomorrow onwards to enable the Pay button.</div>
              </div>
            )}
            <div className="mt-3 flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
              <ShieldCheck className="w-3.5 h-3.5" /> Secured payment · confirmed by server
            </div>
          </>
        )}
      </div>
    </div>
  );
}
