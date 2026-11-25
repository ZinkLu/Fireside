import { createContext, useContext } from "react";

export interface Confirmation { title: string; message: string; confirmLabel?: string }

export const ConfirmationContext = createContext<((value: Confirmation) => Promise<boolean>) | null>(null);

export function useConfirmation() {
  const confirm = useContext(ConfirmationContext);

  if (!confirm) throw new Error("useConfirmation requires ConfirmationProvider");

  return confirm;
}
