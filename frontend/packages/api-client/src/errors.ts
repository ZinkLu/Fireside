// problem+json → ApiError（30-contracts/04-errors.md）。C_* 为客户端本地码。

export const SERVER_ERROR_CODES = [
  "E_VALIDATION", "E_NOT_FOUND", "E_VISIBILITY_DENIED", "E_AUTH_REQUIRED", "E_ACT_NOT_DRAFT",
  "E_ACT_NOT_COMMITTED", "E_IMMUTABLE", "E_TIP_MOVED", "E_DRAFT_EXISTS", "E_RUN_ACTIVE",
  "E_RUN_NOT_AWAITING", "E_SUMMARY_REQUIRED", "E_PERMISSION_MATRIX", "E_PARALLEL_LIMIT",
  "E_SEAT_IN_USE", "E_CANDIDATE_DECIDED", "E_CONFLICT_RESOLVED", "E_FACT_NOT_CHANNEL_LAYER",
  "E_PROVIDER_UNAVAILABLE", "E_PROVIDER_REJECTED", "E_MODEL_OUTPUT_INVALID", "E_BUDGET_EXCEEDED",
  "E_INTERRUPTED", "E_CANCELLED", "E_IMPORT_POLICY", "E_IMPORT_INVALID", "E_EXPORT_FAILED",
  "E_WORLD_IN_USE", "E_PAYLOAD_TOO_LARGE", "E_MEDIA_UNSUPPORTED", "E_MEDIA_IN_USE",
  "E_MEDIA_POLICY", "E_MEDIA_CONTENT_MISSING", "E_STORAGE_LOCKED", "E_EXPORT_ACTIVE",
  "E_PUBLICATION_DUPLICATE", "E_PUBLICATION_WITHDRAWN", "E_INTERNAL",
] as const;
export type ServerErrorCode = (typeof SERVER_ERROR_CODES)[number];
export const CLIENT_ERROR_CODES = ["C_NETWORK", "C_TIMEOUT", "C_PARSE", "C_DRAFT_OUTDATED"] as const;
export type ClientErrorCode = (typeof CLIENT_ERROR_CODES)[number];
export type ErrorCode = ServerErrorCode | ClientErrorCode;

export interface FieldError {
  path: string;
  message: string;
}

export class ApiError extends Error {
  readonly code: ErrorCode | (string & {});
  readonly status: number;
  readonly detail?: string;
  readonly errors?: FieldError[];
  readonly problem?: unknown;

  constructor(init: { code: ErrorCode | (string & {}); status: number; detail?: string; errors?: FieldError[]; problem?: unknown }) {
    super(init.detail ?? init.code);
    this.name = "ApiError";
    this.code = init.code;
    this.status = init.status;
    this.detail = init.detail;
    this.errors = init.errors;
    this.problem = init.problem;
  }
}

export const isApiError = (e: unknown): e is ApiError => e instanceof ApiError;

/** 把一个非 2xx 响应转成 ApiError。 */
export async function errorFromResponse(res: Response): Promise<ApiError> {
  const type = res.headers.get("content-type") ?? "";
  if (type.includes("json")) {
    try {
      const body = (await res.json()) as { code?: string; detail?: string; errors?: FieldError[] };
      return new ApiError({
        code: body.code ?? (res.status === 401 ? "E_AUTH_REQUIRED" : "E_INTERNAL"),
        status: res.status,
        detail: body.detail,
        errors: body.errors,
        problem: body,
      });
    } catch {
      return new ApiError({ code: "C_PARSE", status: res.status });
    }
  }
  if (res.status === 401) return new ApiError({ code: "E_AUTH_REQUIRED", status: 401 });
  if (type.includes("html")) return new ApiError({ code: "C_PARSE", status: res.status });
  return new ApiError({ code: "E_INTERNAL", status: res.status });
}
