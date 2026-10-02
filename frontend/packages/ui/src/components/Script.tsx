// 稿纸排版组件（无样式）：旁白 / 台词 / 动作 / 舞台提示 / 私下内嵌。
import type { ReactNode } from "react";

export function Narration({ children, who }: { children?: ReactNode; who?: ReactNode }) {
  return (
    <p>
      {who ? <span>{who}　</span> : null}
      <i>{children}</i>
    </p>
  );
}

export function Speech({ speaker, children, note }: { speaker: ReactNode; children?: ReactNode; note?: ReactNode }) {
  return (
    <p>
      <b>{speaker}</b>
      {note ? <small> · {note}</small> : null}　「{children}」
    </p>
  );
}

export function Action({ actor, children }: { actor: ReactNode; children?: ReactNode }) {
  return (
    <p>
      <b>{actor}</b>　（{children}）
    </p>
  );
}

export function StageCue({ children }: { children?: ReactNode }) {
  return <p>〔{children}〕</p>;
}

export function PrivateInset({ label, children, note }: { label: ReactNode; children?: ReactNode; note?: ReactNode }) {
  return (
    <details>
      <summary>
        {label}
        {note ? <small> {note}</small> : null}
      </summary>
      <blockquote>{children}</blockquote>
    </details>
  );
}
