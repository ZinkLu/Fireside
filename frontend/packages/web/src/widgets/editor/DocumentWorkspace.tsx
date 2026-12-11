import { createDocument, deleteDocument, exportMarkdown, updateDocument } from "../../entities/documents/api";
import { updateWorld } from "../../entities/worlds/api";
import { bindDocument } from "../../entities/modules/api";
import { listModuleResources } from "../../entities/resources/api";
import type { DocumentDirectoryEntry, EditorDocType, Entity, LibraryEntry, Module, RuleDocumentSchema, RuleSystem, TreeNode } from "@fireside/api-client";
import type { DocumentMention } from "@fireside/editor";
import { Banner, Button, Dialog, type MenuItem } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { useMediaImages } from "../../entities/media/queries";
import { useDocumentDirectory, useEntity } from "../../entities/documents/queries";
import { applyTreeMove, folderPathOf, inferNewDocType, normKey, reconcileTree, uniqueEntityName } from "../../entities/documents/editorTypes";
import { useClient } from "../../shared/api/client";
import { faceImageUrl } from "../../shared/api/mediaImage";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { useWorldStream } from "../../shared/api/realtime";
import { forgetDocumentDrafts, useDocumentDraftIds, documentDraftKey } from "../../shared/drafts";
import { readLastDocument, rememberDocument } from "./workspacePosition";
import { firstReadableDocument, resolveRuleDefaultDocumentId, resolveRuleInitialDocument, ruleVersionPositionKey } from "./workspaceCover";
import { WorkspaceCover } from "./WorkspaceCover";
import { QueryState } from "../../shared/ui/QueryState";
import { errorText } from "../../shared/i18n/errors";
import { APP_MODULES } from "../../shared/modules";
import type { AuthoringEditorContext } from "../../features/authoring/context";
import { MediaPanel } from "./MediaPanel";
import { MarkdownImportDialog } from "./MarkdownImportDialog";
import { EntityDocEditor } from "./EntityDocEditor";
import { WorldResources } from "../../entities/resources/WorldResources";
import { WorkspaceShell } from "./WorkspaceShell";

type Props = {
  containerId: string;
  title: string;
  description?: string;
  schema: RuleDocumentSchema;
  storedTree: TreeNode[];
  menu: MenuItem[];
  primaryAction?: ReactNode;
  footer?: ReactNode;
  notice?: ReactNode;
  defaultReadOnly?: boolean;
} & (
  | { scope: "world"; rule?: never; module?: never }
  | { scope: "rule"; rule?: Pick<RuleSystem, "system" | "world_id" | "active_snapshot_id">; module?: never }
  | { scope: "module"; rule?: never; module: Pick<Module, "id" | "sources" | "front_page_id"> }
);

const catalogs = { world: APP_MODULES.worlds, module: APP_MODULES.modules, rule: APP_MODULES.rules };

/** Entity creation payload; parent_id is sent only when placing into a folder. */
interface EntityCreateBody {
  name: string;
  doc_type: EditorDocType;
  parent_id?: string | null;
}

const emptyDirectory: DocumentDirectoryEntry[] = [];
const resourceKey = (entry: {snapshot_id: string; document_id: string}) => entry.snapshot_id + "/" + entry.document_id;

