import { Link } from "react-router";

export function NotFoundPage() {
  return (
    <main>
      <h1>找不到这一页</h1>
      <Link to="/">回到书房</Link>
    </main>
  );
}
