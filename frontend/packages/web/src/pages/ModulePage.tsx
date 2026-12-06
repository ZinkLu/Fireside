import type { ModulePatch, ModuleVersion, ModuleWorkspace } from "@fireside/api-client";
import { formatWhen } from "@fireside/domain";
import { Banner, Button, Dialog, Field, Icon, Select, TextArea, TextInput, ThemeScope, type MenuItem } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ruleOptions, useRules } from "../entities/rules/api";
import { moduleError, useModule } from "../entities/modules/api";
import { formatModuleVersionTitle } from "../entities/modules/versionLabel";
import { useClient } from "../shared/api/client";
import { mediaImageUrl } from "../shared/api/mediaImage";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { useWikiDraftIds } from "../shared/drafts";
import { APP_MODULES } from "../shared/modules";
import { useAppTheme } from "../shared/appTheme";
import { QueryState } from "../shared/ui/QueryState";
import { WorldBindings } from "../features/modules/WorldBindings";
import { useWorlds } from "../entities/world";
import { AvatarPickerDialog } from "../widgets/editor/AvatarPickerDialog";
import { DocumentWorkspace } from "../widgets/editor/DocumentWorkspace";

type ActiveDialog = "info" | "versions" | "delete" | null;

function ModuleVersionsDialog({
  open,
  saving,
  workspace,
  onClose,
}: {
  open: boolean;
  saving: boolean;
  workspace: ModuleWorkspace;
  onClose: () => void;
}) {
  const { module, missing } = workspace;
  const client = useClient();
  const dirty = useWikiDraftIds(module.world_id).size > 0;
  const [label, setLabel] = useState("");
  const [exportingId, setExportingId] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  const query = useQuery({
    queryKey: qk.moduleVersions(module.id),
    queryFn: () => client.GET<ModuleVersion[]>(`/modules/${module.id}/versions`),
    enabled: open,
  });

  const save = useAction(
    () => client.POST<ModuleVersion>(`/modules/${module.id}/versions`, { body: { label: label.trim() } }),
    {
      invalidate: [qk.moduleVersions(module.id), qk.module(module.id), qk.playLibrary()],
      successText: "已保存版本",
      onSuccess: () => { setLabel(""); },
      onError: () => true,
    },
  );

  const downloadPackage = async (version: ModuleVersion) => {
    setExportingId(version.id);
    setExportError(null);

    try {
      const blob = await client.blob(`/module-versions/${version.id}/package`);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${module.title}-v${String(version.number)}.fireside.zip`;
      link.click();
      window.setTimeout(() => { URL.revokeObjectURL(url); }, 1000);
    } catch (error) {
      setExportError(moduleError(error));
    } finally {
      setExportingId(null);
    }
  };

  const reason = dirty || saving ? "修改正在保存，请稍候" : missing.length ? `开局前还需要：${missing.join("、")}` : undefined;

  return (
    <Dialog
      open={open}
      onClose={() => { if (!save.isPending) onClose(); }}
      title="版本与开局"
      footer={
        <>
          <Button onClick={onClose}>关闭</Button>
          <Button variant="primary" disabledReason={reason} loading={save.isPending} onClick={() => { save.mutate(); }}>
            保存新版本
          </Button>
        </>
      }
    >
      <div className="ed-dialog-grid">
        {missing.length > 0 ? (
          <div className="ed-readiness">
            <strong>开局之前还要</strong>
            <ul>
              {missing.map((item) => <li key={item}>{item}</li>)}
            </ul>
          </div>
        ) : null}
        <Field label="版本说明（选填）">
          <TextInput
            value={label}
            maxLength={120}
            placeholder="例如：第一次试玩后修订"
            disabled={save.isPending}
            onChange={setLabel}
          />
        </Field>
        {save.error ? <Banner tone="danger">{moduleError(save.error)}</Banner> : null}
        {exportError ? <Banner tone="danger">{exportError}</Banner> : null}
        <QueryState q={query}>
          {(versions) =>
            versions.length ? (
              <ul className="ed-versions-list">
                {versions.map((version) => (
                  <li key={version.id} className="ed-version-row">
                    <div className="ed-version-meta">
                      <strong>{formatModuleVersionTitle(version)}</strong>
                      <span>{formatWhen(version.created_at)}</span>
                    </div>
                    <div className="ed-version-actions">
                      <Button
                        size="sm"
                        loading={exportingId === version.id}
                        onClick={() => { void downloadPackage(version); }}
                      >
                        导出模组包
                      </Button>
                      <Link className="fs-btn fs-btn--sm" to={`/play/new/${version.id}`} onClick={onClose}>
                        开一局
                      </Link>
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted" style={{ margin: 0 }}>尚未定稿。写好开场与入座人物后，保存第一版即可开局。</p>
            )
          }
        </QueryState>
      </div>
    </Dialog>
  );
}

function ModuleEditorContent({ workspace }: { workspace: ModuleWorkspace }) {
  const { module, world, rule_schema: ruleSchema, latest_version } = workspace;
  const client = useClient();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const rulesQuery = useRules();
  const [dialog, setDialog] = useState<ActiveDialog>(() => params.has("versions") ? "versions" : null);
  const [coverPickerOpen, setCoverPickerOpen] = useState(false);
  const [failedInfoCoverKey, setFailedInfoCoverKey] = useState<string | null>(null);
  const [infoTitle, setInfoTitle] = useState(module.title);
  const [infoSeed, setInfoSeed] = useState(module.seed);
  const [infoRules, setInfoRules] = useState(module.rules);
  const [moduleSaving, setModuleSaving] = useState(false);
  const [moduleSaveError, setModuleSaveError] = useState<string | null>(null);

  const worlds = useWorlds();
  const [libraries, setLibraries] = useState<string[]>([]);
  const moduleTheme = useAppTheme();

  // Serialize module edits and conversions to use the latest revision.
  const queue = useRef<Promise<unknown>>(Promise.resolve());

  const enqueueModule = <T,>(run: (latest: ModuleWorkspace) => Promise<T>): Promise<T> => {
    const next = queue.current.then(async () => {
      const latest = qc.getQueryData<ModuleWorkspace>(qk.module(module.id)) ?? workspace;
      setModuleSaving(true);
      setModuleSaveError(null);

      try {
        return await run(latest);
      } catch (error) {
        setModuleSaveError(moduleError(error));
        void qc.invalidateQueries({ queryKey: qk.module(module.id) });
        throw error;
      } finally {
        setModuleSaving(false);
      }
    });

    queue.current = next.then(() => undefined, () => undefined);

    return next;
  };

  const patchModule = (build: (latest: ModuleWorkspace) => Partial<Omit<ModulePatch, "expected_revision">>) =>
    enqueueModule(async (latest) => {
      const updated = await client.PATCH<ModuleWorkspace>(`/modules/${module.id}`, {
        body: { expected_revision: latest.module.revision, ...build(latest) },
      });

      qc.setQueryData(qk.module(module.id), updated);
      void qc.invalidateQueries({ queryKey: qk.modules() });
      void qc.invalidateQueries({ queryKey: qk.playLibrary() });

      return updated;
    });

  const handleSelectCover = (nextCoverRef: string | null) => {
    if (nextCoverRef === (module.cover_ref ?? null)) return;

    void patchModule(() => (nextCoverRef ? { cover_ref: nextCoverRef } : { clear_cover: true })).catch(() => undefined);
  };

  const removeModule = useAction(() => client.DELETE(`/modules/${module.id}`), {
    invalidate: [qk.modules(), qk.playLibrary()],
    successText: "模组已删除",
    onSuccess: () => { void navigate(APP_MODULES.modules.to); },
    onError: () => true,
  });

  const menuItems: MenuItem[] = [
    {
      key: "info",
      label: "模组信息与主题色…",
      onSelect: () => {
        setInfoTitle(module.title);
        setInfoSeed(module.seed);
        setInfoRules(module.rules);
        setLibraries(module.sources.filter(s => s.world_id !== module.source_world_id).map(s => s.world_id));
        setDialog("info");
      },
    },
    {
      key: "cover",
      label: module.cover_ref ? "更换封面…" : "设置封面…",
      onSelect: () => { setCoverPickerOpen(true); },
    },
    { key: "versions", label: "版本与开局…", onSelect: () => { setDialog("versions"); } },
    { key: "delete", label: "删除模组…", danger: true, onSelect: () => { removeModule.reset(); setDialog("delete"); } },
  ];

  return (
    <>
      <DocumentWorkspace scope="module" containerId={module.world_id} module={module}
        title={module.title}
        description={module.seed}
        cover={{
          image: workspace.cover,
          hasCover: Boolean(module.cover_ref),
          busy: moduleSaving,
          onPick: () => { setCoverPickerOpen(true); },
          onClear: () => { handleSelectCover(null); },
        }}
        menu={menuItems}
        notice={moduleSaveError && dialog !== "info" && <Banner tone="danger">{moduleSaveError}</Banner>}
        primaryAction={
          <div className="ed-play-cluster">
            <Button
              variant="ghost"
              size="sm"
              className="ed-version-pill"
              aria-label={latest_version ? `第 ${String(latest_version.number)} 版，查看版本与开局` : "未保存版本，查看版本与开局"}
              title={latest_version ? `第 ${String(latest_version.number)} 版 · 版本与开局` : "未保存版本 · 版本与开局"}
              onClick={() => { setDialog("versions"); }}
            >
              {latest_version ? `v${String(latest_version.number)}` : "草稿"}
            </Button>
            {latest_version ? (
              <Link className="fs-btn fs-btn--sm" to={`/play/new/${latest_version.id}`}>
                <Icon name="play" size={14} />试玩
              </Link>
            ) : (
              <Button size="sm" onClick={() => { setDialog("versions"); }}>
                <Icon name="play" size={14} />开局
              </Button>
            )}
          </div>
        }
        footer={
          <span>{module.rules ? ruleSchema.title || module.rules : "不绑规则"}</span>
        }
        schema={ruleSchema} storedTree={world.file_tree} />
      <Dialog
        open={dialog === "info"}
        title="模组信息与主题色"
        onClose={() => { setDialog(null); }}
        footer={
          <>
            <Button onClick={() => { setDialog(null); }}>取消</Button>
            <Button
              variant="primary"
              disabled={!infoTitle.trim()}
              loading={moduleSaving}
              onClick={() => {
                const patch: Partial<Omit<ModulePatch, "expected_revision">> = { title: infoTitle.trim(), seed: infoSeed };

                if (libraries.join() !== module.sources.filter(s => s.world_id !== module.source_world_id).map(s => s.world_id).join()) patch.library_world_ids = libraries;

                if (infoRules !== module.rules) patch.rules = infoRules;

                void patchModule(() => patch).then(() => { setDialog(null); }).catch(() => undefined);
              }}
            >
              保存
            </Button>
          </>
        }
      >
        <div className="ed-dialog-grid">
          {moduleSaveError && <Banner tone="danger">{moduleSaveError}</Banner>}
          <Field label="标题">
            <TextInput value={infoTitle} maxLength={200} onChange={setInfoTitle} />
          </Field>
          <Field label="规则">
            <Select
              aria-label="规则"
              value={infoRules}
              options={ruleOptions(rulesQuery.data, infoRules)}
              onChange={setInfoRules}
            />
          </Field>
          <WorldBindings base={module.source_world_id ?? ""} selected={libraries} pins={module.sources} onChange={setLibraries} />
          <Field label="简介">
            <TextArea rows={3} value={infoSeed} onChange={setInfoSeed} />
          </Field>
          <Field label="模组封面">
            <div className="ed-info-cover-row">
              {workspace.cover && failedInfoCoverKey !== workspace.cover.key ? (
                <span className="ed-info-cover-thumb">
                  <img
                    src={mediaImageUrl(workspace.cover.key, "thumb")}
                    alt={`${module.title} 封面`}
                    onError={() => { setFailedInfoCoverKey(workspace.cover?.key ?? null); }}
                  />
                </span>
              ) : (
                <span className="ed-info-cover-empty muted">默认封面</span>
              )}
              <div className="ed-info-cover-actions">
                <Button size="sm" disabled={moduleSaving} onClick={() => { setCoverPickerOpen(true); }}>
                  {module.cover_ref ? "更换封面" : "设置封面"}
                </Button>
                {module.cover_ref ? (
                  <Button size="sm" variant="ghost" disabled={moduleSaving} onClick={() => { handleSelectCover(null); }}>
                    移除封面
                  </Button>
                ) : null}
              </div>
            </div>
          </Field>
          <Field label="全局主题色">
            <div className="ed-swatches">
              {moduleTheme.presets.map((preset) => (
                <ThemeScope key={preset.id} theme={preset}>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="ed-swatch"
                    aria-pressed={moduleTheme.theme.id === preset.id}
                    onClick={() => { moduleTheme.setPreset(preset.id); }}
                  >
                    <i aria-hidden="true" />{preset.name}
                  </Button>
                </ThemeScope>
              ))}
              <label className="ed-color-custom">
                <TextInput
                  type="color"
                  aria-label="自定义主题色"
                  value={moduleTheme.theme.colors.accent}
                  onChange={moduleTheme.setCustomColor}
                />
                <span>自定义</span>
              </label>
            </div>
          </Field>
          {module.source_world_id ? (
            <p className="muted" style={{ margin: 0 }}>
              故事世界 {worlds.data?.some(w => w.id === module.source_world_id) ? <Link to={`/worlds/${module.source_world_id}`}>{worlds.data.find(w => w.id === module.source_world_id)?.name}</Link> : module.sources.find(s => s.world_id === module.source_world_id)?.name ?? module.source_world_id}
            </p>
          ) : null}
        </div>
      </Dialog>

      {coverPickerOpen ? (
        <AvatarPickerDialog
          mode="cover"
          worldId={module.world_id}
          current={module.cover_ref ?? null}
          documentName={module.title}
          onSelect={handleSelectCover}
          onClose={() => { setCoverPickerOpen(false); }}
        />
      ) : null}

      <ModuleVersionsDialog open={dialog === "versions"} workspace={workspace} saving={moduleSaving} onClose={() => { setDialog(null); }} />



      <Dialog
        open={dialog === "delete"}
        onClose={() => { if (!removeModule.isPending) setDialog(null); }}
        title={`删除「${module.title}」和它的全部文档？`}
        footer={
          <>
            <Button disabled={removeModule.isPending} onClick={() => { setDialog(null); }}>取消</Button>
            <Button variant="danger" loading={removeModule.isPending} onClick={() => { removeModule.mutate(); }}>确认删除</Button>
          </>
        }
      >
        <p>删除后文档和版本都会消失，无法找回。还有局在用这个模组时不能删除。</p>
        {removeModule.error ? <Banner tone="danger">{moduleError(removeModule.error)}</Banner> : null}
      </Dialog>
    </>
  );
}

export function ModulePage() {
  const { moduleId = "" } = useParams();
  const query = useModule(moduleId);

  return (
    <QueryState q={query}>
      {(workspace) => <ModuleEditorContent key={workspace.module.id} workspace={workspace} />}
    </QueryState>
  );
}
