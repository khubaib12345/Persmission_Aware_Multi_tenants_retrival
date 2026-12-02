import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  BookOpen,
  Gauge,
  LayoutDashboard,
  LogOut,
  MessageSquare,
  ShieldCheck,
  SlidersHorizontal,
  Users,
  FlaskConical,
  Menu,
  Terminal,
  X,
  type LucideIcon,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { api, type IntegrationHealth } from "../lib/api";
import { useAuth } from "../lib/auth";
import { Badge, statusTone } from "./ui";

type NavItem = {
  to: string;
  label: string;
  icon: LucideIcon;
  permission: string | null;
  devOnly?: boolean;
};

const navigation: NavItem[] = [
  { to: "/", label: "Overview", icon: LayoutDashboard, permission: null },
  { to: "/chat", label: "AI Workspace", icon: MessageSquare, permission: "documents.read" },
  { to: "/knowledge", label: "Knowledge Base", icon: BookOpen, permission: "documents.read" },
  { to: "/people", label: "People & Roles", icon: Users, permission: "users.read" },
  { to: "/permissions", label: "Permissions", icon: ShieldCheck, permission: "documents.manage_access" },
  { to: "/audit", label: "Audit & Security", icon: Activity, permission: "audit.read" },
  { to: "/evaluation", label: "Evaluation", icon: FlaskConical, permission: "evaluations.read" },
  { to: "/system", label: "System Health", icon: SlidersHorizontal, permission: "audit.read" },
  { to: "/developer", label: "Developer Lab", icon: Terminal, permission: null, devOnly: true },
];

