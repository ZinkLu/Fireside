import type { GameRecap } from "@fireside/api-client";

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

function nonEmptyText(value: string | null | undefined, fallback: string): string {
  const trimmed = value?.trim();

  if (trimmed) return trimmed;

  return fallback;
}

/** Project a backend viewer-scoped GameRecap into presentation data for the ended-game cards. */
export function mapRecapToEndedSummary(recap: GameRecap): EndedSummaryData {
  return {
    durationLabel: formatDuration(recap.started_at, recap.ended_at),
    sceneCount: recap.scene_count,
    rollCount: recap.roll_count,
    critSuccessCount: recap.crit_success_count,
    critFailCount: recap.crit_fail_count,
    clues: recap.clues.map((clue) => ({
      key: clue.key,
      title: nonEmptyText(clue.title, "一条线索"),
      text: clue.text,
    })),
    lastLines: recap.last_lines.map((line) => ({
      key: line.key,
      speaker: nonEmptyText(line.speaker, "有人"),
      text: line.text,
      seatId: line.seat_id ?? null,
    })),
  };
}

/** Build the local download filename for a game's Markdown transcript export. */
export function transcriptDownloadFilename(title: string): string {
  return `${title.replace(/[/\\]/g, "-")}-回放记录.md`;
}
