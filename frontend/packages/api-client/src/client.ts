import { ApiError, errorFromResponse } from "./errors";
import { createTypedClient } from "./typedClient";
import type { HeaderMap } from "./types";

export type QueryValue = string | number | boolean | null | undefined;

export type Query = Record<string, QueryValue | QueryValue[]>;

export interface ClientOptions {
  baseUrl?: string;
  token?: string;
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
  /** Upload multipart form data. */
  upload<T = unknown>(path: string, file: Blob, fields?: Record<string, string>, init?: { signal?: AbortSignal; fileField?: string }): Promise<T>;
  /** Fetch an authenticated binary response. */
  blob(path: string, init?: { signal?: AbortSignal; query?: Query }): Promise<Blob>;
  /** Build a full URL for downloads. */
  url(path: string, query?: Query): string;
  /** Headers for authenticated requests. */
  authHeaders(): Record<string, string>;
}

/** Substitute named path parameters. */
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

    const qs = params.toString();

    return `${options.baseUrl}${p}${qs ? `?${qs}` : ""}`;
  };

  const authHeaders = (): Record<string, string> => (options.token ? { Authorization: `Bearer ${options.token}` } : {});

  async function send(method: string, p: string, init: RequestInit_ & { rawBody?: BodyInit } = {}): Promise<Response> {
    const ctrl = new AbortController();
    // A mutable marker survives await and distinguishes the timeout from caller cancellation.
    const timeout = { hit: false };

    const timer = setTimeout(() => {
      timeout.hit = true;
      ctrl.abort();
    }, options.timeoutMs);

    const onAbort = () => { ctrl.abort(); };

    init.signal?.addEventListener("abort", onAbort);

    const headers: HeaderMap = {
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

    if (res.status === 204) {
      // SAFETY: A 204 carries no body; call sites for endpoints that answer 204 instantiate T
      // with a generated response type that admits an absent body, so undefined is that value.
      return undefined as T;
    }

    const text = await res.text();

    if (!text) {
      // SAFETY: An empty body is the server's "no content" representation for endpoints whose
      // generated response type admits an absent body, the same contract as the 204 case above.
      return undefined as T;
    }

    try {
      // SAFETY: json<T> is this package's HTTP decoding boundary; every call site fixes T with
      // the generated response schema for its path, and text is that schema's JSON payload.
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
  };

  return client;
}
