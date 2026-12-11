const pad = (n) => String(n).padStart(2, "0");

export const isoDate = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const todayIso = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

export const inr = (v) => `₹${Number(v || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;

export const fmtDate = (iso, withTime = false) => {
  if (!iso) return "—";
  const s = String(iso).trim();
  const d = /^\d{4}-\d{2}-\d{2}$/.test(s) ? new Date(`${s}T00:00:00`) : new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  if (withTime) {
    return d.toLocaleString("en-GB", {
      day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata",
    });
  }
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Kolkata" });
};

export const fmtGroupDates = (dates, fallbackDate) => {
  if (!Array.isArray(dates) || dates.length <= 1) return fmtDate(fallbackDate || dates?.[0]);
  if (dates.length <= 3) return dates.map((d) => fmtDate(d)).join(", ");
  return `${fmtDate(dates[0])} – ${fmtDate(dates[dates.length - 1])} (${dates.length} days)`;
};

export const fmtDateTime = (ts) =>
  ts
    ? new Date(ts).toLocaleString("en-GB", {
        day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata",
      })
    : "—";

export const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export const STATUS = {
  none: { label: "No entry", cls: "st-none" },
  pending: { label: "Pending Verification", short: "Pending", cls: "st-pending" },
  verified: { label: "Verified", cls: "st-verified" },
  approved: { label: "Verified", cls: "st-verified" },
  rejected: { label: "Rejected", cls: "st-rejected" },
  partial: { label: "Pending / Partial", short: "Partial", cls: "st-partial" },
  unpaid: { label: "Not paid", cls: "st-unpaid" },
  week_off: { label: "Week Off", cls: "st-week_off" },
  ev_issue: { label: "EV Issue", cls: "st-ev_issue" },
  other_issue: { label: "Other Issue", cls: "st-other_issue" },
  inactive: { label: "Inactive", cls: "st-inactive" },
  not_started: { label: "Not started", cls: "st-not_started" },
  rent_free: { label: "Rent free", cls: "st-rent_free" },
  joining: { label: "Joined", cls: "st-joining" },
};

export const ROLE_LABEL = { staff: "Staff", accounts: "Accounts", admin: "Admin" };

export const FLEET_CITIES = ["Chennai", "Bangalore", "Coimbatore", "Tiruppur"];
export const normalizeCity = (c) => {
  const s = (c || "").trim();
  if (!s) return "Bangalore";
  const l = s.toLowerCase();
  if (l === "bengaluru" || l === "bangalore" || l === "blr") return "Bangalore";
  if (l === "tirupur" || l === "tiruppur") return "Tiruppur";
  if (l === "chennai" || l === "madras" || l === "chn") return "Chennai";
  if (l === "coimbatore" || l === "cbe") return "Coimbatore";
  if (l === "hyderabad" || l === "hyd") return "Hyderabad";
  return s;
};

export const getCityPrefix = (val) => {
  if (!val) return "";
  const s = String(val).trim().toUpperCase();
  if (s === "BANGALORE" || s === "BENGALURU" || s.startsWith("BLR")) return "BLR";
  if (s === "CHENNAI" || s === "MADRAS" || s.startsWith("CHN")) return "CHN";
  if (s === "COIMBATORE" || s.startsWith("CBE")) return "CBE";
  if (s === "TIRUPPUR" || s === "TIRUPUR" || s.startsWith("TPR") || s.startsWith("TUP")) return "TPR";
  if (s === "HYDERABAD" || s.startsWith("HYD")) return "HYD";
  const m = s.match(/^([A-Z]{2,4})-/);
  if (m) return m[1];
  return s.slice(0, 3);
};

export function timeAgo(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const s = Math.floor((Date.now() - d.getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  if (s < 604800) return `${Math.floor(s / 86400)}d ago`;
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export function relativeEnd(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  const diff = d.getTime() - Date.now();
  const h = Math.round(diff / 3600000);
  if (diff < 0) return "Expired";
  if (h < 24) {
    const t = d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
    return h < 12 ? `Today, ${t}` : `Tomorrow, ${t}`;
  }
  const days = Math.round(h / 24);
  return `in ${days} day${days > 1 ? "s" : ""}`;
}

export const getCityDisplayName = (val) => {
  const p = getCityPrefix(val);
  if (p === "BLR") return "Bangalore";
  if (p === "CHN") return "Chennai";
  if (p === "CBE") return "Coimbatore";
  if (p === "TPR") return "Tiruppur";
  if (p === "HYD") return "Hyderabad";
  return val ? normalizeCity(val) : "";
};
