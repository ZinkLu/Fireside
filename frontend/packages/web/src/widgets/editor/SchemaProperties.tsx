import workspaceEditorStyles from "./workspace-editor.module.css";
import { documentLabel } from "@/shared/i18n/documentLabels";
import type { DocProperty, EditorDocType, PropertySchema, RuleDocumentSchema } from "@fireside/api-client";
import { isJsonObject } from "@fireside/domain";
import { PropertyList, PropertyRow } from "@fireside/editor";
import { Button, Checkbox, Icon, Select, TextInput } from "@fireside/ui";
import { KeyName } from "@/entities/attributes";
import { useMemo, useState } from "react";
import {
  findDocTypeSchema,
  normKey,
  matchesSchemaProp,
  type SeatOption,
} from "@/entities/documents";

interface CustomPropRow {
  id: string;
  key: string;
  value: string;
}

interface SchemaPropertiesProps {
  docType: EditorDocType;
  schema: RuleDocumentSchema;
  scope: "module" | "world";
  disabled?: boolean;
  /** Seat settings apply to module character documents. */
  seat?: SeatOption;
  seatPending?: boolean;
  onSeatChange?: (next: SeatOption) => void;
  /** All current document attributes. */
  properties: readonly DocProperty[];
  onPickDocument?: (key: string) => void;
  onTypeChange: (nextType: EditorDocType) => void;
  onPropertiesChange: (next: DocProperty[], rename?: { from: string; to: string }) => void;
}

const SEAT_OPTIONS: readonly { value: SeatOption; label: string }[] = [
  { value: "none", label: "不入座" },
  { value: "player", label: "玩家" },
  { value: "npc", label: "NPC" },
];

type RenderItem =
  | { kind: "single"; prop: PropertySchema }
  | { kind: "stat-grid"; props: PropertySchema[] };

/** Display consecutive core ability attributes in a compact grid. */
function groupSchemaProps(props: readonly PropertySchema[]): RenderItem[] {
  const out: RenderItem[] = [];

  for (const prop of props) {
    if (prop.group === "abilities") {
      const last = out.at(-1);

      if (last?.kind === "stat-grid") {
        last.props.push(prop);
      } else {
        out.push({ kind: "stat-grid", props: [prop] });
      }
    } else {
      out.push({ kind: "single", prop });
    }
  }

  return out;
}

function parseInput(kind: PropertySchema["kind"], text: string): {value: string} | {problem: string} {
  if (!text.trim()) return {value: ""};

  if (kind === "number") return Number.isFinite(Number(text)) ? {value: String(Number(text))} : {problem: "请输入数值"};

  if (kind !== "list" && kind !== "object") return {value: text};

  try {
    const value: unknown = JSON.parse(text);

    if (kind === "list" ? Array.isArray(value) : isJsonObject(value)) {
      return {value: JSON.stringify(value)};
    }
  } catch { /* Keep incomplete JSON in the input until it can be committed. */ }

  return {problem: kind === "list" ? "请输入 JSON 列表" : "请输入 JSON 对象"};
}

function PropertyInput({prop, value, disabled, change}: {
  prop: PropertySchema; value: string; disabled: boolean; change: (text: string) => void;
}) {
  const [pending, setPending] = useState<{baseline: string; text: string; problem?: string} | null>(null);
  const draft = pending?.baseline === value ? pending : null;

  return <>
    <TextInput aria-label={documentLabel(prop.key)} placeholder={prop.hint || "空"}
      inputMode={prop.kind === "number" ? "decimal" : undefined} disabled={disabled}
      value={draft?.text ?? value} aria-invalid={Boolean(draft?.problem)}
      onBlur={() => { if (!draft?.problem) setPending(null); }}
      onChange={text => {
        const parsed = parseInput(prop.kind, text);

        if ("problem" in parsed) setPending({baseline: value, text, problem: parsed.problem});
        else {
          setPending({baseline: parsed.value, text});
          change(parsed.value);
        }
      }} />
    {draft?.problem && <small role="status">{draft.problem}，当前输入尚未保存</small>}
  </>;
}

