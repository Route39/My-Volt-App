import { EditTxnDialog } from "@/components/EditTxnDialog";
import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, CalendarDays, Check, X, PencilLine, RotateCcw, Info, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ScreenshotViewer } from "@/components/ScreenshotViewer";
import { AuthImage } from "@/components/AuthImage";
import { StatusPill } from "@/components/StatusPill";
import { PaymentDialog } from "@/components/PaymentDialog";
import { UtrStatusLine, useUtrCheck } from "@/components/UtrCheck";
import { useUser } from "@/context/UserContext";
import { api, errMsg } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtGroupDates, inr } from "@/lib/format";

const Row = ({ label, children, testId }) => (
  <div className="flex items-start justify-between gap-4 py-2">
    <span className="max-w-[50%] shrink-0 text-[13px] text-muted-foreground">{label}</span>
    <span className="min-w-0 break-all text-right text-sm font-medium" data-testid={testId}>{children}</span>
  </div>
);

const AuditTrail = ({ items }) => (
  <section className="rounded-lg border bg-white p-3 sm:p-4">
    <h3 className="mb-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Audit trail</h3>
    <ol className="space-y-3" data-testid="txn-audit-trail">
      {items.map((a) => (
        <li key={a.id} className="border-l-2 pl-3 text-[13px]">
          <div className="font-medium">{a.action}</div>
          {(a.prev || a.new) && <div className="text-xs text-muted-foreground">{a.prev && <span className="line-through">{a.prev}</span>} {a.prev && "→"} {a.new}</div>}
          <div className="text-[11px] text-muted-foreground">{a.user_name} · {fmtDateTime(a.ts)}</div>
        </li>
      ))}
    </ol>
  </section>
);

const RejectDialog = ({ open, onOpenChange, onConfirm, busy }) => {
  const [remarks, setRemarks] = useState("");
  useEffect(() => { if (open) setRemarks(""); }, [open]);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="reject-dialog">
        <DialogHeader>
          <DialogTitle>Reject payment</DialogTitle>
          <DialogDescription>Rejection remarks are required and will be sent to the staff member.</DialogDescription>
        </DialogHeader>
        <Textarea rows={3} value={remarks} onChange={(e) => setRemarks(e.target.value)} placeholder="e.g. UTR not found in bank statement" data-testid="reject-remarks-input" />
        <div className="flex flex-wrap gap-1.5">
          {["UTR not found in bank statement", "Amount does not match screenshot", "Screenshot unclear", "Duplicate entry"].map((r) => (
            <button key={r} type="button" onClick={() => setRemarks(r)} className="rounded-full border px-2.5 py-1 text-xs hover:bg-muted">{r}</button>
          ))}
        </div>
        <div className="flex flex-col-reverse gap-2 w425:flex-row w425:justify-end">
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="destructive" disabled={remarks.trim().length < 3 || busy} onClick={() => onConfirm(remarks.trim())} data-testid="reject-confirm-button">Confirm rejection</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
};

