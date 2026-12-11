import { qk } from "../../shared/api/qk";
import { listModuleResources, readModuleResource, listGameResources, readGameResource } from "./api";
import type { LibraryEntry, WorldSource } from "@fireside/api-client";
import { isString } from "@fireside/domain";
import { DocumentEditor } from "@fireside/editor";
import { Button, Field, TextInput } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useClient } from "../../shared/api/client";
import { scopedImageResolver } from "../../shared/api/mediaImage";
import { documentLabel } from "../../shared/i18n/documentLabels";
import { QueryState } from "../../shared/ui/QueryState";

interface ResourceScope { kind: "module" | "game"; id: string }

export function ResourceDocument({scope, entry}: {scope: ResourceScope; entry: {snapshot_id: string; document_id: string}}) {
  const client = useClient();

  const document = useQuery({queryKey: qk.resource(scope, entry.snapshot_id, entry.document_id), queryFn: () => scope.kind === "game" ? readGameResource(client, scope.id, entry.snapshot_id, entry.document_id) : readModuleResource(client, scope.id, entry.snapshot_id, entry.document_id)});

  return <QueryState q={document}>{doc => <>
    <h3>{doc.name}</h3>
    {doc.aliases.length > 0 && <small>{doc.aliases.join(" · ")}</small>}
    {doc.summary && <p>{doc.summary}</p>}
    {Object.entries(doc.attributes ?? {}).map(([key, value]) => <div key={key}>{documentLabel(key)} {isString(value) ? value : JSON.stringify(value)}</div>)}
    <DocumentEditor
      readOnly
      documentTitle={doc.name}
      label="资料正文"
      value={doc.body_markdown}
      imageTools={{ resolve: scopedImageResolver(doc.images) }}
      onChange={() => undefined}
    />
  </>}</QueryState>;
}

export function WorldResources({scope, sources, onReference, busy}: {
  scope: ResourceScope; sources: readonly WorldSource[]; onReference?: (entry: LibraryEntry) => void; busy?: boolean;
}) {
  const client = useClient();
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [visible, setVisible] = useState(40);
  const [selected, setSelected] = useState<LibraryEntry | null>(null);

  const matches = useQuery({
    queryKey: qk.resources(scope, query),
    queryFn: ({signal}) => scope.kind === "game" ? listGameResources(client, scope.id, { q: query }, signal) : listModuleResources(client, scope.id, { q: query }, signal),
  });

  return <div className="stack">
    <form onSubmit={event => { event.preventDefault(); setQuery(input.trim()); setVisible(40); setSelected(null); }}>
      <Field label="搜索世界资料"><TextInput value={input} onChange={setInput} placeholder="输入名称、别名或正文关键词" /></Field>
      <Button type="submit">搜索</Button>
    </form>
    {selected ? <div className="stack">
      <div className="toolbar"><Button onClick={() => { setSelected(null); }}>返回结果</Button>
        {onReference && <Button variant="primary" loading={busy} onClick={() => { onReference(selected); }}>引用到模组</Button>}</div>
      <ResourceDocument scope={scope} entry={selected} />
    </div> : <QueryState q={matches}>{rows => <div className="world-resource-list">
      {rows.slice(0, visible).map(row => <Button key={row.snapshot_id + row.document_id} variant="ghost" onClick={() => { setSelected(row); }}>
        {row.name} {row.aliases.join(" / ")} <small>{row.world_name || sources.find(s => s.snapshot_id === row.snapshot_id)?.name}</small>
      </Button>)}
      {rows.length > visible && <Button onClick={() => { setVisible(n => n + 40); }}>显示更多</Button>}
      {!rows.length && <p>没有匹配的世界资料。</p>}
    </div>}</QueryState>}
  </div>;
}
