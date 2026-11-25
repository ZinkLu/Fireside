import type { DieSides } from "./DieCanvas";
import type { DieView, getDiceStudio } from "./diceScene";

export const ROLL_DURATION_MS = 850;
const poster = new URL("../assets/dice/faces.webp", import.meta.url).href;
const firstCell = { 6: 0, 10: 6, 20: 16 } as const;

export interface DiePalette {
  readonly hue: number;
  readonly stroke: string;
  readonly ink: string;
}

export function isDieSides(sides: number): sides is DieSides {
  return sides === 6 || sides === 10 || sides === 20;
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
): (() => void) | undefined {
  if (!isDieSides(sides) || !Number.isInteger(value) || value < 1 || value > sides) return;
  const cell = firstCell[sides] + value - 1;
  canvas.style.backgroundSize = "600% 600%";
  canvas.style.backgroundPosition = `${String(cell % 6 * 20)}% ${String(Math.floor(cell / 6) * 20)}%`;
  const fallback = `url("${poster}")`;
  canvas.style.backgroundImage = fallback;

  const ctx = canvas.getContext("2d");
  ctx?.clearRect(0, 0, canvas.width, canvas.height);
  const readAccent = () => getComputedStyle(canvas).getPropertyValue("--accent").trim() || "#f0a85b";
  const view: DieView = { sides, value, pitch: 0, yaw: 0, twist: 0, lift: 0, accent: readAccent() };
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const start = performance.now();
  let moving = rolling && !reduced.matches;
  let stopped = false;
  let frame = 0;
  let paint: Awaited<ReturnType<typeof getDiceStudio>>;
  let endInspection: (() => void) | undefined;
  let pitch = 0;
  let yaw = 0;
  const label = `D${String(sides)}，${String(value)} 点`;

  function announce(message: string) {
    if (canvas.getAttribute("aria-hidden") !== "true") canvas.setAttribute("aria-label", message);
  }

  function finish() {
    moving = false;
    announce(label);

    if (rolling && !reduced.matches) canvas.classList.add("fs-motion-settle");
    onSettled?.();
  }

  function render(now: number) {
    frame = 0;
    const t = moving && !reduced.matches ? Math.min(1, (now - start) / ROLL_DURATION_MS) : 1;
    const drift = (1 - t) ** 2;
    view.pitch = pitch + drift * 6.8;
    view.yaw = yaw + drift * 10.7;
    view.twist = drift * 2.8;
    view.lift = Math.sin(t * Math.PI) * 0.12;

    if (ctx && paint) {
      const drawn = paint(ctx, view);

      if (!drawn) ctx.clearRect(0, 0, canvas.width, canvas.height);
      canvas.style.backgroundImage = drawn ? "none" : fallback;
    }

    if (t < 1 && paint) schedule();

    if (t === 1 && moving) finish();
  }

  function schedule() {
    if (!frame && !stopped) frame = requestAnimationFrame(render);
  }

  function resize(width: number) {
    const pixels = Math.max(1, Math.min(640, Math.round(width * Math.min(devicePixelRatio, 2))));

    if (pixels !== canvas.width) canvas.width = canvas.height = pixels;
    schedule();
  }

  resize(canvas.clientWidth);
  const observer = new ResizeObserver(entries => { resize(entries[0].contentRect.width); });
  observer.observe(canvas);

  const theme = new MutationObserver(() => {
    view.accent = readAccent();
    schedule();
  });

  theme.observe(canvas.closest(".fs-theme-scope") ?? document.documentElement, { attributes: true, attributeFilter: ["style", "data-theme"] });
  announce(moving ? `D${String(sides)} 正在滚动` : label);
  // The table's presentation clock starts with the event, including on a cold asset load.
  const timer = moving ? window.setTimeout(schedule, ROLL_DURATION_MS + 1) : undefined;

  if (!moving) onSettled?.();

  if (ctx) {
    void import("./diceScene").then(module => stopped ? undefined : module.getDiceStudio()).then(studio => {
      if (stopped || !studio) return;
      paint = studio;

      if (inspectable) {
        endInspection = enableInspection(canvas, (x, y) => { pitch = x; yaw = y; schedule(); });
      }

      schedule();
    }).catch(() => { /* The baked pose also works without WebGL or a model download. */ });
  }

  reduced.addEventListener("change", schedule);

  return () => {
    stopped = true;
    cancelAnimationFrame(frame);
    window.clearTimeout(timer);
    observer.disconnect();
    theme.disconnect();
    reduced.removeEventListener("change", schedule);
    endInspection?.();
    canvas.classList.remove("fs-motion-settle");
  };
}
