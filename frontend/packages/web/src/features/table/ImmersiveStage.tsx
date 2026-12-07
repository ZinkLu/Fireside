import { useState } from "react";
import type { ImageView } from "@fireside/api-client";
import { mediaImageUrl } from "../../shared/api/mediaImage";
import { SceneBackdrop } from "./SceneArt";
import type { ActiveSpeaker } from "./tableVisuals";

/** Artwork is decorative; the scene and speaker labels remain readable without it. */
export function ImmersiveStage({ scene, speaker, title, time }: {
  scene: ImageView | null;
  speaker: ActiveSpeaker | null;
  title: string;
  time: string;
}) {
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const portrait = speaker && speaker.image.key !== failedKey ? speaker : null;

  return (
    <section className="fs-immersive-stage" aria-label="此刻的场景">
      <SceneBackdrop image={scene} />
      <div className="fs-immersive-stage__heading">
        <span className="fs-immersive-stage__eyebrow">此刻 · {time || "故事之中"}</span>
        <h2>{title || "故事正在展开"}</h2>
      </div>
      {portrait ? (
        <img
          key={portrait.image.key}
          className="fs-immersive-stage__portrait"
          src={mediaImageUrl(portrait.image.key, "medium")}
          width={portrait.image.width}
          height={portrait.image.height}
          alt={portrait.name}
          decoding="async"
          onError={() => { setFailedKey(portrait.image.key); }}
        />
      ) : <div className="fs-immersive-stage__seal" aria-hidden="true">炉边</div>}
      {speaker ? <span className="fs-immersive-stage__speaker">{speaker.name}</span> : null}
    </section>
  );
}
