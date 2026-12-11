import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, CalendarDays, ShieldCheck, Users, Zap } from "lucide-react";
import { PageHeader, StatCard, Progress } from "@/components/kit";
import { AuthImage } from "@/components/AuthImage";
import { TrendChart } from "@/components/TrendChart";
import { Skeleton } from "@/components/ui/skeleton";
import { useUser } from "@/context/UserContext";
import { api } from "@/lib/api";
import { inr, MONTHS, fmtDate, fmtGroupDates, fmtDateTime } from "@/lib/format";
import FleetDashboard from "@/components/FleetDashboard";

const Quick = ({ to, icon: Icon, label, hint, testId }) => (
  <Link to={to} data-testid={testId} className="r-card group flex items-center gap-3 px-4 py-3 transition-shadow hover:shadow-md">
    <div className="grid h-9 w-9 place-items-center rounded-md bg-[#FEF2F2] text-[#B91C1C]"><Icon className="h-4 w-4" /></div>
    <div className="min-w-0 flex-1"><div className="text-[13px] font-semibold">{label}</div><div className="text-xs text-[#64748B]">{hint}</div></div>
    <ArrowRight className="h-4 w-4 text-[#94A3B8] transition-transform group-hover:translate-x-0.5" />
  </Link>
);

export const useOverview = () => {
  const [data, setData] = useState(null);
  useEffect(() => {
    const load = () => api.get("/overview").then((r) => setData(r.data)).catch(() => {});
    load();
    const onFocus = () => { if (!document.hidden) load(); };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
    };
  }, []);
  return data;
};

export const MonthKpis = ({ data }) => {
  if (!data) return <div className="grid grid-cols-1 gap-3 w375:grid-cols-2 lg:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[92px]" />)}</div>;
  const m = data.month;
  const pct = m.collection_pct ?? (m.expected ? Math.min(100, (m.verified / m.expected) * 100) : 0);
  const mtdPend = m.pending_count ?? 0;
  const pendHint = `${mtdPend} MTD waiting${data.counts.pending_txns > mtdPend ? ` · ${data.counts.pending_txns} total` : ""}`;
  return (
    <div className="grid grid-cols-1 gap-3 w375:grid-cols-2 lg:grid-cols-4">
      <StatCard label="Rent expected (MTD)" value={inr(m.expected)} hint={`${data.counts.active_drivers} active drivers`} testId="ov-expected" />
      <StatCard label="Verified collection" value={inr(m.verified)} tone="st-verified" hint={`${pct.toFixed(1)}% of expected`} testId="ov-verified"><Progress value={pct} /></StatCard>
      <StatCard label="Pending verification" value={inr(m.pending)} tone="st-pending" hint={pendHint} testId="ov-pending" />
      <StatCard label="Outstanding rent" value={inr(m.outstanding)} tone="st-rejected" hint="Expected minus verified" testId="ov-outstanding" />
    </div>
  );
};