const EditUtrDialog = ({ open, onOpenChange, t, onSave, busy }) => {
  const [utr, setUtr] = useState("");
  const [reason, setReason] = useState("");
  const utrCheck = useUtrCheck(utr, { excludeId: t?.id, enabled: open });

  useEffect(() => {
    if (open) {
      setUtr(t?.utr || "");
      setReason("");
    }
  }, [open, t?.utr]);

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!utr.trim()) return;
    onSave(utr.trim().toUpperCase(), reason.trim());
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="edit-utr-dialog" className="max-h-[94vh] overflow-y-auto sm:max-w-[540px]">
        <DialogHeader>
          <DialogTitle className="text-base tracking-wide">UPDATE UTR / TRANSACTION REF.</DialogTitle>
          <DialogDescription>
            Update the reference number if there was a typo during entry or to match the bank statement.
          </DialogDescription>
        </DialogHeader>
        {t && (
          <div className="grid grid-cols-2 gap-3 rounded-md bg-[var(--surface)] p-3 text-sm sm:grid-cols-4">
            <div><div className="text-[11px] text-muted-foreground">Driver</div><div className="truncate font-medium">{t.driver_name}</div></div>
            <div><div className="text-[11px] text-muted-foreground">Driver ID</div><div className="truncate font-mono text-xs font-medium">{t.driver_code}</div></div>
            <div><div className="text-[11px] text-muted-foreground">{t.group_dates?.length > 1 ? "Dates" : "Date"}</div><div className="font-medium">{fmtGroupDates(t.group_dates, t.payment_date)}</div></div>
            <div><div className="text-[11px] text-muted-foreground">Amount</div><div className="font-medium">{inr(t.group_total || t.amount)}</div></div>
            <div className="col-span-2 sm:col-span-4"><span className="text-[11px] text-muted-foreground">Vehicle </span><span className="font-mono text-xs font-medium">{t.vehicle_id || "None"}{t.vehicle_no ? ` · ${t.vehicle_no}` : ""}</span></div>
          </div>
        )}
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="edit-utr-input">UTR / Transaction ref.</Label>
            <Input
              id="edit-utr-input"
              data-testid="edit-utr-input"
              value={utr}
              onChange={(e) => setUtr(e.target.value.toUpperCase())}
              placeholder="e.g. 432198765012"
              className="h-11 font-mono"
              required
              autoFocus
            />
            <UtrStatusLine utr={utr} status={utrCheck} testId="edit-utr-status" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="edit-utr-reason">Reason for change <span className="text-muted-foreground">(optional)</span></Label>
            <Input
              id="edit-utr-reason"
              data-testid="edit-utr-reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="e.g. Typo in staff entry / Bank statement match"
              className="h-10"
            />
            <div className="flex flex-wrap gap-1.5 pt-1">
              {["Typo in staff entry", "Matched bank statement", "Corrected from screenshot"].map((r) => (
                <button
                  key={r}
                  type="button"
                  onClick={() => setReason(r)}
                  className="rounded-full border px-2.5 py-0.5 text-[11px] text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  {r}
                </button>
              ))}
            </div>
          </div>
          <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row sm:justify-end">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>
              CANCEL
            </Button>
            <Button
              type="submit"
              className="h-10"
              disabled={busy || utrCheck.checking || !utrCheck.valid || utr.trim().toUpperCase() === (t?.utr || "").trim().toUpperCase()}
              data-testid="save-utr-button"
            >
              {busy ? "SAVING…" : "SAVE UTR"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
};

const Actions = ({ t, user, onApprove, onReject, onCorrect, onResubmit, onEditUtr, onEdited, onDelete }) => {
  const canVerify = ["accounts", "admin"].includes(user.role) && t.status === "pending";
  const canEdit = ["staff", "accounts", "admin"].includes(user.role);
  const own = t.submitted_by === user.id || t.last_modified_by === user.id;
  const selfBlock = false;
  return (
    <div className="space-y-2">
      {canVerify && selfBlock && <div className="flex gap-2 rounded-md bg-muted p-3 text-xs"><Info className="h-4 w-4 shrink-0" />You entered this payment, so another person must verify it.</div>}
      {canVerify && (
        <div className="grid grid-cols-1 gap-2 w425:grid-cols-2">
          <Button disabled={selfBlock} onClick={onApprove} className="h-11 bg-[var(--r39-green)] hover:bg-[var(--r39-green-hover)]" data-testid="approve-payment-button"><Check className="mr-1.5 h-4 w-4" />APPROVE PAYMENT</Button>
          <Button disabled={selfBlock} variant="outline" onClick={onReject} className="h-11 border-[#9F1239] text-[#9F1239] hover:bg-[#FFF1F2] hover:text-[#881337]" data-testid="reject-payment-button"><X className="mr-1.5 h-4 w-4" />REJECT PAYMENT</Button>
        </div>
      )}
      {canEdit && (
        <Button variant="outline" className="w-full" onClick={onEditUtr} data-testid="edit-utr-button">
          <PencilLine className="mr-1.5 h-4 w-4" />Edit UTR Number
        </Button>
      )}
      {canEdit && <EditTxnDialog t={t} onSaved={onEdited} />}
      {t.status === "rejected" && (user.role === "admin" || own) && (
        <Button className="w-full" onClick={onResubmit} data-testid="resubmit-payment-button"><RotateCcw className="mr-1.5 h-4 w-4" />Correct & Resubmit</Button>
      )}
      {canEdit && t.status !== "rejected" && (
        <Button variant="outline" className="w-full" onClick={onCorrect} data-testid="admin-correct-button"><PencilLine className="mr-1.5 h-4 w-4" />Authorised correction</Button>
      )}
      {canEdit && (
        <Button
          variant="outline"
          className="w-full border-red-200 text-red-600 hover:bg-red-50 hover:text-red-700"
          onClick={onDelete}
          data-testid="delete-payment-btn"
        >
          <Trash2 className="mr-1.5 h-4 w-4" />Delete Wrong Entry
        </Button>
      )}
    </div>
  );
};

