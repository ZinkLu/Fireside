/** Shared Story Table stream items: scene cues, public clues, state chips, calculation logs, and ended recaps. */
import type { JsonValue } from "@fireside/domain";
import type { CSSProperties, ReactNode } from "react";
import { Button, Collapsible, Icon } from "@fireside/ui";
import { hasScriptWrapper, preventOrphanMiddleDot } from "./scriptText";
import { formatCalcPayload, formatStateValue, stateDirectionOf } from "./storyItemsModel";
import { StoryMarkdown } from "./StoryMarkdown";

interface SeatStyle extends CSSProperties {
  "--seat": string;
}

const seatStyle = (seat?: string): SeatStyle | undefined => seat ? { "--seat": seat } : undefined;

export interface StoryFeedItemProps {
  id?: string;
  seq?: number;
  hidden?: boolean;
  continuation?: boolean;
  highlighted?: boolean;
  /** The line the reader is on now; the immersive view leads with it. */
  current?: boolean;
  children?: ReactNode;
}

/** Feed item wrapper carrying jump anchor, continuation spacing, highlight and current-line state. */
export function StoryFeedItem({
  id,
  seq,
  hidden,
  continuation = false,
  highlighted = false,
  current = false,
  children,
}: StoryFeedItemProps) {
  const classes = [
    "fs-feed-item",
    continuation ? "fs-feed-item--cont" : undefined,
    highlighted ? "is-jump-target" : undefined,
    current ? "is-current" : undefined,
  ].filter(Boolean).join(" ");

  return (
    <div id={id} data-story-seq={seq} data-testid="feed-item" data-current={current || undefined} data-highlighted={highlighted || undefined} className={classes} hidden={hidden}>
      {children}
    </div>
  );
}

export interface SceneCueProps {
  title?: string;
  meta?: string;
}

/** Centered brass-ruled chapter heading marking a scene transition in the story stream. */
export function SceneCue({ title, meta }: SceneCueProps) {
  const cleanTitle = title?.trim() ?? "";
  const cleanMeta = meta?.trim() ?? "";

  if (!cleanTitle && !cleanMeta) return null;

  return (
    <h2 data-testid="scene-cue" className="fs-scene-cue">
      {cleanMeta ? <span data-testid="scene-cue-meta" className="fs-scene-cue__meta">{cleanMeta}</span> : null}
      {cleanTitle ? <span data-testid="scene-cue-title" className="fs-scene-cue__title">{preventOrphanMiddleDot(cleanTitle)}</span> : null}
    </h2>
  );
}

export interface ClueCueProps {
  /** Clue heading chosen by the GM. */
  title?: string;
  /** Clue text in Markdown. */
  text?: string;
  /** Optional illustration rendered beneath the clue. */
  media?: ReactNode;
}

/** A clue the GM laid on the table for everyone in the scene. */
export function ClueCue({ title, text, media }: ClueCueProps) {
  const cleanTitle = title?.trim() ?? "";
  const cleanText = text?.trim() ?? "";

  return (
    <aside data-testid="clue-cue" className="fs-clue-cue" aria-label={cleanTitle ? `线索：${cleanTitle}` : "线索"}>
      <p className="fs-clue-cue__head">
        <Icon name="bookmark" size={13} />
        <span className="fs-clue-cue__label">线索</span>
        {cleanTitle ? <span className="fs-clue-cue__title">{cleanTitle}</span> : null}
      </p>
      {cleanText && cleanText !== cleanTitle ? (
        <div className="fs-clue-cue__body"><StoryMarkdown text={cleanText} mode="block" /></div>
      ) : null}
      {media}
    </aside>
  );
}

export interface StateChangeChipProps {
  /** Attribute name (for example, stamina). */
  label: string;
  /** Optional character/owner prefix (omitted for table-wide shared state). */
  owner?: string;
  previous?: JsonValue;
  value: JsonValue;
  /** Optional muted visibility hint shown inline for GM/spectator views only. */
  privateHint?: string;
  /** Optional DOM anchor id for chapter/event jump highlighting. */
  id?: string;
  highlighted?: boolean;
}

