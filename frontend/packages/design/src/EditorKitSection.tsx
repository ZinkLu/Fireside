import {
  FileTree, PropertyList, PropertyRow, QuickOpen,
  type FileTreeDrop, type FileTreeNode, type QuickOpenItem,
} from "@fireside/editor";
import { Button, Icon, MotionCard, TextArea, TextInput } from "@fireside/ui";
import { useMemo, useState } from "react";

const SAMPLE_TREE: readonly FileTreeNode[] = [
  { id: "readme", name: "总纲", kind: "file", parentId: null, icon: "file" },
  { id: "scenes", name: "场景", kind: "folder", parentId: null },
  { id: "s1", name: "雪夜大堂", kind: "file", parentId: "scenes", icon: "map" },
  { id: "s2", name: "春风亭后院", kind: "file", parentId: "scenes", icon: "map" },
  { id: "people", name: "人物", kind: "folder", parentId: null },
  { id: "liu", name: "柳残阳", kind: "file", parentId: "people", icon: "user" },
  { id: "su", name: "苏晚晴", kind: "file", parentId: "people", icon: "user" },
  { id: "clues", name: "线索", kind: "folder", parentId: null },
  { id: "book", name: "寒江剑谱", kind: "file", parentId: "clues", icon: "box" },
  { id: "notes", name: "主持指南", kind: "file", parentId: null, icon: "file" },
];

function moveNode(nodes: readonly FileTreeNode[], id: string, to: FileTreeDrop): FileTreeNode[] {
  const node = nodes.find((item) => item.id === id);

  if (!node) return [...nodes];
  const rest = nodes.filter((item) => item.id !== id);
  const moved = { ...node, parentId: to.parentId };
  const at = to.beforeId ? rest.findIndex((item) => item.id === to.beforeId) : -1;

  if (at >= 0) rest.splice(at, 0, moved);
  else rest.push(moved);

  return rest;
}

/** Editor preview for the file tree, properties, quick open and expanding input. */
export function EditorKitSection() {
  const [nodes, setNodes] = useState<readonly FileTreeNode[]>(SAMPLE_TREE);
  const [selected, setSelected] = useState<string | null>("liu");
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set(["scenes", "people"]));
  const [renaming, setRenaming] = useState<string | null>(null);
  const [props, setProps] = useState([{ key: "身份", value: "刀客" }, { key: "生命", value: "30" }, { key: "擅长", value: "察觉、追踪" }]);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState("这一段写得太长了，帮我收一收，\n再给柳残阳加两句台词。");

  const results = useMemo<QuickOpenItem[]>(() => {
    const q = query.trim();

    return nodes
      .filter((node) => node.kind === "file" && (!q || node.name.includes(q)))
      .map((node) => ({ id: node.id, label: node.name, icon: node.icon, detail: nodes.find((item) => item.id === node.parentId)?.name, group: "文件" }));
  }, [nodes, query]);

  const toggle = (id: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);

      if (next.has(id)) next.delete(id);
      else next.add(id);

      return next;
    });
  };

  return (
    <section className="wb-spec-section">
      <header className="wb-spec-head">
        <h2>编辑器：文件树、属性、快速打开、输入框</h2>
        <small>FileTree · PropertyList · QuickOpen · TextArea autoGrow</small>
      </header>
      <div className="wb-comp-grid">
        <MotionCard interactive={false} className="wb-comp-card">
          <h3>文件树（FileTree）</h3>
          <div className="wb-kit-tree">
            <FileTree
              label="示例文件"
              nodes={nodes}
              selectedId={selected}
              expanded={expanded}
              onSelect={setSelected}
              onToggle={toggle}
              onMove={(id, to) => { setNodes((prev) => moveNode(prev, id, to)); }}
              renamingId={renaming}
              onStartRename={setRenaming}
              onRename={(id, name) => {
                setRenaming(null);

                if (name) setNodes((prev) => prev.map((node) => (node.id === id ? { ...node, name } : node)));
              }}
              actions={(node) => [
                { key: "rename", label: "重命名", onSelect: () => { setRenaming(node.id); } },
                { key: "delete", label: "删除", danger: true, onSelect: () => { setNodes((prev) => prev.filter((item) => item.id !== node.id && item.parentId !== node.id)); } },
              ]}
            />
          </div>
        </MotionCard>

        <MotionCard interactive={false} className="wb-comp-card">
          <h3>属性（PropertyList）</h3>
          <PropertyList label="示例属性">
            {props.map((item, index) => (
              <PropertyRow
                key={index}
                name={<TextInput aria-label="属性名" value={item.key} onChange={(key) => { setProps((prev) => prev.map((p, i) => (i === index ? { ...p, key } : p))); }} />}
                actions={<Button variant="ghost" size="sm" icon aria-label={`删除属性 ${item.key}`} onClick={() => { setProps((prev) => prev.filter((_, i) => i !== index)); }}><Icon name="close" size={14} /></Button>}
              >
                <TextInput aria-label={`${item.key}的值`} value={item.value} onChange={(value) => { setProps((prev) => prev.map((p, i) => (i === index ? { ...p, value } : p))); }} />
              </PropertyRow>
            ))}
          </PropertyList>
          <div>
            <Button variant="ghost" size="sm" onClick={() => { setProps((prev) => [...prev, { key: "", value: "" }]); }}>
              <Icon name="plus" size={14} />
              添加属性
            </Button>
          </div>
        </MotionCard>

        <MotionCard interactive={false} className="wb-comp-card">
          <h3>快速打开（QuickOpen）</h3>
          <Button onClick={() => { setPaletteOpen(true); }}>
            <Icon name="search" size={16} />
            搜索文件
          </Button>
          <QuickOpen
            open={paletteOpen}
            onClose={() => { setPaletteOpen(false); }}
            label="搜索文件"
            placeholder="输入文件名"
            query={query}
            onQueryChange={setQuery}
            items={results}
            onPick={(id) => { setSelected(id); setPaletteOpen(false); }}
          />
        </MotionCard>

        <MotionCard interactive={false} className="wb-comp-card">
          <h3>自动长高的输入框（TextArea autoGrow）</h3>
          <div className="wb-kit-composer">
            <TextArea autoGrow rows={1} aria-label="示例输入" value={draft} onChange={setDraft} />
          </div>
        </MotionCard>
      </div>
    </section>
  );
}
