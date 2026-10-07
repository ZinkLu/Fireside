import { mediaCache } from "../shared/api/mediaCache";
// 进入 / 退出角色视图：占据席位 → cancelQueries → 切视图 → clear（06-view-mode §4.1）。
import type { Me, Seat } from "@fireside/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { authorClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { errorText } from "../shared/i18n/errors";
import { useNotify } from "../shared/ui/notice";
import { viewStore } from "../shared/view/viewStore";

export function useSwitchView(channelId: string) {
  const qc = useQueryClient();
  const notify = useNotify();
  const [busy, setBusy] = useState(false);

  async function enter(seat: Seat, displayName: string) {
    setBusy(true);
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
      return true;
    } catch (e) {
      notify(errorText(e), "danger");
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function exit() {
    await qc.cancelQueries();
    viewStore.exitSeat(channelId);
    mediaCache.clear();
    qc.clear();
  }

  return { enter, exit, busy };
}
