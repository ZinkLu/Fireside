import type { ModuleWorkspace } from "@fireside/api-client";
import { Banner, Button, Dialog, FilePicker } from "@fireside/ui";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { moduleError } from "../../entities/modules/api";

export function ModulePackageImport() {
  const client = useClient();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);

  const upload = useAction((chosen: File) => client.upload<ModuleWorkspace>("/modules/import", chosen), {
    invalidate: [qk.modules(), qk.playLibrary()], onSuccess: (workspace) => { void navigate(`/modules/${workspace.module.id}`); }, onError: () => true,
  });

  return <>
    <Button onClick={() => { setOpen(true); }}>导入模组包</Button>
    <Dialog open={open} onClose={() => { if (!upload.isPending) setOpen(false); }} title="导入模组包" footer={<Button variant="primary" disabled={!file} loading={upload.isPending} onClick={() => { if (file) upload.mutate(file); }}>导入为新模组</Button>}>
      <div className="stack"><FilePicker label="选择模组包" accept=".zip,application/zip" value={file} disabled={upload.isPending} onChange={(chosen) => { setFile(chosen); upload.reset(); }} />{upload.error ? <Banner tone="danger">{moduleError(upload.error)}</Banner> : null}</div>
    </Dialog>
  </>;
}
