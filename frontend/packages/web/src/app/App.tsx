import { isApiError } from "@fireside/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, Link, Outlet, RouterProvider } from "react-router";
import { AgentsPage } from "../pages/AgentsPage";
import { ChannelSettingsPage } from "../pages/ChannelSettingsPage";
import { ChannelWorldPage } from "../pages/ChannelWorldPage";
import { ComparePage } from "../pages/ComparePage";
import { ChannelExportPage, WorldExportPage } from "../pages/ExportPage";
import { GlobalSettingsPage } from "../pages/GlobalSettingsPage";
import { ImportPage } from "../pages/ImportPage";
import { InsightsPage } from "../pages/InsightsPage";
import { LinesPage } from "../pages/LinesPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { StagePage } from "../pages/StagePage";
import { StudyPage } from "../pages/StudyPage";
import { TheatrePage } from "../pages/TheatrePage";
import { WorldPage } from "../pages/WorldPage";
import { NoticeProvider } from "../shared/ui/NoticeProvider";
import { ChannelLayout, ChannelScopeProvider } from "./ChannelLayout";
import { RoleGuard } from "./RoleGuard";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      retry: (n, e) => (isApiError(e) && e.status >= 400 && e.status < 500 ? false : n < 3),
      refetchOnWindowFocus: false,
    },
  },
});

function RootLayout() {
  return (
    <>
      <nav aria-label="全局">
        <Link to="/">书房</Link> · <Link to="/import">导入</Link> · <Link to="/settings">全局设置</Link>
      </nav>
      <Outlet />
    </>
  );
}

const router = createBrowserRouter([
  {
    element: <RootLayout />,
    children: [
      { path: "/", element: <StudyPage /> },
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
          { path: "agents", element: <RoleGuard feature="agents"><AgentsPage /></RoleGuard> },
          { path: "export", element: <RoleGuard feature="export"><ChannelExportPage /></RoleGuard> },
          { path: "settings", element: <RoleGuard feature="channelSettings"><ChannelSettingsPage /></RoleGuard> },
        ],
      },
      { path: "/settings", element: <GlobalSettingsPage /> },
      { path: "/import", element: <ImportPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
  { path: "/theatre/:channelId", element: <ChannelScopeProvider><TheatrePage /></ChannelScopeProvider> },
]);

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <NoticeProvider>
        <RouterProvider router={router} />
      </NoticeProvider>
    </QueryClientProvider>
  );
}