export default function TransactionDetailPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const { user } = useUser();
  const [t, setT] = useState(null);
  const [confirm, setConfirm] = useState(false);
  const [reject, setReject] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [edit, setEdit] = useState(null);
  const [editUtr, setEditUtr] = useState(false);
  const [busy, setBusy] = useState(false);
  const [zoomPlat, setZoomPlat] = useState(null);
  const [notFound, setNotFound] = useState(false);

  const load = useCallback(() => {
    setNotFound(false);
    return api.get(`/transactions/${id}`)
      .then((r) => setT(r.data))
      .catch((e) => {
        if (e?.response?.status === 404) { setT(null); setNotFound(true); }
        else toast.error(errMsg(e));
      });
  }, [id]);
  useEffect(() => { load(); }, [load]);

  const [navCtx, setNavCtx] = useState(null);
  useEffect(() => { api.get("/user/state/txnNav").then((r) => setNavCtx(r.data?.value || null)).catch(() => {}); }, [id]);
  const navIds = navCtx?.ids || [];
  const navIdsKey = navIds.join(",");
  const navIdx = navIds.indexOf(id);
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      const el = document.activeElement;
      if (el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))) return;
      if (document.querySelector('[role="dialog"]')) return;
      if (navIdx < 0) {
        e.preventDefault();
        api.get("/user/state/txnNav").then((r) => {
          const c = r.data?.value || null; const ids = c?.ids || []; const i = ids.indexOf(id);
          if (i < 0) { toast("Open from a list to use ← / →"); return; }
          setNavCtx(c);
          const j = e.key === "ArrowRight" ? i + 1 : i - 1;
          if (j < 0 || j >= ids.length) { toast("No more transactions"); return; }
          nav(`/transactions/${ids[j]}`);
        }).catch(() => toast("Open from a list to use ← / →"));
        return;
      }
      const ni = e.key === "ArrowRight" ? navIdx + 1 : navIdx - 1;
      if (ni < 0 || ni >= navIds.length) {
        e.preventDefault();
        const np = (navCtx?.page || 1) + (ni < 0 ? -1 : 1);
        if (!navCtx?.params || np < 1 || (np - 1) * navCtx.page_size >= (navCtx.total || 0)) { toast("No more transactions"); return; }
        api.get("/transactions", { params: { ...navCtx.params, page: np, page_size: navCtx.page_size } }).then((r) => {
          const ids = (r.data?.items || []).map((x) => x.id);
          if (!ids.length) { toast("No more transactions"); return; }
          const ctx = { ...navCtx, ids, page: np, total: r.data.total };
          setNavCtx(ctx);
          api.put("/user/state/txnNav", { value: ctx }).catch(() => {});
          nav(`/transactions/${ni < 0 ? ids[ids.length - 1] : ids[0]}`);
        }).catch(() => toast("No more transactions"));
        return;
      }
      e.preventDefault();
      nav(`/transactions/${navIds[ni]}`);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [navIdx, navIdsKey, nav, navCtx, id]);

  const act = async (path, body, msg) => {
    setBusy(true);
    try {
      const { data } = await api.post(`/transactions/${id}/${path}`, body);
      setT(data);
      toast.success(msg);
      setConfirm(false);
      setReject(false);
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  const handleSaveUtr = async (newUtr, reason) => {
    setBusy(true);
    try {
      const { data } = await api.put(`/transactions/${id}/utr`, { utr: newUtr, reason });
      setT(data);
      toast.success(`UTR updated to ${newUtr}`);
      setEditUtr(false);
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    setBusy(true);
    try {
      await api.delete(`/transactions/${id}`);
      toast.success("Collection report deleted successfully");
      nav(-1);
    } catch (e) {
      toast.error(errMsg(e) || "Failed to delete collection report");
    } finally {
      setBusy(false);
      setDeleteOpen(false);
    }
  };

  if (notFound) {
    return (
      <div className="grid min-h-[50vh] place-items-center text-center fade-up" data-testid="txn-not-found">
        <div className="max-w-sm space-y-3">
          <Info className="mx-auto h-8 w-8 text-muted-foreground" />
          <h2 className="text-lg font-semibold">Transaction not available</h2>
          <p className="text-sm text-muted-foreground">
            Payment <span className="font-mono">{id}</span> no longer exists. It may have been deleted as a wrong entry or removed test data.
          </p>
          <div className="flex justify-center gap-2">
            <Button variant="outline" onClick={() => nav(-1)} data-testid="txn-not-found-back"><ArrowLeft className="mr-1 h-4 w-4" />Back</Button>
            <Button onClick={() => nav("/verification")} data-testid="txn-not-found-verification">Go to Verification</Button>
          </div>
        </div>
      </div>
    );
  }
  if (!t) return null;
  const d = t.driver;
  const isCombined = Boolean(t.group_id && ((t.group_dates?.length || 0) > 1 || (t.group_txns?.length || 0) > 1));
  const displayAmount = isCombined ? (t.group_total || t.amount) : t.amount;
  return (
    <div className="space-y-4 fade-up">
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="ghost" size="sm" onClick={() => nav(-1)} data-testid="txn-back-button"><ArrowLeft className="mr-1 h-4 w-4" />Back</Button>
        <span className="font-mono text-sm text-muted-foreground" data-testid="txn-id">{t.id}</span>
        <StatusPill status={t.status} testId="txn-detail-status" />
        <Button variant="outline" size="sm" className="ml-auto" onClick={() => nav(`/calendar?driver=${t.driver_id}&month=${t.payment_date.slice(0, 7)}`)} data-testid="txn-open-calendar">
          <CalendarDays className="mr-1.5 h-4 w-4" />Open calendar
        </Button>
      </div>
      <div className="grid gap-4 lg:grid-cols-[1.15fr_1fr] w1600:grid-cols-[1.3fr_1fr]">
        <div className="space-y-4">
          <ScreenshotViewer fileId={t.file_id} filename={`${t.id}_${t.utr}.png`} method={t.method} razorpayPaymentId={t.razorpay_payment_id || t.utr} razorpayOrderId={t.razorpay_order_id} />
          {t.platform_screenshots && Object.keys(t.platform_screenshots).length > 0 && (
            <section className="rounded-lg border bg-white p-3 sm:p-4" data-testid="txn-platform-screenshots">
              <h3 className="mb-2.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                Ride Platform Earnings Screenshots (Rapido / Ola / Uber)
              </h3>
              <div className="grid grid-cols-3 gap-2.5">
                {["rapido", "ola", "uber"].map((plat) =>
                  t.platform_screenshots[plat] ? (
                    <button
                      key={plat}
                      type="button"
                      onClick={() => setZoomPlat({ label: plat.charAt(0).toUpperCase() + plat.slice(1), fileId: t.platform_screenshots[plat] })}
                      data-testid={`txn-platform-${plat}`}
                      className="rounded-lg border bg-slate-50 p-1.5 text-left hover:border-slate-400 transition-colors"
                    >
                      <AuthImage fileId={t.platform_screenshots[plat]} className="h-28 w-full rounded object-cover bg-white" />
                      <div className="mt-1.5 text-center text-xs font-bold capitalize text-slate-800">{plat}</div>
                    </button>
                  ) : null
                )}
              </div>
            </section>
          )}
        </div>
        <div className="space-y-4">
          <section className="rounded-lg border bg-white p-3 sm:p-4">
            <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <h2 className="text-lg font-semibold" data-testid="txn-driver-name">{t.driver_name}</h2>
              <div className="flex items-center gap-2">
                {isCombined && (
                  <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700" data-testid="txn-combined-pill">
                    Combined · {t.group_dates?.length || t.group_txns?.length} days
                  </span>
                )}
                <span className="text-xl font-semibold tracking-tight sm:text-2xl" data-testid="txn-amount">{inr(displayAmount)}</span>
              </div>
            </div>
            <div className="divide-y">
              <Row label="Driver ID" testId="txn-driver-code"><span className="font-mono">{t.driver_code}</span></Row>
              <Row label="Mobile"><span className="font-mono">{d?.mobile}</span></Row>
              <Row label="Vehicle ID (this payment)" testId="txn-vehicle-id">
                {t.vehicle_id ? <span className="font-mono">{t.vehicle_id}</span> : <span className="italic text-muted-foreground">Vehicle ID not recorded</span>}
              </Row>
              <Row label="Vehicle reg. (this payment)" testId="txn-vehicle-reg"><span className="font-mono">{t.vehicle_no}</span></Row>
              {t.vehicle?.vin && <Row label="Vehicle VIN"><span className="font-mono">{t.vehicle.vin}</span></Row>}
              {t.vehicle?.rental_ends && <Row label="Rental ends"><span className="font-mono">{t.vehicle.rental_ends}</span></Row>}
              {d && d.current_vehicle_id !== t.vehicle_id && <Row label="Driver's current vehicle"><span className="font-mono text-muted-foreground">{d.current_vehicle_id || "none"}</span></Row>}
              <Row label="City">{t.city}</Row>
              <Row label="Joining date">{fmtDate(d?.joining_date)}</Row>
              <Row label={isCombined ? "Payment dates" : "Payment date"} testId="txn-payment-date">{fmtGroupDates(t.group_dates, t.payment_date)}</Row>
              {isCombined && t.group_txns?.length > 1 && (
                <Row label="Combined breakdown" testId="txn-combined-breakdown">
                  <div className="space-y-0.5 text-xs text-muted-foreground">
                    <div>
                      {t.group_txns.length <= 4
                        ? t.group_txns.map((s) => `${fmtDate(s.payment_date)} (${inr(s.amount)})`).join(" · ")
                        : `${t.group_txns.length} dates totalling ${inr(displayAmount)}`}
                    </div>
                    <div className="text-[11px] font-medium text-indigo-700">Approving or rejecting updates all {t.group_txns.length} dates together</div>
                  </div>
                </Row>
              )}
              {(t.payment_type === "commission" || d?.payment_type === "commission") ? (
                <Row label="Payment plan">Commission Basis ({d?.commission_pct || 50}% / {100 - (d?.commission_pct || 50)}%)</Row>
              ) : (t.payment_type === "salary" || d?.payment_type === "salary") ? (
                <Row label="Payment plan">Salary Basis{d?.salary ? ` (${inr(d.salary)}/mo)` : ""}</Row>
              ) : (
                t.payment_type === "vehicle_issue" ? (
                  <Row label="Payment type"><span className="rounded bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-700">Vehicle Issue charge</span> <span className="ml-1 text-xs text-muted-foreground">(not rent)</span></Row>
                ) : (
                  <Row label="Daily rent">{inr(d?.daily_rent)}{d && !isCombined && t.amount < d.daily_rent && <span className="ml-2 text-xs text-[oklch(0.44_0.1_245)]">(partial)</span>}</Row>
                )
              )}
              <Row label="UTR / Payment ID" testId="txn-utr">
                <div className="flex items-center justify-end gap-2">
                  <span className="font-mono">{t.utr}</span>
                  {["staff", "accounts", "admin"].includes(user?.role) && (
                    <button
                      type="button"
                      onClick={() => setEditUtr(true)}
                      className="inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
                      data-testid="row-edit-utr-btn"
                      title="Edit UTR reference"
                    >
                      <PencilLine className="h-3 w-3" />
                      Edit
                    </button>
                  )}
                </div>
              </Row>
              {t.razorpay_order_id && <Row label="Razorpay Order ID"><span className="font-mono">{t.razorpay_order_id}</span></Row>}
              <Row label="Payment method">{t.method}{t.is_split ? " · split" : ""}</Row>
              <Row label="Entered by">{t.submitted_by_name}</Row>
              <Row label="Entry time">{fmtDateTime(t.submitted_at)}</Row>
              {t.verified_by_name && <Row label={t.status === "rejected" ? "Rejected by" : "Verified by"} testId="txn-verified-by">{t.verified_by_name} · {fmtDateTime(t.verified_at)}</Row>}
              <Row label="Remarks">{t.remarks || "—"}</Row>
            </div>
            {t.status === "rejected" && <div className="st-rejected st-pill mt-3 rounded-md p-3 text-sm" data-testid="txn-rejection-reason"><b>Rejection reason:</b> {t.rejection_reason}</div>}
          </section>
          <Actions
            onEdited={(d) => { setT(d); toast.success("Payment updated"); }}
            t={t}
            user={user}
            onApprove={() => setConfirm(true)}
            onReject={() => setReject(true)}
            onCorrect={() => setEdit("correct")}
            onResubmit={() => setEdit("resubmit")}
            onEditUtr={() => setEditUtr(true)}
            onDelete={() => setDeleteOpen(true)}
          />
          <AuditTrail items={t.audit} />
        </div>
      </div>
      <AlertDialog open={confirm} onOpenChange={setConfirm}>
        <AlertDialogContent data-testid="approve-confirm-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Approve {inr(displayAmount)}{isCombined ? ` (${t.group_dates?.length || t.group_txns?.length} days combined)` : ""}?</AlertDialogTitle>
            <AlertDialogDescription>Are you sure you have verified the payment screenshot and transaction reference?</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="approve-cancel-button">Cancel</AlertDialogCancel>
            <AlertDialogAction disabled={busy} className="bg-[var(--r39-green)] hover:bg-[var(--r39-green-hover)]" data-testid="approve-confirm-button"
              onClick={(e) => { e.preventDefault(); act("approve", {}, "Payment verified"); }}>Yes, approve</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <AlertDialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <AlertDialogContent data-testid="delete-confirm-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Delete Collection Entry?</AlertDialogTitle>
            <AlertDialogDescription>
              Are you sure you want to delete this collection entry of {inr(displayAmount)}{isCombined ? ` (${t.group_dates?.length || t.group_txns?.length} days combined)` : ""} for driver {t.driver_name}? This action cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="delete-cancel-button">Cancel</AlertDialogCancel>
            <AlertDialogAction
              disabled={busy}
              className="bg-red-600 hover:bg-red-700 text-white"
              data-testid="confirm-delete-button"
              onClick={(e) => { e.preventDefault(); handleDelete(); }}
            >
              {busy ? "Deleting…" : "Yes, delete entry"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <RejectDialog open={reject} onOpenChange={setReject} busy={busy} onConfirm={(remarks) => act("reject", { remarks }, "Payment rejected — staff notified")} />
      <EditUtrDialog open={editUtr} onOpenChange={setEditUtr} t={t} onSave={handleSaveUtr} busy={busy} />
      <PaymentDialog open={!!edit} onOpenChange={(o) => !o && setEdit(null)} mode={edit} driver={d} date={t.payment_date} txn={t} onDone={load} />
      <Dialog open={!!zoomPlat} onOpenChange={(o) => !o && setZoomPlat(null)}>
        <DialogContent className="sm:max-w-[540px]" data-testid="platform-screenshot-zoom-dialog">
          <DialogHeader>
            <DialogTitle>{zoomPlat?.label} Earnings Screenshot</DialogTitle>
            <DialogDescription>Uploaded by driver with Commission payment ({t.driver_name})</DialogDescription>
          </DialogHeader>
          {zoomPlat?.fileId && (
            <div className="flex justify-center bg-slate-50 rounded-lg p-2">
              <AuthImage fileId={zoomPlat.fileId} className="max-h-[70vh] w-auto rounded object-contain" />
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
