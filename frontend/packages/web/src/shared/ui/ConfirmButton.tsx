import { Button, Dialog, type ButtonProps } from "@fireside/ui";
import { useState } from "react";

interface ConfirmButtonProps extends Omit<ButtonProps, "onClick"> {
  confirmation: string;
  onConfirm: () => void;
  confirmedLabel?: string;
  /** Removing or withdrawing work: the final action uses the danger treatment. */
  danger?: boolean;
}

/** A consistent keyboard-accessible confirmation for changes that replace existing work. */
export function ConfirmButton({ confirmation, onConfirm, confirmedLabel = "确认继续", danger = false, children, ...props }: ConfirmButtonProps) {
  const [open, setOpen] = useState(false);
  return <>
    <Button {...props} onClick={() => { setOpen(true); }}>{children}</Button>
    <Dialog open={open} onClose={() => { setOpen(false); }} title={children} footer={<>
      <Button onClick={() => { setOpen(false); }}>取消</Button>
      <Button className={danger ? "button-danger" : "button-primary"} onClick={() => { setOpen(false); onConfirm(); }}>{confirmedLabel}</Button>
    </>}>
      <p>{confirmation}</p>
    </Dialog>
  </>;
}
