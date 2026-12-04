import { useEffect, useState } from "react";
import { Receipt, CheckCircle2, FileText, X, Loader2, AlertTriangle, Wallet, Upload, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { useDriver } from "../../context/DriverAuthContext";
import dapi from "../../lib/driverApi";
import { inr, fmtDate } from "../../lib/format";
import { PayModals } from "./DriverHome";
import RejectProofModal from "./RejectProofModal";

const KIND_LABEL = {
  deposit: "Security Deposit",
  daily: "Daily Rent",
  extra_km: "Extra KM Charges",
  outstanding: "Outstanding",
  salary: "Daily Collection (Salary Plan)",
  commission: "Commission Payment (50/50)",
};
const STATUS_UI = {
  paid: "bg-emerald-100 text-emerald-800 border border-emerald-200",
  verified: "bg-emerald-100 text-emerald-800 border border-emerald-200",
  submitted: "bg-amber-100 text-amber-800 border border-amber-200",
  pending: "bg-amber-100 text-amber-800 border border-amber-200",
  failed: "bg-rose-100 text-rose-700 border border-rose-200",
  rejected: "bg-rose-100 text-rose-700 border border-rose-200",
};

export default function DriverPayments() {
  const { data, refresh } = useDriver();
  const [items, setItems] = useState(null);
  const [syncing, setSyncing] = useState(false);
  const [pay, setPay] = useState(null);
  const [payDay, setPayDay] = useState(null);
  const [rejectProofTarget, setRejectProofTarget] = useState(null);
  const [receiptModal, setReceiptModal] = useState(null); // { url, loading, title, utr }

  const loadPayments = () => {
    dapi.get("/driver/payments").then((r) => setItems(r.data)).catch(() => setItems([]));
  };

  const syncPayments = async () => {
    setSyncing(true);
    try {
      const { data: rec } = await dapi.post("/driver/payments/reconcile");
      if (rec?.reconciled > 0) {
        toast.success(`Synced ${rec.reconciled} payment${rec.reconciled > 1 ? "s" : ""}`);
      } else {
        toast.info("Payments are up to date");
      }
      loadPayments();
      refresh();
    } catch {
      loadPayments();
    } finally {
      setSyncing(false);
    }
  };

  useEffect(() => {
    loadPayments();
  }, []);

  useEffect(() => {
    return () => {
      if (receiptModal?.url) URL.revokeObjectURL(receiptModal.url);
    };
  }, [receiptModal?.url]);

  const handlePayDay = (day) => {
    setPayDay(day);
    setPay(day?.payment_type === "commission" ? "commission" : day?.payment_type === "salary" ? "salary" : "daily");
  };

  const unresolvedByDate = Object.fromEntries(
    (data?.rejected_payments || []).map((r) => [r.payment_date, r])
  );

  const openReceipt = async (p, customUrl = null, customTitle = null) => {
    const targetUrl = customUrl || p.receipt_url;
    if (!targetUrl) return;
    const apiPath = targetUrl.replace(/^\/api/, "");
    const title = customTitle || KIND_LABEL[p.kind] || "Payment Receipt";
    setReceiptModal({ loading: true, url: null, title, utr: p.transaction_id });
    try {
      const res = await dapi.get(apiPath, { responseType: "blob" });
      const url = URL.createObjectURL(res.data);
      setReceiptModal({ loading: false, url, title, utr: p.transaction_id });
    } catch {
      setReceiptModal(null);
    }
  };

  return (
    <div className="px-5 pt-6 space-y-4 pb-20" data-testid="driver-payments">
      <div className="flex items-center justify-between gap-2">
        <h1 className="text-2xl font-extrabold text-slate-900">Payments</h1>
        <button
          type="button"
          onClick={syncPayments}
          disabled={syncing}
          data-testid="driver-payments-sync-btn"
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-50 active:scale-95 transition-all disabled:opacity-60"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${syncing ? "animate-spin" : ""}`} />
          <span>{syncing ? "Syncing..." : "Sync / Refresh"}</span>
        </button>
      </div>
      {items === null ? (
        <div className="space-y-3">{Array.from({ length: 4 }).map((_, i) => <div key={i} className="h-20 rounded-3xl bg-slate-100 animate-pulse" />)}</div>
      ) : items.length === 0 ? (
        <div className="text-center py-20 text-slate-400">
          <Receipt className="w-10 h-10 mx-auto mb-3 opacity-50" />
          No payments yet.
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((p) => (
            <div key={p.id} className="rounded-3xl bg-white border border-slate-100 p-4 shadow-sm" data-testid={`payment-row-${p.id}`}>
              <div className="flex items-center justify-between">
                <div>
                  <div className="font-semibold text-slate-900">
                    {KIND_LABEL[p.kind] || p.kind}
                    {p.kind === "deposit" && p.deposit_part === "first" && " (Partial)"}
                    {p.kind === "deposit" && p.deposit_part === "second" && " (Remaining)"}
                  </div>
                  <div className="text-xs text-slate-400 mt-0.5">{fmtDate(p.paid_at || p.created_at, p.payment_method !== "manual_qr")}</div>
                  {(p.kind === "daily" || p.kind === "outstanding" || p.kind === "commission" || p.kind === "salary") && (p.covers_dates || []).length > 0 && (
                    <div className="text-[11px] text-slate-500 mt-0.5">
                      {p.kind === "commission" ? "Commission for: " : p.kind === "salary" ? "Collection for: " : "Rent for: "}
                      {p.covers_dates.slice().sort().join(", ")}
                    </div>
                  )}
                </div>
                <div className="text-right">
                  <div className="font-extrabold text-slate-900">{inr(p.amount)}</div>
                  {p.kind === "outstanding" && p.extra_charge > 0 && (
                    <div className="text-[10px] text-red-500 font-semibold mb-1">
                      Rent {inr(p.base_rent)} + Extra KM {inr(p.extra_charge)}
                    </div>
                  )}
                  <span className={`text-[11px] px-2 py-0.5 rounded-full font-semibold capitalize ${STATUS_UI[p.payment_status] || "bg-slate-100 text-slate-600"}`}>{p.payment_status}</span>
                </div>
              </div>
              {p.transaction_id && (
                <div className="mt-2 pt-2 border-t border-slate-100 flex items-center justify-between gap-2 text-[11px] text-slate-500">
                  <div className="flex items-center gap-1.5">
                    <span className="font-semibold text-slate-700">{p.payment_method || "Razorpay"}</span>
                    {p.receipt_url && (
                      <span className="inline-flex items-center gap-0.5 rounded-full bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] font-bold text-emerald-700">
                        <CheckCircle2 className="w-2.5 h-2.5" /> Receipt Saved
                      </span>
                    )}
                  </div>
                  <span className="font-mono text-slate-600">{`UTR ${p.transaction_id}`}</span>
                </div>
              )}
              {p.receipt_url && (
                <button
                  type="button"
                  onClick={() => openReceipt(p)}
                  data-testid={`view-receipt-${p.id}`}
                  className="mt-2.5 w-full py-2 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100 text-xs font-semibold text-slate-700 flex items-center justify-center gap-1.5 transition-colors"
                >
                  <FileText className="w-3.5 h-3.5 text-emerald-600" /> View Auto-Saved Receipt
                </button>
              )}
              {p.payment_status === "rejected" && (
                <div className="mt-2.5 rounded-2xl bg-red-50 border border-red-200 p-2.5 space-y-2 text-xs text-red-900">
                  <div className="flex items-start gap-1.5 font-semibold text-red-800">
                    <AlertTriangle className="w-3.5 h-3.5 text-red-600 shrink-0 mt-0.5" />
                    <span>Rejected: {p.rejection_reason || "Payment rejected by Accounts"}</span>
                  </div>
                  {(() => {
                    const rejDate = (p.covers_dates || [])[0];
                    const unresolved = rejDate && unresolvedByDate[rejDate];
                    if (!unresolved) return null;
                    return (
                      <div className="grid grid-cols-2 gap-2">
                        <button
                          type="button"
                          onClick={() => handlePayDay({ date: rejDate, daily_rate: unresolved.amount || p.amount, payment_type: unresolved.payment_type || p.payment_type })}
                          className="py-2 px-2 rounded-xl bg-red-600 hover:bg-red-700 text-white font-bold text-[11px] flex items-center justify-center gap-1"
                        >
                          <Wallet className="w-3.5 h-3.5" /> Pay Exact Amount
                        </button>
                        <button
                          type="button"
                          onClick={() => setRejectProofTarget(unresolved)}
                          className="py-2 px-2 rounded-xl bg-white hover:bg-red-100 text-red-700 border border-red-300 font-bold text-[11px] flex items-center justify-center gap-1"
                        >
                          <Upload className="w-3.5 h-3.5" /> Send Screenshot
                        </button>
                      </div>
                    );
                  })()}
                </div>
              )}
              {p.platform_screenshot_urls && Object.keys(p.platform_screenshot_urls).length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5" data-testid={`payment-platform-screenshots-${p.id}`}>
                  {["rapido", "ola", "uber"].map((plat) =>
                    p.platform_screenshot_urls[plat] ? (
                      <button
                        key={plat}
                        type="button"
                        onClick={() => openReceipt(p, p.platform_screenshot_urls[plat], `${plat.charAt(0).toUpperCase() + plat.slice(1)} Earnings Screenshot`)}
                        data-testid={`view-platform-${plat}-${p.id}`}
                        className="flex-1 min-w-[90px] py-1.5 px-2.5 rounded-xl border border-blue-200 bg-blue-50 hover:bg-blue-100 text-[11px] font-bold text-blue-800 capitalize transition-colors"
                      >
                        {plat} Screenshot
                      </button>
                    ) : null
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {receiptModal && (
        <div className="fixed inset-0 z-[90] flex items-center justify-center p-4 bg-slate-900/75 backdrop-blur-sm" onClick={() => setReceiptModal(null)}>
          <div className="relative w-full max-w-sm rounded-3xl bg-white p-4 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between pb-2 border-b border-slate-100">
              <div>
                <div className="text-sm font-bold text-slate-900">{receiptModal.title}</div>
                {receiptModal.utr && <div className="text-[11px] font-mono text-slate-500">UTR {receiptModal.utr}</div>}
              </div>
              <button onClick={() => setReceiptModal(null)} className="p-1.5 rounded-full hover:bg-slate-100 text-slate-500">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="mt-3 flex items-center justify-center min-h-[260px] bg-slate-50 rounded-2xl overflow-hidden">
              {receiptModal.loading ? (
                <Loader2 className="w-6 h-6 animate-spin text-emerald-600" />
              ) : (
                <img src={receiptModal.url} alt="Razorpay Receipt" className="w-full max-h-[65vh] object-contain" />
              )}
            </div>
          </div>
        </div>
      )}

      <PayModals
        pay={pay}
        setPay={(v) => { setPay(v); if (!v) setPayDay(null); }}
        data={data}
        selectedDay={payDay}
        refresh={() => { refresh?.(); loadPayments(); }}
      />
      <RejectProofModal
        target={rejectProofTarget}
        onClose={() => setRejectProofTarget(null)}
        onSubmitted={() => {
          setRejectProofTarget(null);
          refresh?.();
          loadPayments();
        }}
      />
    </div>
  );
}
