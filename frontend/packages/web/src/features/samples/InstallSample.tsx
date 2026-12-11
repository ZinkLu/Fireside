import { installSample } from "@/entities/play";
import type { Sample } from "@fireside/api-client";
import { Button } from "@fireside/ui";
import { Link, useNavigate } from "react-router";
import { useClient } from "@/shared/api/client";
import { qk } from "@/shared/api/qk";
import { useAction } from "@/entities/mutations";

/** Install the sample before opening its game setup. */
export function SampleAction({ sample, primary = false }: { sample: Sample; primary?: boolean }) {
  const client = useClient();
  const navigate = useNavigate();

  const install = useAction(() => installSample(client, sample.name), {
    invalidate: [qk.playLibrary(), qk.modules(), qk.worlds()],
    onSuccess: (installed) => { if (installed.module_version_id) void navigate(`/play/new/${installed.module_version_id}`); },
  });

  if (sample.module_version_id) {
    const opening = `/play/new/${sample.module_version_id}`;

    return <>
      <Link className="fs-btn fs-btn--ghost fs-btn--sm" to={`${opening}#seats`}>直接选角</Link>
      <Link data-variant="primary" className={`fs-btn fs-btn--sm${primary ? " fs-btn--primary" : ""}`} to={opening}>开一局</Link>
    </>;
  }

  return <Button variant={primary ? "primary" : undefined} size="sm" loading={install.isPending} onClick={() => { install.mutate(); }}>安装并开一局</Button>;
}
