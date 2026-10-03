import { terms } from "@fireside/domain";
import { Button, Collapsible, List } from "@fireside/ui";
import { useAnnotations } from "../../entities/channel";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { useChannelScope } from "../../shared/view/channelScope";

/** 未收的线头（作者批注）：收线 = PATCH status=resolved。 */
export function AnnotationsPanel({ currentActId, readOnly = false }: { currentActId: string | null; readOnly?: boolean }) {
  const c = useClient();
  const { channelId, viewMode } = useChannelScope();
  const q = useAnnotations(channelId, viewMode.kind === "author");
  const resolve = useAction(
    (id: string) => c.PATCH(`/annotations/${id}`, { body: { status: "resolved", resolved_act_id: currentActId ?? undefined } }),
    { invalidate: [qk.annotations(channelId)] },
  );
  const items = q.data ?? [];
  if (items.length === 0) return null;
  return (
    <Collapsible summary={`未收的${terms.thread}（${String(items.length)}）`}>
      <List
        items={items}
        itemKey={(a) => a.id}
        render={(a) => (
          <>
            {a.text} {!readOnly ? <Button loading={resolve.isPending} onClick={() => { resolve.mutate(a.id); }}>收线</Button> : null}
          </>
        )}
      />
    </Collapsible>
  );
}
