import type { GameEvent, ImageView } from "@fireside/api-client";
import { useState } from "react";
import { bodyImageSrcSet, mediaImageUrl } from "@/entities/media";
import { clueImageAlt, clueImageOf } from "./tableVisuals";

/** A clue's picture in private threads, clue lists and notebooks. A picture that fails to load leaves the clue text alone. */
export function ClueAttachment({ detail, images }: {
  detail: Pick<GameEvent["detail"], "image" | "doc" | "knowledge_title">;
  images: Readonly<Record<string, ImageView>> | undefined;
}) {
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const image = clueImageOf(images, detail);

  if (!image || failedKey === image.key) return null;

  return (
    <figure data-testid="clue-attachment" className="fs-clue-attachment">
      <img
        src={mediaImageUrl(image.key, "medium")}
        srcSet={bodyImageSrcSet(image)}
        sizes="(max-width: 760px) 100vw, 420px"
        alt={clueImageAlt(detail)}
        width={image.width}
        height={image.height}
        loading="lazy"
        decoding="async"
        onError={() => { setFailedKey(image.key); }}
      />
    </figure>
  );
}
