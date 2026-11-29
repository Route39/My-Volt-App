import { useEffect, useState, useCallback } from "react";
import { 
  ShieldAlert, 
  CheckCircle2, 
  RefreshCw, 
  Volume2, 
  AlertTriangle, 
  X, 
  Eye, 
  Phone, 
  MapPin, 
  ShieldCheck,
  Clock,
  XCircle,
  MessageSquare
} from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { AuthImage } from "@/components/AuthImage";
import { playAlarmSound } from "@/components/FakeScreenshotNotifier";
import { fmtDateTime } from "@/lib/format";

export default function FakeScreenshotsPage() {
  const [tab, setTab] = useState("pending"); // pending | rejected | resolved | all
  const [alerts, setAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [resolvingId, setResolvingId] = useState(null);
  const [rejectingId, setRejectingId] = useState(null);
  const [previewFid, setPreviewFid] = useState(null);
  const [previewTitle, setPreviewTitle] = useState("");

  // Reject confirmation modal
  const [rejectModalItem, setRejectModalItem] = useState(null);
  const [rejectReason, setRejectReason] = useState("");

  const loadAlerts = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get(`/fake-screenshots?status=${tab === "all" ? "all" : tab}`);
      setAlerts(data.items || []);
    } catch (e) {
      toast.error("Failed to load fake screenshot alerts");
    } finally {
      setLoading(false);
    }
  }, [tab]);

  useEffect(() => {
    loadAlerts();
  }, [loadAlerts]);

  const handleResolve = async (alertId) => {
    setResolvingId(alertId);
    try {
      await api.post(`/fake-screenshots/${alertId}/resolve`);
      toast.success("Alert acknowledged & dismissed ✓");
      if (tab === "pending") {
        setAlerts((prev) => prev.filter((a) => a.id !== alertId));
      } else {
        setAlerts((prev) =>
          prev.map((a) => (a.id === alertId ? { ...a, status: "resolved", resolved_at: new Date().toISOString() } : a))
        );
      }
    } catch (e) {
      toast.error("Could not resolve alert. Please try again.");
    } finally {
      setResolvingId(null);
    }
  };

  const handleConfirmReject = async () => {
    if (!rejectModalItem) return;
    const alertId = rejectModalItem.id;
    setRejectingId(alertId);
    try {
      const { data } = await api.post(`/fake-screenshots/${alertId}/reject`, {
        reason: rejectReason.trim() || "Fake / Duplicate Screenshot Rejected. Do not upload duplicate receipts."
      });
      toast.success("Fake screenshot rejected & warning issued to driver ✓");
      if (tab === "pending") {
        setAlerts((prev) => prev.filter((a) => a.id !== alertId));
      } else {
        setAlerts((prev) =>
          prev.map((a) => (a.id === alertId ? { ...a, status: "rejected", rejection_reason: data.rejection_reason, resolved_at: new Date().toISOString() } : a))
        );
      }
      setRejectModalItem(null);
      setRejectReason("");
    } catch (e) {
      toast.error("Failed to reject screenshot. Please try again.");
    } finally {
      setRejectingId(null);
    }
  };

  return (
    <div className="space-y-6 p-6">
      {/* Header Bar */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between border-b pb-5">
        <div>
          <div className="flex items-center gap-3">
            <div className="grid h-10 w-10 place-items-center rounded-lg bg-red-100 text-red-600 shadow-sm">
              <ShieldAlert className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-xl font-bold tracking-tight text-slate-900 flex items-center gap-2">
                Fake & Duplicate Screenshots
                {tab === "pending" && alerts.length > 0 && (
                  <span className="rounded-full bg-red-600 px-2.5 py-0.5 text-xs font-bold text-white animate-pulse" data-testid="pending-badge-count">
                    {alerts.length} Pending
                  </span>
                )}
              </h1>
              <p className="text-xs text-slate-500">
                Audited log of drivers attempting to submit already used payment receipts or duplicate UTR numbers. Reject fraudulent submissions to warn the driver.
              </p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={playAlarmSound}
            title="Test alarm siren audio"
            className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50 transition-colors"
          >
            <Volume2 className="h-4 w-4 text-red-600" />
            Test Alarm
          </button>
          <button
            type="button"
            onClick={loadAlerts}
            disabled={loading}
            className="flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-slate-800 transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex gap-2 border-b border-slate-200">
        {[
          { key: "pending", label: "Pending Review" },
          { key: "rejected", label: "Rejected / Warned" },
          { key: "resolved", label: "Acknowledged / Dismissed" },
          { key: "all", label: "All Records" },
        ].map((t) => (
          <button
            key={t.key}
            type="button"
            data-testid={`fake-tab-${t.key}`}
            onClick={() => setTab(t.key)}
            className={`relative pb-3 px-3 text-xs font-semibold transition-colors ${
              tab === t.key
                ? "text-red-600 border-b-2 border-red-600"
                : "text-slate-500 hover:text-slate-900"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Main Content Area */}
      {loading ? (
        <div className="flex h-64 items-center justify-center">
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <RefreshCw className="h-5 w-5 animate-spin text-red-600" />
            Loading audit records...
          </div>
        </div>
      ) : alerts.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center shadow-sm">
          <div className="grid h-12 w-12 place-items-center rounded-full bg-green-50 text-green-600 mb-3">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <h3 className="text-base font-bold text-slate-900">
            {tab === "pending" ? "No Fake Screenshot Alerts Pending!" : "No Records Found"}
          </h3>
          <p className="mt-1 text-xs text-slate-500 max-w-sm">
            {tab === "pending"
              ? "All driver payment screenshots are authentic. When a driver attempts to upload a duplicate screenshot or duplicate UTR, it will be automatically blocked and reported here with an alarm."
              : "No historical fake screenshot alerts match this filter."}
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {alerts.map((item) => (
            <div
              key={item.id}
              data-testid={`fake-alert-card-${item.id}`}
              className={`rounded-2xl border bg-white p-5 shadow-sm transition-all hover:shadow-md ${
                item.status === "pending" ? "border-red-300 ring-1 ring-red-100" : "border-slate-200"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                <div className="flex items-center gap-2.5">
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                      item.status === "pending"
                        ? "bg-red-100 text-red-700"
                        : item.status === "rejected"
                        ? "bg-rose-100 text-rose-800"
                        : "bg-emerald-100 text-emerald-800"
                    }`}
                  >
                    {item.status === "pending" ? "🚨 BLOCKED & PENDING REVIEW" : item.status === "rejected" ? "❌ REJECTED & DRIVER WARNED" : "✓ ACKNOWLEDGED"}
                  </span>
                  <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                    {item.id}
                  </span>
                </div>
                <div className="flex items-center gap-1 text-[11px] text-slate-400">
                  <Clock className="h-3.5 w-3.5" />
                  {fmtDateTime(item.created_at)}
                </div>
              </div>

              <div className="mt-4 grid grid-cols-1 gap-6 lg:grid-cols-12">
                {/* Cheating Driver Details (4 cols) */}
                <div className="lg:col-span-4 space-y-2 border-r border-slate-100 pr-4">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    Offending Driver
                  </div>
                  <div className="flex items-start gap-3">
                    <div className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-red-50 font-bold text-red-600">
                      {item.driver_name ? item.driver_name.slice(0, 2).toUpperCase() : "DR"}
                    </div>
                    <div>
                      <h4 className="font-bold text-slate-900 text-sm">{item.driver_name}</h4>
                      <div className="text-xs font-mono font-medium text-red-700">{item.driver_code}</div>
                    </div>
                  </div>

                  <div className="space-y-1 pt-1 text-xs text-slate-600">
                    <div className="flex items-center gap-1.5">
                      <Phone className="h-3.5 w-3.5 text-slate-400" />
                      <a href={`tel:${item.driver_phone}`} className="hover:underline font-mono">
                        {item.driver_phone}
                      </a>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <MapPin className="h-3.5 w-3.5 text-slate-400" />
                      <span>{item.city} {item.vehicle_no && `· ${item.vehicle_no}`}</span>
                    </div>
                  </div>

                  <div className="mt-3 rounded-xl bg-red-50 p-2.5 text-xs border border-red-100">
                    <div className="font-bold text-red-800 flex items-center gap-1">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-red-600" />
                      <span>{item.reason}</span>
                    </div>
                    {item.utr && (
                      <div className="mt-1 font-mono text-[11px] text-slate-700">
                        Detected UTR: <strong className="text-red-700">{item.utr}</strong>
                      </div>
                    )}
                  </div>
                </div>

                {/* Original Valid Source Details (4 cols) */}
                <div className="lg:col-span-4 space-y-2 border-r border-slate-100 pr-4">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    Original Legitimate Source
                  </div>
                  <div className="rounded-xl bg-slate-50 p-3 text-xs space-y-2 border border-slate-200">
                    <div>
                      <span className="text-slate-500">Original Submitter:</span>
                      <div className="font-bold text-slate-900">
                        {item.original_driver_name || "Unknown"}
                        {item.original_driver_code && ` (${item.original_driver_code})`}
                      </div>
                      {item.original_driver_phone && (
                        <div className="text-[11px] font-mono text-slate-500">
                          {item.original_driver_phone}
                        </div>
                      )}
                    </div>
                    {item.original_txn_id && (
                      <div className="pt-1 border-t border-slate-200/60">
                        <span className="text-slate-500">Original Transaction ID:</span>
                        <div className="font-mono font-bold text-slate-800">{item.original_txn_id}</div>
                      </div>
                    )}
                    {item.original_date && (
                      <div className="pt-1 border-t border-slate-200/60">
                        <span className="text-slate-500">Original Payment Date:</span>
                        <div className="font-medium text-slate-800">{item.original_date}</div>
                      </div>
                    )}
                  </div>

                  {item.status === "rejected" && (
                    <div className="text-[11px] text-rose-800 bg-rose-50 p-2.5 rounded-lg border border-rose-200 mt-2 space-y-1">
                      <div className="font-bold flex items-center gap-1">
                        <XCircle className="h-3.5 w-3.5 text-rose-600 shrink-0" />
                        <span>Rejected & Driver Warned</span>
                      </div>
                      <div>Reason: <span className="font-semibold underline">{item.rejection_reason || "Duplicate screenshot rejected"}</span></div>
                      <div className="text-[10px] text-slate-500">Actioned by <strong>{item.resolved_by || "Accounts"}</strong></div>
                    </div>
                  )}

                  {item.status === "resolved" && (
                    <div className="text-[11px] text-emerald-700 bg-emerald-50 p-2 rounded-lg border border-emerald-200 mt-2">
                      Acknowledged by <strong>{item.resolved_by || "Admin"}</strong> at {fmtDateTime(item.resolved_at)}
                    </div>
                  )}
                </div>

                {/* Side-by-Side Visual Comparison & Action (4 cols) */}
                <div className="lg:col-span-4 flex flex-col justify-between">
                  <div>
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-2">
                      Visual Comparison
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      {/* Fake attempted screenshot */}
                      <div className="space-y-1">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-red-600 block">
                          Attempted Fake
                        </span>
                        <div
                          onClick={() => {
                            setPreviewFid(item.fake_file_id);
                            setPreviewTitle(`Attempted Upload by ${item.driver_name}`);
                          }}
                          className="relative h-28 cursor-pointer overflow-hidden rounded-lg border-2 border-red-300 bg-slate-100 group shadow-sm hover:border-red-500 transition-colors"
                        >
                          <AuthImage
                            fileId={item.fake_file_id}
                            className="h-full w-full object-cover transition-transform group-hover:scale-105"
                          />
                          <div className="absolute inset-0 bg-black/30 opacity-0 group-hover:opacity-100 transition-opacity grid place-items-center text-white">
                            <Eye className="h-5 w-5" />
                          </div>
                        </div>
                      </div>

                      {/* Original screenshot */}
                      <div className="space-y-1">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-700 block">
                          Original Valid
                        </span>
                        <div
                          onClick={() => {
                            if (item.original_file_id) {
                              setPreviewFid(item.original_file_id);
                              setPreviewTitle(`Original Valid Receipt (${item.original_driver_name})`);
                            }
                          }}
                          className={`relative h-28 overflow-hidden rounded-lg border border-slate-200 bg-slate-100 group shadow-sm ${
                            item.original_file_id ? "cursor-pointer hover:border-emerald-500" : ""
                          }`}
                        >
                          {item.original_file_id ? (
                            <>
                              <AuthImage
                                fileId={item.original_file_id}
                                className="h-full w-full object-cover transition-transform group-hover:scale-105"
                              />
                              <div className="absolute inset-0 bg-black/30 opacity-0 group-hover:opacity-100 transition-opacity grid place-items-center text-white">
                                <Eye className="h-5 w-5" />
                              </div>
                            </>
                          ) : (
                            <div className="grid h-full place-items-center text-[10px] text-slate-400 p-2 text-center">
                              UTR matched in DB (File archived)
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Actions for Pending Alert */}
                  {item.status === "pending" && (
                    <div className="mt-4 pt-3 border-t border-slate-100 space-y-2">
                      <button
                        type="button"
                        data-testid={`reject-alert-btn-${item.id}`}
                        disabled={rejectingId === item.id || resolvingId === item.id}
                        onClick={() => {
                          setRejectModalItem(item);
                          setRejectReason("Fake / Duplicate Screenshot Rejected. Please upload a genuine payment receipt.");
                        }}
                        className="w-full flex items-center justify-center gap-1.5 rounded-xl bg-red-600 hover:bg-red-700 px-3 py-2 text-xs font-bold text-white shadow transition-colors disabled:opacity-60"
                      >
                        <XCircle className="h-4 w-4" />
                        <span>Reject Screenshot & Warn Driver</span>
                      </button>

                      <button
                        type="button"
                        data-testid={`resolve-alert-btn-${item.id}`}
                        disabled={resolvingId === item.id || rejectingId === item.id}
                        onClick={() => handleResolve(item.id)}
                        className="w-full flex items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 transition-colors disabled:opacity-60"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5 text-slate-500" />
                        <span>{resolvingId === item.id ? "Dismissing..." : "Acknowledge / Dismiss"}</span>
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Reject Confirmation Dialog */}
      {rejectModalItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm" data-testid="reject-alert-dialog">
          <div className="relative max-w-md w-full rounded-2xl bg-white p-6 shadow-2xl space-y-4">
            <div className="flex items-start justify-between border-b pb-3">
              <div className="flex items-center gap-2 text-red-600 font-bold text-base">
                <ShieldAlert className="h-5 w-5" />
                <span>Reject Fake Screenshot</span>
              </div>
              <button
                type="button"
                onClick={() => setRejectModalItem(null)}
                className="rounded-full p-1 text-slate-400 hover:bg-slate-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="text-xs text-slate-600 space-y-1">
              <div>Driver: <strong className="text-slate-900">{rejectModalItem.driver_name} ({rejectModalItem.driver_code})</strong></div>
              <div>Offense: <span className="text-red-700 font-semibold">{rejectModalItem.reason}</span></div>
              <div className="text-[11px] text-slate-500 pt-1">
                This action will mark the screenshot as fraudulent and send an official warning notification to the driver to upload only genuine UPI payment receipts.
              </div>
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-bold text-slate-700 block">Rejection Warning Reason:</label>
              <textarea
                rows={2}
                value={rejectReason}
                onChange={(e) => setRejectReason(e.target.value)}
                placeholder="Enter reason for rejection..."
                className="w-full text-xs p-2.5 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-red-500"
                data-testid="reject-alert-reason-input"
              />
              <div className="flex flex-wrap gap-1.5 pt-1">
                {[
                  "Duplicate screenshot already in system",
                  "Reused receipt from another driver",
                  "Fake / altered UPI screenshot",
                  "Payment amount not credited"
                ].map((r) => (
                  <button
                    key={r}
                    type="button"
                    onClick={() => setRejectReason(r)}
                    className="text-[10px] rounded-full bg-slate-100 px-2 py-0.5 text-slate-700 hover:bg-slate-200 font-medium"
                  >
                    {r}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex gap-2 justify-end pt-2">
              <button
                type="button"
                onClick={() => setRejectModalItem(null)}
                className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={rejectingId === rejectModalItem.id}
                onClick={handleConfirmReject}
                data-testid="confirm-reject-alert-btn"
                className="px-4 py-2 rounded-xl bg-red-600 hover:bg-red-700 text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-60 shadow"
              >
                <XCircle className="h-4 w-4" />
                <span>{rejectingId === rejectModalItem.id ? "Rejecting..." : "Confirm Rejection & Send Warning"}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Lightbox Preview Modal */}
      {previewFid && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
          <div className="relative max-h-[90vh] max-w-2xl w-full rounded-2xl bg-white p-4 shadow-2xl overflow-hidden flex flex-col">
            <div className="flex items-center justify-between border-b pb-3 mb-3">
              <h3 className="font-bold text-slate-900 text-sm">{previewTitle}</h3>
              <button
                type="button"
                onClick={() => setPreviewFid(null)}
                className="rounded-full p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 transition-colors"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="flex-1 overflow-auto max-h-[75vh] flex items-center justify-center bg-slate-950 rounded-xl p-2">
              <AuthImage fileId={previewFid} className="max-h-full max-w-full object-contain rounded-lg" />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
