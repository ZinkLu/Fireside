import { Button, Dialog } from "@fireside/ui";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ConfirmationContext, type Confirmation } from "./confirmation";

interface Request extends Confirmation { resolve: (result: boolean) => void }
export function ConfirmationProvider({ children }: { children: ReactNode }) {
  const [requests, setRequests] = useState<Request[]>([]);
  const pending = useRef(new Set<Request>());
  const confirm = useCallback((value: Confirmation) => new Promise<boolean>((resolve) => {
    const request = { ...value, resolve };
    pending.current.add(request);
    setRequests((current) => [...current, request]);
  }), []);
  useEffect(() => {
    const items = pending.current;
    return () => { for (const item of items) item.resolve(false); items.clear(); };
  }, []);
  const active = requests.at(0);
  const answer = (result: boolean) => {
    if (!active) return;
    active.resolve(result);
    pending.current.delete(active);
    setRequests((current) => current.slice(1));
  };
  return <ConfirmationContext value={confirm}>{children}<Dialog open={Boolean(active)} title={active?.title} onClose={() => { answer(false); }} footer={<><Button onClick={() => { answer(false); }}>取消</Button><Button className="button-primary" onClick={() => { answer(true); }}>{active?.confirmLabel ?? "确认继续"}</Button></>}><p>{active?.message}</p></Dialog></ConfirmationContext>;
}
