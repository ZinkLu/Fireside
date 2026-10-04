// 通用长任务（总结重生成 / 自动推进 / 折叠）：轮询 GET /tasks/{id}，可取消。
import type { TaskResource } from "@fireside/api-client";
import { Button } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";

const DONE = ["succeeded", "failed", "cancelled", "done"];
const LABEL: Record<string, string> = { queued: "排队中", running: "进行中", succeeded: "已完成", failed: "失败", cancelled: "已取消", done: "已完成" };

export function TaskStatus({ taskId, label }: { taskId: string; label: string }) {
  const c = useClient();
  const q = useQuery({
    queryKey: ["task", taskId],
    queryFn: () => c.GET<TaskResource>(`/tasks/${taskId}`),
    refetchInterval: (query) => (DONE.includes(query.state.data?.status ?? "") ? false : 2000),
  });
  const cancel = useAction(() => c.POST<TaskResource>(`/tasks/${taskId}/cancel`), { invalidate: [["task", taskId]] });
  const t = q.data;
  if (q.isError) return <span role="alert">{label}状态加载失败。<Button onClick={() => { void q.refetch(); }}>重试</Button></span>;
  if (!t) return <span role="status">正在加载{label}状态…</span>;
  const p = t.progress as { acts_done?: number; acts_requested?: number } | null | undefined;
  return (
    <span role="status" aria-live="polite">
      {label}：{LABEL[t.status] ?? t.status}
      {p?.acts_requested ? `（${String(p.acts_done ?? 0)} / ${String(p.acts_requested)} 幕）` : ""}{" "}
      {!DONE.includes(t.status) ? <Button loading={cancel.isPending} onClick={() => { cancel.mutate(); }}>取消任务</Button> : null}
    </span>
  );
}
