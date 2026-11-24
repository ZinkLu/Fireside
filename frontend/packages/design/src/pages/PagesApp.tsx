import { MOCK_MODULES } from "@fireside/mock";
import { FIRESIDE_THEME, deriveAccentPalette, findModuleTheme, type ModuleThemeSpec } from "@fireside/theme";
import { Icon, ThemeScope } from "@fireside/ui";
import { useCallback, useEffect, useState } from "react";
import { CatalogPage } from "./CatalogPage";
import { EditorPage } from "./EditorPage";
import { HearthPage } from "./HearthPage";
import { LobbyPage } from "./LobbyPage";
import { TablePage } from "./TablePage";

/** Product page previews use the same shell as the application. */
type PageRoute =
  | { readonly kind: "hearth" }
  | { readonly kind: "catalog"; readonly moduleId: string | null }
  | { readonly kind: "lobby"; readonly moduleId: string; readonly from: "hearth" | "catalog" }
  | { readonly kind: "table"; readonly moduleId: string; readonly seatName: string }
  | { readonly kind: "editor"; readonly moduleId: string };

type ThemeOverride =
  | { readonly mode: "preset"; readonly presetId: string }
  | { readonly mode: "custom"; readonly hex: string };

function routeFromHash(): PageRoute {
  const hash = window.location.hash.replace(/^#\/?/, "");
  const first = MOCK_MODULES[0];
  if (hash === "catalog") return { kind: "catalog", moduleId: null };
  if (hash.startsWith("catalog/")) return { kind: "catalog", moduleId: hash.slice("catalog/".length) };
  if (hash.startsWith("lobby/")) return { kind: "lobby", moduleId: hash.slice("lobby/".length), from: "catalog" };
  if (hash === "table") return { kind: "table", moduleId: first.id, seatName: first.cast[0].name };
  if (hash === "editor") return { kind: "editor", moduleId: first.id };
  return { kind: "hearth" };
}

function hashOf(route: PageRoute): string {
  switch (route.kind) {
    case "hearth":
      return "#/hearth";
    case "catalog":
      return route.moduleId ? `#/catalog/${route.moduleId}` : "#/catalog";
    case "lobby":
      return `#/lobby/${route.moduleId}`;
    case "table":
      return "#/table";
    case "editor":
      return "#/editor";
  }
}

export function PagesApp() {
  const [route, setRouteState] = useState<PageRoute>(routeFromHash);
  const [wantedIds, setWantedIds] = useState<readonly string[]>([MOCK_MODULES[0].id]);
  const [themeOverrides, setThemeOverrides] = useState<Partial<Record<string, ThemeOverride>>>({});
  const [assistantOpen, setAssistantOpen] = useState(false);

  const setRoute = useCallback((next: PageRoute) => {
    setRouteState(next);
    const target = hashOf(next);
    if (window.location.hash !== target) window.history.replaceState(null, "", target);
    window.scrollTo(0, 0);
  }, []);

  useEffect(() => {
    const onHash = () => { setRouteState(routeFromHash()); };
    window.addEventListener("hashchange", onHash);
    return () => { window.removeEventListener("hashchange", onHash); };
  }, []);

  const resolveModuleTheme = useCallback((moduleId: string): ModuleThemeSpec => {
    const override = themeOverrides[moduleId];
    if (override?.mode === "preset") return findModuleTheme(override.presetId);
    if (override?.mode === "custom") {
      return {
        version: 1,
        id: `custom-${override.hex}`,
        name: "自定义主题色",
        tagline: `由创作者主色 ${override.hex} 自动推导`,
        colors: deriveAccentPalette(override.hex),
      };
    }
    return findModuleTheme(MOCK_MODULES.find((item) => item.id === moduleId)?.themeId);
  }, [themeOverrides]);

  const setPresetForModule = (moduleId: string, presetId: string) => {
    setThemeOverrides((prev) => ({ ...prev, [moduleId]: { mode: "preset", presetId } }));
  };
  const setCustomForModule = (moduleId: string, hex: string) => {
    setThemeOverrides((prev) => ({ ...prev, [moduleId]: { mode: "custom", hex } }));
  };
  const toggleWant = (moduleId: string) => {
    setWantedIds((prev) => (prev.includes(moduleId) ? prev.filter((id) => id !== moduleId) : [...prev, moduleId]));
  };
  const openTable = (moduleId: string, seatName?: string) => {
    const mod = MOCK_MODULES.find((m) => m.id === moduleId) ?? MOCK_MODULES[0];
    setRoute({ kind: "table", moduleId: mod.id, seatName: seatName ?? mod.cast[0].name });
  };

  // The full-screen table has its own toolbar.
  if (route.kind === "table") {
    return (
      <TablePage
        key={route.moduleId}
        moduleId={route.moduleId}
        seatName={route.seatName}
        theme={resolveModuleTheme(route.moduleId)}
        onSelectThemePreset={(presetId) => { setPresetForModule(route.moduleId, presetId); }}
        onSelectCustomColor={(hex) => { setCustomForModule(route.moduleId, hex); }}
        onExit={() => { setRoute({ kind: "hearth" }); }}
      />
    );
  }

  const navLink = (label: string, icon: "flame" | "book" | "quill", current: boolean, go: () => void) => (
    <button type="button" className="fs2-nav-link" aria-current={current ? "page" : undefined} onClick={go}>
      <Icon name={icon} size={16} weight={current ? (icon === "flame" ? "duotone" : "fill") : "regular"} />
      <span>{label}</span>
    </button>
  );

  return (
    <ThemeScope theme={FIRESIDE_THEME} className={route.kind === "editor" ? "fs2-shell fs2-shell--fill" : "fs2-shell"}>
      <header className="fs2-header">
        <div className="fs2-header-inner">
          <button type="button" className="fs2-brand" aria-label="Fireside 炉边" onClick={() => { setRoute({ kind: "hearth" }); }}>
            <Icon name="flame" size={26} weight="duotone" />
            <span className="fs2-brand-word">Fireside</span>
          </button>
          <nav className="fs2-nav" aria-label="主导航">
            {navLink("炉边", "flame", route.kind === "hearth", () => { setRoute({ kind: "hearth" }); })}
            {navLink("模组馆", "book", route.kind === "catalog" || route.kind === "lobby", () => { setRoute({ kind: "catalog", moduleId: null }); })}
            {navLink("创作", "quill", route.kind === "editor", () => { setRoute({ kind: "editor", moduleId: MOCK_MODULES[0].id }); })}
          </nav>
          <span className="fs2-spacer" />
          {route.kind === "editor" ? (
            <button type="button" className="fs2-orb-btn" aria-pressed={assistantOpen} onClick={() => { setAssistantOpen((open) => !open); }}>
              <Icon name="spark" size={17} weight="fill" />
              <span>创作助手</span>
            </button>
          ) : null}
          <span className="fs2-user-pill">
            <span className="fs2-user-avatar" aria-hidden="true">Z</span>
            <span>围炉玩家</span>
          </span>
        </div>
      </header>

      {route.kind === "hearth" ? (
        <HearthPage
          resolveTheme={resolveModuleTheme}
          onResumeGame={(moduleId) => { openTable(moduleId); }}
          onOpenModule={(moduleId) => { setRoute({ kind: "catalog", moduleId }); }}
          onStartModule={(moduleId) => { setRoute({ kind: "lobby", moduleId, from: "hearth" }); }}
          onOpenCatalog={() => { setRoute({ kind: "catalog", moduleId: null }); }}
        />
      ) : null}

      {route.kind === "catalog" ? (
        <CatalogPage
          selectedModuleId={route.moduleId}
          wantedIds={wantedIds}
          onToggleWant={toggleWant}
          resolveTheme={resolveModuleTheme}
          onSelectModule={(moduleId) => { setRoute({ kind: "catalog", moduleId }); }}
          onStartModule={(moduleId) => { setRoute({ kind: "lobby", moduleId, from: "catalog" }); }}
        />
      ) : null}

      {route.kind === "lobby" ? (
        <LobbyPage
          moduleId={route.moduleId}
          theme={resolveModuleTheme(route.moduleId)}
          onBack={() => { setRoute(route.from === "catalog" ? { kind: "catalog", moduleId: route.moduleId } : { kind: "hearth" }); }}
          onEnterTable={(moduleId, seatName) => { openTable(moduleId, seatName); }}
        />
      ) : null}

      {route.kind === "editor" ? (
        <EditorPage
          key={route.moduleId}
          moduleId={route.moduleId}
          themeId={resolveModuleTheme(route.moduleId).id}
          onSelectThemePreset={(presetId) => { setPresetForModule(route.moduleId, presetId); }}
          onLaunchTable={() => { openTable(route.moduleId); }}
          onExit={() => { setRoute({ kind: "hearth" }); }}
          assistantOpen={assistantOpen}
          onCloseAssistant={() => { setAssistantOpen(false); }}
        />
      ) : null}
    </ThemeScope>
  );
}
