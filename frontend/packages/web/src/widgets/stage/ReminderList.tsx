import type { Reminder } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, List } from "@fireside/ui";
import { useActKeys } from "../../features/actActions";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";

export function ReminderList({ actId, reminders }: { actId: string; reminders: Reminder[] }) {
  const c = useClient();
  const keys = useActKeys(actId);
  const dismiss = useAction((id: string) => c.POST(`/reminders/${id}/dismiss`), { invalidate: keys });
  const use = useAction((id: string) => c.POST(`/reminders/${id}/use`), { invalidate: keys });
  const shown = reminders.filter((r) => r.status === "shown");
  if (shown.length === 0) return <p className="creative-muted">本幕暂无提醒。</p>;
  return (
    <section className="reminder-panel" aria-label={terms.reminder}>
      <List
        items={shown}
        itemKey={(r) => r.id}
        render={(r) => (
          <>
            {r.text} <Button loading={use.isPending && use.variables === r.id} onClick={() => { use.mutate(r.id); }}>这幕用它</Button> <Button loading={dismiss.isPending && dismiss.variables === r.id} onClick={() => { dismiss.mutate(r.id); }}>知道了</Button>
          </>
        )}
      />
    </section>
  );
}