/** Quiet single-line ledger chip for mechanical state mutations in the story stream. */
export function StateChangeChip({
  label,
  owner,
  previous,
  value,
  privateHint,
  id,
  highlighted,
}: StateChangeChipProps) {
  const from = formatStateValue(previous);
  const to = formatStateValue(value);
  const cleared = value === null || value === undefined;
  const direction = stateDirectionOf(previous, value);

  const classes = [
    "fs-state",
    direction === "up" ? "fs-state--up" : undefined,
    direction === "down" ? "fs-state--down" : undefined,
    cleared ? "fs-state--cleared" : undefined,
    highlighted ? "is-jump-target" : undefined,
  ].filter(Boolean).join(" ");

  return (
    <div id={id} data-testid="state" className={classes}>
      <span className="fs-state__label">
        {owner ? <span data-testid="state-who" className="fs-state__who">{owner}</span> : null}
        {owner ? <span className="fs-state__sep" aria-hidden="true">·</span> : null}
        <span className="fs-state__key">{label}</span>
      </span>
      <span className="fs-state__vals">
        {from ? (
          <>
            <span className="fs-state__from" title={from.full}>{from.text}</span>
            <Icon name="arrow" size={12} />
          </>
        ) : null}
        <span className="fs-state__to" title={to?.full}>{cleared ? "已清除" : to?.text ?? "—"}</span>
      </span>
      {privateHint ? (
        <span data-testid="state-priv" className="fs-state__priv" title={privateHint} aria-label={privateHint}>
          <Icon name="eye" size={11} />
        </span>
      ) : null}
    </div>
  );
}

/** Compact flex cluster grouping consecutive state changes onto one quiet row. */
export function StateChangeCluster({ children }: { children?: ReactNode }) {
  return <div className="fs-state-cluster">{children}</div>;
}

export interface CalcCueProps {
  reason?: string;
  code?: string;
  result?: JsonValue;
  committedEdits?: readonly JsonValue[];
  gmOnly?: boolean;
}

/** Collapsible GM calculation record with inline visibility cue instead of a separate badge line. */
export function CalcCue({ reason, code, result, committedEdits, gmOnly }: CalcCueProps) {
  const title = reason?.trim() ? reason.trim() : "计算记录";

  const summary = (
    <span className="fs-calc-cue__head">
      <span className="fs-calc-cue__title">{title}</span>
      {gmOnly ? (
        <span className="fs-calc-cue__badge">
          <Icon name="eye" size={11} />
          <span>仅 GM</span>
        </span>
      ) : null}
    </span>
  );

  return (
    <Collapsible data-testid="calc-cue" className="fs-calc-cue" summary={summary}>
      {code ? <pre>{code}</pre> : null}
      <p>直接修改 docs 或 rolls 的内容会被丢弃；只有通过 set_doc 提交的属性改动会保存。</p>
      {committedEdits ? (
        committedEdits.length ? (
          <>
            <p>已保存的属性改动</p>
            <pre>{formatCalcPayload([...committedEdits])}</pre>
          </>
        ) : <p>本次未保存属性改动。</p>
      ) : <p>这条记录未提供已保存的属性改动。</p>}
      {result !== undefined ? (
        <>
          <p>计算返回值（不代表已保存的属性）</p>
          <pre>{formatCalcPayload(result)}</pre>
        </>
      ) : null}
    </Collapsible>
  );
}

export interface EndedRecapClue {
  readonly key: string;
  readonly title: string;
  readonly text?: string;
}

export interface EndedRecapLine {
  readonly key: string;
  readonly speaker: string;
  readonly text: string;
  readonly seatColor?: string;
}

export interface EndedRecapStats {
  readonly durationLabel: string;
  readonly sceneCount: number;
  readonly rollCount: number;
  readonly critSuccessCount: number;
  readonly critFailCount: number;
}

export interface EndedRecapCardProps {
  id?: string;
  stats: EndedRecapStats;
  clues?: readonly EndedRecapClue[];
  lastLines?: readonly EndedRecapLine[];
  actions?: ReactNode;
}

