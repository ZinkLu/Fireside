import tokens from "../tokens.json" with { type: "json" };

export type ThemeVariables = Record<`--${string}`, string>;

/** Module and campaign theme colors tint four dark surface levels, primary actions, and ambient accents. */
export interface ModuleThemeColors {
  readonly accent: string;
  readonly accentHover: string;
  readonly accentInk: string;
  readonly accentSoft: string;
  readonly accentLine: string;
  readonly onAccent: string;
  readonly focus: string;
  readonly fire: string;
  readonly brass: string;
  readonly bgSunken?: string;
  readonly bgBase?: string;
  readonly bgPanel?: string;
  readonly bgRaised?: string;
  readonly bgRaisedHover?: string;
  readonly bgOverlay?: string;
  readonly bgField?: string;
  readonly bgChip?: string;
  readonly text?: string;
  readonly text2?: string;
  readonly text3?: string;
  readonly lineControl?: string;
  readonly line?: string;
  readonly lineStrong?: string;
}

/** One JSON value inside a creator's theme extension payload. */
export type ModuleThemeValue = string | number | boolean | null | undefined | ModuleThemeValue[] | { readonly [key: string]: ModuleThemeValue };

/** Reserved creator extensions for fonts, paper textures, and component slots. */
export type ModuleThemeExtensions = Readonly<Record<string, ModuleThemeValue>>;

/** Serializable theme data bound to a module or game. */
export interface ModuleThemeSpec {
  readonly version: 1;
  readonly id: string;
  readonly name: string;
  readonly tagline: string;
  readonly colors: ModuleThemeColors;
  readonly extensions?: ModuleThemeExtensions;
}

const night = Object.fromEntries(tokens.color.tokens.map(({ name, value }) => [name, value.night]));

/** Canonical fallback semantic colors derived directly from tokens.json for JS/Canvas/WebGL consumers. */
export const SEMANTIC_COLORS = {
  accent: night.accent,
  success: night.success,
  danger: night.danger,
  warning: night.warning,
  critSuccess: night["crit-success"],
  critFail: night["crit-fail"],
  private: night.private,
  bgBase: night["bg-base"],
} as const;

const HEX6 = /^#[\da-f]{6}$/i;
const HEX8 = /^#[\da-f]{8}$/i;

function isValidHex(value: string): boolean {
  return HEX6.test(value) || HEX8.test(value);
}

function rgbOf(hex: string): [number, number, number] {
  return [
    parseInt(hex.slice(1, 3), 16),
    parseInt(hex.slice(3, 5), 16),
    parseInt(hex.slice(5, 7), 16),
  ];
}

function toHex(r: number, g: number, b: number): string {
  const clamp = (n: number) => Math.max(0, Math.min(255, Math.round(n))).toString(16).padStart(2, "0");

  return `#${clamp(r)}${clamp(g)}${clamp(b)}`;
}

function mixHex(a: string, b: string, ratioB: number): string {
  const [ar, ag, ab] = rgbOf(a);
  const [br, bg, bb] = rgbOf(b);
  const t = Math.max(0, Math.min(1, ratioB));

  return toHex(ar + (br - ar) * t, ag + (bg - ag) * t, ab + (bb - ab) * t);
}

