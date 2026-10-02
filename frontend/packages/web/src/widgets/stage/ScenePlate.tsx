import type { ResolvedSlot } from "@fireside/api-client";
import { useSlots } from "../../entities/channel";
import { useClient } from "../../shared/api/client";

const LABEL = { cover: "封面", scene: "场景图", bgm: "配乐", ambience: "环境音" } as const;

/** 这一幕的布景与声音（来自 GET /channels/{id}/slots）；无绑定不占位。 */
export function ScenePlate({ actId }: { actId: string | null }) {
  const c = useClient();
  const slots = useSlots(actId).data;
  if (!slots) return null;
  const entries = (Object.keys(LABEL) as Array<keyof typeof LABEL>)
    .map((k) => [k, slots[k]] as const)
    .filter((x): x is readonly [keyof typeof LABEL, ResolvedSlot] => Boolean(x[1]));
  if (entries.length === 0) return null;
  return (
    <p>
      {entries.map(([k, r]) => (
        <span key={k}>
          <a href={c.url(`/media/${r.asset_id}/content`)} target="_blank" rel="noreferrer">
            {LABEL[k]}
          </a>{" "}
        </span>
      ))}
    </p>
  );
}
