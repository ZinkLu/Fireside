import type { MediaBinding } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useClient } from "../shared/api/client";
import { useMediaUrl } from "../shared/api/useMediaUrl";
import { Icon } from "../shared/ui/Icon";

/** Request only the visible item's bindings; the library never loads full story or world details. */
export function LibraryCover({ worldId, targetId, kind }: { worldId: string; targetId: string; kind: "world" | "channel" }) {
  const client = useClient();
  const container = useRef<HTMLSpanElement>(null);
  const [visible, setVisible] = useState(false);
  const [failedUrl, setFailedUrl] = useState<string>();
  useEffect(() => {
    const node = container.current;
    if (!node) return;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        setVisible(true);
        observer.disconnect();
      }
    }, { rootMargin: "120px" });
    observer.observe(node);
    return () => { observer.disconnect(); };
  }, []);
  const bindings = useQuery({
    queryKey: ["bindings", `${kind}:${targetId}`, client.options.asSeat ?? "author"],
    queryFn: ({ signal }) => client.GET<MediaBinding[]>(`/worlds/${worldId}/media/bindings`, { query: { target: `${kind}:${targetId}` }, signal }),
    enabled: visible,
    staleTime: 60_000,
  });
  const cover = bindings.data?.find((binding) => binding.slot === "cover");
  const media = useMediaUrl(cover ? `/media/${cover.asset_id}/content` : null, visible, { variant: "medium" });
  const imageUrl = media.url && media.url !== failedUrl ? media.url : undefined;
  return <span ref={container} className={`library-cover${imageUrl ? " has-image" : ""}`} aria-hidden="true">
    <span className="library-cover-mark"><Icon name={kind === "channel" ? "book" : "world"} size={kind === "channel" ? 24 : 28} />{kind === "world" ? <span className="library-document-lines" /> : null}</span>
    {imageUrl ? <img src={imageUrl} alt="" loading="lazy" decoding="async" onError={() => { setFailedUrl(imageUrl); }} /> : null}
  </span>;
}
