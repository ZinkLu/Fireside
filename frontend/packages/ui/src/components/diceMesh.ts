import { SEMANTIC_COLORS } from "@fireside/theme";
import type { DieModelKey, DieSides } from "./DieCanvas";
import type { DieView, getDiceStudio } from "./diceScene";

export const ROLL_DURATION_MS = 850;
const DEFAULT_ACCENT = SEMANTIC_COLORS.accent;
const poster = new URL("../assets/dice/faces.webp", import.meta.url).href;
const posterFirstCell: Partial<Record<DieSides, number>> = { 6: 0, 10: 6, 20: 16 };

export interface DiePalette {
  readonly hue: number;
  readonly stroke: string;
  readonly ink: string;
}

export function isDieSides(sides: number): sides is DieSides {
  return sides === 4 || sides === 6 || sides === 8 || sides === 10 || sides === 12 || sides === 20;
}

// Module-level shared observers avoid creating N ResizeObservers, N IntersectionObservers,
// and N MutationObservers across long transcripts containing dozens of RollCards.
const resizeHandlers = new WeakMap<Element, (width: number) => void>();
let sharedResizeObserver: ResizeObserver | undefined;

function observeResize(el: Element, handler: (width: number) => void): () => void {
  if (typeof ResizeObserver === "undefined") {
    handler(el instanceof HTMLCanvasElement ? el.width : 132);

    return () => { /* noop when ResizeObserver is unavailable */ };
  }

  sharedResizeObserver ??= new ResizeObserver((entries) => {
    for (const entry of entries) {
      resizeHandlers.get(entry.target)?.(entry.contentRect.width);
    }
  });

  resizeHandlers.set(el, handler);
  sharedResizeObserver.observe(el);

  return () => {
    resizeHandlers.delete(el);
    sharedResizeObserver?.unobserve(el);
  };
}

const visibilityHandlers = new WeakMap<Element, (visible: boolean) => void>();
let sharedIntersectionObserver: IntersectionObserver | undefined;

function observeVisibility(el: Element, handler: (visible: boolean) => void): () => void {
  if (typeof IntersectionObserver === "undefined") {
    handler(true);

    return () => { /* noop when IntersectionObserver is unavailable */ };
  }

  sharedIntersectionObserver ??= new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        visibilityHandlers.get(entry.target)?.(entry.isIntersecting);
      }
    },
    { rootMargin: "200px 0px" },
  );

  visibilityHandlers.set(el, handler);
  sharedIntersectionObserver.observe(el);

  return () => {
    visibilityHandlers.delete(el);
    sharedIntersectionObserver?.unobserve(el);
  };
}

interface ThemeScopeTracker {
  accent: string;
  readonly observer: MutationObserver;
  readonly listeners: Set<(accent: string) => void>;
}

const themeScopes = new WeakMap<Element, ThemeScopeTracker>();

function readScopeAccent(scope: Element): string {
  return getComputedStyle(scope).getPropertyValue("--accent").trim() || DEFAULT_ACCENT;
}

interface ThemeAccentSubscription {
  readonly initialAccent: string;
  readonly unsubscribe: () => void;
}

function subscribeThemeAccent(
  canvas: HTMLCanvasElement,
  onChange: (accent: string) => void,
): ThemeAccentSubscription {
  const scope = canvas.closest(".fs-theme-scope, .fs-roll-stage") ?? document.documentElement;
  let tracker = themeScopes.get(scope);

  if (!tracker) {
    const listeners = new Set<(accent: string) => void>();
    const initial = readScopeAccent(scope);

    const observer = new MutationObserver(() => {
      const next = readScopeAccent(scope);
      const current = themeScopes.get(scope);

      if (!current || next === current.accent) return;
      current.accent = next;

      for (const listener of current.listeners) listener(next);
    });

    observer.observe(scope, { attributes: true, attributeFilter: ["style", "data-theme"] });
    tracker = { accent: initial, observer, listeners };
    themeScopes.set(scope, tracker);
  }

  tracker.listeners.add(onChange);

  return {
    initialAccent: tracker.accent,
    unsubscribe: () => {
      const current = themeScopes.get(scope);

      if (!current) return;
      current.listeners.delete(onChange);

      if (current.listeners.size === 0) {
        current.observer.disconnect();
        themeScopes.delete(scope);
      }
    },
  };
}

