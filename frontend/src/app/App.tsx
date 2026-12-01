import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "@/app/auth";
import { LoadingState } from "@/components/StateViews";
import { AppShell } from "@/layouts/AppShell";
import { CitizenDetailPage, CitizensPage } from "@/pages/CitizensPage";
import { LoginPage } from "@/pages/LoginPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { FindSchemesPage } from "@/pages/FindSchemesPage";
import { ReportChangePage } from "@/pages/ReportChangePage";
import { SchemeDetailPage } from "@/pages/SchemeDetailPage";
import { SchemesPage } from "@/pages/SchemesPage";
import { ApiError, api } from "@/services/api";
import { AdminCataloguePage, AdminOverviewPage, CitizenOverviewPage, DependencyExplorerPage, ResearchExperimentsPage, ResearchExportsPage, ResearchMetricsPage, ResearchOverviewPage, ResearchTracesPage, TimelinePage, TransitionHistoryPage } from "@/pages/WorkspacePages";

export const makeQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000, refetchOnWindowFocus: false,
        // Do not retry client errors (4xx); retry transient network/5xx failures a couple of times.
        retry: (count, err) => !(err instanceof ApiError && err.status > 0 && err.status < 500) && count < 2,
      },
    },
  });

function RequireRoles({ roles, children }: { roles: Array<"CITIZEN" | "ADMIN" | "RESEARCHER">; children: React.ReactNode }) {
  const { state } = useAuth();
  if (state.status !== "authenticated") return <Navigate to="/login" replace />;
  if (!roles.includes(state.user.role)) return <Navigate to="/" replace />;
  return <>{children}</>;
}
function HomeRoute() {
  const { state } = useAuth();
  if (state.status !== "authenticated") return <Navigate to="/login" replace />;
  if (state.user.role === "ADMIN") return <Navigate to="/admin" replace />;
  if (state.user.role === "RESEARCHER") return <Navigate to="/research" replace />;
  return <CitizenOverviewPage />;
}
function ReportChangeRedirect() {
  const { state } = useAuth();
  const citizens = useQuery({ queryKey: ["report-change-citizens"], queryFn: api.citizens, enabled: state.status === "authenticated" });
  if (citizens.isPending) return <LoadingState label="Opening your profile…" />;
  if (citizens.isError) return <div className="p-6"><p role="alert">Could not load a profile. {citizens.error.message}</p></div>;
  const citizen = citizens.data[0];
  return citizen ? <Navigate to={`/citizens/${citizen.id}/report`} replace /> : <div className="p-6"><h1 className="font-semibold">No profile linked</h1><p className="mt-1 text-sm text-muted-foreground">A citizen profile is required before a change can be reported.</p></div>;
}

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { state } = useAuth();
  const loc = useLocation();
  if (state.status === "loading") return <LoadingState label="Restoring session…" />;
  if (state.status === "anonymous") return <Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />;
  return <>{children}</>;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth><AppShell /></RequireAuth>}>
        <Route index element={<HomeRoute />} />
        <Route path="schemes" element={<SchemesPage />} />
        <Route path="schemes/:code" element={<SchemeDetailPage />} />
        <Route path="citizens" element={<CitizensPage />} />
        <Route path="citizens/:id" element={<CitizenDetailPage />} />
        <Route path="citizens/:id/report" element={<ReportChangePage />} />
        <Route path="report-change" element={<ReportChangeRedirect />} />
        <Route path="find-schemes" element={<RequireRoles roles={["CITIZEN"]}><FindSchemesPage /></RequireRoles>} />
        <Route path="timeline" element={<TimelinePage />} />
        <Route path="transitions" element={<TransitionHistoryPage />} />
        <Route path="admin" element={<RequireRoles roles={["ADMIN"]}><AdminOverviewPage /></RequireRoles>} />
        <Route path="admin/catalogue" element={<RequireRoles roles={["ADMIN"]}><AdminCataloguePage /></RequireRoles>} />
        <Route path="admin/dependencies" element={<RequireRoles roles={["ADMIN"]}><DependencyExplorerPage /></RequireRoles>} />
        <Route path="research" element={<RequireRoles roles={["RESEARCHER"]}><ResearchOverviewPage /></RequireRoles>} />
        <Route path="research/experiments" element={<RequireRoles roles={["RESEARCHER"]}><ResearchExperimentsPage /></RequireRoles>} />
        <Route path="research/metrics" element={<RequireRoles roles={["RESEARCHER"]}><ResearchMetricsPage /></RequireRoles>} />
        <Route path="research/traces" element={<RequireRoles roles={["RESEARCHER"]}><ResearchTracesPage /></RequireRoles>} />
        <Route path="research/exports" element={<RequireRoles roles={["RESEARCHER"]}><ResearchExportsPage /></RequireRoles>} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  const client = makeQueryClient();
  return (
    <QueryClientProvider client={client}>
      <AuthProvider>
        <BrowserRouter><AppRoutes /></BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}
