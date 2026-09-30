import type { ReactNode } from "react";

/** 一行公屏记录的形态：台词、旁白、降级摘要、判定结果、导演提示、桌外。 */
export type LineKind = "action" | "narration" | "summary" | "adjudication" | "direction" | "ooc";

export interface ActLine {
  id: string;
  kind?: LineKind; // 缺省 = action
  speaker: string; // 已解析的显示名（角色名 / 旁白）
  content: string;
}

/** 一幕里的一段场景。公开的直接铺在纸面上，其余（私下 / 导演提示 / 裁定过程 / 桌外）框起来并注明谁看得见。 */
export type SceneKind = "public" | "private" | "director" | "adjudication" | "ooc";

export interface ActScene {
  id: string;
  kind: SceneKind;
  title?: string;
  note?: string; // 如"只有张铁生、柳先生看得见"
  lines: ActLine[];
}

export interface ActBlockProps {
  no: number;
  direction: string;
  directionLabel?: string; // 编剧模式"方向"，TRPG 模式"障碍"
  scenes: ActScene[];
  draft?: boolean;
  busy?: boolean;
  footer?: ReactNode;
  meta?: string; // 页脚右侧的附注，如本幕用量（PRD §13.3：成本对用户透明）
}

function Line({ line }: { line: ActLine }) {
  switch (line.kind) {
    case "narration":
      return <p className="line narration">{line.content}</p>;
    case "summary":
      return <p className="line downgraded">（{line.content}）</p>;
    case "adjudication":
      return <p className="line adjudication">〔判定〕{line.content}</p>;
    default:
      return (
        <p className="line">
          <strong>{line.speaker}</strong>
          {line.content}
        </p>
      );
  }
}

/** 一幕：方向 + 公屏记录（PRD §17.2 Stage 的基本单元） */
export function ActBlock({
  no,
  direction,
  directionLabel = "方向",
  scenes,
  draft = false,
  busy = false,
  footer,
  meta,
}: ActBlockProps) {
  return (
    <section className={`act ${draft ? "draft" : ""}`}>
      <header>
        <span className="act-no">第 {no} 幕</span>
        {draft && <span className="tag">{busy ? "推演中" : "草稿"}</span>}
        {direction && (
          <span className="direction">
            {directionLabel}：{direction}
          </span>
        )}
      </header>
      {scenes.map((scene) =>
        scene.kind === "public" ? (
          scene.lines.map((line) => <Line key={line.id} line={line} />)
        ) : (
          <div key={scene.id} className={`scene scene-${scene.kind}`}>
            <div className="scene-title">
              {scene.title}
              {scene.note && <span className="scene-note">{scene.note}</span>}
            </div>
            {scene.lines.map((line) => (
              <Line key={line.id} line={line} />
            ))}
          </div>
        ),
      )}
      {(footer || meta) && (
        <footer>
          {footer}
          {meta && <span className="act-meta">{meta}</span>}
        </footer>
      )}
    </section>
  );
}
