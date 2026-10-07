import { createElement, useMemo } from "react";
import { readingBlocks, readingSpans } from "./readingMarkdown";

function Inline({ text }: { text: string }) {
  return readingSpans(text).map((span, index) => span.kind === "text" ? span.text : createElement(span.kind === "strong" ? "strong" : span.kind === "em" ? "em" : "code", { key: index }, span.text));
}
export function ReadingContent({ content }: { content: string }) {
  const blocks = useMemo(() => readingBlocks(content), [content]);
  return <article className="work-reading" aria-label="公开阅读正文">{blocks.map((block, index) => {
    if (block.kind === "heading") return createElement(`h${String(Math.min(6, block.level + 1))}`, { key: index }, <Inline text={block.text} />);
    if (block.kind === "list") return createElement(block.ordered ? "ol" : "ul", { key: index }, block.items.map((item, i) => <li key={i}><Inline text={item} /></li>));
    if (block.kind === "table") return <div className="work-table-scroll" key={index}><table><thead><tr>{block.headers.map((cell, i) => <th key={i} scope="col"><Inline text={cell} /></th>)}</tr></thead><tbody>{block.rows.map((row, i) => <tr key={i}>{block.headers.map((_cell, j) => <td key={j}><Inline text={row[j] ?? ""} /></td>)}</tr>)}</tbody></table></div>;
    if (block.kind === "code") return <pre key={index}><code>{block.text}</code></pre>;
    if (block.kind === "quote") return <blockquote key={index}><Inline text={block.text} /></blockquote>;
    return <p key={index}><Inline text={block.text} /></p>;
  })}</article>;
}
