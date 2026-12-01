import type { ReactNode } from "react";
import { cx } from "./cx";
import { TONE_CLASS, type Tone } from "./shared";

interface NoticeProps {
  tone?: Tone;
  title?: string;
  children?: ReactNode;
}

/** A message about the state of the system or of an action. */
export function Notice({ tone = "info", title, children }: NoticeProps) {
  const t = TONE_CLASS[tone];
  return (
    <div
      role={tone === "danger" || tone === "warn" ? "alert" : "status"}
      className={cx("rounded-md border px-3 py-2 text-sm", t.fill, t.edge)}
    >
      {title ? <p className={cx("m-0 font-semibold", t.text)}>{title}</p> : null}
      {children ? <div className="text-text">{children}</div> : null}
    </div>
  );
}
