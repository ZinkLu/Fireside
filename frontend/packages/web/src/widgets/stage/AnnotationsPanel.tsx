import { terms } from "@fireside/domain";
import { Button, Collapsible, List } from "@fireside/ui";
import { useAnnotations } from "../../entities/channel";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { useChannelScope } from "../../shared/view/channelScope";

/** 未收的线头（作者批注）：收线 = PATCH status=resolved。 */
export function AnnotationsPanel({ currentActId, readOnly = false, inline = false }: { currentActId: string | null; readOnly?: boolean; inline?: boolean }) {
  const c = useClient();
  const { channelId, viewMode } = useChannelScope();
  const q = useAnnotations(channelId, viewMode.kind === "author");
  const resolve = useAction(
    (id: string) => c.PATCH(`/annotations/${id}`, { body: { status: "resolved", resolved_act_id: currentActId ?? undefined } }),
    { invalidate: [qk.annotations(channelId)] },
  );
  const items = q.data ?? [];
  if (q.isError) return <p role="alert">批注加载失败。<Button onClick={() => { void q.refetch(); }}>重试</Button></p>;
  if (q.isPending) return <p className="creative-muted" role="status">正在加载批注…</p>;
  if (items.length === 0) return inline ? <section className="stage-annotations"><h2>{terms.thread}</h2><p className="creative-muted">暂无未回收的伏笔。</p></section> : null;
  const contents = (
    <List
        items={items}
        itemKey={(a) => a.id}
        render={(a) => (
          <>
            {a.text} {!readOnly ? <Button loading={resolve.isPending && resolve.variables === a.id} onClick={() => { resolve.mutate(a.id); }}>收线</Button> : null}
          </>
        )}
      />
  );
  return inline ? <section className="stage-annotations"><h2>未收的{terms.thread}（{items.length}）</h2>{contents}</section> : <Collapsible summary={`未收的${terms.thread}（${String(items.length)}）`}>{contents}</Collapsible>;
}
