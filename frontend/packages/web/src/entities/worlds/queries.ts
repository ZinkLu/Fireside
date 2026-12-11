import { getWorld, listWorlds } from "./api";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";

export function useWorlds() {
  const c = useClient();

  return useQuery({ queryKey: qk.worlds(), queryFn: () => listWorlds(c) });
}

export function useWorld(id: string | undefined) {
  const c = useClient();

  return useQuery({ queryKey: qk.world(id ?? ""), queryFn: () => getWorld(c, String(id)), enabled: Boolean(id) });
}
