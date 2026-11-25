import { isApiError } from "@fireside/api-client";

// Map server and client error codes to localized interface messages.
export const errorTexts = {
  E_VALIDATION: "填写的内容不合格式，请检查后再试",
  E_NOT_FOUND: "找不到这项内容，可能已被移走",
  E_VISIBILITY_DENIED: "你没有权限查看这项内容",
  E_AUTH_REQUIRED: "需要先验证身份",
  E_IMMUTABLE: "这项内容已固定，无法修改",
  E_AUTHORING_CONFLICT: "世界资料或提案已更新，请重新载入最新提案后审阅，或基于最新资料重新生成。",
  E_GAME_NOT_ACTIVE: "这一局已经结束，不能再操作",
  E_NOT_YOUR_TURN: "现在还不能行动：可能暂停了、不在场，或没轮到你",
  E_SEAT_IN_USE: "这个座位已有人，请换一个",
  E_MODULE_IN_USE: "这个模组还有进行中的局，先结束或删除它们",
  E_PROVIDER_UNAVAILABLE: "无法连接文本服务，请在设置里测试连接",
  E_PROVIDER_REJECTED: "服务拒绝了请求，请在设置中检查 API 密钥",
  E_MODEL_OUTPUT_INVALID: "本次生成内容无效，请重试",
  E_BUDGET_EXCEEDED: "已达花费上限。请在设置中调整后重试",
  E_INTERRUPTED: "这次回应被打断了，请点「继续」重试",
  E_CANCELLED: "已停止",
  E_STORAGE_LOCKED: "数据目录正在被另一个 Fireside 进程使用，请关闭该进程后重试",
  E_PAYLOAD_TOO_LARGE: "文件超过大小限制，请选择较小文件",
  E_MEDIA_UNSUPPORTED: "不支持这种文件",
  E_MEDIA_IN_USE: "此素材仍被引用，请先解除引用",
  E_MEDIA_POLICY: "这种素材操作已关闭",
  E_MEDIA_CONTENT_MISSING: "找不到素材文件，请重新上传",
  E_INTERNAL: "操作失败，请稍后重试",
  C_NETWORK: "无法连接服务，请确认服务已启动",
  C_TIMEOUT: "请求超时，请重试",
  C_PARSE: "服务响应格式有误，请重试",
  C_DRAFT_OUTDATED: "内容已在别处更新，这次没有保存。当前修改仍保留；取消编辑后可查看最新内容。",
} satisfies Record<string, string>;

/** Read an own key of the error text map; server error codes are arbitrary strings. */
function lookupErrorText(texts: Record<string, string>, code: string): string | undefined {
  return Object.hasOwn(texts, code) ? texts[code] : undefined;
}

export function errorText(cause: unknown): string {
  if (isApiError(cause)) {
    const base = lookupErrorText(errorTexts, cause.code) ?? errorTexts.E_INTERNAL;
    const fields = cause.errors?.map((f) => `${f.path}: ${f.message}`).join("；");

    return fields ? `${base}（${fields}）` : base;
  }

  return errorTexts.E_INTERNAL;
}

/** Format dates and times consistently for the interface locale. */
