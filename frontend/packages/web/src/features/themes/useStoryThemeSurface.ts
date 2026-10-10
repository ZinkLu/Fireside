import { applyTheme, DEFAULT_THEME } from "@fireside/theme";
import { useLayoutEffect, useRef } from "react";
import { usePreferences } from "../../entities/settings";
import { useActiveStoryTheme } from "./activeTheme";

/** Story appearance belongs to the reading surface, while application controls stay stable. */
export function useStoryThemeSurface() {
  const surface = useRef<HTMLElement>(null);
  const preference = usePreferences().data?.theme ?? "system";
  const spec = useActiveStoryTheme() ?? DEFAULT_THEME;
  useLayoutEffect(() => {
    const element = surface.current;
    if (!element) return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    let cleanup: (() => void) | undefined;
    const apply = () => {
      cleanup?.();
      const mode = preference === "dark" || ((preference === "auto" || preference === "system") && media.matches) ? "dark" : "light";
      cleanup = applyTheme(element, spec, mode);
    };
    apply();
    media.addEventListener("change", apply);
    return () => { media.removeEventListener("change", apply); cleanup?.(); };
  }, [preference, spec]);
  return surface;
}
