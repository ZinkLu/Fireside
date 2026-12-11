import { ApiError } from "@fireside/api-client";

/** Non-success responses have already gone through the typed client's error middleware. */
export async function responseData<T>(request: Promise<{ data?: T; response: Response }>): Promise<T> {
  const { data, response } = await request;

  if (data === undefined) throw new ApiError({ code: "C_PARSE", status: response.status });

  return data;
}

export function fileForm(file: File, fields: Record<string, string | undefined> = {}): FormData {
  const form = new FormData();
  form.append("file", file);

  for (const [key, value] of Object.entries(fields)) if (value) form.append(key, value);

  return form;
}
