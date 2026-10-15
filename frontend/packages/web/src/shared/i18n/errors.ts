import { isApiError } from "@fireside/api-client";

// 错误码 → 中文文案（04-errors.md 全部条目 + C_*）。不含技术词。
export const errorTexts: Record<string, string> = {
  E_VALIDATION: "填写的内容不合格式，请检查后再试",
  E_NOT_FOUND: "找不到这项内容，可能已被移走",
  E_VISIBILITY_DENIED: "当前角色无权查看此内容",
  E_AUTH_REQUIRED: "需要先验证身份",
  E_ACT_NOT_DRAFT: "这一幕已定稿或放弃，无法编辑",
  E_ACT_NOT_COMMITTED: "请先定稿这一幕，再分出新故事线",
  E_IMMUTABLE: "这项内容已定稿，无法修改",
  E_TIP_MOVED: "这条故事线已有新内容，请返回最新一幕",
  E_THEME_CONFLICT: "主题已在其他页面更新。请重新载入最新主题后再保存，当前微调仍保留在预览中。",
  E_AUTHORING_CONFLICT: "世界资料或提案已更新，请重新载入最新提案后审阅，或基于最新资料重新生成。",
  E_DRAFT_EXISTS: "这条线已有草稿，请先完成或放弃草稿",
  E_RUN_ACTIVE: "这条线正在推演，请等待完成",
  E_RUN_NOT_AWAITING: "此回合已结束，请查看当前回合",
  E_SUMMARY_REQUIRED: "请先生成并审阅总结，再定稿",
  E_PERMISSION_MATRIX: "这部剧本的模式不允许这样做",
  E_PARALLEL_LIMIT: "同时推演的故事线已达上限，请等待任务完成",
  E_SEAT_IN_USE: "此席位已有演出内容，可更换扮演者，无法删除",
  E_CANDIDATE_DECIDED: "此设定候选已处理，请刷新列表",
  E_CONFLICT_RESOLVED: "此冲突已处理，请刷新列表",
  E_FACT_NOT_CHANNEL_LAYER: "此设定已属于世界",
  E_PROVIDER_UNAVAILABLE: "无法连接文本服务，请在设置里测试连接",
  E_PROVIDER_REJECTED: "服务拒绝了请求，请在设置中检查服务密钥",
  E_MODEL_OUTPUT_INVALID: "本次生成内容无效，已回滚。请重试",
  E_BUDGET_EXCEEDED: "已达花费上限。请在设置中调整后重试",
  E_INTERRUPTED: "推演已中断，本次内容已回滚",
  E_CANCELLED: "推演已停止，本次内容已回滚",
  E_IMPORT_POLICY: "官方版本不提供这种文件的导入入口",
  E_IMPORT_INVALID: "文件内容不合格式",
  E_STORAGE_LOCKED: "数据目录正在被另一个 Fireside 进程使用，请关闭该进程后重试",
  E_EXPORT_ACTIVE: "文件正在生成，请完成后再删除",
  E_EXPORT_FAILED: "导出没有成功",
  E_PUBLICATION_DUPLICATE: "此作品已经保存过相同内容，请更新内容后再发布新版本",
  E_PUBLICATION_WITHDRAWN: "此版本已撤回，无法再取用，请选择仍在发布的版本",
  E_WORLD_IN_USE: "此世界仍有关联剧本，无法删除",
  E_PAYLOAD_TOO_LARGE: "文件超过大小限制，请选择较小文件",
  E_MEDIA_UNSUPPORTED: "不支持这种文件",
  E_MEDIA_IN_USE: "此素材仍被引用，请先解除绑定",
  E_MEDIA_POLICY: "素材生成功能已关闭",
  E_MEDIA_CONTENT_MISSING: "找不到素材文件，请重新上传",
  E_INTERNAL: "操作失败，请稍后重试",
  C_NETWORK: "无法连接服务，请确认服务已启动",
  C_TIMEOUT: "请求超时，请重试",
  C_PARSE: "服务响应格式有误，请重试",
  C_DRAFT_OUTDATED: "档案已在别处更新，这次没有保存。当前修改仍保留；取消编辑后可查看最新内容。",
};

export function errorText(e: unknown): string {
  if (isApiError(e)) {
    const base = errorTexts[e.code] ?? errorTexts.E_INTERNAL;
    const fields = e.errors?.map((f) => `${f.path}: ${f.message}`).join("；");
    return fields ? `${base}（${fields}）` : base;
  }
  return errorTexts.E_INTERNAL;
}

export const blockerText = (code: string) => errorTexts[code] ?? code;
