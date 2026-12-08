import { Suspense, useEffect, useState } from "react";
import { Link, Navigate, Outlet, useLocation, useMatches } from "react-router";
import { D20Emblem, InteractionBoundary, MotionReveal } from "@fireside/ui";
import { Icon } from "../shared/ui/Icon";
import { useGuestSession } from "../shared/api/client";
import { AuthoringProvider } from "../features/authoring/AuthoringProvider";
import { AgentOrb } from "../widgets/AgentOrb";
import { APP_MODULES, appModuleOf, DOCUMENT_WORKSPACE_ROUTE_ID, VIEWPORT_FIT_HANDLE, WIDE_WINDOW_HANDLE, type AppModuleIconName } from "../shared/modules";

function NavigationIcon({ name, size, weight }: { name: AppModuleIconName; size: number; weight?: "regular" | "fill" }) {
  if (name === "d20") return <D20Emblem size={size} className="fs-nav__die" />;

  return <Icon name={name} size={size} weight={weight} />;
}

function HearthNavigation({ showAssistant }: { showAssistant: boolean }) {
  const { pathname } = useLocation();
  const module = appModuleOf(pathname);
  const craft = module === "worlds" || module === "modules" || module === "rules";

  return <nav className="fs-nav" aria-label="主导航">
    <Link to={APP_MODULES.home.to} className="fs-nav__brand" aria-label={`Fireside ${APP_MODULES.home.label}`}><Icon name="flame" size={27} /><b>Fireside</b></Link>
    <Link className="fs-nav__item" to={APP_MODULES.home.to} aria-current={module === "home" ? "page" : undefined}><NavigationIcon name={APP_MODULES.home.icon} size={17} weight={module === "home" ? "fill" : "regular"} /><span>{APP_MODULES.home.label}</span></Link>
    <Link className="fs-nav__item" to={APP_MODULES.modules.to} aria-current={craft ? "page" : undefined}><Icon name="workshop" size={17} weight={craft ? "fill" : "regular"} /><span>工坊</span></Link>
    <span className="fs-nav__spacer" />{showAssistant ? <AgentOrb /> : null}
    <Link className="fs-nav__item" aria-current={module === "settings" ? "page" : undefined} to={APP_MODULES.settings.to}><NavigationIcon name={APP_MODULES.settings.icon} size={17} weight={module === "settings" ? "fill" : "regular"} /><span>{APP_MODULES.settings.label}</span></Link>
  </nav>;
}

/** Catalogs and document workspaces share the navigation; the assistant lives only in document workspaces. */
export function AppShell() {
  const guest = useGuestSession();
  const { pathname } = useLocation();
  const catalog = pathname === APP_MODULES.worlds.to || pathname === APP_MODULES.modules.to || pathname === APP_MODULES.rules.to;
  const matches = useMatches();
  const editor = matches.some(match => match.id === DOCUMENT_WORKSPACE_ROUTE_ID);
  const viewportFit = matches.some(match => match.handle === VIEWPORT_FIT_HANDLE);
  const requiresWideWindow = matches.some(match => match.handle === WIDE_WINDOW_HANDLE);

  const wideWindowBack = pathname.startsWith(APP_MODULES.modules.to)
    ? { to: APP_MODULES.modules.to, label: "返回模组列表" }
    : pathname.startsWith(APP_MODULES.worlds.to)
      ? { to: APP_MODULES.worlds.to, label: "返回世界列表" }
      : { to: APP_MODULES.rules.to, label: "返回规则列表" };

  const [compact, setCompact] = useState(() => window.matchMedia("(max-width: 1023px)").matches);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 1023px)");
    const update = () => { setCompact(media.matches); };

    media.addEventListener("change", update);

    return () => { media.removeEventListener("change", update); };
  }, []);

  if (guest) return <Navigate replace to={`/play/${guest.gameId}`} />;
  const workspaceClass = `workspace-content${pathname === "/" ? " hearth-workspace fs-scroll-reveal" : ""}${editor ? " studio-workspace-host" : ""}${viewportFit ? " viewport-fit-host" : ""}`;

  return <><AuthoringProvider enabled={editor}><div className="fs-app app-shell hearth-shell">
    <a className="skip-link" href="#workspace">跳到内容</a>
    <HearthNavigation showAssistant={editor} />
    <div className="app-body">
      <div id="workspace" className={workspaceClass} tabIndex={-1}>
        {catalog ? <div className="craft-destinations-wrap"><nav className="craft-destinations" aria-label="工坊资料库">{[APP_MODULES.modules, APP_MODULES.worlds, APP_MODULES.rules].map((item) =>
          <Link key={item.to} aria-current={pathname === item.to ? "page" : undefined} to={item.to}><NavigationIcon name={item.icon} size={16} weight={pathname === item.to ? "fill" : "regular"} />{item.label}</Link>
        )}</nav></div> : null}
        <Suspense fallback={<div className="query-loading" role="status"><div className="loading-line" /><div className="loading-line" /><small>正在加载…</small></div>}>
          <MotionReveal key={pathname} variant="fade" className={editor ? "studio-route-host" : viewportFit ? "route-motion-host is-viewport-fit" : "route-motion-host"}>
            <Outlet />
          </MotionReveal>
        </Suspense>
      </div>
    </div>
  </div></AuthoringProvider>
    {compact && requiresWideWindow ? <InteractionBoundary label="请放宽窗口"><main className="editor-window-notice"><Icon name="book" size={28} /><h1>请放宽窗口</h1><p>写世界和模组需要更宽的屏幕，请把窗口拉宽或换到电脑上。牌桌在手机上可以直接用。</p><Link className="fs-btn fs-btn--primary" to={wideWindowBack.to}><Icon name="back" size={16} />{wideWindowBack.label}</Link></main></InteractionBoundary> : null}
  </>;
}
