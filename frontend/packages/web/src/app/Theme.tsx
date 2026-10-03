import { applyTheme, DEFAULT_THEME } from "@fireside/theme";
import { useLayoutEffect } from "react";
import { usePreferences } from "../entities/settings";
import { useActiveStoryTheme } from "../features/themes/activeTheme";

/** Outside route layouts so direct entry into the theatre uses the same saved appearance. */
export function Theme() {
  const theme = usePreferences().data?.theme ?? "system";
  const spec = useActiveStoryTheme() ?? DEFAULT_THEME;
  useLayoutEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const previousMode = document.documentElement.dataset.theme;
    let cleanup: (() => void) | undefined;
    const apply = () => {
      cleanup?.();
      const mode = theme === "dark" || ((theme === "auto" || theme === "system") && media.matches) ? "dark" : "light";
      document.documentElement.dataset.theme = mode;
      cleanup = applyTheme(document.documentElement, spec, mode);
    };
    apply();
    media.addEventListener("change", apply);
    return () => {
      media.removeEventListener("change", apply); cleanup?.();
      if (previousMode === undefined) delete document.documentElement.dataset.theme;
      else document.documentElement.dataset.theme = previousMode;
    };
  }, [theme, spec]);
  return null;
}
