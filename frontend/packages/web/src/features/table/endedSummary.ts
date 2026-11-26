import type { GameDetail, GameEvent, KnowledgeEntry, SeatPublic } from "@fireside/api-client";

type RollOutcome = NonNullable<GameEvent["detail"]["roll"]>;

export interface RevealedClueItem {
  key: string;
  title: string;
  text: string;
}

export interface CharacterLastLine {
  key: string;
  speaker: string;
  text: string;
  seatId: string | null;
}

export interface EndedSummaryData {
  durationLabel: string;
  sceneCount: number;
  rollCount: number;
  critSuccessCount: number;
  critFailCount: number;
  clues: RevealedClueItem[];
  lastLines: CharacterLastLine[];
}

/** Format an elapsed duration between two ISO timestamps into readable Chinese. */
export function formatDuration(startIso: string | null | undefined, endIso: string | null | undefined): string {
  if (!startIso || !endIso) return "片刻";

  const start = Date.parse(startIso);
  const end = Date.parse(endIso);

  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return "不到 1 分钟";

  const totalMinutes = Math.floor((end - start) / 60_000);

  if (totalMinutes < 1) return "不到 1 分钟";

  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;

  if (hours === 0) return `${String(minutes)} 分钟`;

  return minutes > 0 ? `${String(hours)} 小时 ${String(minutes)} 分钟` : `${String(hours)} 小时`;
}

/** Classify a roll outcome as a critical success, critical failure, or ordinary check. */
export function classifyRollCritical(roll: Pick<RollOutcome, "formula" | "dice" | "success">): "crit-success" | "crit-fail" | null {
  if (!roll.dice.length) return null;

  const dieMatch = /\b\d*d(\d+)/i.exec(roll.formula);
  const sides = dieMatch ? Number(dieMatch[1]) : 0;

  if (sides === 20) {
    if (roll.dice.includes(20) && roll.success !== false) return "crit-success";

    if (roll.dice.includes(1) && roll.success !== true) return "crit-fail";

    return null;
  }

  if (sides >= 6 && roll.dice.length === 1) {
    if (roll.dice[0] === sides && roll.success === true) return "crit-success";

    if (roll.dice[0] === 1 && roll.success === false) return "crit-fail";
  }

  return null;
}

function nonEmptyText(value: string | null | undefined, fallback: string): string {
  const trimmed = value?.trim();

  if (trimmed) return trimmed;

  return fallback;
}

type StateFieldValue = NonNullable<GameEvent["detail"]["state"]>["value"];

function isPrimitiveText(value: StateFieldValue): value is string | number | boolean {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean";
}

function formatStateVal(value: StateFieldValue): string {
  if (value === null || value === undefined) return "已清除";

  if (isPrimitiveText(value)) return String(value);

  return JSON.stringify(value);
}

function speakerLabel(seats: readonly Pick<SeatPublic, "id" | "name">[], event: Pick<GameEvent, "author_seat_id" | "detail">): string {
  if (event.detail.voice) return event.detail.voice;

  return seats.find((seat) => seat.id === event.author_seat_id)?.name ?? "有人";
}

function countScenes(events: readonly GameEvent[]): number {
  let sceneTransitions = 0;
  let storyBeforeFirstScene = false;
  let seenScene = false;

  for (const event of events) {
    if (event.kind === "scene") {
      sceneTransitions += 1;
      seenScene = true;
    } else if (!seenScene && (event.kind === "narration" || event.kind === "speech" || event.kind === "action")) {
      storyBeforeFirstScene = true;
    }
  }

  if (sceneTransitions === 0) return events.length > 0 ? 1 : 0;

  return sceneTransitions + (storyBeforeFirstScene ? 1 : 0);
}

