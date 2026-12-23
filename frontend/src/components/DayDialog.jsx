import { useNavigate } from "react-router-dom";
import { Plus, RotateCcw, ExternalLink, Trash2, Pencil } from "lucide-react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { AuthImage } from "@/components/AuthImage";
import { StatusPill } from "@/components/StatusPill";
import { ChangeHistory } from "@/components/ChangeHistory";
import { useUser } from "@/context/UserContext";
import { fmtDate, fmtGroupDates, inr } from "@/lib/format";

export const DayDialog = ({ open, onOpenChange, day, driverId, onAddSplit, onResubmit, onEdit, onRemoveStatus, onDelete }) => {
  const nav = useNavigate();
  const { user, hasRole } = useUser();
  if (!day) return null;
  const canSubmit = hasRole("staff", "accounts", "admin");
  const ds = day.day_status;

  const handleDelete = async (t) => {
    const isCmb = t.group_id && (t.group_dates?.length || 0) > 1;
    const amtLabel = inr(isCmb ? (t.group_total || t.amount) : t.amount);
    if (!window.confirm(`Are you sure you want to delete this ${isCmb ? `${t.group_dates.length}-day combined ` : ""}payment of ${amtLabel} (ID: ${t.id})? This will remove the entry from the calendar.`)) {
      return;
    }
    try {
      const { api } = await import("@/lib/api");
      const { toast } = await import("sonner");
      await api.delete(`/transactions/${t.id}`);
      toast.success("Payment deleted successfully");
      if (onDelete) onDelete(t.id);
      onOpenChange(false);
    } catch (err) {
      const { toast } = await import("sonner");
      const { errMsg } = await import("@/lib/api");
      toast.error(errMsg(err) || "Failed to delete payment");
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] w-[calc(100%-24px)] overflow-y-auto sm:max-w-[520px]" data-testid="day-dialog">
        <DialogHeader>
          <DialogTitle className="text-base">{day.txns.length ? `Payments on ${fmtDate(day.date)}` : `Day Status · ${fmtDate(day.date)}`}</DialogTitle>
          <DialogDescription>
            {day.txns.length ? `${day.txns.length} payment${day.txns.length !== 1 ? "s" : ""} recorded for this date` : "Closed without rent"}
          </DialogDescription>
        </DialogHeader>
        {day.status === "inactive" && (
          <div className="rounded-md border p-3 text-sm">{day.reason || "Inactive"}</div>
        )}
        {ds && (
          <div className="rounded-md border p-3" data-testid="day-status-summary">
            <div className="flex items-center justify-between gap-2">
              <StatusPill status={ds.type} testId="day-status-pill" />
              {ds.no_ride && <span className="text-xs font-medium text-muted-foreground">₹0 rent (No ride)</span>}
            </div>
            {ds.type === "ev_issue" && (
              <div className="mt-1.5 text-xs text-muted-foreground">
                Replacement vehicle: <b>{ds.replacement_given ? `Yes${ds.replacement_vehicle_id ? ` (${ds.replacement_vehicle_id})` : ""}` : "No (Did not ride)"}</b>
              </div>
            )}
            <div className="mt-1 text-sm">{ds.reason}</div>
            {ds.marked_by_name && <div className="mt-1 text-xs text-muted-foreground">Marked by {ds.marked_by_name}</div>}
            {canSubmit && onRemoveStatus && (
              <div className="mt-3">
                <Button size="sm" variant="outline" onClick={() => onRemoveStatus(day)} data-testid="day-remove-status-button">
                  <Trash2 className="mr-1.5 h-3.5 w-3.5" />Remove status
                </Button>
              </div>
            )}
          </div>
        )}
        <div className="space-y-2">
          {day.txns.map((t) => (
            <div key={t.id} className="rounded-md border p-3" data-testid={`day-txn-${t.id}`}>
              <div className="flex items-start gap-3">
                {t.file_id && (
                  <button type="button" onClick={() => nav(`/transactions/${t.id}`)} className="shrink-0" title="View payment receipt">
                    <AuthImage fileId={t.file_id} className="h-14 w-11 rounded border" />
                  </button>
                )}
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <div className="text-base font-semibold">
                        {inr(t.group_id && t.group_dates?.length > 1 ? (t.group_total || t.amount) : t.amount)}
                      </div>
                      {t.payment_type === "commission" && (
                        <span className="rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-[10px] font-bold text-blue-700">
                          Commission
                        </span>
                      )}
                      {t.payment_type === "salary" && (
                        <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                          Salary
                        </span>
                      )}
                      {t.group_id && t.group_dates?.length > 1 && (
                        <span
                          data-testid={`day-txn-combined-${t.id}`}
                          className="rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-bold text-indigo-700"
                        >
                          Combined · {t.group_dates.length} days ({fmtGroupDates(t.group_dates, day.date)})
                        </span>
                      )}
                    </div>
                    <StatusPill status={t.status} testId={`day-txn-status-${t.id}`} />
                  </div>
                  {t.group_id && t.group_dates?.length > 1 && (
                    <div className="mt-0.5 text-[11px] font-medium text-indigo-700">
                      Covers {fmtGroupDates(t.group_dates, day.date)} ({inr(t.amount)} allocated to this date)
                    </div>
                  )}
                  <div className="mt-1 break-all font-mono text-xs text-muted-foreground">{t.id} · UTR {t.utr} · {t.method}{t.is_split ? " · split" : ""}</div>
                  <div className="break-all font-mono text-xs text-muted-foreground" data-testid={`day-txn-vehicle-${t.id}`}>Vehicle {t.vehicle_id || "ID not recorded"} · {t.vehicle_no}</div>
                  <div className="text-xs text-muted-foreground">
                    Entered by {t.submitted_by_name}
                    {t.verified_by_name ? ` · Verified by ${t.verified_by_name}` : ""}
                  </div>
                </div>
              </div>
              {t.platform_screenshots && Object.keys(t.platform_screenshots).length > 0 && (
                <div className="mt-2.5 pt-2 border-t flex flex-wrap items-center gap-2" data-testid={`day-txn-platforms-${t.id}`}>
                  <span className="text-[11px] font-semibold text-muted-foreground">Ride Screenshots:</span>
                  {["rapido", "ola", "uber"].map((plat) =>
                    t.platform_screenshots[plat] ? (
                      <button
                        key={plat}
                        type="button"
                        onClick={() => nav(`/transactions/${t.id}`)}
                        data-testid={`day-txn-platform-${t.id}-${plat}`}
                        className="inline-flex items-center gap-1.5 rounded border bg-slate-50 px-2 py-1 text-[11px] font-semibold capitalize hover:bg-slate-100"
                        title={`View ${plat} screenshot`}
                      >
                        <AuthImage fileId={t.platform_screenshots[plat]} className="h-6 w-6 rounded object-cover" />
                        <span>{plat}</span>
                      </button>
                    ) : null
                  )}
                </div>
              )}
              {t.status === "pending" && <div className="mt-1 text-xs font-medium text-[oklch(0.46_0.12_50)]">Pending Accounts Verification</div>}
              {t.status === "rejected" && <div className="st-rejected st-pill mt-2 rounded p-2 text-xs"><b>Reason:</b> {t.rejection_reason}</div>}
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" variant="outline" onClick={() => nav(`/transactions/${t.id}`)} data-testid={`day-txn-view-${t.id}`}>
                  <ExternalLink className="mr-1.5 h-3.5 w-3.5" />View details
                </Button>
                {canSubmit && onEdit && (
                  <Button size="sm" variant="outline" onClick={() => onEdit(t)} data-testid={`day-txn-edit-${t.id}`}>
                    <Pencil className="mr-1.5 h-3.5 w-3.5" />Edit
                  </Button>
                )}
                {t.status === "rejected" && (user.role === "admin" || t.submitted_by === user.id) && (
                  <Button size="sm" onClick={() => onResubmit(t)} data-testid={`day-txn-resubmit-${t.id}`}>
                    <RotateCcw className="mr-1.5 h-3.5 w-3.5" />Correct & Resubmit
                  </Button>
                )}
                {canSubmit && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="border-red-200 text-red-600 hover:bg-red-50 hover:text-red-700"
                    onClick={() => handleDelete(t)}
                    data-testid={`day-txn-delete-${t.id}`}
                  >
                    <Trash2 className="mr-1.5 h-3.5 w-3.5" />Delete
                  </Button>
                )}
              </div>
            </div>
          ))}
        </div>
        {canSubmit && !ds?.no_ride && day.status !== "inactive" && (
          <Button variant="outline" className="w-full sm:w-auto" onClick={onAddSplit} data-testid="day-add-split-button">
            <Plus className="mr-1.5 h-4 w-4" />Add split payment for this date
          </Button>
        )}
        <ChangeHistory driverId={driverId} date={day.date} inactive={day.status === "inactive"} />
      </DialogContent>
    </Dialog>
  );
};
