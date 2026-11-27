"use client";

import { useSyncExternalStore } from "react";

export const EASE_OUT = [0.23, 1, 0.32, 1] as const;

// Reads the OS reduce-motion setting after hydration, so the server and the first
// client render agree (framer-motion's useReducedMotion differs between them).
const query = "(prefers-reduced-motion: reduce)";
function subscribe(cb: () => void) {
  const mq = window.matchMedia(query);
  mq.addEventListener("change", cb);
  return () => mq.removeEventListener("change", cb);
}
export function usePrefersReducedMotion() {
  return useSyncExternalStore(subscribe, () => window.matchMedia(query).matches, () => false);
}
