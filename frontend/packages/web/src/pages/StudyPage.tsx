import type { ChannelSummary } from "@fireside/api-client";
import { actDepthLabel, terms } from "@fireside/domain";
import { Button, List } from "@fireside/ui";
import { Link, useSearchParams } from "react-router";
import { useChannels } from "../entities/channel";
import { useMoney } from "../entities/money";
import { useSamples, useWorlds } from "../entities/world";
import { InstallSampleButton } from "../features/installSample";
import { NewStoryWizard } from "../features/NewStoryWizard";
import { QueryState } from "../shared/ui/QueryState";

function ChannelLine({ ch }: { ch: ChannelSummary }) {
  const { money } = useMoney();
  return (
    <span>
      <Link to={`/channels/${ch.id}`}>{ch.title}</Link>
      {ch.canon_depth ? `\u3000${terms.canon}推到${actDepthLabel(ch.canon_depth)}` : ""}
      {ch.branch_count && ch.branch_count > 1 ? `\u3000${String(ch.branch_count)} 条${terms.branch}` : ""}
      {ch.key_act_count ? `\u3000${terms.keyAct} ${String(ch.key_act_count)} 处` : ""}
      {`\u3000${terms.usageTotal} ${money(ch.usage?.cost_usd_micros)}`}
    </span>
  );
}

export function StudyPage() {
  const [params, setParams] = useSearchParams();
  const worlds = useWorlds();
  const channels = useChannels();
  const samples = useSamples();
  const wizardOpen = params.get("new") === "1";
  const presetWorld = params.get("world") ?? undefined;
  const openWizard = (worldId?: string) => { setParams(worldId ? { new: "1", world: worldId } : { new: "1" }); };

  return (
    <main>
      <h1>书房</h1>
      <p>你的世界与剧本，都在这张桌上。这一切都存在你自己的机器上——没有账号，也不需要。</p>
      <p>
        <Button onClick={() => { openWizard(); }}>＋ 新故事</Button> <Link to="/import">导入…</Link>
      </p>
      <QueryState q={worlds}>
        {(ws) =>
          ws.length === 0 ? (
            <p>从自带的小世界开始，或建一个你自己的。</p>
          ) : (
            <>
              {ws.map((w) => {
                const list = (channels.data ?? []).filter((c) => c.world_id === w.id && c.status !== "archived");
                return (
                  <section key={w.id}>
                    <h2>
                      {w.name} <Link to={`/worlds/${w.id}`}>翻看世界 →</Link>
                    </h2>
                    <p>人物 {w.stats?.characters ?? 0} · 设定 {w.stats?.facts ?? 0} 条 · {w.stats?.channels ?? 0} 部剧本</p>
                    {w.description ? <p>{w.description}</p> : null}
                    <List items={list} itemKey={(c) => c.id} render={(c) => <ChannelLine ch={c} />} />
                    <Button onClick={() => { openWizard(w.id); }}>＋ 在{w.name}开一部新剧本</Button>
                  </section>
                );
              })}
            </>
          )
        }
      </QueryState>
      <section>
        <h2>自带示例</h2>
        <QueryState q={samples}>
          {(ss) => (
            <List
              items={ss}
              itemKey={(s) => s.name}
              empty="暂时没有可装的示例"
              render={(s) => (
                <>
                  <InstallSampleButton sample={s} /> {s.description} {s.installed ? "（已装过，会直接打开）" : ""}
                  {s.detail ? <small> {s.detail}</small> : null}
                </>
              )}
            />
          )}
        </QueryState>
      </section>
      {wizardOpen ? <NewStoryWizard open onClose={() => { setParams({}); }} presetWorldId={presetWorld} /> : null}
    </main>
  );
}
