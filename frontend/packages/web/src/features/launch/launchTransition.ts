import type { ModuleThemeSpec } from "@fireside/theme";
import type { LaunchOrigin } from "@fireside/play-ui";
import { createContext, useContext } from "react";

export interface LaunchTransitionApi {
  /** Begin expanding the concentric circular obsidian curtain from the clicked launch origin. */
  begin: (origin?: LaunchOrigin, theme?: ModuleThemeSpec) => void;
  /** Run navigation behind the obsidian curtain once expansion finishes, then open with a concentric circular reveal. */
  complete: (onNavigate: () => void) => void;
  /** Abort and clear the curtain (for example when opening a game fails). */
  cancel: () => void;
}

export const LaunchTransitionContext = createContext<LaunchTransitionApi>({
  begin: () => undefined,
  complete: (onNavigate) => { onNavigate(); },
  cancel: () => undefined,
});

export const useLaunchTransition = () => useContext(LaunchTransitionContext);
