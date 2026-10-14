import { useMutation, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { errorText } from "../i18n/errors";
import { useNotify } from "../ui/notice";

export interface ActionOptions<V, R> {
  invalidate?: QueryKey[] | ((res: R, vars: V) => QueryKey[]);
  onSuccess?: (res: R, vars: V) => void | Promise<void>;
  onError?: (e: unknown, vars: V) => boolean | undefined; // 返回 true 表示已处理，不再提示
  successText?: string | ((res: R) => string);
}

/** feature 的写操作：发请求、失效相关键、失败给中文提示。 */
export function useAction<V = void, R = unknown>(fn: (vars: V) => Promise<R>, opts: ActionOptions<V, R> = {}) {
  const qc = useQueryClient();
  const notify = useNotify();
  return useMutation<R, unknown, V>({
    mutationFn: fn,
    onSuccess: async (res, vars) => {
      const keys = typeof opts.invalidate === "function" ? opts.invalidate(res, vars) : opts.invalidate ?? [];
      keys.forEach((k) => void qc.invalidateQueries({ queryKey: k }));
      if (opts.successText) notify(typeof opts.successText === "function" ? opts.successText(res) : opts.successText, "success");
      await opts.onSuccess?.(res, vars);
    },
    onError: (e, vars) => {
      if (opts.onError?.(e, vars)) return;
      notify(errorText(e), "danger");
    },
  });
}
