import { useStreamingReveal, type StreamingRevealOptions } from "./useStreamingReveal";
import "../styles/streaming-text.css";

export interface StreamingTextProps extends StreamingRevealOptions {
  /** Cumulative text received so far. */
  text: string;
  /** Keep the cursor active after catching up while the model is still writing. */
  live?: boolean;
}

export function StreamingText({ text, live = false, from, onProgress }: StreamingTextProps) {
  const { shown } = useStreamingReveal(text, { from, onProgress });
  const writing = live || shown < text.length;

  return (
    <span className={`fs-stream${writing ? " is-writing" : ""}`}>
      {text.slice(0, shown)}
      {writing && <span className="fs-stream-caret" aria-hidden="true" />}
    </span>
  );
}
