import { MODULE_THEME_PRESETS, findModuleTheme } from "@fireside/theme";
import { Button, Drawer, Icon, Segmented, Select, ThemeScope } from "@fireside/ui";
import { useEffect, useLayoutEffect, useState } from "react";
import { applyFontSelection, readFontSelection, saveFontSelection, type FontSelection } from "../fontChoices";
import { ComponentsView } from "./ComponentsView";
import { FontPicker } from "./FontPicker";
import { TokensView } from "./TokensView";

/** Component, token and font previews. Product pages live in pages.html. */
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
  const [fonts, setFonts] = useState(readFontSelection);
  const [fontPickerOpen, setFontPickerOpen] = useState(false);
  const [cleanCapture, setCleanCapture] = useState(false);
  const theme = findModuleTheme(themeId);

  useLayoutEffect(() => { applyFontSelection(fonts); }, [fonts]);
  const showBilingualFonts = tab !== "components" || fonts.chinese.deferred === true || fonts.english.deferred === true;
  useEffect(() => { if (showBilingualFonts) void import("../bilingual-fonts.css"); }, [showBilingualFonts]);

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
  const selectFonts = (next: FontSelection) => {
    setFonts(next);
    saveFontSelection(next);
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
          <a className="wb-gallery-home" href="./index.html">Fireside 设计</a>
          <span className="wb-gallery-crumb">组件预览</span>
          <Segmented<GalleryTab>
            aria-label="组件预览视图"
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
          <Button size="sm" onClick={() => { setFontPickerOpen(true); }}>字体</Button>
          <Button size="sm" onClick={() => { setCleanCapture(true); }}>
            <Icon name="eye" size={14} />
            纯净截图模式
          </Button>
          <a className="wb-gallery-link" href="./pages.html">看页面</a>
        </header>
      )}

      <main className="fs2-page">
        {tab === "components" ? <ComponentsView /> : null}
        {tab === "tokens" ? <TokensView theme={theme} onSelectTheme={setThemeId} selection={fonts} onChange={selectFonts} /> : null}
        {tab === "spec" ? (
          <div style={{ display: "grid", gap: "var(--space-12)" }}>
            <TokensView theme={theme} onSelectTheme={setThemeId} selection={fonts} onChange={selectFonts} expandFontOptions />
            <hr />
            <ComponentsView />
          </div>
        ) : null}
      </main>

      <Drawer open={fontPickerOpen} title="字体" side="right" onClose={() => { setFontPickerOpen(false); }}>
        <FontPicker selection={fonts} onChange={selectFonts} compact />
      </Drawer>
    </ThemeScope>
  );
}