let sharedReducedMotion: MediaQueryList | undefined;

function getReducedMotionQuery(): MediaQueryList {
  sharedReducedMotion ??= matchMedia("(prefers-reduced-motion: reduce)");

  return sharedReducedMotion;
}

/** Drag or hold an arrow key to inspect the model. Releasing restores the recorded face. */
function enableInspection(canvas: HTMLCanvasElement, rotate: (pitch: number, yaw: number) => void) {
  const events = new AbortController();
  const opts = { signal: events.signal };
  canvas.tabIndex = 0;
  canvas.setAttribute("aria-description", "按住拖动或使用方向键查看骰面，松开复位");
  let pointer: number | null = null;
  let x = 0;
  let y = 0;
  let pitch = 0;
  let yaw = 0;

  function reset() {
    pointer = null;
    pitch = yaw = 0;
    rotate(0, 0);
  }

  canvas.addEventListener("pointerdown", event => {
    if (event.button !== 0 || pointer !== null) return;
    pointer = event.pointerId;
    x = event.clientX;
    y = event.clientY;
    canvas.setPointerCapture(pointer);
  }, opts);
  canvas.addEventListener("pointermove", event => {
    if (event.pointerId !== pointer) return;
    const scale = Math.PI / Math.max(1, canvas.clientWidth);
    rotate((event.clientY - y) * scale, (event.clientX - x) * scale);
  }, opts);
  canvas.addEventListener("lostpointercapture", reset, opts);
  canvas.addEventListener("blur", reset, opts);
  canvas.addEventListener("keydown", event => {
    switch (event.key) {
      case "ArrowLeft": yaw -= 0.38; break;
      case "ArrowRight": yaw += 0.38; break;
      case "ArrowUp": pitch -= 0.38; break;
      case "ArrowDown": pitch += 0.38; break;
      default: return;
    }

    event.preventDefault();
    rotate(pitch, yaw);
  }, opts);
  canvas.addEventListener("keyup", event => {
    if (event.key.startsWith("Arrow")) reset();
  }, opts);

  return () => {
    events.abort();
    canvas.removeAttribute("tabindex");
    canvas.removeAttribute("aria-description");
  };
}

