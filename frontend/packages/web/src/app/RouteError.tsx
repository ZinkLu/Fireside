import { Button } from "@fireside/ui";
import { EmptyState } from "../shared/ui/EmptyState";

export function RouteError() {
  return (
    <main className="route-error">
      <EmptyState
        tone="invite"
        icon="flame"
        heading="h1"
        title="这一页没能顺利展开。"
        hint={<>可以重新加载，或<a href="/">回到炉边</a>。</>}
        action={<Button type="button" variant="primary" onClick={() => { window.location.reload(); }}>重新加载</Button>}
      />
    </main>
  );
}