const RecentAppPayments = () => {
  const nav = useNavigate();
  const [recent, setRecent] = useState(null);

  useEffect(() => {
    let active = true;
    const load = () => {
      api.get("/payments/recent-app", { params: { limit: 10 } }).then((r) => {
        if (active) setRecent(r.data);
      }).catch(() => {});
    };
    load();
    const t = setInterval(load, 15000);
    return () => { active = false; clearInterval(t); };
  }, []);

  if (!recent) return null;
  const items = recent.items || [];

  return (
    <section className="r-card overflow-hidden" data-testid="recent-app-payments">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
        <div className="flex items-center gap-2">
          <span className="grid h-7 w-7 place-items-center rounded-md bg-emerald-50 text-emerald-700">
            <Zap className="h-4 w-4" />
          </span>
          <div>
            <h2 className="text-sm font-bold">Recent Driver App Payments (Razorpay)</h2>
            <p className="text-[11px] text-[#64748B]">Auto-verified online payments with receipt screenshot &amp; exact UTR</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
            Today: {recent.today_count || 0} paid · {inr(recent.today_amount || 0)}
          </span>
          <Link to="/history" className="text-xs font-semibold text-[#B91C1C] hover:underline">
            View Ledger →
          </Link>
        </div>
      </div>
      {!items.length ? (
        <div className="px-4 py-6 text-center text-xs text-muted-foreground">
          No online driver app payments recorded yet.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="data-table w-full min-w-[760px] whitespace-nowrap">
            <thead>
              <tr>
                <th>Receipt</th>
                <th>Driver</th>
                <th>Vehicle</th>
                <th>Rent Date</th>
                <th className="num">Amount Paid</th>
                <th>UTR / Ref</th>
                <th>Paid At</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((t) => (
                <tr key={t.id} className="clickable" onClick={() => nav(`/transactions/${t.id}`)} data-testid={`recent-app-row-${t.id}`}>
                  <td>
                    {t.file_id ? (
                      <AuthImage fileId={t.file_id} className="h-9 w-7 rounded border" />
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">Razorpay</span>
                    )}
                  </td>
                  <td>
                    <div className="font-medium">{t.driver_name}</div>
                    <div className="font-mono text-[11px] text-muted-foreground">{t.driver_code}</div>
                  </td>
                  <td className="font-mono text-xs">{t.vehicle_no || "—"}</td>
                  <td>{t.group_dates?.length > 1 ? fmtGroupDates(t.group_dates, t.payment_date) : fmtDate(t.payment_date)}</td>
                  <td className="num font-bold text-emerald-700">{inr(t.amount)}</td>
                  <td className="font-mono text-xs">{t.utr}</td>
                  <td className="text-xs text-muted-foreground">{fmtDateTime(t.verified_at || t.submitted_at)}</td>
                  <td>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        nav(`/calendar?driver=${t.driver_id}&month=${t.payment_date.slice(0, 7)}`);
                      }}
                      className="rounded border px-2 py-1 text-[11px] font-semibold text-[#17212B] hover:bg-muted"
                    >
                      Calendar
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
};

export default function OverviewPage() {
  const data = useOverview();
  const { hasRole } = useUser();
  const now = new Date();
  return (
    <div className="space-y-5 fade-up ov-bg">
      <PageHeader title="Overview" subtitle={`Fleet rent collection for ${MONTHS[now.getMonth()]} ${now.getFullYear()} · only Accounts-verified payments count as collected`} />
      <FleetDashboard />
      <MonthKpis data={data} />
      <RecentAppPayments />
      <div className="grid gap-4 w1200:grid-cols-[1fr_300px] w1440:grid-cols-[1fr_340px]">
        <section className="r-card min-w-0 p-4">
          <div className="mb-3 flex items-center justify-between"><h2 className="text-sm font-bold">Collection trend · last 14 days</h2></div>
          {data ? <TrendChart series={data.series} /> : <Skeleton className="h-[240px]" />}
        </section>
        <div className="grid content-start gap-2.5 md:grid-cols-2 w1200:grid-cols-1">
          <Quick to="/board" icon={Users} label="All Drivers" hint="Today's collection by driver" testId="quick-board" />
          <Quick to="/calendar" icon={CalendarDays} label="Rent Calendar" hint="Enter a payment for a driver" testId="quick-calendar" />
          {hasRole("accounts", "admin") && <Quick to="/verification" icon={ShieldCheck} label="Accounts Verification" hint={data ? `${data.counts.pending_txns} pending` : "Review payments"} testId="quick-verification" />}
          {data && (
            <div className="r-card px-4 py-3 text-[13px]">
              <div className="r-label mb-1.5">Fleet</div>
              <div className="flex justify-between py-0.5"><span className="text-[#64748B]">Active / total drivers</span><span className="fig">{data.counts.active_drivers} / {data.counts.total_drivers ?? data.counts.active_drivers}</span></div>
              <div className="flex justify-between py-0.5"><span className="text-[#64748B]">Vehicles (active / total)</span><span className="fig">{data.counts.vehicles_active} / {data.counts.vehicles}</span></div>
            </div>
          )}
        </div>
      </div>
      {data?.by_city?.length > 0 && (
        <section className="r-card overflow-hidden" data-testid="overview-by-city">
          <div className="border-b px-4 py-3">
            <h2 className="text-sm font-bold">Fleet by City</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="data-table w-full min-w-[640px] whitespace-nowrap">
              <thead>
                <tr>
                  <th>City</th>
                  <th className="num">Active Drivers</th>
                  <th className="num">Vehicles (Rented / Available)</th>
                  <th className="num">Expected MTD</th>
                  <th className="num">Verified MTD</th>
                  <th className="num">Outstanding MTD</th>
                </tr>
              </thead>
              <tbody>
                {data.by_city.map((c) => (
                  <tr key={c.city} data-testid={`ov-city-${c.city}`}>
                    <td className="font-medium">{c.city}</td>
                    <td className="num fig">{c.active_drivers}</td>
                    <td className="num fig">
                      {c.vehicles_rented} / {c.vehicles_available}
                      <span className="ml-1 text-xs text-[#64748B]">({c.vehicles_total} total)</span>
                    </td>
                    <td className="num fig">{inr(c.expected)}</td>
                    <td className="num fig font-semibold text-[#047857]">{inr(c.verified)}</td>
                    <td className="num fig font-semibold text-[#B91C1C]">{inr(c.outstanding ?? Math.max((c.expected || 0) - (c.verified || 0), 0))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
