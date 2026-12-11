import { qk } from "../../shared/api/qk";
import { readGameRules, searchGameRules } from "../../entities/play/api";
import { documentLabel } from "../../shared/i18n/documentLabels";
import type { GameDetail, ImageView, ModuleBook, ModuleBookEntry } from "@fireside/api-client";
import type { JsonObject } from "@fireside/domain";
import { DocumentEditor } from "@fireside/editor";
import { Button, Disclosure, Field, SearchField, Segmented, TextInput } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useGameBook } from "../../entities/play/queries";
import { folderPathOf, formatAttrValue } from "../../entities/documents/editorTypes";
import { useClient } from "../../shared/api/client";
import { scopedImageResolver } from "../../shared/api/mediaImage";
import { QueryState } from "../../shared/ui/QueryState";
import { WorldResources } from "../../entities/resources/WorldResources";
import { MarkdownText } from "./KnowledgePanel";

/** Re-type a book entry's attributes: the generated contract erases its JsonValue schema to unknown. */
function attributeRecord(value: ModuleBookEntry["attributes"]): JsonObject {
  // SAFETY: BookEntryOut.attributes is server JSON per the generated schema, which erases
  // the JsonValue contract to unknown; the cast restores it without copying the record.
  return value as JsonObject;
}

function Entry({ entry, path, images }: { entry: ModuleBookEntry; path: string; images: Readonly<Record<string, ImageView>> | undefined }) {
  const attributes = Object.entries(attributeRecord(entry.attributes));
  const imageTools = useMemo(() => ({ resolve: scopedImageResolver(images) }), [images]);

  return <Disclosure lazy className="book-entry" label={path}>
    <small>{entry.doc_type}</small>
    {entry.summary ? <p>{entry.summary}</p> : null}
    {attributes.length ? <dl className="fs-facts">{attributes.map(([key, value]) =>
      <div key={key}><dt>{documentLabel(key)}</dt><dd>{formatAttrValue(value)}</dd></div>)}</dl> : null}
    <DocumentEditor label={`${entry.name}的正文`} documentTitle={entry.name} value={entry.body_markdown} onChange={() => undefined} imageTools={imageTools} readOnly />
  </Disclosure>;
}

function BookDocuments({ content }: { content: ModuleBook }) {
  const [query, setQuery] = useState("");

  const documents = useMemo(() => {
    const entries = new Map(content.entries.map(entry => [entry.id, entry]));
    const nodes = new Map(content.file_tree.map(node => [node.id, node]));
    const ordered = new Set([...content.file_tree.filter(node => node.kind === "file").map(node => node.id), ...entries.keys()]);

    return Array.from(ordered).flatMap(id => {
      const entry = entries.get(id);

      if (!entry) return [];
      const path = [folderPathOf(nodes, id), entry.name].filter(Boolean).join(" / ");
      const text = [path, ...entry.aliases, entry.summary, entry.body_markdown, JSON.stringify(entry.attributes)].join("\n");

      return [{ entry, path, text: text.toLowerCase() }];
    });
  }, [content]);

  const matches = documents.filter(doc => doc.text.includes(query.trim().toLowerCase()));

  return <section><h3 className="fs-col__title">模组文档</h3>
    <SearchField label="搜索模组文档" placeholder="搜索路径、正文或属性" value={query} onChange={setQuery} />
    {matches.map(({ entry, path }) => <Entry key={entry.id} entry={entry} path={path} images={content.images} />)}
    {!matches.length ? <p className="fs-field__hint">{query ? "没有匹配的文档。" : "这份模组里还没有可翻阅的文档。"}</p> : null}
  </section>;
}

type Lookup = "search" | "path";

function RuleLookup({ gameId, core, coreImages }: { gameId: string; core: string; coreImages: Readonly<Record<string, ImageView>> | undefined }) {
  const client = useClient();
  const [mode, setMode] = useState<Lookup>("search");
  const [text, setText] = useState("");
  const [request, setRequest] = useState<{ mode: Lookup; text: string }>();

  const result = useQuery({
    queryKey: qk.ruleLookup(gameId, request),
    enabled: Boolean(request),
    queryFn: ({ signal }) => {
      if (!request) throw new Error("No query supplied");
      const search = request.mode === "search";

      return search ? searchGameRules(client, gameId, { q: request.text }, signal) : readGameRules(client, gameId, { path: request.text }, signal);
    },
  });

  const readRule = (title: string) => { setRequest({ mode: "path", text: title }); };

  const ruleDocument = (markdown: string, images: Readonly<Record<string, ImageView>> | undefined) => (
    <DocumentEditor
      label="规则正文"
      value={markdown}
      onChange={() => undefined}
      imageTools={{ resolve: scopedImageResolver(images) }}
      readOnly
      onDocumentLinkClick={readRule}
    />
  );

  return <Disclosure lazy label="查阅规则文档">
    <form onSubmit={event => { event.preventDefault(); setRequest({ mode, text: text.trim() }); }}>
      <Segmented aria-label="查询方式" value={mode} onChange={setMode} options={[
        { value: "search", label: "关键词" }, { value: "path", label: "标题或路径" },
      ]} />
      <Field label="查询内容"><TextInput type="text" value={text} onChange={setText} maxLength={200} /></Field>
      <Button type="submit" disabled={!text.trim()}>查询</Button>
    </form>
    {request && core && <Button size="sm" onClick={() => { setRequest(undefined); }}>返回规则首页</Button>}
    {request
      ? <QueryState q={result}>{data => request.mode === "path" ? ruleDocument(data.text, data.images) : <MarkdownText text={data.text} images={data.images} />}</QueryState>
      : core && ruleDocument(core, coreImages)}
  </Disclosure>;
}

export function BookPanel({ game }: { game: GameDetail }) {
  const book = useGameBook(game, true);

  return <div className="book-panel"><QueryState q={book}>{content => <>
    <BookDocuments content={content} />
    {content.world_sources.length > 0 && <Disclosure lazy label="查阅世界资料"><WorldResources scope={{kind: "game", id: game.id}} sources={content.world_sources} /></Disclosure>}
    {content.has_rule_snapshot ? <RuleLookup gameId={game.id} core={content.core_markdown} coreImages={content.images} /> : null}
  </>}</QueryState></div>;
}
