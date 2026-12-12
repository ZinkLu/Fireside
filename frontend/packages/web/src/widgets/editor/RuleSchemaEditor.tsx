import studioDeskStyles from "./studio-desk.module.css";
import type { DocumentTypeSchema, PropertyKind, PropertySchema } from "@fireside/api-client";
import { Button, Field, Select, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { documentLabel } from "@/shared/i18n/documentLabels";

const kinds: {value:PropertyKind; label:string}[] = [
  {value:"text", label:"文本"}, {value:"number", label:"数值"}, {value:"boolean", label:"开关"},
  {value:"list", label:"列表"}, {value:"object", label:"键值表"}, {value:"select", label:"选项"},
];

function newKey(prefix: string, keys: string[]) {
  let index = 1;

  while (keys.includes(`${prefix}_${String(index)}`)) index++;

  return `${prefix}_${String(index)}`;
}

export function RuleSchemaEditor({types, change}: {types:DocumentTypeSchema[]; change:(types:DocumentTypeSchema[]) => void}) {
  const [index, select] = useState(0);
  const type = types.at(index);

  function update(patch: Partial<DocumentTypeSchema>) {
    change(types.map((item, i) => i === index ? {...item, ...patch} : item));
  }

  function property(i: number, patch: Partial<PropertySchema>) {
    if (type) update({properties:type.properties.map((p,j) => i === j ? {...p,...patch} : p)});
  }

  function addType() {
    const key = newKey("type", types.map(t => t.key));
    change([...types, {key, label:key, description:"", icon:"file", aliases:[], default_folder:"", body_template:"", from_rule:true, properties:[]}]);
    select(types.length);
  }

  return <div className={studioDeskStyles["rule-schema-editor"]}>
    <div className="toolbar">
      <Field label="文档类型"><Select value={String(index)} onChange={v => { select(Number(v)); }} options={types.map((t,i) => ({value:String(i), label:documentLabel(t.label || t.key)}))} /></Field>
      <Button onClick={addType}>添加类型</Button>
      {type && <Button onClick={() => { change(types.filter((_,i) => i !== index)); select(Math.max(0,index-1)); }}>删除类型</Button>}
    </div>
    {type && <>
      <div className={studioDeskStyles["rule-schema-fields"]}>
        <Field label="类型标识"><TextInput value={type.key} onChange={key => { update({key}); }} /></Field>
        <Field label="类型名称"><TextInput value={type.label} onChange={label => { update({label}); }} /></Field>
        <Field label="默认文件夹"><TextInput value={type.default_folder} onChange={default_folder => { update({default_folder}); }} /></Field>
      </div>
      <Field label="正文模板"><TextArea rows={3} value={type.body_template} onChange={body_template => { update({body_template}); }} /></Field>
      {type.properties.map((prop,i) => <fieldset className={studioDeskStyles["rule-schema-fields"]} key={i}>
        <legend>{documentLabel(prop.key) || "新属性"}</legend>
        <Field label="属性名"><TextInput value={prop.key} onChange={key => { property(i,{key}); }} /></Field>
        <Field label="值类型"><Select value={prop.kind} options={kinds} onChange={kind => { property(i,{kind}); }} /></Field>
        <Field label="分组"><TextInput value={prop.group} onChange={group => { property(i,{group}); }} /></Field>
        <Field label="默认值"><TextInput value={prop.default} onChange={value => { property(i,{default:value}); }} /></Field>
        <Field label="填写提示"><TextInput value={prop.hint} onChange={hint => { property(i,{hint}); }} /></Field>
        {prop.kind === "select" && <Field label="选项（每行一个）"><TextArea value={prop.options.join("\n")} onChange={value => { property(i,{options:value.split("\n")}); }} /></Field>}
        <Button onClick={() => { update({properties:type.properties.filter((_,j) => j !== i)}); }}>删除属性</Button>
      </fieldset>)}
      <Button onClick={() => {
        const key = newKey("property", type.properties.map(p => p.key));
        update({properties:[...type.properties,{key,kind:"text",group:"",default:"",aliases:[],options:[],hint:""}]});
      }}>添加属性</Button>
    </>}
  </div>;
}
