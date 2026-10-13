import type { ActDetail } from "@fireside/api-client";
import { blockerText } from "../../shared/i18n/errors";

/** The API aggregates blockers for three actions; explain only the action at hand. */
export function actBlockerReason(detail: ActDetail, action: "run" | "commit" | "redo"): string | undefined {
  if (detail.capabilities[`can_${action}`]) return undefined;
  if (detail.act.status !== "draft") return "本幕已定稿，不能修改";
  if (detail.runs.some((run) => ["queued", "running", "awaiting_human"].includes(run.status))) return "本幕正在推演，请等待完成";
  if (action === "run") {
    if (detail.record.kind === "tidy") return "这是一幕整理草稿，先写下方向再推演";
    if (!detail.record.present_seat_ids.length) return "先选至少一位在场角色，再开始推演";
  }
  if (action === "commit") {
    if (detail.capabilities.blockers.includes("E_SUMMARY_REQUIRED")) return "先生成总结，再定稿";
    if (detail.capabilities.blockers.includes("E_TIP_MOVED")) return blockerText("E_TIP_MOVED");
    if (detail.capabilities.blockers.includes("E_VALIDATION")) return "采纳的设定之间存在冲突，请在幕总结里处理后再定稿";
  }
  if (action === "redo" && detail.capabilities.blockers.includes("E_VALIDATION")) return "这一幕还没有演出内容，先开始推演";
  return detail.capabilities.blockers.filter((code) => code !== "E_VALIDATION" && (action === "commit" || code !== "E_SUMMARY_REQUIRED")).map(blockerText).join("；") || "这一幕暂时不能执行此操作";
}
