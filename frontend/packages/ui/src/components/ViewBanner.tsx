export interface ViewBannerProps {
  characterName: string;
  onExit: () => void;
}

/** 角色视图的状态提示（PRD §6.3 / §17.1 #3）：当前处于哪个视图必须无歧义。 */
export function ViewBanner({ characterName, onExit }: ViewBannerProps) {
  return (
    <div className="view-banner">
      <span>
        你正以<strong>「{characterName}」</strong>的视角看：只显示这个角色在场或被告知的内容——看不见其不在场的私下场景、
        导演给别人的提示，也看不见幕总结。
      </span>
      <button className="minor" onClick={onExit}>
        回到作者视图
      </button>
    </div>
  );
}
