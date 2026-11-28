// Split-background compositions where large headlines cross the boundary.
//
// <Split> paints ONE background across the whole composition (a hard-stop gradient on desktop), so
// its children are not boxed into a column. <CrossHeading> spans both columns; both halves share the
// theme's polarity (light panels in light mode, blue in dark mode), so it is one plain text colour.
//
// On phones (< lg) the composition stacks: each <SplitCell> paints its own side's background and
// text colour, and the heading sits on the left side's colour without blending.

type Tone = "white" | "off-white" | "black";

// Every tone now sits on the one continuous page background (no split halves, no background blocks): the
// composition keeps only its two-column layout. "black" still marks a chapter for `.night` component styles.
const TONE: Record<Tone, { bg: string; ink: string; dark: boolean }> = {
  white: { bg: "transparent", ink: "var(--ink)", dark: false },
  "off-white": { bg: "transparent", ink: "var(--ink)", dark: false },
  black: { bg: "transparent", ink: "var(--ink)", dark: true },
};

export function Split({ left, right, at = 50, className = "", children }: {
  left: Tone; right: Tone; at?: number; className?: string; children: React.ReactNode;
}) {
  const style = {
    "--split": `${at}%`,
    "--split-left": TONE[left].bg, "--split-left-ink": TONE[left].ink,
    "--split-right": TONE[right].bg, "--split-right-ink": TONE[right].ink,
    "--split-cols": `${at}fr ${100 - at}fr`,
  } as React.CSSProperties;
  return <div className={`split ${className}`} style={style}>{children}</div>;
}

/** One side of a split. On a black side the white-on-black component styles (`.night`: buttons, chips…) switch on;
 *  pass `dark={false}` when the side only holds white cards, which keep black text. */
export function SplitCell({ side, tone, dark, className = "", children }: {
  side: "left" | "right"; tone: Tone; dark?: boolean; className?: string; children: React.ReactNode;
}) {
  return <div className={`split-cell-${side} ${(dark ?? TONE[tone].dark) ? "night" : ""} ${className}`}>{children}</div>;
}

/** A headline that runs across both halves, dark over light and light over dark. */
export function CrossHeading({ tone, className = "", children }: { tone: Tone; className?: string; children: React.ReactNode }) {
  // `tone` is the left side's tone: on phones the heading sits on it without blending.
  return <div className={`split-cell-left cross-heading ${TONE[tone].dark ? "night" : ""} ${className}`}>{children}</div>;
}
