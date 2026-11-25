import assert from "node:assert/strict";
import { test } from "node:test";
import { uploadWithProgress } from "./upload.ts";

function request() { return { upload: {}, headers: {}, status: 201, responseText: '{"id":"media"}', open(method, url) { this.method = method; this.url = url; }, setRequestHeader(k, v) { this.headers[k] = v; }, send(body) { this.body = body; }, abort() { this.onabort?.(); } }; }

const client = { options: { timeoutMs: 5000 }, url: (path) => `/api${path}?as_seat=seat`, authHeaders: () => ({ Authorization: "Bearer session" }) };

test("upload tracks bytes and preserves authenticated seat request", async () => {
  const xhr = request(), progress = [], controller = new AbortController();
  const promise = uploadWithProgress(client, "/media", new Blob(["x"]), { title: "Portrait" }, (value) => progress.push(value), controller.signal, () => xhr);
  xhr.upload.onprogress({ lengthComputable: true, loaded: 50, total: 100 }); xhr.onload();
  assert.deepEqual(await promise, { id: "media" }); assert.deepEqual(progress, [0, 50, 100]);
  assert.equal(xhr.url, "/api/media?as_seat=seat"); assert.equal(xhr.headers.Authorization, "Bearer session"); assert.equal(xhr.body.get("title"), "Portrait");
});

test("closing an upload aborts it, and server errors retain their code", async () => {
  const xhr = request(), controller = new AbortController();
  const promise = uploadWithProgress(client, "/media", new Blob(), {}, () => {}, controller.signal, () => xhr);
  controller.abort(); await assert.rejects(promise, { name: "AbortError" });
  const denied = request(); denied.status = 413; denied.responseText = '{"code":"E_PAYLOAD_TOO_LARGE"}';
  const failure = uploadWithProgress(client, "/media", new Blob(), {}, () => {}, new AbortController().signal, () => denied);
  denied.onload(); await assert.rejects(failure, { code: "E_PAYLOAD_TOO_LARGE", status: 413 });
});
