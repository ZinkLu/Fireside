import assert from "node:assert/strict";
import { test } from "node:test";
import { uploadTransport } from "./upload.ts";

function upload(status = 201) {
  let started;
  const sent = new Promise(resolve => { started = resolve; });

  const xhr = { upload: {}, headers: {}, status, responseText: '{"id":"media"}',
    open(method, url) { this.method = method; this.url = url; },
    setRequestHeader(key, value) { this.headers[key] = value; }, getResponseHeader() { return "application/json"; },
    send(body) { this.body = body; started(); }, abort() { this.onabort(); this.onloadend(); } };

  const progress = [];
  const controller = new AbortController();
  const request = new Request("https://fireside.test/api/v1/worlds/1/media", { method: "POST", body: "image", headers: { Authorization: "Bearer guest" }, signal: controller.signal });

  return { xhr, progress, controller, sent, result: uploadTransport(value => progress.push(value), () => xhr)(request) };
}

test("upload preserves URL, body and credentials while reporting bytes", async () => {
  const { xhr, progress, sent, result } = upload();
  await sent;
  xhr.upload.onprogress({ lengthComputable: true, loaded: 50, total: 100 });
  xhr.onload(); xhr.onloadend();
  assert.equal(xhr.url, "https://fireside.test/api/v1/worlds/1/media");
  assert.equal(xhr.headers.authorization, "Bearer guest");
  assert.equal(await xhr.body.text(), "image");
  assert.deepEqual(await (await result).json(), { id: "media" });
  assert.deepEqual(progress, [0, 50, 100]);
});

test("abort releases the upload and middleware receives server error responses", async () => {
  const active = upload(); await active.sent; active.controller.abort();
  await assert.rejects(active.result, { name: "AbortError" });
  const denied = upload(413); await denied.sent; denied.xhr.onload(); denied.xhr.onloadend();
  assert.equal((await denied.result).status, 413);
});
