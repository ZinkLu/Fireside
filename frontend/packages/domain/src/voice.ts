// 稿纸配音与声线的纯函数（design/10-backend/19-media.md §4.9）：一条记录该给什么操作、
// 一幕的配音概况、连播顺序、声线参数的中文标签与摘要。无 React / DOM / 网络。
import type { VoiceLine } from "@fireside/api-client";

/** 一条可配音记录在作者手里的下一步：配音 / 重配（声线改过）/ 重试（失败）/ 进行中；null = 已配好、无需操作。 */
export type VoiceLineAction = "voice" | "revoice" | "retry" | "busy";

export function voiceLineAction(line: VoiceLine | undefined): VoiceLineAction | null {
  if (!line) return null;
  if (line.status === "queued" || line.status === "running") return "busy";
  if (line.status === "failed") return "retry";
  if (!line.has_audio) return "voice";
  return line.stale ? "revoice" : null;
}

export interface VoiceSummary {
  total: number;
  voiced: number;
  missing: number;
  stale: number;
  active: number;
  failed: number;
}

export function voiceSummary(lines: readonly VoiceLine[]): VoiceSummary {
  const out: VoiceSummary = { total: lines.length, voiced: 0, missing: 0, stale: 0, active: 0, failed: 0 };
  for (const line of lines) {
    if (line.has_audio) out.voiced++;
    else out.missing++;
    if (line.has_audio && line.stale) out.stale++;
    if (line.status === "queued" || line.status === "running") out.active++;
    if (line.status === "failed") out.failed++;
  }
  return out;
}

/** 连播顺序：按稿纸顺序取有配音的记录；给了起点就从那条（含）开始，起点不在列表里时从头开始。 */
export function playbackQueue(eventIds: readonly string[], lines: ReadonlyMap<string, VoiceLine>, from?: string): string[] {
  const start = from ? eventIds.indexOf(from) : -1;
  return eventIds.slice(Math.max(0, start)).filter((id) => lines.get(id)?.has_audio === true);
}

const OPTION_LABELS: Record<string, string> = {
  voice: "声音",
  voice_id: "声音编号",
  speed: "语速",
  instructions: "风格说明",
};

/** 声线参数的中文标签；未知键原样显示（由模型目录声明，键随模型而变）。 */
export function voiceOptionLabel(key: string): string {
  return OPTION_LABELS[key] ?? key;
}

/** 由提供方固定、不交给作者调整的参数（例如输出格式）。 */
export function isHiddenVoiceOption(key: string): boolean {
  return key === "response_format";
}

/** 一行声线摘要：「声音 tenor · 语速 1.2 · 低沉沙哑…」。 */
export function voiceSettingsSummary(options: Readonly<Record<string, unknown>>): string {
  const parts: string[] = [];
  for (const [key, value] of Object.entries(options)) {
    if (isHiddenVoiceOption(key) || value === null || value === undefined || value === "") continue;
    if (key === "instructions" && typeof value === "string") parts.push(value.length > 16 ? `${value.slice(0, 16)}…` : value);
    else if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") parts.push(`${voiceOptionLabel(key)} ${String(value)}`);
  }
  return parts.join(" · ");
}

/** 试听台词的缺省：旁白给一句描写，人物用名字与简介自我介绍（不超过 60 字）。 */
export function defaultSampleText(name: string | null, summary?: string | null): string {
  if (!name) return "夜色渐深，港口的灯一盏盏亮了起来。";
  const intro = `我是${name}。${(summary ?? "").trim()}`;
  return intro.length > 60 ? `${intro.slice(0, 59)}…` : intro;
}
