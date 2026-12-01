/** The semantic vocabulary every primitive shares. Views pass these; they never pass a class. */
export type Tone = "neutral" | "info" | "ok" | "warn" | "danger";

export type Gap = "none" | "xs" | "sm" | "md" | "lg";

export type Density = "compact" | "regular";

export const GAP_CLASS: Record<Gap, string> = {
  none: "gap-0",
  xs: "gap-1",
  sm: "gap-2",
  md: "gap-4",
  lg: "gap-6",
};

interface ToneClasses {
  /** Text in the tone's colour. */
  text: string;
  /** A tint of the colour, for a background behind text. */
  fill: string;
  /** The solid colour, for a dot. */
  solid: string;
  /** A border in the colour. */
  edge: string;
}

export const TONE_CLASS: Record<Tone, ToneClasses> = {
  neutral: { text: "text-muted", fill: "bg-raised", solid: "bg-muted", edge: "border-border" },
  info: { text: "text-accent", fill: "bg-accent/15", solid: "bg-accent", edge: "border-accent" },
  ok: { text: "text-ok", fill: "bg-ok/15", solid: "bg-ok", edge: "border-ok" },
  warn: { text: "text-warn", fill: "bg-warn/15", solid: "bg-warn", edge: "border-warn" },
  danger: { text: "text-danger", fill: "bg-danger/15", solid: "bg-danger", edge: "border-danger" },
};
