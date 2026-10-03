import { Link } from "react-router";
import { Icon } from "../shared/ui/Icon";

export function NotFoundPage() {
  return <main className="page"><div className="empty-state"><Icon name="book" size={36} /><span className="page-eyebrow">404</span><h1>页面不存在</h1><p>请检查地址，或返回书房。</p><Link className="button button-primary" to="/">回到书房<Icon name="arrow" size={16} /></Link></div></main>;
}
