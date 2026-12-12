import { isApiError } from "@fireside/api-client";
import { applyModuleTheme } from "@fireside/theme";
import { ThemeScope } from "@fireside/ui";
import { lazy, Suspense, useEffect, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, Navigate, Outlet, RouterProvider, ScrollRestoration } from "react-router";
import { HomePage } from "@/pages/home";
import { NotFoundPage } from "@/pages/notFound";
import { ClientProvider } from "@/shared/api/ClientProvider";
import { DOCUMENT_WORKSPACE_ROUTE_ID, VIEWPORT_FIT_HANDLE, WIDE_WINDOW_HANDLE } from "@/entities/navigation";
import { useAppTheme } from "@/entities/preferences";
import { NoticeProvider } from "@/shared/ui/NoticeProvider";
import { LaunchTransitionProvider } from "@/features/launch";
import { AppShell } from "./AppShell";
import { RouteError } from "./RouteError";

const WorldsPage = lazy(() => import("@/pages/worlds").then((m) => ({ default: m.WorldsPage })));
const WorldPage = lazy(() => import("@/pages/world").then((m) => ({ default: m.WorldPage })));
const ModulesPage = lazy(() => import("@/pages/modules").then((m) => ({ default: m.ModulesPage })));
const ModulePage = lazy(() => import("@/pages/module").then((m) => ({ default: m.ModulePage })));
const RulesPage = lazy(() => import("@/pages/rules").then((m) => ({ default: m.RulesPage })));
const RulePage = lazy(() => import("@/pages/rule").then((m) => ({ default: m.RulePage })));
const LobbyPage = lazy(() => import("@/pages/lobby").then((m) => ({ default: m.LobbyPage })));
const TablePage = lazy(() => import("@/pages/table").then((m) => ({ default: m.TablePage })));
const JoinPage = lazy(() => import("@/pages/join").then((m) => ({ default: m.JoinPage })));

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
      { path: "/games", element: <Navigate replace to="/" /> },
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
      { path: "*", element: <NotFoundPage /> },
    ],
  },
  { path: "/play/:gameId", errorElement: <RouteError />, element: <TablePage /> },
  { path: "/join/:token", errorElement: <RouteError />, element: <JoinPage /> },
]}]);

function AppThemeRoot({ children }: { children: ReactNode }) {
  const { theme } = useAppTheme();

  useEffect(() => applyModuleTheme(document.documentElement, theme), [theme]);

  return <ThemeScope theme={theme}>{children}</ThemeScope>;
}

export function App() {
  return (
    <AppThemeRoot>
      <QueryClientProvider client={queryClient}>
        <ClientProvider>
          <NoticeProvider><LaunchTransitionProvider>
            <Suspense fallback={<div className="app-loading" role="status">正在打开 Fireside…</div>}><RouterProvider router={router} /></Suspense>
          </LaunchTransitionProvider></NoticeProvider>
        </ClientProvider>
      </QueryClientProvider>
    </AppThemeRoot>
  );
}