/** Render rule-defined attributes. Allow character equipment and spells to reference module documents. */
export function SchemaProperties({
  docType,
  schema,
  scope,
  disabled = false,
  seat = "none",
  seatPending = false,
  onSeatChange,
  properties,
  onTypeChange,
  onPickDocument,
  onPropertiesChange,
}: SchemaPropertiesProps) {
  const [pendingRows, setPendingRows] = useState<CustomPropRow[]>([]);

  const typeSchema = useMemo(() => {
    const definition = findDocTypeSchema(docType, schema);

    return definition.key === docType || !docType ? definition : {...definition, key: docType, label: documentLabel(docType)};
  }, [docType, schema]);

  const availableTypes = useMemo(
    () => schema.doc_types.some(dt => dt.key === typeSchema.key) ? schema.doc_types : [...schema.doc_types, typeSchema],
    [schema, typeSchema],
  );

  const groupedProps = useMemo(() => groupSchemaProps(typeSchema.properties), [typeSchema.properties]);

  // Use suggested names for display and preserve existing attribute keys when saving.
  const { schemaValues, storedKeys, customSaved } = useMemo(() => {
    const values = new Map<string, string>();
    const keys = new Map<string, string>();

    for (const spec of typeSchema.properties) {
      const row = properties.find(prop => prop.key === spec.key)
        ?? properties.find(prop => matchesSchemaProp(prop.key, spec));

      if (row) {
        values.set(spec.key, row.value);
        keys.set(spec.key, row.key);
      }
    }

    const used = new Set(keys.values());

    return { schemaValues: values, storedKeys: keys, customSaved: properties.filter(prop => !used.has(prop.key)) };
  }, [properties, typeSchema.properties]);

  const emitCombined = (nextSchemaValues: Map<string, string>, nextCustom: readonly DocProperty[], rename?: { from: string; to: string }) => {
    const out = Array.from(nextSchemaValues, ([key, value]) => ({ key: storedKeys.get(key) ?? key, value }));

    for (const extra of nextCustom) {
      if (extra.key.trim()) out.push({ key: extra.key.trim(), value: extra.value });
    }

    onPropertiesChange(out, rename);
  };

  const setSchemaProp = (key: string, value: string) => {
    const next = new Map(schemaValues);

    if (value.trim()) next.set(key, value);
    else next.delete(key);
    emitCombined(next, customSaved);
  };

  const updateCustomSaved = (index: number, patch: Partial<DocProperty>) => {
    const next = customSaved.map((item, idx) => (idx === index ? { ...item, ...patch } : item));
    emitCombined(schemaValues, next, patch.key ? { from: customSaved[index].key, to: patch.key } : undefined);
  };

  const removeCustomSaved = (index: number) => {
    const next = customSaved.filter((_, idx) => idx !== index);
    emitCombined(schemaValues, next);
  };

  const nameProblem = (key: string, current?: string) => {
    const name = normKey(key);

    if (!name) return "属性名称不能为空";

    if (customSaved.some(row => row.key !== current && normKey(row.key) === name)
      || typeSchema.properties.some(prop => matchesSchemaProp(name, prop))) return `已有名为「${key.trim()}」的属性`;

    return null;
  };

  const removePending = (id: string) => { setPendingRows(rows => rows.filter(row => row.id !== id)); };

  const commitPending = (row: CustomPropRow) => {
    if (nameProblem(row.key)) return;
    removePending(row.id);
    emitCombined(schemaValues, [...customSaved, { key: row.key.trim(), value: row.value }]);
  };

  const renderControl = (prop: PropertySchema) => {
    const val = schemaValues.get(prop.key) ?? "";

    if (prop.kind === "boolean") {
      return (
        <Checkbox
          aria-label={documentLabel(prop.key)}
          checked={val === "true"}
          disabled={disabled}
          label="是"
          onChange={(checked) => { setSchemaProp(prop.key, String(checked)); }}
        />
      );
    }

    if (prop.kind === "select") {
      const hasCustomVal = val.trim() !== "" && !prop.options.includes(val);

      const options = [
        { value: "", label: "未选择" },
        ...(hasCustomVal ? [{ value: val, label: val }] : []),
        ...prop.options.map((opt) => ({ value: opt, label: opt })),
      ];

      return (
        <Select<string>
          aria-label={documentLabel(prop.key)}
          value={val}
          disabled={disabled}
          options={options}
          onChange={(next) => { setSchemaProp(prop.key, next); }}
        />
      );
    }

    return <PropertyInput prop={prop} value={val} disabled={disabled} change={next => { setSchemaProp(prop.key, next); }} />;
  };

  const typeOptions = availableTypes.map((item) => ({
    value: item.key,
    label: documentLabel(item.label),
  }));

  return (
    <>
      <PropertyList label="属性" className={workspaceEditorStyles["ed-props"]}>
        <PropertyRow name="类型">
          <div className={workspaceEditorStyles["ed-type-select-row"]}>
            <Select<EditorDocType>
              aria-label="类型"
              value={typeSchema.key}
              disabled={disabled}
              options={typeOptions}
              onChange={onTypeChange}
            />
            {typeSchema.from_rule && schema.system ? (
              <span className={workspaceEditorStyles["ed-rule-badge"]}>
                {schema.title}
              </span>
            ) : null}
          </div>
        </PropertyRow>

        {scope === "module" && docType === "character" && onSeatChange ? (
          <PropertyRow name="入座">
            <Select<SeatOption>
              aria-label="入座"
              value={seat}
              disabled={disabled || seatPending}
              options={[...SEAT_OPTIONS]}
              onChange={onSeatChange}
            />
          </PropertyRow>
        ) : null}

        {groupedProps.map((item, idx) => {
          if (item.kind === "stat-grid") {
            return (
              <PropertyRow key={`stats-${String(idx)}`} name="核心属性">
                <div className={workspaceEditorStyles["ed-stat-grid"]}>
                  {item.props.map((stat) => (
                    <label key={stat.key} className={workspaceEditorStyles["ed-stat-cell"]}>
                      <span>{documentLabel(stat.key)}</span>
                      {renderControl(stat)}
                    </label>
                  ))}
                </div>
              </PropertyRow>
            );
          }

          const prop = item.prop;
          const val = schemaValues.get(prop.key) ?? "";

          return (
            <PropertyRow
              key={prop.key}
              name={documentLabel(prop.key)}
              actions={
                val.trim() && !disabled ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    icon
                    aria-label={`清空属性 ${prop.key}`}
                    onClick={() => { setSchemaProp(prop.key, ""); }}
                  >
                    <Icon name="close" size={14} />
                  </Button>
                ) : undefined
              }
            >
              {renderControl(prop)}
              {onPickDocument && docType === "character" && ["inventory", "prepared_spells"].includes(prop.key) &&
                <Button size="sm" disabled={disabled} onClick={() => { onPickDocument(prop.key); }}>引用{documentLabel(prop.key)}</Button>}
            </PropertyRow>
          );
        })}

        {customSaved.map((row, index) => (
          <PropertyRow
            key={`custom-${row.key}`}
            name={
              <KeyName name={row.key} label="属性名" disabled={disabled}
                validate={key => nameProblem(key, row.key)} onRename={(_, key) => { updateCustomSaved(index, { key: key.trim() }); }} />
            }
            actions={
              <Button
                variant="ghost"
                size="sm"
                icon
                disabled={disabled}
                aria-label={`删除属性 ${row.key || "空"}`}
                onClick={() => { removeCustomSaved(index); }}
              >
                <Icon name="close" size={14} />
              </Button>
            }
          >
            <TextInput
              aria-label={`${row.key || "属性"}的值`}
              placeholder="空"
              value={row.value}
              disabled={disabled}
              onChange={(value) => { updateCustomSaved(index, { value }); }}
            />
          </PropertyRow>
        ))}

        {pendingRows.map((row) => (
          <PropertyRow
            key={row.id}
            onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) commitPending(row); }}
            onKeyDown={event => {
              if (event.nativeEvent.isComposing) return;

              if (event.key === "Enter") { event.preventDefault(); commitPending(row); }

              if (event.key === "Escape") { event.preventDefault(); removePending(row.id); }
            }}
            name={
              <><TextInput
                aria-label="新属性名"
                aria-invalid={row.key && nameProblem(row.key) ? true : undefined}
                placeholder="属性名"
                value={row.key}
                disabled={disabled}
                onChange={(key) => {
                  setPendingRows((prev) => prev.map((entry) => (entry.id === row.id ? { ...entry, key } : entry)));
                }}
              />
              {row.key && nameProblem(row.key) ? <p className="key-value-problem" role="alert">{nameProblem(row.key)}</p> : null}</>
            }
            actions={
              <Button
                variant="ghost"
                size="sm"
                icon
                disabled={disabled}
                aria-label="取消新属性"
                onClick={() => { setPendingRows((prev) => prev.filter((entry) => entry.id !== row.id)); }}
              >
                <Icon name="close" size={14} />
              </Button>
            }
          >
            <TextInput
              aria-label="新属性值"
              placeholder="空"
              value={row.value}
              disabled={disabled}
              onChange={(value) => {
                setPendingRows((prev) => prev.map((entry) => (entry.id === row.id ? { ...entry, value } : entry)));
              }}
            />
          </PropertyRow>
        ))}
      </PropertyList>

      {<div className={workspaceEditorStyles["ed-prop-actions-bar"]}>
        <Button
          variant="ghost"
          size="sm"
          className={workspaceEditorStyles["ed-prop-add"]}
          disabled={disabled}
          onClick={() => {
            setPendingRows((prev) => [...prev, { id: `row-${crypto.randomUUID().slice(0, 8)}`, key: "", value: "" }]);
          }}
        >
          <Icon name="plus" size={14} />添加自定义属性
        </Button>
      </div>}
    </>
  );
}
