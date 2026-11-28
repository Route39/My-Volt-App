import { useState, useEffect, useRef } from "react";
import { Bike, Wallet, ArrowRight, ShieldCheck, AlertTriangle, Lock, XCircle, Camera, CheckCircle, Loader2, Ticket, Calendar, Clock, Zap, Sparkles, PartyPopper, X } from "lucide-react";
import { useDriver } from "../../context/DriverAuthContext";
import { inr } from "../../lib/format";
import dapi from "../../lib/driverApi";
import PayModal from "./PayModal";
import BlockedScreen from "./BlockedScreen";
import CatchupScreen from "./CatchupScreen";
import { useNavigate } from "react-router-dom";
import { useNativeCamera } from "../../hooks/useNativeCamera";

const STATUS_UI = {
  active: { dot: "bg-red-500", label: "Active", text: "text-red-600" },
  overdue: { dot: "bg-amber-500", label: "Overdue", text: "text-amber-600" },
  blocked: { dot: "bg-red-500", label: "Blocked", text: "text-red-600" },
};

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
  
  // Shift Permission Popup state ("Are you ready to use this app today?")
  const [showStartPermission, setShowStartPermission] = useState(false);
  const permissionDismissedRef = useRef(false);

  const dismissedRef = useRef({ kind: null, rentDue: null, extraKmDue: null });

  const freeRent = data?.free_rent;
  const isTodayFree = !!(data?.account?.is_free_today || freeRent?.is_free_today);
  const [showFreeRentPopup, setShowFreeRentPopup] = useState(true);

  const [afterNoon, setAfterNoon] = useState(() => istHour() >= 12);
  useEffect(() => {
    const t = setInterval(() => setAfterNoon(istHour() >= 12), 5000);
    return () => clearInterval(t);
  }, []);
  const rentMandatory = (data?.account?.rent_due || 0) > 0 && data?.account?.status !== "blocked";

  useEffect(() => {
    if (!data) return;
    if (data.driver?.active_trip_id) return;
    if (data.deposit?.action_required) return;
    if (data.account?.pending_catchup || data.account?.status === "blocked") return;
    const extraKmDue = data.account?.extra_km_due || 0;
    const rentDue = data.account?.rent_due || 0;
    const isTodayPaid = data.account?.today_paid;

    if (extraKmDue > 0 && !pay) {
      setPay("extra_km");
      return;
    }

    // When the driver enters the app and today's rent is not yet paid (and not a free day):
    // Prompt with "Are you ready to use this app today?" permission popup
    if (!isTodayPaid && rentDue > 0 && !isTodayFree && !pay && !permissionDismissedRef.current) {
      setShowStartPermission(true);
    }
  }, [data, pay]);

  // Wraps setPay so that closing a popup ("X") is remembered as a dismissal of
  // that exact charge, so the effect above won't instantly reopen it.
  const handleSetPay = (value) => {
    if (value === null && pay) {
      dismissedRef.current = {
        kind: pay,
        rentDue: data?.account?.rent_due || 0,
        extraKmDue: data?.account?.extra_km_due || 0,
      };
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
  }, [data?.account?.today_date]);

  // Re-read the account whenever the app comes back to the foreground (covers phone sleep / background tabs)
  useEffect(() => {
    const onVis = () => { if (document.visibilityState === "visible") refresh(); };
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  // Auto-show deposit popup if unpaid
  useEffect(() => {
    if (data?.deposit?.action_required) {
      setPay("deposit");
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
  
  if (!data) return null;
  const { driver, rental, account, deposit } = data;

  if (account?.pending_catchup) return <CatchupScreen />;
  if (account?.status === "blocked") return <BlockedScreen />;
  
  const pkgName = (driver?.package_name || rental?.package_name || "").toLowerCase();
  const limit_km = driver?.package_limit_km || 0;
  const current_month_kms = driver?.current_month_kms || 0;
  const km_percentage = Math.min(100, (current_month_kms / limit_km) * 100);

  const st = STATUS_UI[account?.status || "active"];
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
                      Please pay today's daily rent of {inr(account.rent_due)} to start your trip.
                      <br /><br />
                      <span className="block text-xs font-medium text-slate-400">Note: Daily rental amount must be paid to operate the vehicle for today.</span>
                    </p>
                    <button 
                      onClick={() => { setShowEndModal(false); setPay("daily"); }}
                      className="w-full h-12 bg-red-600 hover:bg-red-700 text-white rounded-2xl font-bold transition-colors"
                    >
                      Pay Daily Rent Now ({inr(account.rent_due)})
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

      {/* Shift Permission Modal ("Are you ready to use this app today?") */}
      {showStartPermission && (
        <div className="fixed inset-0 z-[70] flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm animate-in fade-in duration-200" data-testid="start-permission-modal">
          <div className="bg-white w-full max-w-sm rounded-[2rem] p-6 shadow-2xl relative border border-slate-100 animate-in zoom-in-95 duration-200 text-center">
            
            <button 
              onClick={() => {
                permissionDismissedRef.current = true;
                setShowStartPermission(false);
              }}
              className="absolute top-4 right-4 p-2 bg-slate-100 hover:bg-slate-200 rounded-full transition-colors"
            >
              <XCircle className="w-5 h-5 text-slate-400" />
            </button>

            {/* Auto Rickshaw Vehicle Preview */}
            <div className="relative mx-auto w-36 h-28 flex items-center justify-center mb-1">
              <img 
                src={process.env.PUBLIC_URL + "/vehicle-auto.png"} 
                alt="Route39 Electric Auto" 
                className="w-full h-full object-contain drop-shadow-md"
                onError={(e) => { e.currentTarget.style.display = 'none'; }}
              />
            </div>

            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-red-50 text-red-700 rounded-full text-xs font-bold mb-2">
              <Ticket className="w-3.5 h-3.5" />
              <span>{rental?.vehicle_reg || driver?.vehicle_no || "Route39 Electric Auto"}</span>
            </div>

            <h2 className="text-xl font-extrabold text-slate-900 mb-1.5">
              {isTodayFree ? "🎉 Special Free Rent Day!" : "Are you ready to use this app today?"}
            </h2>

            <p className="text-slate-500 text-xs leading-relaxed mb-4">
              {isTodayFree
                ? (freeRent?.reason || "Today is an official App Launch Free Rent day! You can drive without paying daily rent.")
                : (driver?.payment_type === "salary")
                ? "You are working on Salary Basis. No vehicle rent is charged. Ready to start driving today?"
                : (driver?.payment_type === "commission")
                ? `You are working on Commission Basis (${driver?.commission_pct || 50}%). Ready to start your shift today?`
                : `Pay today's daily rent (${inr(data?.account?.rent_due || driver?.daily_rent || 0)}) to activate your vehicle and start taking trips today.`}
            </p>

            <div className="bg-slate-50 rounded-2xl p-3.5 mb-5 border border-slate-100 flex items-center justify-between text-left">
              <div>
                <div className="text-[11px] text-slate-400 font-semibold uppercase tracking-wider">
                  {driver?.payment_type === "salary" ? "Salary Employment" : driver?.payment_type === "commission" ? "Commission Scheme" : "Today's Daily Rent"}
                </div>
                <div className="text-xs text-slate-600 font-medium">
                  {driver?.payment_type === "salary" ? "Fixed Monthly Salary Driver" : driver?.payment_type === "commission" ? `Commission (${driver?.commission_pct || 50}%)` : (driver?.package_name || "Daily Rental Plan")}
                </div>
              </div>
              <div className="text-right">
                <div className={`text-xl font-black ${isTodayFree || driver?.payment_type === "salary" ? "text-emerald-600" : "text-red-600"}`}>
                  {isTodayFree ? "₹0 (Waived)" : driver?.payment_type === "salary" ? "₹0 Rent (Salary)" : inr(data?.account?.rent_due || driver?.daily_rent || 0)}
                </div>
                <div className="text-[10px] text-emerald-600 font-semibold">
                  {isTodayFree ? "Free Day" : driver?.payment_type === "salary" ? "Salary Plan" : "Today only"}
                </div>
              </div>
            </div>

            <button 
              data-testid="allow-pay-btn"
              data-test-allow="true"
              onClick={() => {
                permissionDismissedRef.current = true;
                setShowStartPermission(false);
                if (!isTodayFree && driver?.payment_type === "rent") {
                  setPay("daily");
                }
              }}
              className="w-full h-13 py-3.5 bg-gradient-to-r from-red-600 to-red-700 hover:from-red-700 hover:to-red-800 text-white rounded-2xl font-bold shadow-lg shadow-red-500/25 transition-all flex items-center justify-center gap-2 text-sm"
            >
              <span>
                {isTodayFree
                  ? "Allow & Start Shift (₹0 Free Rent)"
                  : driver?.payment_type === "salary"
                  ? "Allow & Start Shift (Salary Basis)"
                  : driver?.payment_type === "commission"
                  ? "Allow & Start Shift (Commission Basis)"
                  : `Allow & Pay Today's Rent (${inr(data?.account?.rent_due || driver?.daily_rent || 0)})`}
              </span>
              <ArrowRight className="w-4 h-4" />
            </button>

            <button
              onClick={() => {
                permissionDismissedRef.current = true;
                setShowStartPermission(false);
              }}
              className="mt-3 text-xs text-slate-400 hover:text-slate-600 font-semibold transition-colors"
            >
              Not driving right now
            </button>
          </div>
        </div>
      )}

      {/* Center Phone Screen Free Rent / Announcement Popup */}
      {isTodayFree && showFreeRentPopup && (
        <div 
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-md animate-in fade-in duration-200" 
          data-testid="free-rent-popup"
        >
          <div className="relative w-full max-w-sm bg-white rounded-3xl overflow-hidden shadow-2xl border border-white/20 transform transition-all max-h-[90vh] flex flex-col">
            {/* Close Button */}
            <button
              onClick={() => setShowFreeRentPopup(false)}
              className="absolute top-3 right-3 z-20 w-8 h-8 rounded-full bg-black/60 hover:bg-black/80 text-white flex items-center justify-center backdrop-blur-sm transition-colors shadow-lg"
              data-testid="free-rent-popup-close"
              aria-label="Close"
            >
              <X className="w-5 h-5" />
            </button>

            {/* Poster / Announcement Image (Centered on screen) */}
            {freeRent?.image_url && (
              <div className="w-full bg-slate-950 flex items-center justify-center overflow-hidden max-h-80" data-testid="free-rent-popup-image-container">
                <img
                  src={freeRent.image_url}
                  alt="Special Announcement Flyer"
                  className="w-full h-auto max-h-80 object-contain mx-auto"
                  data-testid="free-rent-popup-img"
                  onError={(e) => { e.currentTarget.style.display = 'none'; }}
                />
              </div>
            )}

            {/* Content Body */}
            <div className="p-5 text-center flex-1 flex flex-col justify-between">
              <div>
                <div className="inline-flex items-center gap-1 px-3 py-1 bg-amber-100 text-amber-900 rounded-full text-xs font-black uppercase tracking-wider mb-2">
                  <Sparkles className="w-3.5 h-3.5 text-amber-600" /> Free Rent Day (₹0)
                </div>
                
                {freeRent?.reason ? (
                  <p className="text-sm font-semibold text-slate-800 leading-relaxed mb-3">
                    {freeRent.reason}
                  </p>
                ) : (
                  <h3 className="text-lg font-black text-slate-900 mb-2">
                    Today is a Free Rent Day!
                  </h3>
                )}
                
                <p className="text-xs text-slate-500 font-medium">
                  Enjoy driving with ₹0 daily rent today. Regular daily rent starts tomorrow at 12:00 AM midnight.
                </p>
              </div>

              <div className="mt-5 space-y-2">
                <button
                  onClick={() => setShowFreeRentPopup(false)}
                  data-testid="free-rent-popup-action"
                  className="w-full py-3 px-4 rounded-2xl bg-gradient-to-r from-red-600 to-red-700 hover:from-red-700 hover:to-red-800 text-white font-extrabold text-sm shadow-lg shadow-red-500/30 transition-all flex items-center justify-center gap-2"
                >
                  <Sparkles className="w-4 h-4 text-yellow-300" /> Start Driving · Free Rent (₹0)
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Free Rent / Launch Announcement Banner */}
      {isTodayFree && (
        <div className="rounded-[1.5rem] bg-gradient-to-br from-amber-500 via-orange-500 to-red-600 text-white p-5 shadow-xl relative overflow-hidden" data-testid="free-rent-banner">
          {freeRent?.image_url && (
            <div 
              onClick={() => setShowFreeRentPopup(true)}
              className="w-full h-44 rounded-2xl overflow-hidden mb-3.5 bg-black/25 border border-white/20 shadow-inner cursor-pointer group relative"
            >
              <img 
                src={freeRent.image_url} 
                alt="Announcement Banner" 
                className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
                onError={(e) => { e.currentTarget.style.display = 'none'; }}
              />
              <div className="absolute inset-0 bg-black/30 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center text-xs font-bold text-white">
                Tap to view full flyer
              </div>
            </div>
          )}
          <div className="flex items-center justify-between gap-2 mb-2 flex-wrap">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="px-2.5 py-0.5 rounded-full bg-white/25 text-white text-[11px] font-extrabold uppercase tracking-wider backdrop-blur-sm shadow-sm flex items-center gap-1">
                <PartyPopper className="w-3.5 h-3.5" /> Special Launch Day
              </span>
              <span className="px-2.5 py-0.5 rounded-full bg-emerald-400 text-emerald-950 text-[11px] font-black uppercase tracking-wider shadow-sm">
                Rent Waived (₹0)
              </span>
            </div>
            {freeRent?.image_url && (
              <button
                onClick={() => setShowFreeRentPopup(true)}
                className="text-[11px] bg-white/20 hover:bg-white/30 px-2.5 py-1 rounded-full font-bold transition-colors"
                data-testid="reopen-flyer-btn"
              >
                View Poster
              </button>
            )}
          </div>
          <h2 className="text-xl font-black tracking-tight">Today is a Free Rent Day!</h2>
          <p className="text-xs text-white/95 mt-1 font-medium leading-relaxed">
            {freeRent?.reason || "App Official Launch Celebration - No rent is charged for today!"}
          </p>
          <div className="mt-3.5 flex items-center justify-between text-[11px] text-white/90 bg-black/20 backdrop-blur-md px-3.5 py-2 rounded-xl">
            <span className="font-semibold">Today's Rent: ₹0</span>
            <span className="opacity-80">Regular rent starts tomorrow at 12:00 AM midnight</span>
          </div>
        </div>
      )}

      {/* Rejected Payment Alert Banner (Re-prompt driver to re-upload) */}
      {data?.rejected_payments?.length > 0 && (
        <div className="rounded-2xl bg-red-50 border-2 border-red-500 p-4 shadow-md text-red-900" data-testid="rejected-payment-alert">
          <div className="flex items-start gap-3">
            <div className="p-2 bg-red-100 text-red-600 rounded-xl shrink-0 mt-0.5">
              <AlertTriangle className="w-5 h-5" />
            </div>
            <div className="flex-1">
              <div className="flex items-center justify-between flex-wrap gap-1">
                <span className="font-extrabold text-sm text-red-700 uppercase tracking-wide">Payment Rejected by Accounts</span>
                <span className="text-xs font-bold text-red-600 bg-red-100 px-2 py-0.5 rounded-full">{data.rejected_payments[0].payment_date}</span>
              </div>
              <p className="text-xs text-red-800 mt-1 font-medium">
                Reason: <span className="font-bold">{data.rejected_payments[0].reason || "Receipt unreadable or invalid"}</span>
              </p>
              <p className="text-[11px] text-slate-500 mt-1">
                Your payment screenshot for this date was rejected. Please upload a clear original payment receipt screenshot to clear your rent.
              </p>
              <button
                onClick={() => setPay("daily")}
                data-testid="reupload-screenshot-btn"
                className="mt-3 w-full py-2.5 px-4 bg-red-600 hover:bg-red-700 text-white rounded-xl text-xs font-bold shadow transition-colors flex items-center justify-center gap-2"
              >
                <Camera className="w-4 h-4" /> Re-upload Payment Screenshot ({inr(data.rejected_payments[0].amount || data.account?.rent_due || 750)})
              </button>
            </div>
          </div>
        </div>
      )}

      <div>
        <p className="text-slate-500 text-sm">{greeting()},</p>
        <h1 className="text-2xl font-extrabold text-slate-900">{driver.name} 👋</h1>
      </div>

      {/* Hero Card */}
      <div className="rounded-[1.5rem] bg-gradient-to-br from-red-700 to-red-950 text-white p-6 shadow-xl relative overflow-hidden" data-testid="rental-card">
        <div className="absolute right-2 -bottom-2 w-36 h-32 pointer-events-none opacity-90 drop-shadow-xl flex items-center justify-center">
          <img 
            src={process.env.PUBLIC_URL + "/vehicle-auto.png"} 
            alt="Route39 Electric Auto" 
            className="w-full h-full object-contain"
            onError={(e) => { e.currentTarget.style.display = 'none'; }}
          />
        </div>

        <div className="flex items-center gap-2 mb-2 relative z-10">
          <Ticket className="w-5 h-5 text-red-200" />
          <span className="text-sm font-medium text-red-100 tracking-wide">
            {rental?.vehicle_reg || "NO VEHICLE ASSIGNED"} 
            {driver?.vehicle_plate && driver.vehicle_plate !== rental?.vehicle_reg ? ` • ${driver.vehicle_plate}` : ""}
          </span>
        </div>
        
        <h2 className="text-4xl font-extrabold tracking-tight mb-1 relative z-10">
          {driver?.payment_type === "salary" ? "Salary Basis" : driver?.payment_type === "commission" ? "Commission Basis" : (driver?.package_name || rental?.package_name || "Daily Rent")}
        </h2>
        <p className="text-xs text-red-300 font-bold tracking-widest uppercase mb-3 relative z-10">
          {driver?.name || "UNKNOWN"} - {driver?.city || "Bangalore"}
        </p>

        {/* Today's Rent / Scheme Status Pill */}
        <div className="relative z-10 mb-5">
          {driver?.payment_type === "salary" ? (
            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/30 border border-emerald-300/60 text-emerald-100 rounded-full text-xs font-bold shadow-sm" data-testid="salary-status-pill">
              <CheckCircle className="w-3.5 h-3.5 text-emerald-300" />
              <span>Salary Basis Driver (Fixed Salary Plan · ₹0 Vehicle Rent)</span>
            </div>
          ) : driver?.payment_type === "commission" ? (
            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-blue-500/30 border border-blue-300/60 text-blue-100 rounded-full text-xs font-bold shadow-sm" data-testid="commission-status-pill">
              <Clock className="w-3.5 h-3.5 text-blue-300" />
              <span>Commission Plan ({driver?.commission_pct || 50}% Collection)</span>
            </div>
          ) : isTodayFree ? (
            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/30 border border-emerald-300/60 text-emerald-100 rounded-full text-xs font-bold shadow-sm" data-testid="free-rent-status-pill">
              <Sparkles className="w-3.5 h-3.5 text-yellow-300" />
              <span>Today: No Rent Required (Free Day · ₹0)</span>
            </div>
          ) : account?.today_paid ? (
            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-emerald-500/25 border border-emerald-400/50 text-emerald-200 rounded-full text-xs font-bold shadow-sm">
              <CheckCircle className="w-3.5 h-3.5 text-emerald-300" />
              <span>Today's Rent Paid ({inr(driver?.daily_rent ?? 0)})</span>
            </div>
          ) : (
            <div className="inline-flex items-center gap-1.5 px-3 py-1 bg-amber-500/25 border border-amber-400/50 text-amber-200 rounded-full text-xs font-bold shadow-sm">
              <Clock className="w-3.5 h-3.5 text-amber-300" />
              <span>Today's Rent: {inr(account?.rent_due ?? driver?.daily_rent ?? 0)} (Due)</span>
            </div>
          )}
        </div>

        <div className="grid grid-cols-2 gap-y-4 gap-x-8 text-sm">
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
                ? `${driver?.commission_pct || 50}% Collection`
                : driver?.payment_type === "salary"
                ? (driver?.salary ? inr(driver.salary) + "/mo" : "Fixed Monthly Salary")
                : inr(driver?.daily_rent ?? rental?.daily_rate ?? 0)}
            </div>
          </div>

          {(driver?.payment_type === "salary" || driver?.payment_type === "commission") && (
            <div className="col-span-2 pt-3 border-t border-red-600/30">
              <button
                onClick={() => setPay("daily")}
                data-testid="submit-collection-btn"
                className="w-full py-2.5 px-4 rounded-xl bg-white text-red-700 hover:bg-red-50 font-bold text-xs flex items-center justify-center gap-2 shadow transition-all"
              >
                <span>{driver?.payment_type === "salary" ? "Submit Daily Collection / Fare" : "Submit Commission / Collection"}</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
          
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
      
      {/* Stat grid */}
      <div className="grid grid-cols-2 gap-3 mt-5">
        <div className="rounded-3xl bg-white border border-slate-100 p-4 shadow-sm" data-testid="home-outstanding">
          <div className="flex items-center gap-1.5 text-slate-500 text-xs"><AlertTriangle className="w-3.5 h-3.5" /> Outstanding</div>
          <div className={`text-xl font-extrabold mt-1 ${account?.outstanding_amount ? "text-amber-600" : "text-slate-900"}`}>{inr((account?.extra_km_due || 0) > 0 ? account.extra_km_due : (account?.outstanding_amount || 0))}</div>
          {account?.overdue_days > 0 && <div className="text-[11px] text-amber-600 mt-0.5">{account.overdue_days} day{account.overdue_days > 1 ? "s" : ""} unpaid</div>}
        </div>
        {!depositPaid && deposit?.amount > 0 && (
          <div className="rounded-3xl bg-white border border-slate-100 p-4 shadow-sm" data-testid="home-deposit">
            <div className="flex items-center gap-1.5 text-slate-500 text-xs"><Wallet className="w-3.5 h-3.5" /> Security Deposit</div>
            <div className="text-xl font-extrabold mt-1 text-slate-900">{inr(deposit.pay_now)}</div>
            <div className="text-[11px] mt-0.5 text-amber-600">{deposit.status === "partial" ? "Remaining amount due" : deposit.partial_enabled ? "Partial payment pending" : "Pending"}</div>
          </div>
        )}
      </div>
      
      {/* Account status */}
      <div className="rounded-3xl bg-white border border-slate-100 p-5 shadow-sm flex items-center justify-between mt-5" data-testid="home-status">
        <span className="text-slate-500 text-sm">Rental Account Status</span>
        <span className={`inline-flex items-center gap-2 font-bold uppercase text-sm ${st.text}`}>
          <span className={`w-2.5 h-2.5 rounded-full ${st.dot}`} /> {st.label}
        </span>
      </div>

      {/* Deposit CTA */}
      {(!depositPaid && deposit?.amount > 0) && (
        <button onClick={() => setPay("deposit")} data-testid="home-pay-deposit-btn"
          className="w-full h-12 rounded-2xl bg-red-600 text-white font-semibold hover:bg-red-700 transition-colors mt-5">
          Pay Security Deposit. {inr(deposit.pay_now)}
        </button>
      )}

      {/* Spacer to prevent content from hiding behind sticky bar */}
      <div className="h-24"></div>

      {/* Sticky Bottom Payment Bar - shown ONLY when there is rent or extra-km due */}
      {isFullyAssigned && ((account?.extra_km_due || 0) > 0 || (account?.rent_due || 0) > 0) && (
        <div className="fixed bottom-16 left-1/2 -translate-x-1/2 bg-white border-t border-slate-200 shadow-[0_-4px_12px_rgba(0,0,0,0.05)] p-4 flex items-center justify-between z-40 max-w-md w-full">
          <div>
            {/* Charges are paid one at a time: Extra KM first, then Rent.
                So show ONLY the charge that "Proceed to Payment" will actually pay. */}
            {(account?.extra_km_due || 0) > 0 ? (
              <>
                <div className="text-2xl font-bold text-red-500 leading-none mb-1">
                  {inr(account.extra_km_due)}
                </div>
                <div className="text-xs text-red-500 font-semibold">Extra KM charges</div>
              </>
            ) : (
              <>
                <div className="text-2xl font-bold text-red-600 leading-none mb-1">
                  {inr(account?.rent_due || 0)}
                </div>
                <div className="text-xs text-slate-700 font-medium">
                  Today's Daily Rent
                </div>
              </>
            )}
          </div>
          <button 
            onClick={() => {
              if ((account?.extra_km_due || 0) > 0) {
                setPay("extra_km");
              } else {
                setShowStartPermission(true);
              }
            }}
            className="bg-red-600 hover:bg-red-700 text-white px-6 h-12 rounded-xl font-semibold transition-colors"
          >
            {(account?.extra_km_due || 0) > 0 ? "Pay Extra KM" : "Allow & Pay Rent"}
          </button>
        </div>
      )}

      <PayModals pay={pay} setPay={handleSetPay} data={data} refresh={refresh} lockRent={rentMandatory} />
      {/* Leave Modal */}
      {showLeaveModal && (
        <div className="fixed inset-0 z-[100] flex flex-col justify-end">
          <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm" onClick={() => setShowLeaveModal(false)} />
          <div className="relative bg-white rounded-t-3xl p-6 shadow-2xl animate-in slide-in-from-bottom flex flex-col max-h-[90vh]">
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
export function PayModals({ pay, setPay, data, refresh, lockRent = false, selectedDay = null }) {
  const { rental, account, deposit, driver } = data || {};
  const isSalary = driver?.payment_type === "salary";
  const isCommission = driver?.payment_type === "commission";
  const freeRent = data?.free_rent;
  const isTodayFree = !selectedDay && !isSalary && !isCommission && !!(account?.is_free_today || freeRent?.is_free_today);
  const todayDateStr = selectedDay ? selectedDay.date : (account?.today_date || new Date().toISOString().split("T")[0]);
  const fmtToday = (() => {
    try {
      const [y, m, d] = todayDateStr.split("-").map(Number);
      return new Date(y, m - 1, d).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
    } catch (e) {
      return todayDateStr;
    }
  })();
  const common = { driverName: driver?.name, driverPhone: driver?.phone, onClose: () => setPay(null), onDone: () => refresh() };

  const dailyTitle = selectedDay
    ? `Pay Rent (${fmtToday})`
    : isSalary
    ? "Submit Daily Trip Collection"
    : isCommission
    ? `Submit Commission / Collection (${driver?.commission_pct || 50}%)`
    : isTodayFree
    ? "No Rent Required Today"
    : "Pay Today's Daily Rent";

  const dailyAmount = selectedDay
    ? (selectedDay.daily_rate || driver?.daily_rent || 0)
    : isSalary || isCommission
    ? 0
    : isTodayFree
    ? 0
    : (account?.rent_due ?? driver?.daily_rent ?? 0);

  const dailyLines = selectedDay ? [
    { label: `Rent for ${fmtToday}`, value: inr(dailyAmount), strong: true }
  ] : isSalary ? [
    { label: `Today (${fmtToday}) - Daily Collection`, value: "Enter collection paid", strong: true }
  ] : isCommission ? [
    { label: `Today (${fmtToday}) - Commission (${driver?.commission_pct || 50}%)`, value: "Enter amount paid", strong: true }
  ] : [
    { label: isTodayFree ? `Today (${fmtToday}) - Free Rent Day` : `Today's Daily Rent (${fmtToday})`, value: isTodayFree ? "₹0 (Waived)" : inr(dailyAmount), strong: true }
  ];

  return (
    <>
      <PayModal
        open={pay === "daily" || pay === "rent"}
        kind={isSalary ? "salary" : isCommission ? "commission" : "daily"}
        title={dailyTitle}
        amount={dailyAmount}
        extraParams={selectedDay ? { payment_date: selectedDay.date } : {}}
        allowZero={isSalary || isCommission || isTodayFree}
        dismissible={true}
        lines={dailyLines}
        {...common}
      />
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
