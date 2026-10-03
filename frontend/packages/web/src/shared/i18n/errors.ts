import { isApiError } from "@fireside/api-client";

// 错误码 → 中文文案（04-errors.md 全部条目 + C_*）。不含技术词。
export const errorTexts: Record<string, string> = {
  E_VALIDATION: "填写的内容不合格式，请检查后再试",
  E_NOT_FOUND: "找不到这项内容，可能已被移走",
  E_VISIBILITY_DENIED: "坐在这个席位上看不见这里",
  E_AUTH_REQUIRED: "需要先验证身份",
  E_ACT_NOT_DRAFT: "这一幕已经定稿或弃掉了，不能再改",
  E_ACT_NOT_COMMITTED: "这一幕还没定稿，先定稿再从这里换路",
  E_IMMUTABLE: "这项内容已经写定，不能改写",
  E_TIP_MOVED: "这一幕所在的平行线已经往前走了，请回到最新一幕",
  E_THEME_CONFLICT: "主题已在其他页面更新。请重新载入最新主题后再保存，当前微调仍保留在预览中。",
  E_AUTHORING_CONFLICT: "世界资料或提案已更新，请重新载入最新提案后审阅，或基于最新资料重新生成。",
  E_DRAFT_EXISTS: "这条线上已经有一幕在写了",
  E_RUN_ACTIVE: "这条线正在推演，等它收笔再来",
  E_RUN_NOT_AWAITING: "这一回合已经过去了",
  E_SUMMARY_REQUIRED: "先看过总结，再定稿",
  E_PERMISSION_MATRIX: "这部剧本的写法不允许这样做",
  E_PARALLEL_LIMIT: "同时推进的线已到上限",
  E_SEAT_IN_USE: "这个席位已经演过戏了，可以换人，不能撤掉",
  E_CANDIDATE_DECIDED: "这条新冒出的设定已经处理过了",
  E_CONFLICT_RESOLVED: "这处相抵已经裁过了",
  E_FACT_NOT_CHANNEL_LAYER: "它已经属于世界了",
  E_PROVIDER_UNAVAILABLE: "连不上你的钥匙对应的服务，去设置里实测一下",
  E_PROVIDER_REJECTED: "对方拒绝了这次请求，去设置里看看钥匙",
  E_MODEL_OUTPUT_INVALID: "这一回合没有写出能用的内容，已回到开跑前",
  E_BUDGET_EXCEEDED: "已到你设的花费上限，先停在这里",
  E_INTERRUPTED: "推演被中断，已回到开跑前",
  E_CANCELLED: "已停下，回到开跑前",
  E_IMPORT_POLICY: "官方版本不提供这种文件的导入入口",
  E_IMPORT_INVALID: "文件内容不合格式",
  E_EXPORT_FAILED: "导出没有成功",
  E_WORLD_IN_USE: "这个世界里还有剧本，不能删",
  E_PAYLOAD_TOO_LARGE: "文件太大了",
  E_MEDIA_UNSUPPORTED: "不支持这种文件",
  E_MEDIA_IN_USE: "还有人在用这份素材",
  E_MEDIA_POLICY: "这台机器关闭了生成素材",
  E_MEDIA_CONTENT_MISSING: "文件不见了",
  E_INTERNAL: "出了点问题，请稍后再试",
  C_NETWORK: "连不上本机服务",
  C_TIMEOUT: "等太久没有回音",
  C_PARSE: "收到的回复看不懂",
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
