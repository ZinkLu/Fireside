/** Use XHR for byte progress on a request already serialized and authenticated by openapi-fetch. */
export function uploadTransport(onProgress: (percent: number) => void, makeRequest = () => new XMLHttpRequest()) {
  return async (request: Request): Promise<Response> => {
    const body = await request.blob();
    request.signal.throwIfAborted();

    return new Promise((resolve, reject) => {
      const xhr = makeRequest();
      const abort = () => { xhr.abort(); };

      xhr.open(request.method, request.url);
      request.headers.forEach((value, key) => { xhr.setRequestHeader(key, value); });
      xhr.upload.onprogress = event => {
        if (event.lengthComputable && event.total) onProgress(Math.min(99, Math.round(event.loaded * 100 / event.total)));
      };

      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) onProgress(100);
        resolve(new Response(xhr.responseText, { status: xhr.status, headers: { "Content-Type": xhr.getResponseHeader("Content-Type") ?? "application/json" } }));
      };

      xhr.onabort = () => { reject(new DOMException("Aborted", "AbortError")); };

      xhr.onerror = () => { reject(new TypeError("Upload failed")); };

      xhr.onloadend = () => { request.signal.removeEventListener("abort", abort); };

      request.signal.addEventListener("abort", abort, { once: true });
      onProgress(0);
      xhr.send(body);
    });
  };
}
