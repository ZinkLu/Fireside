// createClient：URL 组装（+ as_seat）、头、超时、problem+json → ApiError（20-frontend/02 §4.1）。
import { ApiError, errorFromResponse } from "./errors";
import type { SeatId } from "./types";
import { createTypedClient } from "./typedClient";

export type QueryValue = string | number | boolean | null | undefined;
export type Query = Record<string, QueryValue | QueryValue[]>;

export interface ClientOptions {
  baseUrl?: string;
  token?: string;
  asSeat?: SeatId;
  fetch?: typeof fetch;
  timeoutMs?: number;
}

export interface RequestInit_ {
  query?: Query;
  body?: unknown;
  signal?: AbortSignal;
  headers?: Record<string, string>;
}

export interface FiresideClient {
  readonly typed: ReturnType<typeof createTypedClient>;
  readonly options: Readonly<Required<Pick<ClientOptions, "baseUrl" | "timeoutMs">> & ClientOptions>;
  GET<T = unknown>(path: string, init?: Omit<RequestInit_, "body">): Promise<T>;
  POST<T = unknown>(path: string, init?: RequestInit_): Promise<T>;
  PUT<T = unknown>(path: string, init?: RequestInit_): Promise<T>;
  PATCH<T = unknown>(path: string, init?: RequestInit_): Promise<T>;
  DELETE<T = unknown>(path: string, init?: RequestInit_): Promise<T>;
  /** multipart 上传 */
  upload<T = unknown>(path: string, file: Blob, fields?: Record<string, string>, init?: { signal?: AbortSignal; fileField?: string }): Promise<T>;
  /** 带鉴权 / as_seat 取二进制 */
  blob(path: string, init?: { signal?: AbortSignal; query?: Query }): Promise<Blob>;
  /** 拼出完整 URL（含 as_seat），供流与下载使用 */
  url(path: string, query?: Query): string;
  /** 头（Authorization） */
  authHeaders(): Record<string, string>;
  withAsSeat(asSeat: SeatId | undefined): FiresideClient;
}

/** 把 `/acts/{id}` 风格的路径参数替换掉。 */
export function path(template: string, params: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (_, k: string) => encodeURIComponent(params[k] ?? ""));
}

export function createClient(opts: ClientOptions = {}): FiresideClient {
  const options = { ...opts, baseUrl: opts.baseUrl ?? "/api/v1", timeoutMs: opts.timeoutMs ?? 30_000 };
  const doFetch = opts.fetch ?? ((...a: Parameters<typeof fetch>) => fetch(...a));

  const url = (p: string, query?: Query): string => {
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(query ?? {})) {
      const vs = Array.isArray(v) ? v : [v];
      for (const x of vs) if (x !== undefined && x !== null && x !== "") params.append(k, String(x));
    }
    if (options.asSeat) params.set("as_seat", options.asSeat);
    const qs = params.toString();
    return `${options.baseUrl}${p}${qs ? `?${qs}` : ""}`;
  };

  const authHeaders = (): Record<string, string> => (options.token ? { Authorization: `Bearer ${options.token}` } : {});

  async function send(method: string, p: string, init: RequestInit_ & { rawBody?: BodyInit } = {}): Promise<Response> {
    const ctrl = new AbortController();
    // 用对象承载标记：catch 分支在 await 之后读取，避免控制流分析把它收窄成恒为 false。
    const timeout = { hit: false };
    const timer = setTimeout(() => {
      timeout.hit = true;
      ctrl.abort();
    }, options.timeoutMs);
    const onAbort = () => { ctrl.abort(); };
    init.signal?.addEventListener("abort", onAbort);
    const headers: Record<string, string> = {
      Accept: "application/json, application/problem+json",
      ...authHeaders(),
      ...init.headers,
    };
    let body: BodyInit | undefined = init.rawBody;
    if (init.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(init.body);
    }
    try {
      return await doFetch(url(p, init.query), { method, headers, body, signal: ctrl.signal });
    } catch (e) {
      if (timeout.hit) throw new ApiError({ code: "C_TIMEOUT", status: 0 });
      if (init.signal?.aborted) throw e;
      throw new ApiError({ code: "C_NETWORK", status: 0, detail: e instanceof Error ? e.message : undefined });
    } finally {
      clearTimeout(timer);
      init.signal?.removeEventListener("abort", onAbort);
    }
  }

  async function json<T>(res: Response): Promise<T> {
    if (!res.ok) throw await errorFromResponse(res);
    if (res.status === 204) return undefined as T;
    const text = await res.text();
    if (!text) return undefined as T;
    try {
      return JSON.parse(text) as T;
    } catch {
      throw new ApiError({ code: "C_PARSE", status: res.status });
    }
  }

  const call =
    (method: string) =>
    async <T>(p: string, init?: RequestInit_): Promise<T> =>
      json<T>(await send(method, p, init));

  const client: FiresideClient = {
    typed: createTypedClient(options),
    options,
    GET: call("GET"),
    POST: call("POST"),
    PUT: call("PUT"),
    PATCH: call("PATCH"),
    DELETE: call("DELETE"),
    async upload<T>(p: string, file: Blob, fields?: Record<string, string>, init?: { signal?: AbortSignal; fileField?: string }) {
      const fd = new FormData();
      fd.append(init?.fileField ?? "file", file);
      for (const [k, v] of Object.entries(fields ?? {})) if (v !== "") fd.append(k, v);
      return json<T>(await send("POST", p, { rawBody: fd, signal: init?.signal }));
    },
    async blob(p: string, init?: { signal?: AbortSignal; query?: Query }) {
      const res = await send("GET", p, { signal: init?.signal, query: init?.query, headers: { Accept: "*/*" } });
      if (!res.ok) throw await errorFromResponse(res);
      return res.blob();
    },
    url,
    authHeaders,
    withAsSeat: (asSeat) => createClient({ ...opts, asSeat }),
  };
  return client;
}
