import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { X, Trash2 } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, errMsg } from "@/lib/api";
import { useUser } from "@/context/UserContext";
import { loadDriverCodes } from "@/lib/driverCodes";
import { VehicleSelect, useVehicles, invalidateVehiclesCache } from "@/components/Vehicles";
import { fmtDate, fmtDateTime, inr, todayIso, FLEET_CITIES, normalizeCity } from "@/lib/format";

const EMPTY = { name: "", mobile: "", city: "Bangalore", joining_date: "", handover_date: "", rent_start_date: "", relieving_date: "", relieving_reason: "", rejoin_date: "", payment_type: "rent", daily_rent: "", salary: "", commission_pct: "50", driver_code: "", status: "Active", current_vehicle_id: "", supervisor_id: "" };

const F = ({ label, children }) => <div className="space-y-1"><Label className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{label}</Label>{children}</div>;

const RENT_PRESETS = ["850", "750", "700", "650", "600"];

export const DriverFormDialog = ({ open, onOpenChange, driver, onSaved }) => {
  const { hasRole } = useUser();
  const isAdmin = hasRole("admin");
  const vehicles = useVehicles(open);
  const [f, setF] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [showRejoin, setShowRejoin] = useState(false);
  const [staff, setStaff] = useState([]);
  useEffect(() => { if (open) api.get("/users/staff").then(({ data }) => setStaff(data || [])).catch(() => setStaff([])); }, [open]);

  const [showRelievingDetails, setShowRelievingDetails] = useState(false);
  const initKeyRef = useRef("");

  useEffect(() => {
    if (!open) {
      initKeyRef.current = "";
      return;
    }
    const key = driver?.id || "__new__";
    if (initKeyRef.current === key) return;
    initKeyRef.current = key;
    const today = todayIso();
    setF(
      driver
        ? {
            name: driver.name || "",
            mobile: driver.mobile || "",
            city: driver.city || "Bangalore",
            joining_date: driver.joining_date || "",
            handover_date: driver.handover_date || driver.joining_date || "",
            rent_start_date: driver.rent_start_date || driver.handover_date || driver.joining_date || "",
            relieving_date: driver.relieving_date || "",
            relieving_reason: driver.relieving_reason || "",
            rejoin_date: driver.rejoin_date || "",
            payment_type: driver.payment_type || "rent",
            daily_rent: driver.daily_rent !== undefined && driver.daily_rent !== null ? String(driver.daily_rent) : "",
            salary: driver.salary !== undefined && driver.salary !== null ? String(driver.salary) : "",
            commission_pct: driver.commission_pct !== undefined && driver.commission_pct !== null ? String(driver.commission_pct) : "50",
            driver_code: driver.driver_code || "",
            status: driver.status || "Active",
            current_vehicle_id: driver.current_vehicle_id || "", supervisor_id: driver.supervisor_id || "",
          }
        : { ...EMPTY, joining_date: today, handover_date: today, rent_start_date: today, payment_type: "rent", daily_rent: "850", current_vehicle_id: "" }
    );
    setShowRejoin(Boolean(driver?.rejoin_date));
    setShowRelievingDetails(Boolean(driver?.relieving_date || driver?.relieving_reason || driver?.status === "Inactive"));
    setConfirmDelete(false);
  }, [open, driver?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const UPPER_KEYS = ["name", "driver_code", "vehicle_no"];
  const set = (k) => (e) => {
    const raw = e?.target ? e.target.value : e;
    const val = UPPER_KEYS.includes(k) && typeof raw === "string" ? raw.toUpperCase() : raw;
    if (k === "status" && val === "Inactive") {
      setShowRelievingDetails(true);
    } else if (k === "status" && val === "Active" && driver?.status === "Inactive") {
      setShowRejoin(true);
    } else if (k === "relieving_date" && val) {
      setShowRelievingDetails(true);
    } else if (k === "rejoin_date" && val) {
      setShowRejoin(true);
    }
    setF((prev) => {
      if (k === "status" && val === "Inactive") {
        return { ...prev, status: val, relieving_date: prev.relieving_date || todayIso() };
      }
      if (k === "status" && val === "Active" && driver?.status === "Inactive") {
        return { ...prev, status: val, rejoin_date: prev.rejoin_date || todayIso() };
      }
      return { ...prev, [k]: val };
    });
  };
  const onSchemeChange = (val) => {
    setF((prev) => ({
      ...prev,
      payment_type: val,
      daily_rent: val === "rent" && (!prev.daily_rent || Number(prev.daily_rent) <= 0) ? "850" : prev.daily_rent,
    }));
  };
  const onJoiningChange = (e) => {
    const val = e.target.value;
    setF((prev) => {
      const next = { ...prev, joining_date: val };
      if (!prev.handover_date || prev.handover_date === prev.joining_date) next.handover_date = val;
      if (!prev.rent_start_date || prev.rent_start_date === prev.joining_date || prev.rent_start_date === prev.handover_date) {
        next.rent_start_date = val;
      }
      return next;
    });
  };

  const save = async (e) => {
    e.preventDefault();
    if (f.payment_type === "rent" && (!Number(f.daily_rent) || Number(f.daily_rent) <= 0)) {
      toast.error("Enter a valid daily rent amount greater than ₹0");
      return;
    }
    const isActivatingFromInactive = driver?.status === "Inactive" && f.status === "Active";
    if ((f.relieving_date || f.status === "Inactive") && !isActivatingFromInactive) {
      if (!f.relieving_reason?.trim() || f.relieving_reason.trim().length < 2) {
        toast.error("Relieving reason is required when marking a driver Inactive or entering a relieving date");
        return;
      }
      if (f.relieving_date && f.status !== "Inactive") {
        toast.error("Mark this driver as Inactive before saving with a relieving date");
        return;
      }
    }
    if (driver?.status === "Inactive" && f.rejoin_date) {
      if (f.status !== "Active") {
        toast.error("Change status to Active before saving with a rejoin date");
        return;
      }
      const relRef = f.relieving_date || driver?.relieving_date;
      if (relRef && f.rejoin_date < relRef) {
        toast.error("Rejoin date cannot be earlier than relieving date");
        return;
      }
    }
    setBusy(true);
    const effRelDate = isActivatingFromInactive
      ? (f.relieving_date || null)
      : (f.relieving_date || (f.status === "Inactive" ? todayIso() : null));
    const body = {
      name: f.name.trim(),
      mobile: f.mobile.trim(),
      city: f.city,
      joining_date: f.joining_date || null,
      handover_date: f.handover_date || f.joining_date || null,
      rent_start_date: f.rent_start_date || f.handover_date || f.joining_date || null,
      relieving_date: effRelDate,
      relieving_reason: effRelDate ? (f.relieving_reason || "").trim() || null : null,
      rejoin_date: f.rejoin_date || null,
      payment_type: f.payment_type || "rent",
      daily_rent: f.payment_type === "rent" ? (Number(f.daily_rent) || 0) : 0,
      salary: f.payment_type === "salary" ? (Number(f.salary) || 0) : null,
      commission_pct: f.payment_type === "commission" ? (Number(f.commission_pct) || 50) : null,
      status: f.status || "Active",
      current_vehicle_id: f.current_vehicle_id || null, supervisor_id: f.supervisor_id || null,
    };
    ["id", "summary", "adjustments", "created_at", "current_vehicle", "assignments", "vehicle_no", "package"].forEach((k) => delete body[k]);
    if (driver) {
      body.driver_code = f.driver_code.trim().toUpperCase() || null;
    } else {
      body.driver_code = f.driver_code.trim() || null;
    }
    try {
      if (driver) await api.put(`/drivers/${driver.id}`, body);
      else await api.post("/drivers", body);
      invalidateVehiclesCache();
      loadDriverCodes(true);
      toast.success(driver ? "Driver updated" : "Driver added");
      onOpenChange(false);
      onSaved();
    } catch (e2) {
      toast.error(errMsg(e2));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[94vh] overflow-y-auto sm:max-w-[560px]" data-testid="driver-form-dialog">
        <DialogHeader>
          <DialogTitle>{driver ? `Edit Driver · ${driver.name}` : "Add Driver"}</DialogTitle>
          <DialogDescription>Driver information is saved directly to the database.</DialogDescription>
        </DialogHeader>
        <form onSubmit={save} className="space-y-4">
          <div className="grid gap-3.5 sm:grid-cols-2">
            {driver ? (
              <F label="DRIVER ID">
                <Input
                  value={f.driver_code}
                  onChange={set("driver_code")}
                  placeholder="Auto by joining date (clear for auto)"
                  className="font-mono uppercase"
                  data-testid="driver-form-code-edit"
                />
                <p className="text-[11px] text-muted-foreground leading-tight">
                  Auto-ordered by Joining Date unless overridden.
                </p>
              </F>
            ) : (
              <F label="DRIVER ID">
                <Input
                  value={f.driver_code}
                  onChange={set("driver_code")}
                  placeholder="Auto by joining date (or e.g. DR0001)"
                  className="font-mono uppercase"
                  data-testid="driver-form-code"
                />
                <p className="text-[11px] text-muted-foreground leading-tight">
                  Leave blank to auto-create sequentially by Joining Date.
                </p>
              </F>
            )}
            <F label="DRIVER NAME">
              <Input required value={f.name} onChange={set("name")} placeholder="DRIVER NAME" className="uppercase" data-testid="driver-form-name" />
            </F>
            <F label="PHONE NUMBER">
              <Input
                required
                pattern="\d{10}"
                value={f.mobile}
                onChange={set("mobile")}
                placeholder="10-digit mobile number"
                data-testid="driver-form-mobile"
              />
            </F>
            <F label="CITY">
              <Select value={normalizeCity(f.city)} onValueChange={set("city")}>
                <SelectTrigger data-testid="driver-form-city">
                  <SelectValue placeholder="Select city" />
                </SelectTrigger>
                <SelectContent>
                  {FLEET_CITIES.map((c) => (
                    <SelectItem key={c} value={c}>{c}</SelectItem>
                  ))}
                  {f.city && !FLEET_CITIES.includes(normalizeCity(f.city)) && (
                    <SelectItem value={normalizeCity(f.city)}>{normalizeCity(f.city)}</SelectItem>
                  )}
                </SelectContent>
              </Select>
            </F>
            <F label="JOINING DATE">
              <Input type="date" required value={f.joining_date} onChange={onJoiningChange} data-testid="driver-form-joining" />
            </F>
            <F label="VEHICLE HANDOVER DATE">
              <Input type="date" value={f.handover_date} onChange={set("handover_date")} data-testid="driver-form-handover" />
            </F>
            <F label="RENT START DATE">
              <Input type="date" value={f.rent_start_date} onChange={set("rent_start_date")} data-testid="driver-form-rent-start" />
              <p className="text-[11px] text-muted-foreground leading-tight">
                Same as Joining Date = rent starts today; next day = joining day free.
              </p>
            </F>
            <F label="SCHEME / PAYMENT TYPE">
              <Select value={f.payment_type} onValueChange={onSchemeChange}>
                <SelectTrigger data-testid="driver-form-scheme">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="rent">Rental Basis (Daily Rent)</SelectItem>
                  <SelectItem value="commission">Commission Basis</SelectItem>
                  <SelectItem value="salary">Salary Basis (Fixed Monthly)</SelectItem>
                </SelectContent>
              </Select>
            </F>
            {f.payment_type === "rent" && (
              <F label="DAILY RENT (₹)">
                <Input
                  type="number"
                  min="1"
                  required
                  value={f.daily_rent}
                  onChange={set("daily_rent")}
                  placeholder="Exact daily rent (₹, e.g. 850)"
                  data-testid="driver-form-rent"
                />
                <div className="flex flex-wrap gap-1.5 pt-1" data-testid="driver-form-rent-presets">
                  {RENT_PRESETS.map((amt) => (
                    <button
                      key={amt}
                      type="button"
                      onClick={() => setF((prev) => ({ ...prev, daily_rent: amt }))}
                      data-testid={`driver-rent-preset-${amt}`}
                      className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
                        String(f.daily_rent) === amt
                          ? "border-[#16A34A] bg-[#DCFCE7] text-[#15803D]"
                          : "border-border bg-muted/50 text-muted-foreground hover:bg-muted"
                      }`}
                    >
                      ₹{amt}
                    </button>
                  ))}
                </div>
              </F>
            )}
            {f.payment_type === "commission" && (
              <F label="COMMISSION (%)">
                <Input
                  type="number"
                  min="1"
                  max="100"
                  required
                  value={f.commission_pct}
                  onChange={set("commission_pct")}
                  placeholder="Commission % (e.g. 50)"
                  data-testid="driver-form-commission"
                />
              </F>
            )}
            {f.payment_type === "salary" && (
              <F label="MONTHLY SALARY (₹)">
                <Input
                  type="number"
                  min="0"
                  required
                  value={f.salary}
                  onChange={set("salary")}
                  placeholder="Monthly salary (₹, e.g. 20000)"
                  data-testid="driver-form-salary"
                />
              </F>
            )}
            <F label="STATUS">
              <Select value={f.status} onValueChange={set("status")}>
                <SelectTrigger data-testid="driver-form-status">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="Active">Active</SelectItem>
                  <SelectItem value="Suspended">Suspended</SelectItem>
                  <SelectItem value="Inactive">Inactive</SelectItem>
                </SelectContent>
              </Select>
            </F>
            <F label="RELIEVING DATE (OPTIONAL)">
              <div className="flex items-center gap-1.5">
                <Input
                  type="date"
                  value={f.relieving_date}
                  onChange={set("relieving_date")}
                  data-testid="driver-form-relieving-date"
                />
                {f.relieving_date && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-9 w-9 shrink-0 text-slate-400 hover:text-slate-700"
                    title="Clear relieving date"
                    onClick={() => {
                      setF((prev) => ({
                        ...prev,
                        relieving_date: "",
                        ...(prev.status === "Inactive" ? {} : { relieving_reason: "" }),
                      }));
                      if (f.status !== "Inactive") setShowRelievingDetails(false);
                    }}
                  >
                    <X className="h-4 w-4" />
                  </Button>
                )}
              </div>
              <p className="text-[11px] text-muted-foreground leading-tight">
                No rent charged from relieving date onwards.
              </p>
            </F>
            <F label="SUPERVISOR">
              <Select value={f.supervisor_id || "none"} onValueChange={(val) => setF((prev) => ({ ...prev, supervisor_id: val === "none" ? "" : val }))}>
                <SelectTrigger data-testid="driver-form-supervisor"><SelectValue placeholder="Select supervisor" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">No supervisor</SelectItem>
                  {staff.map((st) => (<SelectItem key={st.id} value={st.id}>{st.name}</SelectItem>))}
                </SelectContent>
              </Select>
            </F>
            {(showRelievingDetails || f.status === "Inactive" || Boolean(f.relieving_date) || Boolean(f.relieving_reason)) && (
              <div className="sm:col-span-2 space-y-2 rounded-lg border border-amber-200 bg-amber-50/60 p-3">
                <F label="RELIEVING REASON *">
                  <Input
                    required={Boolean((f.relieving_date || f.status === "Inactive") && !(driver?.status === "Inactive" && f.status === "Active"))}
                    minLength={driver?.status === "Inactive" && f.status === "Active" ? undefined : 2}
                    value={f.relieving_reason}
                    onChange={(e) => setF((prev) => ({ ...prev, relieving_reason: e.target.value }))}
                    placeholder="Enter reason for relieving (required)"
                    data-testid="driver-form-relieving-reason"
                  />
                </F>
                {f.relieving_date && f.status !== "Inactive" && !(driver?.status === "Inactive" && f.rejoin_date) && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800" data-testid="driver-form-mark-inactive-banner">
                    <span className="font-semibold">Mark this driver as Inactive before saving.</span>
                    <Button
                      type="button"
                      size="sm"
                      variant="destructive"
                      className="h-7 text-xs"
                      onClick={() => setF((prev) => ({ ...prev, status: "Inactive" }))}
                      data-testid="driver-form-mark-inactive-btn"
                    >
                      Mark Inactive
                    </Button>
                  </div>
                )}
              </div>
            )}
            {driver && (driver.status === "Inactive" || driver.rejoin_date || (driver.inactive_periods || []).length > 0) && (
              <div className="sm:col-span-2 space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wider text-slate-700">Rejoin Inactive Driver</div>
                    <div className="text-[11px] text-muted-foreground">
                      Original Joining Date ({driver.joining_date || "—"}) &amp; Driver ID ({driver.driver_code || "—"}) stay unchanged.
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-7 text-xs"
                    onClick={() => setShowRejoin((v) => !v)}
                    data-testid="driver-form-rejoin-toggle"
                  >
                    {showRejoin ? "Hide Rejoin" : (driver.status === "Inactive" ? "Rejoin Driver" : "Show Rejoin Date")}
                  </Button>
                </div>
                {showRejoin && (
                  <div className="space-y-2 pt-1 border-t border-slate-200">
                    <F label="REJOIN DATE">
                      <Input
                        type="date"
                        min={driver.relieving_date || f.relieving_date || driver.last_relieving_date || (driver.inactive_periods?.slice(-1)[0]?.relieving_date) || undefined}
                        value={f.rejoin_date}
                        onChange={set("rejoin_date")}
                        data-testid="driver-form-rejoin-date"
                      />
                    </F>
                    {driver.status === "Inactive" && f.rejoin_date && f.status !== "Active" && (
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900" data-testid="driver-form-mark-active-banner">
                        <span className="font-semibold">Change driver status to Active before saving rejoin.</span>
                        <Button
                          type="button"
                          size="sm"
                          className="h-7 bg-[#047857] hover:bg-[#065F46] text-white text-xs"
                          onClick={() => setF((prev) => ({ ...prev, status: "Active" }))}
                          data-testid="driver-form-mark-active-btn"
                        >
                          Mark Active
                        </Button>
                      </div>
                    )}
                    {(driver.inactive_periods || []).length > 0 && (
                      <div className="space-y-1 pt-1">
                        <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Past Relieving / Rejoin History</div>
                        {driver.inactive_periods.map((p, idx) => (
                          <div key={idx} className="text-[11px] text-slate-600">
                            Relieved: <b>{p.relieving_date}</b> ({p.relieving_reason || "—"}) → Rejoined: <b>{p.rejoin_date}</b>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
            <div className="sm:col-span-2">
              <F label="ASSIGNED VEHICLE">
                <VehicleSelect
                  vehicles={vehicles}
                  value={f.current_vehicle_id || null}
                  onChange={(vid) => setF((prev) => ({ ...prev, current_vehicle_id: vid || "" }))}
                  allowNone
                  driver={{ ...(driver || {}), city: f.city, current_vehicle_id: driver?.current_vehicle_id }}
                  placeholder="Select vehicle (optional — assign now or later)"
                  testId="driver-form-vehicle"
                />
              </F>
            </div>
          </div>
          <div className="flex flex-col-reverse gap-2 w425:flex-row w425:items-center w425:justify-between pt-2">
            {driver && isAdmin ? (
              <Button
                type="button"
                variant="ghost"
                className="text-[#DC2626] hover:bg-red-50 hover:text-[#B91C1C] text-xs h-9 gap-1.5"
                onClick={() => setConfirmDelete(true)}
                data-testid="driver-form-delete-button"
              >
                <Trash2 className="h-4 w-4" />
                Delete driver
              </Button>
            ) : <div />}
            <div className="flex flex-col-reverse gap-2 w425:flex-row w425:justify-end">
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
              <Button type="submit" disabled={busy} data-testid="driver-form-save">Save driver</Button>
            </div>
          </div>
        </form>
      </DialogContent>
      <AlertDialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <AlertDialogContent data-testid="driver-form-delete-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Delete Driver</AlertDialogTitle>
            <AlertDialogDescription>
              Are you sure you want to permanently delete driver <span className="font-semibold text-foreground">{driver?.name}</span> ({driver?.driver_code})? This cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-[#DC2626] hover:bg-[#B91C1C]"
              onClick={async () => {
                try {
                  await api.delete(`/drivers/${driver.id}`);
                  invalidateVehiclesCache();
                  toast.success(`Driver ${driver.name} deleted`);
                  setConfirmDelete(false);
                  onOpenChange(false);
                  onSaved();
                } catch (err) {
                  toast.error(errMsg(err));
                }
              }}
              data-testid="confirm-driver-form-delete"
            >
              Delete driver
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Dialog>
  );
};

export const AdjustmentsDialog = ({ open, onOpenChange, driver, onSaved }) => {
  const [f, setF] = useState({ date: "", amount: "", reason: "" });
  const [items, setItems] = useState([]);
  const initKeyRef = useRef("");
  useEffect(() => {
    if (!open || !driver) {
      initKeyRef.current = "";
      return;
    }
    setItems(driver.adjustments || []);
    if (initKeyRef.current !== driver.id) {
      initKeyRef.current = driver.id;
      setF({ date: "", amount: "", reason: "" });
    }
  }, [open, driver?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const add = async (e) => {
    e.preventDefault();
    try {
      const { data } = await api.post(`/drivers/${driver.id}/adjustments`, { ...f, amount: Number(f.amount) });
      setItems(data.adjustments);
      setF({ date: "", amount: "", reason: "" });
      toast.success("Adjustment approved");
      onSaved();
    } catch (e2) {
      toast.error(errMsg(e2));
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[560px]" data-testid="adjustments-dialog">
        <DialogHeader><DialogTitle>Rental adjustments · {driver?.name}</DialogTitle><DialogDescription>Approved waivers reduce expected rent for that date.</DialogDescription></DialogHeader>
        <div className="max-h-[220px] space-y-2 overflow-y-auto">
          {items.map((a) => (
            <div key={a.id} className="flex justify-between gap-3 rounded-md border p-2.5 text-sm">
              <div><div className="font-medium">{fmtDate(a.date)} · −{inr(a.amount)}</div><div className="text-xs text-muted-foreground">{a.reason}</div></div>
              <div className="text-right text-[11px] text-muted-foreground">{a.by}<br />{fmtDateTime(a.at)}</div>
            </div>
          ))}
          {!items.length && <p className="text-sm text-muted-foreground">No adjustments yet.</p>}
        </div>
        <form onSubmit={add} className="grid gap-2 sm:grid-cols-[1fr_110px]">
          <Input type="date" required value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} data-testid="adjustment-date" />
          <Input type="number" min="1" required placeholder="₹ amount" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} data-testid="adjustment-amount" />
          <Input required minLength={3} placeholder="Reason" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} className="sm:col-span-2" data-testid="adjustment-reason" />
          <Button type="submit" className="sm:col-span-2" data-testid="adjustment-save">Approve adjustment</Button>
        </form>
      </DialogContent>
    </Dialog>
  );
};
