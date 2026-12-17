import { useState, useEffect, useRef } from "react";
import { Bike, Wallet, ArrowRight, ShieldCheck, AlertTriangle, Lock, XCircle, Camera, CheckCircle, Loader2, Ticket, Calendar, Clock, Zap, Sparkles, X, Upload } from "lucide-react";
import { useDriver } from "../../context/DriverAuthContext";
import { inr, todayIso } from "../../lib/format";
import dapi from "../../lib/driverApi";
import PayModal from "./PayModal";
import RejectProofModal from "./RejectProofModal";
import DriverRentCalendar from "./DriverRentCalendar";
import BlockedScreen from "./BlockedScreen";
import CatchupScreen from "./CatchupScreen";
import { useNavigate } from "react-router-dom";
import { useNativeCamera } from "../../hooks/useNativeCamera";

// Current hour (0-23) in IST (IST = UTC+5:30, no DST)
const istHour = () => Math.floor(((Date.now() + 5.5 * 3600 * 1000) % (24 * 3600 * 1000)) / 3600000);

const greeting = () => {
  const h = new Date().getHours();
  return h < 12 ? "Good Morning" : h < 17 ? "Good Afternoon" : "Good Evening";
};

export default function DriverHome() {
  const { data, refresh } = useDriver();
  const { captureImage, loading: camLoading } = useNativeCamera();
  const nav = useNavigate();
  const [pay, setPay] = useState(null);
  const [payDay, setPayDay] = useState(null);
  const [selectedCalDay, setSelectedCalDay] = useState(null);
  const [calUnpaidDates, setCalUnpaidDates] = useState([]);
  const [calKey, setCalKey] = useState(0);
  const [rejectProofTarget, setRejectProofTarget] = useState(null);
  const [showEndModal, setShowEndModal] = useState(false);
  const [showLeaveModal, setShowLeaveModal] = useState(false);
  const [leaveDate, setLeaveDate] = useState("");
  const [leaveLoading, setLeaveLoading] = useState(false);
  const [leaveError, setLeaveError] = useState(null);
  
  // Odometer State
  const [odoReading, setOdoReading] = useState("");
  const [odoImage, setOdoImage] = useState(null);
  const [odoLoading, setOdoLoading] = useState(false);
  const [odoError, setOdoError] = useState("");

  const dismissedRef = useRef({ kind: null, rentDue: null, extraKmDue: null });

  const freeRent = data?.free_rent;
  const isTodayFree = !!(data?.account?.is_free_today || freeRent?.is_free_today);
  const handleRefreshAll = () => {
    refresh();
    setCalKey((k) => k + 1);
  };

  const handleRefreshAllRef = useRef(handleRefreshAll);
  handleRefreshAllRef.current = handleRefreshAll;

  const rentMandatory = (data?.account?.rent_due || 0) > 0 && data?.account?.status !== "blocked";

  // Wraps setPay so that closing a popup ("X") is remembered as a dismissal of
  // that exact charge, so the effect above won't instantly reopen it.
  const handleSetPay = (value) => {
    if (value === null && pay) {
      dismissedRef.current = {
        kind: pay,
        rentDue: data?.account?.rent_due || 0,
        extraKmDue: data?.account?.extra_km_due || 0,
      };
      setPayDay(null);
    }
    setPay(value);
  };

  // New day starts at midnight: re-read the account so today's rent popup appears
  // even if the app was left open overnight.
  useEffect(() => {
    // ms until the next IST midnight (IST = UTC+5:30, no DST)
    const IST_MS = 5.5 * 3600 * 1000;
    const DAY_MS = 24 * 3600 * 1000;
    const nowMs = Date.now();
    const msToMidnight = DAY_MS - ((nowMs + IST_MS) % DAY_MS) + 5000;
    const t = setTimeout(() => refresh(), msToMidnight);
    return () => clearTimeout(t);
  }, [data?.account?.today_date, refresh]);

  // Re-read both account and calendar whenever the app comes back to the foreground (covers GPay/PhonePe UPI app switching)
  useEffect(() => {
    const onVis = () => {
      if (document.visibilityState === "visible") handleRefreshAllRef.current();
    };
    const onFocus = () => {
      if (!document.hidden) handleRefreshAllRef.current();
    };
    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("focus", onFocus);
    return () => {
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("focus", onFocus);
    };
  }, []);

  // Auto-show deposit popup if unpaid
  useEffect(() => {
    if (data?.deposit?.action_required) {
      setPay((cur) => cur || "deposit");
    }
  }, [data]);
  
  const handleApplyLeave = async () => {
    if (!leaveDate) return setLeaveError("Please select a date");
    setLeaveLoading(true);
    setLeaveError(null);
    try {
      await dapi.post("/driver/leave", { date: leaveDate });
      setShowLeaveModal(false);
      setLeaveDate("");
      refresh();
    } catch (e) {
      setLeaveError(e.response?.data?.detail || "Failed to apply leave");
    } finally {
      setLeaveLoading(false);
    }
  };
  
  const submitOdo = async (e) => {
    e.preventDefault();
    if (!data?.deposit || data.deposit.action_required) return setOdoError("You must pay the Security Deposit before starting a trip.");
    if (!data?.driver?.active_trip_id && data?.account) {
      if ((data.account.extra_km_due || 0) > 0) return setOdoError("You must pay your Extra KM charges before starting a trip.");
      if ((data.account.rent_due || 0) > 0) return setOdoError("You must pay your Daily Rent before starting a trip.");
    }
    if (!odoReading) return setOdoError("Reading is required");
    if (!odoImage) return setOdoError("Odometer image is required");
    setOdoLoading(true);
    setOdoError("");
    //const wasEndingTrip = !!data?.driver?.active_trip_id;
    try {
      const fd = new FormData();
      fd.append("reading", odoReading);
      fd.append("image", odoImage);
      await dapi.post("/driver/odometer", fd);
      setShowEndModal(false);
      setOdoReading("");
      setOdoImage(null);
      // Small delay to ensure DB write propagates before re-reading
      await new Promise(r => setTimeout(r, 400));
      await refresh();
      // if (wasEndingTrip) setPromptPayAfterTrip(true);
    } catch (err) {
      setOdoError(err.response?.data?.detail || "Failed to upload");
    } finally {
      setOdoLoading(false);
    }
  };
  
  if (!data) {
    return (
      <div className="min-h-[60vh] flex flex-col items-center justify-center gap-3 p-6 text-center" data-testid="driver-home-loading">
        <Loader2 className="w-6 h-6 animate-spin text-red-600" />
        <p className="text-sm font-medium text-slate-600">Loading your account...</p>
        <button
          type="button"
          onClick={refresh}
          className="px-4 py-2 rounded-xl bg-red-600 text-white text-xs font-bold hover:bg-red-700"
        >
          Tap to Retry
        </button>
      </div>
    );
  }
  const { driver, rental, account, deposit } = data;

  if (account?.pending_catchup) return <CatchupScreen />;
  if (account?.status === "blocked") return <BlockedScreen />;

  const todayIsWeekOff = !!account?.today_is_week_off;
  const unpaidDates = account?.unpaid_dates || [];
  const rentByDate = account?.rent_by_date || {};
  const todaySingleAmount = Number(account?.today_short ?? account?.today_due ?? driver?.daily_rent ?? 0);
  const firstUnpaidDate = unpaidDates[0] || account?.today_date;
  const barSingleAmount = todaySingleAmount > 0 ? todaySingleAmount : Number(rentByDate[firstUnpaidDate] ?? driver?.daily_rent ?? 0);

  const allUnpaidDates = (driver?.payment_type || "rent") === "rent" ? unpaidDates : calUnpaidDates;

  const fmtWeekdayDate = (ds, withTodaySuffix = true) => {
    if (!ds) return "";
    try {
      const [yy, mm, dd] = ds.split("-").map(Number);
      const longFmt = new Date(yy, mm - 1, dd).toLocaleDateString("en-IN", {
        weekday: "long",
        day: "numeric",
        month: "short",
        year: "numeric",
      });
      return withTodaySuffix && ds === account?.today_date ? `${longFmt} · Today` : longFmt;
    } catch {
      return ds;
    }
  };
  const fmtShortDay = (ds) => {
    if (!ds) return "";
    try {
      const [yy, mm, dd] = ds.split("-").map(Number);
      return new Date(yy, mm - 1, dd).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
    } catch {
      return ds;
    }
  };

  const sel = selectedCalDay;
  const selIsPaid = !!sel && (sel.status === "paid" || sel.status === "verified" || (sel.status === "pending" && sel.is_paid !== false));
  const selIsPendingPartial = !!sel && sel.status === "pending" && sel.is_paid === false;
  const selIsWeekOff = !!sel && (sel.is_week_off || (sel.reason || "").toLowerCase().includes("week off") || (sel.date === account?.today_date && todayIsWeekOff));
  const selIsFree = !!sel && !selIsPaid && (sel.status === "rent_free" || sel.status === "joining" || sel.status === "before_joining" || sel.status === "pre_launch" || sel.is_free);
  const selIsTomorrow = !!sel && !!sel.is_tomorrow && sel.status === "upcoming";
  const selIsFutureLocked = !!sel && !sel.is_tomorrow && sel.status === "upcoming";
  const selIsDue = !!sel && (sel.status === "due" || sel.status === "rejected" || sel.status === "partial" || selIsPendingPartial);

  const payTargetDate = selIsDue
    ? sel.date
    : (todaySingleAmount > 0 ? account?.today_date : firstUnpaidDate);
  const payTargetAmount = selIsDue
    ? (sel.status === "rejected"
        ? Number(sel.rejected_amount || sel.daily_rate || driver?.daily_rent || 0)
        : (sel.status === "partial" || selIsPendingPartial)
        ? Math.max(0, Number(sel.daily_rate || driver?.daily_rent || 0) - Number(sel.amount || 0))
        : Number(sel.daily_rate || driver?.daily_rent || 0))
    : barSingleAmount;
  const pendingTotal = Number(account?.rent_due || 0);
  const showPendingTotal = false;
  const pendingInfo = (driver?.payment_type || "rent") === "rent" && unpaidDates.length > 0 && pendingTotal > 0
    ? ` · Total pending ${inr(pendingTotal)} (${unpaidDates.length} day${unpaidDates.length > 1 ? "s" : ""})`
    : "";
  const stickyDate = sel?.date || payTargetDate;
  const stickyDateLabel = showPendingTotal
    ? `${unpaidDates.length} days pending · ${fmtShortDay(unpaidDates[0])} to ${fmtShortDay(unpaidDates[unpaidDates.length - 1])}`
    : (fmtWeekdayDate(payTargetDate, true) || (todaySingleAmount > 0 ? "Today's Daily Rent" : "Pending Rent")) + pendingInfo;

  const pkgName = (driver?.package_name || rental?.package_name || "").toLowerCase();
  const limit_km = driver?.package_limit_km || 0;
  const current_month_kms = driver?.current_month_kms || 0;
  const km_percentage = Math.min(100, (current_month_kms / limit_km) * 100);

  const depositPaid = !deposit || deposit.amount === 0 || !deposit.action_required;
  
  // Must match the backend, which stores last_odometer_date in IST
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  
  const isFullyAssigned = !!pkgName && !!driver?.vehicle_id;
  
  const activeTripId = driver?.active_trip_id;
  const needsStartTrip = isFullyAssigned && !activeTripId && driver?.last_odometer_date !== today;
  const needsEndTripForced = isFullyAssigned && activeTripId && driver?.last_odometer_date !== today;
  const isTripActiveToday = isFullyAssigned && activeTripId && driver?.last_odometer_date === today;
  const isTripCompletedToday = isFullyAssigned && !activeTripId && driver?.last_odometer_date === today;
  
  // The START form no longer opens by itself: the driver must tap the START TRIP button
  // (showEndModal). Only an unfinished trip from a previous day still forces the END form.
  const showOdoModal = (needsEndTripForced || showEndModal) && isFullyAssigned && depositPaid;
  const canShowStartBtn = needsStartTrip && depositPaid;
  
  const modalTitle = activeTripId ? "End Trip Odometer" : "Start Trip Odometer";
  const modalDesc = activeTripId 
    ? "Please submit your ending vehicle odometer to finish your trip." 
    : "Please submit your starting vehicle odometer to begin today's trip.";

  return (
    <div className="px-5 pt-6 space-y-5 pb-20" data-testid="driver-home">
      
      {/* Floating Action Buttons - Constrained to Mobile Viewport */}
      {false && (isTripActiveToday || isTripCompletedToday || canShowStartBtn) && (
        <div className="fixed inset-0 z-50 pointer-events-none flex justify-center">
          <div className="w-full max-w-md relative">
            
            {/* END TRIP BUTTON */}
            {isTripActiveToday && (
              <button 
                onClick={() => setShowEndModal(true)}
                className="absolute right-5 bottom-40 w-16 h-16 bg-gradient-to-b from-red-500 to-rose-700 rounded-full shadow-[0_8px_30px_rgb(225,29,72,0.6)] flex flex-col items-center justify-center text-white hover:scale-105 active:scale-95 transition-all border-4 border-white group pointer-events-auto"
              >
                <div className="absolute inset-0 rounded-full border-4 border-red-500/30 animate-ping" style={{ animationDuration: '3s' }}></div>
                <span className="text-[11px] font-black tracking-widest leading-none mt-1">END</span>
                <span className="text-[11px] font-black tracking-widest leading-none">TRIP</span>
              </button>
            )}

            {/* START TRIP BUTTON (first trip of the day, or a new trip after one was completed) */}
            {(isTripCompletedToday || canShowStartBtn) && (
              <button 
                onClick={() => setShowEndModal(true)}
                className="absolute right-5 bottom-40 w-16 h-16 bg-gradient-to-b from-red-500 to-teal-700 rounded-full shadow-[0_8px_30px_rgb(16,185,129,0.6)] flex flex-col items-center justify-center text-white hover:scale-105 active:scale-95 transition-all border-4 border-white group pointer-events-auto"
              >
                <div className="absolute inset-0 rounded-full border-4 border-red-500/30 animate-ping" style={{ animationDuration: '3s' }}></div>
                <span className="text-[11px] font-black tracking-widest leading-none mt-1">START</span>
                <span className="text-[11px] font-black tracking-widest leading-none">TRIP</span>
              </button>
            )}

          </div>
        </div>
      )}

      {/* Odometer Modal Overlay */}
      {showOdoModal && (
        <div 
          className="fixed inset-0 z-[60] flex items-center justify-center p-5 bg-slate-900/60 backdrop-blur-sm transition-opacity"
          onTouchStart={e => e.stopPropagation()}
          onTouchEnd={e => e.stopPropagation()}
        >
          <div className="bg-white w-full max-w-sm rounded-3xl p-6 shadow-2xl relative animate-in fade-in zoom-in duration-300">
            
            {showEndModal && !needsEndTripForced && (
              <button onClick={() => setShowEndModal(false)} className="absolute top-4 right-4 p-2 bg-slate-100 hover:bg-slate-200 rounded-full transition-colors">
                <XCircle className="w-5 h-5 text-slate-500" />
              </button>
            )}

            <div className="flex flex-col items-center text-center mt-2 mb-6">
              <div className={`w-16 h-16 rounded-full flex items-center justify-center mb-4 ${activeTripId ? 'bg-red-100 text-red-500' : 'bg-red-100 text-red-500'}`}>
                <Camera className="w-8 h-8" />
              </div>
              <h2 className="text-xl font-extrabold text-slate-900 mb-2">{modalTitle}</h2>
              <p className="text-slate-500 text-sm">{modalDesc}</p>
            </div>
            
            {odoError && (
              <div className="p-3 bg-red-50 border border-red-100 rounded-xl mb-4 text-center">
                <div className="text-red-600 text-sm font-semibold mb-2">{odoError}</div>
                {odoError.includes("Extra KM") && (
                  <button 
                    onClick={() => { setShowEndModal(false); setPay("extra_km"); }}
                    className="px-4 py-1.5 bg-red-600 text-white text-xs font-bold rounded-lg hover:bg-red-700 transition-colors shadow-sm"
                  >
                    Pay Extra KM Now
                  </button>
                )}
                {odoError.includes("Daily Rent") && (
                  <button 
                    onClick={() => { setShowEndModal(false); setPay("daily"); }}
                    className="px-4 py-1.5 bg-red-600 text-white text-xs font-bold rounded-lg hover:bg-red-700 transition-colors shadow-sm"
                  >
                    Pay Daily Rent Now
                  </button>
                )}
              </div>
            )}
            
            {(!activeTripId && ((account?.extra_km_due || 0) > 0 || (account?.rent_due || 0) > 0)) ? (
              <div className="flex flex-col items-center text-center mt-2">
                <div className="w-16 h-16 rounded-full bg-red-100 text-red-500 flex items-center justify-center mb-4">
                  <AlertTriangle className="w-8 h-8" />
                </div>
                {(account?.extra_km_due || 0) > 0 ? (
                  <>
                    <h2 className="text-xl font-extrabold text-slate-900 mb-2">Extra KM Charges Due</h2>
                    <p className="text-slate-500 text-sm mb-6">
                      You have extra KM charges of {inr(account.extra_km_due)} from your last trip. Please pay this first before your daily rent.
                    </p>
                    <button 
                      onClick={() => { setShowEndModal(false); setPay("extra_km"); }}
                      className="w-full h-12 bg-red-600 hover:bg-red-700 text-white rounded-2xl font-bold transition-colors"
                    >
                      Pay Extra KM Charges Now
                    </button>
                  </>
                ) : (
                  <>
                    <h2 className="text-xl font-extrabold text-slate-900 mb-2">Daily Rent Due</h2>
                    <p className="text-slate-500 text-sm mb-6">
                      Please pay daily rent of {inr(barSingleAmount)} to start your trip.
                      <br /><br />
                      <span className="block text-xs font-medium text-slate-400">Note: Daily rental amount must be paid to operate the vehicle for today.</span>
                    </p>
                    <button 
                      onClick={() => { setShowEndModal(false); setPay("daily"); }}
                      className="w-full h-12 bg-red-600 hover:bg-red-700 text-white rounded-2xl font-bold transition-colors"
                    >
                      Pay Daily Rent Now ({inr(barSingleAmount)})
                    </button>
                  </>
                )}
              </div>
            ) : (
              <form onSubmit={submitOdo} className="space-y-4">
                <button 
                  type="button" 
                  onClick={async () => {
                    const file = await captureImage();
                    if (file) setOdoImage(file);
                  }}
                  disabled={camLoading}
                  className={`relative h-32 w-full rounded-2xl border-2 flex flex-col items-center justify-center overflow-hidden transition-colors ${odoImage ? 'border-red-500 bg-red-50/50' : 'border-slate-200 hover:border-slate-300 bg-slate-50'}`}>
                  {odoImage ? (
                    <div className="absolute inset-0 w-full h-full">
                      <img src={URL.createObjectURL(odoImage)} alt="Preview" className="w-full h-full object-cover opacity-80" />
                      <div className="absolute inset-0 flex flex-col items-center justify-center bg-red-900/30">
                        <CheckCircle className="w-8 h-8 text-white mb-1 shadow-sm" />
                        <span className="font-bold text-white text-sm drop-shadow-md">Captured</span>
                      </div>
                    </div>
                  ) : (
                    <>
                      {camLoading ? (
                        <Loader2 className="w-6 h-6 text-red-500 animate-spin mb-1.5" />
                      ) : (
                        <Camera className="w-6 h-6 text-slate-400 mb-1.5" />
                      )}
                      <span className="font-medium text-slate-600 text-sm">{camLoading ? "Opening..." : "Tap to Capture"}</span>
                    </>
                  )}
                </button>

              <input 
                type="number" 
                placeholder="Enter exact meter reading"
                value={odoReading}
                onChange={e => setOdoReading(e.target.value)}
                className="w-full h-12 rounded-xl border-2 border-slate-200 bg-slate-50 px-4 font-medium outline-none focus:border-red-500 focus:bg-white transition-colors"
                required
              />
              
              <button 
                type="submit" 
                disabled={odoLoading}
                className={`w-full h-12 text-white rounded-xl font-bold flex items-center justify-center disabled:opacity-50 transition-colors ${activeTripId ? 'bg-red-500 hover:bg-red-600' : 'bg-red-500 hover:bg-red-600'}`}
              >
                {odoLoading ? <Loader2 className="w-6 h-6 animate-spin" /> : "Submit Reading"}
              </button>
            </form>
            )}
          </div>
        </div>
      )}

      {/* Rejected Payment Alert Banner */}
      {data?.rejected_payments?.length > 0 && (() => {
        const rej = data.rejected_payments[0];
        const exactAmt = rej.amount || data.account?.rent_due || driver?.daily_rent || 0;
        const payKind = rej.payment_type === "commission" ? "commission" : rej.payment_type === "salary" ? "salary" : "daily";
        return (
          <div className="rounded-2xl bg-red-50 border-2 border-red-500 p-4 shadow-md text-red-900" data-testid="rejected-payment-alert">
            <div className="flex items-start gap-3">
              <div className="p-2 bg-red-100 text-red-600 rounded-xl shrink-0 mt-0.5">
                <AlertTriangle className="w-5 h-5" />
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex items-center justify-between flex-wrap gap-1">
                  <span className="font-extrabold text-sm text-red-700 uppercase tracking-wide">Payment Rejected by Accounts</span>
                  <span className="text-xs font-bold text-red-700 bg-red-100 px-2 py-0.5 rounded-full">{rej.payment_date}</span>
                </div>
                <p className="text-xs text-red-900 mt-1 font-medium">
                  Reason: <span className="font-bold">{rej.reason || "Payment rejected"}</span>
                </p>
                <p className="text-[11px] text-slate-600 mt-1">
                  Your payment for this date was rejected. Pay the exact amount online or send your completed payment screenshot for Accounts verification.
                </p>
                <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setPayDay({
                        date: rej.payment_date,
                        daily_rate: exactAmt,
                        payment_type: rej.payment_type || driver?.payment_type,
                      });
                      setPay(payKind);
                    }}
                    data-testid="retry-payment-btn"
                    className="w-full py-2.5 px-3 bg-red-600 hover:bg-red-700 text-white rounded-xl text-xs font-bold shadow transition-colors flex items-center justify-center gap-1.5"
                  >
                    <Wallet className="w-4 h-4 shrink-0" />
                    <span>
                      {payKind === "commission" || payKind === "salary"
                        ? "Pay Exact Amount Online"
                        : `Pay Exact Amount (${inr(exactAmt)})`}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setRejectProofTarget(rej)}
                    data-testid="upload-reject-proof-btn"
                    className="w-full py-2.5 px-3 bg-white hover:bg-red-100 text-red-700 border border-red-400 rounded-xl text-xs font-bold shadow-sm transition-colors flex items-center justify-center gap-1.5"
                  >
                    <Upload className="w-4 h-4 shrink-0" />
                    <span>Send Paid Screenshot</span>
                  </button>
                </div>
                {data.rejected_payments.length > 1 && (
                  <div className="mt-2 text-[11px] font-semibold text-red-700">
                    +{data.rejected_payments.length - 1} more rejected payment{data.rejected_payments.length - 1 > 1 ? "s" : ""} in the calendar below
                  </div>
                )}
              </div>
            </div>
          </div>
        );
      })()}

      <div className="pr-14">
        <p className="text-slate-500 text-sm">{greeting()},</p>
        <h1 className="text-2xl font-extrabold text-slate-900">{driver.name} 👋</h1>
      </div>

      {/* Hero Card */}
      <div className="rounded-[1.5rem] bg-gradient-to-br from-red-700 to-red-950 text-white p-6 shadow-xl relative overflow-hidden" data-testid="rental-card">
        <div className="absolute right-4 top-5 w-24 h-20 pointer-events-none opacity-90 drop-shadow-xl flex items-center justify-center">
          <img 
            src={process.env.PUBLIC_URL + "/vehicle-auto.png"} 
            alt="Route39 Electric Auto" 
            className="w-full h-full object-contain"
            onError={(e) => { e.currentTarget.style.display = 'none'; }}
          />
        </div>

        <div className="flex items-center gap-2 mb-2 relative z-10 pr-24">
          <Ticket className="w-5 h-5 text-red-200" />
          <span className="text-sm font-medium text-red-100 tracking-wide">
            {rental?.vehicle_reg || "NO VEHICLE ASSIGNED"} 
            {driver?.vehicle_plate && driver.vehicle_plate !== rental?.vehicle_reg ? ` • ${driver.vehicle_plate}` : ""}
          </span>
        </div>
        
        <h2 className="text-3xl font-extrabold tracking-tight leading-tight mb-1 relative z-10 pr-24">
          {driver?.payment_type === "salary" ? "Salary Basis" : driver?.payment_type === "commission" ? "Commission Basis" : (driver?.package_name || rental?.package_name || "Daily Rent")}
        </h2>
        <p className="text-xs text-red-300 font-bold tracking-widest uppercase mb-3 relative z-10">
          {driver?.name || "UNKNOWN"} - {driver?.city || "Bangalore"}
        </p>

        {/* Today's Rent / Scheme Status Pill */}
        <div className="relative z-10 mb-5">
          {todayIsWeekOff ? (
            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/30 border border-emerald-300/60 text-emerald-100 rounded-full text-xs font-bold shadow-sm" data-testid="week-off-status-pill">
              <CheckCircle className="w-3.5 h-3.5 text-emerald-200" />
              <span>You are on Week-off today · No need to pay</span>
            </div>
          ) : driver?.payment_type === "salary" ? (
            isTodayFree ? (
              <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/30 border border-emerald-300/60 text-emerald-100 rounded-full text-xs font-bold shadow-sm" data-testid="free-rent-status-pill">
                <Sparkles className="w-3.5 h-3.5 text-yellow-300" />
                <span>{account?.today_attendance_pending ? "Today: Attendance not marked yet" : "Today: No Rent Required (₹0)"}</span>
              </div>
            ) : account?.today_pending_verification ? (
              <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-amber-500/30 border border-amber-300/60 text-amber-100 rounded-full text-xs font-bold shadow-sm" data-testid="pending-verification-pill">
                <Clock className="w-3.5 h-3.5 text-amber-200" />
                <span>Submitted · Pending Accounts ({inr(account?.today_paid_amount || 0)})</span>
              </div>
            ) : account?.today_paid ? (
              <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/25 border border-emerald-400/50 text-emerald-200 rounded-full text-xs font-bold shadow-sm" data-testid="salary-status-pill">
                <CheckCircle className="w-3.5 h-3.5 text-emerald-300" />
                <span>Today&apos;s Collection Paid ({inr(account?.today_paid_amount || 0)})</span>
              </div>
            ) : (
              <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/30 border border-emerald-300/60 text-emerald-100 rounded-full text-xs font-bold shadow-sm" data-testid="salary-status-pill">
                <Clock className="w-3.5 h-3.5 text-emerald-300" />
                <span>Salary Basis · Pay Today&apos;s Earnings Collection</span>
              </div>
            )
          ) : driver?.payment_type === "commission" ? (
            isTodayFree ? (
              <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/30 border border-emerald-300/60 text-emerald-100 rounded-full text-xs font-bold shadow-sm" data-testid="free-rent-status-pill">
                <Sparkles className="w-3.5 h-3.5 text-yellow-300" />
                <span>{account?.today_attendance_pending ? "Today: Attendance not marked yet" : "Today: No Rent Required (₹0)"}</span>
              </div>
            ) : account?.today_pending_verification ? (
              <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-amber-500/30 border border-amber-300/60 text-amber-100 rounded-full text-xs font-bold shadow-sm" data-testid="pending-verification-pill">
                <Clock className="w-3.5 h-3.5 text-amber-200" />
                <span>Submitted · Pending Accounts ({inr(account?.today_paid_amount || 0)})</span>
              </div>
            ) : account?.today_paid ? (
              <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/25 border border-emerald-400/50 text-emerald-200 rounded-full text-xs font-bold shadow-sm" data-testid="commission-status-pill">
                <CheckCircle className="w-3.5 h-3.5 text-emerald-300" />
                <span>Today&apos;s Commission Paid ({inr(account?.today_paid_amount || 0)})</span>
              </div>
            ) : (
              <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-blue-500/30 border border-blue-300/60 text-blue-100 rounded-full text-xs font-bold shadow-sm" data-testid="commission-status-pill">
                <Clock className="w-3.5 h-3.5 text-blue-300" />
                <span>Commission ({driver?.commission_pct || 50}/{100 - (driver?.commission_pct || 50)}) · Pay Today&apos;s Share</span>
              </div>
            )
          ) : isTodayFree ? (
            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/30 border border-emerald-300/60 text-emerald-100 rounded-full text-xs font-bold shadow-sm" data-testid="free-rent-status-pill">
              <Sparkles className="w-3.5 h-3.5 text-yellow-300" />
              <span>{account?.today_attendance_pending ? "Today: Attendance not marked yet" : "Today: No Rent Required (₹0)"}</span>
            </div>
          ) : account?.today_pending_verification ? (
            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-amber-500/30 border border-amber-300/60 text-amber-100 rounded-full text-xs font-bold shadow-sm" data-testid="pending-verification-pill">
              <Clock className="w-3.5 h-3.5 text-amber-200" />
              <span>Submitted · Pending Accounts ({inr(account?.today_paid_amount || driver?.daily_rent || 0)})</span>
            </div>
          ) : account?.today_paid ? (
            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/25 border border-emerald-400/50 text-emerald-200 rounded-full text-xs font-bold shadow-sm">
              <CheckCircle className="w-3.5 h-3.5 text-emerald-300" />
              <span>Today's Rent Paid ({inr(account?.today_paid_amount || driver?.daily_rent || 0)})</span>
            </div>
          ) : (
            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-amber-500/25 border border-amber-400/50 text-amber-200 rounded-full text-xs font-bold shadow-sm">
              <Clock className="w-3.5 h-3.5 text-amber-300" />
              <span>Today's Rent: {inr(todaySingleAmount > 0 ? todaySingleAmount : (driver?.daily_rent ?? 0))} (Due)</span>
            </div>
          )}
        </div>

        <div className="relative z-10 grid grid-cols-2 gap-y-4 gap-x-8 text-sm">
          <div>
            <div className="text-red-300/80 mb-0.5 text-xs">Start Date</div>
            <div className="font-semibold">{rental?.start_date ? new Date(rental.start_date).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : "—"}</div>
          </div>
          <div>
            <div className="text-red-300/80 mb-0.5 text-xs">End Date</div>
            <div className="font-semibold">Ongoing</div>
          </div>
          <div>
            <div className="text-red-300/80 mb-0.5 text-xs">Package Pattern</div>
            <div className="font-semibold">
              {driver?.payment_type === "commission" ? `Commission (${driver?.commission_pct || 50}%)` : driver?.payment_type === "salary" ? "Salary Plan" : "Daily Rent"}
            </div>
          </div>
          <div>
            <div className="text-red-300/80 mb-0.5 text-xs">Value</div>
            <div className="font-semibold">
              {driver?.payment_type === "commission"
                ? `${driver?.commission_pct || 50}% / ${100 - (driver?.commission_pct || 50)}% Split`
                : driver?.payment_type === "salary"
                ? (driver?.salary ? inr(driver.salary) + "/mo" : "Fixed Monthly Salary")
                : inr(driver?.daily_rent ?? rental?.daily_rate ?? 0)}
            </div>
          </div>

          <div className="hidden col-span-2 mt-2 pt-4 border-t border-red-600/30">
            <div className="grid grid-cols-1 gap-3">

              {/* Daily KM Limit */}
              <div className="bg-red-800/50 rounded-2xl p-3">
                <div className="text-[10px] text-red-300/70 font-semibold uppercase tracking-wider mb-2">Monthly Limit</div>
                <div className="text-2xl font-extrabold leading-none">
                  {(driver.monthly_km_limit || (driver.daily_limit_km || 0) * 30)}
                  <span className="text-xs font-normal text-red-300/80 ml-1">km</span>
                </div>
                <div className="mt-2">
                  <div className="flex justify-between text-[11px] text-red-300/80 mb-1">
                    <span>This month: <span className="font-bold text-white">{driver.month_km_used || 0} km</span></span>
                    <span>{Math.max(0, (driver.monthly_km_limit || (driver.daily_limit_km || 0) * 30) - (driver.month_km_used || 0))} left</span>
                  </div>
                  <div className="w-full bg-red-900/60 rounded-full h-1.5 overflow-hidden">
                    <div 
                      className="bg-red-400 h-1.5 rounded-full transition-all"
                      style={{ width: `${Math.min(100, ((driver.month_km_used || 0) / ((driver.monthly_km_limit || (driver.daily_limit_km || 0) * 30) || 1)) * 100)}%` }}
                    />
                  </div>
                  <div className="text-[10px] text-red-300/60 mt-1">
                    {(driver.today_extra_km || 0) > 0 ? `${driver.today_extra_km} km over today's limit` : "Resets every month"}
                  </div>
                </div>
              </div>

            </div>
            <div className="text-[10px] text-red-300/60 leading-tight mt-2 text-center">
              Overage ₹{driver.overage_per_km || 0}/km above the monthly limit · Extra km billed separately
            </div>
            
            {/* Paid Leave Status */}
            {/* <div className="col-span-2 mt-4 pt-4 border-t border-red-600/30">
              <div className="bg-white/10 rounded-xl p-4 border border-white/5 flex items-center justify-between">
                <div>
                  <div className="text-[10px] text-red-200 font-semibold uppercase tracking-wider mb-1">Paid Leaves</div>
                  <div className="text-sm font-bold text-white">
                    {driver?.leaves_taken_this_month || 0} / {driver?.leave_quota || 0} Used
                  </div>
                  {driver?.paid_leaves?.includes(new Date().toLocaleDateString('en-CA')) && (
                    <div className="text-xs text-yellow-300 font-bold mt-1">✨ You are on Paid Leave today!</div>
                  )}
                </div>
                <button 
                  onClick={() => setShowLeaveModal(true)}
                  className="bg-red-500 hover:bg-red-400 text-slate-900 px-4 py-2 rounded-lg text-xs font-bold transition-colors"
                >
                  Apply Leave
                </button>
              </div>
            </div> */}
            
          </div>
        </div>
      </div>

      {todayIsWeekOff && (
        <div className="rounded-2xl bg-emerald-50 border border-emerald-200 p-4 flex items-center gap-3 shadow-sm" data-testid="home-week-off-banner">
          <div className="w-10 h-10 rounded-full bg-emerald-100 text-emerald-600 flex items-center justify-center shrink-0">
            <CheckCircle className="w-5 h-5" />
          </div>
          <div>
            <div className="text-sm font-extrabold text-emerald-950">You are on Week-off today — No need to pay</div>
            <div className="text-xs text-emerald-800 mt-0.5">Today&apos;s rent is ₹0. Enjoy your rest day!</div>
          </div>
        </div>
      )}

      {/* Security Deposit (shown only when unpaid) */}
      {!depositPaid && deposit?.amount > 0 && (
        <div className="space-y-3 mt-4">
          <div className="rounded-3xl bg-white border border-slate-100 p-4 shadow-sm flex items-center justify-between" data-testid="home-deposit">
            <div>
              <div className="flex items-center gap-1.5 text-slate-500 text-xs"><Wallet className="w-3.5 h-3.5" /> Security Deposit</div>
              <div className="text-xl font-extrabold mt-1 text-slate-900">{inr(deposit.pay_now)}</div>
              <div className="text-[11px] mt-0.5 text-amber-600">{deposit.status === "partial" ? "Remaining amount due" : deposit.partial_enabled ? "Partial payment pending" : "Pending"}</div>
            </div>
            <button onClick={() => setPay("deposit")} data-testid="home-pay-deposit-btn"
              className="h-10 px-4 rounded-xl bg-red-600 text-white text-xs font-bold hover:bg-red-700 transition-colors">
              Pay Deposit
            </button>
          </div>
        </div>
      )}

      {/* Rent & Payment Calendar directly on Home */}
      <div className="mt-4">
        <DriverRentCalendar
          compact={true}
          onSelectDay={setSelectedCalDay}
          onUnpaidDatesChange={setCalUnpaidDates}
          onPayDay={(day) => {
            setPayDay(day);
            setPay(day?.payment_type === "commission" ? "commission" : day?.payment_type === "salary" ? "salary" : "daily");
          }}
          onUploadRejectedProof={(day) => setRejectProofTarget(day)}
          refreshKey={calKey}
        />
      </div>

      {/* Spacer to prevent content from hiding behind sticky bar */}
      <div className="h-24"></div>

      {/* Sticky Bottom Payment Bar - synced strictly with selected calendar date */}
      {(account?.extra_km_due || 0) > 0 ? (
        <div className="fixed bottom-16 left-1/2 -translate-x-1/2 bg-white border-t border-slate-200 shadow-[0_-4px_12px_rgba(0,0,0,0.05)] p-4 flex items-center justify-between z-40 max-w-md w-full">
          <div>
            <div className="text-2xl font-bold text-red-500 leading-none mb-1">{inr(account.extra_km_due)}</div>
            <div className="text-xs text-red-500 font-semibold">Extra KM charges</div>
          </div>
          <button
            data-testid="home-pay-btn"
            onClick={() => setPay("extra_km")}
            className="bg-red-600 hover:bg-red-700 text-white px-6 h-12 rounded-xl font-semibold transition-colors"
          >
            Pay Extra KM
          </button>
        </div>
      ) : selIsPaid ? (
        <div className="fixed bottom-16 left-1/2 -translate-x-1/2 bg-emerald-50 border-t border-emerald-200 shadow-[0_-4px_12px_rgba(0,0,0,0.05)] p-4 flex items-center justify-between z-40 max-w-md w-full" data-testid="home-paid-bottom-bar">
          <div className="flex items-center gap-2.5 min-w-0">
            <CheckCircle className="w-5 h-5 text-emerald-600 shrink-0" />
            <div className="min-w-0">
              <div className="text-sm font-extrabold text-emerald-950 leading-tight truncate">
                Paid · {fmtWeekdayDate(sel.date, false)}
              </div>
              <div className="text-xs text-emerald-800 font-medium">
                {sel.amount > 0 ? `${inr(sel.amount)} · ` : ""}
                {sel.status === "pending" ? "Pending Accounts verification" : "Verified payment"}
              </div>
            </div>
          </div>
          <span className="text-xs font-extrabold px-3 py-1.5 rounded-full bg-emerald-100 text-emerald-800 border border-emerald-300 shrink-0">Paid</span>
        </div>
      ) : sel?.status === "inactive" ? (
        <div className="fixed bottom-16 left-1/2 -translate-x-1/2 bg-slate-50 border-t border-slate-200 shadow-[0_-4px_12px_rgba(0,0,0,0.05)] p-4 flex items-center justify-between z-40 max-w-md w-full" data-testid="home-inactive-bottom-bar">
          <div className="min-w-0">
            <div className="text-sm font-extrabold text-slate-800 leading-tight truncate">
              {sel.status_label || "Inactive (Relieved)"}
            </div>
            <div className="text-xs text-slate-600 font-medium truncate">
              {sel.reason || `No rent on ${fmtShortDay(sel.date)} (₹0)`}
            </div>
          </div>
          <span className="text-xs font-extrabold px-3 py-1.5 rounded-full bg-slate-200 text-slate-700 border border-slate-300 shrink-0">
            ₹0 Due
          </span>
        </div>
      ) : (selIsWeekOff || selIsFree || (!sel && todayIsWeekOff && unpaidDates.length === 0)) ? (
        <div className="fixed bottom-16 left-1/2 -translate-x-1/2 bg-emerald-50 border-t border-emerald-200 shadow-[0_-4px_12px_rgba(0,0,0,0.05)] p-4 flex items-center justify-between z-40 max-w-md w-full" data-testid="home-week-off-bottom-bar">
          <div className="flex items-center gap-2.5 min-w-0">
            <CheckCircle className="w-5 h-5 text-emerald-600 shrink-0" />
            <div className="min-w-0">
              <div className="text-sm font-extrabold text-emerald-950 leading-tight truncate">
                {selIsWeekOff || (!sel && todayIsWeekOff)
                  ? "You are on Week-off"
                  : (sel?.status === "before_joining" || sel?.status === "pre_launch")
                  ? (sel.status_label || "Not Active")
                  : (sel?.status_label || "No Rent Day")}
              </div>
              <div className="text-xs text-emerald-800 font-medium">
                {sel ? `No need to pay on ${fmtShortDay(sel.date)} (₹0)` : "No need to pay today (₹0)"}
              </div>
            </div>
          </div>
          <span className="text-xs font-extrabold px-3 py-1.5 rounded-full bg-emerald-100 text-emerald-800 border border-emerald-300 shrink-0">
            {selIsWeekOff || (!sel && todayIsWeekOff) ? "Week-off" : "₹0 Due"}
          </span>
        </div>
      ) : selIsTomorrow ? (
        allUnpaidDates.length > 0 ? (
          <div className="fixed bottom-16 left-1/2 -translate-x-1/2 bg-amber-50 border-t border-amber-200 shadow-[0_-4px_12px_rgba(0,0,0,0.05)] p-4 flex items-center justify-between gap-3 z-40 max-w-md w-full" data-testid="home-pending-first-bottom-bar">
            <div className="min-w-0">
              <div className="text-xs font-extrabold text-red-700 leading-snug">
                Pay pending date first: {allUnpaidDates.map(fmtShortDay).join(", ")}
              </div>
              <div className="text-[11px] text-slate-700 font-medium mt-0.5">
                Clear previous due(s) before paying tomorrow ({fmtShortDay(sel.date)})
              </div>
            </div>
            <button
              data-testid="home-pay-btn"
              onClick={() => {
                const targetD = allUnpaidDates[0];
                const amt = Number(rentByDate[targetD] ?? driver?.daily_rent ?? 0);
                setPayDay({ date: targetD, daily_rate: amt, payment_type: driver?.payment_type || "rent" });
                setPay("daily");
              }}
              className="bg-red-600 hover:bg-red-700 text-white px-4 h-11 rounded-xl text-xs font-bold whitespace-nowrap shrink-0 transition-colors"
            >
              Pay {fmtShortDay(allUnpaidDates[0])}
            </button>
          </div>
        ) : (
          <div className="fixed bottom-16 left-1/2 -translate-x-1/2 bg-white border-t border-slate-200 shadow-[0_-4px_12px_rgba(0,0,0,0.05)] p-4 flex items-center justify-between z-40 max-w-md w-full" data-testid="home-tomorrow-pay-bottom-bar">
            <div>
              {driver?.payment_type === "commission" ? (
                <>
                  <div className="text-base font-extrabold text-slate-900 leading-none mb-1">
                    Commission ({driver?.commission_pct || 50}/{100 - (driver?.commission_pct || 50)})
                  </div>
                  <div className="text-xs text-slate-700 font-semibold" data-testid="home-sticky-rent-label">
                    {fmtWeekdayDate(sel.date, false)} · Next Day
                  </div>
                </>
              ) : driver?.payment_type === "salary" ? (
                <>
                  <div className="text-base font-extrabold text-slate-900 leading-none mb-1">
                    Next Day Collection
                  </div>
                  <div className="text-xs text-slate-700 font-semibold" data-testid="home-sticky-rent-label">
                    {fmtWeekdayDate(sel.date, false)} · Next Day
                  </div>
                </>
              ) : (
                <>
                  <div className="text-2xl font-bold text-red-600 leading-none mb-1" data-testid="home-sticky-rent-amount">
                    {inr(Number(sel.daily_rate || driver?.daily_rent || 0))}
                  </div>
                  <div className="text-xs text-slate-700 font-semibold" data-testid="home-sticky-rent-label">
                    {fmtWeekdayDate(sel.date, false)} · Next Day
                  </div>
                </>
              )}
            </div>
            <button
              data-testid="home-pay-btn"
              onClick={() => {
                const amt = Number(sel.daily_rate || driver?.daily_rent || 0);
                setPayDay({ date: sel.date, daily_rate: amt, payment_type: driver?.payment_type || "rent" });
                setPay("daily");
              }}
              className="bg-red-600 hover:bg-red-700 text-white px-6 h-12 rounded-xl font-semibold transition-colors"
            >
              {driver?.payment_type === "commission"
                ? "Pay Commission"
                : driver?.payment_type === "salary"
                ? "Pay Collection"
                : "Pay Rent"}
            </button>
          </div>
        )
      ) : selIsFutureLocked ? (
        <div className="fixed bottom-16 left-1/2 -translate-x-1/2 bg-slate-50 border-t border-slate-200 shadow-[0_-4px_12px_rgba(0,0,0,0.05)] p-4 flex items-center justify-between z-40 max-w-md w-full" data-testid="home-future-locked-bottom-bar">
          <div>
            <div className="text-sm font-bold text-slate-800 leading-tight">{fmtWeekdayDate(sel.date, false)}</div>
            <div className="text-xs text-slate-500 font-medium">Only next day (tomorrow) can be paid in advance</div>
          </div>
          <span className="text-[11px] font-bold px-3 py-1 rounded-full bg-slate-200 text-slate-600 shrink-0">Locked</span>
        </div>
      ) : (selIsDue || (!sel && !isTodayFree && (unpaidDates.length > 0 || todaySingleAmount > 0 || ((driver?.payment_type === "commission" || driver?.payment_type === "salary") && !account?.today_paid)))) ? (
        <div className="fixed bottom-16 left-1/2 -translate-x-1/2 bg-white border-t border-slate-200 shadow-[0_-4px_12px_rgba(0,0,0,0.05)] p-4 flex items-center justify-between z-40 max-w-md w-full">
          <div>
            {driver?.payment_type === "commission" ? (
              <>
                <div className="text-base font-extrabold text-slate-900 leading-none mb-1">
                  Commission ({driver?.commission_pct || 50}/{100 - (driver?.commission_pct || 50)})
                </div>
                <div className="text-xs text-slate-700 font-semibold" data-testid="home-sticky-rent-label">
                  {stickyDateLabel}
                </div>
              </>
            ) : driver?.payment_type === "salary" ? (
              <>
                <div className="text-base font-extrabold text-slate-900 leading-none mb-1">
                  {payTargetDate === account?.today_date ? "Today's Collection" : "Pending Collection"}
                </div>
                <div className="text-xs text-slate-700 font-semibold" data-testid="home-sticky-rent-label">
                  {stickyDateLabel}
                </div>
              </>
            ) : (
              <>
                <div className="text-2xl font-bold text-red-600 leading-none mb-1" data-testid="home-sticky-rent-amount">
                  {inr(showPendingTotal ? pendingTotal : payTargetAmount)}
                </div>
                <div className="text-xs text-slate-700 font-semibold" data-testid="home-sticky-rent-label">
                  {stickyDateLabel}
                </div>
              </>
            )}
          </div>
          <button
            data-testid="home-pay-btn"
            onClick={() => {
              if (showPendingTotal) { setPayDay(null); setPay("outstanding"); return; }
              setPayDay({ date: payTargetDate, daily_rate: payTargetAmount, payment_type: driver?.payment_type || "rent" });
              setPay("daily");
            }}
            className="bg-red-600 hover:bg-red-700 text-white px-6 h-12 rounded-xl font-semibold transition-colors"
          >
            {driver?.payment_type === "commission"
              ? "Pay Commission"
              : driver?.payment_type === "salary"
              ? "Pay Collection"
              : "Pay Rent"}
          </button>
        </div>
      ) : null}

      <PayModals pay={pay} setPay={handleSetPay} data={data} refresh={handleRefreshAll} lockRent={rentMandatory} selectedDay={payDay} defaultDate={stickyDate} />
      <RejectProofModal
        target={rejectProofTarget}
        onClose={() => setRejectProofTarget(null)}
        onSubmitted={() => {
          setRejectProofTarget(null);
          handleRefreshAll();
        }}
      />
      {/* Leave Modal */}
      {showLeaveModal && (
        <div className="fixed inset-0 z-[100] flex flex-col items-center justify-end">
          <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm" onClick={() => setShowLeaveModal(false)} />
          <div className="relative w-full max-w-md bg-white rounded-t-3xl p-6 shadow-2xl animate-in slide-in-from-bottom flex flex-col max-h-[90vh]">
            <div className="w-12 h-1.5 bg-slate-200 rounded-full mx-auto mb-6" />
            <div className="flex items-center gap-3 mb-4">
              <div className="w-10 h-10 rounded-full bg-red-100 flex items-center justify-center text-red-600">
                <Calendar className="w-5 h-5" />
              </div>
              <div>
                <h3 className="font-display text-xl font-bold text-slate-900">Apply Paid Leave</h3>
                <p className="text-sm text-slate-500">
                  {driver?.leaves_taken_this_month || 0} / {driver?.leave_quota || 0} leaves used this month
                </p>
              </div>
            </div>
            
            <p className="text-xs text-slate-500 mb-6 bg-slate-50 p-3 rounded-lg">
              When on Paid Leave, you will not be charged daily rent for that day. 
              However, Extra KM charges will still apply if you exceed your monthly limit.
            </p>

            <label className="text-sm font-bold text-slate-700 mb-2">Select Date</label>
            <input 
              type="date" 
              min={new Date().toLocaleDateString('en-CA')} 
              value={leaveDate}
              onChange={(e) => setLeaveDate(e.target.value)}
              className="w-full bg-slate-50 border border-slate-200 rounded-xl px-4 py-3 text-slate-900 font-bold focus:ring-2 focus:ring-red-500/20 focus:border-red-500 outline-none mb-4"
            />
            
            {leaveError && (
              <div className="text-xs text-red-600 bg-red-50 p-3 rounded-lg font-semibold mb-4">
                {leaveError}
              </div>
            )}

            <button 
              onClick={handleApplyLeave}
              disabled={leaveLoading}
              className="w-full bg-red-600 hover:bg-red-700 active:scale-[0.98] transition-all text-white font-bold py-4 rounded-xl flex items-center justify-center gap-2"
            >
              {leaveLoading ? <Loader2 className="w-5 h-5 animate-spin" /> : "Confirm Leave"}
            </button>
          </div>
        </div>
      )}

    </div>
  );
}

