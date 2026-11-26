import type { RuleSystem } from "@fireside/api-client";
import { Banner, Button, Dialog, Field, FilePicker, MotionReveal, ProceduralCover, TextInput, ThemeScope } from "@fireside/ui";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useRules } from "../entities/rules/api";
import { useModules } from "../entities/modules/api";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { APP_MODULES, rulePath } from "../shared/modules";
import { useModuleTheme } from "../shared/moduleTheme";
import { EmptyState } from "../shared/ui/EmptyState";
import { Icon } from "../shared/ui/Icon";
import { SearchField } from "../shared/ui/SearchField";
import "../features/modules/modules.css";
import "../shared/studio-desk.css";


function RuleStudioCard({
  item,
  moduleCount,
  index,
}: {
  item: RuleSystem;
  moduleCount: number;
  index: number;
}) {
  const { theme } = useModuleTheme([item.system]);
  const ruleTypes = item.doc_types.filter((docType) => docType.key !== "text");

  const typePreview = ruleTypes
    .map((docType) => docType.label)
    .join(" · ");

  return (
    <MotionReveal variant="rise" delayIndex={index}>
      <ThemeScope theme={theme} className="studio-module-scope">
        <Link className="module-card studio-module-card fs-motion-card is-interactive" to={rulePath(item.system)}>
          <ProceduralCover className="studio-module-cover" title={item.title} seed={item.system} variant="studio">
            <div className="studio-cover-chips">
              <span className="studio-chip-glass">
                <Icon name="dice" size={12} />
                {item.system}
              </span>
            </div>
          </ProceduralCover>
          <div className="studio-module-body">
            <h2 className="studio-module-title">{item.title}</h2>
            {typePreview ? <p className="studio-module-seed">{typePreview}</p> : null}
          </div>
          <div className="studio-module-foot">
            <span>
              {ruleTypes.length} 种文档类型
              {moduleCount > 0 ? ` · ${String(moduleCount)} 个模组` : ""}
            </span>
            <span className="studio-module-foot-action">进入编辑 →</span>
          </div>
        </Link>
      </ThemeScope>
    </MotionReveal>
  );
}

export function RulesPage() {
  const client = useClient();
  const navigate = useNavigate();
  const rulesQuery = useRules();
  const modules = useModules();
  const [search, setSearch] = useState("");
  const [importing, setImporting] = useState(false);
  const [packFile, setPackFile] = useState<File | null>(null);
  const [creating, setCreating] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newSystem, setNewSystem] = useState("");

  // List the rule packs currently installed in the workspace.
  const systems: RuleSystem[] = rulesQuery.data ?? [];

  const moduleCounts = useMemo(() => {
    const counts = new Map<string, number>();

    for (const mod of modules.data ?? []) {
      if (mod.rules) counts.set(mod.rules, (counts.get(mod.rules) ?? 0) + 1);
    }

    return counts;
  }, [modules.data]);

  const uploadPack = useAction((file: File) => client.upload<RuleSystem>("/rules/import", file), {
    invalidate: [qk.rules()],
    successText: "规则资料包已导入",
    onSuccess: (pack) => {
      setPackFile(null);
      setImporting(false);
      void navigate(rulePath(pack.system));
    },
    onError: () => true,
  });

  const createRule = useAction(
    () => client.PUT<RuleSystem>(`/rules/${encodeURIComponent(newSystem.trim().toLowerCase())}`, {
      body: {
        title: newTitle.trim(),
        doc_types: [],
      },
    }),
    {
      invalidate: [qk.rules()],
      successText: "规则已创建",
      onSuccess: (created) => {
        setCreating(false);
        setNewTitle("");
        setNewSystem("");
        void navigate(rulePath(created.system));
      },
      onError: () => true,
    },
  );

  const query = search.trim().toLocaleLowerCase();

  const shown = query
    ? systems.filter((item) => `${item.title} ${item.system}`.toLocaleLowerCase().includes(query))
    : systems;

  return (
    <main className="studio-desk-page module-list-page">
      <header className="studio-desk-header">
        <div>
          <h1>{APP_MODULES.rules.label}</h1>
        </div>
        <div className="toolbar">
          <Button onClick={() => { uploadPack.reset(); setImporting(true); }}>
            <Icon name="upload" size={15} />导入规则包
          </Button>
          <Button variant="primary" onClick={() => { createRule.reset(); setCreating(true); }}>
            <Icon name="plus" size={16} />新建规则
          </Button>
        </div>
      </header>

      {systems.length > 2 ? (
        <div className="library-search-row" style={{ marginBottom: 20 }}>
          <SearchField value={search} onChange={setSearch} label="搜索规则" placeholder="搜索规则名称或标识…" />
        </div>
      ) : null}

      {shown.length > 0 ? (
        <div className="studio-module-grid">
          {shown.map((item, index) => (
            <RuleStudioCard
              key={item.system}
              item={item}
              moduleCount={moduleCounts.get(item.system) ?? 0}
              index={index}
            />
          ))}
        </div>
      ) : query ? (
        <EmptyState
          tone="quiet"
          icon="search"
          title="找不到相符的规则。"
          hint="换个关键词试试，或清空筛选查看全部规则。"
          action={<Button onClick={() => { setSearch(""); }}>清空搜索</Button>}
        />
      ) : (
        <EmptyState
          tone="invite"
          icon="dice"
          title="桌边还没有定下规矩。"
          hint="导入现成规则包，或亲手写下第一套检定方式与文档类型。"
          action={<Button variant="primary" onClick={() => { createRule.reset(); setCreating(true); }}><Icon name="plus" size={16} />新建规则</Button>}
        />
      )}

      <Dialog
        open={creating}
        onClose={() => { if (!createRule.isPending) setCreating(false); }}
        title="新建规则"
        footer={
          <Button
            variant="primary"
            disabled={systems.some(rule => rule.system === newSystem.trim().toLowerCase()) || !newTitle.trim() || !/^[a-z0-9][a-z0-9_-]{1,63}$/.test(newSystem.trim())}
            loading={createRule.isPending}
            onClick={() => { createRule.mutate(); }}
          >
            创建规则
          </Button>
        }
      >
        <div className="stack">
          <Field label="规则名称">
            <TextInput
              autoFocus
              value={newTitle}
              maxLength={120}
              placeholder="如：天地武艺"
              disabled={createRule.isPending}
              onChange={setNewTitle}
            />
          </Field>
          <Field label="规则标识">
            <TextInput
              value={newSystem}
              maxLength={64}
              placeholder="如：tiandi_wuyi"
              disabled={createRule.isPending}
              onChange={setNewSystem}
            />
          </Field>
          {createRule.error ? <Banner tone="danger">{errorText(createRule.error)}</Banner> : null}
        </div>
      </Dialog>

      <Dialog
        open={importing}
        onClose={() => { if (!uploadPack.isPending) setImporting(false); }}
        title="导入规则资料包"
        footer={
          <Button
            variant="primary"
            disabled={!packFile}
            loading={uploadPack.isPending}
            onClick={() => { if (packFile) uploadPack.mutate(packFile); }}
          >
            导入
          </Button>
        }
      >
        <div className="stack">
          <FilePicker
            label="选择规则文档 ZIP"
            accept=".zip,application/zip"
            value={packFile}
            disabled={uploadPack.isPending}
            onChange={(chosen) => { setPackFile(chosen); uploadPack.reset(); }}
          />
          {uploadPack.error ? <Banner tone="danger">{errorText(uploadPack.error)}</Banner> : null}
        </div>
      </Dialog>
    </main>
  );
}
