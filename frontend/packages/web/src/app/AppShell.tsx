import { Button } from "@fireside/ui";
import { Suspense, useEffect, useRef, useState } from "react";
import { Link, Navigate, NavLink, Outlet, useLocation, useMatch } from "react-router";
import { useChannels } from "../entities/channel";
import { Icon } from "../shared/ui/Icon";
import { useViewMode } from "../shared/view/viewStore";
import { useGuestSession } from "../shared/api/client";
import { AuthoringProvider } from "../features/authoring/AuthoringProvider";
import { ViewIndicator } from "../widgets/ViewIndicator";
import { AgentOrb } from "../widgets/AgentOrb";
import { APP_MODULES, appModuleOf, appModulesIn, type AppModuleKey } from "../shared/modules";

function LibraryNavigation() {
  const channels = useChannels();
  const location = useLocation();
  const active = appModuleOf(location.pathname, new URLSearchParams(location.search).get("view"));
  const recent = (channels.data ?? []).filter((c) => c.status === "active").sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 4);
  const link = (key: AppModuleKey) => {
    const m = APP_MODULES[key];
    const current = active === key;
    // 在模块首页上是 page；在它下面的详情页（某个世界、某部剧本）上只标出所属模块。
    const exact = `${location.pathname}${location.search}` === m.to;
    return <Link key={key} className={current ? "active" : ""} aria-current={current ? exact ? "page" : "true" : undefined} to={m.to}><Icon name={m.icon} />{m.label}{key === "stories" && channels.data ? <span className="nav-count">{channels.data.filter((c) => c.status !== "archived").length}</span> : null}</Link>;
  };
  return <>
    <nav className="primary-nav" aria-label="创作">{appModulesIn("创作").map(link)}</nav>
    <nav className="utility-nav" aria-label="工具">{appModulesIn("工具").map(link)}</nav>
    {recent.length > 0 ? <div className="recent-nav"><p className="nav-caption">最近的剧本</p><nav aria-label="最近的剧本">{recent.map((ch) => <NavLink key={ch.id} to={`/channels/${ch.id}`}><span className="story-dot" /> <span>{ch.title}</span></NavLink>)}</nav></div> : null}
  </>;
}

export function AppShell() {
  const guest = useGuestSession();
  const match = useMatch("/channels/:channelId/*");
  const view = useViewMode(match?.params.channelId);
  const [mobileOpen, setMobileOpen] = useState(false);
  const navigation = useRef<HTMLElement>(null);
  const [compact, setCompact] = useState(() => window.matchMedia("(max-width: 760px)").matches);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 760px)");
    const update = () => { setCompact(media.matches); };
    media.addEventListener("change", update);
    return () => { media.removeEventListener("change", update); };
  }, []);
  useEffect(() => {
    if (!mobileOpen || !compact) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    navigation.current?.querySelector<HTMLAnchorElement>("a")?.focus();
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMobileOpen(false);
      if (event.key === "Tab") {
        const links = navigation.current?.querySelectorAll<HTMLAnchorElement>("a");
        const first = links?.[0];
        const last = links?.[links.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
      }
    };
    window.addEventListener("keydown", close);
    return () => {
      window.removeEventListener("keydown", close);
      document.body.style.overflow = previousOverflow;
      document.getElementById("mobile-navigation-toggle")?.focus();
    };
  }, [mobileOpen, compact]);
  const location = useLocation();
  const isAuthor = view.kind === "author";
  const title = APP_MODULES[appModuleOf(location.pathname, new URLSearchParams(location.search).get("view"))].label;
  if (guest) return <Navigate replace to={guest.channelId ? `/theatre/${guest.channelId}` : "/join/resume"} />;
  return <AuthoringProvider key={isAuthor ? "author" : "role"} enabled={isAuthor}><div className={`app-shell${mobileOpen ? " nav-open" : ""}`}>
    <a className="skip-link" href="#workspace">跳到内容</a>
    {mobileOpen ? <Button className="sidebar-scrim" aria-label="关闭导航" onClick={() => { setMobileOpen(false); }} /> : null}
    <aside ref={navigation} id="app-navigation" inert={compact && !mobileOpen} className="app-sidebar" onClick={(e) => { if ((e.target as HTMLElement).closest("a")) setMobileOpen(false); }}>
      <Link to={isAuthor ? "/" : location.pathname} className="brand"><span className="brand-mark"><Icon name="flame" size={24} /></span><span>Fireside</span></Link>
      {isAuthor ? <LibraryNavigation /> : <p className="sidebar-role-note">角色视角：仅显示该角色可见的内容。</p>}
      <div className="sidebar-bottom">{isAuthor ? <NavLink to={APP_MODULES.settings.to}><Icon name={APP_MODULES.settings.icon} size={18} />{APP_MODULES.settings.label}</NavLink> : match?.params.channelId ? <ViewIndicator channelId={match.params.channelId} /> : null}</div>
    </aside>
    <div className="app-body" inert={compact && mobileOpen}>
      <header className="workspace-bar"><div><Button id="mobile-navigation-toggle" className="mobile-menu icon-button" aria-controls="app-navigation" aria-expanded={mobileOpen} onClick={() => { setMobileOpen(!mobileOpen); }} aria-label={mobileOpen ? "关闭导航" : "打开导航"}><Icon name="menu" /></Button><span className="workspace-crumb">Fireside</span><span className="crumb-divider">/</span><span>{title}</span></div><div className="workspace-right">{isAuthor && compact ? <AgentOrb placement="header" /> : null}<span className="avatar-mark" title={isAuthor ? "作者视角" : "角色视角"}>{view.kind === "seat" ? view.displayName.slice(0, 1) : "作"}</span>{view.kind === "seat" ? <span className="mobile-role-name">{view.displayName}</span> : null}</div></header>
      <div id="workspace" className={`workspace-content${location.pathname === "/assistant" ? " is-assistant" : ""}`} tabIndex={-1}><Suspense fallback={<div className="query-loading" role="status"><div className="loading-line" /><div className="loading-line" /><small>正在加载…</small></div>}><Outlet /></Suspense></div>
    </div>
    {isAuthor && !compact ? <AgentOrb /> : null}
  </div></AuthoringProvider>;
}