export function AppShell({ children }: { children: ReactNode }) {
  const { me, activeTenant, selectTenant, logout, can } = useAuth();
  const [mobileNav, setMobileNav] = useState(false);
  const location = useLocation();

  const health = useQuery({
    queryKey: ["integrations", activeTenant?.id],
    queryFn: () => api.get<IntegrationHealth>("/health/integrations"),
    enabled: can("audit.read"),
    staleTime: 60_000,
    retry: false,
  });

  // The developer lab is only advertised when the backend actually serves it
  // for this identity. The route itself is absent in production builds.
  const devSession = useQuery({
    queryKey: ["dev-session"],
    queryFn: () => api.get<{ enabled: boolean }>("/dev/session", { tenant: false }),
    staleTime: 5 * 60_000,
    retry: false,
  });
  const devAvailable = devSession.isSuccess;

  const llmWarning =
    health.data && (health.data.llm.status !== "up" || health.data.embeddings.degraded);

  return (
    <div className="relative z-10 flex min-h-screen">
      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-[236px] flex-col border-r border-hairline bg-graphite/80 backdrop-blur-xl transition-transform lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 ${
          mobileNav ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex items-center gap-2.5 px-5 py-5">
          <div className="relative grid h-8 w-8 place-items-center rounded-lg border border-accent/30 bg-accent/10">
            <ShieldCheck size={16} className="text-accent" />
          </div>
          <div className="min-w-0">
            <p className="truncate text-[13px] font-semibold tracking-tight text-ink">SecureRAG</p>
            <p className="text-[10px] uppercase tracking-[0.16em] text-ink-faint">Enterprise</p>
          </div>
          <button
            className="btn btn-ghost ml-auto p-1 lg:hidden"
            onClick={() => setMobileNav(false)}
            aria-label="Close navigation"
          >
            <X size={16} />
          </button>
        </div>

        <nav className="flex-1 space-y-0.5 px-2.5">
          {navigation
            .filter(
              (item) =>
                (!item.permission || can(item.permission)) && (!item.devOnly || devAvailable),
            )
            .map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === "/"}
                onClick={() => setMobileNav(false)}
                className={({ isActive }) =>
                  `group flex items-center gap-2.5 rounded-control px-2.5 py-2 text-[12.5px] transition-colors ${
                    isActive
                      ? "bg-accent/[0.09] text-ink shadow-[inset_0_0_0_1px_rgba(70,217,199,0.18)]"
                      : "text-ink-muted hover:bg-white/[0.04] hover:text-ink"
                  }`
                }
              >
                <item.icon size={15} strokeWidth={1.9} />
                {item.label}
              </NavLink>
            ))}
        </nav>

        <div className="border-t border-hairline p-3">
          <div className="mb-2 rounded-control border border-hairline bg-abyss/40 px-2.5 py-2">
            <p className="label">Active organization</p>
            {me && me.memberships.length > 0 ? (
              <select
                className="field mt-1.5 py-1.5 text-[12px]"
                value={activeTenant?.id ?? ""}
                onChange={(event) => void selectTenant(event.target.value)}
                aria-label="Switch organization"
              >
                {me.memberships.map((membership) => (
                  <option key={membership.id} value={membership.id}>
                    {membership.name}
                  </option>
                ))}
              </select>
            ) : (
              <p className="mt-1 text-[11.5px] text-ink-faint">No memberships</p>
            )}
          </div>
          <div className="flex items-center gap-2 px-1">
            <div className="grid h-7 w-7 place-items-center rounded-full border border-hairline bg-white/5 text-[10.5px] font-semibold text-ink-muted">
              {me?.user.display_name
                .split(" ")
                .map((part) => part[0])
                .slice(0, 2)
                .join("")}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-[11.5px] font-medium text-ink">{me?.user.display_name}</p>
              <p className="truncate text-[10px] text-ink-faint">{activeTenant?.roles[0] ?? "Member"}</p>
            </div>
            <button
              className="btn btn-ghost p-1.5"
              onClick={() => void logout()}
              aria-label="Sign out"
              title="Sign out"
            >
              <LogOut size={14} />
            </button>
          </div>
        </div>
      </aside>

      {mobileNav && (
        <button
          className="fixed inset-0 z-30 bg-abyss/70 lg:hidden"
          onClick={() => setMobileNav(false)}
          aria-label="Close navigation overlay"
        />
      )}

      {/* Main */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex items-center gap-3 border-b border-hairline bg-abyss/75 px-4 py-2.5 backdrop-blur-xl lg:px-7">
          <button
            className="btn btn-ghost p-1.5 lg:hidden"
            onClick={() => setMobileNav(true)}
            aria-label="Open navigation"
          >
            <Menu size={17} />
          </button>
          <div className="flex min-w-0 items-center gap-2 text-[11.5px] text-ink-faint">
            <Gauge size={13} className="text-accent/80" />
            <span className="truncate">
              {activeTenant?.name ?? "No organization"} · {location.pathname === "/" ? "Overview" : location.pathname.slice(1)}
            </span>
          </div>
          <div className="ml-auto flex items-center gap-2">
            {health.data && (
              <Badge tone={statusTone(health.data.database.status)}>
                DB {health.data.database.status}
              </Badge>
            )}
            {activeTenant && <Badge tone="accent">{activeTenant.roles.join(" · ") || "member"}</Badge>}
          </div>
        </header>

        {llmWarning && (
          <div className="border-b border-warning/20 bg-warning/[0.05] px-4 py-2 text-[11.5px] text-[#f2d59b] lg:px-7">
            {health.data?.llm.status !== "up" && (
              <span>
                No LLM provider is reachable ({health.data?.llm.status}). Chat returns HTTP 503 until
                `LLM_PROVIDER` is configured.{" "}
              </span>
            )}
            {health.data?.embeddings.degraded && (
              <span>
                Embeddings are using the deterministic fallback ({health.data.embeddings.active_model});
                retrieval quality is lexical.
              </span>
            )}
          </div>
        )}

        <main className="mx-auto w-full max-w-[1360px] flex-1 px-4 py-5 lg:px-7 lg:py-6">{children}</main>
      </div>
    </div>
  );
}
