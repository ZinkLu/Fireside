import { Link } from "react-router";
import { EmptyState } from "../shared/ui/EmptyState";

export function NotFoundPage() {
  return <main className="page"><EmptyState icon="search" heading="h1" title="页面不存在" actions={<Link className="fs-btn fs-btn--primary" to="/">返回首页</Link>} /></main>;
}
