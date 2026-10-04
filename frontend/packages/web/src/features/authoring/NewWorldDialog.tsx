import type { World } from "@fireside/api-client";
import { Banner, Button, Dialog, Field, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";

export function NewWorldDialog({ onClose }: { onClose: () => void }) {
  const client = useClient();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const create = useAction(() => client.POST<World>("/worlds", { body: { name: name.trim(), description: description.trim() } }), {
    invalidate: [["worlds"]], onSuccess: (world) => { onClose(); void navigate(`/worlds/${world.id}?tab=build`); }, onError: () => true,
  });
  return <Dialog open title="新建世界" onClose={() => { if (!create.isPending) onClose(); }} footer={<Button className="button-primary" loading={create.isPending} disabled={!name.trim()} onClick={() => { create.mutate(); }}>创建世界</Button>}>
    <div className="world-form"><Field label="世界名称"><TextInput autoFocus value={name} onChange={setName} disabled={create.isPending} maxLength={120} placeholder="输入世界名称" /></Field><Field label="世界简介（可选）"><TextArea value={description} onChange={setDescription} disabled={create.isPending} rows={5} maxLength={12000} placeholder="时代、地域、核心规则或已有构想" /></Field></div>
    {create.error ? <Banner tone="danger">{errorText(create.error)}</Banner> : null}
  </Dialog>;
}
