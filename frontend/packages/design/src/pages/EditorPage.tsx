import { MOCK_MODULES, type MockModuleFile, type MockDocProperty, type MockDocType } from "@fireside/mock";
import { MODULE_THEME_PRESETS } from "@fireside/theme";
import {
  Button, Dialog, DocumentEditor, Field, FileTree, Icon, Menu, PropertyList, PropertyRow, QuickOpen, Select, Tag, TextArea, TextInput, ThemeScope,
  type FileTreeDrop, type FileTreeNode, type MenuItem, type QuickOpenItem,
} from "@fireside/ui";
import { useEffect, useMemo, useRef, useState } from "react";
import "./editor.css";

export interface EditorPageProps {
  moduleId: string;
  /** Show the selected module accent used at the table. */
  themeId: string;
  onSelectThemePreset: (presetId: string) => void;
  onLaunchTable: () => void;
  onExit: () => void;
  /** The site toolbar toggles the authoring assistant. */
  assistantOpen: boolean;
  onCloseAssistant: () => void;
}

interface DocFile {
  id: string;
  kind: "folder" | "file";
  name: string;
  parentId: string | null;
  type: MockDocType;
  properties: readonly MockDocProperty[];
  seat: "none" | "player" | "npc";
  body: string;
  updatedLabel: string;
}

interface ChatLine {
  id: number;
  mine: boolean;
  text: string;
  insertable?: boolean;
}

const SUGGESTIONS: Partial<Record<MockDocType, readonly { id: string; label: string }[]>> = {
  character: [{ id: "dialogue", label: "给他加两句台词" }, { id: "knowledge", label: "他知道什么、不知道什么" }],
  weapon: [{ id: "properties", label: "补齐武器属性" }, { id: "equipment", label: "谁带着这件武器" }],
};
const DOCUMENT_SUGGESTIONS = [
  { id: "continue", label: "接着往下写一段" },
  { id: "consistency", label: "和其他文档有没有矛盾" },
];

function replyFor(doc: DocFile, suggestion?: string): ChatLine {
  const id = Date.now() + 1;
  if (suggestion === "dialogue") {
    return { id, mine: false, insertable: true, text: "“我有件事想当面问你。”\n“你先说，那天你看见了什么？”" };
  }
  return { id, mine: false, text: `可以从「${doc.name}」最后一段接着写，或者告诉我想改哪一段。` };
}

function normalize(file: MockModuleFile): DocFile {
  return {
    id: file.id, kind: file.kind, name: file.name, parentId: file.parent_id, type: file.doc_type ?? "text",
    properties: Object.entries(file.attributes ?? {}).map(([key, value]) => ({key, value:String(value)})), seat: file.seat ?? "none", body: file.body_markdown ?? "", updatedLabel: file.updatedLabel ?? "刚刚",
  };
}

function pathIn(byId: ReadonlyMap<string, DocFile>, file: DocFile) {
  const names: string[] = [];
  for (let parent = file.parentId ? byId.get(file.parentId) : undefined; parent; parent = parent.parentId ? byId.get(parent.parentId) : undefined) names.unshift(parent.name);
  return names.join(" / ");
}

function newId(prefix: string) {
  return `${prefix}-${crypto.randomUUID().slice(0, 8)}`;
}

