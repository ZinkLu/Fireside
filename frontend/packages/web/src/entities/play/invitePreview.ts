import type { ImageView, InvitePreview } from "@fireside/api-client";

export interface JoinRequestError {
  status?: number;
  code?: string;
  message: string;
}

export interface JoinValidView {
  kind: "valid";
  gameTitle: string;
  moduleTitle: string;
  seatName: string;
  seatSummary: string;
  seatPortrait: ImageView | null;
  hostingLabel: "AI 主持" | "真人主持";
  seatedLabel: string;
  expiresAt: string;
}

export interface JoinTerminalView {
  kind: "expired" | "claimed" | "seat_occupied" | "not_found" | "rate_limited" | "error";
  tone: "warning" | "muted" | "danger";
  title: string;
  message: string;
  retryable: boolean;
}

export type JoinPreviewView = { kind: "loading" } | JoinValidView | JoinTerminalView;

const NOT_FOUND_VIEW: JoinTerminalView = {
  kind: "not_found",
  tone: "danger",
  title: "邀请无效或已失效",
  message: "找不到这条邀请，它可能已被撤销、替换或链接有误。请向房主索要新的邀请链接。",
  retryable: false,
};

export function formatHostingMode(mode: InvitePreview["hosting_mode"]): "AI 主持" | "真人主持" {
  return mode === "human" ? "真人主持" : "AI 主持";
}

export function formatSeatedCount(count: number): string {
  return `已入座 ${String(Math.max(0, Math.trunc(count)))} 人`;
}

/** Map the invite preview query state into either the public preview card or a clear terminal state. */
export function resolveJoinPreview(
  inviteCode: string,
  state: { isPending: boolean; data?: InvitePreview; error: JoinRequestError | null },
): JoinPreviewView {
  if (!inviteCode.trim()) return NOT_FOUND_VIEW;

  if (state.isPending) return { kind: "loading" };

  if (state.error) {
    if (state.error.status === 404 || state.error.code === "E_NOT_FOUND") {
      return NOT_FOUND_VIEW;
    }

    if (state.error.status === 429) {
      return {
        kind: "rate_limited",
        tone: "warning",
        title: "请求过于频繁",
        message: "查看邀请的次数过多，请稍后再试。",
        retryable: true,
      };
    }

    return {
      kind: "error",
      tone: "danger",
      title: "暂时无法读取邀请",
      message: state.error.message,
      retryable: true,
    };
  }

  const preview = state.data;

  if (!preview) return NOT_FOUND_VIEW;

  if (preview.status === "expired") {
    return {
      kind: "expired",
      tone: "warning",
      title: "邀请已过期",
      message: "这条邀请链接已超过有效期，请联系房主重新生成一条邀请链接。",
      retryable: false,
    };
  }

  if (preview.status === "claimed") {
    return {
      kind: "claimed",
      tone: "muted",
      title: "邀请已被使用",
      message: "这条邀请链接是一次性的，已经被使用过了。如需重新入座，请联系房主创建新的邀请链接。",
      retryable: false,
    };
  }

  if (preview.status === "seat_occupied") {
    return {
      kind: "seat_occupied",
      tone: "warning",
      title: "座位已被占用",
      message: "这个座位目前已有其他玩家入座，无法通过此链接加入。",
      retryable: false,
    };
  }

  return {
    kind: "valid",
    gameTitle: (preview.game_title ?? "").trim(),
    moduleTitle: (preview.module_title ?? "").trim(),
    seatName: (preview.seat_name ?? "").trim(),
    seatSummary: (preview.seat_summary ?? "").trim(),
    seatPortrait: preview.seat_portrait ?? null,
    hostingLabel: formatHostingMode(preview.hosting_mode),
    seatedLabel: formatSeatedCount(preview.seated_count ?? 0),
    expiresAt: preview.expires_at,
  };
}

/** Localize claim failures that occur between loading the preview and submitting a display name. */
export function claimErrorMessage(error: JoinRequestError): string {
  if (error.status === 429) return "请求过于频繁，请稍后再试。";

  if (error.code === "E_SEAT_IN_USE") return "这个座位目前已有其他玩家入座，无法加入。";

  if (error.status === 404 || error.code === "E_NOT_FOUND") {
    return "这个邀请已经失效了，请向房主索要新的邀请链接。";
  }

  return error.message;
}
