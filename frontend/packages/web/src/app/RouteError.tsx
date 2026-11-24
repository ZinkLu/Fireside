import { Button } from "@fireside/ui";
import { EmptyState } from "../shared/ui/EmptyState";

export function RouteError() {
  return <main className="route-error"><EmptyState icon="flame" heading="h1" title="页面加载失败" actions={<><Button type="button" variant="primary" onClick={() => { window.location.reload(); }}>重新加载</Button><a className="fs-btn" href="/">返回首页</a></>}>请重新加载，或返回首页。</EmptyState></main>;
}
