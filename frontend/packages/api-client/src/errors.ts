// RFC 7807 error responses and local client errors.

export const SERVER_ERROR_CODES = [
  "E_VALIDATION", "E_NOT_FOUND", "E_VISIBILITY_DENIED", "E_AUTH_REQUIRED", "E_IMMUTABLE", "E_AUTHORING_CONFLICT",
  "E_GAME_NOT_ACTIVE", "E_NOT_YOUR_TURN", "E_SEAT_IN_USE", "E_MODULE_IN_USE", "E_PROVIDER_UNAVAILABLE",
  "E_PROVIDER_REJECTED", "E_MODEL_OUTPUT_INVALID", "E_BUDGET_EXCEEDED", "E_INTERRUPTED", "E_CANCELLED",
  "E_STORAGE_LOCKED", "E_PAYLOAD_TOO_LARGE", "E_MEDIA_UNSUPPORTED", "E_MEDIA_IN_USE", "E_MEDIA_POLICY",
  "E_MEDIA_CONTENT_MISSING", "E_INTERNAL",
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

/** RFC 7807 problem details carried by unsuccessful JSON responses. */
interface ProblemBody {
  code?: string;
  detail?: string;
  errors?: FieldError[];
}

/** Decode the problem details from an unsuccessful HTTP response. */
export async function errorFromResponse(res: Response): Promise<ApiError> {
  const type = res.headers.get("content-type") ?? "";

  if (type.includes("json")) {
    try {
      // SAFETY: The response advertises JSON (content-type checked above) and the server's error
      // contract is RFC 7807 problem details; absent fields fall back to the defaults below.
      const body = (await res.json()) as ProblemBody;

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
