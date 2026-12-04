import * as Dialog from "@radix-ui/react-dialog";
import * as Tooltip from "@radix-ui/react-tooltip";
import clsx from "clsx";
import { X, Check, AlertTriangle, Info } from "lucide-react";
import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { logMetric } from "../lib/metrics";

export function cx(...args: Array<string | false | null | undefined>): string {
  return clsx(args);
}

type ButtonVariant = "default" | "primary" | "danger" | "ghost";
export function Button({
  variant = "default",
  size = "md",
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: "sm" | "md";
}) {
  return (
    <button
      className={cx(
        "btn",
        variant === "primary" && "btn-primary",
        variant === "danger" && "btn-danger",
        variant === "ghost" && "btn-ghost",
        size === "sm" && "btn-sm",
        className,
      )}
      {...props}
    />
  );
}

type Tone = "plain" | "red" | "amber" | "green" | "purple" | "blue" | "teal";
export function Badge({
  tone = "plain",
  children,
  title,
}: {
  tone?: Tone;
  children: React.ReactNode;
  title?: string;
}) {
  return (
    <span className={cx("badge", tone !== "plain" && "badge-" + tone)} title={title}>
      {children}
    </span>
  );
}

export function Chip({
  active,
  onClick,
  children,
  title,
}: {
  active?: boolean;
  onClick?: () => void;
  children: React.ReactNode;
  title?: string;
}) {
  return (
    <button type="button" className="chip" data-active={active ? "true" : "false"}
      onClick={onClick} title={title}>
      {children}
    </button>
  );
}

export function Tip({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <Tooltip.Root delayDuration={250}>
      <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          sideOffset={6}
          className="tooltip-content z-50 max-w-xs rounded-md px-2.5 py-1.5 text-[11px] shadow-lg"
        >
          {label}
          <Tooltip.Arrow className="tooltip-arrow" />
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-[12px] text-[var(--text-secondary)]">
      <span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-[var(--control-border)] border-t-transparent" />
      {label}
    </span>
  );
}

export function ProgressBar({ value }: { value: number }) {
  const pct = Math.max(0, Math.min(1, value)) * 100;
  return (
    <div className="progress" role="progressbar" aria-valuenow={Math.round(pct)}
      aria-valuemin={0} aria-valuemax={100}>
      <div style={{ width: pct + "%" }} />
    </div>
  );
}

export function EmptyState({ text }: { text: string }) {
  return <div className="p-6 text-center text-[12px] text-[var(--text-muted)]">{text}</div>;
}

export function Modal({
  open,
  onOpenChange,
  title,
  children,
  footer,
  width,
  kind = "user",
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  width?: number;
  /** 注意力埋点口径：冲突/不可逆模态不计入打断；user 为人工主动打开，system 为系统主动弹出。 */
  kind?: "user" | "system" | "conflict";
}) {
  useEffect(() => {
    // 每次打开记录一次分类样本：人工主动打开的模态不是「打断」（0），系统主动弹出才是（1）。
    if (open && kind !== "conflict") {
      logMetric("modal.nonconflict", kind === "system" ? 1 : 0, { kind, title });
    }
  }, [open, kind, title]);
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="modal-overlay" />
        <Dialog.Content className="modal-panel" style={width ? { width } : undefined}
          aria-describedby={undefined}>
          <div className="mb-3 flex items-center justify-between gap-3">
            <Dialog.Title className="text-[15px] font-semibold">{title}</Dialog.Title>
            <Dialog.Close asChild>
              <button className="btn btn-ghost btn-sm" aria-label="关闭"><X size={14} /></button>
            </Dialog.Close>
          </div>
          {children}
          {footer ? <div className="mt-4 flex items-center justify-end gap-2">{footer}</div> : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function Drawer({
  open,
  onOpenChange,
  title,
  children,
  footer,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="drawer-overlay" />
        <Dialog.Content className="drawer-panel" aria-describedby={undefined}>
          <div className="flex items-center justify-between border-b border-[var(--line)] px-4 py-3">
            <Dialog.Title className="text-[13px] font-semibold">{title}</Dialog.Title>
            <Dialog.Close asChild>
              <button className="btn btn-ghost btn-sm" aria-label="关闭"><X size={14} /></button>
            </Dialog.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-auto scroll-thin">{children}</div>
          {footer ? <div className="border-t border-[var(--line)] p-3">{footer}</div> : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export interface ToastItem {
  id: number;
  kind: "info" | "ok" | "error";
  text: string;
}

interface ToastCtxValue {
  push: (text: string, kind?: "info" | "ok" | "error") => void;
}

const ToastCtx = createContext<ToastCtxValue>({ push: () => undefined });

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const push = useCallback((text: string, kind: "info" | "ok" | "error" = "info") => {
    const id = Date.now() + Math.floor(Math.random() * 1000);
    setItems((current) => [...current, { id, kind, text }]);
    window.setTimeout(() => {
      setItems((current) => current.filter((item) => item.id !== id));
    }, 3200);
  }, []);
  const value = useMemo(() => ({ push }), [push]);
  return (
    <ToastCtx.Provider value={value}>
      {children}
      <div className="toast-wrap" aria-live="polite">
        {items.map((item) => (
          <div key={item.id} className={cx("toast", item.kind === "error" && "toast-error")}>
            <span className="inline-flex items-center gap-1.5">
              {item.kind === "ok" ? <Check size={12} /> : item.kind === "error" ? <AlertTriangle size={12} /> : <Info size={12} />}
              {item.text}
            </span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export function useToast() {
  return useContext(ToastCtx);
}

export function TooltipProvider({ children }: { children: React.ReactNode }) {
  return <Tooltip.Provider delayDuration={300}>{children}</Tooltip.Provider>;
}

export function SectionTitle({ children, extra }: { children: React.ReactNode; extra?: React.ReactNode }) {
  return (
    <div className="mb-2 flex items-center justify-between gap-2">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">{children}</div>
      {extra}
    </div>
  );
}
