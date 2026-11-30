import { useEffect, useState } from "react";
import { toast } from "sonner";
import { KeyRound, Loader2, LogOut, Gift, ImagePlus, Trash2, Clock, Rocket } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { PageHeader } from "@/components/kit";
import { useUser } from "@/context/UserContext";
import { api, errMsg, API } from "@/lib/api";
import { ROLE_LABEL } from "@/lib/format";

const RentRules = () => {
  const [s, setS] = useState(null);
  useEffect(() => {
    api.get("/settings").then((r) => setS(r.data));
  }, []);
  const save = async (next) => {
    setS(next);
    try {
      await api.put("/settings", { allow_future_dates: next.allow_future_dates, allow_multiple_per_date: next.allow_multiple_per_date, delayed_days: Number(next.delayed_days) || 0 });
      toast.success("Rent rules saved");
    } catch (e) {
      toast.error(errMsg(e));
    }
  };
  if (!s) return null;
  const Row = ({ title, hint, children }) => (
    <div className="flex items-center justify-between gap-3 border-b py-3 last:border-0 sm:gap-4 [&>*:last-child]:shrink-0">
      <div><div className="text-[13px] font-semibold">{title}</div><div className="text-xs text-[#64748B]">{hint}</div></div>{children}
    </div>
  );
  return (
    <section className="r-card px-3 py-2 sm:px-4" data-testid="rent-rules">
      <div className="r-label pt-2">Rent rules</div>
      <Row title="Allow future dates" hint="Staff can record advance rent for upcoming dates"><Switch checked={s.allow_future_dates} onCheckedChange={(v) => save({ ...s, allow_future_dates: v })} data-testid="rule-future-dates" /></Row>
      <Row title="Allow multiple payments per date" hint="Without this, extra payments must be marked as split"><Switch checked={s.allow_multiple_per_date} onCheckedChange={(v) => save({ ...s, allow_multiple_per_date: v })} data-testid="rule-multiple-per-date" /></Row>
      <Row title="Delayed entry threshold" hint="Entries submitted later than this count as delayed in staff reports">
        <div className="flex items-center gap-2 text-[13px]"><Input type="number" min="0" max="30" value={s.delayed_days} onChange={(e) => setS({ ...s, delayed_days: e.target.value })} onBlur={() => save(s)} className="h-8 w-16" data-testid="rule-delayed-days" />days</div>
      </Row>
    </section>
  );
};

