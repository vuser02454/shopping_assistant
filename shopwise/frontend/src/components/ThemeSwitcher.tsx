"use client";

// Light / Dark / System. The choice is saved in localStorage ("shopwise-theme") and applied to <html data-mode>.
// The first paint already has the right theme: THEME_SCRIPT runs in <head> before the page renders.
import { useEffect, useSyncExternalStore } from "react";

export type ThemePref = "light" | "dark" | "system";
const KEY = "shopwise-theme";

/** Inline in <head>: resolves the saved choice (default: system) before the first paint, so there is no flash. */
export const THEME_SCRIPT = `(function(){try{var p=localStorage.getItem("${KEY}");if(p!=="light"&&p!=="dark")p="system";
var d=p==="dark"||(p==="system"&&matchMedia("(prefers-color-scheme: dark)").matches);
var e=document.documentElement;e.dataset.mode=d?"dark":"light";e.dataset.themePref=p;}catch(_){}})();`;

function apply(pref: ThemePref) {
  const dark = pref === "dark" || (pref === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.mode = dark ? "dark" : "light";
  document.documentElement.dataset.themePref = pref;
}

const OPTIONS: { pref: ThemePref; label: string; icon: string }[] = [
  { pref: "light", label: "Light", icon: "☀" },
  { pref: "dark", label: "Dark", icon: "☾" },
  { pref: "system", label: "System", icon: "◐" },
];

/** Re-renders when <html data-mode / data-theme-pref> changes (this switcher, another tab's script, the system). */
export function subscribeTheme(cb: () => void) {
  const mo = new MutationObserver(cb);
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-mode", "data-theme-pref"] });
  return () => mo.disconnect();
}
const readPref = (): ThemePref => {
  const p = document.documentElement.dataset.themePref;
  return p === "light" || p === "dark" ? p : "system";
};

export default function ThemeSwitcher({ compact = false }: { compact?: boolean }) {
  const pref = useSyncExternalStore(subscribeTheme, readPref, () => "system" as ThemePref);

  // Following the system: react when it changes.
  useEffect(() => {
    if (pref !== "system") return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const on = () => apply("system");
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [pref]);

  function choose(p: ThemePref) {
    try { localStorage.setItem(KEY, p); } catch { /* private mode: the choice lasts for this page */ }
    apply(p);
  }

  return (
    <div role="radiogroup" aria-label="Theme" className="flex shrink-0 items-center rounded-full border border-line p-0.5">
      {OPTIONS.map((o) => (
        <button key={o.pref} role="radio" aria-checked={pref === o.pref} title={`${o.label} theme`} onClick={() => choose(o.pref)}
          className={`flex h-7 items-center gap-1 rounded-full px-2 text-xs font-semibold transition-colors ${pref === o.pref ? "bg-primary text-on-primary" : "hover:bg-surface-2"}`}>
          <span aria-hidden>{o.icon}</span>{!compact && <span className="hidden xl:inline">{o.label}</span>}
          <span className="sr-only">{o.label}</span>
        </button>
      ))}
    </div>
  );
}
