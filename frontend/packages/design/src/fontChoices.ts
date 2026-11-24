import tokens from "@fireside/theme/tokens.json" with { type: "json" };

export interface FontChoice {
  readonly value: string;
  readonly label: string;
  readonly deferred?: boolean;
  readonly mono?: string;
  readonly variationSettings?: string;
  readonly license?: { readonly name: string; readonly url: string };
}

export const CHINESE_FONTS: readonly FontChoice[] = [
  { value: tokens.type.families.chinese, label: "未来荧黑" },
  { value: "LXGW 975 Yuan SC", label: "霞鹜 975 圆体", deferred: true },
  { value: "Noto Sans SC Variable", label: "思源黑体", deferred: true },
  { value: "Noto Serif SC Variable", label: "思源宋体", deferred: true },
  { value: "IBM Plex Sans SC", label: "IBM Plex Sans SC", deferred: true },
  { value: "Zhuque Fangsong", label: "朱雀仿宋（技术预览）", deferred: true },
  { value: "Yozai", label: "悠哉字体", deferred: true },
  { value: "Smiley Sans", label: "得意黑", deferred: true },
  { value: "LXGW WenKai Screen", label: "霞鹜文楷", deferred: true },
  { value: "ChillRoundM", label: "寒蝉半圆体" },
  {
    value: "TsangerYuYangT", label: "站酷仓耳渔阳体",
    license: { name: "仓耳授权声明", url: "https://tsanger.cn/product/196" },
  },
  {
    value: "HarmonyOS Sans SC", label: "鸿蒙黑体",
    license: { name: "HarmonyOS Sans 字体许可", url: "https://developer.huawei.com/consumer/cn/doc/design-guides/font-0000001828772001/" },
  },
  {
    value: "AlibabaPuHuiTi 3", label: "阿里巴巴普惠体 3.0",
    license: { name: "阿里巴巴字体授权", url: "https://www.alibabafonts.com/" },
  },
];

export const ENGLISH_FONTS: readonly FontChoice[] = [
  { value: tokens.type.families.english, label: "Rubik" },
  { value: "Source Sans 3", label: "Source Sans 3", deferred: true, mono: "Source Code Pro" },
  { value: "Source Serif 4", label: "Source Serif 4", deferred: true, mono: "Source Code Pro" },
  { value: "IBM Plex Sans", label: "IBM Plex Sans", deferred: true, mono: "IBM Plex Mono" },
  { value: "Plus Jakarta Sans Variable", label: "Plus Jakarta Sans", deferred: true },
  { value: "Figtree Variable", label: "Figtree" },
  { value: "Fraunces Variable", label: "Fraunces", variationSettings: '"SOFT" 100, "WONK" 0' },
  { value: "Manrope Variable", label: "Manrope" },
  { value: "Outfit Variable", label: "Outfit" },
];

export interface FontSelection {
  readonly chinese: FontChoice;
  readonly english: FontChoice;
}

export interface FontPickerProps {
  readonly selection: FontSelection;
  readonly onChange: (next: FontSelection) => void;
}

const STORAGE_KEY = "fireside.design.fonts";
export const DEFAULT_SELECTION: FontSelection = { chinese: CHINESE_FONTS[0], english: ENGLISH_FONTS[0] };
export const DEFAULT_MONO = tokens.type.families["mono-face"];

export function findFont(choices: readonly FontChoice[], value: unknown): FontChoice {
  return choices.find((choice) => choice.value === value) ?? choices[0];
}

export function readFontSelection(): FontSelection {
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null") as Partial<Record<keyof FontSelection | "version", unknown>> | null;
    // Earlier previews saved this pair on every visit, even before the user picked a font.
    if (!stored || (stored.version === undefined && stored.chinese === "LXGW 975 Yuan SC" && stored.english === "Rubik Variable")) {
      return DEFAULT_SELECTION;
    }
    return { chinese: findFont(CHINESE_FONTS, stored.chinese), english: findFont(ENGLISH_FONTS, stored.english) };
  } catch {
    return DEFAULT_SELECTION;
  }
}

export function applyFontSelection({ chinese, english }: FontSelection): void {
  const root = document.documentElement;
  root.style.setProperty("--font-chinese", `"${chinese.value}"`);
  root.style.setProperty("--font-english", `"${english.value}"`);
  root.style.setProperty("--font-mono-face", `"${english.mono ?? DEFAULT_MONO}"`);
  root.style.setProperty("--preview-variation", english.variationSettings ?? "normal");
}

export function saveFontSelection({ chinese, english }: FontSelection): void {
  try {
    if (chinese === DEFAULT_SELECTION.chinese && english === DEFAULT_SELECTION.english) {
      localStorage.removeItem(STORAGE_KEY);
    } else {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: 1, chinese: chinese.value, english: english.value }));
    }
  } catch {
    // The preview still works when the browser disables local storage.
  }
}
