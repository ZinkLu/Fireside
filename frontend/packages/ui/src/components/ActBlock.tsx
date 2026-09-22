import type { ReactNode } from "react";

export interface ActLine {
  id: string;
  speaker: string; // 已解析的显示名（角色名 / 旁白）
  content: string;
}

export interface ActBlockProps {
  no: number;
  direction: string;
  lines: ActLine[];
  draft?: boolean;
  footer?: ReactNode;
}

/** 一幕：方向 + 公屏记录（PRD §17.2 Stage 的基本单元） */
export function ActBlock({ no, direction, lines, draft = false, footer }: ActBlockProps) {
  return (
    <section className={`act ${draft ? "draft" : ""}`}>
      <header>
        <span className="act-no">第 {no} 幕</span>
        {draft && <span className="tag">草稿</span>}
        <span className="direction">{direction}</span>
      </header>
      {lines.map((line) => (
        <p key={line.id} className="line">
          <strong>{line.speaker}</strong>
          {line.content}
        </p>
      ))}
      {footer && <footer>{footer}</footer>}
    </section>
  );
}
