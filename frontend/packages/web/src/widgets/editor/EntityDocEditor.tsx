import { EntityDocumentHeader } from "./EntityDocumentHeader";
import { useEntityBodyImages } from "./useEntityBodyImages";
import { parseAttributeValue } from "@fireside/domain/json";
import workspaceEditorStyles from "./workspace-editor.module.css";
import { createDocument, formatAttrValue, seatOptionOf, type SeatOption } from "@/entities/documents";
import { restoreDocument } from "@/entities/modules";
import { documentLabel } from "@/shared/i18n/documentLabels";
import type { ApiError, Entity, RuleDocumentSchema, DocProperty } from "@fireside/api-client";
import { type JsonValue } from "@fireside/domain";
import { DocumentEditor, type DocumentMention, type ResolvedDocumentMention } from "@fireside/editor";
import { Banner, Button, Dialog } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useRef, useState } from "react";
import { useAuthoring } from "@/features/authoring";
import { useClient } from "@/shared/api/client";
import type { DraftProblem } from "@fireside/editor/drafts";
import { errorText } from "@/shared/i18n/errors";
import { useEntryCollaboration } from "./useEntryCollaboration";
import { qk } from "@/shared/api/qk";
import { useAction } from "@/entities/mutations";
import { ResourceDocument } from "@/features/resources";
import { AvatarPickerDialog } from "./AvatarPickerDialog";
import { ModuleFrontPagePreview } from "@/features/modules";
import { DocumentPropertyPicker } from "./DocumentPropertyPicker";
import { useDocumentEditor } from "./useDocumentEditor";
import { SchemaProperties } from "./SchemaProperties";

interface Props {
  entity: Entity;
  schema: RuleDocumentSchema;
  mentions: readonly DocumentMention[];
  moduleId?: string;
  frontPageTitle?: string;
  resolveMention?: (id: string) => Promise<ResolvedDocumentMention | null>;
  scope: "module" | "world" | "rule";
  /** Open reference/SRD documents in reading mode by default (format toolbar hidden, selection tools kept). */
  defaultReadOnly?: boolean;
  onOpenDoc: (id: string) => void;
  deleting: boolean;
  onDelete: () => void;
}

/** A resolved mention may be a bare label string or a rich mention record. */
function isMentionLabel(resolved: ResolvedDocumentMention | null): resolved is string {
  return typeof resolved === "string";
}

/** Why the body stopped saving. Edits not saved yet always stay on this device. */
function bodyFailureText(error: ApiError): string {
  switch (error.code) {
    case "E_NOT_FOUND": return "这份文档已被删除，正文无法再保存。尚未保存的修改仍留在此设备上。";
    case "E_VISIBILITY_DENIED": return "你没有编辑这份文档的权限，正文已改为只读。尚未保存的修改仍留在此设备上。";
    case "E_AUTH_REQUIRED": return "需要先验证身份，正文已改为只读。尚未保存的修改仍留在此设备上，重新打开后会继续保存。";
    case "E_PAYLOAD_TOO_LARGE": return "这次修改太大，无法保存，正文已改为只读。尚未保存的修改仍留在此设备上。";
    default: return "无法保存这次修改，正文已改为只读。尚未保存的修改仍留在此设备上。";
  }
}

const DRAFT_PROBLEM_TEXT: Readonly<Record<DraftProblem, string>> = {
  corrupt: "此设备上的一份正文草稿已损坏，无法读取，已单独保留，不会并入正文。",
  stale: "正文已被替换，此设备上尚未保存的修改无法并入新正文，已单独保留。",
};

