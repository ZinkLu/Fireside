import assert from "node:assert/strict";
import { test } from "node:test";
import { createMediaCache } from "./mediaCache.ts";

test("simultaneous previews share a download and retain active URLs", async () => {
  const cache = createMediaCache(1), blob = new Blob(["image"]); let calls = 0;

  const fetcher = async () => {
    calls++;

    return blob;
  };

  const a = cache.acquire("seat-a:media", fetcher), b = cache.acquire("seat-a:media", fetcher);
  assert.equal(await a.promise, await b.promise); assert.equal(calls, 1);
  a.release(); assert.equal(cache.size(), 1); b.release(); cache.clear();
});

test("LRU bounds idle resources, and a new identity has separate bytes", async () => {
  const cache = createMediaCache(2, 8); let calls = 0;

  for (const key of ["owner:x", "seat:x", "seat:y"]) {
    const lease = cache.acquire(key, async () => {
      calls++;

      return new Blob(["1234"]);
    });

    await lease.promise;
    lease.release();
  }

  assert.equal(calls, 3); assert.equal(cache.size(), 2); cache.clear(); assert.equal(cache.size(), 0);
});

test("an unmounted pending request aborts and cannot enter the URL cache", async () => {
  const cache = createMediaCache(); let abort = false;
  const lease = cache.acquire("pending", (signal) => new Promise((resolve, reject) => { signal.addEventListener("abort", () => { abort = true; reject(new DOMException("Aborted", "AbortError")); }); }));
  lease.release(); await assert.rejects(lease.promise); assert.equal(abort, true); assert.equal(cache.size(), 0);
});
