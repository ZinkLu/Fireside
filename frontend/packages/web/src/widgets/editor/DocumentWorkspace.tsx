import type { Entity, LibraryEntry, Module, RuleDocumentSchema, TreeNode } from "@fireside/api-client";
import { Banner, Button, Dialog, type DocumentMention, type MenuItem } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { useEntities } from "../../entities/world";
import { applyTreeMove, docSummaries, folderPathOf, inferNewDocType, normKey, reconcileTree, seatOptionOf, uniqueEntityName, type SeatOption } from "../../entities/wiki/editorTypes";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { useWorldStream } from "../../shared/api/realtime";
import { useWikiDraftIds, wikiDraftKey, wikiUpdates, writeWikiDraft } from "../../shared/drafts";
import { errorText } from "../../shared/i18n/errors";
import { APP_MODULES } from "../../shared/modules";
import type { AuthoringEditorContext } from "../../features/authoring/context";
import { MediaPanel } from "./MediaPanel";
import { MarkdownImportDialog } from "./MarkdownImportDialog";
import { EntityDocEditor } from "./EntityDocEditor";
import { WorldResources } from "../../shared/world/WorldResources";
import { WorkspaceShell } from "./WorkspaceShell";

type Props = {
  containerId: string;
  title: string;
  schema: RuleDocumentSchema;
  storedTree: TreeNode[];
  menu: MenuItem[];
  primaryAction?: ReactNode;
  footer?: ReactNode;
  notice?: ReactNode;
} & (
  | { scope: "world" | "rule"; module?: never; onSeat?: never }
  | { scope: "module"; module: Pick<Module, "id" | "sources" | "cast">; onSeat: (id: string, seat: SeatOption) => void }
);
const catalogs = { world: APP_MODULES.worlds, module: APP_MODULES.modules, rule: APP_MODULES.rules };

