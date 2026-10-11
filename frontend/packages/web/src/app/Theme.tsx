import { applyTheme, DEFAULT_THEME, themeVariables } from "@fireside/theme";
import { useLayoutEffect } from "react";
import { usePreferences } from "../entities/settings";

/** Outside route layouts so direct entry into the theatre uses the same saved appearance. */
export function Theme() {
  const theme = usePreferences().data?.theme ?? "system";
  useLayoutEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const previousMode = document.documentElement.dataset.theme;
    let cleanup: (() => void) | undefined;
    const apply = () => {
      cleanup?.();
      const mode = theme === "dark" || ((theme === "auto" || theme === "system") && media.matches) ? "dark" : "light";
      document.documentElement.dataset.theme = mode;
      cleanup = applyTheme(document.documentElement, DEFAULT_THEME, mode);
      // Mobile browser chrome follows the page instead of staying light in dark mode.
      document.querySelector('meta[name="theme-color"]')?.setAttribute("content", themeVariables(DEFAULT_THEME, mode)["--fs-color-bg"]);
    };
    apply();
    media.addEventListener("change", apply);
    return () => {
      media.removeEventListener("change", apply); cleanup?.();
      if (previousMode === undefined) delete document.documentElement.dataset.theme;
      else document.documentElement.dataset.theme = previousMode;
    };
  }, [theme]);
  return null;
}
