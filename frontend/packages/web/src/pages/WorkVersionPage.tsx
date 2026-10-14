import type { WorkUseResult, WorkVersion, WorkVersionDetail } from "@fireside/api-client";
import { Badge, Banner, Button, Collapsible, Field, TextInput } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useWorkVersion } from "../entities/works";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { QueryState } from "../shared/ui/QueryState";
import { ReadingContent } from "../shared/ui/ReadingContent";

export function WorkVersionPage() {
  const { versionId = "" } = useParams();
  const version = useWorkVersion(versionId);
  const c = useClient();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [title, setTitle] = useState("");
  const take = useAction(() => c.POST<WorkUseResult>(`/work-versions/${versionId}/use`, { body: title.trim() ? { title: title.trim() } : {} }), {
    invalidate: [qk.worlds(), qk.channels()],
    onSuccess: (result) => { void navigate(`/channels/${result.channel_id}?${new URLSearchParams({ branch: result.branch_id, act: result.act_id }).toString()}`); },
    successText: "已创建独立世界与剧本",
  });
  const withdraw = useAction(() => c.POST<WorkVersion>(`/work-versions/${versionId}/withdraw`), {
    invalidate: (result) => [qk.works(), qk.work(result.work_id), qk.workVersion(result.id)],
    onSuccess: (result) => { qc.setQueryData<WorkVersionDetail>(qk.workVersion(result.id), (current) => current ? { ...current, version: result } : current); },
    successText: "版本已撤回",
  });
  const busy = take.isPending || withdraw.isPending;
  return <main className="page work-version-page"><QueryState q={version}>{({ work, version: item, reading }) => <>
    <header className="page-header"><h1 title={work.title}>{work.title}</h1><Link to={`/works/${work.id}`}>全部版本</Link></header><p className="page-description">版本 {item.number} · {work.kind === "script" ? `${String(item.acts_count)} 幕定稿记录` : "初始世界设定"} · {new Date(item.created_at).toLocaleString("zh-CN")}</p>
    <section className="panel work-version-actions" aria-label="版本操作">
      <div className="section-heading"><h2>固定版本</h2><Badge>{item.status === "withdrawn" ? "已撤回" : "已发布"}</Badge></div>
      {item.status === "withdrawn" ? <Banner tone="muted">此版本仍可阅读，已创建的剧本会保留，不能再新取用。</Banner> : <p>{work.kind === "script" ? "取用会创建独立世界和剧本，保留此版本的定稿历史并继续下一幕。" : "取用会创建独立世界和剧本，使用此版本的初始设定开始第一幕。"}</p>}
      <Collapsible summary="新剧本名称（可选）"><Field label="新剧本名称" hint="留空时使用作品名称。"><TextInput value={title} onChange={setTitle} maxLength={200} disabled={busy || item.status === "withdrawn"} /></Field></Collapsible>
      <div className="toolbar"><Button className="button-primary" loading={take.isPending} disabled={busy || item.status === "withdrawn"} disabledReason={item.status === "withdrawn" ? "此版本已撤回，请选择仍在发布的版本" : undefined} onClick={() => { take.mutate(); }}>取用并新建剧本</Button>{item.status === "published" ? <ConfirmButton danger loading={withdraw.isPending} disabled={busy} confirmation="撤回此版本后不能再新取用，已有剧本和阅读正文会保留。继续撤回？" confirmedLabel="撤回版本" onConfirm={() => { withdraw.mutate(); }}>撤回版本</ConfirmButton> : null}</div>
    </section>
    <div className="section-heading work-reading-heading"><h2>公开正文</h2></div>
    <p className="muted">正文排除主持资料、秘密设定、私下交谈、作者批注和花费记录。</p>
    {reading.content.trim() ? <ReadingContent content={reading.content} /> : <p>此版本暂无公开正文。</p>}
  </>}</QueryState></main>;
}