export function DocumentWorkspace({
  containerId, title, scope, schema, storedTree, menu, primaryAction, footer, notice, module, onSeat,
}: Props) {
  const { label, to: backTo } = catalogs[scope];
  const moduleId = module?.id;
  const sources = module?.sources;
  useEffect(() => {
    document.title = `${title} · ${label} · Fireside`;
    return () => { document.title = "Fireside"; };
  }, [title, label]);
  useWorldStream(containerId);
  const client = useClient();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [dialog, setDialog] = useState<"import" | "media" | "resources" | null>(params.has("import") ? "import" : null);
  const documents = useEntities(containerId);
  const docs = useMemo(() => docSummaries(documents.data ?? []), [documents.data]);
  const byId = new Map(docs.map(doc => [doc.id, doc]));
  const dirtyIds = useWikiDraftIds(containerId);
  const tree = reconcileTree(storedTree, docs, schema);
  const requested = params.get("doc") ?? "";
  const coreId = scope === "rule" ? documents.data?.find(doc => doc.attributes.core === true)?.id : undefined;
  const activeId = byId.has(requested) ? requested : coreId ?? tree.find(node => node.kind === "file")?.id ?? null;
  const current = documents.data?.find(doc => doc.id === activeId);
  const assistantContext: AuthoringEditorContext = {
    scope,
    worldId: containerId,
    moduleId,
    workspaceTitle: title,
    document: current ? { id: current.id, name: current.name || "未命名" } : null,
  };
  const open = (id: string) => { setParams(previous => { const next = new URLSearchParams(previous); next.delete("import"); next.set("doc", id); return next; }, {replace: true}); };
  const invalidate = [qk.world(containerId), ["entities", containerId], ["module"], ["rule"]];
  const edit = useAction((run: () => Promise<void>) => run(), {invalidate, onError: () => true});
  const resourcePath = `/modules/${String(moduleId)}/resources`;
  const catalog = useQuery({
    queryKey: ["module-resource-directory", moduleId, sources?.map(s => s.snapshot_id)],
    enabled: Boolean(moduleId && sources?.length),
    queryFn: () => client.GET<LibraryEntry[]>(resourcePath),
  });
  const resourceKey = (entry: {snapshot_id: string; document_id: string}) => entry.snapshot_id + "/" + entry.document_id;
  const references = new Map((documents.data ?? []).flatMap(doc => doc.source ? [[resourceKey(doc.source), doc] as const] : []));
  const external = new Map((catalog.data ?? []).filter(row => !references.has(resourceKey(row))).map(row => [resourceKey(row), row]));
  const nameCounts = new Map<string, number>();
  for (const doc of documents.data ?? []) {
    const key = normKey(doc.name);
    nameCounts.set(key, (nameCounts.get(key) ?? 0) + 1);
  }
  const canonicalTargetFor = (doc: Entity) => {
    const duplicated = (nameCounts.get(normKey(doc.name)) ?? 0) > 1;
    if (!duplicated) return doc.name;
    const folder = folderPathOf(tree, doc.id).split(" / ").filter(Boolean).join("/");
    return folder ? `${folder}/${doc.name}` : doc.name;
  };
  const mentions: DocumentMention[] = [
    ...(documents.data ?? []).map(doc => {
      const folder = folderPathOf(tree, doc.id);
      const duplicated = (nameCounts.get(normKey(doc.name)) ?? 0) > 1;
      return {
        id: doc.id,
        label: doc.name,
        aliases: doc.aliases,
        docType: doc.doc_type,
        local: true,
        target: canonicalTargetFor(doc),
        ...(duplicated && folder ? { detail: folder } : {}),
      };
    }),
    ...Array.from(external, ([id, row]) => ({id, label: row.name, aliases: row.aliases, docType: row.doc_type,
      local: false,
      detail: sources?.find(source => source.snapshot_id === row.snapshot_id)?.name})),
  ];
  const bind = useAction((row: LibraryEntry) => client.POST<Entity>(`/modules/${String(moduleId)}/references`, {
    body: {snapshot_id: row.snapshot_id, document_id: row.document_id},
  }), {invalidate});
  const resolve = async (id: string): Promise<Entity | undefined> => {
    const row = external.get(id);
    return row ? bind.mutateAsync(row).catch(() => undefined) : documents.data?.find(doc => doc.id === id);
  };
  const saveTree = (file_tree: TreeNode[]) => client.PATCH(`/worlds/${containerId}`, {body: {file_tree}});
  const create = async (parent_id: string | null) => {
    let created: Entity | undefined;
    await edit.mutateAsync(async () => {
      const doc_type = inferNewDocType(tree, byId, parent_id, schema);
      const siblingIds = new Set(tree.filter(node => node.kind === "file" && (node.parent_id ?? null) === parent_id).map(node => node.id));
      const siblings = (documents.data ?? []).filter(doc => siblingIds.has(doc.id));
      created = await client.POST<Entity>(`/worlds/${containerId}/entities`, {body: {
        name: uniqueEntityName("Untitled", siblings), doc_type, ...(parent_id ? { parent_id } : {}),
      }});
      await saveTree([...tree, {id: created.id, name: "", kind: "file", parent_id}]);
      open(created.id);
    }).catch(() => undefined);
    return created?.id ?? null;
  };
  const remove = (id: string, descendants: readonly string[]) => {
    const removed = new Set([id, ...descendants]);
    edit.mutate(async () => {
      for (const doc of docs.filter(doc => removed.has(doc.id))) {
        await client.DELETE(`/entities/${doc.id}`);
        const key = wikiDraftKey(containerId, doc.id);
        wikiUpdates.write(key, null); writeWikiDraft(key, null);
      }
      await saveTree(tree.filter(node => !removed.has(node.id)));
    });
  };
  const exportZip = () => { edit.mutate(async () => {
    const url = URL.createObjectURL(await client.blob(`/worlds/${containerId}/entries/markdown.zip`));
    const a = document.createElement("a");
    a.href = url; a.download = `${title}.zip`; a.click(); window.setTimeout(() => { URL.revokeObjectURL(url); }, 1000);
  }); };
  return <>
    <WorkspaceShell title={title} backTo={backTo} backLabel={`返回${label}`} menuLabel={`${label}操作`}
      menuItems={[...menu, ...(sources?.length ? [{key: "resources", label: "引用世界资料…", onSelect: () => { setDialog("resources"); }}] : []), {key:"import",label:"导入 Markdown…",onSelect:() => { setDialog("import"); }},
        {key:"export",label:"导出为 Markdown",onSelect:exportZip},
        {key:"media",label:"素材库…",onSelect:() => { setDialog("media"); }}]}
      primaryAction={primaryAction} footer={footer} treeLabel={`${label}文件`} schema={schema} tree={tree} docs={docs}
      dirtyIds={dirtyIds} openDocId={activeId} onOpenDoc={open} deleting={edit.isPending} onDeleteNode={remove} onCreateFile={create}
      assistantContext={assistantContext}
      onMoveNode={(id, to) => { edit.mutate(async () => { await saveTree(applyTreeMove(tree, id, to)); }); }}
      onCreateFolder={parent_id => {
        const id = crypto.randomUUID();
        edit.mutate(async () => { await saveTree([...tree, {id, parent_id, kind:"folder", name:"Folder"}]); });
        return id;
      }}
      onRenameNode={(id, name) => { edit.mutate(async () => {
        if (byId.has(id)) {
          const entity = await client.PATCH<Entity>(`/entities/${id}`, {body: {name}});
          qc.setQueryData(qk.entity(id), entity);
        } else await saveTree(tree.map(node => node.id === id ? {...node, name} : node));
      }); }}>
      {notice}
      {Boolean(edit.error) && <Banner tone="danger">{errorText(edit.error)}</Banner>}
      {Boolean(documents.error) && <Banner tone="danger">{errorText(documents.error)}</Banner>}
      {current ? <EntityDocEditor key={current.id} entity={current} deleting={edit.isPending} schema={schema}
        mentions={mentions} resolveMention={moduleId ? async id => {
          const doc = await resolve(id);
          return doc ? { id: doc.id, label: doc.name, target: canonicalTargetFor(doc) } : null;
        } : undefined}
        scope={scope} moduleId={moduleId} onOpenDoc={id => { if (external.has(id)) void resolve(id).then(doc => { if (doc) open(doc.id); }); else open(id); }} seat={module && seatOptionOf(module.cast, current.id)}
        onSeatChange={onSeat ? choice => { onSeat(current.id, choice); } : undefined} onDelete={() => { remove(current.id, []); }} />
        : <div className="ed-empty"><div className="ed-empty-inner"><h2>还没有文档</h2><Button onClick={() => { void create(null); }}>新建文档</Button></div></div>}
    </WorkspaceShell>
    {dialog === "import" && <MarkdownImportDialog worldId={containerId} onClose={() => { setDialog(null); }} />}
    {dialog === "resources" && sources && <Dialog open title="引用世界资料" onClose={() => { setDialog(null); }}>
      <WorldResources base={resourcePath} sources={sources} busy={bind.isPending} onReference={row => {
        const current = references.get(resourceKey(row));
        if (current) { setDialog(null); open(current.id); }
        else bind.mutate(row, {onSuccess: doc => { setDialog(null); open(doc.id); }});
      }} />
    </Dialog>}
    {dialog === "media" && <Dialog open title="素材库" onClose={() => { setDialog(null); }}><MediaPanel worldId={containerId} /></Dialog>}
  </>;
}
