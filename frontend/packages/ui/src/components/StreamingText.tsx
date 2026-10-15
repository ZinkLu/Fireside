// 流式文字：模型写到哪里显示到哪里，并且逐字铺开——落后越多走得越快（reveal.ts），
// 最新的几个字从模糊、带一点强调色光晕淡入，写字的位置有一个渐变光标。
import { useStreamingReveal, type StreamingRevealOptions } from "./useStreamingReveal";
import "../styles/streaming-text.css";

export interface StreamingTextProps extends StreamingRevealOptions {
  /** 已经到达的全文（累计，不是增量）。 */
  text: string;
  /** 模型还在写：追平后停在末尾，光标继续闪，等下一段。 */
  live?: boolean;
}

export function StreamingText({ text, live = false, from, onProgress }: StreamingTextProps) {
  const { shown, fadeFrom } = useStreamingReveal(text, { from, onProgress });
  const glyphs: { at: number; char: string }[] = [];
  for (let at = fadeFrom; at < shown;) {
    const char = String.fromCodePoint(text.codePointAt(at) ?? 0);
    glyphs.push({ at, char });
    at += char.length;
  }
  const writing = live || shown < text.length;
  return (
    <span className={`fs-stream${writing ? " is-writing" : ""}`}>
      {text.slice(0, fadeFrom)}
      {glyphs.map((glyph) => <span className="fs-stream-glyph" key={glyph.at}>{glyph.char}</span>)}
      {writing ? <span className="fs-stream-caret" aria-hidden="true" /> : null}
    </span>
  );
}
