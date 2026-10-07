import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

registerHooks({ resolve(specifier, context, nextResolve) {
  if (specifier.startsWith("./") && !/\.[a-z]+$/.test(specifier)) return nextResolve(`${specifier}.ts`, context);
  return nextResolve(specifier, context);
} });
const { createTypedClient } = await import("./typedClient.ts");

test("generated requests preserve proxy prefix, encoded parameters and enforced identity", async () => {
  let sent;
  const client = createTypedClient({ baseUrl: "http://localhost/proxy/api/v1", token: "guest", asSeat: "seat_owner",
    fetch: async (request) => { sent = request; return Response.json({ acts: [] }); },
  });
  const result = await client.GET("/api/v1/channels/{channel_id}/screen", { params: {
    path: { channel_id: "channel/with slash" }, query: { limit_acts: 6, as_seat: "spoofed" },
  } });
  assert.deepEqual(result.data, { acts: [] });
  const url = new URL(sent.url);
  assert.equal(url.pathname, "/proxy/api/v1/channels/channel%2Fwith%20slash/screen");
  assert.equal(url.searchParams.get("as_seat"), "seat_owner");
  assert.equal(url.searchParams.get("limit_acts"), "6");
  assert.equal(sent.headers.get("Authorization"), "Bearer guest");
});

test("generated client preserves structured server errors", async () => {
  const client = createTypedClient({ fetch: async () => Response.json({ code: "E_FORBIDDEN", detail: "禁止访问" }, { status: 403 }) });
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
