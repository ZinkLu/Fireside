import { Banner, Button, Dialog, Field, MotionReveal, ProceduralCover, Select, TextArea, TextInput, ThemeScope } from "@fireside/ui";
import type { Module, ModuleWorkspace } from "@fireside/api-client";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { ruleLabel, ruleOptions, useRules } from "../entities/rules/api";
import { useWorlds } from "../entities/world";
import { moduleError, useModules } from "../entities/modules/api";
import { WorldBindings } from "../features/modules/WorldBindings";
import { ModulePackageImport } from "../features/modules/ModulePackages";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { APP_MODULES } from "../shared/modules";
import { useModuleTheme } from "../shared/moduleTheme";
import { EmptyState } from "../shared/ui/EmptyState";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";
import { SearchField } from "../shared/ui/SearchField";
import "../features/modules/modules.css";
import "../shared/studio-desk.css";

/** Module creation payload; rules is sent only when a rule system is chosen. */
interface ModuleCreateBody {
  title: string;
  seed: string;
  source_world_id: string | null;
  library_world_ids: string[];
  rules?: string | null;
}

function ModuleStudioCard({ module, worldName, index }: { module: Module; worldName?: string; index: number }) {
  const rulesQuery = useRules();
  const ruleName = ruleLabel(rulesQuery.data, module.rules);
  const { theme } = useModuleTheme([module.id, module.world_id]);

  return (
    <MotionReveal variant="rise" delayIndex={index}>
      <ThemeScope theme={theme} className="studio-module-scope">
        <Link className="module-card studio-module-card fs-motion-card is-interactive" to={`/modules/${module.id}`}>
          <ProceduralCover className="studio-module-cover" title={module.title} seed={module.id} variant="studio">
            <div className="studio-cover-chips">
              <span className="studio-chip-glass">
                <i className="studio-theme-dot" aria-hidden="true" />
                {theme.name}
              </span>
              <span className="studio-chip-glass is-subtle">
                <Icon name="dice" size={12} />
                {ruleName}
              </span>
              {worldName ? (
                <span className="studio-chip-glass is-subtle">
                  <Icon name="world" size={12} />
                  {worldName}
                </span>
              ) : null}
            </div>
          </ProceduralCover>
          <div className="studio-module-body">
            <h2 className="studio-module-title">{module.title}</h2>
            {module.seed ? <p className="studio-module-seed">{module.seed}</p> : null}
          </div>
          <div className="studio-module-foot">
            <span>
              {module.cast.length ? `${String(module.cast.length)} 个人物入座` : "还没选入座的人物"}
            </span>
            <span className="studio-module-foot-action">进入编辑 →</span>
          </div>
        </Link>
      </ThemeScope>
    </MotionReveal>
  );
}

export function ModulesPage() {
  const modules = useModules();
  const worlds = useWorlds();
  const rulesQuery = useRules();
  const client = useClient();
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(params.has("new"));
  const [title, setTitle] = useState("");
  const [seed, setSeed] = useState("");
  const [base, setBase] = useState(params.get("world") ?? "");
  const [chosenRule, setRules] = useState<string | null>(params.get("rules"));
  const [libraries, setLibraries] = useState<string[]>([]);
  const rules = chosenRule ?? worlds.data?.find(world => world.id === base)?.rules ?? "";

  const create = useAction(
    () => {
      const body: ModuleCreateBody = { title: title.trim(), seed, source_world_id: base || null, library_world_ids: libraries.filter(id => id !== base) };

      if (chosenRule !== null) body.rules = chosenRule;

      return client.POST<ModuleWorkspace>("/modules", { body });
    },
    {
      invalidate: [qk.modules()],
      onSuccess: (workspace) => { void nav(`/modules/${workspace.module.id}`); },
      onError: () => true,
    },
  );

  const worldNames = new Map((worlds.data ?? []).map((w) => [w.id, w.name]));
  const query = search.trim().toLocaleLowerCase();

  return <main className="studio-desk-page module-list-page">
    <header className="studio-desk-header">
      <div>
        <h1>{APP_MODULES.modules.label}</h1>
      </div>
      <div className="toolbar">
        <ModulePackageImport />
        <Button variant="primary" onClick={() => { create.reset(); setOpen(true); }}><Icon name="plus" size={16} />新建模组</Button>
      </div>
    </header>
    {(modules.data?.length ?? 0) > 2 ? (
      <div className="library-search-row" style={{ marginBottom: 20 }}>
        <SearchField value={search} onChange={setSearch} label="搜索模组" placeholder="搜索模组标题或构思…" />
      </div>
    ) : null}
    <QueryState q={modules}>{(items) => {
      const shown = query ? items.filter((item) => `${item.title} ${item.seed} ${ruleLabel(rulesQuery.data, item.rules)}`.toLocaleLowerCase().includes(query)) : items;

      if (shown.length) {
        return <div className="studio-module-grid">
          {shown.map((module, i) => <ModuleStudioCard key={module.id} module={module} index={i} worldName={module.source_world_id ? worldNames.get(module.source_world_id) : undefined} />)}
        </div>;
      }

      if (query) {
        return (
          <EmptyState
            tone="quiet"
            icon="search"
            title="找不到相符的模组。"
            hint="换个关键词试试，或清空筛选查看全部模组。"
            action={<Button onClick={() => { setSearch(""); }}>清空搜索</Button>}
          />
        );
      }

      return (
        <EmptyState
          tone="invite"
          icon="module"
          title="还没有模组。先写一场只有一页的开场。"
          hint="一个场景、两位人物，就足够围着炉火讲完第一夜。"
          action={<Button variant="primary" onClick={() => { create.reset(); setOpen(true); }}><Icon name="plus" size={16} />新建模组</Button>}
        />
      );
    }}</QueryState>
    <Dialog open={open} onClose={() => { if (!create.isPending) { setOpen(false); setParams({}); } }} title="新建模组" footer={<Button variant="primary" loading={create.isPending} disabled={!title.trim()} onClick={() => { create.mutate(); }}>创建模组</Button>}>
      <div className="stack">
        <Field label="模组标题"><TextInput value={title} onChange={setTitle} placeholder="模组标题" disabled={create.isPending} /></Field>
        <Field label="基于世界（选填）"><Select value={base} onChange={setBase} options={[{ value: "", label: "从空白开始" }, ...(worlds.data ?? []).map((world) => ({ value: world.id, label: world.name }))]} disabled={create.isPending} /></Field>
        <Field label="采用规则"><Select aria-label="采用规则" value={base && chosenRule === null ? "__world__" : rules}
          onChange={value => { setRules(value === "__world__" ? null : value); }}
          options={[...(base ? [{value: "__world__", label: `继承世界规则（${ruleLabel(rulesQuery.data, worlds.data?.find(w => w.id === base)?.rules ?? "")}）`}] : []), ...ruleOptions(rulesQuery.data, rules)]}
          disabled={create.isPending} /></Field>
        <Field label="简介（选填）"><TextArea value={seed} onChange={setSeed} rows={3} disabled={create.isPending} /></Field>
        <WorldBindings base={base} selected={libraries} onChange={setLibraries} />
        {worlds.isError ? <Banner tone="danger">世界列表未能读取，可以先从空白开始。</Banner> : null}
        {create.error ? <Banner tone="danger">{moduleError(create.error)}</Banner> : null}
      </div>
    </Dialog>
  </main>;
}
