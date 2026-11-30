import { useState } from "react";
import { Car, Zap, Package, ShieldCheck } from "lucide-react";
import { useDriver } from "../../context/DriverAuthContext";
import { inr, fmtDate } from "../../lib/format";
import { PayModals } from "./DriverHome";
import BlockedScreen from "./BlockedScreen";

export default function DriverRental() {
  const { data, refresh } = useDriver();
  const [pay, setPay] = useState(null);
  if (!data) return null;
  const { rental, account, deposit, driver } = data;
  const freeRent = data?.free_rent;
  const isTodayFree = !!(account?.is_free_today || freeRent?.is_free_today);

  if (account?.status === "blocked") return <BlockedScreen />;

  return (
    <div className="px-5 pt-6 space-y-5" data-testid="driver-rental">
      <h1 className="text-2xl font-extrabold text-slate-900">My Rental</h1>

      {/* Vehicle Showcase Card */}
      <div className="rounded-3xl bg-gradient-to-br from-red-600 to-red-900 p-5 text-white shadow-lg relative overflow-hidden flex items-center justify-between">
        <div className="relative z-10">
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 bg-white/20 rounded-full text-xs font-bold text-white mb-2">
            <Zap className="w-3.5 h-3.5 text-yellow-300" />
            <span>{rental?.vehicle_reg || rental?.vehicle_number || "Route39 Electric Auto"}</span>
          </div>
          <h2 className="text-xl font-extrabold">{rental?.package_name || "Daily Rental Plan"}</h2>
          <p className="text-xs text-red-200 mt-0.5">
            {rental?.package_category === "salary"
              ? "Fixed Monthly Salary Plan"
              : rental?.package_category === "commission"
              ? `Commission (${driver?.commission_pct || rental?.commission_pct || 50}% / ${100 - (driver?.commission_pct || rental?.commission_pct || 50)}% Split)`
              : `${inr(driver?.daily_rent ?? rental?.daily_rate ?? 0)} / day`}
          </p>
        </div>
        <div className="w-28 h-24 shrink-0 relative z-10 flex items-center justify-center">
          <img 
            src={process.env.PUBLIC_URL + "/vehicle-auto.png"} 
            alt="Route39 Electric Auto" 
            className="w-full h-full object-contain drop-shadow-md"
            onError={(e) => { e.currentTarget.style.display = 'none'; }}
          />
        </div>
      </div>

      <div className="rounded-3xl bg-white border border-slate-100 p-5 shadow-sm space-y-3">
        <Row icon={Package} label="Package" value={`${rental?.package_name || rental?.plan_name || "Daily Rent"}${driver?.employment_type === "part_time" ? " (Part-time)" : ""}`} />
        <Row icon={Car} label="Vehicle Plate" value={rental?.vehicle_reg || rental?.vehicle_number || "Not assigned yet"} />
        <Row label="Rental Start" value={(rental?.start_date || rental?.start) ? fmtDate(rental.start_date || rental.start) : fmtDate(driver?.joining_date)} />
        {rental?.package_category !== "commission" && rental?.package_category !== "salary" && (
          <Row label="Daily Rent" value={isTodayFree ? `${inr(driver?.daily_rent ?? rental?.daily_rate ?? 0)} / day (Today is Free: ₹0)` : `${inr(driver?.daily_rent ?? rental?.daily_rate ?? 0)} / day`} />
        )}
      </div>

      {deposit?.action_required && (
        <button onClick={() => setPay("deposit")} data-testid="rental-pay-deposit-btn"
          className="w-full h-12 rounded-2xl border border-red-500 text-red-600 font-semibold hover:bg-red-50 transition-colors">
          Pay Security Deposit. {inr(deposit?.pay_now)}
        </button>
      )}

      <PayModals pay={pay} setPay={setPay} data={data} refresh={refresh} />
    </div>
  );
}

function Row({ icon: Icon, label, value }) {
  return (
    <div className="flex items-center justify-between">
      <span className="flex items-center gap-2 text-slate-500 text-sm">{Icon && <Icon className="w-4 h-4" />}{label}</span>
      <span className="font-semibold text-slate-800 text-sm text-right">{value}</span>
    </div>
  );
}
