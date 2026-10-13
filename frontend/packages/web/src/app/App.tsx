import { isApiError } from "@fireside/api-client";
import { lazy, Suspense } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, Outlet, RouterProvider, ScrollRestoration } from "react-router";
import { NotFoundPage } from "../pages/NotFoundPage";
import { StudyPage } from "../pages/StudyPage";
import { NoticeProvider } from "../shared/ui/NoticeProvider";
import { ConfirmationProvider } from "../shared/ui/ConfirmationProvider";
import { ChannelLayout, ChannelScopeProvider } from "./ChannelLayout";
import { RoleGuard } from "./RoleGuard";
import { AppShell } from "./AppShell";
import { Theme } from "./Theme";
import { RouteError } from "./RouteError";

const AuthoringPage = lazy(() => import("../pages/AuthoringPage").then((m) => ({ default: m.AuthoringPage })));
const TracesPage = lazy(() => import("../pages/TracesPage").then((m) => ({ default: m.TracesPage })));
const LegacyAgentsRedirect = lazy(() => import("../pages/TracesPage").then((m) => ({ default: m.LegacyAgentsRedirect })));
const ChannelSettingsPage = lazy(() => import("../pages/ChannelSettingsPage").then((m) => ({ default: m.ChannelSettingsPage })));
const ChannelWorldPage = lazy(() => import("../pages/ChannelWorldPage").then((m) => ({ default: m.ChannelWorldPage })));
const ComparePage = lazy(() => import("../pages/ComparePage").then((m) => ({ default: m.ComparePage })));
const GlobalSettingsPage = lazy(() => import("../pages/GlobalSettingsPage").then((m) => ({ default: m.GlobalSettingsPage })));
const ImportPage = lazy(() => import("../pages/ImportPage").then((m) => ({ default: m.ImportPage })));
const InsightsPage = lazy(() => import("../pages/InsightsPage").then((m) => ({ default: m.InsightsPage })));
const JoinPage = lazy(() => import("../pages/JoinPage").then((m) => ({ default: m.JoinPage })));
const LinesPage = lazy(() => import("../pages/LinesPage").then((m) => ({ default: m.LinesPage })));
const StagePage = lazy(() => import("../pages/StagePage").then((m) => ({ default: m.StagePage })));
const TheatrePage = lazy(() => import("../pages/TheatrePage").then((m) => ({ default: m.TheatrePage })));
const WorldPage = lazy(() => import("../pages/WorldPage").then((m) => ({ default: m.WorldPage })));
const ChannelExportPage = lazy(() => import("../pages/ExportPage").then((m) => ({ default: m.ChannelExportPage })));
const WorldExportPage = lazy(() => import("../pages/ExportPage").then((m) => ({ default: m.WorldExportPage })));
const WorksPage = lazy(() => import("../pages/WorksPage").then((m) => ({ default: m.WorksPage })));
const WorkPage = lazy(() => import("../pages/WorkPage").then((m) => ({ default: m.WorkPage })));
const WorkVersionPage = lazy(() => import("../pages/WorkVersionPage").then((m) => ({ default: m.WorkVersionPage })));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      retry: (n, e) => (isApiError(e) && e.status >= 400 && e.status < 500 ? false : n < 3),
      refetchOnWindowFocus: false,
    },
  },
});

const router = createBrowserRouter([{ element: <><ScrollRestoration /><Outlet /></>, errorElement: <RouteError />, children: [
  {
    element: <AppShell />,
    errorElement: <RouteError />,
    children: [
      { path: "/", element: <StudyPage /> },
      { path: "/assistant", element: <AuthoringPage /> },
      { path: "/worlds/:worldId", element: <WorldPage /> },
      { path: "/worlds/:worldId/export", element: <WorldExportPage /> },
      {
        path: "/channels/:channelId",
        element: <ChannelLayout />,
        children: [
          { index: true, element: <StagePage /> },
          { path: "lines", element: <RoleGuard feature="lines"><LinesPage /></RoleGuard> },
          { path: "compare", element: <RoleGuard feature="compare"><ComparePage /></RoleGuard> },
          { path: "world", element: <ChannelWorldPage /> },
          { path: "insights", element: <RoleGuard feature="insights"><InsightsPage /></RoleGuard> },
          { path: "traces", element: <RoleGuard feature="agents"><TracesPage /></RoleGuard> },
          { path: "agents", element: <RoleGuard feature="agents"><LegacyAgentsRedirect /></RoleGuard> },
          { path: "export", element: <RoleGuard feature="export"><ChannelExportPage /></RoleGuard> },
          { path: "settings", element: <RoleGuard feature="channelSettings"><ChannelSettingsPage /></RoleGuard> },
        ],
      },
      { path: "/settings", element: <GlobalSettingsPage /> },
      { path: "/import", element: <ImportPage /> },
      { path: "/works", element: <WorksPage /> },
      { path: "/works/:workId", element: <WorkPage /> },
      { path: "/work-versions/:versionId", element: <WorkVersionPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
  { path: "/theatre/:channelId", errorElement: <RouteError />, element: <ChannelScopeProvider><TheatrePage /></ChannelScopeProvider> },
  { path: "/join/:token", errorElement: <RouteError />, element: <JoinPage /> },
]}]);

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <Theme />
      <NoticeProvider><ConfirmationProvider>
        <Suspense fallback={<div className="app-loading" role="status">正在打开 Fireside…</div>}><RouterProvider router={router} /></Suspense>
      </ConfirmationProvider></NoticeProvider>
    </QueryClientProvider>
  );
}
