import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { Loader2, Smartphone, ShieldCheck } from "lucide-react";
import { useDriver } from "../../context/DriverAuthContext";

export default function DriverLogin() {
  const { login, requestOtp, authed, loading: contextLoading } = useDriver();
  const nav = useNavigate();
  const [step, setStep] = useState(1);
  const [phone, setPhone] = useState("");
  const [otp, setOtp] = useState("");
  const [cooldown, setCooldown] = useState(0);
  const [info, setInfo] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (authed) nav("/driver", { replace: true });
  }, [authed, nav]);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => Math.max(0, c - 1)), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  if (contextLoading || authed) {
    return (
      <div className="min-h-screen w-full flex items-center justify-center bg-slate-100">
        <Loader2 className="w-6 h-6 animate-spin text-red-500" />
      </div>
    );
  }

  const cleanPhone = (raw) => {
    const digits = raw.replace(/\D+/g, "");
    return digits.length >= 10 ? digits.slice(-10) : digits;
  };

  const sendOtp = async (cleaned) => {
    const res = await requestOtp(cleaned);
    setCooldown(Number(res?.resend_after) || 30);
    setInfo(`OTP sent to +91 ${cleaned}`);
  };

  const handleRequestOtp = async (e) => {
    e.preventDefault();
    setError("");
    setInfo("");
    const cleaned = cleanPhone(phone);
    if (cleaned.length !== 10) {
      setError("Enter a valid 10-digit registered mobile number");
      return;
    }
    setLoading(true);
    try {
      await sendOtp(cleaned);
      setStep(2);
    } catch (e2) {
      const msg = e2.response?.data?.detail || e2.message || "Failed to send OTP";
      setError(typeof msg === "string" ? msg : JSON.stringify(msg));
    } finally {
      setLoading(false);
    }
  };

  const handleResendOtp = async () => {
    if (cooldown > 0 || loading) return;
    setError("");
    const cleaned = cleanPhone(phone);
    if (cleaned.length !== 10) return;
    setLoading(true);
    try {
      await sendOtp(cleaned);
    } catch (e2) {
      const msg = e2.response?.data?.detail || e2.message || "Failed to resend OTP";
      setError(typeof msg === "string" ? msg : JSON.stringify(msg));
    } finally {
      setLoading(false);
    }
  };

  const handleLogin = async (e) => {
    e.preventDefault();
    setError("");
    const cleaned = cleanPhone(phone);
    const otpDigits = otp.replace(/\D+/g, "");
    if (otpDigits.length !== 6) {
      setError("Enter the 6-digit OTP sent to your mobile");
      return;
    }
    setLoading(true);
    try {
      await login(cleaned, otpDigits);
      nav("/driver");
    } catch (e2) {
      const msg = e2.response?.data?.detail || e2.message || "Login failed";
      setError(typeof msg === "string" ? msg : JSON.stringify(msg));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen w-full bg-slate-100 sm:flex sm:items-center sm:justify-center sm:p-4">
      <div className="min-h-screen sm:min-h-0 max-w-md w-full mx-auto bg-gradient-to-b from-red-50 via-white to-white sm:rounded-3xl sm:shadow-xl sm:border sm:border-slate-200/80 flex flex-col justify-center px-6 py-10">
        <div className="max-w-sm w-full mx-auto">
        <div className="flex flex-col items-center mb-8">
          <img src={process.env.PUBLIC_URL + "/logo.png"} alt="Route39 Rental" className="w-16 h-16 object-contain shrink-0" />
          <h1 className="text-2xl font-extrabold text-slate-900 mt-4">MyEVRental</h1>
          <p className="text-slate-500 text-sm mt-1">Your daily EV rental, made simple..</p>
        </div>

        <form onSubmit={step === 1 ? handleRequestOtp : handleLogin} className="space-y-4">
          <div>
            <label htmlFor="driver-phone-input" className="text-xs font-semibold text-slate-500 uppercase tracking-wide">Mobile Number</label>
            <div className="mt-1.5 relative">
              <Smartphone className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                id="driver-phone-input"
                name="phone"
                autoComplete="tel"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                disabled={step === 2}
                required
                data-testid="driver-login-phone"
                type="tel"
                inputMode="numeric"
                placeholder="Enter registered 10-digit mobile"
                className="w-full h-12 pl-10 pr-3.5 rounded-2xl bg-white border border-slate-200 outline-none focus:border-red-500 transition-colors disabled:bg-slate-50 disabled:text-slate-500"
              />
            </div>
          </div>

          {step === 2 && (
            <div>
              <div className="flex items-center justify-between">
                <label htmlFor="driver-otp-input" className="text-xs font-semibold text-slate-500 uppercase tracking-wide">OTP Code</label>
                <button
                  type="button"
                  onClick={handleResendOtp}
                  disabled={cooldown > 0 || loading}
                  data-testid="driver-resend-otp"
                  className="text-xs font-semibold text-red-600 hover:text-red-700 disabled:text-slate-400 transition-colors"
                >
                  {cooldown > 0 ? `Resend OTP in ${cooldown}s` : "Resend OTP"}
                </button>
              </div>
              <div className="mt-1.5 relative">
                <ShieldCheck className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  id="driver-otp-input"
                  name="otp"
                  autoComplete="one-time-code"
                  value={otp}
                  onChange={(e) => setOtp(e.target.value.replace(/\D+/g, "").slice(0, 6))}
                  type="tel"
                  inputMode="numeric"
                  maxLength={6}
                  autoFocus
                  required
                  data-testid="driver-login-otp"
                  placeholder="6-digit OTP"
                  className="w-full h-12 pl-10 pr-3.5 text-center tracking-[0.45em] text-lg font-semibold rounded-2xl bg-white border border-slate-200 outline-none focus:border-red-500 transition-colors"
                />
              </div>
              {info && (
                <p data-testid="driver-otp-info" className="text-xs text-emerald-700 bg-emerald-50 rounded-xl px-3 py-1.5 mt-2">
                  {info}
                </p>
              )}
            </div>
          )}

          {error && (
            <div data-testid="driver-login-error" className="text-sm font-medium text-red-700 bg-red-50 border border-red-200 rounded-xl px-3.5 py-2.5">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            data-testid="driver-login-submit"
            className="w-full h-12 rounded-2xl bg-red-500 hover:bg-red-600 text-white font-semibold flex items-center justify-center gap-2 transition-colors disabled:opacity-60"
          >
            {loading && <Loader2 className="w-4 h-4 animate-spin" />} {step === 1 ? "Get OTP" : "Verify & Sign In"}
          </button>

          {step === 2 && (
            <button
              type="button"
              onClick={() => {
                setStep(1);
                setOtp("");
                setInfo("");
                setError("");
                setCooldown(0);
              }}
              disabled={loading}
              data-testid="driver-change-phone"
              className="w-full text-center text-sm font-medium text-slate-500 hover:text-slate-800 transition-colors"
            >
              Change Mobile Number
            </button>
          )}
        </form>
        <p className="text-center text-xs text-slate-400 mt-8">MyEVRental · powered by Route39 EV Rental</p>
        </div>
      </div>
    </div>
  );
}
