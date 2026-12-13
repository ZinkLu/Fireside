import type { GameDetail } from "@fireside/api-client";
import { paceLabels } from "@fireside/domain";
import type { TableLayout as TableLayoutState } from "./tableContexts";
import type { PanelKey } from "./panels";

export const statusText = (game: GameDetail) => game.status === "active" ? paceLabels[game.pace] : "已结束";

/** Up to four compact tabs along the phone bottom bar; scene lives in the topbar bookmark button. */
export function phoneTabKeys(layout: TableLayoutState): PanelKey[] {
  const combined: PanelKey[] = [
    ...layout.leftPanels.filter((key) => key !== "scene"),
    ...layout.rightPanels,
  ];

  return combined.slice(0, 4);
}
