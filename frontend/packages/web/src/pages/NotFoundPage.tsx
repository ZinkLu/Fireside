import { Link } from "react-router";

export function NotFoundPage() {
  return <main className="page"><div className="empty-state"><h1>页面不存在</h1><p>请检查地址，或返回首页。</p><Link className="button button-primary" to="/">返回首页</Link></div></main>;
}
