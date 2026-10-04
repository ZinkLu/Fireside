import { Button } from "@fireside/ui";

export function RouteError() {
  return <main className="route-error"><div className="empty-state"><h1>页面加载失败</h1><p>请重新加载，或返回书房。</p><div className="toolbar"><Button type="button" className="button-primary" onClick={() => { window.location.reload(); }}>重新加载</Button><a className="button" href="/">回到书房</a></div></div></main>;
}
