import DateRangeFilter, { inRange } from "@/components/DateRangeFilter";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Plus, CalendarDays, Pencil, SlidersHorizontal, ArrowLeftRight, FileUp, FileSpreadsheet, Download, Loader2, MapPin, Trash2, X, UserX, UserCheck, History } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { DriverFormDialog, AdjustmentsDialog } from "@/components/DriverDialogs";
import { InactiveRejoinDialog, InactivePeriodsDialog } from "@/components/DriverStatusDialogs";
import { VehicleAssignDialog } from "@/components/Vehicles";
import { ImportDialog } from "@/components/ImportDialog";
import { MonthlySheetDialog } from "@/components/MonthlySheetDialog";
import { api, downloadBlob, errMsg } from "@/lib/api";
import { useUser } from "@/context/UserContext";
import { inr, todayIso, FLEET_CITIES, normalizeCity } from "@/lib/format";
import { getCachedFilterState, hasCachedFilterState, fetchFilterState, saveFilterState, flushFilterState, clearFilterState } from "@/lib/filterStorage";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { PageHeader, Pager, StatCard, SortTh, usePaged } from "@/components/kit";

const DRIVERS_FILTER_KEY = "drivers_state";

export default function DriversPage() {
  const nav = useNavigate();
  const { hasRole } = useUser();
  const canDelete = hasRole("admin", "staff");
  const [hasUrlFilters] = useState(() => {
    const u = new URLSearchParams(window.location.search);
    return Boolean(u.get("city") || u.get("vehicle"));
  });
  const [hydrated, setHydrated] = useState(() => hasUrlFilters || hasCachedFilterState(DRIVERS_FILTER_KEY));
  const [savedInit] = useState(() => (hasUrlFilters ? null : getCachedFilterState(DRIVERS_FILTER_KEY, null)));
  const [q, setQ] = useState(() => savedInit?.q || "");
  const [rows, setRows] = useState([]);
  const [dr, setDr] = useState({ from: "", to: "" });
  const [edit, setEdit] = useState(undefined);
  const [adj, setAdj] = useState(null);
  const [statusDlg, setStatusDlg] = useState(null);
  const [periodsDrv, setPeriodsDrv] = useState(null);
  const [veh, setVeh] = useState(null);
  const [toDelete, setToDelete] = useState(null);
  const [importOpen, setImportOpen] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportingInactive, setExportingInactive] = useState(false);
  const [status, setStatus] = useState(() => savedInit?.status || "all");
  const [city, setCity] = useState(() => new URLSearchParams(window.location.search).get("city") || savedInit?.city || "all");
  const [vehicleFilter, setVehicleFilter] = useState(() => {
    const vParam = new URLSearchParams(window.location.search).get("vehicle");
    return vParam === "none" ? "unassigned" : (savedInit?.vehicleFilter || "all");
  });
  const [sort, setSort] = useState(() => savedInit?.sort || { key: "driver_code", dir: "asc" });

  useEffect(() => {
    if (hydrated) return;
    let active = true;
    fetchFilterState(DRIVERS_FILTER_KEY).then((v) => {
      if (!active) return;
      if (v) {
        if (v.q !== undefined) setQ(v.q);
        if (v.status) setStatus(v.status);
        if (v.city) setCity(v.city);
        if (v.vehicleFilter) setVehicleFilter(v.vehicleFilter);
        if (v.sort) setSort(v.sort);
      }
      setHydrated(true);
    });
    return () => { active = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    saveFilterState(DRIVERS_FILTER_KEY, { q, status, city, vehicleFilter, sort });
  }, [hydrated, q, status, city, vehicleFilter, sort]);

  useEffect(() => () => flushFilterState(DRIVERS_FILTER_KEY), []);

  const cities = useMemo(() => {
    const set = new Set([...FLEET_CITIES, ...rows.map((d) => d.city).filter(Boolean)]);
    return [...set].sort();
  }, [rows]);
  const filtered = useMemo(
    () =>
      rows.filter(
        (d) =>
          inRange(d.joining_date, dr.from, dr.to) &&
          (status === "all" || d.status === status) &&
          (city === "all" || normalizeCity(d.city) === normalizeCity(city)) &&
          (vehicleFilter === "all" || (vehicleFilter === "assigned" ? !!d.current_vehicle_id : !d.current_vehicle_id))
      ),
    [rows, status, city, vehicleFilter, dr.from, dr.to]
  );
  const sorted = useMemo(() => {
    const list = [...filtered];
    const naturalCompare = (aStr, bStr) => {
      return (aStr || "").localeCompare(bStr || "", undefined, { numeric: true, sensitivity: "base" });
    };
    list.sort((a, b) => {
      let res = 0;
      if (sort.key === "driver_code") {
        res = naturalCompare(a.driver_code, b.driver_code);
      } else if (sort.key === "name") {
        res = (a.name || "").localeCompare(b.name || "");
      } else if (sort.key === "mobile") {
        res = (a.mobile || "").localeCompare(b.mobile || "");
      } else if (sort.key === "city") {
        res = (a.city || "").localeCompare(b.city || "");
      } else if (sort.key === "current_vehicle_id") {
        res = naturalCompare(a.current_vehicle_id, b.current_vehicle_id);
      } else if (sort.key === "joining_date") {
        res = (a.joining_date || "").localeCompare(b.joining_date || "");
      } else if (sort.key === "daily_rent") {
        res = (Number(a.daily_rent) || 0) - (Number(b.daily_rent) || 0);
      }
      return sort.dir === "desc" ? -res : res;
    });
    return list;
  }, [filtered, sort.key, sort.dir]);

  const paged = usePaged(sorted, 25, [q, status, city, vehicleFilter, sort.key, sort.dir, dr.from, dr.to]);

  const cityStats = useMemo(() => {
    const map = {};
    rows.forEach((d) => {
      const c = normalizeCity(d.city) || "Other";
      if (!map[c]) map[c] = { city: c, count: 0, rentTotal: 0 };
      map[c].count += 1;
      if (d.status === "Active" && (d.payment_type || "rent") === "rent") {
        map[c].rentTotal += Number(d.daily_rent || 0);
      }
    });
    return Object.values(map).sort((a, b) => a.city.localeCompare(b.city));
  }, [rows]);

  const activeRentalDrivers = useMemo(
    () => filtered.filter((d) => d.status === "Active" && (d.payment_type || "rent") === "rent"),
    [filtered]
  );
  const cityScopedRows = useMemo(
    () => rows.filter((d) => city === "all" || normalizeCity(d.city) === normalizeCity(city)),
    [rows, city]
  );
  const activeAllCount = useMemo(() => cityScopedRows.filter((d) => d.status === "Active").length, [cityScopedRows]);
  const inactiveAllCount = useMemo(() => cityScopedRows.filter((d) => d.status === "Inactive").length, [cityScopedRows]);
  const totalRent = useMemo(() => activeRentalDrivers.reduce((acc, d) => acc + Number(d.daily_rent || 0), 0), [activeRentalDrivers]);
  const assignedCount = useMemo(() => filtered.filter((d) => !!d.current_vehicle_id).length, [filtered]);

  const load = useCallback(() => api.get("/drivers", { params: { q } }).then((r) => setRows(r.data)), [q]);
  useEffect(() => {
    if (!hydrated) return;
    const t = setTimeout(load, 200);
    return () => clearTimeout(t);
  }, [hydrated, load]);

  const exportXlsx = async (forcedStatus = null) => {
    const isInactiveExport = forcedStatus === "Inactive";
    if (isInactiveExport) setExportingInactive(true);
    else setExporting(true);
    try {
      const params = { q: isInactiveExport ? "" : q };
      if (city !== "all") params.city = city;
      const effStatus = forcedStatus || (status !== "all" ? status : "");
      if (effStatus) params.status = effStatus;
      params.format = "xlsx";
      const r = await api.get("/drivers", { params, responseType: "blob" });
      downloadBlob(r.data, isInactiveExport ? `myvolt_inactive_drivers_${todayIso()}.xlsx` : `myvolt_drivers_${todayIso()}.xlsx`);
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      if (isInactiveExport) setExportingInactive(false);
      else setExporting(false);
    }
  };

  return (
    <div className="space-y-4 fade-up">
      <PageHeader
        title="Driver Management"
        subtitle={`${rows.length} drivers · ${activeAllCount} active · ${inactiveAllCount} inactive`}
        actions={
          <div className="flex w-full flex-wrap gap-2 sm:w-auto [&>button]:flex-1 sm:[&>button]:flex-none">
            <Button variant="outline" onClick={() => setSheetOpen(true)} data-testid="drivers-monthly-sheet-button">
              <FileSpreadsheet className="mr-1.5 h-4 w-4 text-[#047857]" />
              Monthly Excel Sheet
            </Button>
            <Button variant="outline" onClick={() => exportXlsx("Inactive")} disabled={exportingInactive} data-testid="download-inactive-drivers-button">
              {exportingInactive ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Download className="mr-1.5 h-4 w-4 text-[#B91C1C]" />}
              Inactive Excel ({inactiveAllCount})
            </Button>
            <Button variant="outline" onClick={() => exportXlsx()} disabled={exporting} data-testid="export-drivers-button">
              {exporting ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Download className="mr-1.5 h-4 w-4" />}
              Export Excel
            </Button>
            <Button variant="outline" onClick={() => setImportOpen(true)} data-testid="import-drivers-button">
              <FileUp className="mr-1.5 h-4 w-4" />
              <span className="hidden w425:inline">Import Excel / PDF / Image</span><span className="w425:hidden">Import</span>
            </Button>
            <Button onClick={() => setEdit(null)} data-testid="add-driver-button">
              <Plus className="mr-1.5 h-4 w-4" />
              Add driver
            </Button>
          </div>
        }
      />

      <section className="space-y-2.5" data-testid="drivers-summary-bar">
        <div className="grid grid-cols-1 gap-3 w375:grid-cols-2 lg:grid-cols-5">
          <StatCard
            label="Showing drivers"
            value={filtered.length}
            hint={`${cityScopedRows.length} total${city === "all" ? "" : ` in ${city}`}`}
            testId="drivers-kpi-total"
            active={status === "all"}
            onClick={() => setStatus("all")}
          />
          <StatCard
            label="Active drivers"
            value={activeAllCount}
            tone="st-verified"
            hint="Click to filter Active"
            testId="drivers-kpi-active"
            active={status === "Active"}
            onClick={() => setStatus(status === "Active" ? "all" : "Active")}
          />
          <StatCard
            label="Inactive drivers"
            value={inactiveAllCount}
            tone="st-rejected"
            hint="Click to view relieved"
            testId="drivers-kpi-inactive"
            active={status === "Inactive"}
            onClick={() => setStatus(status === "Inactive" ? "all" : "Inactive")}
          />
          <StatCard label="Assigned vehicles" value={assignedCount} tone="st-partial" testId="drivers-kpi-assigned" />
          <StatCard
            label="Total daily rent"
            value={inr(totalRent)}
            tone="st-verified"
            hint={`${activeRentalDrivers.length} active rental driver${activeRentalDrivers.length === 1 ? "" : "s"}`}
            testId="drivers-kpi-rent"
          />
        </div>
        {cityStats.length > 0 && (
          <div className="flex items-center gap-1.5 overflow-x-auto whitespace-nowrap pb-1 [&>*]:shrink-0 md:flex-wrap md:overflow-visible" data-testid="drivers-city-pills">
            <span className="inline-flex items-center gap-1 pr-1 text-[11px] font-semibold uppercase tracking-wider text-[#64748B]">
              <MapPin className="h-3 w-3" /> Cities:
            </span>
            <button
              type="button"
              onClick={() => setCity("all")}
              data-testid="drivers-city-pill-all"
              className={`rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
                city === "all" ? "border-[#B91C1C] bg-[#FEF2F2] text-[#B91C1C]" : "border-[#E5E7EB] bg-white text-[#475569] hover:bg-[#F8FAFB]"
              }`}
            >
              All ({rows.length})
            </button>
            {cityStats.map((cs) => (
              <button
                key={cs.city}
                type="button"
                onClick={() => setCity(city === cs.city ? "all" : cs.city)}
                data-testid={`drivers-city-pill-${cs.city}`}
                className={`rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
                  city === cs.city ? "border-[#B91C1C] bg-[#FEF2F2] text-[#B91C1C]" : "border-[#E5E7EB] bg-white text-[#475569] hover:bg-[#F8FAFB]"
                }`}
              >
                {cs.city} · {cs.count} · {inr(cs.rentTotal)}
              </button>
            ))}
          </div>
        )}
      </section>

      <div className="r-card overflow-hidden">
        <div className="flex flex-wrap items-center gap-2 border-b p-3">
          <Input placeholder="Search Driver ID, Name, Phone, City…" value={q} onChange={(e) => setQ(e.target.value)} className="h-9 w-full sm:max-w-sm" data-testid="drivers-search" />
          <DateRangeFilter from={dr.from} to={dr.to} onChange={setDr} testId="drivers-range" />
          <Select value={city} onValueChange={setCity}>
            <SelectTrigger className="h-9 w-full w425:w-[calc(50%-4px)] sm:w-[160px]" data-testid="drivers-filter-city">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All cities</SelectItem>
              {cities.map((c) => (
                <SelectItem key={c} value={c}>{c}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={status} onValueChange={setStatus}>
            <SelectTrigger className="h-9 w-full w425:w-[calc(50%-4px)] sm:w-[155px]" data-testid="drivers-filter-status">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All statuses</SelectItem>
              <SelectItem value="Active">Active</SelectItem>
              <SelectItem value="Inactive">Inactive ({inactiveAllCount})</SelectItem>
              <SelectItem value="Suspended">Suspended</SelectItem>
            </SelectContent>
          </Select>
          <Select value={vehicleFilter} onValueChange={setVehicleFilter}>
            <SelectTrigger className="h-9 w-full w425:w-[calc(50%-4px)] sm:w-[170px]" data-testid="drivers-filter-vehicle">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All vehicles</SelectItem>
              <SelectItem value="assigned">With vehicle</SelectItem>
              <SelectItem value="unassigned">Without vehicle</SelectItem>
            </SelectContent>
          </Select>
          {(q || city !== "all" || status !== "all" || vehicleFilter !== "all") && (
            <Button
              variant="ghost"
              size="sm"
              className="h-9"
              data-testid="drivers-filter-clear"
              onClick={() => {
                setQ("");
                setCity("all");
                setStatus("all");
                setVehicleFilter("all");
                clearFilterState(DRIVERS_FILTER_KEY);
                nav("/drivers", { replace: true });
              }}
            >
              <X className="mr-1 h-4 w-4" />Clear
            </Button>
          )}
        </div>
        <div className="overflow-x-auto">
          <table className="data-table w-full min-w-[900px] whitespace-nowrap" data-testid="drivers-table">
            <thead>
              <tr>
                <SortTh label="DRIVER ID" k="driver_code" sort={sort} onSort={setSort} />
                <SortTh label="DRIVER NAME" k="name" sort={sort} onSort={setSort} />
                <SortTh label="PHONE NUMBER" k="mobile" sort={sort} onSort={setSort} />
                <SortTh label="CITY" k="city" sort={sort} onSort={setSort} />
                <SortTh label="VEHICLE" k="current_vehicle_id" sort={sort} onSort={setSort} />
                <SortTh label="JOINING DATE" k="joining_date" sort={sort} onSort={setSort} />
                <th>STATUS</th>
                <SortTh label="RENT" k="daily_rent" sort={sort} onSort={setSort} />
                <th></th>
              </tr>
            </thead>
            <tbody>
              {paged.slice.map((d) => (
                <tr key={d.id} data-testid={`driver-row-${d.id}`} onClick={() => setEdit(d)} className="cursor-pointer">
                  <td className="font-mono text-xs font-semibold">{d.driver_code}</td>
                  <td className="font-medium">{d.name}</td>
                  <td className="font-mono text-xs">{d.mobile}</td>
                  <td>{d.city}</td>
                  <td>
                    {d.current_vehicle_id ? (
                      <div className="leading-tight">
                        <div className="font-mono text-xs font-semibold text-foreground">{d.current_vehicle_id}</div>
                        {d.vehicle_no && <div className="font-mono text-[11px] text-muted-foreground">{d.vehicle_no}</div>}
                      </div>
                    ) : (
                      <span className="inline-flex rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-500">
                        Unassigned
                      </span>
                    )}
                  </td>
                  <td className="font-mono text-xs">{d.joining_date || "—"}</td>
                  <td>
                    <span className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                      d.status === "Active"
                        ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                        : d.status === "Suspended"
                        ? "border-red-200 bg-red-50 text-red-700"
                        : "border-slate-300 bg-slate-100 text-slate-700"
                    }`}>
                      {d.status || "Active"}
                    </span>
                    {d.status === "Inactive" && d.relieving_date && (
                      <div className="text-[10px] text-slate-500 mt-0.5" title={d.relieving_reason || ""}>
                        Relieved: {d.relieving_date}
                      </div>
                    )}
                    {d.status === "Active" && d.rejoin_date && (
                      <div className="text-[10px] text-emerald-700 mt-0.5">
                        Rejoined: {d.rejoin_date}
                      </div>
                    )}
                  </td>
                  <td className="font-semibold">
                    {d.payment_type === "salary" ? (
                      <span className="text-emerald-700 font-bold text-xs bg-emerald-50 px-2 py-0.5 rounded-full border border-emerald-200">
                        Salary {d.salary ? `(${inr(d.salary)})` : ""}
                      </span>
                    ) : d.payment_type === "commission" ? (
                      <span className="text-blue-700 font-bold text-xs bg-blue-50 px-2 py-0.5 rounded-full border border-blue-200">
                        Comm ({d.commission_pct || 50}%)
                      </span>
                    ) : (
                      inr(d.daily_rent)
                    )}
                  </td>
                  <td className="whitespace-nowrap text-right">
                    <Button size="icon" variant="ghost" className="h-8 w-8" title="Open calendar" onClick={(e) => { e.stopPropagation(); nav(`/calendar?driver=${d.id}`); }} data-testid={`driver-calendar-${d.id}`}>
                      <CalendarDays className="h-4 w-4" />
                    </Button>
                    <Button size="icon" variant="ghost" className="h-8 w-8" title="Change vehicle" onClick={(e) => { e.stopPropagation(); setVeh(d); }} data-testid={`driver-vehicle-${d.id}`}>
                      <ArrowLeftRight className="h-4 w-4" />
                    </Button>
                    <Button size="icon" variant="ghost" className="h-8 w-8" title="Adjustments" onClick={(e) => { e.stopPropagation(); setAdj(d); }} data-testid={`driver-adjust-${d.id}`}>
                      <SlidersHorizontal className="h-4 w-4" />
                    </Button>
                    {d.status === "Inactive" ? (
                      <Button size="icon" variant="ghost" className="h-8 w-8 text-emerald-700" title="Rejoin" onClick={(e) => { e.stopPropagation(); setStatusDlg({ driver: d, mode: "rejoin" }); }} data-testid={`driver-rejoin-${d.id}`}>
                        <UserCheck className="h-4 w-4" />
                      </Button>
                    ) : (
                      <Button size="icon" variant="ghost" className="h-8 w-8 text-[#B91C1C]" title="Mark Inactive" onClick={(e) => { e.stopPropagation(); setStatusDlg({ driver: d, mode: "inactive" }); }} data-testid={`driver-inactive-${d.id}`}>
                        <UserX className="h-4 w-4" />
                      </Button>
                    )}
                    <Button size="icon" variant="ghost" className="h-8 w-8" title="Inactive periods" onClick={(e) => { e.stopPropagation(); setPeriodsDrv(d); }} data-testid={`driver-periods-${d.id}`}>
                      <History className="h-4 w-4" />
                    </Button>
                    <Button size="icon" variant="ghost" className="h-8 w-8" title="Edit" onClick={(e) => { e.stopPropagation(); setEdit(d); }} data-testid={`driver-edit-${d.id}`}>
                      <Pencil className="h-4 w-4" />
                    </Button>
                    {canDelete && (
                      <Button size="icon" variant="ghost" className="h-8 w-8 text-[#94A3B8] hover:text-[#DC2626]" title="Delete driver" onClick={(e) => { e.stopPropagation(); setToDelete(d); }} data-testid={`driver-delete-${d.id}`}>
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
              {!paged.slice.length && (
                <tr>
                  <td colSpan={9} className="py-8 text-center text-muted-foreground">No drivers found</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <Pager page={paged.page} pageSize={paged.size} total={paged.total} onPage={paged.setPage} testId="drivers-pager" />
      </div>
      <DriverFormDialog open={edit !== undefined} onOpenChange={(o) => !o && setEdit(undefined)} driver={edit} onSaved={load} />
      <InactiveRejoinDialog open={!!statusDlg} onOpenChange={(o) => !o && setStatusDlg(null)} driver={statusDlg?.driver} mode={statusDlg?.mode} onSaved={load} />
      <InactivePeriodsDialog open={!!periodsDrv} onOpenChange={(o) => !o && setPeriodsDrv(null)} driver={periodsDrv} onSaved={load} />
      <AdjustmentsDialog open={!!adj} onOpenChange={(o) => !o && setAdj(null)} driver={adj} onSaved={load} />
      <VehicleAssignDialog open={!!veh} onOpenChange={(o) => !o && setVeh(null)} driver={veh} onSaved={load} />
      <ImportDialog open={importOpen} onOpenChange={setImportOpen} defaultMode="drivers" onImported={load} />
      <MonthlySheetDialog
        open={sheetOpen}
        onOpenChange={setSheetOpen}
        defaultScope="city"
        defaultCity={city !== "all" ? city : "Coimbatore"}
        onApplied={load}
      />
      <AlertDialog open={!!toDelete} onOpenChange={(o) => !o && setToDelete(null)}>
        <AlertDialogContent data-testid="driver-delete-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Delete Driver</AlertDialogTitle>
            <AlertDialogDescription>
              Are you sure you want to permanently delete driver <span className="font-semibold text-foreground">{toDelete?.name}</span> ({toDelete?.driver_code})? This action cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-[#DC2626] hover:bg-[#B91C1C]"
              onClick={async () => {
                try {
                  await api.delete(`/drivers/${toDelete.id}`);
                  toast.success(`Driver ${toDelete.name} deleted`);
                  setToDelete(null);
                  load();
                } catch (e) {
                  toast.error(errMsg(e));
                }
              }}
              data-testid="confirm-driver-delete"
            >
              Delete driver
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
