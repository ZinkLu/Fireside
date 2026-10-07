import type { Work, WorkDetail, WorkVersionDetail } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";

export function useWorks(enabled = true) {
  const c = useClient();
  return useQuery({ queryKey: qk.works(), queryFn: ({ signal }) => c.GET<Work[]>("/works", { signal }), enabled });
}
export function useWork(id: string) {
  const c = useClient();
  return useQuery({ queryKey: qk.work(id), queryFn: ({ signal }) => c.GET<WorkDetail>(`/works/${id}`, { signal }) });
}
export function useWorkVersion(id: string) {
  const c = useClient();
  return useQuery({ queryKey: qk.workVersion(id), queryFn: ({ signal }) => c.GET<WorkVersionDetail>(`/work-versions/${id}`, { signal }), refetchOnWindowFocus: true });
}
