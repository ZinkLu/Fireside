/** Versioned, data-only contract shared with the server. Never store executable CSS. */
export interface ThemePalette {
  background: string;
  surface: string;
  panel: string;
  text: string;
  muted: string;
  border: string;
  accent: string;
  accent_text: string;
  danger: string;
  success: string;
  warning: string;
  info: string;
}

export interface ThemeBackground {
  kind: "solid" | "gradient" | "pattern";
  color: string;
  secondary: string;
  angle: number;
  pattern: "none" | "grain" | "grid";
  opacity: number;
}

export interface ThemeSpec {
  version: 1;
  light: ThemePalette;
  dark: ThemePalette;
  background: ThemeBackground;
  typography: "sans" | "serif";
  density: "comfortable" | "compact";
  radius: "soft" | "square" | "round";
}

export interface StoryTheme {
  channel_id: string;
  template_id: string | null;
  name: string;
  spec: ThemeSpec;
  source: "generated" | "template" | "custom";
  revision: number;
  created_at: string;
  updated_at: string;
}

export interface ThemeTemplate {
  id: string;
  name: string;
  description: string;
  spec: ThemeSpec;
  builtin: boolean;
  created_at: string;
  updated_at: string;
}

export type ThemeMode = "light" | "dark";
export type ThemeVariables = Record<`--${string}`, string>;

const LIGHT: ThemePalette = {
  background: "#f8f7f4", surface: "#fffefa", panel: "#f1f0e9",
  text: "#292d29", muted: "#62695e", border: "#d9ddd2",
  accent: "#536b54", accent_text: "#ffffff", danger: "#a04e42",
  success: "#426546", warning: "#856019", info: "#58638a",
};
const DARK: ThemePalette = {
  background: "#20241f", surface: "#292e27", panel: "#30362e",
  text: "#e6e9df", muted: "#adb5a6", border: "#53604b",
  accent: "#a6bb96", accent_text: "#20241f", danger: "#e8a59a",
  success: "#a2c496", warning: "#dcc088", info: "#aeb5d5",
};

export const DEFAULT_THEME: ThemeSpec = {
  version: 1,
  light: LIGHT,
  dark: DARK,
  background: { kind: "solid", color: LIGHT.background, secondary: LIGHT.panel, angle: 135, pattern: "none", opacity: 0.2 },
  typography: "serif",
  density: "comfortable",
  radius: "soft",
};

const HEX = /^#[\da-f]{6}$/i;
const PALETTE_KEYS = Object.keys(LIGHT) as (keyof ThemePalette)[];
const SANS = '"Inter", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif';
const SERIF = '"Iowan Old Style", "Palatino Linotype", "Songti SC", "STSong", "SimSun", "Noto Serif CJK SC", serif';
const MONO = '"SFMono-Regular", Consolas, "Liberation Mono", monospace';

function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function hex(value: unknown, fallback: string): string {
  return typeof value === "string" && HEX.test(value) ? value.toLowerCase() : fallback;
}

function finite(value: unknown, fallback: number, min: number, max: number): number {
  return typeof value === "number" && Number.isFinite(value) ? Math.min(max, Math.max(min, value)) : fallback;
}

function channels(color: string): [number, number, number] {
  const valid = hex(color, "#000000");
  return [parseInt(valid.slice(1, 3), 16), parseInt(valid.slice(3, 5), 16), parseInt(valid.slice(5, 7), 16)];
}

