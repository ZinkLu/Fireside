import type { WorldDetail } from "@fireside/api-client";
import { markdownPreview } from "@fireside/domain";
import { Button, MotionReveal, ProceduralCover, ThemeScope } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useWorlds } from "../entities/world";
import { NewWorldDialog } from "../features/authoring/NewWorldDialog";
import { APP_MODULES } from "../shared/modules";
import { useModuleTheme } from "../shared/moduleTheme";
import { EmptyState } from "../shared/ui/EmptyState";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";
import { SearchField } from "../shared/ui/SearchField";
import "../features/modules/modules.css";
import "../shared/studio-desk.css";

function WorldStudioCard({ world, index }: { world: WorldDetail; index: number }) {
  const description = markdownPreview(world.description);
  const { theme } = useModuleTheme([world.id]);

  return (
    <MotionReveal variant="rise" delayIndex={index}>
      <ThemeScope theme={theme} className="studio-module-scope">
        <Link className="module-card studio-module-card fs-motion-card is-interactive" to={`/worlds/${world.id}`}>
          <ProceduralCover className="studio-module-cover" title={world.name} seed={world.id} variant="studio">
            <div className="studio-cover-chips">
              <span className="studio-chip-glass">
                <i className="studio-theme-dot" aria-hidden="true" />
                {theme.name}
              </span>
              <span className="studio-chip-glass is-subtle">
                <Icon name="world" size={12} />
                世界
              </span>
            </div>
          </ProceduralCover>
          <div className="studio-module-body">
            <h2 className="studio-module-title">{world.name}</h2>
            {description ? <p className="studio-module-seed">{description}</p> : null}
          </div>
          <div className="studio-module-foot">
            <span>
              {world.stats.characters} 个人物 · {world.stats.entities} 个词条
            </span>
            <span className="studio-module-foot-action">进入编辑 →</span>
          </div>
        </Link>
      </ThemeScope>
    </MotionReveal>
  );
}

export function WorldsPage() {
  const worlds = useWorlds();
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);
  const query = search.trim().toLocaleLowerCase();

  return (
    <main className="studio-desk-page module-list-page">
      <header className="studio-desk-header">
        <div>
          <h1>{APP_MODULES.worlds.label}</h1>
        </div>
        <div className="toolbar">
          <Button variant="primary" onClick={() => { setCreating(true); }}>
            <Icon name="plus" size={16} />新建世界
          </Button>
        </div>
      </header>
      {(worlds.data?.length ?? 0) > 2 ? (
        <div className="library-search-row" style={{ marginBottom: 20 }}>
          <SearchField value={search} onChange={setSearch} label="搜索世界" placeholder="搜索世界…" />
        </div>
      ) : null}
      <QueryState q={worlds}>{(items) => {
        const shown = query
          ? items.filter((world) => `${world.name} ${markdownPreview(world.description)}`.toLocaleLowerCase().includes(query))
          : items;

        if (shown.length) {
          return (
            <div className="studio-module-grid">
              {shown.map((world, i) => <WorldStudioCard key={world.id} world={world} index={i} />)}
            </div>
          );
        }

        if (query) {
          return (
            <EmptyState
              tone="quiet"
              icon="search"
              title="找不到相符的世界。"
              hint="换个关键词试试，或清空筛选查看全部世界。"
              action={<Button onClick={() => { setSearch(""); }}>清空搜索</Button>}
            />
          );
        }

        return (
          <EmptyState
            tone="invite"
            icon="world"
            title="一片尚未命名的天地。"
            hint="记下城邦、人物与旧事，之后每部模组都能随时引用。"
            action={<Button variant="primary" onClick={() => { setCreating(true); }}><Icon name="plus" size={16} />新建世界</Button>}
          />
        );
      }}</QueryState>
      {creating ? <NewWorldDialog onClose={() => { setCreating(false); }} /> : null}
    </main>
  );
}
