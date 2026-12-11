import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Download, RefreshCw, X } from "lucide-react";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { TransactionsTable, VERIFY_COLS } from "@/components/TransactionsTable";
import { TxnFilters, EMPTY_FILTERS, toParams } from "@/components/TxnFilters";
import { PageHeader, StatCard, Pager } from "@/components/kit";
import { useUser } from "@/context/UserContext";
import { api, errMsg } from "@/lib/api";
import { fmtDate, fmtGroupDates, inr, MONTHS } from "@/lib/format";
import { getCachedFilterState, hasCachedFilterState, fetchFilterState, saveFilterState, flushFilterState } from "@/lib/filterStorage";

const Stat = ({ label, value, cls, testId, onClick, active }) => (
  <button
    type="button"
    onClick={onClick}
    className={`text-left w-full rounded-xl transition-all ${onClick ? "cursor-pointer hover:scale-[1.01]" : ""} ${active ? "ring-2 ring-slate-900" : ""}`}
  >
    <StatCard label={label} value={value} tone={cls} testId={testId} />
  </button>
);

const SIZE = 25;
const KEY = "verification_state";

const fmtPeriod = (p) => {
  if (!p) return "";
  if (p.length === 10) return fmtDate(p);
  if (p.length === 7) {
    const [y, m] = p.split("-");
    const mIdx = parseInt(m, 10) - 1;
    return `${MONTHS[mIdx] || m} ${y}`;
  }
  return p;
};

