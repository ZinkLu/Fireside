import type { Act, ScreenView } from "@fireside/api-client";

/** Selection must belong to the rendered lineage, even if the URL names another branch's act. */
export function selectedStageAct(screen: ScreenView | undefined, requestedId: string | null): Act | undefined {
  return screen?.acts.find((block) => block.act.id === requestedId)?.act ?? screen?.acts.at(-1)?.act;
}
