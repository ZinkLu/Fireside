import { Icon } from "@fireside/ui";

/** 过渡期方案，美术资源到位后替换：GM 生成期间的笔尖书写等待态。 */
export function GmWaiting({ name, gm }: { name: string; gm: boolean }) {
  return (
    <p className="fs-thinking fs-thinking--line gap-t-thinking" role="status">
      <span className="gap-t-thinking__pen" aria-hidden="true">
        <Icon name="quill" size={18} className="gap-t-thinking__quill" />
        <span className="gap-t-thinking__line" />
      </span>
      <span>{gm ? "GM 正在铺陈…" : `${name}正在落笔…`}</span>
      <span className="fs-thinking__dots" aria-hidden="true"><i /><i /><i /></span>
    </p>
  );
}
