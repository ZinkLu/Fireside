// 稿纸排版组件（无样式）：旁白 / 台词 / 动作 / 内心独白 / 舞台提示 / 私下内嵌。
// 说话人占固定栏宽（.script-speaker），折行对齐台词列；栏宽与悬挂缩进由调用方样式决定。
import type { ReactNode } from "react";
import { Collapsible } from "./Collapsible";

export function Narration({ children, who }: { children?: ReactNode; who?: ReactNode }) {
  return (
    <p>
      {who ? <span className="script-speaker">{who}</span> : null}
      <span className="script-line-text"><i>{children}</i></span>
    </p>
  );
}

export function Speech({ speaker, children, note }: { speaker: ReactNode; children?: ReactNode; note?: ReactNode }) {
  return (
    <p>
      <b className="script-speaker">{speaker}{note ? <small> · {note}</small> : null}</b>
      <span className="script-line-text">「{children}」</span>
    </p>
  );
}

export function Action({ actor, children }: { actor: ReactNode; children?: ReactNode }) {
  return (
    <p>
      <b className="script-speaker">{actor}</b>
      <span className="script-line-text">（{children}）</span>
    </p>
  );
}

/** 内心独白：只是纯文字前缀区分，如「（心里）」。 */
export function InnerThought({ who, label = "心里", children }: { who: ReactNode; label?: ReactNode; children?: ReactNode }) {
  return (
    <p>
      <b className="script-speaker">{who}</b>
      <span className="script-line-text">（{label}）{children}</span>
    </p>
  );
}

export function StageCue({ children }: { children?: ReactNode }) {
  return <p>〔{children}〕</p>;
}

export function PrivateInset({ label, children, note, tone = "private" }: { label: ReactNode; children?: ReactNode; note?: ReactNode; tone?: "private" | "gm" | "ooc" }) {
  return (
    <Collapsible className={`script-inset script-inset-${tone}`} summary={<>
        {label}
        {note ? <small> {note}</small> : null}
      </>}>
      <blockquote>{children}</blockquote>
    </Collapsible>
  );
}
