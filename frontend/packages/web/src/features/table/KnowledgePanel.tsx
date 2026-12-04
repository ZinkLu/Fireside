import type { GameDetail, ImageView } from "@fireside/api-client";
import { knowledgeSourceLabels } from "@fireside/domain";
import { EmptyState, Icon, PanelSection, Tag } from "@fireside/ui";
import { createElement, useState, type ReactNode } from "react";
import { useGameKnowledge } from "../../entities/play";
import { bodyImageSrcSet, mediaImageUrl } from "../../shared/api/mediaImage";
import { QueryState } from "../../shared/ui/QueryState";
import { readingBlocks, readingSpans } from "../../shared/ui/readingMarkdown";

function inline(text: string): ReactNode[] {
  return readingSpans(text).map((span, index) => span.kind === "text" ? span.text : createElement(span.kind === "strong" ? "strong" : span.kind === "em" ? "em" : "code", { key: index }, span.text));
}

function ReadingImage({ image, alt }: { image: ImageView | null; alt: string }) {
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const broken = !image || failedKey === image.key;

  return (
    <figure className="fs-reading-image">
      {!broken ? (
        <img
          src={mediaImageUrl(image.key, "medium")}
          srcSet={bodyImageSrcSet(image)}
          sizes="(max-width: 760px) 100vw, 480px"
          alt={alt}
          width={image.width}
          height={image.height}
          loading="lazy"
          decoding="async"
          onError={() => { setFailedKey(image.key); }}
        />
      ) : (
        <div className="fs-reading-image__missing" role="img" aria-label={alt || "图片暂时无法显示"}>
          <span>图片暂时无法显示</span>
        </div>
      )}
      {alt.trim() ? <figcaption>{alt}</figcaption> : null}
    </figure>
  );
}

/** Render the supported Markdown subset. Display embedded HTML as text. */
export function MarkdownText({ text, images }: { text: string; images?: Readonly<Record<string, ImageView>> }) {
  const blocks = readingBlocks(text);

  if (blocks.length <= 1 && (blocks.at(0)?.kind ?? "paragraph") === "paragraph") return <p>{text}</p>;

  return (
    <div className="fs-know__text">
      {blocks.map((block, index) => {
        if (block.kind === "image") return <ReadingImage key={index} image={images?.[block.assetId] ?? null} alt={block.alt} />;

        if (block.kind === "heading") return <h5 key={index}>{inline(block.text)}</h5>;

        if (block.kind === "list") return createElement(block.ordered ? "ol" : "ul", { key: index }, block.items.map((item, i) => {
          const task = /^\[([ xX])\]\s+/.exec(item);

          if (!task) return <li key={i}>{inline(item)}</li>;
          const done = task[1] !== " ";

          return (
            <li key={i} className={done ? "fs-task is-done" : "fs-task"}>
              <span className="fs-task__box" aria-hidden="true">{done ? <Icon name="check" size={10} /> : null}</span>
              <span>{inline(item.slice(task[0].length))}<span className="fs-sr">{done ? "（已完成）" : "（未完成）"}</span></span>
            </li>
          );
        }));

        if (block.kind === "quote") return <blockquote key={index}>{inline(block.text)}</blockquote>;

        if (block.kind === "code") return <pre key={index}>{block.text}</pre>;

        if (block.kind === "table") return <p key={index}>{[block.headers, ...block.rows].map((row) => row.join(" · ")).join("\n")}</p>;

        return <p key={index}>{inline(block.text)}</p>;
      })}
    </div>
  );
}

export function KnowledgePanel({ game, seatId, seen }: { game: GameDetail; seatId?: string; seen?: ReadonlySet<string> }) {
  const book = useGameKnowledge(game, seatId);

  return (
    <QueryState q={book}>
      {({ entries, images }) => {
        if (!entries.length) {
          return (
            <EmptyState
              tone="quiet"
              icon="book"
              title="还没有人递给你线索。"
              hint="GM 透露、搜查所得、他人告知都会出现在这里。"
            />
          );
        }

        return (
          <div className="table-panel-stack">
            {(["revealed", "self"] as const).map((source) => {
              const group = entries.filter((entry) => entry.source === source);

              if (!group.length) return null;
              const revealed = source === "revealed";

              return (
                <PanelSection
                  key={source}
                  title={knowledgeSourceLabels[source]}
                  meta={group.length}
                  tone={revealed ? "private" : "default"}
                  aria-label={knowledgeSourceLabels[source]}
                >
                  <ul className="fs-know">
                    {group.map((entry) => (
                      <li key={entry.id} className={revealed ? "fs-know__item is-revealed" : "fs-know__item"}>
                        <div className="fs-know__head">
                          <h4>{entry.title}</h4>
                          {seen && !seen.has(entry.id) ? <Tag tone="new">新</Tag> : null}
                        </div>
                        <MarkdownText text={entry.text} images={images} />
                      </li>
                    ))}
                  </ul>
                </PanelSection>
              );
            })}
          </div>
        );
      }}
    </QueryState>
  );
}
