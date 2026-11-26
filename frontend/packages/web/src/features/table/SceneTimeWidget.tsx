import type { CSSProperties } from "react";
import { sceneTimeView } from "./sceneTime";

interface SceneTimeStyle extends CSSProperties {
  "--gap-t-time-position": string;
}

/** 过渡期方案，美术资源到位后替换：只依现有 scene_time 的纯 CSS 天色条。 */
export function SceneTimeWidget({ time }: { time: string }) {
  const view = sceneTimeView(time);
  const style: SceneTimeStyle = { "--gap-t-time-position": `${String(view.position)}%` };

  return (
    <div className="gap-t-scene-time" data-phase={view.phase} style={style}>
      <div className="gap-t-scene-time__sky" aria-hidden="true">
        <span className="gap-t-scene-time__stars" />
        <span className="gap-t-scene-time__orb" />
        <span className="gap-t-scene-time__ticks" />
      </div>
      <p className="fs-scene__meta gap-t-scene-time__label">{time}</p>
    </div>
  );
}
