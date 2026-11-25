import { MODULE_THEME_PRESETS, findModuleTheme } from "@fireside/theme";
import { Button, Icon, Segmented, Select, ThemeScope } from "@fireside/ui";
import { useEffect, useState } from "react";
import { ComponentsView } from "./ComponentsView";
import { TokensView } from "./TokensView";

/** Component, palette and motion gallery for @fireside/ui and @fireside/theme. */
type GalleryTab = "components" | "tokens" | "spec";

function tabFromHash(): GalleryTab {
  const hash = window.location.hash.replace(/^#\/?/, "");

  if (hash === "tokens") return "tokens";

  if (hash === "spec") return "spec";

  return "components";
}

export function GalleryApp() {
  const [tab, setTabState] = useState<GalleryTab>(tabFromHash);
  const [themeId, setThemeId] = useState("fireside");
  const [cleanCapture, setCleanCapture] = useState(false);
  const theme = findModuleTheme(themeId);

  useEffect(() => {
    const onHash = () => { setTabState(tabFromHash()); };

    window.addEventListener("hashchange", onHash);

    return () => { window.removeEventListener("hashchange", onHash); };
  }, []);

  const setTab = (next: GalleryTab) => {
    setTabState(next);
    window.history.replaceState(null, "", `#/${next}`);
    window.scrollTo(0, 0);
  };

  return (
    <ThemeScope theme={theme} className="fs2-shell">
      {cleanCapture ? (
        <button type="button" className="fs2-system-fab" onClick={() => { setCleanCapture(false); }}>
          <Icon name="close" size={14} />
          退出纯净截图模式
        </button>
      ) : (
        <header className="wb-gallery-bar">
          <span className="wb-gallery-home">
            <Icon name="flame" size={20} weight="duotone" />
            <span>Fireside 组件画廊</span>
          </span>
          <Segmented<GalleryTab>
            aria-label="组件画廊视图"
            value={tab}
            onChange={setTab}
            options={[
              { value: "components", label: "全部组件" },
              { value: "tokens", label: "样式与动效" },
              { value: "spec", label: "一页全览" },
            ]}
          />
          <span className="fs2-spacer" />
          <Select className="wb-theme-select" aria-label="画布主题" value={themeId} onChange={setThemeId}
            options={MODULE_THEME_PRESETS.map(({ id, name }) => ({ value: id, label: name }))} />
          <Button size="sm" onClick={() => { setCleanCapture(true); }}>
            <Icon name="eye" size={14} />
            纯净截图模式
          </Button>
        </header>
      )}

      <main className="fs2-page">
        {tab === "components" ? <ComponentsView /> : null}
        {tab === "tokens" ? <TokensView theme={theme} onSelectTheme={setThemeId} /> : null}
        {tab === "spec" ? (
          <div style={{ display: "grid", gap: "var(--space-12)" }}>
            <TokensView theme={theme} onSelectTheme={setThemeId} />
            <hr />
            <ComponentsView />
          </div>
        ) : null}
      </main>
    </ThemeScope>
  );
}