export function DocumentWorkspace({
  containerId, title, description, scope, schema, storedTree, menu, primaryAction, footer, notice, defaultReadOnly = false, rule, module,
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
  const [searchOpen, setSearchOpen] = useState(false);
  const directory = useDocumentDirectory(containerId);
  const docs = directory.data ?? emptyDirectory;
  const byId = useMemo(() => new Map(docs.map(doc => [doc.id, doc])), [docs]);
  const dirtyIds = useDocumentDraftIds(containerId);
  // Document pickers show each entry's portrait as its face crop, so every avatar in this container is resolved once.
  const avatarIds = useMemo(() => docs.flatMap(doc => doc.avatar_ref ? [doc.avatar_ref] : []), [docs]);
  const avatars = useMediaImages(avatarIds);
  const tree = useMemo(() => reconcileTree(storedTree, docs, schema), [storedTree, docs, schema]);
  const nodesById = useMemo(() => new Map(tree.map(node => [node.id, node])), [tree]);
  const positionKey = scope === "rule" ? ruleVersionPositionKey(containerId, rule?.active_snapshot_id) : containerId;
  const coverRequested = params.has("cover") && !params.has("doc");
  const requested = params.get("doc");
  const lastReadId = readLastDocument(positionKey);
  const lastValidDoc = lastReadId ? byId.get(lastReadId) ?? null : null;
  const defaultDocumentId = scope === "rule" ? resolveRuleDefaultDocumentId(rule) : null;

  const ruleSelection = useMemo(
    () => (scope === "rule" ? resolveRuleInitialDocument({ requestedDocId: requested, lastReadDocId: lastReadId, defaultDocumentId, tree, docs }) : null),
    [scope, requested, lastReadId, defaultDocumentId, tree, docs],
  );

  const coverStartDoc = useMemo(() => {
    if (scope === "rule") {
      const target = resolveRuleInitialDocument({ requestedDocId: null, lastReadDocId: lastReadId, defaultDocumentId, tree, docs });

      return target ? byId.get(target.id) ?? null : null;
    }

    return firstReadableDocument(tree, docs);
  }, [scope, lastReadId, defaultDocumentId, tree, docs, byId]);

  const frontPage = module ? byId.get(module.front_page_id) : undefined;

  const activeDocument = coverRequested
    ? frontPage
    : scope === "rule"
      ? (ruleSelection ? byId.get(ruleSelection.id) : undefined)
      : requested ? byId.get(requested) : lastValidDoc ?? frontPage;

  const activeId = activeDocument?.id ?? null;
  const entity = useEntity(activeId);
  const current = entity.data;
  useEffect(() => {
    if (!activeId) return;
    rememberDocument(positionKey, activeId);

    if (requested !== activeId) setParams(previous => {
      const next = new URLSearchParams(previous);
      next.delete("cover");
      next.set("doc", activeId);

      return next;
    }, {replace: true});
  }, [positionKey, activeId, requested, setParams]);

  const assistantContext: AuthoringEditorContext = {
    scope,
    worldId: containerId,
    moduleId,
    workspaceTitle: title,
    document: activeDocument ? { id: activeDocument.id, name: activeDocument.name || "未命名" } : null,
  };

  const open = (id: string) => {
    setParams(previous => {
      const next = new URLSearchParams(previous);
      next.delete("import");
      next.delete("cover");
      next.set("doc", id);

      return next;
    }, {replace: true});
  };

  const openCover = () => {
    setParams(previous => {
      const next = new URLSearchParams(previous);
      next.delete("doc");
      next.delete("import");
      next.set("cover", "1");

      return next;
    }, {replace: true});
  };

  const invalidate = [qk.world(containerId), qk.entityDirectory(containerId), qk.allModuleDetails(), qk.allRuleDetails()];
  const edit = useAction((run: () => Promise<void>) => run(), {invalidate, onError: () => true});

  const catalog = useQuery({
    queryKey: qk.moduleDirectory(moduleId, sources?.map(s => s.snapshot_id)),
    enabled: Boolean(moduleId && sources?.length && (activeId !== null || dialog === "resources")),
    queryFn: () => listModuleResources(client, String(moduleId)),
  });

  const references = useMemo(() => new Map(docs.flatMap(doc => doc.source ? [[resourceKey(doc.source), doc] as const] : [])), [docs]);
  const external = useMemo(() => new Map((catalog.data ?? []).filter(row => !references.has(resourceKey(row))).map(row => [resourceKey(row), row])), [catalog.data, references]);

  const { mentions, targets } = useMemo(() => {
    const nameCounts = new Map<string, number>();

    for (const doc of docs) {
      const key = normKey(doc.name);
      nameCounts.set(key, (nameCounts.get(key) ?? 0) + 1);
    }

    const targets = new Map<string, string>();

    const mentions: DocumentMention[] = docs.map(doc => {
      const duplicated = (nameCounts.get(normKey(doc.name)) ?? 0) > 1;
      const folder = duplicated ? folderPathOf(nodesById, doc.id) : "";
      const target = folder ? `${folder.split(" / ").join("/")}/${doc.name}` : doc.name;
      targets.set(doc.id, target);
      const mention: DocumentMention = { id: doc.id, label: doc.name, aliases: doc.aliases, docType: doc.doc_type, local: true, target };

      if (folder) mention.detail = folder;

      const avatar = doc.avatar_ref ? avatars.get(doc.avatar_ref) : undefined;

      if (avatar) mention.avatarUrl = faceImageUrl(avatar);

      return mention;
    });

    for (const [id, row] of external) {
      mentions.push({ id, label: row.name, aliases: row.aliases, docType: row.doc_type, local: false,
        detail: sources?.find(source => source.snapshot_id === row.snapshot_id)?.name });
    }

    return { mentions, targets };
  }, [docs, nodesById, external, sources, avatars]);

  const bind = useAction((row: LibraryEntry) => bindDocument(client, String(moduleId), { name: "",snapshot_id: row.snapshot_id, document_id: row.document_id}), {invalidate});

  const resolve = async (id: string) => {
    const row = external.get(id);

    return row ? bind.mutateAsync(row).catch(() => undefined) : byId.get(id);
  };

  const saveTree = (file_tree: TreeNode[]) => updateWorld(client, containerId, {file_tree});

  const create = async (parent_id: string | null) => {
    let created: Entity | undefined;
    await edit.mutateAsync(async () => {
      const doc_type = inferNewDocType(tree, byId, parent_id, schema);
      const siblingIds = new Set(tree.filter(node => node.kind === "file" && (node.parent_id ?? null) === parent_id).map(node => node.id));
      const siblings = docs.filter(doc => siblingIds.has(doc.id));
      const body: EntityCreateBody = { name: uniqueEntityName("Untitled", siblings), doc_type };

      if (parent_id) body.parent_id = parent_id;
      created = await createDocument(client, containerId, { ...body, aliases: [], summary: "" });
      await saveTree([...tree, {id: created.id, name: "", kind: "file", parent_id}]);
      open(created.id);
    }).catch(() => undefined);

    return created?.id ?? null;
  };

  const remove = (id: string, descendants: readonly string[]) => {
    const removed = new Set([id, ...descendants]);
    edit.mutate(async () => {
      for (const doc of docs.filter(doc => removed.has(doc.id))) {
        await deleteDocument(client, doc.id);
        forgetDocumentDrafts(documentDraftKey(containerId, doc.id));
      }

      await saveTree(tree.filter(node => !removed.has(node.id)));
    });
  };

  const exportZip = () => { edit.mutate(async () => {
    const url = URL.createObjectURL(await exportMarkdown(client, containerId));
    const a = document.createElement("a");
    a.href = url; a.download = `${title}.zip`; a.click(); window.setTimeout(() => { URL.revokeObjectURL(url); }, 1000);
  }); };

  return <>
    <WorkspaceShell containerId={containerId} title={title} backTo={backTo} backLabel={`返回${label}`} menuLabel={`${label}操作`}
      menuItems={[{ key: "cover", label: module ? "模组扉页" : "工作区扉页", onSelect: openCover }, ...menu, ...(sources?.length ? [{key: "resources", label: "引用世界资料…", onSelect: () => { setDialog("resources"); }}] : []), {key:"import",label:"导入 Markdown…",onSelect:() => { setDialog("import"); }},
        {key:"export",label:"导出为 Markdown",onSelect:exportZip},
        {key:"media",label:"素材库…",onSelect:() => { setDialog("media"); }}]}
      primaryAction={primaryAction} footer={footer} treeLabel={`${label}文件`} schema={schema} tree={tree} docs={docs}
      protectedDocId={module?.front_page_id} dirtyIds={dirtyIds} openDocId={activeId} onOpenDoc={open} deleting={edit.isPending || !directory.data} onDeleteNode={remove} onCreateFile={create}
      assistantContext={assistantContext}
      searchOpen={searchOpen}
      onSearchOpenChange={setSearchOpen}
      onMoveNode={(id, to) => { edit.mutate(async () => { await saveTree(applyTreeMove(tree, id, to)); }); }}
      onCreateFolder={parent_id => {
        const id = crypto.randomUUID();
        edit.mutate(async () => { await saveTree([...tree, {id, parent_id, kind:"folder", name:"Folder"}]); });

        return id;
      }}
      onRenameNode={(id, name) => { edit.mutate(async () => {
        if (byId.has(id)) {
          const entity = await updateDocument(client, id, {name, clear_avatar: false, clear_meta: false});
          qc.setQueryData(qk.entity(id), entity);
        } else await saveTree(tree.map(node => node.id === id ? {...node, name} : node));
      }); }}>
      {notice}
      {Boolean(edit.error) && <Banner tone="danger">{errorText(edit.error)}</Banner>}
      {directory.data && directory.isError && <Banner tone="danger">{errorText(directory.error)} <Button onClick={() => { void directory.refetch(); }}>重新加载文件树</Button></Banner>}
      {current && entity.isError && <Banner tone="danger">{errorText(entity.error)} <Button onClick={() => { void entity.refetch(); }}>重新加载文档</Button></Banner>}
      {current ? <EntityDocEditor key={current.id} entity={current} deleting={edit.isPending} schema={schema} defaultReadOnly={defaultReadOnly}
          mentions={mentions} resolveMention={moduleId ? async id => {
            const doc = await resolve(id);

            return doc ? { id: doc.id, label: doc.name, target: targets.get(doc.id) ?? doc.name } : null;
          } : undefined}
          scope={scope} moduleId={moduleId} frontPageTitle={current.id === module?.front_page_id ? title : undefined} onOpenDoc={id => { if (external.has(id)) void resolve(id).then(doc => { if (doc) open(doc.id); }); else open(id); }}
          onDelete={() => { remove(current.id, []); }} />
        : !directory.data ? <QueryState q={directory} loading="正在加载文件树…">{() => null}</QueryState>
        : activeId ? <QueryState q={entity} loading="正在打开文档…">{() => null}</QueryState>
        : <WorkspaceCover
            scope={scope}
            title={title}
            description={description}
            docs={docs}
            tree={tree}
            schema={schema}
            startDoc={coverStartDoc}
            lastDoc={lastValidDoc}
            onOpenDoc={open}
            onOpenSearch={() => { setSearchOpen(true); }}
            onCreateFile={() => { void create(null); }}
          />}
    </WorkspaceShell>
    {dialog === "import" && <MarkdownImportDialog worldId={containerId} onClose={() => { setDialog(null); }} />}
    {dialog === "resources" && sources && <Dialog open title="引用世界资料" onClose={() => { setDialog(null); }}>
      <WorldResources scope={{kind: "module", id: String(moduleId)}} sources={sources} busy={bind.isPending} onReference={row => {
        const current = references.get(resourceKey(row));

        if (current) { setDialog(null); open(current.id); }
        else bind.mutate(row, {onSuccess: doc => { setDialog(null); open(doc.id); }});
      }} />
    </Dialog>}
    {dialog === "media" && <Dialog open title="素材库" onClose={() => { setDialog(null); }}><MediaPanel worldId={containerId} /></Dialog>}
  </>;
}