export default function VerificationPage() {
  const nav = useNavigate();
  const { user } = useUser();
  const canVerify = ["accounts", "admin"].includes(user?.role);

  const [hydrated, setHydrated] = useState(() => hasCachedFilterState(KEY));
  const [savedInit] = useState(() => getCachedFilterState(KEY, null));
  const [tab, setTab] = useState(() => savedInit?.tab || "pending");
  const [filters, setFilters] = useState(() => (savedInit?.filters ? { ...EMPTY_FILTERS, ...savedInit.filters } : EMPTY_FILTERS));
  const [month, setMonth] = useState(() => (savedInit?.month !== undefined ? savedInit.month : ""));
  const [page, setPage] = useState(() => Number(savedInit?.page) || 1);
  const [sort, setSort] = useState(() => savedInit?.sort || { key: "submitted_at", dir: "desc" });
  const [rows, setRows] = useState({ items: [], total: 0 });
  const [sum, setSum] = useState(null);
  const [psum, setPsum] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [syncingRzp, setSyncingRzp] = useState(false);
  const [refreshTick, setRefreshTick] = useState(0);

  const [approveTarget, setApproveTarget] = useState(null);
  const [rejectTarget, setRejectTarget] = useState(null);
  const [rejectReason, setRejectReason] = useState("");
  const [actionBusy, setActionBusy] = useState(false);

  const base = { ...toParams(filters), ...(month && !filters.payment_date && !filters.date_from && !filters.date_to ? { month } : {}) };
  const baseKey = JSON.stringify(base);
  const period = filters.payment_date || (filters.date_from || filters.date_to ? `${filters.date_from || '…'} → ${filters.date_to || '…'}` : '') || month;

  // 1. Hydrate from MongoDB user_state on cold mount
  useEffect(() => {
    if (hydrated) return;
    let active = true;
    fetchFilterState(KEY).then((v) => {
      if (!active) return;
      if (v) {
        if (v.tab) setTab(v.tab);
        if (v.filters) setFilters({ ...EMPTY_FILTERS, ...v.filters });
        if (v.month !== undefined) setMonth(v.month);
        if (v.page) setPage(Number(v.page) || 1);
        if (v.sort) setSort(v.sort);
      }
      setHydrated(true);
    });
    return () => { active = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 2. Persist state changes in in-memory cache + MongoDB user_state
  useEffect(() => {
    if (!hydrated) return;
    saveFilterState(KEY, { tab, filters, month, page, sort });
  }, [hydrated, tab, filters, month, page, sort]);

  useEffect(() => () => flushFilterState(KEY), []);

  const loadSummary = useCallback(() => {
    api.get("/accounts/summary").then((r) => setSum(r.data)).catch(() => {});
  }, []);

  useEffect(() => {
    loadSummary();
  }, [loadSummary, refreshTick]);

  useEffect(() => {
    const onFocus = () => { if (!document.hidden) setRefreshTick((k) => k + 1); };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
    };
  }, []);

  useEffect(() => {
    if (!hydrated || !period) { setPsum(null); return; }
    api.get("/transactions", { params: { ...base, summary: true } }).then((r) => setPsum(r.data));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrated, baseKey, refreshTick]);

  useEffect(() => {
    if (!hydrated) return;
    setLoading(true);
    const t = setTimeout(() => {
      api.get("/transactions", { params: { ...base, status: tab, page, page_size: SIZE, sort: sort.key, dir: sort.dir } })
        .then((r) => {
          setRows(r.data);
          if (page > 1 && r.data?.total > 0 && (!r.data?.items?.length || page > Math.ceil(r.data.total / SIZE))) {
            setPage(1);
          }
        }).finally(() => setLoading(false));
    }, 200);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrated, baseKey, tab, page, sort, refreshTick]);

  const onTab = (v) => { setTab(v); setPage(1); };
  const onSort = (v) => { setSort(v); setPage(1); };
  const onFilters = (f) => { if (f.payment_date || f.date_from || f.date_to) setMonth(""); setFilters(f); setPage(1); };
  const onMonth = (v) => { setMonth(v); if (v) setFilters((f) => ({ ...f, payment_date: "", date_from: "", date_to: "" })); setPage(1); };

  const handleQuickApprove = async () => {
    if (!approveTarget) return;
    setActionBusy(true);
    try {
      await api.post(`/transactions/${approveTarget.id}/approve`, {});
      toast.success(`Payment ${approveTarget.id} approved`);
      setApproveTarget(null);
      setRefreshTick((k) => k + 1);
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setActionBusy(false);
    }
  };

  const handleQuickReject = async () => {
    if (!rejectTarget || rejectReason.trim().length < 3) return;
    setActionBusy(true);
    try {
      await api.post(`/transactions/${rejectTarget.id}/reject`, { remarks: rejectReason.trim() });
      toast.success(`Payment ${rejectTarget.id} rejected · Driver notified to pay or upload proof`);
      setRejectTarget(null);
      setRejectReason("");
      setRefreshTick((k) => k + 1);
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setActionBusy(false);
    }
  };

  const download = async () => {
    setBusy(true);
    try {
      const r = await api.get("/transactions", { params: { ...base, status: tab, sort: sort.key, dir: sort.dir, format: "xlsx" }, responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = url; a.download = `verification-${tab}-${period || "all"}.xlsx`; a.click();
      URL.revokeObjectURL(url);
    } finally { setBusy(false); }
  };

  const syncRazorpay = async () => {
    setSyncingRzp(true);
    try {
      const { data } = await api.post("/admin/razorpay/reconcile");
      if (data.reconciled > 0) {
        toast.success(`Synced ${data.reconciled} completed Razorpay payment${data.reconciled > 1 ? "s" : ""} (checked ${data.checked})`);
        setRefreshTick((k) => k + 1);
      } else {
        toast.info(`Razorpay up to date (checked ${data.checked} pending order${data.checked === 1 ? "" : "s"})`);
      }
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setSyncingRzp(false);
    }
  };

  const cell = (k) => `${psum?.[k]?.count ?? 0} · ${inr(psum?.[k]?.amount ?? 0)}`;
  const periodLabel = fmtPeriod(period);

  return (
    <div className="space-y-4 fade-up">
      <PageHeader title="Accounts Verification" subtitle="Verify every Driver App payment, screenshot & UTR before approving. Rejected payments alert the driver to pay the exact amount or upload payment proof." />
      {psum ? (
        <div className="grid grid-cols-1 gap-3 w375:grid-cols-2 lg:grid-cols-4">
          <Stat label={`Approved · ${periodLabel}`} value={cell("approved")} cls="st-verified" testId="period-approved" active={tab === "approved"} onClick={() => onTab("approved")} />
          <Stat label={`Pending · ${periodLabel}`} value={cell("pending")} cls="st-pending" testId="period-pending" active={tab === "pending"} onClick={() => onTab("pending")} />
          <Stat label={`Rejected · ${periodLabel}`} value={cell("rejected")} cls="st-rejected" testId="period-rejected" active={tab === "rejected"} onClick={() => onTab("rejected")} />
          <Stat label={`Total · ${periodLabel}`} value={`${(psum?.approved?.count || 0) + (psum?.pending?.count || 0) + (psum?.rejected?.count || 0)} · ${inr((psum?.approved?.amount || 0) + (psum?.pending?.amount || 0) + (psum?.rejected?.amount || 0))}`} testId="period-total" active={tab === "all"} onClick={() => onTab("all")} />
        </div>
      ) : sum && (
        <div className="grid grid-cols-1 gap-3 w375:grid-cols-2 lg:grid-cols-4">
          <Stat label="Pending verification" value={`${sum.pending_count}${sum.driver_app_pending ? ` (${sum.driver_app_pending} App)` : ""}`} cls="st-pending" testId="summary-pending-count" active={tab === "pending"} onClick={() => onTab("pending")} />
          <Stat label="Verified today" value={sum.approved_today} cls="st-verified" testId="summary-approved-today" active={tab === "approved"} onClick={() => onTab("approved")} />
          <Stat label="Rejected today" value={sum.rejected_today} cls="st-rejected" testId="summary-rejected-today" active={tab === "rejected"} onClick={() => onTab("rejected")} />
          <Stat label="Amount pending" value={inr(sum.pending_amount)} cls="st-pending" testId="summary-pending-amount" onClick={() => onTab("pending")} />
        </div>
      )}
      <div className="r-card space-y-3 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Tabs value={tab} onValueChange={onTab}>
            <TabsList className="h-auto flex-wrap justify-start" data-testid="verification-tabs">
              <TabsTrigger value="pending" data-testid="tab-pending">Pending ({sum?.pending_count ?? 0})</TabsTrigger>
              <TabsTrigger value="approved" data-testid="tab-approved">Approved ({sum?.approved_total ?? 0})</TabsTrigger>
              <TabsTrigger value="rejected" data-testid="tab-rejected">Rejected ({sum?.rejected_total ?? 0})</TabsTrigger>
              <TabsTrigger value="all" data-testid="tab-all">All Transactions ({sum?.all_total ?? 0})</TabsTrigger>
            </TabsList>
          </Tabs>
          <div className="flex items-center gap-2">
            <Input type="month" value={month} onChange={(e) => onMonth(e.target.value)} className="h-9 w-44" data-testid="filter-month" />
            {month && <Button variant="ghost" size="sm" className="h-9" onClick={() => onMonth("")}><X className="h-4 w-4" /></Button>}
            <Button variant="outline" size="sm" className="h-9" onClick={syncRazorpay} disabled={syncingRzp} data-testid="sync-razorpay-button">
              <RefreshCw className={`mr-1 h-4 w-4 ${syncingRzp ? "animate-spin" : ""}`} />Sync Razorpay
            </Button>
            <Button variant="outline" size="sm" className="h-9" onClick={() => setRefreshTick((k) => k + 1)} data-testid="verification-refresh">
              <RefreshCw className={`mr-1 h-4 w-4 ${loading ? "animate-spin" : ""}`} />Refresh
            </Button>
            <Button size="sm" className="h-9" onClick={download} disabled={busy} data-testid="verification-download">
              <Download className="mr-1 h-4 w-4" />{busy ? "Downloading..." : "Download"}
            </Button>
          </div>
        </div>
        <TxnFilters range value={filters} onChange={onFilters} />
      </div>
      <TransactionsTable rows={rows.items} cols={tab === "rejected" ? [...VERIFY_COLS, "reason"] : VERIFY_COLS} testId="verification-table"
        sort={sort} onSort={onSort} loading={loading}
        onQuickApprove={canVerify ? (t) => setApproveTarget(t) : undefined}
        onQuickReject={canVerify ? (t) => { setRejectReason(""); setRejectTarget(t); } : undefined}
        footer={<Pager page={page} pageSize={SIZE} total={rows.total} onPage={setPage} testId="verification-pager" />}
        empty={tab === "pending" ? "No payments waiting for verification" : "No transactions found"}
        onRowClick={(t) => { api.put("/user/state/txnNav", { value: { ids: (rows.items || []).map((x) => x.id), params: { ...base, status: tab, sort: sort.key, dir: sort.dir }, page, page_size: SIZE, total: rows.total } }).catch(() => {}).finally(() => nav(`/transactions/${t.id}`)); }} />

      <AlertDialog open={!!approveTarget} onOpenChange={(o) => !o && setApproveTarget(null)}>
        <AlertDialogContent data-testid="quick-approve-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Approve {approveTarget ? inr(approveTarget.amount) : ""} payment?</AlertDialogTitle>
            <AlertDialogDescription>
              {approveTarget && (
                <>Driver <b>{approveTarget.driver_name}</b> ({approveTarget.driver_code}) · {approveTarget.group_dates?.length > 1 ? "Dates" : "Date"} <b>{fmtGroupDates(approveTarget.group_dates, approveTarget.payment_date)}</b> · UTR <span className="font-mono">{approveTarget.utr || "—"}</span>. This marks {approveTarget.group_dates?.length > 1 ? `all ${approveTarget.group_dates.length} days` : "the payment"} as Verified across Admin &amp; Driver App calendars.</>
              )}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={actionBusy}>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={handleQuickApprove} disabled={actionBusy} className="bg-emerald-600 hover:bg-emerald-700" data-testid="confirm-quick-approve">
              {actionBusy ? "Approving..." : "Confirm Approve"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <Dialog open={!!rejectTarget} onOpenChange={(o) => !o && setRejectTarget(null)}>
        <DialogContent data-testid="quick-reject-dialog">
          <DialogHeader>
            <DialogTitle>Reject payment · {rejectTarget ? inr(rejectTarget.amount) : ""}</DialogTitle>
            <DialogDescription>
              {rejectTarget && (
                <>Driver <b>{rejectTarget.driver_name}</b> ({fmtGroupDates(rejectTarget.group_dates, rejectTarget.payment_date)}). Rejection reason will be shown directly in the Driver App so they can pay the exact amount or send a completed payment screenshot.</>
              )}
            </DialogDescription>
          </DialogHeader>
          <Textarea
            rows={3}
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            placeholder="e.g. UTR not found in bank statement"
            data-testid="quick-reject-remarks-input"
          />
          <div className="flex flex-wrap gap-1.5">
            {["UTR not found in bank statement", "Amount does not match", "Screenshot unclear", "Wrong amount paid", "Duplicate entry"].map((r) => (
              <button key={r} type="button" onClick={() => setRejectReason(r)} className="rounded-full border px-2.5 py-1 text-xs hover:bg-muted">{r}</button>
            ))}
          </div>
          <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button variant="outline" onClick={() => setRejectTarget(null)} disabled={actionBusy}>Cancel</Button>
            <Button variant="destructive" disabled={rejectReason.trim().length < 3 || actionBusy} onClick={handleQuickReject} data-testid="confirm-quick-reject">
              {actionBusy ? "Rejecting..." : "Confirm Rejection"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
