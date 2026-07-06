"use client";

import { useEffect, useRef } from "react";

/**
 * Design-system confirmation modal (replaces window.confirm).
 * Closes on Escape, clicking the backdrop, or Cancel.
 */
export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = "Delete",
  busy = false,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onCancel();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onCancel]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/50 p-4"
      onMouseDown={(e) => {
        if (panelRef.current && !panelRef.current.contains(e.target as Node)) {
          onCancel();
        }
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        className="w-full max-w-md rounded-md border-2 border-black dark:border-white bg-white dark:bg-neutral-950 p-6 shadow-2xl"
      >
        <h2 className="font-display text-xl font-bold text-black dark:text-white">
          {title}
        </h2>
        <p className="mt-2 text-[15px] leading-relaxed text-neutral-600 dark:text-neutral-300">
          {message}
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={onCancel}
            disabled={busy}
            className="inline-flex h-9 items-center rounded-full border border-neutral-300 dark:border-neutral-700 px-4 text-sm leading-none text-neutral-700 dark:text-neutral-300 transition-colors hover:border-black dark:hover:border-white disabled:opacity-40"
          >
            Cancel
          </button>
          <button
            onClick={onConfirm}
            disabled={busy}
            className="inline-flex h-9 items-center rounded-full bg-rose-600 px-4 text-sm font-medium leading-none text-white transition-colors hover:bg-rose-500 disabled:opacity-40"
          >
            {busy ? "Deleting…" : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
