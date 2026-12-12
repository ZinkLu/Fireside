import { SEMANTIC_COLORS } from "@fireside/theme";
import type { RollGrabPreview, RollStageEntry } from "../hooks/rollStageState";
import type { DiceTrayRenderer } from "@fireside/dice-stage/tray";
import {
  expandTrayDice,
  rollVerdictOf,
  type RollVerdictOutcome,
  type TrayDieSpec,
} from "./rollCheckModel.ts";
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

const OUTCOME_RIM_TOKEN = {
  "crit-success": { cssVar: "--crit-success", fallback: SEMANTIC_COLORS.critSuccess },
  "crit-fail": { cssVar: "--crit-fail", fallback: SEMANTIC_COLORS.critFail },
  success: { cssVar: "--success", fallback: SEMANTIC_COLORS.success },
  fail: { cssVar: "--danger", fallback: SEMANTIC_COLORS.danger },
  neutral: undefined,
} satisfies Record<RollVerdictOutcome, { readonly cssVar: string; readonly fallback: string } | undefined>;

function measureTargetCard(targetElementId?: string): ViewportRect | null {
  if (!targetElementId || typeof document === "undefined") return null;
  const anchor = document.getElementById(targetElementId);

  if (!anchor) return null;
  const card = anchor.matches("[data-roll-result]") ? anchor : anchor.querySelector("[data-roll-result]") ?? anchor;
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
  const scope = root ?? document.querySelector("[data-module-theme]") ?? document.documentElement;

  return getComputedStyle(scope).getPropertyValue(tokenName).trim() || fallback;
}

function resolveOutcomeRimTint(root: HTMLElement | null, outcome: RollVerdictOutcome): string | undefined {
  const token = OUTCOME_RIM_TOKEN[outcome];

  return token ? readThemeToken(root, token.cssVar, token.fallback) : undefined;
}


interface StageSnapshot {
  phase: RollStagePhase;
  poses: readonly SampledDiePose[];
  webglReady: boolean;
  flightPlan: FlightPlan | null;
  flightActive: boolean;
}

interface Viewport { width: number; height: number }

export class RollStageController {
  readonly viewport: Viewport;
  readonly initialSpecs: readonly TrayDieSpec[];
  readonly dieSize: number;
  private props: RollStageOverlayProps;
  private reduced: boolean;
  private state: StageSnapshot;
  private simulation: RollTraySimulation | null;
  private listeners = new Set<() => void>();
  private stage: HTMLElement | null = null;
  private renderer: DiceTrayRenderer | null = null;
  private frame = 0;
  private completionTimer = 0;
  private started = 0;
  private released = -Infinity;
  private completed = false;
  private pointer: { x: number; y: number; samples: PointerSample[] };

  constructor(props: RollStageOverlayProps, reduced: boolean, viewport: Viewport) {
    this.props = props;
    this.reduced = reduced;
    this.viewport = viewport;
    this.initialSpecs = this.specs();
    this.dieSize = computeTrayDieSize(viewport.width, viewport.height, this.initialSpecs.length);
    this.simulation = props.grab ? null : this.throw();
    this.pointer = { x: props.grab?.startX ?? viewport.width / 2, y: props.grab?.startY ?? viewport.height / 2, samples: [] };
    const phase = props.grab ? "grabbed" : reduced && props.entry ? "revealed" : "rolling";

    this.state = {
      phase, webglReady: false, flightPlan: null, flightActive: false,
      poses: this.simulation ? sampleRollTray(this.simulation, phase === "revealed" ? this.simulation.throwMs : 0) : this.held(0),
    };
  }

