// 进入 / 退出角色视图：占据席位 → cancelQueries → 切视图 → clear（06-view-mode §4.1）。
import type { Me, Seat } from "@fireside/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { authorClient } from "../shared/api/client";
import { mediaCache } from "../shared/api/mediaCache";
import { qk } from "../shared/api/qk";
import { errorText } from "../shared/i18n/errors";
import { useNotify } from "../shared/ui/notice";
import { viewStore } from "../shared/view/viewStore";

export function useSwitchView(channelId: string) {
  const qc = useQueryClient();
  const notify = useNotify();
  // The seat being entered, so a list of seats can mark only the one that was chosen.
  const [entering, setEntering] = useState<string | null>(null);
  const [exiting, setExiting] = useState(false);

  async function enter(seat: Seat, displayName: string) {
    setEntering(seat.id);
    try {
      const me = qc.getQueryData<Me>(qk.me()) ?? (await authorClient.GET<Me>("/me"));
      const principalId = me.principal.id;
      if (seat.occupant.kind !== "human" || seat.occupant.principal_id !== principalId) {
        await authorClient.PATCH(`/seats/${seat.id}`, { body: { occupant: { kind: "human", principal_id: principalId } } });
      }
      await qc.cancelQueries();
      viewStore.enterSeat(channelId, { seatId: seat.id, entityId: seat.entity_id ?? "", displayName });
      mediaCache.clear();
      qc.clear();
      notify(`已切换到${displayName}的角色视图：仅显示该角色可见的内容。`, "info", { key: "view" });
      return true;
    } catch (e) {
      notify(errorText(e), "danger");
      return false;
    } finally {
      setEntering(null);
    }
  }

  async function exit() {
    setExiting(true);
    try {
      await qc.cancelQueries();
      viewStore.exitSeat(channelId);
      mediaCache.clear();
      qc.clear();
      notify("已回到作者视图。", "info", { key: "view" });
    } finally {
      setExiting(false);
    }
  }

  return { enter, exit, entering, busy: entering !== null || exiting };
}
