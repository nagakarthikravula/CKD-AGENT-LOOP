import { useState, type ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import {
  Activity,
  Bell,
  ClipboardCheck,
  FileBarChart,
  FileText,
  History,
  Info,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  PlusCircle,
  Server,
  ShieldAlert,
  TrendingUp,
  UserCheck,
  UserCog,
  Users,
  X,
} from "lucide-react";

import { BrandLogo } from "../components/BrandLogo";
import { useAuth } from "../context/AuthContext";

interface NavItem {
  to: string;
  label: string;
  icon: ReactNode;
  badge?: string;
}

const ADMIN_NAV: NavItem[] = [
  { to: "/admin/dashboard", label: "Dashboard", icon: <LayoutDashboard size={18} /> },
  { to: "/admin/staff/requests", label: "Staff Requests", icon: <UserCheck size={18} /> },
  { to: "/admin/staff", label: "Staff Management", icon: <Users size={18} /> },
  { to: "/admin/audit", label: "Audit Activity", icon: <ShieldAlert size={18} /> },
  { to: "/admin/system-status", label: "System Status", icon: <Server size={18} /> },
  { to: "/admin/profile", label: "Profile & Settings", icon: <UserCog size={18} /> },
];

const STAFF_NAV: NavItem[] = [
  { to: "/staff/dashboard", label: "Dashboard", icon: <LayoutDashboard size={18} /> },
  { to: "/staff/patients", label: "Patients", icon: <Users size={18} /> },
  { to: "/staff/assessments/new", label: "New Assessment", icon: <PlusCircle size={18} /> },
  { to: "/staff/assessments", label: "Assessment History", icon: <History size={18} /> },
  { to: "/staff/trends", label: "Health Trends", icon: <TrendingUp size={18} /> },
  { to: "/staff/worklist", label: "Worklist", icon: <ListChecks size={18} /> },
  { to: "/staff/analytics", label: "Analytics", icon: <Activity size={18} /> },
  { to: "/staff/reports", label: "Reports", icon: <FileText size={18} /> },
  { to: "/staff/profile", label: "Profile & Settings", icon: <UserCog size={18} /> },
  { to: "/staff/about", label: "About", icon: <Info size={18} /> },
];

function isNavItemActive(pathname: string, target: string): boolean {
  if (target === "/admin/staff") {
    return pathname === "/admin/staff";
  }
  if (target === "/staff/assessments/new") {
    return pathname === "/staff/assessments/new";
  }
  if (target === "/staff/assessments") {
    return (
      pathname === "/staff/assessments" ||
      (pathname.startsWith("/staff/assessments/") &&
        !pathname.startsWith("/staff/assessments/new"))
    );
  }
  return pathname === target || pathname.startsWith(`${target}/`);
}

export function AppShellLayout({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  const { user, logoutAction } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);

  const navItems = user?.role === "ADMIN" ? ADMIN_NAV : STAFF_NAV;
  const roleLabel = user?.role === "ADMIN" ? "Administrator" : "Clinical Staff";

  async function handleLogout() {
    await logoutAction();
    navigate("/login", { replace: true });
  }

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileOpen ? "open" : ""}`} aria-label="Primary navigation">
        <div className="sidebar-brand">
          <BrandLogo size={36} />
          <div className="sidebar-brand-text">
            <strong>Jatayuu – CKD</strong>
            <span>{roleLabel} Portal</span>
          </div>
          {mobileOpen && (
            <button
              type="button"
              className="mobile-menu-btn"
              style={{ marginLeft: "auto", color: "#fff", borderColor: "rgba(255,255,255,0.3)" }}
              onClick={() => setMobileOpen(false)}
              aria-label="Close navigation"
            >
              <X size={18} />
            </button>
          )}
        </div>

        <nav className="sidebar-nav">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              onClick={() => setMobileOpen(false)}
              className={() =>
                `sidebar-link ${isNavItemActive(location.pathname, item.to) ? "active" : ""}`
              }
            >
              {item.icon}
              <span>{item.label}</span>
              {item.badge && <span className="sidebar-badge">{item.badge}</span>}
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <button type="button" className="sidebar-link" onClick={() => void handleLogout()}>
            <LogOut size={18} />
            <span>Sign Out</span>
          </button>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="mobile-menu-btn"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
            >
              <Menu size={20} />
            </button>
            <h1 className="topbar-title">{title}</h1>
          </div>

          <div className="topbar-right">
            <span
              title="Synthetic-only research prototype · Approved clinical predictions disabled"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "6px",
                fontSize: "0.8rem",
                color: "var(--color-text-muted)",
              }}
            >
              <ClipboardCheck size={16} />
              Synthetic Only
            </span>
            <Bell size={18} color="var(--color-text-muted)" aria-hidden="true" />
            <div className="user-chip">
              <FileBarChart size={16} color="var(--color-primary)" />
              <div className="user-chip-meta">
                <strong>{user?.display_name ?? "User"}</strong>
                <span>{roleLabel}</span>
              </div>
            </div>
          </div>
        </header>

        <main className="page-content">{children}</main>

        <footer className="prototype-footer">
          {user?.role === "ADMIN"
            ? "Jatayuu – CKD · Administration Portal · Staff Management · Access Control · Record Integrity"
            : "Jatayuu – CKD · Kidney Health Management · Patient Records · Clinical Monitoring · Assessment Management"}
        </footer>
      </div>
    </div>
  );
}
