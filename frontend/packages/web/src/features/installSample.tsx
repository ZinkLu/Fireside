import type { Sample, SampleInstallResult } from "@fireside/api-client";
import { Button } from "@fireside/ui";
import { useNavigate } from "react-router";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";

export function InstallSampleButton({ sample }: { sample: Sample }) {
  const c = useClient();
  const nav = useNavigate();
  const install = useAction(
    () => c.POST<SampleInstallResult>(`/samples/${encodeURIComponent(sample.name)}/install`),
    {
      invalidate: [qk.worlds(), ["channels"], qk.samples()],
      onSuccess: (r) => {
        void nav(`/channels/${r.channel_id}?branch=${r.branch_id}&act=${r.act_id}`);
      },
    },
  );
  return (
    <Button aria-label={`使用示例：${sample.title}`} loading={install.isPending} onClick={() => { install.mutate(); }}>
      使用此示例
    </Button>
  );
}
