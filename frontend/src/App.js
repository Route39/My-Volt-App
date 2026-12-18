import { useEffect } from "react";
import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { Loader2, Lock } from "lucide-react";
import { Toaster } from "@/components/ui/sonner";
import { UserProvider, useUser } from "@/context/UserContext";
import { Shell as AppShell } from "@/components/Shell";
import LoginPage from "@/pages/LoginPage";
import CalendarPage from "@/pages/CalendarPage";
import VerificationPage from "@/pages/VerificationPage";
import TransactionDetailPage from "@/pages/TransactionDetailPage";
import HistoryPage from "@/pages/LedgerPage";
import OverviewPage from "@/pages/OverviewPage";
import AllDriversPage from "@/pages/AllDriversPage";
import SettingsPage from "@/pages/SettingsPage";
import HelpPage from "@/pages/HelpPage";
import ReportsPage from "@/pages/ReportsPage";
import SupervisorReportPage from "@/pages/SupervisorReportPage";
import DriversPage from "@/pages/DriversPage";
import StaffPage from "@/pages/StaffPage";
import VehiclesPage from "@/pages/VehiclesPage";
import TicketsPage from "@/pages/TicketsPage";
import WeekOffRequestsPage from "@/pages/WeekOffRequestsPage";
import AttendancePage from "@/pages/AttendancePage";
import PrivacyPolicy from "@/pages/PrivacyPolicy";
import DriverApp from "@/pages/driver/DriverApp";
import { Capacitor } from "@capacitor/core";

const ALL = ["staff", "accounts", "admin"];

const Guard = ({ roles, children }) => {
  const { hasRole } = useUser();
  if (hasRole(...roles)) return children;
  return (
    <div className="grid min-h-[50vh] place-items-center text-center" data-testid="no-access">
      <div>
        <Lock className="mx-auto h-6 w-6 text-muted-foreground" />
        <p className="mt-2 text-sm text-muted-foreground">Your role does not have access to this page.</p>
      </div>
    </div>
  );
};

const AdminShell = () => {
  const { user, loading } = useUser();
  if (loading) {
    return (
      <div className="grid min-h-screen place-items-center bg-[#F4F6F8]">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }
  if (!user) {
    return (
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/privacy" element={<PrivacyPolicy />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
  }
  return (
    <Routes key={user.id}>
      <Route path="/login" element={<Navigate to="/" replace />} />
      <Route path="/privacy" element={<PrivacyPolicy />} />
      <Route element={<AppShell />}>
        <Route path="/" element={<Navigate to={{ accounts: "/verification", staff: "/board", admin: "/overview" }[user.role] || "/overview"} replace />} />
        <Route path="/overview" element={<OverviewPage />} />
        <Route path="/board" element={<AllDriversPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/help" element={<HelpPage />} />
        <Route path="/calendar" element={<CalendarPage />} />
        <Route path="/verification" element={<Guard roles={["accounts", "admin"]}><VerificationPage /></Guard>} />
        <Route path="/transactions/:id" element={<TransactionDetailPage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/reports" element={<Guard roles={["accounts", "admin"]}><ReportsPage /></Guard>} />
        <Route path="/supervisor-report" element={<Guard roles={["accounts", "admin"]}><SupervisorReportPage /></Guard>} />
        <Route path="/drivers" element={<Guard roles={ALL}><DriversPage /></Guard>} />
        <Route path="/vehicles" element={<Guard roles={ALL}><VehiclesPage /></Guard>} />
        <Route path="/tickets" element={<Guard roles={ALL}><TicketsPage /></Guard>} />
        <Route path="/week-off-requests" element={<Guard roles={ALL}><WeekOffRequestsPage /></Guard>} />
        <Route path="/attendance" element={<Guard roles={ALL}><AttendancePage /></Guard>} />
        <Route path="/staff" element={<Guard roles={["admin"]}><StaffPage /></Guard>} />
        {/* Legacy route redirects */}
        <Route path="/dashboard" element={<Navigate to="/overview" replace />} />
        <Route path="/fleet" element={<Navigate to="/vehicles" replace />} />
        <Route path="/rentals" element={<Navigate to="/calendar" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
};

function Root() {
  const loc = useLocation();

  useEffect(() => {
    if (Capacitor.isNativePlatform() && !window.location.pathname.startsWith('/driver')) {
      window.location.replace('/driver');
    }
  }, []);

  if (loc.pathname.startsWith("/driver/") || loc.pathname === "/driver") {
    return <DriverApp />;
  }

  if (loc.pathname === "/privacy") {
    return <PrivacyPolicy />;
  }

  return (
    <UserProvider>
      <AdminShell />
    </UserProvider>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <Root />
      <Toaster position="top-right" richColors closeButton />
    </BrowserRouter>
  );
}
