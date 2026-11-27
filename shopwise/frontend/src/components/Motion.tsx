"use client";

import { MotionConfig } from "framer-motion";

// Respects the operating system's reduced-motion preference everywhere.
export default function Motion({ children }: { children: React.ReactNode }) {
  return <MotionConfig reducedMotion="user">{children}</MotionConfig>;
}
