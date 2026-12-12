import authoringStyles from "./authoring.module.css";
import { qk } from "@/shared/api/qk";
import { getAuthoringCapabilities } from "@/entities/authoring";
import { Button, Checkbox, Field, TextInput, Icon } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useAuthoringClient } from "./api";

export function WebResearchField({ value, onChange, query, onQueryChange, disabled, compact = false }: { value: boolean; onChange: (value: boolean) => void; query: string; onQueryChange: (value: string) => void; disabled?: boolean; compact?: boolean }) {
  const client = useAuthoringClient();
  const capabilities = useQuery({ queryKey: qk.authoringCapabilities(), queryFn: () => getAuthoringCapabilities(client), staleTime: 60_000 });
  const search = capabilities.data?.web_search;
  const unavailable = !value && !search?.available;
  const reason = capabilities.isError ? "暂时无法确认搜索服务，仍可使用世界资料" : search && !search.available ? search.reason ?? "当前未配置搜索服务" : capabilities.isPending ? "正在检查搜索服务" : undefined;

  return <div className={`${authoringStyles["authoring-research"]}${compact ? " is-compact" : ""}`}>
    {compact ? <Button className={authoringStyles["authoring-research-toggle"]} aria-pressed={value} title={reason ?? (value ? `关闭联网补充 · ${search?.label ?? "搜索"}` : "开启联网补充")} disabled={disabled} disabledReason={unavailable ? reason : undefined} onClick={() => { onChange(!value); }}><Icon name="world" size={15} /><span>联网补充</span>{value ? <Icon name="check" size={13} /> : null}</Button> : <Checkbox checked={value} onChange={onChange} disabled={Boolean(disabled) || unavailable} label={`联网补充${search ? ` · ${search.label}` : ""}`} />}
    {!compact && reason ? <small className={authoringStyles["authoring-hint"]}>{reason}</small> : null}
    {value ? <div className={authoringStyles["authoring-research-query"]}><Field label="搜索关键词"><TextInput value={query} onChange={onQueryChange} disabled={disabled} maxLength={300} placeholder="搜索关键词" /></Field></div> : null}
  </div>;
}
