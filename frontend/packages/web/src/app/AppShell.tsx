import { Button } from "@fireside/ui";
import { Suspense, useEffect, useRef, useState } from "react";
import { Link, Navigate, NavLink, Outlet, useLocation, useMatch } from "react-router";
import { useChannels } from "../entities/channel";
import { Icon } from "../shared/ui/Icon";
import { useViewMode } from "../shared/view/viewStore";
import { useGuestSession } from "../shared/api/client";
import { AuthoringProvider } from "../features/authoring/AuthoringProvider";
import { AgentOrb } from "../widgets/AgentOrb";

function LibraryNavigation() {
  const channels = useChannels();
  const location = useLocation();
  const section = new URLSearchParams(location.search).get("view");
  const home = location.pathname === "/";
  const worldActive = home && section === "worlds" || location.pathname.startsWith("/worlds/");
  const storyActive = home && section === "stories" || location.pathname.startsWith("/channels/");
  const recent = (channels.data ?? []).filter((c) => c.status === "active").sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 4);
  return <>
    <nav className="primary-nav" aria-label="创作空间">
      <Link className={home && !section ? "active" : ""} aria-current={home && !section ? "page" : undefined} to="/"><Icon name="home" />书房</Link>
      <Link className={worldActive ? "active" : ""} aria-current={worldActive ? "true" : undefined} to="/?view=worlds"><Icon name="world" />我的世界</Link>
      <Link className={storyActive ? "active" : ""} aria-current={storyActive ? "true" : undefined} to="/?view=stories"><Icon name="book" />全部剧本{channels.data ? <span className="nav-count">{channels.data.filter((c) => c.status !== "archived").length}</span> : null}</Link>
      <NavLink to="/works"><Icon name="archive" />作品库</NavLink>
    </nav>
    <nav className="utility-nav" aria-label="创作工具">
      <NavLink to="/assistant"><Icon name="spark" />创作助手</NavLink>
      <NavLink to="/import"><Icon name="upload" />导入作品</NavLink>
    </nav>
    {recent.length > 0 ? <div className="recent-nav"><p className="nav-caption">最近创作</p><nav aria-label="最近创作">{recent.map((ch) => <NavLink key={ch.id} to={`/channels/${ch.id}`}><span className="story-dot" /> <span>{ch.title}</span></NavLink>)}</nav></div> : null}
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
  const title = match ? "剧本工作台" : location.pathname.includes("worlds") ? "世界" : location.pathname === "/assistant" ? "创作助手" : location.pathname === "/settings" ? "偏好与设置" : location.pathname === "/import" ? "导入作品" : location.pathname.startsWith("/works") || location.pathname.startsWith("/work-versions/") ? "作品库" : "书房";
  if (guest) return <Navigate replace to={guest.channelId ? `/theatre/${guest.channelId}` : "/join/resume"} />;
  return <AuthoringProvider key={isAuthor ? "author" : "role"} enabled={isAuthor}><div className={`app-shell${mobileOpen ? " nav-open" : ""}`}>
    <a className="skip-link" href="#workspace">跳到内容</a>
    {mobileOpen ? <Button className="sidebar-scrim" aria-label="关闭导航" onClick={() => { setMobileOpen(false); }} /> : null}
    <aside ref={navigation} id="app-navigation" inert={compact && !mobileOpen} className="app-sidebar" onClick={(e) => { if ((e.target as HTMLElement).closest("a")) setMobileOpen(false); }}>
      <Link to={isAuthor ? "/" : location.pathname} className="brand"><span className="brand-mark"><Icon name="flame" size={24} /></span><span>Fireside</span></Link>
      {isAuthor ? <LibraryNavigation /> : <p className="sidebar-role-note">角色视角：仅显示该角色可见的内容。</p>}
      <div className="sidebar-bottom">{isAuthor ? <NavLink to="/settings"><Icon name="settings" size={18} />偏好与设置</NavLink> : null}</div>
    </aside>
    <div className="app-body" inert={compact && mobileOpen}>
      <header className="workspace-bar"><div><Button id="mobile-navigation-toggle" className="mobile-menu icon-button" aria-controls="app-navigation" aria-expanded={mobileOpen} onClick={() => { setMobileOpen(!mobileOpen); }} aria-label={mobileOpen ? "关闭导航" : "打开导航"}><Icon name="menu" /></Button><span className="workspace-crumb">Fireside</span><span className="crumb-divider">/</span><span>{title}</span></div><div className="workspace-right"><span className="avatar-mark" title={isAuthor ? "作者视角" : "角色视角"}>{isAuthor ? "作" : "角"}</span></div></header>
      <div id="workspace" className={`workspace-content${location.pathname === "/assistant" ? " is-assistant" : ""}`} tabIndex={-1}><Suspense fallback={<div className="query-loading" role="status"><div className="loading-line" /><div className="loading-line" /><small>正在加载…</small></div>}><Outlet /></Suspense></div>
    </div>
    {isAuthor ? <AgentOrb /> : null}
  </div></AuthoringProvider>;
}
