import { useIsMutating, useMutation, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { errorText } from "@/shared/i18n/errors";
import { useNotify } from "@/shared/ui/notice";

export interface ActionOptions<V, R> {
  mutationKey?: QueryKey;
  scope?: { id: string };
  invalidate?: QueryKey[] | ((res: R, vars: V) => QueryKey[]);
  onSuccess?: (res: R, vars: V) => void | Promise<void>;
  onError?: (cause: unknown, vars: V) => boolean | undefined; // Return true if the caller already handled the error.
  successText?: string | ((res: R) => string);
}

/** Invalidate the affected query keys after a successful feature mutation. */
export function useAction<V = void, R = unknown>(fn: (vars: V) => Promise<R>, opts: ActionOptions<V, R> = {}) {
  const qc = useQueryClient();
  const notify = useNotify();
  const sharedPending = useIsMutating({ mutationKey: opts.mutationKey, exact: true, predicate: () => opts.mutationKey !== undefined });

  const mutation = useMutation<R, unknown, V>({
    mutationKey: opts.mutationKey,
    scope: opts.scope,
    mutationFn: fn,
    onSuccess: async (res, vars) => {
      const keys = opts.invalidate instanceof Function ? opts.invalidate(res, vars) : opts.invalidate ?? [];
      keys.forEach((k) => void qc.invalidateQueries({ queryKey: k }));

      if (opts.successText) notify(opts.successText instanceof Function ? opts.successText(res) : opts.successText, "success");
      await opts.onSuccess?.(res, vars);
    },
    onError: (cause, vars) => {
      if (opts.onError?.(cause, vars)) return;
      notify(errorText(cause), "danger");
    },
  });

  // Keep isPending as TanStack’s local discriminant: a remounted observer has no variables.
  return { ...mutation, isWorking: mutation.isPending || Boolean(opts.mutationKey && sharedPending) };
}
