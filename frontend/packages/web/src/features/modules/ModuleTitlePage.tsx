import type { ModuleFrontPage } from "@fireside/api-client";
import { DocumentEditor } from "@fireside/editor";
import { ProceduralCover } from "@fireside/play-ui";
import { useMemo, useState, type ReactNode } from "react";
import { backdropSrcSet, scopedImageResolver, stageImageUrl } from "@/entities/media";
import moduleTitlePageStyles from "./module-title-page.module.css";

/** The same public document composition in the workshop preview and the published lobby. */
export function ModuleTitlePage({ page, moduleId, action }: { page: ModuleFrontPage; moduleId: string; action?: ReactNode }) {
  const { title, cover, seed: body, images } = page;
  const src = cover && stageImageUrl(cover, false);
  const [failed, setFailed] = useState<string | null>(null);
  const tools = useMemo(() => ({ resolve: scopedImageResolver(images) }), [images]);
  const frame = cover?.stage_frame ?? cover;
  const portrait = frame && frame.height > frame.width;

  return (
    <article className={moduleTitlePageStyles["module-title-page"]} aria-label="玩家扉页">
      <div className={portrait && src !== failed ? `${moduleTitlePageStyles["module-intro"]} is-portrait` : moduleTitlePageStyles["module-intro"]}>
        {cover && src && failed !== src ? (
          <figure className={moduleTitlePageStyles["module-intro-art"]}>
            <img src={src} srcSet={backdropSrcSet(cover)} sizes="(max-width: 760px) 100vw, 800px"
              alt={`${title} 封面`} width={frame?.width} height={frame?.height} onError={() => { setFailed(src); }} />
          </figure>
        ) : <ProceduralCover title={title} seed={moduleId} className={moduleTitlePageStyles["module-intro-fallback"]} showSeal={false} />}
        <div className={moduleTitlePageStyles["module-intro-copy"]}>
          <h1>{title}</h1>
          {body && <DocumentEditor readOnly label="模组介绍" documentTitle={title} value={body} imageTools={tools} />}
          {action && <div className={moduleTitlePageStyles["module-intro-action"]}>{action}</div>}
        </div>
      </div>
    </article>
  );
}