export function EditorPage({ moduleId, themeId, onSelectThemePreset, onLaunchTable, onExit, assistantOpen, onCloseAssistant }: EditorPageProps) {
  const mod = MOCK_MODULES.find((item) => item.id === moduleId) ?? MOCK_MODULES[0];
  const [title, setTitle] = useState(mod.title);
  const [files, setFiles] = useState<DocFile[]>(() => mod.fileTree.map(normalize));
  const firstId = mod.fileTree.find(file => file.seat)?.id ?? mod.fileTree.find(file => file.kind === "file")?.id ?? "";
  const [openId, setOpenId] = useState(firstId);
  const [selectedId, setSelectedId] = useState<string | null>(firstId);
  const types = useMemo(() => new Map(mod.docTypes.map(type => [type.value, type])), [mod.docTypes]);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set(["scenes", "people"]));
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [dialog, setDialog] = useState<"info" | "versions" | "delete-module" | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [editorVersion, setEditorVersion] = useState(0);
  const [chat, setChat] = useState<readonly ChatLine[]>([]);
  const [draft, setDraft] = useState("");
  const savingTimer = useRef<number | undefined>(undefined);

  const doc = files.find((file) => file.id === openId && file.kind === "file");
  const byId = useMemo(() => new Map(files.map((file) => [file.id, file])), [files]);
  const nodes = useMemo<FileTreeNode[]>(() => files.map((file) => ({
    id: file.id, name: file.name, kind: file.kind, parentId: file.parentId, icon: file.kind === "file" ? types.get(file.type)?.icon ?? "file" : undefined,
  })), [files, types]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || !(event.ctrlKey || event.metaKey) || event.altKey) return;
      const key = event.key.toLowerCase();
      if (key !== "k" && key !== "p") return;
      event.preventDefault();
      setPaletteOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); };
  }, []);

  const touch = () => {
    setSaving(true);
    window.clearTimeout(savingTimer.current);
    savingTimer.current = window.setTimeout(() => { setSaving(false); }, 700);
  };
  const patch = (id: string, change: Partial<DocFile>) => {
    setFiles((list) => list.map((file) => (file.id === id ? { ...file, ...change, updatedLabel: "刚刚" } : file)));
    touch();
  };
  const expand = (...ids: (string | null)[]) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      for (const id of ids) if (id) next.add(id);
      return next;
    });
  };
  const ancestorsOf = (id: string) => {
    const ids: string[] = [];
    for (let file = byId.get(id); file?.parentId; file = byId.get(file.parentId)) ids.push(file.parentId);
    return ids;
  };
  const openDoc = (id: string) => {
    setOpenId(id);
    setSelectedId(id);
    expand(...ancestorsOf(id));
  };

  const targetFolder = () => {
    const selected = selectedId ? byId.get(selectedId) : undefined;
    if (!selected) return null;
    return selected.kind === "folder" ? selected.id : selected.parentId;
  };
  const createFile = (parentId = targetFolder()) => {
    const id = newId("doc");
    const type = files.find((file) => file.parentId === parentId && file.kind === "file")?.type ?? "text";
    const template = types.get(type);
    const file: DocFile = {
      id, kind: "file", name: "未命名", parentId, type, properties: template?.properties ?? [], seat: "none", body: template?.body ?? "", updatedLabel: "刚刚",
    };
    setFiles((list) => [...list, file]);
    expand(parentId);
    setSelectedId(id);
    setOpenId(id);
    setRenamingId(id);
  };
  const createFolder = (parentId = targetFolder()) => {
    const id = newId("dir");
    setFiles((list) => [...list, { id, kind: "folder", name: "新文件夹", parentId, type: "text", properties: [], seat: "none", body: "", updatedLabel: "刚刚" }]);
    expand(parentId, id);
    setSelectedId(id);
    setRenamingId(id);
  };
  const move = (id: string, to: FileTreeDrop) => {
    setFiles((list) => {
      const file = list.find((item) => item.id === id);
      if (!file) return list;
      const rest = list.filter((item) => item.id !== id);
      const moved = { ...file, parentId: to.parentId };
      const at = to.beforeId ? rest.findIndex((item) => item.id === to.beforeId) : -1;
      if (at >= 0) rest.splice(at, 0, moved);
      else rest.push(moved);
      return rest;
    });
    expand(to.parentId);
    touch();
  };
  const descendantsOf = (id: string): string[] => files.filter((file) => file.parentId === id).flatMap((file) => [file.id, ...descendantsOf(file.id)]);
  const remove = (id: string) => {
    const gone = new Set([id, ...descendantsOf(id)]);
    const left = files.filter((file) => !gone.has(file.id));
    setFiles(left);
    if (gone.has(openId)) {
      const next = left.find((file) => file.kind === "file");
      if (next) openDoc(next.id);
    }
    if (selectedId && gone.has(selectedId)) setSelectedId(null);
    setDeletingId(null);
  };
  const askRemove = (id: string) => {
    if (descendantsOf(id).length) setDeletingId(id);
    else remove(id);
  };
  const actions = (node: FileTreeNode): MenuItem[] => [
    ...(node.kind === "folder" ? [
      { key: "file", label: "新建文档", onSelect: () => { createFile(node.id); } },
      { key: "folder", label: "新建文件夹", onSelect: () => { createFolder(node.id); } },
    ] : []),
    { key: "rename", label: "重命名", onSelect: () => { setRenamingId(node.id); } },
    { key: "delete", label: "删除", danger: true, onSelect: () => { askRemove(node.id); } },
  ];

  const results = useMemo<QuickOpenItem[]>(() => {
    const docs = files.filter((file) => file.kind === "file");
    const item = (file: DocFile, group: string, detail: string): QuickOpenItem => ({ id: file.id, label: file.name, icon: types.get(file.type)?.icon ?? "file", group, detail });
    const q = query.trim().toLowerCase();
    if (!q) return docs.map((file) => item(file, "文件", pathIn(byId, file)));
    const named = docs.filter((file) => file.name.toLowerCase().includes(q));
    const mentioned = docs.filter((file) => !named.includes(file)).flatMap((file) => {
      const text = [...file.properties.map((property) => `${property.key} ${property.value}`), file.body].join(" ");
      const plain = text.replace(/[#*>`]/g, "").replace(/\s+/g, " ");
      const at = plain.toLowerCase().indexOf(q);
      return at < 0 ? [] : [item(file, "正文", `${at > 14 ? "…" : ""}${plain.slice(Math.max(0, at - 14), at + q.length + 26)}…`)];
    });
    return [...named.map((file) => item(file, "文件", pathIn(byId, file))), ...mentioned];
  }, [files, byId, query, types]);

  const send = (text: string, suggestion?: string) => {
    const message = text.trim();
    if (!message || !doc) return;
    setChat((prev) => [...prev, { id: Date.now(), mine: true, text: message }]);
    setDraft("");
    const current = doc;
    window.setTimeout(() => { setChat((prev) => [...prev, replyFor(current, suggestion)]); }, 450);
  };
  const insertIntoDoc = (text: string) => {
    if (!doc) return;
    patch(doc.id, { body: `${doc.body.trimEnd()}\n\n${text}` });
    setEditorVersion((version) => version + 1);
  };

  const deleting = deletingId ? byId.get(deletingId) : undefined;
  const showAssistant = assistantOpen && Boolean(doc);

  return (
    <div className={showAssistant ? "ed-work has-assistant" : "ed-work"}>
      <aside className="ed-files" aria-label="模组文件">
        <div className="ed-files-head">
          <div className="ed-files-row">
            <Menu
              label="模组菜单"
              className="ed-module-menu"
              items={[
                { key: "info", label: "模组信息与主题色…", onSelect: () => { setDialog("info"); } },
                { key: "versions", label: "版本与开局…", onSelect: () => { setDialog("versions"); } },
                { key: "export", label: "导出模组包", onSelect: () => undefined },
                { key: "delete", label: "删除模组…", danger: true, onSelect: () => { setDialog("delete-module"); } },
              ]}
            >
              <span className="ed-module-title">{title}</span>
              <Icon name="chevron" size={14} />
            </Menu>
            <Button size="sm" onClick={onLaunchTable}><Icon name="play" size={14} />试玩</Button>
          </div>
          <div className="ed-files-row">
            <Button variant="ghost" size="sm" className="ed-search" onClick={() => { setPaletteOpen(true); }}>
              <Icon name="search" size={16} />
              <span>搜索</span>
              <kbd className="fs-kbd">Ctrl K</kbd>
            </Button>
            <Button variant="ghost" size="sm" icon aria-label="新建文档" title="新建文档" onClick={() => { createFile(); }}><Icon name="file-new" size={16} /></Button>
            <Button variant="ghost" size="sm" icon aria-label="新建文件夹" title="新建文件夹" onClick={() => { createFolder(); }}><Icon name="new-folder" size={16} /></Button>
          </div>
        </div>
        <div className="ed-files-scroll">
          <FileTree
            label="模组文件"
            nodes={nodes}
            selectedId={selectedId}
            expanded={expanded}
            onSelect={(id) => {
              setSelectedId(id);
              if (byId.get(id)?.kind === "file") setOpenId(id);
            }}
            onToggle={(id) => {
              setExpanded((prev) => {
                const next = new Set(prev);
                if (next.has(id)) next.delete(id);
                else next.add(id);
                return next;
              });
            }}
            onMove={move}
            renamingId={renamingId}
            onStartRename={setRenamingId}
            onRename={(id, name) => {
              setRenamingId(null);
              if (name) patch(id, { name });
            }}
            actions={actions}
          />
        </div>
      </aside>

      <main className="ed-main" aria-label="文档">
        {doc ? (
          <article className="ed-doc" key={doc.id}>
            <div className="ed-title-row">
              <TextInput className="ed-title" aria-label="标题" placeholder="未命名" value={doc.name} onChange={(name) => { patch(doc.id, { name }); }} />
              <span className="ed-saved" role="status">{saving ? "保存中…" : `已保存 · ${doc.updatedLabel}`}</span>
            </div>

            <PropertyList label="属性" className="ed-props">
              <PropertyRow name="类型">
                <Select<MockDocType>
                  aria-label="类型"
                  value={doc.type}
                  options={mod.docTypes.map(({ value, label }) => ({ value, label }))}
                  onChange={(type) => { patch(doc.id, { type, properties: doc.properties.length ? doc.properties : types.get(type)?.properties ?? [] }); }}
                />
              </PropertyRow>
              {doc.type === "character" ? (
                <PropertyRow name="入座">
                  <Select aria-label="入座" value={doc.seat} options={[{ value: "none", label: "不入座" }, { value: "player", label: "玩家" }, { value: "npc", label: "NPC" }]} onChange={(seat) => { patch(doc.id, { seat }); }} />
                </PropertyRow>
              ) : null}
              {doc.properties.map((property, index) => {
                const setProperty = (change: Partial<MockDocProperty>) => {
                  patch(doc.id, { properties: doc.properties.map((item, i) => (i === index ? { ...item, ...change } : item)) });
                };
                return (
                  <PropertyRow
                    key={index}
                    name={<TextInput aria-label="属性名" placeholder="属性名" value={property.key} onChange={(key) => { setProperty({ key }); }} />}
                    actions={<Button variant="ghost" size="sm" icon aria-label={`删除属性 ${property.key}`} onClick={() => { patch(doc.id, { properties: doc.properties.filter((_, i) => i !== index) }); }}><Icon name="close" size={14} /></Button>}
                  >
                    <TextInput aria-label={`${property.key || "属性"}的值`} placeholder="空" value={property.value} onChange={(value) => { setProperty({ value }); }} />
                  </PropertyRow>
                );
              })}
            </PropertyList>
            {doc.type !== "text" || doc.properties.length ? (
              <Button variant="ghost" size="sm" className="ed-prop-add" onClick={() => { patch(doc.id, { properties: [...doc.properties, { key: "", value: "" }] }); }}>
                <Icon name="plus" size={14} />添加属性
              </Button>
            ) : null}

            <DocumentEditor
              key={`${doc.id}:${String(editorVersion)}`}
              className="ed-body"
              label="正文"
              placeholder="从这里开始写…"
              value={doc.body}
              onChange={(body) => { patch(doc.id, { body }); }}
              mentions={files.filter((file) => file.kind === "file" && file.id !== doc.id).map((file) => ({ id: file.id, label: file.name }))}
              onMentionClick={openDoc}
            />
          </article>
        ) : (
          <div className="ed-empty">
            <Button onClick={() => { createFile(); }}><Icon name="file-new" size={16} />新建文档</Button>
          </div>
        )}
      </main>

      {showAssistant && doc ? (
        <aside className="ed-assistant" aria-label="创作助手">
          <div className="ed-assistant-head">
            <h2>创作助手</h2>
            <Button variant="ghost" size="sm" icon aria-label="收起创作助手" onClick={onCloseAssistant}><Icon name="close" size={16} /></Button>
          </div>
          <div className="ed-assistant-log" aria-live="polite">
            {chat.length === 0 ? (
              <div className="ed-suggestions">
                {(SUGGESTIONS[doc.type] ?? DOCUMENT_SUGGESTIONS).map(({ id, label }) => (
                  <Button key={id} size="sm" onClick={() => { send(label, id); }}>{label}</Button>
                ))}
              </div>
            ) : null}
            {chat.map((line) => (
              <div key={line.id} className={line.mine ? "ed-msg is-mine" : "ed-msg"}>
                <p>{line.text}</p>
                {line.insertable ? <Button size="sm" onClick={() => { insertIntoDoc(line.text); }}><Icon name="plus" size={14} />加到正文</Button> : null}
              </div>
            ))}
          </div>
          <form className="ed-composer" onSubmit={(event) => { event.preventDefault(); send(draft); }}>
            <Tag><Icon name={types.get(doc.type)?.icon ?? "file"} size={12} />{doc.name}</Tag>
            <div className="ed-composer-row">
              <TextArea
                autoGrow
                rows={1}
                aria-label="给创作助手的话"
                placeholder="问点什么"
                value={draft}
                onChange={setDraft}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    send(draft);
                  }
                }}
              />
              <Button type="submit" variant="primary" icon aria-label="发送" disabled={!draft.trim()}><Icon name="send" size={16} /></Button>
            </div>
          </form>
        </aside>
      ) : null}

      <QuickOpen
        open={paletteOpen}
        onClose={() => { setPaletteOpen(false); setQuery(""); }}
        label="搜索文件和正文"
        placeholder="搜索文件和正文"
        query={query}
        onQueryChange={setQuery}
        items={results}
        onPick={(id) => { openDoc(id); setPaletteOpen(false); setQuery(""); }}
      />

      <Dialog open={dialog === "info"} title="模组信息与主题色" onClose={() => { setDialog(null); }} footer={<Button variant="primary" onClick={() => { setDialog(null); }}>完成</Button>}>
        <div className="ed-dialog-grid">
          <Field label="标题"><TextInput value={title} onChange={setTitle} /></Field>
          <Field label="规则"><TextInput value={mod.ruleSystem} onChange={() => undefined} disabled /></Field>
          <Field label="主题色">
            <div className="ed-swatches">
              {MODULE_THEME_PRESETS.map((preset) => (
                <ThemeScope key={preset.id} theme={preset}>
                  <button type="button" className="ed-swatch" aria-pressed={themeId === preset.id} onClick={() => { onSelectThemePreset(preset.id); }}>
                    <i aria-hidden="true" />{preset.name}
                  </button>
                </ThemeScope>
              ))}
            </div>
          </Field>
        </div>
      </Dialog>

      <Dialog open={dialog === "versions"} title="版本与开局" onClose={() => { setDialog(null); }}
        footer={<><Button onClick={() => { setDialog(null); }}>保存为第 4 版</Button><Button variant="primary" onClick={() => { setDialog(null); onLaunchTable(); }}>用最新版本开一局</Button></>}>
        <ul className="ed-versions">
          <li><strong>第 3 版</strong><span>今天 · 当前</span></li>
          <li><strong>第 2 版</strong><span>11 月 18 日</span></li>
          <li><strong>第 1 版</strong><span>11 月 12 日</span></li>
        </ul>
      </Dialog>

      <Dialog open={dialog === "delete-module"} title={`删除「${title}」和它的全部文档？`} onClose={() => { setDialog(null); }}
        footer={<><Button onClick={() => { setDialog(null); }}>取消</Button><Button variant="danger" onClick={() => { setDialog(null); onExit(); }}>删除</Button></>} />

      <Dialog open={Boolean(deleting)} title={`删除「${deleting?.name ?? ""}」和里面的 ${String(deletingId ? descendantsOf(deletingId).length : 0)} 项？`} onClose={() => { setDeletingId(null); }}
        footer={<><Button onClick={() => { setDeletingId(null); }}>取消</Button><Button variant="danger" onClick={() => { if (deletingId) remove(deletingId); }}>删除</Button></>} />
    </div>
  );
}