/** Relative luminance as defined by WCAG 2.1. */
export function relativeLuminance(hex: string): number {
  const [r, g, b] = rgbOf(hex).map((channel) => {
    const c = channel / 255;

    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });

  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Contrast ratio between two six-digit hex colors. */
export function contrastRatio(a: string, b: string): number {
  const [hi, lo] = [relativeLuminance(a), relativeLuminance(b)].sort((x, y) => y - x);

  return (hi + 0.05) / (lo + 0.05);
}

interface CuratedSurfaceRamp {
  readonly bgSunken: string;
  readonly bgBase: string;
  readonly bgField: string;
  readonly bgPanel: string;
  readonly bgRaised: string;
  readonly bgOverlay: string;
  readonly bgRaisedHover: string;
  readonly bgChip: string;
  readonly text: string;
  readonly text2: string;
  readonly text3: string;
  readonly lineControl: string;
}

function deriveTintedSurfaces(tintHex: string): CuratedSurfaceRamp {
  const neutral = {
    sunken: "#09090b",
    base: "#0e0f12",
    field: "#121317",
    panel: "#16171c",
    raised: "#1c1e24",
    overlay: "#22242c",
    raisedHover: "#262932",
    chip: "#2b2e38",
  };

  const bgSunken = mixHex(neutral.sunken, tintHex, 0.015);
  const bgBase = mixHex(neutral.base, tintHex, 0.022);
  const bgField = mixHex(neutral.field, tintHex, 0.028);
  const bgPanel = mixHex(neutral.panel, tintHex, 0.032);
  const bgRaised = mixHex(neutral.raised, tintHex, 0.04);
  const bgOverlay = mixHex(neutral.overlay, tintHex, 0.045);
  const bgRaisedHover = mixHex(neutral.raisedHover, tintHex, 0.05);
  const bgChip = mixHex(neutral.chip, tintHex, 0.054);

  let text3 = mixHex("#949aa6", tintHex, 0.05);

  for (let step = 0; step < 8 && contrastRatio(text3, bgOverlay) < 4.8; step++) {
    text3 = mixHex(text3, "#ffffff", 0.08);
  }

  let lineControl = mixHex("#797f8d", tintHex, 0.05);

  for (let step = 0; step < 8 && contrastRatio(lineControl, bgRaisedHover) < 3.2; step++) {
    lineControl = mixHex(lineControl, "#ffffff", 0.08);
  }

  const text = mixHex("#f3f1ed", tintHex, 0.025);
  const text2 = mixHex("#b9bec7", tintHex, 0.045);

  return {
    bgSunken,
    bgBase,
    bgField,
    bgPanel,
    bgRaised,
    bgOverlay,
    bgRaisedHover,
    bgChip,
    text,
    text2,
    text3,
    lineControl,
  };
}

/** Derive dark module colors from a creator's accent, preserving a WCAG AA contrast ratio of at least 4.5:1. */
export function deriveAccentPalette(rawHex: string, baseDark?: string): ModuleThemeColors {
  const raw = HEX6.test(rawHex) ? rawHex.toLowerCase() : night.accent;
  const surfaces = deriveTintedSurfaces(raw);
  const safeBase = baseDark && HEX6.test(baseDark) ? baseDark.toLowerCase() : surfaces.bgBase;

  let accent = raw;

  for (let step = 0; step < 8 && relativeLuminance(accent) < 0.24; step++) {
    accent = mixHex(accent, "#ffffff", 0.16);
  }

  let accentInk = mixHex(accent, "#fffaf0", 0.16);

  for (let step = 0; step < 10 && contrastRatio(accentInk, surfaces.bgOverlay) < 4.7; step++) {
    accentInk = mixHex(accentInk, "#ffffff", 0.14);
  }

  const accentHover = mixHex(accent, "#ffffff", 0.2);
  const darkOn = night["on-accent"];
  const lightOn = night["bg-inverse"];
  const onAccent = contrastRatio(darkOn, accent) >= contrastRatio(lightOn, accent) ? darkOn : lightOn;

  const accentSoft = mixHex(safeBase, accent, 0.13);
  const accentLine = `${accent}42`;
  const fire = mixHex(accent, "#ffffff", 0.08);
  let brass = mixHex(accentInk, "#d8c3a5", 0.35);

  for (let step = 0; step < 8 && contrastRatio(brass, surfaces.bgOverlay) < 4.7; step++) {
    brass = mixHex(brass, "#ffffff", 0.12);
  }

  return {
    ...surfaces,
    accent,
    accentHover,
    accentInk,
    accentSoft,
    accentLine,
    onAccent,
    focus: accentHover,
    fire,
    brass,
  };
}

/** Default obsidian-slate and ember theme. */
export const FIRESIDE_THEME: ModuleThemeSpec = {
  version: 1,
  id: "fireside",
  name: "暗夜炉火",
  tagline: "冷岩黑曜石 · 琥珀主色 + 余烬微光",
  colors: {
    bgSunken: night["bg-sunken"],
    bgBase: night["bg-base"],
    bgField: night["bg-field"],
    bgPanel: night["bg-panel"],
    bgRaised: night["bg-raised"],
    bgOverlay: night["bg-overlay"],
    bgRaisedHover: night["bg-raised-hover"],
    bgChip: night["bg-chip"],
    text: night.text,
    text2: night["text-2"],
    text3: night["text-3"],
    lineControl: night["line-control"],
    accent: night.accent,
    accentHover: night["accent-hover"],
    accentInk: night["accent-ink"],
    accentSoft: night["accent-soft"],
    accentLine: night["accent-line"],
    onAccent: night["on-accent"],
    focus: night.focus,
    fire: night.fire,
    brass: night.brass,
  },
};

export const MODULE_THEME_PRESETS: readonly ModuleThemeSpec[] = [
  FIRESIDE_THEME,
  {
    version: 1,
    id: "cyberpunk-red",
    name: "赤红夜城",
    tagline: "冷钢夜底 · 霓虹赤红 + 冷青电光",
    colors: {
      bgSunken: "#08090c",
      bgBase: "#0c0e13",
      bgField: "#101218",
      bgPanel: "#14171f",
      bgRaised: "#1a1f29",
      bgOverlay: "#212632",
      bgRaisedHover: "#252b38",
      bgChip: "#2a3140",
      text: "#eff2f6",
      text2: "#b4bcc8",
      text3: "#9099a8",
      lineControl: "#757f90",
      accent: "#ee6b6e",
      accentHover: "#f68789",
      accentInk: "#f79799",
      accentSoft: "#2b1418",
      accentLine: "#ee6b6e45",
      onAccent: "#180a0b",
      focus: "#f68789",
      fire: "#49b6d6",
      brass: "#7ccde4",
    },
  },
  {
    version: 1,
    id: "zero-hour",
    name: "零时雨夜",
    tagline: "深藏青夜 · 冷青主色 + 幽靛星光",
    colors: {
      bgSunken: "#07090d",
      bgBase: "#0b0e14",
      bgField: "#0e121a",
      bgPanel: "#121821",
      bgRaised: "#18202c",
      bgOverlay: "#1e2736",
      bgRaisedHover: "#222d3e",
      bgChip: "#273346",
      text: "#edf3f8",
      text2: "#aebfd0",
      text3: "#8ea2b6",
      lineControl: "#72869b",
      accent: "#6ec2e4",
      accentHover: "#8fd2ec",
      accentInk: "#94d5ef",
      accentSoft: "#11222e",
      accentLine: "#6ec2e445",
      onAccent: "#08141a",
      focus: "#8fd2ec",
      fire: "#708ee8",
      brass: "#a0b8f4",
    },
  },
  {
    version: 1,
    id: "spring-pavilion",
    name: "雪夜春风亭",
    tagline: "墨青松烟 · 青瓷主色 + 烛火暖金",
    colors: {
      bgSunken: "#070a0a",
      bgBase: "#0b0f0f",
      bgField: "#0e1313",
      bgPanel: "#121918",
      bgRaised: "#182120",
      bgOverlay: "#1d2826",
      bgRaisedHover: "#222f2d",
      bgChip: "#273533",
      text: "#eef2ee",
      text2: "#b0beb9",
      text3: "#8fa09a",
      lineControl: "#73857f",
      accent: "#72ccb9",
      accentHover: "#92dacb",
      accentInk: "#96ddce",
      accentSoft: "#102420",
      accentLine: "#72ccb945",
      onAccent: "#081714",
      focus: "#92dacb",
      fire: "#dfb469",
      brass: "#e6c78c",
    },
  },
  {
    version: 1,
    id: "velvet-opera",
    name: "丝绒歌剧院",
    tagline: "深绛丝绒 · 香槟金 + 暗酒红幕光",
    colors: {
      bgSunken: "#0a080b",
      bgBase: "#0f0c10",
      bgField: "#141016",
      bgPanel: "#18131b",
      bgRaised: "#201a24",
      bgOverlay: "#27202c",
      bgRaisedHover: "#2c2432",
      bgChip: "#322938",
      text: "#f5eff2",
      text2: "#c2b6be",
      text3: "#9f929b",
      lineControl: "#82747e",
      accent: "#e5bc73",
      accentHover: "#f0ce90",
      accentInk: "#f2d194",
      accentSoft: "#291e14",
      accentLine: "#e5bc7345",
      onAccent: "#1a1207",
      focus: "#f0ce90",
      fire: "#c95472",
      brass: "#e698ac",
    },
  },
];

export function findModuleTheme(id: string | null | undefined): ModuleThemeSpec {
  if (!id) return FIRESIDE_THEME;

  return MODULE_THEME_PRESETS.find((preset) => preset.id === id) ?? FIRESIDE_THEME;
}

const COLOR_VAR_MAP: readonly [keyof ModuleThemeColors, `--${string}`][] = [
  ["accent", "--accent"],
  ["accentHover", "--accent-hover"],
  ["accentInk", "--accent-ink"],
  ["accentSoft", "--accent-soft"],
  ["accentLine", "--accent-line"],
  ["onAccent", "--on-accent"],
  ["focus", "--focus"],
  ["fire", "--fire"],
  ["brass", "--brass"],
  ["bgSunken", "--bg-sunken"],
  ["bgBase", "--bg-base"],
  ["bgPanel", "--bg-panel"],
  ["bgRaised", "--bg-raised"],
  ["bgRaisedHover", "--bg-raised-hover"],
  ["bgOverlay", "--bg-overlay"],
  ["bgField", "--bg-field"],
  ["bgChip", "--bg-chip"],
  ["text", "--text"],
  ["text2", "--text-2"],
  ["text3", "--text-3"],
  ["lineControl", "--line-control"],
  ["line", "--line"],
  ["lineStrong", "--line-strong"],
];

// Recalculate shadows that reference other variables within the local scope.
const scopedEffects: ThemeVariables = Object.fromEntries(tokens.shadow.tokens
  .filter(({ value }) => value.night.includes("var("))
  .map(({ name, value }) => [`--${name}`, value.night]));

/** Convert module theme colors to CSS variables for a container or root element. */
export function moduleThemeVariables(theme: ModuleThemeSpec): ThemeVariables {
  const vars: ThemeVariables = { ...scopedEffects };

  for (const [field, cssVar] of COLOR_VAR_MAP) {
    const value = theme.colors[field];

    if (value !== undefined && isValidHex(value)) {
      vars[cssVar] = value;
    }
  }

  if (vars["--accent-line"]) vars["--selection"] = vars["--accent-line"];

  return vars;
}

interface AppliedLayer {
  readonly id: symbol;
  readonly variables: ThemeVariables;
}

interface AppliedState {
  readonly original: Map<string, { value: string; priority: string }>;
  readonly layers: AppliedLayer[];
}

const appliedByElement = new WeakMap<HTMLElement, AppliedState>();

/** Apply CSS variables to a container. Idempotent cleanup supports nested scopes and out-of-order unmounting. */
export function applyVariables(element: HTMLElement, variables: ThemeVariables): () => void {
  let state = appliedByElement.get(element);

  if (!state) {
    state = { original: new Map(), layers: [] };
    appliedByElement.set(element, state);
  }

  const layer: AppliedLayer = { id: Symbol("fireside-theme"), variables };

  for (const [key, value] of Object.entries(variables)) {
    if (!state.original.has(key)) {
      state.original.set(key, {
        value: element.style.getPropertyValue(key),
        priority: element.style.getPropertyPriority(key),
      });
    }

    element.style.setProperty(key, value);
  }

  state.layers.push(layer);

  return () => {
    const current = appliedByElement.get(element);

    if (!current) return;
    const idx = current.layers.findIndex((item) => item.id === layer.id);

    if (idx < 0) return;
    current.layers.splice(idx, 1);

    for (const [key, orig] of current.original) {
      let nextValue: string | undefined;

      for (let i = current.layers.length - 1; i >= 0; i--) {
        const layerVars = current.layers[i].variables;

        if (key in layerVars) {
          // SAFETY: `original` keys are recorded from Object.entries(variables) where
          // variables is ThemeVariables, so every key is a `--`-prefixed custom property name.
          nextValue = layerVars[key as `--${string}`];
          break;
        }
      }

      if (nextValue !== undefined) {
        element.style.setProperty(key, nextValue);
      } else if (orig.value) {
        element.style.setProperty(key, orig.value, orig.priority);
      } else {
        element.style.removeProperty(key);
      }
    }

    if (current.layers.length === 0) {
      appliedByElement.delete(element);
    }
  };
}

/** Apply a module theme to a container and return its cleanup function. */
export function applyModuleTheme(element: HTMLElement, theme: ModuleThemeSpec): () => void {
  return applyVariables(element, moduleThemeVariables(theme));
}
