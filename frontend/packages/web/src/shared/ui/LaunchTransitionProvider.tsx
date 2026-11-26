import type { ModuleThemeSpec } from "@fireside/theme";
import {
  LAUNCH_TRANSITION_TIMING,
  LaunchTransitionOverlay,
  launchTransitionVars,
  ThemeScope,
  type LaunchOrigin,
  type LaunchTransitionPhase,
} from "@fireside/ui";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { LaunchTransitionContext, type LaunchTransitionApi } from "./launchTransition";

const { expandMs: EXPAND_MS, settleMs: SETTLE_AFTER_NAV_MS, revealMs: REVEAL_MS } = LAUNCH_TRANSITION_TIMING;

interface ActiveTransition {
  phase: LaunchTransitionPhase;
  origin: LaunchOrigin;
  theme?: ModuleThemeSpec;
}

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Persists a pure-CSS concentric curtain and fire ring across route changes from Lobby to Table. */
export function LaunchTransitionProvider({ children }: { children: ReactNode }) {
  const [transition, setTransition] = useState<ActiveTransition | null>(null);

  const stateRef = useRef<{
    active: boolean;
    expanded: boolean;
    pendingNav: (() => void) | null;
    timers: number[];
  }>({ active: false, expanded: false, pendingNav: null, timers: [] });

  const clearTimers = useCallback(() => {
    for (const id of stateRef.current.timers) window.clearTimeout(id);
    stateRef.current.timers = [];
  }, []);

  const finishAndReveal = useCallback((onNavigate: () => void) => {
    onNavigate();

    // Wait briefly behind the solid obsidian cover so the incoming Table route finishes mounting before the concentric reveal begins.
    const settleTimer = window.setTimeout(() => {
      setTransition((current) => (current ? { ...current, phase: "revealing" } : null));

      const clearTimer = window.setTimeout(() => {
        stateRef.current.active = false;
        stateRef.current.expanded = false;
        stateRef.current.pendingNav = null;
        setTransition(null);
      }, REVEAL_MS);

      stateRef.current.timers.push(clearTimer);
    }, SETTLE_AFTER_NAV_MS);

    stateRef.current.timers.push(settleTimer);
  }, []);

  const cancel = useCallback(() => {
    clearTimers();
    stateRef.current.active = false;
    stateRef.current.expanded = false;
    stateRef.current.pendingNav = null;
    setTransition(null);
  }, [clearTimers]);

  const begin = useCallback((origin?: LaunchOrigin, theme?: ModuleThemeSpec) => {
    clearTimers();

    if (prefersReducedMotion()) {
      stateRef.current.active = false;
      stateRef.current.expanded = false;
      stateRef.current.pendingNav = null;
      setTransition(null);

      return;
    }

    const resolvedOrigin: LaunchOrigin = origin ?? {
      x: window.innerWidth / 2,
      y: window.innerHeight / 2,
      size: 30,
    };

    stateRef.current.active = true;
    stateRef.current.expanded = false;
    stateRef.current.pendingNav = null;
    setTransition({ phase: "expanding", origin: resolvedOrigin, theme });

    const expandTimer = window.setTimeout(() => {
      stateRef.current.expanded = true;
      const queued = stateRef.current.pendingNav;

      if (queued) {
        stateRef.current.pendingNav = null;
        finishAndReveal(queued);
      } else {
        setTransition((current) => (current ? { ...current, phase: "holding" } : null));
      }
    }, EXPAND_MS);

    stateRef.current.timers.push(expandTimer);
  }, [clearTimers, finishAndReveal]);

  const complete = useCallback((onNavigate: () => void) => {
    if (!stateRef.current.active) {
      onNavigate();

      return;
    }

    if (!stateRef.current.expanded) {
      stateRef.current.pendingNav = onNavigate;

      return;
    }

    finishAndReveal(onNavigate);
  }, [finishAndReveal]);

  useEffect(() => () => { clearTimers(); }, [clearTimers]);

  const value = useMemo<LaunchTransitionApi>(() => ({ begin, complete, cancel }), [begin, complete, cancel]);
  const revealing = transition?.phase === "revealing";

  const revealStyle = useMemo(
    () => (revealing ? launchTransitionVars(transition.origin) : undefined),
    [revealing, transition],
  );

  const backdrop = revealing ? (
    transition.theme ? (
      <ThemeScope theme={transition.theme}>
        <div className="fs-launch-backdrop" style={revealStyle} aria-hidden="true" />
      </ThemeScope>
    ) : (
      <div className="fs-launch-backdrop" aria-hidden="true" />
    )
  ) : null;

  return (
    <LaunchTransitionContext.Provider value={value}>
      {backdrop}
      <div
        className={revealing ? "fs-launch-host is-revealing" : "fs-launch-host"}
        style={revealStyle}
      >
        {children}
      </div>
      {transition && !revealing ? (
        transition.theme ? (
          <ThemeScope theme={transition.theme}>
            <LaunchTransitionOverlay phase={transition.phase} origin={transition.origin} />
          </ThemeScope>
        ) : (
          <LaunchTransitionOverlay phase={transition.phase} origin={transition.origin} />
        )
      ) : null}
    </LaunchTransitionContext.Provider>
  );
}
