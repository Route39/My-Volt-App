import DateRangeFilter, { inRange } from "@/components/DateRangeFilter";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Plus, Pencil, Eye, EyeOff, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, errMsg } from "@/lib/api";
import { useUser } from "@/context/UserContext";
import { ROLE_LABEL } from "@/lib/format";
import { PageHeader, Pager, usePaged } from "@/components/kit";

const EMPTY = { name: "", mobile: "", email: "", role: "staff", active: true, password: "" };

const UserDialog = ({ open, onOpenChange, user, onSaved }) => {
  const [f, setF] = useState(EMPTY);
  const [showPw, setShowPw] = useState(false);
  useEffect(() => {
    if (open) {
      setShowPw(false);
      setF(user ? { name: user.name, mobile: user.mobile || "", email: user.email || "", role: user.role, active: user.active, password: "" } : EMPTY);
    }
  }, [open, user]);
  const save = async (e) => {
    e.preventDefault();
    const payload = { name: f.name, mobile: f.mobile, email: f.email || "", role: f.role, active: f.active };
    if (f.password.trim()) payload.password = f.password.trim();
    try {
      if (user) await api.put(`/users/${user.id}`, payload);
      else await api.post("/users", payload);
      toast.success(user ? "User updated" : "User added");
      onOpenChange(false);
      onSaved();
    } catch (e2) {
      toast.error(errMsg(e2));
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[440px]" data-testid="user-form-dialog">
        <DialogHeader><DialogTitle>{user ? "Edit user" : "Add user"}</DialogTitle><DialogDescription>Users sign in with their mobile number and password.</DialogDescription></DialogHeader>
        <form onSubmit={save} className="space-y-3">
          <div className="space-y-1"><Label className="text-xs">Name</Label><Input required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="user-form-name" /></div>
          <div className="space-y-1">
            <Label className="text-xs">Mobile Number (Login ID)</Label>
            <Input
              type="tel"
              inputMode="numeric"
              required
              pattern="\d{10}"
              maxLength={10}
              placeholder="10-digit mobile number"
              value={f.mobile}
              onChange={(e) => setF({ ...f, mobile: e.target.value.replace(/\D/g, "").slice(0, 10) })}
              className="font-mono"
              data-testid="user-form-mobile"
            />
          </div>
          <div className="space-y-1"><Label className="text-xs">Email (optional)</Label><Input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} placeholder="Optional email" data-testid="user-form-email" /></div>
          <div className="space-y-1"><Label className="text-xs">Role</Label>
            <Select value={f.role} onValueChange={(v) => setF({ ...f, role: v })}>
              <SelectTrigger data-testid="user-form-role"><SelectValue /></SelectTrigger>
              <SelectContent>{Object.entries(ROLE_LABEL).map(([k, v]) => <SelectItem key={k} value={k}>{v}</SelectItem>)}</SelectContent>
            </Select>
          </div>
          <div className="space-y-1">
            <Label className="text-xs">{user ? "Set / Reset Password (optional)" : "Set Password (optional)"}</Label>
            <div className="relative">
              <Input
                type={showPw ? "text" : "password"}
                minLength={4}
                value={f.password}
                onChange={(e) => setF({ ...f, password: e.target.value })}
                placeholder={user ? "Leave blank to keep current password" : "Set login password (default: route39@123)"}
                className="pr-9"
                data-testid="user-form-password"
              />
              <button
                type="button"
                onClick={() => setShowPw((v) => !v)}
                className="absolute right-2.5 top-2.5 text-[#64748B] hover:text-[#17212B]"
                aria-label={showPw ? "Hide password" : "Show password"}
                data-testid="user-form-password-toggle"
              >
                {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>
          <label className="flex items-center gap-2 text-sm"><Switch checked={f.active} onCheckedChange={(v) => setF({ ...f, active: v })} data-testid="user-form-active" />Active</label>
          <div className="flex flex-col-reverse gap-2 w425:flex-row w425:justify-end"><Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button type="submit" data-testid="user-form-save">Save</Button></div>
        </form>
      </DialogContent>
    </Dialog>
  );
};

export default function StaffPage() {
  const { user: curUser } = useUser();
  const [rows, setRows] = useState([]);
  const [dr, setDr] = useState({ from: "", to: "" });
  const [edit, setEdit] = useState(undefined);
  const [toDelete, setToDelete] = useState(null);
  const load = useCallback(() => api.get("/users").then((r) => setRows(r.data)), []);
  useEffect(() => { load(); }, [load]);
  const [role, setRole] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [q, setQ] = useState("");
  const activeCount = rows.filter((u) => u.active).length;
  const inactiveCount = rows.length - activeCount;
  const filtered = rows.filter((u) =>
    inRange(u.created_at, dr.from, dr.to) &&
    (role === "all" || u.role === role) &&
    (statusFilter === "all" || (statusFilter === "active" ? u.active : !u.active)) &&
    `${u.name} ${u.mobile || ""} ${u.email || ""}`.toLowerCase().includes(q.toLowerCase())
  );
  const paged = usePaged(filtered, 25, [role, statusFilter, q, dr.from, dr.to]);
  const confirmDelete = async () => {
    if (!toDelete) return;
    try {
      await api.delete(`/users/${toDelete.id}`);
      toast.success(`Removed ${toDelete.name}`);
      setToDelete(null);
      load();
    } catch (e) {
      toast.error(errMsg(e));
    }
  };
  return (
    <div className="space-y-4 fade-up">
      <PageHeader title="Staff Management" subtitle={`${rows.length} staff users (${activeCount} active · ${inactiveCount} inactive) · Staff enter payments, Accounts verify them, Admins manage everything`}
        actions={<Button className="w-full sm:w-auto" onClick={() => setEdit(null)} data-testid="add-user-button"><Plus className="mr-1.5 h-4 w-4" />Add user</Button>} />
      <div className="r-card overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 border-b p-3">
        <Input placeholder="Search name or mobile number" value={q} onChange={(e) => setQ(e.target.value)} className="h-9 w-full sm:max-w-xs" data-testid="users-search" />
        <DateRangeFilter from={dr.from} to={dr.to} onChange={setDr} testId="users-range" />
        <Select value={role} onValueChange={setRole}><SelectTrigger className="h-9 w-full w425:w-[150px]" data-testid="users-filter-role"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="all">All roles</SelectItem>{Object.entries(ROLE_LABEL).map(([k, v]) => <SelectItem key={k} value={k}>{v}</SelectItem>)}</SelectContent></Select>
        <Select value={statusFilter} onValueChange={setStatusFilter}><SelectTrigger className="h-9 w-full w425:w-[150px]" data-testid="users-filter-status"><SelectValue /></SelectTrigger>
          <SelectContent><SelectItem value="all">All statuses</SelectItem><SelectItem value="active">Active ({activeCount})</SelectItem><SelectItem value="inactive">Inactive ({inactiveCount})</SelectItem></SelectContent></Select>
      </div>
      <div className="overflow-x-auto">
        <table className="data-table w-full min-w-[560px] whitespace-nowrap" data-testid="users-table">
          <thead><tr><th>Name</th><th>Mobile Number</th><th>Role</th><th>Status</th><th></th></tr></thead>
          <tbody>
            {paged.slice.map((u) => (
              <tr key={u.id} data-testid={`user-row-${u.id}`}>
                <td className="font-medium">{u.name}</td>
                <td>
                  <div className="font-mono font-medium">{u.mobile || "—"}</div>
                  {u.email && <div className="text-[11px] text-[#64748B]">{u.email}</div>}
                </td>
                <td>{ROLE_LABEL[u.role]}</td>
                <td><span className={`${u.active ? "st-verified" : "st-none"} st-pill rounded-full px-2 py-0.5 text-[11px]`}>{u.active ? "Active" : "Inactive"}</span></td>
                <td className="text-right">
                  <div className="inline-flex items-center gap-1">
                    <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => setEdit(u)} data-testid={`user-edit-${u.id}`}><Pencil className="h-4 w-4" /></Button>
                    {curUser?.id !== u.id && (
                      <Button size="icon" variant="ghost" className="h-8 w-8 text-[#B91C1C] hover:bg-red-50 hover:text-[#991B1B]" onClick={() => setToDelete(u)} data-testid={`user-delete-${u.id}`}>
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={paged.page} pageSize={paged.size} total={paged.total} onPage={paged.setPage} testId="users-pager" />
      </div>
      <UserDialog open={edit !== undefined} onOpenChange={(o) => !o && setEdit(undefined)} user={edit} onSaved={load} />
      <AlertDialog open={!!toDelete} onOpenChange={(o) => !o && setToDelete(null)}>
        <AlertDialogContent data-testid="user-delete-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Delete staff user {toDelete?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              This permanently removes {toDelete?.name} ({toDelete?.mobile}) from Staff Management. Past transactions recorded by this user will keep their audit history.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={confirmDelete} className="bg-[#B91C1C] hover:bg-[#991B1B]" data-testid="confirm-user-delete">Delete</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
