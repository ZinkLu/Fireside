import { getMedia } from "./api";
import type { FiresideClient, ImageView, MediaAsset } from "@fireside/api-client";
import { queryOptions, useQueries, useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useMemo } from "react";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";

/** Every reader of an asset shares this query, so a saved face box reaches each of them. */
const mediaAssetQuery = (c: FiresideClient, id: string) => queryOptions({
  queryKey: qk.mediaAsset(id),
  queryFn: ({ signal }) => getMedia(c, id, signal),
});

/** One media asset as the owner sees it, including the image key and face box; idle without an id. */
export function useMediaAsset(id: string | null | undefined) {
  const c = useClient();

  return useQuery({ ...mediaAssetQuery(c, id ?? ""), enabled: Boolean(id) });
}

/** A stable module-level function, so the map is rebuilt only when a query result changes. */
function imagesById(results: UseQueryResult<MediaAsset>[]): ReadonlyMap<string, ImageView> {
  const images = new Map<string, ImageView>();

  for (const { data } of results) if (data?.image) images.set(data.id, data.image);

  return images;
}

/** The images of these media assets, keyed by asset id; assets that are missing or not images are left out. */
export function useMediaImages(ids: readonly string[]): ReadonlyMap<string, ImageView> {
  const c = useClient();
  const unique = useMemo(() => [...new Set(ids)], [ids]);

  return useQueries({ queries: unique.map(id => mediaAssetQuery(c, id)), combine: imagesById });
}
