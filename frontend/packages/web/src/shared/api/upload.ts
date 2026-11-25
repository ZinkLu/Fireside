import type { FiresideClient } from "@fireside/api-client";

export class UploadFailure extends Error {
  code: string;
  status: number;
  constructor(code: string, status: number) { super(code); this.code = code; this.status = status; }
}

/** An error response body carrying the server's machine-readable problem code. */
interface FailureBody { code: string }

// Local guard: node --test imports this module directly, so no runtime imports are allowed.
function isFailureBody(value: unknown): value is FailureBody {
  return value !== null && typeof value === "object" && "code" in value && typeof value.code === "string";
}

/** XHR provides upload progress while preserving the same URL, seat and credentials as REST. */
export function uploadWithProgress<T>(client: FiresideClient, path: string, file: Blob, fields: Record<string, string>, onProgress: (percent: number) => void, signal: AbortSignal, makeRequest = () => new XMLHttpRequest()): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = makeRequest();
    const abort = () => { xhr.abort(); finish(); reject(new DOMException("Aborted", "AbortError")); };
    const finish = () => { signal.removeEventListener("abort", abort); };

    xhr.open("POST", client.url(path));
    xhr.timeout = client.options.timeoutMs;
    xhr.setRequestHeader("Accept", "application/json, application/problem+json");

    for (const [key, value] of Object.entries(client.authHeaders())) xhr.setRequestHeader(key, value);
    xhr.upload.onprogress = (event) => { if (event.lengthComputable && event.total) onProgress(Math.min(99, Math.round(event.loaded / event.total * 100))); };

    xhr.onload = () => {
      finish();

      try {
        const response: unknown = JSON.parse(xhr.responseText);

        if (xhr.status < 200 || xhr.status >= 300) {
          const code = isFailureBody(response) ? response.code : xhr.status === 401 ? "E_AUTH_REQUIRED" : "E_INTERNAL";
          reject(new UploadFailure(code, xhr.status));

          return;
        }

        onProgress(100);
        // SAFETY: `T` is the caller's declared response contract for this endpoint; the parsed JSON body is forwarded unchanged.
        resolve(response as T);
      } catch { reject(new UploadFailure("C_PARSE", xhr.status)); }
    };

    xhr.onerror = () => { finish(); reject(new UploadFailure("C_NETWORK", 0)); };

    xhr.ontimeout = () => { finish(); reject(new UploadFailure("C_TIMEOUT", 0)); };

    xhr.onabort = () => { finish(); reject(new DOMException("Aborted", "AbortError")); };

    signal.addEventListener("abort", abort);

    if (signal.aborted) {
      abort();

      return;
    }

    const body = new FormData(); body.append("file", file);

    for (const [key, value] of Object.entries(fields)) if (value) body.append(key, value);
    onProgress(0); xhr.send(body);
  });
}
