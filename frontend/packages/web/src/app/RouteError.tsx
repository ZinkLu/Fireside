import { Button } from "@fireside/ui";
import { Icon } from "../shared/ui/Icon";

export function RouteError() {
  return <main className="route-error"><div className="empty-state"><Icon name="book" size={32} /><span className="page-eyebrow">FIRESIDE</span><h1>页面加载失败</h1><p>请重新加载，或返回书房。</p><div className="toolbar"><Button type="button" className="button-primary" onClick={() => { window.location.reload(); }}>重新加载</Button><a className="button" href="/">回到书房</a></div></div></main>;
}
