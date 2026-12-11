import authoringStyles from "./authoring.module.css";
import { documentSpans } from "@fireside/domain";
import { createElement } from "react";
import { ExternalLink } from "@fireside/ui";
import { readingBlocks } from "@fireside/domain/reading";
import { safeCitationUrl } from "./model";

function inline(text: string) {
  return documentSpans(text).map((span, index) => {
    if (span.kind === "text") return span.text;

    if (span.kind === "link") {
      const url = safeCitationUrl(span.target);

      return url ? <ExternalLink key={index} href={url}>{span.text}</ExternalLink> : <span key={index}>{span.text}</span>;
    }

    return createElement(span.kind === "strong" ? "strong" : span.kind === "em" ? "em" : "code", { key: index }, span.text);
  });
}

/** Model text is rendered as React nodes; HTML and unsafe links stay inert. */
export function AuthoringContent({ content, streaming = false }: { content: string; streaming?: boolean }) {
  return <div className={authoringStyles["authoring-content"]}>{readingBlocks(content, streaming).map((block, index) => {
    if (block.kind === "heading") return createElement(`h${String(Math.min(6, block.level + 2))}`, { key: index }, inline(block.text));

    if (block.kind === "list") return createElement(block.ordered ? "ol" : "ul", { key: index }, block.items.map((item, i) => <li key={i}>{inline(item)}</li>));

    if (block.kind === "table") return <div className={authoringStyles["authoring-table-scroll"]} key={index} tabIndex={0} role="region" aria-label="回复中的表格"><table><thead><tr>{block.headers.map((cell, i) => <th key={i} scope="col">{inline(cell)}</th>)}</tr></thead><tbody>{block.rows.map((row, i) => <tr key={i}>{block.headers.map((_cell, j) => <td key={j}>{inline(row[j] ?? "")}</td>)}</tr>)}</tbody></table></div>;

    if (block.kind === "code") return <pre key={index}><code>{block.text}</code></pre>;

    if (block.kind === "quote") return <blockquote key={index}>{inline(block.text)}</blockquote>;

    if (block.kind === "image") return <p key={index}>{block.alt.trim() ? `[图片：${block.alt.trim()}]` : "[图片]"}</p>;

    return <p key={index}>{inline(block.text)}</p>;
  })}</div>;
}