export function drawDie(
  canvas: HTMLCanvasElement,
  sides: number,
  value: number,
  rolling: boolean,
  onSettled?: () => void,
  inspectable = false,
  modelKey?: DieModelKey,
  ariaLabel?: string,
): (() => void) | undefined {
  if (!isDieSides(sides)) return;
  const zeroIndexed = modelKey === "D10T" || modelKey === "D10U";

  if (!Number.isInteger(value) || (zeroIndexed ? value < 0 || value > 9 : value < 1 || value > sides)) return;

  const baseCell = !zeroIndexed ? posterFirstCell[sides] : undefined;
  const fallback = baseCell !== undefined ? `url("${poster}")` : "none";

  if (baseCell !== undefined) {
    const cell = baseCell + value - 1;
    canvas.style.backgroundSize = "600% 600%";
    canvas.style.backgroundPosition = `${String(cell % 6 * 20)}% ${String(Math.floor(cell / 6) * 20)}%`;
  } else {
    canvas.style.backgroundSize = "";
    canvas.style.backgroundPosition = "";
  }

  canvas.style.backgroundImage = fallback;

  const ctx = canvas.getContext("2d");
  ctx?.clearRect(0, 0, canvas.width, canvas.height);

  const reduced = getReducedMotionQuery();
  const start = performance.now();
  let moving = rolling && !reduced.matches;
  let stopped = false;
  let frame = 0;
  let paint: Awaited<ReturnType<typeof getDiceStudio>>;
  let endInspection: (() => void) | undefined;
  let pitch = 0;
  let yaw = 0;
  let visible = typeof IntersectionObserver === "undefined";
  let hasSize = typeof ResizeObserver === "undefined";
  let dirty = true;
  let recoveredContext = false;
  const label = ariaLabel ?? `D${String(sides)}，${String(value)} 点`;

  const themeSub = subscribeThemeAccent(canvas, (nextAccent) => {
    view.accent = nextAccent;
    dirty = true;
    schedule();
  });

  const view: DieView = { sides, modelKey, value, pitch: 0, yaw: 0, twist: 0, lift: 0, accent: themeSub.initialAccent };

  function announce(message: string) {
    if (canvas.getAttribute("aria-hidden") !== "true") canvas.setAttribute("aria-label", message);
  }

  function finish() {
    if (!moving) return;
    moving = false;
    announce(label);

    if (rolling && !reduced.matches) canvas.classList.add("fs-motion-settle");
    onSettled?.();
  }

  function loadStudio() {
    if (!ctx || stopped) return;

    void import("./diceScene").then(module => stopped ? undefined : module.getDiceStudio()).then(studio => {
      if (stopped || !studio) return;
      paint = studio;

      if (inspectable && !endInspection) {
        endInspection = enableInspection(canvas, (x, y) => {
          pitch = x;
          yaw = y;
          dirty = true;
          schedule();
        });
      }

      dirty = true;
      schedule();
    }).catch(() => { /* The baked pose also works without WebGL or a model download. */ });
  }

  function render(now: number) {
    frame = 0;

    if (stopped) return;
    const t = moving && !reduced.matches ? Math.min(1, (now - start) / ROLL_DURATION_MS) : 1;

    if (t === 1 && moving) finish();

    if (!visible || !hasSize) return;
    const drift = (1 - t) ** 2;
    view.pitch = pitch + drift * 6.8;
    view.yaw = yaw + drift * 10.7;
    view.twist = drift * 2.8;
    view.lift = Math.sin(t * Math.PI) * 0.12;

    if (ctx && paint) {
      const drawn = paint(ctx, view);

      if (drawn) {
        dirty = false;
        canvas.style.backgroundImage = "none";
      } else {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        canvas.style.backgroundImage = fallback;
        paint = undefined;

        if (!recoveredContext) {
          recoveredContext = true;
          loadStudio();
        }
      }
    }

    if (t < 1 && paint) schedule();
  }

  function schedule() {
    if (frame || stopped) return;

    if (!visible && !moving) return;
    frame = requestAnimationFrame(render);
  }

  const stopResize = observeResize(canvas, (width) => {
    if (width <= 0) {
      hasSize = false;

      return;
    }

    hasSize = true;
    const pixels = Math.max(1, Math.min(640, Math.round(width * Math.min(devicePixelRatio, 2))));

    if (pixels !== canvas.width) {
      canvas.width = canvas.height = pixels;
      dirty = true;
    }

    if (dirty || moving) schedule();
  });

  const stopVisibility = observeVisibility(canvas, (nextVisible) => {
    visible = nextVisible;

    if (visible && (dirty || moving)) schedule();
  });

  const onReducedChange = () => {
    dirty = true;
    schedule();
  };

  announce(moving ? `D${String(sides)} 正在滚动` : label);

  // The table's presentation clock starts with the event, including on a cold asset load.
  const timer = moving ? window.setTimeout(() => {
    if (moving) finish();
    dirty = true;
    schedule();
  }, ROLL_DURATION_MS + 1) : undefined;

  if (!moving) onSettled?.();

  loadStudio();
  reduced.addEventListener("change", onReducedChange);

  return () => {
    stopped = true;
    cancelAnimationFrame(frame);
    window.clearTimeout(timer);
    stopResize();
    stopVisibility();
    themeSub.unsubscribe();
    reduced.removeEventListener("change", onReducedChange);
    endInspection?.();
    canvas.classList.remove("fs-motion-settle");
  };
}
