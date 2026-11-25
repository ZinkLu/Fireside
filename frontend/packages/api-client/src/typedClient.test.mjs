import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

registerHooks({ resolve(specifier, context, nextResolve) {
  if (specifier.startsWith("./") && !/\.[a-z]+$/.test(specifier)) return nextResolve(`${specifier}.ts`, context);

  return nextResolve(specifier, context);
} });

const { createTypedClient } = await import("./typedClient.ts");

test("generated requests preserve proxy prefix, encoded parameters and token", async () => {
  let sent;

  const client = createTypedClient({ baseUrl: "http://localhost/proxy/api/v1", token: "guest",
    fetch: async (request) => {
      sent = request;

      return Response.json({ events: [], has_more: false });
    },
  });

  const result = await client.GET("/api/v1/games/{game_id}/events", { params: {
    path: { game_id: "game/with slash" }, query: { limit: 6 },
  } });

  assert.deepEqual(result.data, { events: [], has_more: false });
  const url = new URL(sent.url);
  assert.equal(url.pathname, "/proxy/api/v1/games/game%2Fwith%20slash/events");
  assert.equal(url.searchParams.get("limit"), "6");
  assert.equal(sent.headers.get("Authorization"), "Bearer guest");
});

test("generated client preserves structured server errors", async () => {
  const client = createTypedClient({ fetch: async () => Response.json({ code: "E_FORBIDDEN", detail: "Access denied" }, { status: 403 }) });
  await assert.rejects(client.GET("/api/v1/health"), { code: "E_FORBIDDEN", status: 403 });
});

test("generated client distinguishes network errors and caller cancellation", async () => {
  const offline = createTypedClient({ fetch: async () => { throw new TypeError("offline"); } });
  await assert.rejects(offline.GET("/api/v1/health"), { code: "C_NETWORK" });
  const abort = new AbortController();
  abort.abort();
  const cancelled = createTypedClient({ fetch: async (request) => { request.signal.throwIfAborted(); } });
  await assert.rejects(cancelled.GET("/api/v1/health", { signal: abort.signal }), { name: "AbortError" });
});
