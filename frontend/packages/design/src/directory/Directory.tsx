import { MOCK_MODULES } from "@fireside/mock";
import { FIRESIDE_THEME } from "@fireside/theme";
import { Icon, ThemeScope, type IconName } from "@fireside/ui";

interface Entry {
  href: string;
  title: string;
  icon: IconName;
}

const PAGES: readonly Entry[] = [
  { href: "./pages.html#/hearth", title: "炉边", icon: "flame" },
  { href: "./pages.html#/catalog", title: "模组馆", icon: "book" },
  { href: `./pages.html#/lobby/${MOCK_MODULES[0].id}`, title: "入座", icon: "users" },
  { href: "./pages.html#/table", title: "牌桌", icon: "dice" },
  { href: "./pages.html#/editor", title: "编辑器", icon: "quill" },
];

const GALLERY: readonly Entry[] = [
  { href: "./components.html#/components", title: "全部组件", icon: "module" },
  { href: "./components.html#/tokens", title: "样式与动效", icon: "palette" },
  { href: "./components.html#/spec", title: "一页全览", icon: "eye" },
];

function Column({ title, entries }: { title: string; entries: readonly Entry[] }) {
  return (
    <section className="dir-column">
      <h2>{title}</h2>
      <ul>
        {entries.map((entry) => (
          <li key={entry.href}>
            <a href={entry.href}>
              <Icon name={entry.icon} size={20} />
              <span>{entry.title}</span>
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Preview index for sample pages and the component catalog. */
export function Directory() {
  return (
    <ThemeScope theme={FIRESIDE_THEME} className="dir-root">
      <header className="dir-head">
        <Icon name="flame" size={28} weight="duotone" />
        <h1>Fireside 设计</h1>
      </header>
      <div className="dir-columns">
        <Column title="页面" entries={PAGES} />
        <Column title="组件预览" entries={GALLERY} />
      </div>
    </ThemeScope>
  );
}