  getSnapshot = () => this.state;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);

    return () => { this.listeners.delete(listener); };
  };

  get revealAnchor() {
    return this.simulation ? computeRevealAnchor(this.simulation) : { x: this.viewport.width / 2, y: this.viewport.height / 2 };
  }

  private publish(value: Partial<StageSnapshot>) {
    this.state = { ...this.state, ...value };
    this.listeners.forEach(listener => { listener(); });
  }

  private specs() {
    return expandTrayDice(this.props.entry?.roll.formula ?? this.props.grab?.formula ?? "1d20", this.props.entry?.roll.dice);
  }

  private throw(vector?: ReturnType<typeof computeThrowVector>, now?: number) {
    const key = this.props.grab?.id ?? this.props.entry?.id ?? "roll";

    return simulateRollTray({
      viewportWidth: this.viewport.width, viewportHeight: this.viewport.height,
      sides: this.initialSpecs[0]?.sides ?? 20, faces: this.initialSpecs.map(spec => spec.value ?? 1),
      seedKey: now === undefined ? key : `${key}-${String(Math.round(now))}`, throwVector: vector,
    });
  }

  private held(now: number) {
    const { x, y, samples } = this.pointer;
    const vector = computeThrowVector(samples, x, y, now);

    return sampleGrabbedPoses({
      count: this.initialSpecs.length, sides: this.initialSpecs.map(spec => spec.sides),
      viewportWidth: this.viewport.width, viewportHeight: this.viewport.height, dieSize: this.dieSize,
      pointerX: x, pointerY: y, vx: vector.vx, vy: vector.vy, shakeEnergy: vector.shakeEnergy,
      elapsedSec: (now - this.started) / 1000,
    });
  }

  update(props: RollStageOverlayProps, reduced: boolean) {
    const previous = this.props.entry;
    this.props = props;
    this.reduced = reduced;

    if (previous !== props.entry && this.renderer) {
      this.renderer.setTargetSpecs(this.specs());

      if (this.state.phase === "revealed") this.renderOutcome();
    }
  }

  private renderOutcome() {
    if (!this.simulation || !this.props.entry) return;
    const { outcome } = rollVerdictOf(this.props.entry.roll);
    const poses = sampleRollTray(this.simulation, this.simulation.throwMs);
    this.renderer?.setOutcomeTint(resolveOutcomeRimTint(this.stage, outcome));
    this.renderer?.render(poses, outcome === "crit-success" || outcome === "crit-fail" ? 1 : 0.45);
    this.publish({ phase: "revealed", poses });
  }

  move(x: number, y: number, now: number) {
    if (this.state.phase !== "grabbed") return;
    this.pointer.x = x;
    this.pointer.y = y;
    this.pointer.samples = this.pointer.samples.filter(sample => now - sample.t <= 140);
    this.pointer.samples.push({ x, y, t: now });
  }

  release(x: number, y: number, now: number) {
    if (this.state.phase !== "grabbed") return;
    this.move(x, y, now);
    this.released = now;
    this.started = now;
    this.simulation = this.throw(computeThrowVector(this.pointer.samples, x, y, now), now);
    this.publish({ phase: "rolling" });
    this.props.onCommitGrab?.();
  }

  tick(now: number) {
    const { phase } = this.state;

    if (phase !== "grabbed" && (phase !== "rolling" || !this.simulation)) return;
    let poses;

    if (phase === "rolling" && this.simulation) {
      const elapsed = now - this.started;

      if (this.props.entry && (this.reduced || elapsed >= this.simulation.throwMs)) {
        this.renderOutcome();

        return;
      }

      const lock = this.simulation.lockMs;
      const time = !this.props.entry && elapsed >= lock ? lock + ((elapsed - lock) % 240) * 0.15 : elapsed;
      poses = sampleRollTray(this.simulation, time);
    } else poses = this.held(now);

    if (this.renderer) this.renderer.render(poses, phase === "grabbed" ? 0.25 : 0);
    else this.publish({ poses });
  }

  advance = (now = performance.now()) => {
    if (now - this.released < 180) return;

    if (this.state.phase === "rolling") {
      this.renderOutcome();

      return;
    }

    if (this.state.phase !== "revealed") return;
    const targetRect = measureTargetCard(this.props.entry?.targetElementId);
    const delta = targetRect ? computeCollapseDelta(targetRect, window.innerWidth, window.innerHeight, this.revealAnchor) : null;
    this.publish({ phase: "settling", flightPlan: { targetRect, fromX: delta?.fromX ?? 0, fromY: delta?.fromY ?? 0, fromScale: delta?.fromScaleX ?? 1.12 } });

    if (!this.stage) return;
    cancelAnimationFrame(this.frame);
    this.frame = requestAnimationFrame(() => { this.frame = requestAnimationFrame(() => { this.publish({ flightActive: true }); }); });
    this.completionTimer = window.setTimeout(this.finish, this.reduced ? 0 : ROLL_STAGE_SETTLE_MS);
  };

  private finish = () => {
    if (this.completed) return;
    this.completed = true;
    this.props.onComplete();
  };

  mount(stage: HTMLElement, host: HTMLElement) {
    this.stage = stage;
    this.started = performance.now();
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    stage.focus({ preventScroll: true });
    const listeners = new AbortController();
    const { signal } = listeners;

    const animate = (now: number) => {
      this.tick(now);

      if (this.state.phase === "rolling" || this.state.phase === "grabbed") this.frame = requestAnimationFrame(animate);
    };

    this.move(this.pointer.x, this.pointer.y, this.started);
    this.frame = requestAnimationFrame(animate);
    window.addEventListener("pointermove", event => { this.move(event.clientX, event.clientY, performance.now()); }, { signal });
    window.addEventListener("pointerup", event => { this.release(event.clientX, event.clientY, performance.now()); }, { signal });
    window.addEventListener("pointercancel", () => { if (this.state.phase === "grabbed") this.props.onCancelGrab?.(); }, { signal });
    window.addEventListener("resize", () => { this.renderer?.resize(window.innerWidth, window.innerHeight, this.simulation?.dieSize ?? this.dieSize); }, { signal });
    window.addEventListener("keydown", event => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;

      if (event.key === "Tab") {
        event.preventDefault();
        stage.focus({ preventScroll: true });

        return;
      }

      if (event.repeat || ![" ", "Enter", "Escape"].includes(event.key)) return;
      event.preventDefault();
      event.stopImmediatePropagation();

      if (event.key === "Escape" && this.state.phase === "grabbed") this.props.onCancelGrab?.();
      else if (event.key === "Escape" && this.state.phase === "settling") this.finish();
      else this.advance();
    }, { capture: true, signal });

    void this.mountRenderer(host, signal);

    return () => {
      listeners.abort();
      cancelAnimationFrame(this.frame);
      window.clearTimeout(this.completionTimer);
      this.renderer?.dispose();
      this.renderer = null;
      this.stage = null;

      if (previous?.isConnected && !previous.closest("[inert]")) previous.focus({ preventScroll: true });
    };
  }

  private async mountRenderer(host: HTMLElement, signal: AbortSignal) {
    try {
      const { mountDiceTray } = await import("@fireside/dice-stage/tray");

      signal.throwIfAborted();

      const renderer = await mountDiceTray(host, { specs: this.initialSpecs, viewportWidth: this.viewport.width,
        viewportHeight: this.viewport.height, dieSize: this.dieSize, accent: readThemeToken(this.stage, "--accent", SEMANTIC_COLORS.accent) });

      if (!renderer) return;

      if (signal.aborted) {
        renderer.dispose();

        return;
      }

      this.renderer = renderer;
      renderer.setTargetSpecs(this.specs());
      this.publish({ webglReady: true });

      if (this.state.phase === "revealed") this.renderOutcome();
      else this.tick(performance.now());
    } catch {
      // The DOM dice continue the same simulated trajectory when WebGL is unavailable.
    }
  }
}
