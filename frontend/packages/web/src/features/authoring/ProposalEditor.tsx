import { CardComparison } from "./CardComparison";
import authoringStyles from "./authoring.module.css";
import { updateProposal } from "@/entities/authoring";
import { DocumentEditor } from "@fireside/editor";
import { Banner, Button, Dialog, Field, Select, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useWorld } from "@/entities/worlds";
import { useAction } from "@/entities/mutations";
import { errorText } from "@/shared/i18n/errors";
import { EntryAttributes } from "./EntryAttributes";
import { useModule } from "@/entities/modules";
import { useAuthoringClient, targetChangeKeys } from "./api";
import {
  operationLabels,
} from "./model";
import type { AuthoringOperation, AuthoringProposal } from "./types";
import { proposalTarget, attributeRecord } from "./proposalFields";

export function ProposalEditor({ proposal, onClose, onSaved }: { proposal: AuthoringProposal; onClose: () => void; onSaved: (proposal: AuthoringProposal) => void }) {
  const client = useAuthoringClient();
  const module = useModule(proposal.module_id ?? "");
  const world = useWorld(proposal.module_id ? undefined : proposal.world_id);
  const schema = module.data?.rule_schema ?? world.data?.rule_schema;
  const [operations, setOperations] = useState(proposal.operations);
  const patch = (index: number, update: Partial<AuthoringOperation>) => { setOperations((current) => current.map((operation, i) => i === index ? { ...operation, ...update } : operation)); };
  const save = useAction(() => updateProposal(client, proposal.id, { operations, expected_revision: proposal.revision }), { invalidate: targetChangeKeys(proposalTarget(proposal)), onSuccess: onSaved, onError: () => true });

  return <Dialog open onClose={() => { if (!save.isPending) onClose(); }} title="编辑变更提案" footer={<><Button onClick={onClose} disabled={save.isPending}>取消</Button><Button variant="primary" loading={save.isPending} onClick={() => { save.mutate(); }}>保存提案</Button></>}>
    <div className="world-form">{operations.map((operation, index) => <section className={authoringStyles["authoring-edit-operation"]} key={index}><h3>{operationLabels[operation.action]}</h3>
      {operation.file_tree && <fieldset><legend>文档树</legend>
        {operation.file_tree.map(node => <div className="toolbar" key={node.id}>
          {node.kind === "folder" ? <Field label="文件夹名称"><TextInput value={node.name} onChange={name => { patch(index,{file_tree:operation.file_tree?.map(n => n.id === node.id ? {...n,name} : n)}); }} /></Field> : <span>{node.name || node.id}</span>}
          <Field label="所属文件夹"><Select triggerClassName={authoringStyles["authoring-choice-control"]} value={node.parent_id ?? ""} options={[
            {value:"",label:"根目录"}, ...(operation.file_tree ?? []).filter(n => n.kind === "folder" && n.id !== node.id).map(n => ({value:n.id,label:n.name})),
          ]} onChange={value => { patch(index,{file_tree:operation.file_tree?.map(n => n.id === node.id ? {...n,parent_id:value || null} : n)}); }} /></Field>
        </div>)}
      </fieldset>}
      {operation.name !== undefined && operation.name !== null ? <Field label="名称"><TextInput value={operation.name} onChange={(name) => { patch(index, { name }); }} maxLength={120} /></Field> : null}
      {schema && (operation.action === "create_entity" || operation.doc_type) ? <Field label="文档类型">
        <Select triggerClassName={authoringStyles["authoring-choice-control"]} value={operation.doc_type ?? "text"}
          options={schema.doc_types.map(type => ({ value: type.key, label: type.label }))}
          disabled={save.isPending} onChange={kind => {
            patch(index, {doc_type: kind});
          }} />
      </Field> : null}
      {operation.summary !== null && operation.summary !== undefined && <Field label="公开简介"><TextArea value={operation.summary} onChange={summary => { patch(index, {summary}); }} /></Field>}
      {operation.attributes ? <fieldset><legend>属性</legend><EntryAttributes attributes={attributeRecord(operation.attributes)} onChange={attributes => { patch(index, { attributes }); }} disabled={save.isPending} /></fieldset> : null}
      {(operation.doc_type ?? operation.before?.doc_type) === "table_ui" ? <CardComparison operation={operation} proposal={proposal} /> : null}
      {operation.body_markdown !== undefined && operation.body_markdown !== null ? <DocumentEditor label="提案正文" value={operation.body_markdown} onChange={body_markdown => { patch(index, { body_markdown }); }} disabled={save.isPending} /> : null}
      {operation.description !== undefined && operation.description !== null ? <Field label="世界简介"><TextArea value={operation.description} onChange={(description) => { patch(index, { description }); }} rows={4} /></Field> : null}
      {operation.aliases ? <Field label="别名"><TextInput value={operation.aliases.join("、")} onChange={(value) => { patch(index, { aliases: value.split(/[、,，\n]/).map((alias) => alias.trim()).filter(Boolean) }); }} /></Field> : null}
    </section>)}</div>{save.error ? <Banner tone="danger">{errorText(save.error)}</Banner> : null}
  </Dialog>;
}
