import createOpenApiClient from "openapi-fetch";
import type { ClientOptions } from "./client";
import { ApiError, errorFromResponse } from "./errors";
import type { paths } from "./generated";

/** Schema-generated paths, bodies, parameters and responses with the shared view scope. */
export function createTypedClient(options: ClientOptions = {}) {
  const origin = typeof location === "undefined" ? "http://localhost" : location.origin;
  const base = new URL(options.baseUrl ?? "/api/v1", origin).href.replace(/\/api\/v1\/?$/, "");
  const client = createOpenApiClient<paths>({ baseUrl: base, fetch: options.fetch });
  client.use({
    onRequest({ request }) {
      const url = new URL(request.url);
      if (options.asSeat) url.searchParams.set("as_seat", options.asSeat);
      const scoped = new Request(url, request);
      if (options.token) scoped.headers.set("Authorization", `Bearer ${options.token}`);
      return new Request(scoped, {
        signal: AbortSignal.any([request.signal, AbortSignal.timeout(options.timeoutMs ?? 30_000)]),
      });
    },
    async onResponse({ response }) {
      if (!response.ok) throw await errorFromResponse(response);
    },
    onError({ request, error }) {
      if (request.signal.aborted) {
        if (request.signal.reason instanceof DOMException && request.signal.reason.name === "TimeoutError") {
          return new ApiError({ code: "C_TIMEOUT", status: 0 });
        }
        return error instanceof Error ? error : new DOMException("Aborted", "AbortError");
      }
      return new ApiError({ code: "C_NETWORK", status: 0, detail: error instanceof Error ? error.message : undefined });
    },
  });
  return client;
}