/** Derive the complete end-of-game recap purely from the visible game detail, events, and revealed clues. */
export function computeEndedSummary(
  game: Pick<GameDetail, "created_at" | "updated_at" | "seats">,
  events: readonly GameEvent[],
  revealedKnowledge: readonly KnowledgeEntry[] = [],
): EndedSummaryData {
  const firstEventAt = events.at(0)?.created_at;
  const lastEventAt = events.at(-1)?.created_at;
  const startIso = firstEventAt && Date.parse(firstEventAt) < Date.parse(game.created_at) ? firstEventAt : game.created_at;
  const endIso = lastEventAt && Date.parse(lastEventAt) > Date.parse(game.updated_at) ? lastEventAt : game.updated_at;

  let rollCount = 0;
  let critSuccessCount = 0;
  let critFailCount = 0;

  const clues: RevealedClueItem[] = [];
  const clueSeen = new Set<string>();

  for (const event of events) {
    if (event.kind === "roll" && event.detail.roll) {
      rollCount += 1;
      const crit = classifyRollCritical(event.detail.roll);

      if (crit === "crit-success") critSuccessCount += 1;
      else if (crit === "crit-fail") critFailCount += 1;
    } else if (event.kind === "reveal") {
      const title = nonEmptyText(event.detail.knowledge_title, "一条线索");
      const text = event.text.trim();
      const dedupeKey = `${title}::${text}`;

      if (!clueSeen.has(dedupeKey)) {
        clueSeen.add(dedupeKey);
        clues.push({ key: event.id, title, text });
      }
    }
  }

  for (const entry of revealedKnowledge) {
    if (entry.source !== "revealed") continue;

    const title = nonEmptyText(entry.title, "一条线索");
    const text = entry.text.trim();
    const dedupeKey = `${title}::${text}`;

    if (!clueSeen.has(dedupeKey)) {
      clueSeen.add(dedupeKey);
      clues.push({ key: entry.id, title, text });
    }
  }

  const gmSeatIds = new Set(game.seats.flatMap((seat) => (seat.role === "gm" ? [seat.id] : [])));
  const lastByKey = new Map<string, CharacterLastLine>();

  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];

    if (event.kind !== "speech" && event.kind !== "action") continue;

    const text = event.text.trim();

    if (!text) continue;

    const voiced = Boolean(event.detail.voice.trim());

    if (!voiced && event.author_seat_id && gmSeatIds.has(event.author_seat_id)) continue;

    const speaker = speakerLabel(game.seats, event);
    const key = voiced ? `voice:${speaker}` : (event.author_seat_id ?? `speaker:${speaker}`);
    const existing = lastByKey.get(key);

    // Prefer spoken dialogue over a later silent action when both exist.
    if (!existing) {
      lastByKey.set(key, { key, speaker, text, seatId: voiced ? null : (event.author_seat_id ?? null) });
    } else if (event.kind === "speech" && !existing.text.startsWith("「")) {
      // Keep the most recent speech if the only recorded entry was an action.
      continue;
    }
  }

  // Re-scan specifically for speech first so a final action does not hide a character's last spoken line.
  const speechByKey = new Map<string, CharacterLastLine>();

  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];

    if (event.kind !== "speech") continue;

    const text = event.text.trim();

    if (!text) continue;

    const voiced = Boolean(event.detail.voice.trim());

    if (!voiced && event.author_seat_id && gmSeatIds.has(event.author_seat_id)) continue;

    const speaker = speakerLabel(game.seats, event);
    const key = voiced ? `voice:${speaker}` : (event.author_seat_id ?? `speaker:${speaker}`);

    if (!speechByKey.has(key)) {
      speechByKey.set(key, { key, speaker, text, seatId: voiced ? null : (event.author_seat_id ?? null) });
    }
  }

  const merged = new Map<string, CharacterLastLine>(lastByKey);

  for (const [key, line] of speechByKey) merged.set(key, line);

  const seatOrder = new Map(game.seats.map((seat, idx) => [seat.id, idx]));

  const lastLines = [...merged.values()].sort((a, b) => {
    const orderA = a.seatId ? (seatOrder.get(a.seatId) ?? 999) : 1000;
    const orderB = b.seatId ? (seatOrder.get(b.seatId) ?? 999) : 1000;

    return orderA - orderB;
  });

  return {
    durationLabel: formatDuration(startIso, endIso),
    sceneCount: countScenes(events),
    rollCount,
    critSuccessCount,
    critFailCount,
    clues,
    lastLines,
  };
}

/** Export the ended game's summary and visible story events as a standalone Markdown transcript. */
export function formatGameTranscriptMarkdown(
  game: Pick<GameDetail, "title" | "rules_name" | "created_at" | "updated_at" | "seats">,
  events: readonly GameEvent[],
  summary: EndedSummaryData,
): string {
  const lines: string[] = [
    `# ${game.title}`,
    "",
    `- 时长：${summary.durationLabel}`,
    `- 幕数：${String(summary.sceneCount)} 幕`,
    `- 检定：${String(summary.rollCount)} 次（大成功 ${String(summary.critSuccessCount)} · 大失败 ${String(summary.critFailCount)}）`,
    "",
  ];

  if (summary.clues.length > 0) {
    lines.push("## 揭示过的线索", "");

    for (const clue of summary.clues) {
      lines.push(`- **${clue.title}**：${clue.text}`);
    }

    lines.push("");
  }

  if (summary.lastLines.length > 0) {
    lines.push("## 终场余音", "");

    for (const item of summary.lastLines) {
      lines.push(`- **${item.speaker}**：${item.text}`);
    }

    lines.push("");
  }

  lines.push("## 本局记录", "");

  for (const event of events) {
    switch (event.kind) {
      case "scene":
        lines.push(`### ${event.text}`, "");
        break;
      case "narration":
        lines.push(event.text, "");
        break;
      case "speech":
        lines.push(`**${speakerLabel(game.seats, event)}**：「${event.text}」`, "");
        break;
      case "action":
        lines.push(`*${speakerLabel(game.seats, event)}（${event.text}）*`, "");
        break;
      case "roll": {
        const roll = event.detail.roll;

        if (roll) {
          const actor = roll.actor || speakerLabel(game.seats, event);
          const verdict = roll.success === true ? " · 成功" : roll.success === false ? " · 失败" : "";
          lines.push(`> 检定 · ${actor} ${roll.reason}：${roll.formula} = ${String(roll.value)}${verdict}`, "");
        }

        break;
      }

      case "reveal":
        lines.push(`> 线索 · ${nonEmptyText(event.detail.knowledge_title, "GM 透露")}：${event.text}`, "");
        break;
      case "state": {
        const st = event.detail.state;

        if (st) {
          const owner = st.seat_name ? `${st.seat_name}的` : "";
          lines.push(`> 状态 · ${owner}${st.key} → ${formatStateVal(st.value)}`, "");
        }

        break;
      }

      default:
        break;
    }
  }

  return `${lines.join("\n").trimEnd()}\n`;
}
