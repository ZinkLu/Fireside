import type { GameDetail } from "@fireside/api-client";
import { knowledgeSourceLabels } from "@fireside/domain";
import { SurfaceTray } from "@fireside/ui";
import { createElement, type ReactNode } from "react";
import { useGameKnowledge } from "../../entities/play";
import { Icon } from "../../shared/ui/Icon";
import { QueryState } from "../../shared/ui/QueryState";
import { readingBlocks, readingSpans } from "../../shared/ui/readingMarkdown";

function inline(text: string): ReactNode[] {
  return readingSpans(text).map((span, index) => span.kind === "text" ? span.text : createElement(span.kind === "strong" ? "strong" : span.kind === "em" ? "em" : "code", { key: index }, span.text));
}

/** Render the supported Markdown subset. Display embedded HTML as text. */
export function MarkdownText({ text }: { text: string }) {
  const blocks = readingBlocks(text);
  if (blocks.length <= 1 && (blocks.at(0)?.kind ?? "paragraph") === "paragraph") return <p>{text}</p>;
  return <div className="fs-know__text">{blocks.map((block, index) => {
    if (block.kind === "heading") return <h5 key={index}>{inline(block.text)}</h5>;
    if (block.kind === "list") return createElement(block.ordered ? "ol" : "ul", { key: index }, block.items.map((item, i) => {
      // Support unchecked and completed Markdown tasks.
      const task = /^\[([ xX])\]\s+/.exec(item);
      if (!task) return <li key={i}>{inline(item)}</li>;
      const done = task[1] !== " ";
      return <li key={i} className={done ? "fs-task is-done" : "fs-task"}>
        <span className="fs-task__box" aria-hidden="true">{done ? <Icon name="check" size={10} /> : null}</span>
        <span>{inline(item.slice(task[0].length))}<span className="fs-sr">{done ? "（已完成）" : "（未完成）"}</span></span>
      </li>;
    }));
    if (block.kind === "quote") return <blockquote key={index}>{inline(block.text)}</blockquote>;
    if (block.kind === "code") return <pre key={index}>{block.text}</pre>;
    if (block.kind === "table") return <p key={index}>{[block.headers, ...block.rows].map((row) => row.join(" · ")).join("\n")}</p>;
    return <p key={index}>{inline(block.text)}</p>;
  })}</div>;
}

export function KnowledgePanel({ game, seatId, seen }: { game: GameDetail; seatId?: string; seen?: ReadonlySet<string> }) {
  const book = useGameKnowledge(game, seatId);
  return <QueryState q={book}>{({entries}) => entries.length ? (["revealed", "self"] as const).map(source => {
    const group = entries.filter(entry => entry.source === source);
    return group.length ? <section key={source} className="fs-know-group" aria-label={knowledgeSourceLabels[source]}>
      <h3>{knowledgeSourceLabels[source]}</h3>
      <SurfaceTray density="compact"><ul className="fs-know">{group.map(entry =>
        <li key={entry.id}><h4>{entry.title}{seen && !seen.has(entry.id) && <small> · 新</small>}</h4><MarkdownText text={entry.text} /></li>)}</ul></SurfaceTray>
    </section> : null;
  }) : <p>尚无已知线索。</p>}</QueryState>;
}
