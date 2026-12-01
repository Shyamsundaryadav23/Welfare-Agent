import * as Dropdown from "@radix-ui/react-dropdown-menu";
import {
  Activity,
  BookOpen,
  ChartNoAxesCombined,
  ChevronDown,
  Clock3,
  FlaskConical,
  GitBranch,
  LayoutDashboard,
  LogOut,
  FileDown,
  PlusCircle,
  Search,
  ShieldCheck,
  UserRound,
  Waypoints,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "@/app/auth";
import { Badge } from "@/components/ui/badge";
import { useHealth } from "@/hooks/useHealth";
import { api } from "@/services/api";
import { cn } from "@/utils/cn";

function roleLabel(role: string) {
  const labels: Record<string, string> = { CITIZEN: "Citizen account", ADMIN: "Administrator", RESEARCHER: "Researcher" };
  return labels[role] ?? "Account";
}

function initials(value: string) {
  return value
    .split(/[\s@._-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("") || "U";
}

export function DemoBanner() {
  const { data } = useHealth();
  if (!data?.demo_mode) return null;
  return (
    <div role="note" className="flex items-center justify-center gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-center text-xs text-amber-950">
      <FlaskConical className="h-3.5 w-3.5 shrink-0" aria-hidden />
      <strong>DEMO MODE</strong>
      <span>· Synthetic citizens and demo schemes are fictional test data. Catalogue records may be unverified.</span>
    </div>
  );
}

type NavItem = { to: string; label: string; icon: typeof LayoutDashboard; end?: boolean };

function MainNavLink({ item }: { item: NavItem }) {
  const Icon = item.icon;
  return (
    <NavLink
      to={item.to}
      end={item.end}
      className={({ isActive }) => cn(
        "inline-flex h-9 shrink-0 items-center gap-2 rounded-lg px-3 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground",
        isActive && "bg-muted font-semibold text-foreground shadow-sm",
      )}
    >
      <Icon className="h-4 w-4" aria-hidden />
      {item.label}
    </NavLink>
  );
}

function MoreMenu({ label, items }: { label: string; items: NavItem[] }) {
  const location = useLocation();
  const active = items.some((item) => location.pathname === item.to || location.pathname.startsWith(`${item.to}/`));
  return (
    <Dropdown.Root>
      <Dropdown.Trigger
        className={cn(
          "inline-flex h-9 shrink-0 items-center gap-2 rounded-lg px-3 text-sm text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring",
          active && "bg-muted font-semibold text-foreground shadow-sm",
        )}
        aria-label={`${label} menu`}
      >
        <Activity className="h-4 w-4" aria-hidden />
        {label}
        <ChevronDown className="h-3.5 w-3.5" aria-hidden />
      </Dropdown.Trigger>
      <Dropdown.Portal>
        <Dropdown.Content align="start" sideOffset={8} className="z-50 min-w-52 rounded-xl border border-border bg-card p-1.5 shadow-lg">
          {items.map((item) => {
            const Icon = item.icon;
            return (
              <Dropdown.Item key={item.to} asChild>
                <Link to={item.to} className="flex cursor-pointer items-center gap-2 rounded-lg px-3 py-2.5 text-sm outline-none hover:bg-muted focus:bg-muted">
                  <Icon className="h-4 w-4 text-muted-foreground" aria-hidden />
                  {item.label}
                </Link>
              </Dropdown.Item>
            );
          })}
        </Dropdown.Content>
      </Dropdown.Portal>
    </Dropdown.Root>
  );
}

function AccountMenu({ user, onSignOut }: { user: { id: string; email: string; role: string; is_active: boolean }; onSignOut: () => void }) {
  const isCitizen = user.role === "CITIZEN";
  const profile = useQuery({
    queryKey: ["account-menu-citizen-profile", user.id],
    queryFn: api.citizens,
    enabled: isCitizen,
    staleTime: 60_000,
  });
  const citizen = profile.data?.[0];
  const displayName = citizen?.display_name || user.email;

  return (
    <Dropdown.Root>
      <Dropdown.Trigger className="group inline-flex h-10 max-w-64 items-center gap-2 rounded-xl border border-border bg-card px-2.5 text-left outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring" aria-label="Open account and profile menu">
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary text-[11px] font-semibold text-primary-foreground" aria-hidden>
          {initials(displayName)}
        </span>
        <span className="hidden min-w-0 sm:block">
          <span className="block max-w-36 truncate text-xs font-semibold text-foreground">{displayName}</span>
          <span className="block text-[10px] text-muted-foreground">{roleLabel(user.role)}</span>
        </span>
        <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]:rotate-180" aria-hidden />
      </Dropdown.Trigger>
      <Dropdown.Portal>
        <Dropdown.Content align="end" sideOffset={8} className="z-50 w-72 rounded-xl border border-border bg-card p-2 shadow-xl">
          <div className="rounded-lg bg-muted/70 p-3">
            <div className="flex items-start gap-3">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-primary text-sm font-semibold text-primary-foreground" aria-hidden>
                {initials(displayName)}
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold">{displayName}</p>
                <p className="break-all text-xs text-muted-foreground">{user.email}</p>
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <Badge>{roleLabel(user.role)}</Badge>
                  {citizen?.is_synthetic && <Badge tone="purple">Synthetic profile</Badge>}
                  {!user.is_active && <Badge tone="red">Inactive</Badge>}
                </div>
              </div>
            </div>
            {citizen?.synthetic_ref && (
              <p className="mt-3 border-t border-border pt-2 text-xs text-muted-foreground">
                Profile reference <span className="font-medium text-foreground">{citizen.synthetic_ref}</span>
              </p>
            )}
            {profile.isError && isCitizen && (
              <p className="mt-2 text-xs text-amber-900">Profile details could not be loaded. Your account is still signed in.</p>
            )}
          </div>
          {isCitizen && citizen && (
            <>
              <Dropdown.Separator className="my-1.5 h-px bg-border" />
              <Dropdown.Item asChild>
                <Link to={`/citizens/${citizen.id}`} className="flex cursor-pointer items-center gap-2 rounded-lg px-3 py-2.5 text-sm outline-none hover:bg-muted focus:bg-muted">
                  <UserRound className="h-4 w-4 text-muted-foreground" aria-hidden />
                  My profile
                </Link>
              </Dropdown.Item>
              <Dropdown.Item asChild>
                <Link to="/timeline" className="flex cursor-pointer items-center gap-2 rounded-lg px-3 py-2.5 text-sm outline-none hover:bg-muted focus:bg-muted">
                  <Clock3 className="h-4 w-4 text-muted-foreground" aria-hidden />
                  Profile history
                </Link>
              </Dropdown.Item>
              <Dropdown.Item asChild>
                <Link to="/transitions" className="flex cursor-pointer items-center gap-2 rounded-lg px-3 py-2.5 text-sm outline-none hover:bg-muted focus:bg-muted">
                  <Waypoints className="h-4 w-4 text-muted-foreground" aria-hidden />
                  My journey
                </Link>
              </Dropdown.Item>
              <Dropdown.Item asChild>
                <Link to={`/citizens/${citizen.id}/report`} className="flex cursor-pointer items-center gap-2 rounded-lg px-3 py-2.5 text-sm outline-none hover:bg-muted focus:bg-muted">
                  <PlusCircle className="h-4 w-4 text-muted-foreground" aria-hidden />
                  Update my circumstances
                </Link>
              </Dropdown.Item>
            </>
          )}
          <Dropdown.Separator className="my-1.5 h-px bg-border" />
          <Dropdown.Item
            onSelect={onSignOut}
            className="flex cursor-pointer items-center gap-2 rounded-lg px-3 py-2.5 text-sm text-destructive outline-none hover:bg-red-50 focus:bg-red-50"
          >
            <LogOut className="h-4 w-4" aria-hidden />
            Sign out
          </Dropdown.Item>
        </Dropdown.Content>
      </Dropdown.Portal>
    </Dropdown.Root>
  );
}

export function AppShell() {
  const { state, logout } = useAuth();
  if (state.status !== "authenticated") return null;
  const { user } = state;

  const citizenPrimary: NavItem[] = [
    { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
    { to: "/find-schemes", label: "Find support", icon: Search },
    { to: "/schemes", label: "Explore schemes", icon: BookOpen },
  ];
  const adminPrimary: NavItem[] = [
    { to: "/admin", label: "Overview", icon: LayoutDashboard, end: true },
    { to: "/admin/catalogue", label: "Scheme review", icon: ShieldCheck },
    { to: "/schemes", label: "Explore schemes", icon: BookOpen },
  ];
  const researcherPrimary: NavItem[] = [
    { to: "/research", label: "Overview", icon: LayoutDashboard, end: true },
    { to: "/research/experiments", label: "Experiments", icon: FlaskConical },
    { to: "/research/metrics", label: "Results", icon: ChartNoAxesCombined },
  ];

  const primary = user.role === "CITIZEN" ? citizenPrimary : user.role === "ADMIN" ? adminPrimary : researcherPrimary;
  const more = user.role === "CITIZEN" ? [] : user.role === "ADMIN"
    ? [{ to: "/admin/dependencies", label: "Dependency coverage", icon: GitBranch }]
    : [
        { to: "/research/traces", label: "Workflow activity", icon: Waypoints },
        { to: "/research/exports", label: "Export reports", icon: FileDown },
        { to: "/schemes", label: "Scheme catalogue", icon: BookOpen },
      ];

  return (
    <div className="min-h-screen">
      <DemoBanner />
      <header className="sticky top-0 z-40 border-b border-border bg-card/95 shadow-sm backdrop-blur supports-[backdrop-filter]:bg-card/90">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-x-5 gap-y-3 px-4 py-3 sm:px-6">
          <Link to="/" className="flex shrink-0 items-center gap-2.5 rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-label="Agentic Temporal Welfare home">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary text-primary-foreground">
              <ShieldCheck className="h-5 w-5" aria-hidden />
            </span>
            <span className="leading-tight">
              <span className="block text-sm font-semibold tracking-tight">Welfare Access</span>
              <span className="block text-[10px] text-muted-foreground">Temporal eligibility support</span>
            </span>
          </Link>

          <nav aria-label="Main navigation" className="order-3 flex w-full min-w-0 flex-1 items-center gap-1 overflow-x-auto pb-0.5 lg:order-none lg:w-auto">
            {primary.map((item) => <MainNavLink key={item.to} item={item} />)}
            {more.length > 0 && <MoreMenu label="More" items={more} />}
          </nav>

          <div className="ml-auto flex shrink-0 items-center gap-2">
            <AccountMenu user={user} onSignOut={logout} />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6 lg:py-8">
        <Outlet />
      </main>
      <footer className="mx-auto max-w-[1440px] px-4 pb-8 text-center text-xs text-muted-foreground sm:px-6">
        Decision-support research prototype · Not an official government service or an official eligibility determination.
      </footer>
    </div>
  );
}
