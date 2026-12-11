/** React renderers for HTML-safe Story Table Markdown with optional progressive visible-character reveal. */
import { createElement, Fragment, useMemo, type ReactNode } from "react";
import { STORY_PACE, type RevealPace } from "./reveal";
import {
  countBlockChars,
  countInlineChars,
  parseStoryBlocks,
  parseStoryInline,
  sliceInlineNodes,
  sliceStoryBlocks,
  type StoryBlockNode,
  type StoryInlineNode,
} from "@fireside/domain/story-markdown";
import { useStreamingReveal } from "./useStreamingReveal";
import "../styles/streaming-text.css";

function renderInlineNodes(nodes: readonly StoryInlineNode[], caret = false): ReactNode {
  return (
    <>
      {nodes.map((node, index) => {
        switch (node.kind) {
          case "strong":
            return <strong key={index}>{node.text}</strong>;
          case "em":
            return <em key={index}>{node.text}</em>;
          case "strong-em":
            return <strong key={index}><em>{node.text}</em></strong>;
          case "del":
            return <del key={index}>{node.text}</del>;
          case "code":
            return <code key={index}>{node.text}</code>;
          default:
            return <Fragment key={index}>{node.text}</Fragment>;
        }
      })}
      {caret ? <span className="fs-stream-caret" aria-hidden="true" /> : null}
    </>
  );
}

function renderBlockNodes(blocks: readonly StoryBlockNode[], caret = false): ReactNode {
  if (blocks.length === 0) {
    return caret ? <p><span className="fs-stream-caret" aria-hidden="true" /></p> : null;
  }

  return blocks.map((block, index) => {
    const isLast = index === blocks.length - 1;

    if (block.kind === "hr") {
      return <hr key={index} className="fs-narration__hr" />;
    }

    if (block.kind === "heading") {
      return <p key={index} className="fs-narration__heading">{renderInlineNodes(block.inlines, caret && isLast)}</p>;
    }

    if (block.kind === "quote") {
      return <blockquote key={index}>{renderInlineNodes(block.inlines, caret && isLast)}</blockquote>;
    }

    if (block.kind === "list") {
      return createElement(
        block.ordered ? "ol" : "ul",
        { key: index },
        block.items.map((item, itemIdx) => (
          <li key={itemIdx}>
            {renderInlineNodes(item, caret && isLast && itemIdx === block.items.length - 1)}
          </li>
        )),
      );
    }

    return <p key={index}>{renderInlineNodes(block.inlines, caret && isLast)}</p>;
  });
}

export interface StoryMarkdownProps {
  text: string;
  /** "block" renders paragraphs/quotes/lists (for narration); "inline" keeps a single inline line (for speech/action). */
  mode?: "block" | "inline";
  /** Progressive reveal options: omit to render immediately in full. */
  reveal?: boolean;
  /** Initial visible character count when resuming from a streamed draft. */
  from?: number;
  /** Keep the writing caret active while live draft chunks are still arriving. */
  live?: boolean;
  /** Immediately reveal all characters (used when the reader fast-forwards the active beat). */
  instant?: boolean;
  /** Override reveal pace; defaults to STORY_PACE. */
  pace?: RevealPace;
  onProgress?: (shown: number, total: number) => void;
  onComplete?: () => void;
}

function StoryMarkdownRevealed({
  text,
  mode,
  from = 0,
  live = false,
  instant = false,
  pace = STORY_PACE,
  onProgress,
  onComplete,
}: Required<Pick<StoryMarkdownProps, "text" | "mode">> & Omit<StoryMarkdownProps, "text" | "mode" | "reveal">) {
  const blocks = useMemo(
    () => (mode === "block" ? parseStoryBlocks(text, live) : null),
    [live, mode, text],
  );

  const inlines = useMemo(
    () => (mode === "inline" ? parseStoryInline(text, live) : null),
    [live, mode, text],
  );

  const totalChars = blocks ? countBlockChars(blocks) : countInlineChars(inlines ?? []);
  const { shown } = useStreamingReveal(totalChars, { from, instant, pace, onProgress, onComplete });
  const writing = live || shown < totalChars;

  if (blocks) {
    const visibleBlocks = shown >= totalChars ? blocks : sliceStoryBlocks(blocks, shown);

    return <>{renderBlockNodes(visibleBlocks, writing)}</>;
  }

  const visibleInlines = shown >= totalChars ? (inlines ?? []) : sliceInlineNodes(inlines ?? [], shown);

  return (
    <span className={`fs-stream${writing ? " is-writing" : ""}`}>
      {renderInlineNodes(visibleInlines, writing)}
    </span>
  );
}

/** Render story text with safe basic Markdown and optional zero-flicker streaming reveal. */
export function StoryMarkdown({
  text,
  mode = "inline",
  reveal = false,
  from,
  live = false,
  instant = false,
  pace = STORY_PACE,
  onProgress,
  onComplete,
}: StoryMarkdownProps) {
  const staticBlocks = useMemo(
    () => (!reveal && mode === "block" ? parseStoryBlocks(text, false) : null),
    [mode, reveal, text],
  );

  const staticInlines = useMemo(
    () => (!reveal && mode === "inline" ? parseStoryInline(text, false) : null),
    [mode, reveal, text],
  );

  if (reveal) {
    return (
      <StoryMarkdownRevealed
        text={text}
        mode={mode}
        from={from}
        live={live}
        instant={instant}
        pace={pace}
        onProgress={onProgress}
        onComplete={onComplete}
      />
    );
  }

  if (staticBlocks) return <>{renderBlockNodes(staticBlocks, false)}</>;

  return <>{renderInlineNodes(staticInlines ?? [], false)}</>;
}
