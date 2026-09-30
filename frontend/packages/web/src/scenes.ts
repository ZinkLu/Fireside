// 把一幕的消息（跨主公屏与子 channel）排成展示用的场景。纯函数，不碰网络。
// 术语包装（P6）：子 channel → 私下 / 桌外，导演指令 → 导演提示，裁定 channel → 裁定过程。

import type { ActLine, ActScene, LineKind } from "@fireside/ui";

import type { ActView } from "./api";
import type { Channel, Message, MessageKind } from "./domain";

type NameOf = (id: string | null | undefined) => string;

const LINE_KIND: Partial<Record<MessageKind, LineKind>> = {
  narration: "narration",
  downgraded_summary: "summary",
  adjudication: "adjudication",
  direction: "direction",
  ooc: "ooc",
};

function sceneFor(channel: Channel | undefined, nameOf: NameOf, viewer: string | null): Omit<ActScene, "id" | "lines"> {
  if (!channel || channel.kind === null) return { kind: "public" };
  const members = channel.member_character_ids.map(nameOf).join("、");
  switch (channel.kind) {
    case "private":
      return {
        kind: "private",
        title: `私下${channel.location ? `·${channel.location}` : ""}`,
        note: viewer ? `你与${channel.member_character_ids.filter((m) => m !== viewer).map(nameOf).join("、")}` : `只有${members}看得见`,
      };
    case "adjudication":
      return { kind: "adjudication", title: "裁定过程", note: "谁都看不见，只公开结果" };
    case "ooc":
      return { kind: "ooc", title: "桌外", note: "跳出角色的话，角色看不见" };
    default:
      return { kind: "director", title: "导演提示" };
  }
}

function toLine(m: Message, nameOf: NameOf): ActLine {
  return { id: m.id, kind: LINE_KIND[m.kind] ?? "action", speaker: nameOf(m.speaker_character_id), content: m.content };
}

/** 连续落在同一个 channel 的消息并成一场；导演提示单独成一场放在最前（它们在幕前下达）。 */
export function toScenes(view: ActView, nameOf: NameOf, viewer: string | null): ActScene[] {
  const subs = new Map(view.channels.map((c) => [c.id, c]));
  const scenes: ActScene[] = [];

  const director = view.messages.filter((m) => m.kind === "direction");
  if (director.length) {
    scenes.push({
      id: `${view.act.id}-director`,
      kind: "director",
      title: viewer ? "导演给你的私下提示" : "导演提示",
      note: viewer ? "只有你知道" : "每条只有收到它的角色看得见",
      lines: director.map((m) => ({
        id: m.id,
        speaker: viewer ? "" : `给${nameOf(subs.get(m.channel_id)?.member_character_ids[0])}`,
        content: m.content,
      })),
    });
  }

  let current: ActScene | null = null;
  let currentChannel = "";
  for (const m of view.messages) {
    if (m.kind === "direction") continue;
    if (!current || m.channel_id !== currentChannel) {
      current = { id: `${view.act.id}-${m.id}`, lines: [], ...sceneFor(subs.get(m.channel_id), nameOf, viewer) };
      currentChannel = m.channel_id;
      scenes.push(current);
    }
    current.lines.push(toLine(m, nameOf));
  }
  return scenes;
}

/** 人类回合的"在哪儿"：公开场合，或私下·地点（与谁）。 */
export function whereOf(view: ActView, channelId: string, who: string, nameOf: NameOf): string {
  const sub = view.channels.find((c) => c.id === channelId);
  if (!sub || sub.kind !== "private") return "公开场合，在场的人都听得见";
  const others = sub.member_character_ids.filter((m) => m !== who).map(nameOf).join("、");
  return `私下${sub.location ? `·${sub.location}` : ""}，只有${others}听得见`;
}
