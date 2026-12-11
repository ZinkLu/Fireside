import { paceLabels } from "@fireside/domain";
import { MODULE_THEME_PRESETS } from "@fireside/theme";
import {
  MOCK_DEMO_ROUNDS,
  PREVIEW_ROLL_PRESETS,
  type MockStoryItem,
  type PreviewRole,
  type PreviewScenario,
} from "./tablePreviewData";

export type LeftKey = "scene" | "card" | "book" | "archive" | "recap";

export type RightKey = "gm" | "messages" | "note" | "ooc";

export const ROLE_OPTIONS: { value: PreviewRole; label: string }[] = [
  { value: "player", label: "玩家 · 白小楼" },
  { value: "gm", label: "真人 GM" },
  { value: "spectator", label: "纯旁观" },
];

export const SCENARIO_OPTIONS: { value: PreviewScenario; label: string }[] = [
  { value: "idle", label: "等下一步" },
  { value: "myTurn", label: "轮到你" },
  { value: "reading", label: "未读推进" },
  { value: "typing", label: "打字保护" },
  { value: "roll", label: "待掷骰" },
  { value: "drafting", label: "AI 铺陈中" },
  { value: "waiting", label: "等他人" },
  { value: "paused", label: "已暂停" },
  { value: "error", label: "报错重试" },
  { value: "ended", label: "已结束" },
];

export const PREVIEW_ROLL_OPTIONS = PREVIEW_ROLL_PRESETS.map((preset) => ({
  value: preset.value,
  label: preset.shortLabel,
}));

export function buildDemoRoundItems(roundIndex: number, stamp: string): MockStoryItem[] {
  const round = MOCK_DEMO_ROUNDS[roundIndex % MOCK_DEMO_ROUNDS.length];

  return round.map((entry, idx) => ({
    ...entry,
    id: `evt_round_${stamp}_${String(idx)}`,
  }));
}

export type PreviewPace = "active" | "paused";

export const PACE_OPTIONS: { value: PreviewPace; label: string }[] = [
  { value: "active", label: paceLabels.active },
  { value: "paused", label: paceLabels.paused },
];

export const THEME_PRESET_OPTIONS = MODULE_THEME_PRESETS.map((preset) => ({
  id: preset.id,
  name: preset.name,
  accentColor: preset.colors.accent,
}));

export function leftKeysFor(role: PreviewRole, scenario: PreviewScenario): LeftKey[] {
  if (scenario === "ended") {
    return role === "player" ? ["recap", "card"] : ["recap", "book", "archive"];
  }

  if (role === "player") return ["scene", "card"];

  if (role === "gm") return ["scene", "book"];

  return ["scene", "book", "archive"];
}

export function rightKeysFor(role: PreviewRole, scenario: PreviewScenario): RightKey[] {
  if (scenario === "ended") {
    return role === "spectator" ? ["ooc"] : ["messages", "note"];
  }

  if (role === "player") return ["messages", "note"];

  if (role === "gm") return ["gm", "messages", "note"];

  return ["ooc"];
}

export function labelFor(key: LeftKey | RightKey, role: PreviewRole): string {
  switch (key) {
    case "scene":
      return "场记";
    case "recap":
      return "本局索引";
    case "card":
      return "人物";
    case "book":
      return "模组";
    case "archive":
      return "本局档案";
    case "gm":
      return "GM";
    case "messages":
      return "消息";
    case "note":
      return role === "gm" ? "主持记录" : "自由笔记本";
    case "ooc":
      return "场外讨论";
  }
}
