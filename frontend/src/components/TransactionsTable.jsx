import { Check, Image as ImageIcon, ShieldCheck, X } from "lucide-react";
import { StatusPill } from "@/components/StatusPill";
import { AuthImage } from "@/components/AuthImage";
import { NOT_RECORDED } from "@/components/Vehicles";
import { SortTh, SkeletonRows, EmptyState } from "@/components/kit";
import { fmtDate, fmtDateTime, fmtGroupDates, inr } from "@/lib/format";

// Imported vehicles look like "BLR10 - KA05AR1842": left = vehicle ID, right = reg no.
const splitVeh = (no) => {
  const m = (no || "").trim().match(/^(\S+)\s+-\s+(.+)$/);
  return m ? [m[1], m[2].trim()] : ["", (no || "").trim()];
};

const SCHEME_BADGE = {
  rent: ["Rent", "bg-slate-100 text-slate-700 border-slate-200"],
  commission: ["Comm", "bg-blue-50 text-blue-700 border-blue-200"],
  salary: ["Salary", "bg-emerald-50 text-emerald-700 border-emerald-200"],
  vehicle_issue: ["Vehicle Issue", "bg-orange-50 text-orange-700 border-orange-200"],
};

const COLS = {
  payment_date: ["Payment date", (t) => {
    const gdates = t.group_dates;
    if (Array.isArray(gdates) && gdates.length > 1) {
      return (
        <div>
          <div className="font-medium">{fmtGroupDates(gdates, t.payment_date)}</div>
          <span
            data-testid={`txn-combined-badge-${t.id}`}
            title={`Same UTR shared across ${gdates.map((d) => fmtDate(d)).join(", ")}`}
            className="mt-0.5 inline-block rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0 text-[9.5px] font-semibold text-indigo-700"
          >
            Combined · {gdates.length} days
          </span>
        </div>
      );
    }
    return fmtDate(t.payment_date);
  }],
  driver: ["Driver", (t) => {
    const scheme = SCHEME_BADGE[t.payment_type];
    return (
      <div>
        <div className="flex items-center gap-1.5 font-medium">
          <span>{t.driver_name}</span>
          {scheme && (
            <span className={`rounded border px-1 py-0 text-[9.5px] font-bold uppercase ${scheme[1]}`}>
              {scheme[0]}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5 font-mono text-[11px] text-muted-foreground">
          <span>{t.driver_code}</span>
          {t.source === "driver_app" && (
            <span className="rounded bg-indigo-50 px-1 py-0 font-sans text-[9.5px] font-semibold text-indigo-700">Driver App</span>
          )}
          {t.source === "driver_reject_proof" && (
            <span className="rounded bg-amber-50 px-1 py-0 font-sans text-[9.5px] font-semibold text-amber-800">Rejected Proof</span>
          )}
        </div>
      </div>
    );
  }],
  vehicle: ["Vehicle", (t) => (
    <div className="max-w-[155px] font-mono text-xs">
      <div className={splitVeh(t.vehicle_no)[0] ? "truncate font-semibold" : "truncate font-sans text-[11px] italic text-muted-foreground"} title={splitVeh(t.vehicle_no)[0] || NOT_RECORDED}>{splitVeh(t.vehicle_no)[0] || NOT_RECORDED}</div>
      <div className="truncate text-[11px] text-muted-foreground" title={splitVeh(t.vehicle_no)[1]}>{splitVeh(t.vehicle_no)[1]}</div>
    </div>
  )],
  city: ["City", (t) => t.city],
  amount: ["Amount", (t) => (
    <div>
      <span className="font-semibold">{inr(t.amount)}</span>
      {Array.isArray(t.group_dates) && t.group_dates.length > 1 && (
        <div className="text-[10px] font-medium text-indigo-700">{t.group_dates.length} days combined</div>
      )}
    </div>
  )],
  utr: ["UTR", (t) => (
    <div>
      <span className="font-mono text-xs">{t.utr || "—"}</span>
      {t.duplicate_utr_flag && (
        <div>
          <span
            data-testid={`txn-dup-badge-${t.id}`}
            className="mt-0.5 inline-block rounded border border-rose-300 bg-rose-50 px-1 py-0 text-[9.5px] font-bold uppercase text-rose-700"
          >
            DUPLICATE UTR
          </span>
        </div>
      )}
    </div>
  )],
  method: ["Method", (t) => t.method],
  thumb: ["Screenshot", (t) => (!t.file_id && t.method === "Razorpay"
    ? <span className="inline-flex items-center gap-1 rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700"><ShieldCheck className="h-3 w-3" />Razorpay</span>
    : <AuthImage fileId={t.file_id} className="h-10 w-8 rounded border" />)],
  icon: ["Screenshot", (t) => (t.file_id
    ? <ImageIcon className="h-4 w-4 text-[var(--r39-green-text)]" />
    : t.method === "Razorpay"
      ? <ShieldCheck className="h-4 w-4 text-emerald-600" title="Verified via Razorpay" />
      : <span className="text-muted-foreground">—</span>)],
  submitted_by: ["Entered by", (t) => t.submitted_by_name],
  submitted_at: ["Submitted", (t) => fmtDateTime(t.submitted_at)],
  verified_by: ["Verified by", (t) => t.verified_by_name || "—"],
  verified_at: ["Verified at", (t) => fmtDateTime(t.verified_at)],
  status: ["Status", (t) => <StatusPill status={t.status} testId={`txn-status-${t.id}`} />],
  reason: ["Rejection reason", (t) => <span className="block max-w-[240px] truncate" title={t.rejection_reason}>{t.rejection_reason || "—"}</span>],
  action: ["Actions", (t, opts) => (
    <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
      {t.status === "pending" && opts?.onQuickApprove && (
        <button
          type="button"
          onClick={(e) => { e.stopPropagation(); opts.onQuickApprove(t); }}
          data-testid={`quick-approve-${t.id}`}
          title="Approve payment"
          className="inline-flex items-center gap-1 rounded border border-emerald-600 bg-emerald-600 px-2 py-1 text-[11px] font-semibold text-white hover:bg-emerald-700"
        >
          <Check className="h-3 w-3" /> Approve
        </button>
      )}
      {t.status === "pending" && opts?.onQuickReject && (
        <button
          type="button"
          onClick={(e) => { e.stopPropagation(); opts.onQuickReject(t); }}
          data-testid={`quick-reject-${t.id}`}
          title="Reject payment"
          className="inline-flex items-center gap-1 rounded border border-rose-300 bg-white px-2 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-50"
        >
          <X className="h-3 w-3" /> Reject
        </button>
      )}
      <button
        type="button"
        onClick={(e) => { e.stopPropagation(); opts?.onRowClick?.(t); }}
        className="rounded border bg-white px-2 py-1 text-[11px] font-semibold text-[#17212B] hover:bg-slate-50"
        data-testid={`review-${t.id}`}
      >
        {t.status === "pending" ? "Review" : "View"}
      </button>
    </div>
  )],
};

export const VERIFY_COLS = ["thumb", "driver", "vehicle", "payment_date", "amount", "utr", "method", "submitted_by", "submitted_at", "status", "action"];
export const HISTORY_COLS = ["payment_date", "amount", "vehicle", "utr", "method", "submitted_by", "submitted_at", "verified_by", "status"];
export const ALL_COLS = ["payment_date", "driver", "vehicle", "amount", "utr", "method", "status", "submitted_by", "verified_by", "submitted_at", "icon"];

const SORT_KEYS = { payment_date: "payment_date", driver: "driver_name", amount: "amount", submitted_at: "submitted_at", verified_at: "verified_at", status: "status" };

export const TransactionsTable = ({ rows, cols = ALL_COLS, onRowClick, onQuickApprove, onQuickReject, testId = "txn-table", empty = "No transactions found", sort, onSort, loading, footer }) => (
  <div className="r-card overflow-hidden" data-testid={testId}>
    <div className="max-h-[64vh] overflow-auto">
    <table className="data-table w-full min-w-[900px] whitespace-nowrap">
      <thead><tr>{cols.map((c) => (sort && SORT_KEYS[c]
        ? <SortTh key={c} k={SORT_KEYS[c]} label={COLS[c][0]} sort={sort} onSort={onSort} className={c === "amount" ? "num" : ""} />
        : <th key={c} className={c === "amount" ? "num" : ""}>{COLS[c][0]}</th>))}</tr></thead>
      <tbody>
        {loading && !rows.length && <SkeletonRows cols={cols.length} />}
        {rows.map((t) => (
          <tr key={t.id} className="clickable" onClick={() => onRowClick?.(t)} data-testid={`${testId}-row-${t.id}`}>
            {cols.map((c) => <td key={c} className={c === "amount" ? "num" : ""}>{COLS[c][1](t, { onRowClick, onQuickApprove, onQuickReject })}</td>)}
          </tr>
        ))}
        {!rows.length && !loading && <tr><td colSpan={cols.length}><EmptyState title={empty} testId={`${testId}-empty`} /></td></tr>}
      </tbody>
    </table>
    </div>
    {footer}
  </div>
);
