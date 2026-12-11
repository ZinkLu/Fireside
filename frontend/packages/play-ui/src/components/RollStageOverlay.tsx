/** Full-screen dice tray stage: optional wrist-fling grab mode, multi-bounce 3D physics, hero reveal, and click-to-collapse FLIP card morph. */
import { SEMANTIC_COLORS } from "@fireside/theme";
import { useCallback, useContext, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import type { RollGrabPreview, RollStageEntry } from "../hooks/rollStageState";
import { useReducedMotion } from "@fireside/ui";
import { ThemeStyleContext } from "@fireside/ui/primitives";
import type { DiceTrayRenderer } from "@fireside/dice-stage/tray";
import { RollCard } from "./RollCheck";
import {
  expandTrayDice,
  rollConditionText,
  rollVerdictOf,
  type RollData,
  type RollVerdictOutcome,
  type TrayDieSpec,
} from "./rollCheckModel";
import {
  computeCollapseDelta,
  computeRevealAnchor,
  computeThrowVector,
  computeTrayDieSize,
  ROLL_STAGE_SETTLE_MS,
  sampleGrabbedPoses,
  sampleRollTray,
  simulateRollTray,
  type PointerSample,
  type RollTraySimulation,
  type SampledDiePose,
  type ViewportRect,
} from "@fireside/dice-stage/physics";

export type { RollGrabPreview, RollStageEntry };

export type RollStagePhase = "grabbed" | "rolling" | "revealed" | "settling";

export interface RollStageOverlayProps {
  /** Authoritative roll entry (present immediately for auto-throws, or bound mid-flight after a manual wrist fling). */
  readonly entry: RollStageEntry | null;
  /** Optional manual grab preview when the player presses and holds / drags the roll button. */
  readonly grab?: RollGrabPreview;
  readonly onCommitGrab?: () => void;
  readonly onCancelGrab?: () => void;
  readonly onComplete: () => void;
}

interface FlightPlan {
  readonly targetRect: ViewportRect | null;
  readonly fromX: number;
  readonly fromY: number;
  readonly fromScale: number;
}

interface FlightStyle extends CSSProperties {
  "--flight-from-x"?: string;
  "--flight-from-y"?: string;
  "--flight-from-scale"?: string;
}

interface RevealStyle extends CSSProperties {
  "--reveal-x": string;
  "--reveal-y": string;
}

interface AuraStyle extends CSSProperties {
  "--aura-x": string;
  "--aura-y": string;
}

const OUTCOME_RIM_TOKEN = {
  "crit-success": { cssVar: "--crit-success", fallback: SEMANTIC_COLORS.critSuccess },
  "crit-fail": { cssVar: "--crit-fail", fallback: SEMANTIC_COLORS.critFail },
  success: { cssVar: "--success", fallback: SEMANTIC_COLORS.success },
  fail: { cssVar: "--danger", fallback: SEMANTIC_COLORS.danger },
  neutral: undefined,
} satisfies Record<RollVerdictOutcome, { readonly cssVar: string; readonly fallback: string } | undefined>;

function nonEmpty(value?: string): string | undefined {
  const trimmed = value?.trim();

  return trimmed && trimmed.length > 0 ? trimmed : undefined;
}

function measureTargetCard(targetElementId?: string): ViewportRect | null {
  if (!targetElementId || typeof document === "undefined") return null;
  const anchor = document.getElementById(targetElementId);

  if (!anchor) return null;
  const card = anchor.matches(".fs-roll--card") ? anchor : anchor.querySelector(".fs-roll--card") ?? anchor;
  const initial = card.getBoundingClientRect();

  if (initial.width <= 0 || initial.height <= 0) return null;

  if (initial.top < 40 || initial.bottom > window.innerHeight - 40) {
    card.scrollIntoView({ behavior: "auto", block: "nearest" });
  }

  const rect = card.getBoundingClientRect();

  if (rect.width <= 0 || rect.height <= 0) return null;

  return { left: rect.left, top: rect.top, width: rect.width, height: rect.height };
}

function readThemeToken(root: HTMLElement | null, tokenName: string, fallback: string): string {
  if (typeof window === "undefined") return fallback;
  const scope = root ?? document.querySelector(".fs-theme-scope") ?? document.documentElement;

  return getComputedStyle(scope).getPropertyValue(tokenName).trim() || fallback;
}

function resolveOutcomeRimTint(root: HTMLElement | null, outcome: RollVerdictOutcome): string | undefined {
  const token = OUTCOME_RIM_TOKEN[outcome];

  return token ? readThemeToken(root, token.cssVar, token.fallback) : undefined;
}

function buildBreakdownText(roll: RollData): string | null {
  if (roll.dice.length === 0) return null;
  const diceSum = roll.dice.reduce((sum, n) => sum + n, 0);
  const diff = roll.value - diceSum;

  if (roll.dice.length === 1 && diff === 0) return null;
  const left = roll.dice.join(" + ");

  if (diff > 0) return `${left} + ${String(diff)}`;

  if (diff < 0) return `${left} - ${String(Math.abs(diff))}`;

  return left;
}

/** Full-viewport ceremonial dice tray supporting auto-throws and press-and-hold wrist-flung 3D dice. */
export function RollStageOverlay(props: RollStageOverlayProps) {
  const sessionKey = props.grab ? props.grab.id : (props.entry?.id ?? "idle");

  if (!props.grab && !props.entry) return null;

  return <RollStageOverlayView key={sessionKey} {...props} />;
}

function RollStageOverlayView({
  entry,
  grab,
  onCommitGrab,
  onCancelGrab,
  onComplete,
}: RollStageOverlayProps) {
  const formula = entry?.roll.formula ?? grab?.formula ?? "1d20";
  const sessionId = grab?.id ?? entry?.id ?? "roll";

  const themeStyle = useContext(ThemeStyleContext);
  const reducedMotion = useReducedMotion();
  const [previousFocus] = useState(() => (typeof document !== "undefined" && document.activeElement instanceof HTMLElement ? document.activeElement : null));

  const [initialViewport] = useState(() => ({
    width: typeof window !== "undefined" ? window.innerWidth : 1280,
    height: typeof window !== "undefined" ? window.innerHeight : 800,
  }));

  const specs = useMemo<readonly TrayDieSpec[]>(
    () => expandTrayDice(formula, entry?.roll.dice),
    [entry?.roll.dice, formula],
  );

  // Freeze the initial mounted die list for the WebGL scene; values update dynamically via setTargetSpecs().
  const [initialSpecs] = useState<readonly TrayDieSpec[]>(() => specs);

  const dieSize = useMemo(
    () => computeTrayDieSize(initialViewport.width, initialViewport.height, initialSpecs.length),
    [initialSpecs.length, initialViewport.height, initialViewport.width],
  );

  const [simulation, setSimulation] = useState<RollTraySimulation | null>(() => (
    grab
      ? null
      : simulateRollTray({
          viewportWidth: initialViewport.width,
          viewportHeight: initialViewport.height,
          faces: initialSpecs.map((spec) => spec.value ?? 1),
          sides: initialSpecs[0]?.sides ?? 20,
          seedKey: sessionId,
        })
  ));

  const revealAnchor = useMemo(
    () => (simulation ? computeRevealAnchor(simulation) : { x: initialViewport.width / 2, y: initialViewport.height * 0.5 }),
    [initialViewport.height, initialViewport.width, simulation],
  );

  const verdict = useMemo(
    () => (entry ? rollVerdictOf(entry.roll) : { outcome: "neutral" as const, label: null }),
    [entry],
  );

  const needText = useMemo(
    () => rollConditionText(entry?.roll.target ?? grab?.target, entry?.roll.comparator ?? grab?.comparator),
    [entry?.roll.comparator, entry?.roll.target, grab?.comparator, grab?.target],
  );

  const breakdown = useMemo(() => (entry ? buildBreakdownText(entry.roll) : null), [entry]);
  const isCrit = verdict.outcome === "crit-success" || verdict.outcome === "crit-fail";
  const secret = Boolean(entry?.roll.secret);

  const [phase, setPhase] = useState<RollStagePhase>(() => (grab ? "grabbed" : reducedMotion && entry ? "revealed" : "rolling"));
  const [webglReady, setWebglReady] = useState(false);

  const [poses, setPoses] = useState<readonly SampledDiePose[]>(() => (
    simulation
      ? sampleRollTray(simulation, reducedMotion && entry ? simulation.throwMs : 0)
      : sampleGrabbedPoses({
          count: initialSpecs.length,
          sides: initialSpecs.map((spec) => spec.sides),
          viewportWidth: initialViewport.width,
          viewportHeight: initialViewport.height,
          dieSize,
          pointerX: grab?.startX ?? initialViewport.width / 2,
          pointerY: grab?.startY ?? initialViewport.height / 2,
          vx: 0,
          vy: 0,
          elapsedSec: 0,
          shakeEnergy: 0,
        })
  ));

  const [flightPlan, setFlightPlan] = useState<FlightPlan | null>(null);
  const [flightActive, setFlightActive] = useState(false);

  const stageRef = useRef<HTMLDivElement>(null);
  const canvasHostRef = useRef<HTMLDivElement>(null);
  const trayRef = useRef<DiceTrayRenderer | null>(null);
  const phaseRef = useRef<RollStagePhase>(phase);
  const entryRef = useRef<RollStageEntry | null>(entry);
  const specsRef = useRef<readonly TrayDieSpec[]>(specs);
  const simulationRef = useRef<RollTraySimulation | null>(simulation);
  const startTimeRef = useRef<number>(0);
  const releaseTimeRef = useRef<number>(0);

  const pointerRef = useRef<{ x: number; y: number; samples: PointerSample[] }>({
    x: grab?.startX ?? initialViewport.width / 2,
    y: grab?.startY ?? initialViewport.height / 2,
    samples: [],
  });

  const completeRef = useRef(onComplete);
  const commitGrabRef = useRef(onCommitGrab);
  const cancelGrabRef = useRef(onCancelGrab);
  const isCritRef = useRef(isCrit);
  const outcomeRef = useRef<RollVerdictOutcome>(verdict.outcome);

  useEffect(() => { completeRef.current = onComplete; }, [onComplete]);
  useEffect(() => { commitGrabRef.current = onCommitGrab; }, [onCommitGrab]);
  useEffect(() => { cancelGrabRef.current = onCancelGrab; }, [onCancelGrab]);
  useEffect(() => { phaseRef.current = phase; }, [phase]);
  useEffect(() => { entryRef.current = entry; }, [entry]);
  useEffect(() => { simulationRef.current = simulation; }, [simulation]);
  useEffect(() => { isCritRef.current = isCrit; }, [isCrit]);

  // Whenever server roll values arrive mid-flight, update target faces and rim light without remounting WebGL.
  useEffect(() => {
    specsRef.current = specs;
    trayRef.current?.setTargetSpecs(specs);
  }, [specs]);

  // Keep rim lighting neutral while grabbed/rolling so success/fail colors never spoil the outcome before settle.
  useEffect(() => {
    outcomeRef.current = verdict.outcome;
    const revealed = phase === "revealed" || phase === "settling";
    trayRef.current?.setOutcomeTint(revealed ? resolveOutcomeRimTint(stageRef.current, verdict.outcome) : undefined);
  }, [phase, verdict.outcome]);

  // Keep WebGL viewport crisp on resize without resetting the in-flight trajectory.
  useEffect(() => {
    const onResize = () => {
      trayRef.current?.resize(window.innerWidth, window.innerHeight, simulationRef.current?.dieSize ?? dieSize);
    };

    window.addEventListener("resize", onResize);

    return () => { window.removeEventListener("resize", onResize); };
  }, [dieSize]);

  const beginSettle = useCallback(() => {
    if (phaseRef.current === "settling") return;
    phaseRef.current = "settling";

    const targetRect = measureTargetCard(entryRef.current?.targetElementId);

    if (targetRect) {
      const delta = computeCollapseDelta(targetRect, window.innerWidth, window.innerHeight, revealAnchor);
      setFlightPlan({
        targetRect,
        fromX: delta.fromX,
        fromY: delta.fromY,
        fromScale: delta.fromScaleX,
      });
    } else {
      setFlightPlan({ targetRect: null, fromX: 0, fromY: 0, fromScale: 1.12 });
    }

    setFlightActive(false);
    setPhase("settling");
  }, [revealAnchor]);

  const fastForward = useCallback(() => {
    if (phaseRef.current === "grabbed") return;

    // Guard against the synthetic click immediately trailing a manual pointerup release.
    if (performance.now() - releaseTimeRef.current < 180) return;

    if (phaseRef.current === "rolling") {
      if (!entryRef.current || !simulationRef.current) return;
      phaseRef.current = "revealed";
      const settled = sampleRollTray(simulationRef.current, simulationRef.current.throwMs);
      setPoses(settled);
      trayRef.current?.setOutcomeTint(resolveOutcomeRimTint(stageRef.current, outcomeRef.current));
      trayRef.current?.render(settled, isCritRef.current ? 1 : 0.45);
      setPhase("revealed");
    } else if (phaseRef.current === "revealed") {
      beginSettle();
    }
  }, [beginSettle]);

  // Attach persistent Three.js full-viewport 3D dice tray (handles D4–D20, D100 pairs, AND 3D obsidian fate tokens for exotic dice).
  useEffect(() => {
    const host = canvasHostRef.current;

    if (!host) return;
    let cancelled = false;
    let mounted: DiceTrayRenderer | undefined;
    const accent = readThemeToken(stageRef.current, "--accent", SEMANTIC_COLORS.accent);

    void import("@fireside/dice-stage/tray").then(({ mountDiceTray }) => (
      cancelled
        ? undefined
        : mountDiceTray(host, {
            specs: initialSpecs,
            viewportWidth: initialViewport.width,
            viewportHeight: initialViewport.height,
            dieSize,
            accent,
          })
    )).then((renderer) => {
      if (cancelled) {
        renderer?.dispose();

        return;
      }

      if (!renderer) return;
      mounted = renderer;
      trayRef.current = renderer;
      renderer.setTargetSpecs(specsRef.current);
      setWebglReady(true);

      const sim = simulationRef.current;

      if (phaseRef.current === "revealed" && sim) {
        renderer.setOutcomeTint(resolveOutcomeRimTint(stageRef.current, outcomeRef.current));
        renderer.render(sampleRollTray(sim, sim.throwMs), isCritRef.current ? 1 : 0.45);
      } else if (phaseRef.current === "rolling" && sim) {
        renderer.setOutcomeTint(undefined);
        const elapsed = Math.max(0, performance.now() - startTimeRef.current);
        renderer.render(sampleRollTray(sim, elapsed), 0);
      }
    }).catch(() => { /* Faceted DOM 3D fallback stays active seamlessly when WebGL2 is unavailable. */ });

    return () => {
      cancelled = true;
      trayRef.current = null;
      mounted?.dispose();
    };
  }, [dieSize, initialSpecs, initialViewport.height, initialViewport.width]);

  // Phase 0 (manual wrist-fling): track pointer directly while holding dice in hand, launch on pointerup.
  useEffect(() => {
    if (phase !== "grabbed") return;
    const grabStart = performance.now();
    pointerRef.current.samples = [{ x: pointerRef.current.x, y: pointerRef.current.y, t: grabStart }];
    let frameId = 0;

    const onPointerMove = (event: PointerEvent) => {
      const now = performance.now();
      const ptr = pointerRef.current;
      ptr.x = event.clientX;
      ptr.y = event.clientY;
      ptr.samples.push({ x: event.clientX, y: event.clientY, t: now });

      while (ptr.samples.length > 0 && now - ptr.samples[0].t > 140) {
        ptr.samples.shift();
      }
    };

    const onPointerUp = (event: PointerEvent) => {
      if (phaseRef.current !== "grabbed") return;
      const now = performance.now();
      const ptr = pointerRef.current;
      ptr.x = event.clientX;
      ptr.y = event.clientY;
      ptr.samples.push({ x: event.clientX, y: event.clientY, t: now });

      const vector = computeThrowVector(ptr.samples, event.clientX, event.clientY, now);

      const sim = simulateRollTray({
        viewportWidth: initialViewport.width,
        viewportHeight: initialViewport.height,
        faces: initialSpecs.map((spec) => spec.value ?? 1),
        sides: initialSpecs[0]?.sides ?? 20,
        seedKey: `${sessionId}-${String(Math.round(now))}`,
        throwVector: vector,
      });

      releaseTimeRef.current = now;
      simulationRef.current = sim;
      phaseRef.current = "rolling";
      setSimulation(sim);
      setPhase("rolling");
      commitGrabRef.current?.();
    };

    const onPointerCancel = () => {
      if (phaseRef.current !== "grabbed") return;
      cancelGrabRef.current?.();
    };

    const tickGrab = (now: number) => {
      if (phaseRef.current !== "grabbed") return;
      const ptr = pointerRef.current;
      const vec = computeThrowVector(ptr.samples, ptr.x, ptr.y, now);

      const held = sampleGrabbedPoses({
        count: initialSpecs.length,
        sides: initialSpecs.map((spec) => spec.sides),
        viewportWidth: initialViewport.width,
        viewportHeight: initialViewport.height,
        dieSize,
        pointerX: ptr.x,
        pointerY: ptr.y,
        vx: vec.vx,
        vy: vec.vy,
        elapsedSec: (now - grabStart) / 1000,
        shakeEnergy: vec.shakeEnergy,
      });

      if (trayRef.current) {
        trayRef.current.render(held, 0.25);
      } else {
        setPoses(held);
      }

      frameId = requestAnimationFrame(tickGrab);
    };

    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerCancel);
    frameId = requestAnimationFrame(tickGrab);

    return () => {
      cancelAnimationFrame(frameId);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("pointercancel", onPointerCancel);
    };
  }, [dieSize, initialSpecs, initialViewport.height, initialViewport.width, phase, sessionId]);

  // Phase 1: drive the physics throw loop during phase === "rolling".
  useEffect(() => {
    if (phase !== "rolling" || !simulation) return;
    startTimeRef.current = performance.now();
    let frameId = 0;

    const tick = (now: number) => {
      if (phaseRef.current !== "rolling") return;
      const elapsed = now - startTimeRef.current;
      const waitingForServer = !entryRef.current;

      // If network is still pending near the very end of the throw, keep dice gently tumbling until the authoritative result arrives.
      const effectiveElapsed = waitingForServer && elapsed >= simulation.lockMs
        ? simulation.lockMs + ((elapsed - simulation.lockMs) % 240) * 0.15
        : elapsed;

      const sampled = sampleRollTray(simulation, effectiveElapsed);

      if (trayRef.current) {
        trayRef.current.render(sampled, 0);
      } else {
        setPoses(sampled);
      }

      if (!waitingForServer && (reducedMotion || elapsed >= simulation.throwMs)) {
        phaseRef.current = "revealed";
        const settled = sampleRollTray(simulation, simulation.throwMs);
        setPoses(settled);
        trayRef.current?.setOutcomeTint(resolveOutcomeRimTint(stageRef.current, outcomeRef.current));
        trayRef.current?.render(settled, isCritRef.current ? 1 : 0.45);
        setPhase("revealed");

        return;
      }

      frameId = requestAnimationFrame(tick);
    };

    frameId = requestAnimationFrame(tick);

    return () => { cancelAnimationFrame(frameId); };
  }, [phase, reducedMotion, simulation]);

  // Move keyboard focus into the modal roll stage on mount and restore it when the overlay closes.
  useEffect(() => {
    stageRef.current?.focus({ preventScroll: true });

    return () => {
      if (previousFocus?.isConnected && !previousFocus.closest("[inert]")) {
        previousFocus.focus({ preventScroll: true });
      }
    };
  }, [previousFocus]);

  // Phase 3: trigger FLIP collapse transition on next animation frame and notify completion when landed.
  useEffect(() => {
    if (phase !== "settling") return;

    let frame2 = 0;

    const frame1 = requestAnimationFrame(() => {
      frame2 = requestAnimationFrame(() => {
        setFlightActive(true);
      });
    });

    const timer = window.setTimeout(() => {
      completeRef.current();
    }, reducedMotion ? 0 : ROLL_STAGE_SETTLE_MS);

    return () => {
      cancelAnimationFrame(frame1);
      cancelAnimationFrame(frame2);
      window.clearTimeout(timer);
    };
  }, [phase, reducedMotion]);

  // Space / Enter / Escape fast-forwards rolling -> revealed -> settling (or Escape cancels an uncommitted grab).
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;

      if (event.key === "Tab") {
        event.preventDefault();
        stageRef.current?.focus({ preventScroll: true });

        return;
      }

      if (event.repeat) return;

      if (event.key === "Escape" && phaseRef.current === "grabbed") {
        event.preventDefault();
        event.stopImmediatePropagation();
        cancelGrabRef.current?.();

        return;
      }

      if (event.key === " " || event.key === "Enter" || event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();

        if (event.key === "Escape" && phaseRef.current === "settling") {
          completeRef.current();

          return;
        }

        fastForward();
      }
    };

    window.addEventListener("keydown", onKeyDown, true);

    return () => { window.removeEventListener("keydown", onKeyDown, true); };
  }, [fastForward]);

  const name = nonEmpty(entry?.actor) ?? nonEmpty(entry?.roll.actor) ?? nonEmpty(grab?.actor) ?? "有人";
  const reason = nonEmpty(entry?.roll.reason) ?? nonEmpty(grab?.reason);
  const roll = entry?.roll;

  const outcomeRevealed = phase === "revealed" || phase === "settling";

  const stageClasses = [
    "fs-roll-stage",
    `is-${phase}`,
    `is-${outcomeRevealed ? verdict.outcome : "neutral"}`,
    secret ? "is-hidden" : undefined,
  ].filter(Boolean).join(" ");

  const flightStyle: FlightStyle | undefined = flightPlan
    ? flightPlan.targetRect
      ? {
          left: `${String(flightPlan.targetRect.left)}px`,
          top: `${String(flightPlan.targetRect.top)}px`,
          width: `${String(flightPlan.targetRect.width)}px`,
          minHeight: `${String(flightPlan.targetRect.height)}px`,
          "--flight-from-x": `${String(flightPlan.fromX)}px`,
          "--flight-from-y": `${String(flightPlan.fromY)}px`,
          "--flight-from-scale": flightPlan.fromScale.toFixed(4),
        }
      : {
          "--flight-from-scale": flightPlan.fromScale.toFixed(4),
        }
    : undefined;

  const revealStyle: RevealStyle = {
    "--reveal-x": `${String(revealAnchor.x)}px`,
    "--reveal-y": `${String(revealAnchor.y)}px`,
  };

  const auraStyle: AuraStyle = {
    "--aura-x": `${String(revealAnchor.x)}px`,
    "--aura-y": `${String(revealAnchor.y)}px`,
  };

  const accessibleLabel = roll && outcomeRevealed
    ? `${name}${reason ? ` · ${reason}` : ""}，掷出 ${String(roll.value)}${verdict.label ? `，${verdict.label}` : ""}`
    : `${name}${reason ? ` · ${reason}` : ""}，${phase === "grabbed" ? "准备掷出" : "正在掷出"} ${formula}`;

  const hintText = phase === "grabbed"
    ? "甩动松手掷出 · Esc 取消"
    : phase === "rolling"
      ? (entry ? "点击跳过滚动" : "正在掷出…")
      : "点击屏幕收成卡片";

  const overlay = (
    <div
      ref={stageRef}
      data-testid="roll-stage" data-verdict={outcomeRevealed ? verdict.outcome : "neutral"} className={stageClasses}
      style={themeStyle}
      data-phase={phase}
      role="dialog"
      aria-modal="true"
      aria-label={accessibleLabel}
      tabIndex={-1}
      onClick={fastForward}
    >
      <span className="fs-sr" role="status" aria-live="polite">{accessibleLabel}</span>
      <div className="fs-roll-stage__backdrop" aria-hidden="true">
        <div className="fs-roll-stage__frame" />
        <div className="fs-roll-stage__aura" style={auraStyle} />
      </div>

      {/* Top quiet check header */}
      <header className="fs-roll-stage__header" aria-hidden="true">
        <div className="fs-roll-stage__title-row">
          <span className="fs-roll-stage__actor">{name}</span>
          {reason ? <span className="fs-roll-stage__sep">·</span> : null}
          {reason ? <strong className="fs-roll-stage__reason">{reason}</strong> : null}
          {secret ? <span className="fs-roll-stage__secret">暗骰</span> : null}
        </div>
        <div className="fs-roll-stage__sub">
          <span className="fs-roll-stage__formula">{formula}</span>
          {needText ? <span className="fs-roll-stage__need">{needText}</span> : null}
        </div>
      </header>

      {/* Full-viewport persistent 3D WebGL dice canvas host */}
      <div
        ref={canvasHostRef}
        className={`fs-roll-stage__canvas${webglReady ? " is-ready" : ""}`}
        aria-hidden="true"
      />

      {/* Faceted DOM 3D fallback used only when WebGL2 is unavailable */}
      {!webglReady ? (
        <div className="fs-roll-stage__dom-layer" aria-hidden="true">
          {poses.map((pose) => {
            const spec = specs.at(pose.index) ?? initialSpecs.at(pose.index);
            const left = initialViewport.width / 2 + pose.x;
            const top = initialViewport.height / 2 + pose.y;
            const scale = 1 + pose.z / 520;
            const shadowScale = 1 + pose.z / 260;
            const shadowOpacity = 0.45 / (1 + pose.z / 170);
            const resolvedVal = spec?.value;

            const displayValue = spec && resolvedVal !== null && resolvedVal !== undefined && (pose.settled || pose.lockBlend > 0.65)
              ? (spec.kind === "D10T" ? String(resolvedVal * 10).padStart(2, "0") : String(resolvedVal))
              : phase === "grabbed"
                ? "?"
                : spec && spec.sides > 1
                  ? String(((Math.abs(Math.round((pose.rx + pose.ry) * 3)) + pose.index) % spec.sides) + 1)
                  : "?";

            return (
              <div
                key={pose.index}
                className="fs-roll-stage__dom-anchor"
                style={{ left: `${String(left)}px`, top: `${String(top)}px` }}
              >
                <span
                  className="fs-roll-stage__dom-shadow"
                  style={{
                    width: `${String(Math.round(dieSize * 1.05))}px`,
                    height: `${String(Math.round(dieSize * 1.05))}px`,
                    opacity: shadowOpacity,
                    transform: `translate(-50%, -50%) translate3d(${String(Math.round(pose.z * 0.16))}px, ${String(Math.round(pose.z * 0.22))}px, 0) scale(${shadowScale.toFixed(3)})`,
                  }}
                />
                <span
                  className="fs-roll-stage__dom-die"
                  style={{
                    width: `${String(dieSize)}px`,
                    height: `${String(dieSize)}px`,
                    transform: `translate(-50%, -50%) scale(${scale.toFixed(3)}) rotateX(${(pose.rx * 0.55).toFixed(2)}rad) rotateY(${(pose.ry * 0.55).toFixed(2)}rad) rotateZ(${(pose.rz * 0.45).toFixed(2)}rad)`,
                  }}
                >
                  {spec && spec.sides > 0 ? <small className="fs-roll-stage__dom-sides">D{spec.sides}</small> : null}
                  <strong className="fs-roll-stage__dom-val">{displayValue}</strong>
                </span>
              </div>
            );
          })}
        </div>
      ) : null}

      {/* Hero score & verdict reveal anchored away from settled dice */}
      {roll ? (
        <div
          className={`fs-roll-stage__reveal${phase === "revealed" ? " is-shown" : ""}`}
          style={revealStyle}
          aria-hidden="true"
        >
          {breakdown ? <div className="fs-roll-stage__breakdown">{breakdown}</div> : null}
          <div className="fs-roll-stage__total">{roll.value}</div>
          {verdict.label ? (
            <div className="fs-roll-stage__verdict">
              <span className="fs-roll-stage__verdict-label">{verdict.label}</span>
              {needText ? <span className="fs-roll-stage__verdict-need">{needText}</span> : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Phase 3 FLIP morphing card contracting straight into the target feed RollCard */}
      {phase === "settling" && flightPlan && roll ? (
        <div
          className={`fs-roll-stage__flight${flightPlan.targetRect ? " has-target" : " is-fallback"}${flightActive ? " is-flying" : ""}`}
          style={flightStyle}
          aria-hidden="true"
        >
          <RollCard roll={roll} actor={entry.actor} className="fs-roll-stage__card-inner" />
        </div>
      ) : null}

      <p className={`fs-roll-stage__hint${phase === "revealed" || phase === "grabbed" ? " is-ready" : ""}`} aria-hidden="true">
        {hintText}
      </p>
    </div>
  );

  if (typeof document === "undefined") return null;

  return createPortal(overlay, document.body);
}
