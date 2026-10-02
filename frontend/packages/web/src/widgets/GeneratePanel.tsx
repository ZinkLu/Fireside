// 生成素材：从设定生成描述（0 次调用）→ 改描述 → 报价（dry_run）→ 生成；下方列生成记录。
import type { Entity, GenerationJob, MediaPurpose, MediaQuote, Page, PromptDraft } from "@fireside/api-client";
import { Banner, Button, Field, Select, Table, TextArea, TextInput } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useMoney } from "../entities/money";
import { usePolicy } from "../entities/settings";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { useStylePresets } from "../entities/stylePresets";

const PURPOSES: { value: MediaPurpose; label: string }[] = [
  { value: "portrait", label: "画像" }, { value: "scene", label: "场景图" }, { value: "cover", label: "封面" },
  { value: "bgm", label: "配乐" }, { value: "ambience", label: "环境音" }, { value: "sfx", label: "音效" },
];
const STATUS: Record<string, string> = { queued: "排队中", running: "生成中", succeeded: "已完成", failed: "没成功", cancelled: "已停下" };

function Generations({ worldId }: { worldId: string }) {
  const c = useClient();
  const q = useQuery({
    queryKey: ["generations", worldId],
    queryFn: () => c.GET<Page<GenerationJob>>(`/worlds/${worldId}/media/generations`, { query: { limit: 20 } }),
    refetchInterval: (query) => (query.state.data?.items.some((j) => j.status === "queued" || j.status === "running") ? 2000 : false),
  });
  const cancel = useAction((id: string) => c.POST(`/media/generations/${id}/cancel`), { invalidate: [["generations", worldId]] });
  const qc = useQueryClient();
  const doneCount = q.data?.items.filter((j) => j.status === "succeeded").length ?? 0;
  useEffect(() => {
    if (doneCount) void qc.invalidateQueries({ queryKey: ["media", worldId] });
  }, [doneCount, qc, worldId]);
  return (
    <Table
      rows={q.data?.items ?? []}
      rowKey={(j) => j.id}
      empty="还没有生成记录"
      columns={[
        { key: "p", header: "用途", render: (j) => PURPOSES.find((p) => p.value === j.purpose)?.label ?? j.purpose },
        { key: "t", header: "描述", render: (j) => j.prompt.text.slice(0, 40) },
        { key: "s", header: "状态", render: (j) => `${STATUS[j.status] ?? j.status} ${String(j.progress.done)}/${String(j.progress.total)}${j.error?.reason === "content_policy" ? " · 对方拒绝画这个描述，换个说法试试" : ""}` },
        { key: "a", header: "", render: (j) => (j.status === "queued" || j.status === "running" ? <Button onClick={() => { cancel.mutate(j.id); }}>停下</Button> : null) },
      ]}
    />
  );
}

export function GeneratePanel({ worldId, entities }: { worldId: string; entities: Entity[] }) {
  const c = useClient();
  const { money } = useMoney();
  const policy = usePolicy().data as { media?: { generation_enabled?: boolean } } | undefined;
  const presets = useStylePresets(worldId).data ?? [];
  const [purpose, setPurpose] = useState<MediaPurpose>("portrait");
  const [entityId, setEntityId] = useState("");
  const [style, setStyle] = useState("");
  const [text, setText] = useState("");
  const [negative, setNegative] = useState("");
  const [count, setCount] = useState("1");
  const [quote, setQuote] = useState<MediaQuote | null>(null);
  const draft = useAction(
    (polish: boolean) =>
      c.POST<PromptDraft>(`/worlds/${worldId}/media/prompt-draft`, {
        body: { purpose, entity_id: entityId || undefined, text: text || undefined, style_preset_id: style || undefined, polish },
      }),
    { onSuccess: (d) => { setText(d.text); setNegative(d.negative ?? ""); } },
  );
  const body = () => ({
    purpose,
    prompt: { text, negative: negative || undefined },
    style_preset_id: style || undefined,
    count: Number(count) || 1,
    bind_to: purpose === "portrait" && entityId ? { entity_id: entityId } : undefined,
  });
  const dry = useAction(() => c.POST<MediaQuote>(`/worlds/${worldId}/media/generations`, { body: { ...body(), dry_run: true } }), { onSuccess: setQuote });
  const gen = useAction(() => c.POST<GenerationJob>(`/worlds/${worldId}/media/generations`, { body: body() }), {
    invalidate: [["generations", worldId]],
    successText: "已开始生成",
  });
  if (policy?.media?.generation_enabled === false) return null;
  const cost = quote ? (quote.cost_unknown ? "未知价格" : `约 ${money(quote.total_usd_micros)}`) : undefined;
  return (
    <section>
      <h3>生成…</h3>
      <Field label="用途"><Select value={purpose} options={PURPOSES} onChange={setPurpose} /></Field>
      <Field label="关于谁 / 哪里">
        <Select value={entityId} placeholder="（自由描述）" options={entities.map((e) => ({ value: e.id, label: e.name }))} onChange={setEntityId} />
      </Field>
      <Field label="画风"><Select value={style} placeholder="缺省" options={presets.map((p) => ({ value: p.id, label: p.name }))} onChange={setStyle} /></Field>
      <p>
        <Button loading={draft.isPending} onClick={() => { draft.mutate(false); }}>从设定生成描述</Button> <small>不花钱</small>{" "}
        <Button loading={draft.isPending} onClick={() => { draft.mutate(true); }}>帮我润色描述</Button>
      </p>
      <Field label="描述"><TextArea value={text} onChange={setText} /></Field>
      <Field label="不要出现的东西"><TextInput value={negative} onChange={setNegative} /></Field>
      <Field label="张数"><TextInput type="number" value={count} onChange={setCount} /></Field>
      <Button disabled={!text.trim()} loading={dry.isPending} onClick={() => { dry.mutate(); }}>先报价</Button>{" "}
      <Button disabled={!text.trim()} loading={gen.isPending} cost={cost} onClick={() => { gen.mutate(); }}>生成</Button>
      {gen.isError ? <Banner tone="muted">还没有能画画的钥匙，可以接一个本地服务（零花费）或在设置里放一把</Banner> : null}
      <h4>生成记录</h4>
      <Generations worldId={worldId} />
    </section>
  );
}
