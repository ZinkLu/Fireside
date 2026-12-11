import { useState, useSyncExternalStore } from "react";

/** Observable snapshot for controls driven by both an external input stream and user gestures. */
export function useSnapshotState<T>(initial: () => T): [T, (change: (previous: T) => T) => void] {
  const [store] = useState(() => {
    let snapshot = initial();
    const listeners = new Set<() => void>();

    return {
      read: () => snapshot,
      subscribe: (listener: () => void) => {
        listeners.add(listener);

        return () => { listeners.delete(listener); };
      },
      update: (change: (previous: T) => T) => {
        const next = change(snapshot);

        if (Object.is(snapshot, next)) return;
        snapshot = next;
        listeners.forEach(listener => { listener(); });
      },
    };
  });

  const snapshot = useSyncExternalStore(store.subscribe, store.read, store.read);

  return [snapshot, store.update];
}
