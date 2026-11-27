"use client";

// Present only inside the ShopWise desktop app (see desktop/src/web-preload.cjs). In a normal
// browser `window.shopwiseDesktop` is undefined and the web screen assistant is used instead.

import { useEffect, useState, useSyncExternalStore } from "react";
import { customerId, sessionId } from "@/lib/api";

export type AssistantState = {
  running: boolean;
  panelOpen: boolean;
  status: string;
  onboarded: boolean;
  permission: string;
  platform: string;
};

type DesktopBridge = {
  isDesktop: true;
  platform: string;
  getAssistant: () => Promise<AssistantState | null>;
  onAssistant: (cb: (s: AssistantState) => void) => () => void;
  startAssistant: (identity: { sessionId: string; customerId: string | null }) => Promise<"onboarding" | "watching" | null>;
  pauseAssistant: () => Promise<void>;
  resumeAssistant: () => Promise<unknown>;
  stopAssistant: () => Promise<void>;
};

declare global {
  interface Window { shopwiseDesktop?: DesktopBridge }
}

const bridge = () => (typeof window === "undefined" ? undefined : window.shopwiseDesktop);
const noop = () => () => {};

/** True inside the desktop app. False on the server and in browsers, so hydration matches. */
export function useIsDesktop() {
  return useSyncExternalStore(noop, () => !!bridge()?.isDesktop, () => false);
}

/** Live assistant state plus the controls, or null outside the desktop app. */
export function useDesktopAssistant() {
  const isDesktop = useIsDesktop();
  const [state, setState] = useState<AssistantState | null>(null);
  useEffect(() => {
    const b = bridge();
    if (!b) return;
    b.getAssistant().then((s) => s && setState(s)).catch(() => {});
    return b.onAssistant(setState);
  }, [isDesktop]);
  if (!isDesktop) return null;
  const b = bridge()!;
  return {
    state,
    // Hands over this browser session so the assistant saves to the account on screen.
    start: () => b.startAssistant({ sessionId: sessionId(), customerId: customerId() }),
    pause: () => b.pauseAssistant(),
    resume: () => b.resumeAssistant(),
    stop: () => b.stopAssistant(),
  };
}
