import { useEffect, useState } from "react";
import { Receipt, Sparkles, PlusCircle } from "lucide-react";
import { useDriver } from "../../context/DriverAuthContext";
import dapi from "../../lib/driverApi";
import { inr, fmtDate } from "../../lib/format";
import DriverRentCalendar from "./DriverRentCalendar";
import { PayModals } from "./DriverHome";

const KIND_LABEL = {
  deposit: "Security Deposit",
  daily: "Daily Rent",
  extra_km: "Extra KM Charges",
  outstanding: "Outstanding",
  salary: "Daily Collection",
  commission: "Commission / Collection"
};
const STATUS_UI = {
  paid: "bg-emerald-100 text-emerald-800 border border-emerald-200",
  verified: "bg-emerald-100 text-emerald-800 border border-emerald-200",
  pending: "bg-amber-100 text-amber-800 border border-amber-200",
  failed: "bg-rose-100 text-rose-700 border border-rose-200",
  rejected: "bg-rose-100 text-rose-700 border border-rose-200",
};

export default function DriverPayments() {
  const { data, refresh } = useDriver();
  const [items, setItems] = useState(null);
  const [pay, setPay] = useState(null);

  const loadPayments = () => {
    dapi.get("/driver/payments").then((r) => setItems(r.data)).catch(() => setItems([]));
  };

  useEffect(() => {
    loadPayments();
  }, []);

  const freeRent = data?.free_rent;
  const isTodayFree = !!(data?.account?.is_free_today || freeRent?.is_free_today);
  const isSalary = data?.driver?.payment_type === "salary";
  const isCommission = data?.driver?.payment_type === "commission";

  return (
    <div className="px-5 pt-6 space-y-4" data-testid="driver-payments">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-extrabold text-slate-900">Payments</h1>
        <button
          onClick={() => setPay("daily")}
          data-testid="driver-submit-payment-btn"
          className="px-3.5 py-1.5 rounded-xl bg-red-600 hover:bg-red-700 text-white text-xs font-bold transition-all shadow-sm flex items-center gap-1.5"
        >
          <PlusCircle className="w-3.5 h-3.5" />
          <span>{isSalary ? "Submit Collection" : isCommission ? "Submit Commission" : "Submit Payment"}</span>
        </button>
      </div>

      {isTodayFree && (
        <div className="p-4 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-950 flex items-start gap-3 shadow-sm" data-testid="free-rent-payment-banner">
          <Sparkles className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
          <div>
            <div className="font-bold text-sm">Today is a Free Rent Day! (₹0)</div>
            <div className="text-xs text-emerald-800 mt-0.5">
              {freeRent?.reason || "Launch day celebration — daily rent is waived for today."}
            </div>
          </div>
        </div>
      )}

      {/* Date-wise Rent Calendar */}
      <DriverRentCalendar />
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
                  {(p.kind === "daily" || p.kind === "outstanding") && (p.covers_dates || []).length > 0 && (
                    <div className="text-[11px] text-slate-500 mt-0.5">
                      Rent for: {p.covers_dates.slice().sort().join(", ")}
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
                <div className="mt-2 pt-2 border-t border-slate-100 flex justify-between text-[11px] text-slate-400">
                  <span>{(p.payment_method || "—")}</span>
                  <span>{p.payment_method === "receipt" ? (p.receipt_txn_id ? `TXN ${p.receipt_txn_id}` : "TXN Not detected") : `TXN ${p.transaction_id}`}</span>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      <PayModals pay={pay} setPay={setPay} data={data} refresh={() => { refresh?.(); loadPayments(); }} />
    </div>
  );
}