const AppLaunchConfigCard = () => {
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.get("/settings").then((r) => setS(r.data));
  }, []);

  if (!s) return null;
  const launchDate = s.app_launch_date || "2026-12-01";
  const todayIst = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const isLive = todayIst >= launchDate;

  const saveLaunchDate = async (val) => {
    const nextDate = val || "2026-12-01";
    setS({ ...s, app_launch_date: nextDate });
    setBusy(true);
    try {
      await api.put("/settings", { app_launch_date: nextDate });
      toast.success(`App Launch Date set to ${nextDate}`);
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="r-card p-3 sm:p-5 border border-emerald-200 bg-gradient-to-br from-white to-emerald-50/30" data-testid="app-launch-card">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-emerald-100 text-emerald-700 flex items-center justify-center shadow-sm">
            <Rocket className="w-5 h-5" />
          </div>
          <div>
            <div className="text-[14px] font-bold text-slate-900">App Online Payment Launch Date</div>
            <div className="text-xs text-[#64748B]">All drivers start fresh Razorpay payments from this date (no old arrears)</div>
          </div>
        </div>
        <span className={`text-[11px] font-bold px-2.5 py-0.5 rounded-full ${isLive ? "bg-emerald-100 text-emerald-800 border border-emerald-300" : "bg-amber-100 text-amber-800 border border-amber-300"}`}>
          {isLive ? "LIVE" : `LAUNCHING ${launchDate}`}
        </span>
      </div>
      <div className="mt-4 flex flex-wrap items-end gap-3">
        <div className="min-w-[200px] flex-1">
          <Label className="text-xs font-semibold text-slate-700">Launch Date (IST)</Label>
          <Input
            type="date"
            value={launchDate}
            onChange={(e) => setS({ ...s, app_launch_date: e.target.value })}
            className="mt-1 h-9 bg-white"
            data-testid="app-launch-date-input"
          />
        </div>
        <Button
          size="sm"
          disabled={busy}
          onClick={() => saveLaunchDate(launchDate)}
          className="bg-emerald-600 hover:bg-emerald-700 text-white"
          data-testid="app-launch-save-btn"
        >
          {busy && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
          Save Launch Date
        </Button>
      </div>
    </section>
  );
};

const FreeRentConfigCard = () => {
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);

  useEffect(() => {
    api.get("/settings").then((r) => setS(r.data));
  }, []);

  const save = async (updates) => {
    const next = { ...s, ...updates };
    setS(next);
    setBusy(true);
    try {
      await api.put("/settings", {
        free_rent_enabled: !!next.free_rent_enabled,
        free_rent_date: next.free_rent_from_date || next.free_rent_date || new Date().toISOString().split("T")[0],
        free_rent_from_date: next.free_rent_from_date || next.free_rent_date || new Date().toISOString().split("T")[0],
        free_rent_to_date: next.free_rent_to_date || next.free_rent_from_date || next.free_rent_date || new Date().toISOString().split("T")[0],
        free_rent_until: next.free_rent_until !== false,
        free_rent_reason: next.free_rent_reason || "App Launch Celebration - Free Rent Day!",
        free_rent_image_fid: next.free_rent_image_fid || null,
        free_rent_image_url: next.free_rent_image_url || null,
      });
      toast.success("Free rent settings saved successfully");
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  const handleImageUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await api.post("/upload", fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      const fid = res.data.file_id;
      const imageUrl = `${API}/public/files/${fid}`;
      await save({ free_rent_image_fid: fid, free_rent_image_url: imageUrl });
      toast.success("Announcement banner image uploaded");
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setUploading(false);
    }
  };

  const removeImage = async () => {
    await save({ free_rent_image_fid: null, free_rent_image_url: null });
  };

  if (!s) return null;

  return (
    <section className="r-card p-3 sm:p-5 border-2 border-red-100 bg-gradient-to-br from-white to-red-50/20" data-testid="free-rent-card">
      <div className="flex items-center justify-between pb-3 border-b">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-red-100 text-red-600 flex items-center justify-center shadow-sm">
            <Gift className="w-5 h-5" />
          </div>
          <div>
            <div className="text-[14px] font-bold text-slate-900">App Launch Free Rent &amp; No-Rent Day</div>
            <div className="text-xs text-[#64748B]">Waive daily rent for all drivers on launch or holiday dates</div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className={`text-[11px] font-bold px-2.5 py-0.5 rounded-full ${s.free_rent_enabled ? "bg-emerald-100 text-emerald-800 border border-emerald-300" : "bg-slate-100 text-slate-500"}`}>
            {s.free_rent_enabled ? "ACTIVE (NO RENT)" : "DISABLED"}
          </span>
          <Switch
            checked={!!s.free_rent_enabled}
            onCheckedChange={(val) => save({ free_rent_enabled: val })}
            data-testid="free-rent-toggle"
          />
        </div>
      </div>

      <div className="mt-4 space-y-4">
        {/* From Date & To Date Range Selection */}
        <div className="p-3.5 rounded-2xl bg-white border border-slate-200/90 shadow-sm space-y-3">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <span className="text-xs font-bold text-slate-900 uppercase tracking-wide">
              Free Rent Date Selection (From – To)
            </span>
            <span className="text-[11px] font-bold px-2.5 py-0.5 rounded-full bg-red-100 text-red-700">
              Strict Date Range: Only Selected Days Free
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <Label className="text-xs font-semibold text-slate-700">From Date (Starts 12:00 AM)</Label>
              <Input
                type="date"
                value={s.free_rent_from_date || s.free_rent_date || new Date().toISOString().split("T")[0]}
                onChange={(e) => {
                  const fromD = e.target.value;
                  const toD = (s.free_rent_to_date && s.free_rent_to_date >= fromD) ? s.free_rent_to_date : fromD;
                  save({ free_rent_from_date: fromD, free_rent_to_date: toD, free_rent_date: fromD });
                }}
                className="mt-1 h-9 bg-white"
                data-testid="free-rent-from-date-input"
              />
              <p className="text-[11px] text-slate-400 mt-1">
                Free rent begins at 12:00 AM midnight on this date.
              </p>
            </div>

            <div>
              <Label className="text-xs font-semibold text-slate-700">To Date (Ends 11:59 PM)</Label>
              <Input
                type="date"
                min={s.free_rent_from_date || s.free_rent_date}
                value={s.free_rent_to_date || s.free_rent_from_date || s.free_rent_date || new Date().toISOString().split("T")[0]}
                onChange={(e) => {
                  const toD = e.target.value;
                  save({ free_rent_to_date: toD, free_rent_date: s.free_rent_from_date || toD });
                }}
                className="mt-1 h-9 bg-white"
                data-testid="free-rent-to-date-input"
              />
              <p className="text-[11px] text-slate-400 mt-1">
                Free rent ends at 11:59 PM on this date.
              </p>
            </div>
          </div>

          {/* Time & Resumption Details Box */}
          <div className="rounded-xl bg-slate-50 border border-slate-200/80 p-3 space-y-1.5 text-xs text-slate-700">
            <div className="flex items-center gap-1.5 font-bold text-slate-900">
              <Clock className="w-4 h-4 text-red-600" /> Exact Timing &amp; Midnight Resumption:
            </div>
            <div className="pl-5 text-[11px] space-y-1 text-slate-600 leading-relaxed">
              <div>
                • <span className="font-semibold text-slate-800">Valid Free Window:</span> From <span className="font-bold text-red-700">12:00 AM</span> on {s.free_rent_from_date || s.free_rent_date || "From Date"} until <span className="font-bold text-red-700">11:59 PM</span> on {s.free_rent_to_date || s.free_rent_date || "To Date"}.
              </div>
              <div>
                • <span className="font-semibold text-slate-800">Midnight Resumption:</span> Regular daily rent automatically starts charging at <span className="font-bold text-slate-900">12:00 AM midnight</span> the next day.
              </div>
              <div>
                • <span className="font-semibold text-slate-800">Strict Enforcement:</span> Dates before {s.free_rent_from_date || s.free_rent_date || "From Date"} and dates after {s.free_rent_to_date || s.free_rent_date || "To Date"} will <span className="font-bold text-slate-900">NOT</span> have free rent added.
              </div>
            </div>
          </div>
        </div>

        {/* Reason / Header */}
        <div>
          <Label className="text-xs font-semibold text-slate-700">Reason / Announcement Header (Optional)</Label>
          <Input
            type="text"
            value={s.free_rent_reason || ""}
            onChange={(e) => setS({ ...s, free_rent_reason: e.target.value })}
            onBlur={() => save({ free_rent_reason: s.free_rent_reason })}
            placeholder="e.g. Official App Launch Celebration - Free Rent! 🚀 (Can leave empty for flyer only)"
            className="mt-1 h-9 bg-white"
            data-testid="free-rent-reason-input"
          />
          <p className="text-[11px] text-slate-400 mt-1">
            Can type text or leave empty to show only the uploaded flyer image in the driver popup.
          </p>
        </div>

        {/* Banner Image Upload */}
        <div className="p-3 rounded-xl bg-white border border-slate-200 space-y-2">
          <Label className="text-xs font-bold text-slate-900 flex items-center justify-between">
            <span>Announcement Banner Image (Optional)</span>
            {s.free_rent_image_url && (
              <button
                type="button"
                onClick={removeImage}
                className="text-[11px] text-red-600 hover:text-red-700 flex items-center gap-1 font-medium"
              >
                <Trash2 className="w-3 h-3" /> Remove Banner
              </button>
            )}
          </Label>
          
          {s.free_rent_image_url ? (
            <div className="relative w-full h-36 rounded-xl overflow-hidden border border-slate-200 group bg-slate-900/5">
              <img
                src={s.free_rent_image_url}
                alt="Free Rent Banner"
                className="w-full h-full object-contain"
              />
              <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center gap-2">
                <label className="cursor-pointer bg-white text-slate-900 text-xs px-3 py-1.5 rounded-lg font-semibold shadow hover:bg-slate-100">
                  Replace Image
                  <input type="file" accept="image/*" onChange={handleImageUpload} className="hidden" />
                </label>
              </div>
            </div>
          ) : (
            <label className="flex flex-col items-center justify-center p-4 border-2 border-dashed border-slate-200 rounded-xl hover:border-red-400 hover:bg-red-50/30 transition-all cursor-pointer">
              {uploading ? (
                <Loader2 className="w-6 h-6 animate-spin text-red-500 mb-1" />
              ) : (
                <ImagePlus className="w-6 h-6 text-slate-400 mb-1" />
              )}
              <span className="text-xs font-semibold text-slate-700">
                {uploading ? "Uploading banner..." : "Click to upload banner image (PNG, JPG, WEBP)"}
              </span>
              <span className="text-[10px] text-slate-400 mt-0.5">Will be displayed on all drivers' Home screen banner</span>
              <input
                type="file"
                accept="image/*"
                disabled={uploading}
                onChange={handleImageUpload}
                className="hidden"
                data-testid="free-rent-file-input"
              />
            </label>
          )}
        </div>

        <div className="flex justify-end pt-1">
          <Button
            size="sm"
            onClick={() => save(s)}
            disabled={busy}
            className="bg-red-600 hover:bg-red-700 text-white"
            data-testid="free-rent-save-btn"
          >
            {busy && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
            Save Free Rent Settings
          </Button>
        </div>
      </div>
    </section>
  );
};

const ChangePasswordCard = () => {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    if (newPassword.length < 4) {
      toast.error("New password must be at least 4 characters");
      return;
    }
    if (newPassword !== confirmPassword) {
      toast.error("New passwords do not match");
      return;
    }
    setBusy(true);
    try {
      await api.post("/auth/change-password", {
        current_password: currentPassword,
        new_password: newPassword,
      });
      toast.success("Password updated successfully");
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="r-card p-3 sm:p-4" data-testid="change-password-card">
      <div className="mb-3 flex items-center gap-2">
        <KeyRound className="h-4 w-4 text-[#B91C1C]" />
        <div className="r-label">Change password</div>
      </div>
      <form onSubmit={submit} className="grid gap-3 sm:grid-cols-3">
        <div className="space-y-1">
          <Label className="text-xs">Current password</Label>
          <Input
            type="password"
            required
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            placeholder="Current password"
            data-testid="current-password-input"
          />
        </div>
        <div className="space-y-1">
          <Label className="text-xs">New password</Label>
          <Input
            type="password"
            required
            minLength={4}
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            placeholder="Min 4 characters"
            data-testid="new-password-input"
          />
        </div>
        <div className="space-y-1">
          <Label className="text-xs">Confirm new password</Label>
          <Input
            type="password"
            required
            minLength={4}
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            placeholder="Repeat new password"
            data-testid="confirm-password-input"
          />
        </div>
        <div className="sm:col-span-3 flex justify-end">
          <Button type="submit" className="w-full sm:w-auto" disabled={busy} data-testid="change-password-submit">
            {busy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
            Update Password
          </Button>
        </div>
      </form>
    </section>
  );
};

export default function SettingsPage() {
  const { user, hasRole, logout } = useUser();
  const handleLogout = async () => {
    await logout();
    toast.success("Logged out");
  };
  return (
    <div className="max-w-3xl space-y-4 fade-up">
      <PageHeader title="Settings" subtitle="Your profile, password, and system rules" />
      <section className="r-card p-3 sm:p-4" data-testid="profile-card">
        <div className="r-label mb-3">Active session</div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="grid h-11 w-11 place-items-center rounded-full bg-[#101820] text-sm font-bold text-white">{user.name.split(" ").map((p) => p[0]).join("").slice(0, 2)}</div>
            <div>
              <div className="font-semibold">{user.name}</div>
              <div className="text-xs text-[#64748B]">{user.mobile || user.email} · {ROLE_LABEL[user.role]}</div>
            </div>
          </div>
          <Button variant="outline" size="sm" className="w-full w425:w-auto" onClick={handleLogout} data-testid="settings-logout-button">
            <LogOut className="mr-1.5 h-4 w-4" />
            Logout
          </Button>
        </div>
      </section>
      <ChangePasswordCard />
      {hasRole("admin") ? (
        <>
          <AppLaunchConfigCard />
          <FreeRentConfigCard />
          <RentRules />
        </>
      ) : <p className="text-xs text-[#64748B]">Rent rules can be changed by an Admin.</p>}
    </div>
  );
}
