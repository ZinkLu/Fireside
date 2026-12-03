import type { MediaAsset } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";

/** One media asset as the owner sees it, including the image key and face box; idle without an id. */
export function useMediaAsset(id: string | null | undefined) {
  const c = useClient();

  return useQuery({
    queryKey: qk.mediaAsset(id ?? ""),
    queryFn: ({ signal }) => c.GET<MediaAsset>(`/media/${String(id)}`, { signal }),
    enabled: Boolean(id),
  });
}
