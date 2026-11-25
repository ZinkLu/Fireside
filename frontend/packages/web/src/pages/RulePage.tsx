import { RuleSchemaEditor } from "../widgets/editor/RuleSchemaEditor";
import type { RuleAiTestOut, RuleCalcOut, RuleSystem } from "@fireside/api-client";
import { Banner, Button, Dialog, Field, Select, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useParams } from "react-router";
import { useRule } from "../entities/rules/api";
import { useDocumentDirectory, useEntity, useWorld, useWorlds } from "../entities/world";
import { useModules } from "../entities/modules/api";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { QueryState } from "../shared/ui/QueryState";
import { DocumentWorkspace } from "../widgets/editor/DocumentWorkspace";

function SchemaDialog({rule, close}: {rule: RuleSystem; close: () => void}) {
  const client = useClient();
  const [title, setTitle] = useState(rule.title);
  const [types, setTypes] = useState(rule.doc_types);
  const save = useAction(() => client.PUT(`/rules/${rule.system}`, {body: {title, doc_types:types}}), {invalidate: [qk.rule(rule.system), qk.rules(), ["world"], ["module"]], onSuccess: close, onError: () => true});

  return <Dialog open wide title="编辑文档类型" onClose={close} footer={<Button variant="primary" loading={save.isPending} onClick={() => { save.mutate(); }}>保存类型</Button>}>
    <Field label="规则名称"><TextInput value={title} onChange={setTitle} /></Field>
    <RuleSchemaEditor types={types} change={setTypes} />
    {Boolean(save.error) && <Banner tone="danger">{errorText(save.error)}</Banner>}
  </Dialog>;
}

function Sandbox({rule, close}: {rule: RuleSystem; close: () => void}) {
  const client = useClient();
  const worlds = useWorlds();
  const modules = useModules();

  const sources = [{value: rule.world_id, label: rule.title},
    ...(worlds.data ?? []).filter(w => w.rules === rule.system).map(w => ({value: w.id, label: w.name})),
    ...(modules.data ?? []).filter(m => m.rules === rule.system).map(m => ({value: m.world_id, label: m.title}))];

  const [container, setContainer] = useState(rule.world_id);
  const documents = useDocumentDirectory(container, { attributesFirst: true });
  const [selected, setSelected] = useState("");
  const sample = documents.data?.find(d => d.id === selected) ?? documents.data?.[0];
  const doc = useEntity(sample?.id ?? null).data;
  const [mode, setMode] = useState<"calculate" | "ai-test">("calculate");
  const [code, setCode] = useState("");
  const [question, setQuestion] = useState("");
  const [output, setOutput] = useState("");

  const run = useAction(async () => {
    if (!doc) throw new Error("Select a sample document");

    if (mode === "ai-test") {
      const response = await client.POST<RuleAiTestOut>(`/rules/${rule.system}/ai-test`, {body:{entity_id:doc.id, prompt:question}});

      return response.reply;
    }

    const response = await client.POST<RuleCalcOut>(`/rules/${rule.system}/calculate`, {body:{entity_id:doc.id, code, reason:"Rule sandbox"}});

    return response.error || JSON.stringify(response.result, null, 2);
  }, {onSuccess: setOutput, onError: () => true});

  return <Dialog open title="规则试跑" onClose={close} footer={<Button disabled={!doc || !(mode === "calculate" ? code.trim() : question.trim())} loading={run.isPending} onClick={() => { run.mutate(); }}>试跑</Button>}>
    <Field label="样本来源"><Select value={container} options={sources} onChange={setContainer} /></Field>
    <Field label="样本文档"><Select value={sample?.id ?? ""} options={(documents.data ?? []).map(d => ({value:d.id, label:d.name}))} onChange={setSelected} /></Field>
    {doc && <pre>{JSON.stringify(doc.attributes, null, 2)}</pre>}
    <Field label="试跑方式"><Select value={mode} onChange={setMode} options={[{value:"calculate",label:"计算器"},{value:"ai-test",label:"询问 AI"}]} /></Field>
    {mode === "calculate" ? <Field label="算式"><TextArea rows={5} value={code} onChange={setCode} /></Field> : <Field label="规则问题"><TextArea rows={4} value={question} onChange={setQuestion} /></Field>}
    {Boolean(run.error) && <Banner tone="danger">{errorText(run.error)}</Banner>}
    {output && <pre aria-label="试跑结果">{output}</pre>}
  </Dialog>;
}

function RuleWorkspace({rule}: {rule: RuleSystem}) {
  const world = useWorld(rule.world_id);
  const [dialog, setDialog] = useState<"schema" | "sandbox" | null>(null);

  return <QueryState q={world}>{container => <>
    <DocumentWorkspace containerId={container.id} storedTree={container.file_tree} schema={container.rule_schema} title={rule.title}
      scope="rule" menu={[{key:"schema",label:"编辑文档类型…",onSelect:() => { setDialog("schema"); }}]}
      primaryAction={<Button size="sm" onClick={() => { setDialog("sandbox"); }}>规则试跑</Button>} />
    {dialog === "schema" && <SchemaDialog rule={rule} close={() => { setDialog(null); }} />}
    {dialog === "sandbox" && <Sandbox rule={rule} close={() => { setDialog(null); }} />}
  </>}</QueryState>;
}

export function RulePage() {
  const {system = ""} = useParams();
  const query = useRule(system);

  return <QueryState q={query}>{rule => <RuleWorkspace key={rule.system} rule={rule} />}</QueryState>;
}
