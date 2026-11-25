import type { Sample } from "@fireside/api-client";
import { Button } from "@fireside/ui";
import { Link, useNavigate } from "react-router";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";

/** Install the sample before opening its game setup. */
export function SampleAction({ sample, primary = false }: { sample: Sample; primary?: boolean }) {
  const client = useClient();
  const navigate = useNavigate();

  const install = useAction(() => client.POST<Sample>(`/play/samples/${sample.name}`), {
    invalidate: [qk.playLibrary(), qk.modules(), qk.worlds()],
    onSuccess: (installed) => { if (installed.module_version_id) void navigate(`/play/new/${installed.module_version_id}`); },
  });

  if (sample.module_version_id) return <Link className={`fs-btn fs-btn--sm${primary ? " fs-btn--primary" : ""}`} to={`/play/new/${sample.module_version_id}`}>开一局</Link>;

  return <Button variant={primary ? "primary" : undefined} size="sm" loading={install.isPending} onClick={() => { install.mutate(); }}>安装并开一局</Button>;
}