/** Relative luminance and contrast follow WCAG's sRGB definition. */
export function relativeLuminance(color: string): number {
  const [r, g, b] = channels(color).map(value => {
    const channel = value / 255;
    return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return r * 0.2126 + g * 0.7152 + b * 0.0722;
}

export function contrastRatio(first: string, second: string): number {
  const a = relativeLuminance(first);
  const b = relativeLuminance(second);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

export function mixColors(first: string, second: string, amount: number): string {
  const a = channels(first);
  const b = channels(second);
  const weight = finite(amount, 0, 0, 1);
  return `#${a.map((value, index) => Math.round(value * (1 - weight) + b[index] * weight).toString(16).padStart(2, "0")).join("")}`;
}

function minimumContrast(color: string, backgrounds: readonly string[]): number {
  return Math.min(...backgrounds.map(background => contrastRatio(color, background)));
}

/** Adjusts toward the nearest usable endpoint, retaining hue where possible. */
function readable(color: string, backgrounds: readonly string[], minimum = 4.6): string {
  if (minimumContrast(color, backgrounds) >= minimum) return color;
  const target = minimumContrast("#000000", backgrounds) >= minimumContrast("#ffffff", backgrounds) ? "#000000" : "#ffffff";
  let low = 0;
  let high = 1;
  for (let step = 0; step < 16; step += 1) {
    const weight = (low + high) / 2;
    if (minimumContrast(mixColors(color, target, weight), backgrounds) >= minimum) high = weight;
    else low = weight;
  }
  return mixColors(color, target, high);
}

/** Keep all surfaces within the mode's luminance range so one text color is readable. */
function surfaceColor(color: string, mode: ThemeMode): string {
  const isLight = mode === "light";
  const target = isLight ? "#ffffff" : "#000000";
  const usable = (candidate: string) => isLight ? relativeLuminance(candidate) >= 0.65 : relativeLuminance(candidate) <= 0.11;
  if (usable(color)) return color;
  let low = 0;
  let high = 1;
  for (let step = 0; step < 16; step += 1) {
    const weight = (low + high) / 2;
    if (usable(mixColors(color, target, weight))) high = weight;
    else low = weight;
  }
  return mixColors(color, target, high);
}

function normalizePalette(input: unknown, mode: ThemeMode): ThemePalette {
  const values = record(input);
  const fallback = mode === "light" ? LIGHT : DARK;
  const palette = { ...fallback };
  for (const key of PALETTE_KEYS) palette[key] = hex(values[key], fallback[key]);
  palette.background = surfaceColor(palette.background, mode);
  palette.surface = surfaceColor(palette.surface, mode);
  palette.panel = surfaceColor(palette.panel, mode);
  const backgrounds = [palette.background, palette.surface, palette.panel];
  palette.text = readable(palette.text, backgrounds);
  palette.muted = readable(palette.muted, backgrounds);
  for (const key of ["accent", "danger", "success", "warning", "info"] as const) {
    const soft = mixColors(palette.surface, palette[key], 0.1);
    palette[key] = readable(palette[key], [...backgrounds, soft]);
  }
  palette.accent_text = readable(palette.accent_text, [palette.accent]);
  return palette;
}

/** Validate before a write; rendering separately falls back safely for malformed or future data. */
export function validateThemeSpec(input: unknown): string[] {
  const value = record(input);
  const errors: string[] = [];
  if (value.version !== 1) errors.push("version");
  for (const mode of ["light", "dark"] as const) {
    const palette = record(value[mode]);
    for (const key of PALETTE_KEYS) if (typeof palette[key] !== "string" || !HEX.test(palette[key])) errors.push(`${mode}.${key}`);
  }
  const background = record(value.background);
  if (!["solid", "gradient", "pattern"].includes(String(background.kind))) errors.push("background.kind");
  if (!["none", "grain", "grid"].includes(String(background.pattern))) errors.push("background.pattern");
  for (const key of ["color", "secondary"]) if (typeof background[key] !== "string" || !HEX.test(background[key])) errors.push(`background.${key}`);
  for (const [key, max] of [["angle", 360], ["opacity", 1]] as const) {
    const number = background[key];
    if (typeof number !== "number" || !Number.isFinite(number) || number < 0 || number > max) errors.push(`background.${key}`);
  }
  if (value.typography !== "sans" && value.typography !== "serif") errors.push("typography");
  if (value.density !== "comfortable" && value.density !== "compact") errors.push("density");
  if (value.radius !== "soft" && value.radius !== "square" && value.radius !== "round") errors.push("radius");
  return errors;
}

export function normalizeThemeSpec(input: unknown): ThemeSpec {
  const candidate = record(input);
  const value = candidate.version === 1 ? candidate : record(DEFAULT_THEME);
  const background = record(value.background);
  return {
    version: 1,
    light: normalizePalette(value.light, "light"),
    dark: normalizePalette(value.dark, "dark"),
    background: {
      kind: background.kind === "gradient" || background.kind === "pattern" ? background.kind : "solid",
      color: hex(background.color, LIGHT.background),
      secondary: hex(background.secondary, LIGHT.panel),
      angle: finite(background.angle, 135, 0, 360),
      pattern: background.pattern === "grain" || background.pattern === "grid" ? background.pattern : "none",
      opacity: finite(background.opacity, 0.2, 0, 1),
    },
    typography: value.typography === "sans" ? "sans" : "serif",
    density: value.density === "compact" ? "compact" : "comfortable",
    radius: value.radius === "square" || value.radius === "round" ? value.radius : "soft",
  };
}

function backgroundColors(spec: ThemeSpec, mode: ThemeMode): [string, string, string] {
  const { background } = spec;
  const palette = spec[mode];
  // Background motifs remain subordinate to readable surfaces, especially in dark mode.
  const strength = background.opacity * (mode === "light" ? 0.28 : 0.14);
  const primary = surfaceColor(mixColors(palette.background, background.color, strength), mode);
  const secondary = surfaceColor(mixColors(palette.background, background.secondary, strength), mode);
  const mark = surfaceColor(mixColors(primary, palette.accent, strength * 0.32), mode);
  return [primary, secondary, mark];
}

function backgroundVariables(spec: ThemeSpec, mode: ThemeMode): ThemeVariables {
  const { background } = spec;
  const [primary, secondary, mark] = backgroundColors(spec, mode);
  return {
    "--fs-background-color": primary,
    "--fs-background-start": primary,
    "--fs-background-end": background.kind === "solid" ? primary : secondary,
    "--fs-background-angle": `${String(background.angle)}deg`,
    "--fs-background-grain": background.kind === "pattern" && background.pattern === "grain" ? mark : `${primary}00`,
    "--fs-background-grid": background.kind === "pattern" && background.pattern === "grid" ? mark : `${primary}00`,
    "--fs-background-image": "radial-gradient(var(--fs-background-grain) .6px, transparent .6px), linear-gradient(var(--fs-background-grid) 1px, transparent 1px), linear-gradient(90deg, var(--fs-background-grid) 1px, transparent 1px), linear-gradient(var(--fs-background-angle), var(--fs-background-start), var(--fs-background-end))",
    "--fs-background-size": "5px 5px, 32px 32px, 32px 32px, cover",
  };
}

const ALIASES: Record<string, string> = {
  bg: "color-bg", surface: "color-surface", paper: "color-surface", panel: "color-panel",
  ink: "color-text", muted: "color-muted", faint: "color-faint", line: "color-border",
  accent: "color-accent", "accent-hover": "color-accent-hover", "accent-soft": "color-accent-soft", "accent-text": "color-accent-text",
  danger: "color-danger", "danger-soft": "color-danger-soft", success: "color-success", warning: "color-warning", info: "color-info", indigo: "color-info",
  radius: "radius-md", shadow: "shadow-md", "font-ui": "font-ui", "font-serif": "font-narrative",
  "creative-green": "color-accent", "creative-ink": "color-text", "creative-muted": "color-muted", "creative-line": "color-border",
  "world-moss": "color-accent", "world-muted": "color-muted", "world-line": "color-border",
  "ty-bg": "color-bg", "ty-paper": "color-surface", "ty-panel": "color-panel", "ty-border": "color-border", "ty-border-soft": "color-border-soft",
  "ty-ink": "color-text", "ty-ink-brown": "color-text", "ty-dim": "color-muted", "ty-dim-2": "color-faint",
  "ty-accent": "color-accent", "ty-accent-deep": "color-accent-deep", "ty-accent-soft": "color-accent-border",
  "ty-draft": "color-accent", "ty-draft-glow": "color-accent-soft", "ty-danger-bg": "color-danger-soft", "ty-danger-ink": "color-danger", "ty-danger-border": "color-danger-border",
  "ty-private": "color-private", "ty-private-border": "color-private-border", "ty-private-ink": "color-private-text",
  "ty-gm": "color-gm", "ty-ooc": "color-ooc", "ty-font-ui": "font-ui", "ty-font-narrative": "font-narrative",
};

/** Pure, React-independent inline style map. Includes aliases so nested previews stay scoped. */
export function themeVariables(input: unknown = DEFAULT_THEME, mode: ThemeMode = "light"): ThemeVariables {
  const spec = normalizeThemeSpec(input);
  const palette = spec[mode];
  const raised = mixColors(palette.surface, "#ffffff", mode === "light" ? 0.35 : 0.025);
  const [backgroundStart, backgroundEnd, patternMark] = backgroundColors(spec, mode);
  // A gradient's middle may have lower luminance than either endpoint. The small
  // 4.6 contrast margin also covers sRGB channel rounding between sampled stops.
  const backgroundStops = Array.from({ length: 9 }, (_, index) => mixColors(backgroundStart, backgroundEnd, index / 8));
  const backgrounds = [palette.background, palette.surface, palette.panel, raised, patternMark, ...backgroundStops];
  const soft = (color: string) => mixColors(palette.surface, color, 0.1);
  const accentSoft = soft(palette.accent);
  const accent = readable(palette.accent, [...backgrounds, accentSoft]);
  const accentHover = mixColors(accent, mode === "light" ? "#000000" : "#ffffff", 0.12);
  const accentText = readable(palette.accent_text, [accent, accentHover]);
  const privateColor = soft(palette.info);
  const gm = soft(palette.warning);
  const radii = spec.radius === "square" ? [2, 3, 4] : spec.radius === "round" ? [12, 18, 24] : [6, 10, 14];
  const variables: ThemeVariables = {
    "--fs-color-scheme": mode,
    "--fs-color-bg": palette.background,
    "--fs-color-canvas": palette.background,
    "--fs-color-surface": palette.surface,
    "--fs-color-raised": raised,
    "--fs-color-panel": palette.panel,
    "--fs-color-overlay": palette.surface,
    "--fs-color-scrim": mode === "light" ? "#141c2566" : "#00000099",
    "--fs-color-text": readable(palette.text, backgrounds),
    "--fs-color-muted": readable(palette.muted, backgrounds),
    "--fs-color-faint": readable(mixColors(palette.muted, palette.surface, 0.12), backgrounds),
    "--fs-color-text-inverse": readable(palette.surface, [palette.text]),
    "--fs-color-border": palette.border,
    "--fs-color-border-soft": mixColors(palette.surface, palette.border, 0.55),
    "--fs-color-accent": accent,
    "--fs-color-accent-deep": accentHover,
    "--fs-color-accent-hover": accentHover,
    "--fs-color-accent-soft": accentSoft,
    "--fs-color-accent-text": accentText,
    "--fs-color-accent-border": mixColors(palette.surface, accent, 0.32),
    "--fs-color-focus": accent,
    "--fs-color-focus-ring": `${accent}40`,
    // Graph roles inherit contrast-adjusted semantic colors in every story scope.
    "--fs-color-graph-event": "var(--fs-color-accent)",
    "--fs-color-graph-entity": "var(--fs-color-info)",
    "--fs-color-graph-relation": "var(--fs-color-accent)",
    "--fs-color-graph-participation": "var(--fs-color-info)",
    "--fs-color-graph-temporal": "var(--fs-color-muted)",
    "--fs-color-graph-edge": "var(--fs-color-muted)",
    "--fs-color-graph-focus": "var(--fs-color-focus)",
    "--fs-color-selection": accent,
    "--fs-color-selection-text": accentText,
    "--fs-color-private": privateColor,
    "--fs-color-private-border": mixColors(palette.surface, palette.info, 0.32),
    "--fs-color-private-text": readable(palette.info, [privateColor]),
    "--fs-color-gm": gm,
    "--fs-color-gm-text": readable(palette.warning, [gm]),
    "--fs-color-ooc": palette.panel,
    "--fs-color-ooc-text": readable(palette.muted, [palette.panel]),
    "--fs-font-ui": SANS,
    "--fs-font-narrative": spec.typography === "serif" ? SERIF : SANS,
    "--fs-font-mono": MONO,
    "--fs-font-size-xs": "0.75rem",
    "--fs-font-size-sm": "0.8125rem",
    "--fs-font-size-md": "0.875rem",
    "--fs-font-size-lg": "1rem",
    "--fs-font-size-reading": "1.0625rem",
    "--fs-font-size-xl": "1.125rem",
    "--fs-font-size-2xl": "1.25rem",
    "--fs-font-size-3xl": "1.5rem",
    "--fs-font-size-display": "1.875rem",
    "--fs-line-height-tight": "1.35",
    "--fs-line-height-normal": "1.65",
    "--fs-line-height-relaxed": "1.9",
    "--fs-line-height-reading": "2",
    "--fs-font-weight-normal": "400",
    "--fs-font-weight-regular": "400",
    "--fs-font-weight-medium": "500",
    "--fs-font-weight-semibold": "600",
    "--fs-font-weight-bold": "700",
    "--fs-radius-sm": `${String(radii[0])}px`,
    "--fs-radius-md": `${String(radii[1])}px`,
    "--fs-radius-lg": `${String(radii[2])}px`,
    "--fs-radius-pill": "999px",
    "--fs-shadow-sm": `0 2px 4px ${mode === "light" ? "#1825190a" : "#00000026"}`,
    "--fs-shadow-md": `0 8px 32px ${mode === "light" ? "#1825190f" : "#00000040"}`,
    "--fs-shadow-lg": `0 24px 90px ${mode === "light" ? "#151d2340" : "#00000080"}`,
    "--fs-density": spec.density === "compact" ? "0.85" : "1",
    "--fs-control-height": spec.density === "compact" ? "34px" : "40px",
    "--fs-duration-fast": "150ms",
    "--fs-duration-normal": "220ms",
    "--fs-duration-theme": "700ms",
    "--fs-ease-theme": "cubic-bezier(.4, 0, .2, 1)",
    "--fs-ease-standard": "cubic-bezier(0.2, 0, 0, 1)",
    "--fs-ease-enter": "cubic-bezier(0.16, 1, 0.3, 1)",
    ...backgroundVariables(spec, mode),
  };
  for (const key of ["danger", "success", "warning", "info"] as const) {
    const backdrop = soft(palette[key]);
    const color = readable(palette[key], [...backgrounds, backdrop]);
    variables[`--fs-color-${key}`] = color;
    variables[`--fs-color-${key}-soft`] = backdrop;
    variables[`--fs-color-${key}-text`] = readable(color, [backdrop]);
    variables[`--fs-color-${key}-border`] = mixColors(palette.surface, color, 0.32);
  }
  for (let index = 1; index <= 12; index += 1) {
    variables[`--fs-space-${String(index)}`] = `${String(index * 4 * (spec.density === "compact" ? 0.85 : 1))}px`;
  }
  [accent, palette.info, palette.warning, palette.danger, palette.success, palette.muted].forEach((color, index) => {
    variables[`--fs-color-chart-${String(index + 1)}`] = color;
    variables[`--fs-chart-${String(index + 1)}`] = color;
  });
  for (const [alias, canonical] of Object.entries(ALIASES)) variables[`--${alias}`] = `var(--fs-${canonical})`;
  return variables;
}

/** The shell adopts only a story's palette and background; control geometry stays stable. */
export function storyChromeSpec(story: ThemeSpec): ThemeSpec {
  return { ...DEFAULT_THEME, light: story.light, dark: story.dark, background: story.background };
}

/** Reading surfaces inherit animated colors and override only their typography and geometry. */
export function surfaceThemeVariables(input: unknown = DEFAULT_THEME, mode: ThemeMode = "light"): ThemeVariables {
  return Object.fromEntries(Object.entries(themeVariables(input, mode)).filter(([key]) => /^--fs-(?:font-|line-height-|space-|radius-|control-height$|density$)/.test(key)));
}

export const THEME_TRANSITION_TOKENS = Object.entries(themeVariables(DEFAULT_THEME, "light"))
  .filter(([name, value]) => /^#[a-f0-9]{6}(?:[a-f0-9]{2})?$/i.test(value) || name === "--fs-background-angle")
  .map(([name]) => ({ name, syntax: name === "--fs-background-angle" ? "<angle>" as const : "<color>" as const }));

interface AppliedLayer { id: symbol; variables: ThemeVariables }
interface AppliedTheme {
  original: Map<string, { value: string; priority: string }>;
  layers: AppliedLayer[];
}
const applied = new WeakMap<HTMLElement, AppliedTheme>();

/** Partial layers may be disposed out of order, restoring every overridden property. */
export function applyVariables(element: HTMLElement, variables: ThemeVariables): () => void {
  const state = applied.get(element) ?? { original: new Map<string, { value: string; priority: string }>(), layers: [] };
  const layer = { id: Symbol("theme"), variables };
  for (const [key, value] of Object.entries(variables)) {
    if (!state.original.has(key)) state.original.set(key, { value: element.style.getPropertyValue(key), priority: element.style.getPropertyPriority(key) });
    element.style.setProperty(key, value);
  }
  state.layers.push(layer);
  applied.set(element, state);
  return () => {
    const index = state.layers.findIndex(candidate => candidate.id === layer.id);
    if (index < 0) return;
    state.layers.splice(index, 1);
    for (const [key, original] of state.original) {
      const latest = state.layers.slice().reverse().find(candidate => key in candidate.variables)?.variables[key as keyof ThemeVariables];
      if (latest !== undefined) element.style.setProperty(key, latest);
      else if (original.value) element.style.setProperty(key, original.value, original.priority);
      else element.style.removeProperty(key);
    }
    if (!state.layers.length) applied.delete(element);
  };
}

/** Apply a complete theme, including immediate local previews. */
export function applyTheme(element: HTMLElement, input: unknown = DEFAULT_THEME, mode: ThemeMode = "light"): () => void {
  return applyVariables(element, themeVariables(input, mode));
}
