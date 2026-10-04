import { Checkbox, Field, TextInput } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useAuthoringClient } from "./api";

interface Capabilities { web_search: { provider: string; available: boolean; label: string; reason?: string | null } }
export function WebResearchField({ value, onChange, query, onQueryChange, disabled }: { value: boolean; onChange: (value: boolean) => void; query: string; onQueryChange: (value: string) => void; disabled?: boolean }) {
  const client = useAuthoringClient();
  const capabilities = useQuery({ queryKey: ["authoring-capabilities"], queryFn: () => client.GET<Capabilities>("/authoring/capabilities"), staleTime: 60_000 });
  const search = capabilities.data?.web_search;
  return <div className="authoring-research"><Checkbox checked={value} onChange={onChange} disabled={Boolean(disabled) || (!value && !search?.available)} label={`联网补充${search ? ` · ${search.label}` : ""}`} />
    {search && !search.available ? <small className="authoring-hint">{search.reason ?? "当前未配置搜索服务。"}</small> : null}
    {capabilities.isError ? <small className="authoring-hint">暂时无法确认搜索服务。仍可使用已有世界资料。</small> : null}
    {value ? <Field label="搜索关键词" hint="只发送这些关键词，不上传原文或会话。搜索结果会保留来源链接。"><TextInput value={query} onChange={onQueryChange} disabled={disabled} maxLength={300} placeholder="作品名、作者、需要核对的设定" /></Field> : null}
  </div>;
}
