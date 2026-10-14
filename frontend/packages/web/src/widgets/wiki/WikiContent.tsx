import type { Entity } from "@fireside/api-client";
import { resolveWikiLink, wikiSpans } from "@fireside/domain";
import { createElement } from "react";
import { useLocation } from "react-router";
import { readingBlocks } from "../../shared/ui/readingMarkdown";

interface WikiContentProps { content: string; worldId: string; entities: Entity[]; onSelect: (id: string) => void }

export function WikiContent({ content, worldId, entities, onSelect }: WikiContentProps) {
  const location = useLocation();
  const entryUrl = (id: string) => {
    const params = new URLSearchParams(location.search);
    params.set("entity", id);
    return `${location.pathname}?${params.toString()}`;
  };
  const inline = (text: string) => wikiSpans(text).map((span, index) => {
    if (span.kind === "text") return span.text;
    if (span.kind !== "link") return createElement(span.kind === "strong" ? "strong" : span.kind === "em" ? "em" : "code", { key: index }, span.text);
    const link = resolveWikiLink(span.target, worldId, entities);
    if (link.kind === "entry") return <a key={index} href={entryUrl(link.id)} onClick={(event) => { if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && event.button === 0) { event.preventDefault(); onSelect(link.id); } }}>{span.text}</a>;
    if (link.kind === "external") return <a key={index} href={link.href} target="_blank" rel="noopener noreferrer">{span.text}</a>;
    return <span key={index} className="wiki-link-missing" title="未找到当前世界中的可见词条；请检查链接名称或 ID">{span.text}</span>;
  });
  return <div className="wiki-content">{readingBlocks(content).map((block, index) => {
    if (block.kind === "heading") return createElement(`h${String(Math.min(6, block.level + 3))}`, { key: index }, inline(block.text));
    if (block.kind === "list") return createElement(block.ordered ? "ol" : "ul", { key: index }, block.items.map((item, i) => <li key={i}>{inline(item)}</li>));
    if (block.kind === "table") return <div className="wiki-table-scroll" key={index}><table><thead><tr>{block.headers.map((cell, i) => <th key={i} scope="col">{inline(cell)}</th>)}</tr></thead><tbody>{block.rows.map((row, i) => <tr key={i}>{block.headers.map((_cell, j) => <td key={j}>{inline(row[j] ?? "")}</td>)}</tr>)}</tbody></table></div>;
    if (block.kind === "code") return <pre key={index}><code>{block.text}</code></pre>;
    if (block.kind === "quote") return <blockquote key={index}>{inline(block.text)}</blockquote>;
    return <p key={index}>{inline(block.text)}</p>;
  })}</div>;
}
