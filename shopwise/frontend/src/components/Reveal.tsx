"use client";

import { motion } from "framer-motion";
import { EASE_OUT } from "@/lib/motion";

export { EASE_OUT };

// Fades and lifts content in the first time it scrolls into view.
// MotionConfig reducedMotion="user" drops the movement and keeps the fade.
export default function Reveal({ children, delay = 0, y = 24, className, as = "div" }: {
  children: React.ReactNode; delay?: number; y?: number; className?: string; as?: "div" | "section" | "aside";
}) {
  const Tag = motion[as];
  return (
    <Tag className={className}
      initial={{ opacity: 0, transform: `translateY(${y}px)` }}
      whileInView={{ opacity: 1, transform: "translateY(0px)" }}
      viewport={{ once: true, amount: 0.2 }}
      transition={{ duration: 0.7, ease: EASE_OUT, delay }}>
      {children}
    </Tag>
  );
}
