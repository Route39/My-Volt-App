import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { Loader2, Smartphone } from "lucide-react";
import { useDriver } from "../../context/DriverAuthContext";

export default function DriverLogin() {
  const { login, authed, loading: contextLoading } = useDriver();
  const nav = useNavigate();
  const [phone, setPhone] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (authed) nav("/driver", { replace: true });
  }, [authed, nav]);

  if (contextLoading || authed) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-white">
        <Loader2 className="w-6 h-6 animate-spin text-red-500" />
      </div>
    );
  }

  const handleLogin = async (e) => {
    e.preventDefault();
    setError("");
    const digits = phone.replace(/\D+/g, "");
    const cleaned = digits.length >= 10 ? digits.slice(-10) : digits;
    if (cleaned.length !== 10) {
      setError("Enter a valid 10-digit registered mobile number");
      return;
    }
    setLoading(true);
    try {
      await login(cleaned);
      nav("/driver");
    } catch (e2) {
      const msg = e2.response?.data?.detail || e2.message || "Login failed";
      setError(typeof msg === "string" ? msg : JSON.stringify(msg));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-gradient-to-b from-red-50 via-white to-white flex flex-col justify-center px-6">
      <div className="max-w-sm w-full mx-auto">
        <div className="flex flex-col items-center mb-8">
          <img src={process.env.PUBLIC_URL + "/logo.png"} alt="Route39 Rental" className="w-16 h-16 object-contain shrink-0" />
          <h1 className="text-2xl font-extrabold text-slate-900 mt-4">MyEVRental</h1>
          <p className="text-slate-500 text-sm mt-1">Your daily EV rental, made simple..</p>
        </div>

        <form onSubmit={handleLogin} className="space-y-4">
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
                required
                data-testid="driver-login-phone"
                type="tel"
                inputMode="numeric"
                placeholder="Enter registered 10-digit mobile"
                className="w-full h-12 pl-10 pr-3.5 rounded-2xl bg-white border border-slate-200 outline-none focus:border-red-500 transition-colors"
              />
            </div>
          </div>

          {error && (
            <div data-testid="driver-login-error" className="text-sm text-red-600 bg-red-50 rounded-xl px-3 py-2">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            data-testid="driver-login-submit"
            className="w-full h-12 rounded-2xl bg-red-500 hover:bg-red-600 text-white font-semibold flex items-center justify-center gap-2 transition-colors disabled:opacity-60"
          >
            {loading && <Loader2 className="w-4 h-4 animate-spin" />} Sign In
          </button>
        </form>
        <p className="text-center text-xs text-slate-400 mt-8">MyEVRental · powered by Route39 EV Rental</p>
      </div>
    </div>
  );
}
