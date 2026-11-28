"use client";

import { animate, motion, useInView, useReducedMotion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { groupColor, Product } from "@/lib/api";

export function ProductArt({ product, size = "md" }: { product: Product; size?: "sm" | "md" | "lg" }) {
  const color = groupColor(product.category.group);
  const dims = size === "sm" ? "h-12 w-12 text-2xl rounded-xl" : size === "lg" ? "h-56 text-8xl rounded-3xl" : "h-36 text-6xl rounded-2xl";
  return (
    <div
      aria-hidden
      className={`relative flex items-center justify-center overflow-hidden ${dims}`}
      style={{
        // --tile is set by the monochrome app theme; elsewhere the tile takes its category tint.
        background: `var(--tile, radial-gradient(120% 90% at 30% 20%, color-mix(in srgb, ${color} 22%, var(--surface)), color-mix(in srgb, ${color} 8%, var(--surface-2))))`,
      }}
    >
      <span className="drop-shadow-sm" style={{ filter: "saturate(1.1)" }}>{product.image}</span>
    </div>
  );
}

export function Counter({ value, prefix = "", decimals = 0, className = "" }: { value: number; prefix?: string; decimals?: number; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const inView = useInView(ref, { once: true, margin: "-10% 0px" });
  const reduce = useReducedMotion();
  const [animated, setShown] = useState(0);
  const shown = reduce ? value : animated;
  useEffect(() => {
    if (!inView || reduce) return;
    const controls = animate(0, value, { duration: 1.2, ease: [0.16, 1, 0.3, 1], onUpdate: setShown });
    return () => controls.stop();
  }, [inView, value, reduce]);
  return (
    <span ref={ref} className={`num ${className}`}>
      {prefix}
      {shown.toLocaleString("en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}
    </span>
  );
}

export function Reveal({ children, delay = 0, className = "", y = 24 }: { children: React.ReactNode; delay?: number; className?: string; y?: number }) {
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-8% 0px" }}
      transition={{ duration: 0.7, delay, ease: [0.16, 1, 0.3, 1] }}
    >
      {children}
    </motion.div>
  );
}

export function StaggerText({ text, className = "" }: { text: string; className?: string }) {
  const words = text.split(" ");
  return (
    <motion.span
      className={className}
      initial="hidden"
      whileInView="show"
      viewport={{ once: true }}
      variants={{ show: { transition: { staggerChildren: 0.06 } } }}
      aria-label={text}
    >
      {words.map((w, i) => (
        <span key={i} aria-hidden>
          <motion.span
            className="inline-block"
            variants={{ hidden: { opacity: 0, y: "0.4em" }, show: { opacity: 1, y: 0, transition: { duration: 0.6, ease: [0.16, 1, 0.3, 1] } } }}
          >
            {w}
          </motion.span>
          {i < words.length - 1 ? " " : null}
        </span>
      ))}
    </motion.span>
  );
}

export function ConfidenceBar({ value, dark = false }: { value: number; dark?: boolean }) {
  const pct = Math.round(value * 100);
  const color = value >= 0.75 ? "var(--ok)" : value >= 0.5 ? "var(--warn)" : "var(--bad)";
  return (
    <div className="flex items-center gap-2" title={`Confidence ${pct}%`}>
      <div className={`h-1.5 w-20 overflow-hidden rounded-full ${dark ? "bg-chapter-fill" : "bg-track"}`}>
        <motion.div className="h-full rounded-full" style={{ background: color }} initial={{ width: 0 }}
          whileInView={{ width: `${pct}%` }} viewport={{ once: true }} transition={{ duration: 0.9 }} />
      </div>
      <span className="num text-xs opacity-70">{pct}%</span>
    </div>
  );
}

const CLASS_STYLES: Record<string, { label: string; color: string }> = {
  confirmed: { label: "Confirmed recurring", color: "var(--ok)" },
  likely: { label: "Likely recurring", color: "var(--warn)" },
  uncertain: { label: "Uncertain", color: "var(--muted)" },
  one_time: { label: "One-time", color: "var(--muted)" },
};

export function ClassBadge({ value }: { value: string }) {
  const s = CLASS_STYLES[value] ?? CLASS_STYLES.uncertain;
  return (
    <span className="chip" style={{ color: s.color, borderColor: `color-mix(in srgb, ${s.color} 35%, transparent)` }}>
      <span className="h-1.5 w-1.5 rounded-full" style={{ background: s.color }} />
      {s.label}
    </span>
  );
}

export function GroupDot({ group }: { group: string }) {
  return <span className="inline-block h-2 w-2 rounded-full" style={{ background: groupColor(group) }} />;
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <div className="rounded-2xl border border-dashed border-line-strong p-6 text-center text-sm text-muted">{children}</div>;
}

export function Stars({ rating }: { rating: number }) {
  return (
    <span className="num text-xs text-ink-2">
      ★ {rating.toFixed(1)}
    </span>
  );
}
