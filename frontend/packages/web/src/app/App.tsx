import { isApiError } from "@fireside/api-client";
import { lazy, Suspense } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, Navigate, Outlet, RouterProvider, ScrollRestoration } from "react-router";
import { HomePage } from "../pages/HomePage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { ClientProvider } from "../shared/api/ClientProvider";
import { DOCUMENT_WORKSPACE_ROUTE_ID, VIEWPORT_FIT_HANDLE, WIDE_WINDOW_HANDLE } from "../shared/modules";
import { NoticeProvider } from "../shared/ui/NoticeProvider";
import { ConfirmationProvider } from "../shared/ui/ConfirmationProvider";
import { LaunchTransitionProvider } from "../shared/ui/LaunchTransitionProvider";
import { AppShell } from "./AppShell";
import { RouteError } from "./RouteError";

const RecentGamesPage = lazy(() => import("../pages/RecentGamesPage").then((m) => ({ default: m.RecentGamesPage })));
const WorldsPage = lazy(() => import("../pages/WorldsPage").then((m) => ({ default: m.WorldsPage })));
const WorldPage = lazy(() => import("../pages/WorldPage").then((m) => ({ default: m.WorldPage })));
const ModulesPage = lazy(() => import("../pages/ModulesPage").then((m) => ({ default: m.ModulesPage })));
const ModulePage = lazy(() => import("../pages/ModulePage").then((m) => ({ default: m.ModulePage })));
const RulesPage = lazy(() => import("../pages/RulesPage").then((m) => ({ default: m.RulesPage })));
const RulePage = lazy(() => import("../pages/RulePage").then((m) => ({ default: m.RulePage })));
const LobbyPage = lazy(() => import("../pages/LobbyPage").then((m) => ({ default: m.LobbyPage })));
const TablePage = lazy(() => import("../pages/TablePage").then((m) => ({ default: m.TablePage })));
const JoinPage = lazy(() => import("../pages/JoinPage").then((m) => ({ default: m.JoinPage })));
const GlobalSettingsPage = lazy(() => import("../pages/settings/GlobalSettingsPage").then((m) => ({ default: m.GlobalSettingsPage })));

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
      { path: "/", element: <HomePage /> },
      { path: "/games", element: <RecentGamesPage /> },
      { path: "/worlds", element: <WorldsPage /> },
      { path: "/modules", element: <ModulesPage /> },
      { path: "/rules", element: <RulesPage /> },
      {
        id: DOCUMENT_WORKSPACE_ROUTE_ID,
        children: [
          { path: "/worlds/:worldId", element: <WorldPage />, handle: WIDE_WINDOW_HANDLE },
          { path: "/modules/:moduleId", element: <ModulePage />, handle: WIDE_WINDOW_HANDLE },
          { path: "/rules/:system", element: <RulePage /> },
        ],
      },
      { path: "/play", element: <Navigate replace to="/" /> },
      { path: "/play/new/:versionId", element: <LobbyPage />, handle: VIEWPORT_FIT_HANDLE },
      { path: "/settings", element: <GlobalSettingsPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
  { path: "/play/:gameId", errorElement: <RouteError />, element: <TablePage /> },
  { path: "/join/:token", errorElement: <RouteError />, element: <JoinPage /> },
]}]);

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ClientProvider>
        <NoticeProvider><ConfirmationProvider><LaunchTransitionProvider>
          <Suspense fallback={<div className="app-loading" role="status">正在打开 Fireside…</div>}><RouterProvider router={router} /></Suspense>
        </LaunchTransitionProvider></ConfirmationProvider></NoticeProvider>
      </ClientProvider>
    </QueryClientProvider>
  );
}
