/** Shared Story Table left-wing scene pace indicator, cast roster, chapter index, and roll index. */
import type { ReactNode } from "react";
import { Button, Icon, type IconName } from "@fireside/ui";
import type { RollVerdictOutcome } from "./rollCheckModel";
import { preventOrphanMiddleDot } from "./scriptText";
import { ThinkingCue } from "./StoryStreamLive";

/** One turn-based floor: the table is active, paused by the GM, or ended. */
export type ScenePaceKind = "active" | "paused" | "ended";

const PACE_ICONS: Readonly<Record<ScenePaceKind, IconName>> = {
  active: "turns",
  paused: "pause",
  ended: "flag",
};

export interface SceneHeadingProps {
  title?: string;
  meta?: string;
}

/** Scene title and time/meta header rendered at the top of the left reference wing. */
export function SceneHeading({ title, meta }: SceneHeadingProps) {
  if (!title && !meta) return null;

  return (
    <div className="fs-scene">
      {title ? <h2 className="fs-scene__title">{preventOrphanMiddleDot(title)}</h2> : null}
      {meta ? <p data-testid="scene-meta" className="fs-scene__meta">{meta}</p> : null}
    </div>
  );
}

export interface ScenePaceBadgeProps {
  label: string;
  pace?: ScenePaceKind;
  live?: boolean;
}

/** Quiet icon-only pace indicator shown beside the present-cast heading (highlighted when paused). */
export function ScenePaceBadge({ label, pace, live = false }: ScenePaceBadgeProps) {
  const resolved: ScenePaceKind = pace ?? (live ? "active" : "paused");

  const classes = [
    "fs-scene__pace",
    resolved === "paused" ? "is-paused" : undefined,
    resolved === "ended" ? "is-ended" : undefined,
    live && resolved !== "paused" && resolved !== "ended" ? "is-live" : undefined,
  ].filter(Boolean).join(" ");

  return (
    <span className={classes} role="img" title={label} aria-label={label}>
      <Icon name={PACE_ICONS[resolved]} size={14} />
    </span>
  );
}

export interface CastMemberItem {
  readonly id: string;
  readonly name: string;
  readonly roleLabel?: string;
  readonly avatar: ReactNode;
  readonly badge?: ReactNode;
  readonly turn?: boolean;
  readonly mine?: boolean;
  readonly away?: boolean;
  readonly thinking?: boolean;
  readonly gm?: boolean;
}

export interface CastMemberListProps {
  items: readonly CastMemberItem[];
  ariaLabel?: string;
}

/** Static status indicator list of visible cast members with icon-driven turn, thinking, and presence cues. */
export function CastMemberList({ items, ariaLabel = "在场人物" }: CastMemberListProps) {
  return (
    <ul className="fs-cast" aria-label={ariaLabel}>
      {items.map((member) => {
        const turn = Boolean(member.turn);
        const mine = Boolean(member.mine);
        const away = Boolean(member.away);

        const stateIndicator = member.thinking ? (
          <span className="fs-cast__state is-thinking">
            <ThinkingCue variant="inline" gm={member.gm} />
          </span>
        ) : away ? (
          <span
            className="fs-cast__state is-away"
            role="img"
            title="不在场"
            aria-label="不在场"
          >
            <Icon name="eye-off" size={13} />
          </span>
        ) : null;

        return (
          <li
            key={member.id}
            data-testid="cast-row" data-away={away || undefined} className={`fs-cast__row${turn ? (mine ? " is-turn" : " is-up") : ""}${away ? " is-away" : ""}`}
            title={turn ? (mine ? "轮到你" : "轮到发言") : undefined}
          >
            <div className="fs-cast__main">
              {member.avatar}
              <div className="fs-cast__info">
                <div className="fs-cast__name">
                  <span>{member.name}</span>
                  {member.badge}
                </div>
                {member.roleLabel ? (
                  <div className="fs-cast__sub">
                    <span className="fs-cast__meta">{member.roleLabel}</span>
                  </div>
                ) : null}
              </div>
              {stateIndicator}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export interface ChapterListItem {
  readonly id: string;
  readonly index: number;
  readonly title: string;
  readonly meta?: string;
  readonly current?: boolean;
}

export interface ChapterListProps {
  items: readonly ChapterListItem[];
  ariaLabel?: string;
  /** Render the trailing active indicator dot on the current chapter. */
  showCurrentBadge?: boolean;
  onSelect: (item: ChapterListItem) => void;
}

/** Ordered chapter navigation list jumping directly to scene cues in the story stream. */
export function ChapterList({
  items,
  ariaLabel = "本局幕次",
  showCurrentBadge = true,
  onSelect,
}: ChapterListProps) {
  return (
    <ol className="fs-chapter-list" aria-label={ariaLabel}>
      {items.map((chapter) => (
        <li key={chapter.id}>
          <Button
            variant="ghost"
            className={`fs-chapter-item${chapter.current ? " is-current" : ""}`}
            aria-current={showCurrentBadge && chapter.current ? "location" : undefined}
            onClick={() => { onSelect(chapter); }}
          >
            <span className="fs-chapter-item__num">{String(chapter.index).padStart(2, "0")}</span>
            <span className="fs-chapter-item__body">
              <span className="fs-chapter-item__title">{preventOrphanMiddleDot(chapter.title)}</span>
              {chapter.meta ? <small className="fs-chapter-item__meta">{chapter.meta}</small> : null}
            </span>
            {showCurrentBadge && chapter.current ? <span className="fs-chapter-item__dot" aria-hidden="true" /> : null}
          </Button>
        </li>
      ))}
    </ol>
  );
}

export interface RollIndexItem {
  readonly id: string;
  readonly actor: string;
  readonly reason?: string;
  readonly formula: string;
  readonly value: number;
  readonly outcome: RollVerdictOutcome;
  readonly verdictLabel?: string | null;
  readonly secret?: boolean;
}

export interface RollIndexListProps {
  items: readonly RollIndexItem[];
  ariaLabel?: string;
  onSelect: (item: RollIndexItem) => void;
}

/** Compact roll chronicle list for jumping to checks in the ended-game index. */
export function RollIndexList({
  items,
  ariaLabel = "本局检定索引",
  onSelect,
}: RollIndexListProps) {
  return (
    <ul className="fs-index-rolls" aria-label={ariaLabel}>
      {items.map((roll) => {
        const toneClass = roll.secret
          ? " is-hidden"
          : roll.outcome === "neutral"
            ? ""
            : ` is-${roll.outcome}`;

        return (
          <li key={roll.id}>
            <Button
              variant="ghost"
              className={`fs-index-roll${toneClass}`}
              onClick={() => { onSelect(roll); }}
            >
              <span className="fs-index-roll__dot" aria-hidden="true" />
              <span className="fs-index-roll__info">
                <strong>{roll.actor}{roll.reason ? ` · ${roll.reason}` : ""}</strong>
                <small>{roll.formula}{roll.verdictLabel ? ` · ${roll.verdictLabel}` : roll.secret ? " · 暗骰" : ""}</small>
              </span>
              <span className="fs-index-roll__val">{roll.value}</span>
            </Button>
          </li>
        );
      })}
    </ul>
  );
}