// Shared modal launcher reused across pages
export function PayModals({ pay, setPay, data, refresh, lockRent = false, selectedDay = null, defaultDate = null }) {
  const { rental, account, deposit, driver } = data || {};
  const isSalary = driver?.payment_type === "salary";
  const isCommission = driver?.payment_type === "commission";
  const freeRent = data?.free_rent;
  const isTodayFree = !selectedDay && !isSalary && !isCommission && !!(account?.is_free_today || freeRent?.is_free_today);
  const unpaidDates = account?.unpaid_dates || [];
  const rentByDate = account?.rent_by_date || {};
  const [pickedDate, setPickedDate] = useState("");

  useEffect(() => {
    if (pay === "daily" || pay === "rent") {
      if (selectedDay?.date) {
        setPickedDate(selectedDay.date);
      } else if (defaultDate) {
        setPickedDate(defaultDate);
      } else {
        const def =
          account?.today_date && unpaidDates.includes(account.today_date)
            ? account.today_date
            : unpaidDates[0] || account?.today_date || "";
        setPickedDate(def);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pay, selectedDay?.date, defaultDate, account?.today_date]);

  const effectiveDate = selectedDay ? selectedDay.date : (pickedDate || account?.today_date || todayIso());
  const isEffectiveFree = !selectedDay && !isSalary && !isCommission && effectiveDate === account?.today_date && isTodayFree;

  const fmtSelected = (() => {
    try {
      const [y, m, d] = effectiveDate.split("-").map(Number);
      return new Date(y, m - 1, d).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
    } catch (e) {
      return effectiveDate;
    }
  })();

  const fmtSelectedLong = (() => {
    try {
      const [y, m, d] = effectiveDate.split("-").map(Number);
      return new Date(y, m - 1, d).toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "short", year: "numeric" });
    } catch (e) {
      return effectiveDate;
    }
  })();

  const common = {
    driverName: driver?.name,
    driverPhone: driver?.phone,
    vehicleLabel: rental?.vehicle_reg || driver?.vehicle_no || "",
    onClose: () => setPay(null),
    onDone: () => refresh(),
  };

  const dailyTitle = selectedDay
    ? (isCommission ? `Pay Commission (${fmtSelected})` : isSalary ? `Pay Collection (${fmtSelected})` : `Pay Rent (${fmtSelected})`)
    : isSalary
    ? `Pay Collection (${fmtSelected})`
    : isCommission
    ? `Pay Commission (${fmtSelected})`
    : isEffectiveFree
    ? "No Rent Required Today"
    : `Pay Rent (${fmtSelected})`;

  const dailyAmount = isSalary || isCommission
    ? 0
    : selectedDay
    ? (selectedDay.daily_rate || driver?.daily_rent || 0)
    : isEffectiveFree
    ? 0
    : Number(rentByDate[effectiveDate] ?? driver?.daily_rent ?? 0);

  const dailyLines = isCommission ? [
    { label: "Date", value: fmtSelectedLong },
    { label: "Plan", value: `Commission (${driver?.commission_pct || 50}/${100 - (driver?.commission_pct || 50)} Split)` },
  ] : isSalary ? [
    { label: "Date", value: fmtSelectedLong },
    { label: "Plan", value: "Salary Basis" },
  ] : [
    {
      label: isEffectiveFree ? `${fmtSelectedLong} - No Rent Day` : `Rent for ${fmtSelectedLong}`,
      value: isEffectiveFree ? "₹0 (Waived)" : inr(dailyAmount),
      strong: true,
    },
  ];

  return (
    <>
      <PayModal
        open={pay === "daily" || pay === "rent"}
        kind={isSalary ? "salary" : isCommission ? "commission" : "daily"}
        title={dailyTitle}
        amount={dailyAmount}
        commissionPct={driver?.commission_pct || 50}
        extraParams={effectiveDate ? { payment_date: effectiveDate } : (selectedDay ? { payment_date: selectedDay.date } : {})}
        allowZero={isSalary || isCommission || isEffectiveFree}
        dismissible={true}
        lines={dailyLines}
        {...common}
      >
        {!selectedDay && !isSalary && !isCommission && unpaidDates.length > 0 && (
          <div className="mt-3 space-y-2" data-testid="pay-date-picker">
            <div className="text-xs font-bold text-slate-600 uppercase tracking-wide">
              Select Date to Pay (from 1 Dec)
            </div>
            <div className="flex flex-wrap gap-2">
              {unpaidDates.map((d) => {
                const active = effectiveDate === d;
                const amt = Number(rentByDate[d] ?? driver?.daily_rent ?? 0);
                const label = (() => {
                  try {
                    const [yy, mm, dd] = d.split("-").map(Number);
                    return new Date(yy, mm - 1, dd).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
                  } catch {
                    return d;
                  }
                })();
                const isToday = d === account?.today_date;
                return (
                  <button
                    key={d}
                    type="button"
                    onClick={() => setPickedDate(d)}
                    data-testid={`pay-date-pill-${d}`}
                    className={`px-3 py-2 rounded-xl text-xs font-bold border transition-all flex items-center gap-1.5 ${
                      active
                        ? "bg-red-600 text-white border-red-600 shadow-sm"
                        : "bg-white text-slate-700 border-slate-200 hover:border-red-300"
                    }`}
                  >
                    <span>{label}{isToday ? " · Today" : ""}</span>
                    <span className={active ? "text-red-100" : "text-slate-500"}>({inr(amt)})</span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </PayModal>
      <PayModal open={pay === "extra_km"} kind="extra_km" title="Pay Extra KM Charges" amount={account?.extra_km_due || 0}
        lines={[
          { label: "Extra KM Overage", value: inr(account?.extra_km_due || 0) },
          { label: "Total Payable", value: inr(account?.extra_km_due || 0), strong: true },
        ]} {...common} />
      <PayModal open={pay === "deposit"} kind="deposit"
        title={deposit?.status === "partial" ? "Pay Remaining Security Deposit" : deposit?.partial_enabled ? "Pay Partial Deposit Amount" : "Security Deposit"}
        amount={deposit?.pay_now ?? 0}
        // askNextDate={deposit?.status !== "partial" && !!deposit?.partial_enabled}
        lines={deposit?.status === "partial" ? [
          { label: "Security Amount", value: inr(deposit?.amount ?? 0) },
          { label: "Already Paid", value: inr(deposit?.paid_amount ?? 0) },
          { label: "Pay Remaining Security Amount", value: inr(deposit?.remaining_amount ?? 0), strong: true },
        ] : deposit?.partial_enabled ? [
          { label: "Security Amount", value: inr(deposit?.amount ?? 0) },
          { label: "Remaining (pay later)", value: inr(deposit?.partial_remaining_amount ?? 0) },
          ...(deposit?.partial_next_date ? [{ label: "Next Payment Date", value: deposit.partial_next_date.split("-").reverse().join("-") }] : []),
          { label: "Pay Now", value: inr(deposit?.pay_now ?? 0), strong: true },
        ] : [
          { label: "Refundable Security Deposit", value: inr(deposit?.amount ?? 0) },
          { label: "Total Payable", value: inr(deposit?.amount ?? 0), strong: true },
        ]} {...common} />
      <PayModal open={pay === "outstanding"} kind="outstanding" dismissible={!lockRent} title={(account?.rent_due || 0) > 0 && (account?.extra_km_due || 0) > 0 ? "Daily Rent + Extra KM" : "Outstanding Balance"} amount={account?.outstanding_amount || 0}
        lines={[
          { label: `Daily Rent · ${rental?.package_name}`, value: inr(account?.rent_due || 0) },
          ...((account?.extra_km_due || 0) > 0 ? [
            { label: `Extra KM Charges`, value: inr(account?.extra_km_due || 0) }
          ] : []),
          { label: "Total Payable", value: inr(account?.outstanding_amount || 0), strong: true },
        ]} {...common} />
    </>
  );
}