export function EntityDocEditor({entity, schema, mentions, moduleId, frontPageTitle, resolveMention, scope, defaultReadOnly = false, onOpenDoc, deleting, onDelete}: Props) {
  const editor = useDocumentEditor(entity);
  const fields = editor.draft;
  const sync = useEntryCollaboration(entity.container_id, entity.id);
  // A stable binding: the editor rebuilds its extensions whenever this object changes.
  const collaboration = useMemo(() => ({ doc: sync.doc, undoManager: sync.undoManager }), [sync.doc, sync.undoManager]);
  const { imageTools, onEditorMount, insertImageOpen, setInsertImageOpen, pickBodyAsset } = useEntityBodyImages(entity);
  const client = useClient();
  const ask = useAuthoring();
  const qc = useQueryClient();
  const [readingMode, setReadingMode] = useState(() => defaultReadOnly || Boolean(entity.source && !entity.source.overridden));
  const [propsOpen, setPropsOpen] = useState(false);
  const propsPanelId = useId();
  const propsTrigger = useRef<HTMLButtonElement>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [avatarOpen, setAvatarOpen] = useState(false);
  const [sourceOpen, setSourceOpen] = useState(false);
  const [pickProperty, setPickProperty] = useState<string | null>(null);
  const isRule = scope === "rule";
  const isCharacter = fields.doc_type === "character";
  const seat = seatOptionOf(fields.meta);
  const changeSeat = (next: SeatOption) => { editor.change({ meta: next === "none" ? null : { seat: next } }); };
  const source = entity.source;

  const restore = useAction(() => restoreDocument(client, String(moduleId), entity.id), {
    invalidate: [qk.entityDirectory(entity.container_id), qk.allModuleDetails()],
    onSuccess: doc => { qc.setQueryData(qk.entity(doc.id), doc); setSourceOpen(false); },
  });

  const props: DocProperty[] = Object.entries(fields.attributes).map(([key, value]) => ({key, value: formatAttrValue(value)}));
  const type = schema.doc_types.find(t => t.key === fields.doc_type);
  const disabled = deleting;

  const saveProperties = (rows: DocProperty[], rename?: {from: string; to: string}) => {
    const attributes = Object.fromEntries(rows.map(({key, value}) => {
      const previous = fields.attributes[rename?.to === key ? rename.from : key];
      const property = type?.properties.find(p => p.key === key || p.aliases.includes(key));

      return [key, previous !== undefined && formatAttrValue(previous) === value ? previous : parseAttributeValue(value, property?.kind)];
    }));

    editor.change({attributes});
  };

  return <article className={workspaceEditorStyles["ed-doc"]} onKeyDown={event => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();

      if (editor.dirty && !editor.busy && !editor.changedExternally && fields.name.trim()) editor.save.mutate();
    }
  }}>
    <EntityDocumentHeader entity={entity} editor={editor} sync={sync} schema={schema} scope={scope} frontPageTitle={frontPageTitle}
      moduleId={moduleId} readingMode={readingMode} deleting={deleting} onDelete={onDelete}
      triggerRef={propsTrigger} properties={{ open: propsOpen, id: propsPanelId, toggle: () => { setPropsOpen(open => !open); } }}
      onToggleReading={() => { setReadingMode(previous => !previous); }} onPreview={() => { setPreviewOpen(true); }}
      onOpenAvatar={() => { setAvatarOpen(true); }} onOpenSource={() => { setSourceOpen(true); }} />

    {propsOpen ? (
      <section id={propsPanelId} aria-label="文档属性" className={workspaceEditorStyles["ed-props-panel"]}>
        <div className={workspaceEditorStyles["ed-props-panel-head"]}>
          <span className={workspaceEditorStyles["ed-props-panel-title"]}>文档属性</span>
          <Button variant="ghost" size="sm" onClick={() => {
            setPropsOpen(false);
            propsTrigger.current?.focus();
          }}>收起</Button>
        </div>
        <SchemaProperties docType={fields.doc_type} schema={schema} disabled={disabled} scope={isRule ? "world" : scope} seat={seat} onSeatChange={changeSeat}
          onPickDocument={moduleId && resolveMention ? setPickProperty : undefined}
          properties={props} onPropertiesChange={saveProperties} seatPending={entity.doc_type !== "character"}
          onTypeChange={doc_type => { editor.change({doc_type}); }} />
      </section>
    ) : null}

    {editor.changedExternally || Boolean(editor.save.error) || sync.failure || sync.draftProblem ? (
      <div className={workspaceEditorStyles["ed-notices"]}>
        {editor.changedExternally && <Banner tone="warning">文档属性已在别处更新。<Button onClick={editor.cancel}>载入最新属性</Button></Banner>}
        {Boolean(editor.save.error) && <Banner tone="danger">{errorText(editor.save.error)} <Button onClick={() => { editor.save.mutate(); }}>重试</Button></Banner>}
        {sync.failure && <Banner tone="danger">{bodyFailureText(sync.failure)}</Banner>}
        {sync.draftProblem && <Banner tone="warning">{DRAFT_PROBLEM_TEXT[sync.draftProblem]} <Button onClick={sync.dismissDraftProblem}>丢弃</Button></Banner>}
      </div>
    ) : null}

    <div>
      {sync.ready && <DocumentEditor key={`${entity.id}:${String(sync.generation)}`} className={workspaceEditorStyles["ed-body"]} label="正文" documentTitle={fields.name} readOnly={readingMode || Boolean(sync.failure)} onMount={onEditorMount}
        collaboration={collaboration} disabled={deleting}
        mentions={mentions.filter(m => m.id !== entity.id)} onMentionClick={onOpenDoc} resolveMention={resolveMention}
        imageTools={imageTools}
        selectionTools={{
          entryKinds: schema.doc_types.map(t => ({value: t.key, label: documentLabel(t.label)})),
          onCreateEntry: async (name, doc_type) => {
            const doc = await createDocument(client, entity.container_id, {name, doc_type, aliases: [], summary: ""});
            await qc.invalidateQueries({queryKey: qk.entityDirectory(entity.container_id)});

            return {id: doc.id, label: doc.name};
          },
          onAskSelection: selectedText => { ask({surface: "drawer", worldId: entity.container_id, moduleId, entityId: entity.id, selectedText,
            mode: "ask", prompt: "Discuss this passage using the current documents."}); },
        }} />}
    </div>

    {previewOpen && moduleId && <ModuleFrontPagePreview moduleId={moduleId} onClose={() => { setPreviewOpen(false); }} />}
    {avatarOpen ? (
      <AvatarPickerDialog
        worldId={entity.container_id}
        mode={frontPageTitle ? "cover" : "avatar"}
        character={isCharacter}
        current={fields.avatar_ref}
        documentName={fields.name}
        onSelect={avatar_ref => { editor.change({avatar_ref}); }}
        onClose={() => { setAvatarOpen(false); }}
      />
    ) : null}

    {insertImageOpen ? (
      <AvatarPickerDialog
        worldId={entity.container_id}
        current={null}
        documentName={fields.name}
        mode="body"
        onPickAsset={pickBodyAsset}
        onClose={() => { setInsertImageOpen(false); }}
      />
    ) : null}

    {sourceOpen && source && moduleId ? (
      <Dialog open title="固定版本的世界原文" onClose={() => { setSourceOpen(false); }}
        footer={source.overridden && <Button disabled={editor.dirty || editor.busy || sync.dirty} loading={restore.isPending} onClick={() => { restore.mutate(); }}>恢复世界版本</Button>}>
        <ResourceDocument scope={{kind: "module", id: moduleId}} entry={source} />
      </Dialog>
    ) : null}

    {pickProperty && resolveMention ? (
      <DocumentPropertyPicker property={pickProperty} mentions={mentions} resolve={async id => {
        const resolved = await resolveMention(id);

        return isMentionLabel(resolved) ? resolved : resolved?.label ?? null;
      }}
        onClose={() => { setPickProperty(null); }} onChoose={name => {
          const previous = editor.draft.attributes[pickProperty];
          const values: JsonValue[] = Array.isArray(previous) ? previous : previous ? [previous] : [];
          const link = `[[${name}]]`;

          if (!values.includes(link)) editor.change({attributes: {...editor.draft.attributes, [pickProperty]: [...values, link]}});
          setPickProperty(null);
        }} />
    ) : null}
  </article>;
}
