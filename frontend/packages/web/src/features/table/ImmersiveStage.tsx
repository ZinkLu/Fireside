import { Button } from "@fireside/ui";
import { useState } from "react";
import { stageImageUrl } from "../../shared/api/mediaImage";
import { Icon } from "../../shared/ui/Icon";
import type { ActiveSpeaker } from "./tableVisuals";

/** Artwork is decorative; the scene and speaker labels remain readable without it. */
export function ImmersiveStage({ speaker, title, time, onBack }: {
  speaker: ActiveSpeaker | null;
  title: string;
  time: string;
  onBack: () => void;
}) {
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const src = speaker ? stageImageUrl(speaker.image, true) : null;

  return (
    <section className="fs-immersive-stage" aria-label="此刻的场景">
      <div className="fs-immersive-stage__heading">
        <Button className="fs-story-back" variant="ghost" size="sm" onClick={onBack} title="向上滚动，或按 Page Up">
          <Icon name="up" size={16} /> 返回事件流
        </Button>
        {time && <span className="fs-immersive-stage__eyebrow">{time}</span>}
        <h2>{title || "故事正在展开"}</h2>
      </div>
      {speaker && src && src !== failedKey ? (
        <img
          key={src}
          className="fs-immersive-stage__portrait"
          src={src}
          alt={speaker.name}
          decoding="async"
          onError={() => { setFailedKey(src); }}
        />
      ) : null}
    </section>
  );
}