/** Open-canvas editorial epilogue rendered at the close of a finished story stream. */
export function EndedRecapCard({
  id = "story-ended-recap",
  stats,
  clues = [],
  lastLines = [],
  actions,
}: EndedRecapCardProps) {
  const hasCrits = stats.critSuccessCount > 0 || stats.critFailCount > 0;

  return (
    <section id={id} data-testid="ended-recap" className="fs-ended fs-ended--recap" aria-label="本局小结">
      <header className="fs-ended__head">
        <div className="fs-ended__finial" aria-hidden="true">
          <span data-testid="ended-mark" className="fs-ended__mark">
            <Icon name="flame" size={18} weight="duotone" />
          </span>
        </div>
        <strong className="fs-ended__title">这一局结束了</strong>
        <dl className="fs-ended-stats" aria-label="本局统计">
          <div className="fs-ended-stat">
            <dt className="sr-only">时长</dt>
            <dd>{stats.durationLabel}</dd>
          </div>
          <div className="fs-ended-stat">
            <dt className="sr-only">幕数</dt>
            <dd>{stats.sceneCount} 幕</dd>
          </div>
          <div className="fs-ended-stat">
            <dt className="sr-only">检定</dt>
            <dd>{stats.rollCount} 次检定</dd>
          </div>
          {hasCrits ? (
            <div className="fs-ended-stat">
              <dt className="sr-only">大成功与大失败</dt>
              <dd>
                {stats.critSuccessCount > 0 ? (
                  <span className="fs-ended-crit is-success">{stats.critSuccessCount} 大成功</span>
                ) : null}
                {stats.critSuccessCount > 0 && stats.critFailCount > 0 ? (
                  <span className="fs-ended-crit__sep" aria-hidden="true">·</span>
                ) : null}
                {stats.critFailCount > 0 ? (
                  <span className="fs-ended-crit is-fail">{stats.critFailCount} 大失败</span>
                ) : null}
              </dd>
            </div>
          ) : null}
        </dl>
      </header>

      {lastLines.length > 0 ? (
        <div className="fs-ended-block">
          <h3 className="fs-ended-block__title">终场余音</h3>
          <ul className="fs-ended-lines">
            {lastLines.map((line) => {
              const quoted = hasScriptWrapper(line.text, "speech");

              return (
                <li key={line.key} style={seatStyle(line.seatColor)}>
                  <p className={`fs-ended-lines__quote${quoted ? " is-quoted" : ""}`}>
                    <StoryMarkdown text={line.text} mode="inline" />
                  </p>
                  <span className="fs-ended-lines__who">{line.speaker}</span>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      {clues.length > 0 ? (
        <div className="fs-ended-block">
          <h3 className="fs-ended-block__title">揭示过的线索</h3>
          <ul className="fs-ended-clues">
            {clues.map((clue) => (
              <li key={clue.key}>
                <strong className="fs-ended-clues__title">{clue.title}</strong>
                {clue.text ? <span className="fs-ended-clues__text">{clue.text}</span> : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {actions ? <div className="fs-ended-actions">{actions}</div> : null}
    </section>
  );
}

export interface EndedDockStripProps {
  sceneCount: number;
  rollCount: number;
  onJumpToSummary: () => void;
  actions?: ReactNode;
}

/** Slim action bar docked below the story stream when reviewing an ended game. */
export function EndedDockStrip({
  sceneCount,
  rollCount,
  onJumpToSummary,
  actions,
}: EndedDockStripProps) {
  return (
    <div data-testid="dock-ended" className="fs-dock-ended">
      <div className="fs-dock-ended__copy">
        <span className="fs-dock-ended__dot" aria-hidden="true" />
        <span>这一局已落幕 · {sceneCount} 幕 · {rollCount} 次检定</span>
      </div>
      <div className="fs-dock-ended__actions">
        <Button size="sm" variant="ghost" onClick={onJumpToSummary}>
          <span>回到小结</span>
        </Button>
        {actions}
      </div>
    </div>
  );
}
