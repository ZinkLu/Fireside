import { Link } from "react-router";
import { APP_MODULES } from "@/entities/navigation";
import { EmptyState } from "@fireside/ui";

export function NotFoundPage() {
  return (
    <main className="page">
      <EmptyState
        tone="invite"
        icon="search"
        heading="h1"
        title="这条线索断了。"
        hint="这一页不存在，或者已经被收进旧档案里了。"
        action={<Link data-variant="primary" className="fs-btn fs-btn--primary" to={APP_MODULES.home.to}>{`返回${APP_MODULES.home.label}`}</Link>}
      />
    </main>
  );
}
