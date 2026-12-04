"use client";

// Products the screen assistant saved for this customer, grouped by what they did, with the
// control to start recording. In the desktop app it drives the native assistant; in a browser it
// opens the web screen assistant. Everything here was confirmed by the customer (or auto-saved
// with Undo); nothing is recorded until they start it.

import { AnimatePresence, motion } from "framer-motion";
import { useCallback, useEffect, useState } from "react";
import TrainingConsent from "@/components/TrainingConsent";
import Link from "next/link";
import { PendingCard, type Detection as ScreenDetection } from "@/components/screen/ScreenDashboard";
import { useShop } from "@/components/ShopProvider";
import { CrossHeading, Split, SplitCell } from "@/components/Split";
import { api, inr } from "@/lib/api";
import { useDesktopAssistant } from "@/lib/desktop";
import { EASE_OUT } from "@/lib/motion";

type Action = "viewed" | "added_to_cart" | "bought";
// The shared screen-activity record, plus the catalogue match this page shows.
type Detection = ScreenDetection & { matched_product: { name: string } | null };

const COLUMNS: { action: Action; title: string; empty: string }[] = [
  { action: "viewed", title: "Interested", empty: "Products you looked at and chose to save." },
  { action: "added_to_cart", title: "Added to cart", empty: "Carts the assistant spotted on other sites." },
  { action: "bought", title: "Bought", empty: "Only orders you confirmed. Never guessed." },
];

export const OPEN_WEB_ASSISTANT = "shopwise:open-assistant";

function price(d: Detection) {
  if (!d.detected_price) return null;
  return !d.currency || d.currency === "INR" ? inr(d.detected_price) : `${d.currency} ${d.detected_price}`;
}

export default function ShoppingActivity() {
  const { activity, bump } = useShop();
  const desktop = useDesktopAssistant();
  const [items, setItems] = useState<Detection[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Detection[]>("/screen-detections?limit=60").then((d) => { setItems(d); setError(null); }).catch((e) => setError(e.message));
  }, []);
  // Reload after anything changes: web saves bump `activity`; desktop saves change the assistant status.
  const status = desktop?.state?.status;
  useEffect(() => { load(); }, [load, activity, status]);

  async function undo(id: number) {
    await api(`/screen-detections/${id}`, { method: "DELETE" }).catch(() => {});
    bump();
  }

  const s = desktop?.state;
  const recording = !!s?.running;
  const paused = !!s?.panelOpen && !recording;
  const start = () => (desktop ? desktop.start() : window.dispatchEvent(new Event(OPEN_WEB_ASSISTANT)));

  const shown = (d: Detection) => d.status !== "rejected" && d.status !== "pending_confirmation";
  const count = (a: Action) => (items ?? []).filter((d) => d.action === a && shown(d)).length;
  const pending = (items ?? []).filter((d) => d.status === "pending_confirmation");

  return (
    <section id="activity" className="scroll-mt-32">
      {/* One 50/50 white | black composition; the headline crosses the boundary. */}
      <Split left="white" right="black" at={50} className="lg:pb-20 lg:pt-20">
        <CrossHeading tone="white" className="px-4 pt-14 sm:px-10 lg:pl-52 lg:pr-16 lg:pt-0">
          <p className="text-xs font-semibold uppercase tracking-[0.22em]">Shopping activity</p>
          <h2 className="display mt-3 text-[clamp(2.9rem,6.4vw,7.25rem)] leading-[0.95]">What you shopped, <em>wherever you shopped.</em></h2>
          <p className="mt-6 max-w-[52rem] pb-10 text-base leading-relaxed text-ink-2 sm:text-lg lg:pb-0">
            Record your screen while you shop on other sites. Text is read on your device, and unless you choose to help improve detection below, only the product name, price, site and
            action are saved here.
          </p>
        </CrossHeading>
        <div className="hidden lg:block" aria-hidden />
        <SplitCell side="right" tone="black" className="flex flex-col px-4 py-12 sm:px-10 lg:px-14 lg:py-0 lg:pt-12">
          <dl className="grid grid-cols-3 gap-4 border-b border-chapter-border pb-8">
            {COLUMNS.map((c) => (
              <div key={c.action}>
                <dt className="text-xs uppercase tracking-[0.16em] text-night-muted">{c.title}</dt>
                <dd className="num mt-2 text-5xl font-semibold sm:text-6xl">{items ? count(c.action) : "–"}</dd>
              </div>
            ))}
          </dl>
          <div className="mt-8 flex flex-wrap items-center gap-2">
            {recording ? (
              <>
                <span className="chip !py-1.5"><span className="live-dot h-2 w-2 rounded-full bg-red-500" /> Recording</span>
                <button className="btn btn-ghost !py-2 text-xs" onClick={() => desktop?.pause()}>Pause</button>
                <button className="btn btn-ghost !py-2 text-xs" onClick={() => desktop?.stop()}>Stop</button>
              </>
            ) : paused ? (
              <>
                <span className="chip !py-1.5">Paused</span>
                <button className="btn btn-primary !py-2 text-xs" onClick={() => desktop?.resume()}>Resume</button>
                <button className="btn btn-ghost !py-2 text-xs" onClick={() => desktop?.stop()}>Stop</button>
              </>
            ) : (
              <button className="btn btn-primary" onClick={start}><span className="h-2 w-2 rounded-full bg-red-500" /> Start recording</button>
            )}
          </div>
          {s && !recording && s.status && s.status !== "Not started" && <p className="mt-3 text-xs text-night-muted" aria-live="polite">{s.status}</p>}
          {error && <p className="mt-3 text-xs text-red-300">Couldn’t load your activity: {error}</p>}
        </SplitCell>
      </Split>

      <div className="mx-auto max-w-7xl px-4 pt-10 sm:px-6 lg:pl-48">
      {!!pending.length && (
        <div className="mb-6">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted">Waiting for your confirmation</p>
          <div className="mt-3 grid gap-3 md:grid-cols-2">{pending.map((d) => <PendingCard key={d.id} d={d} onDone={bump} />)}</div>
        </div>
      )}
      <div className="mb-4 flex justify-end">
        <Link href="/dashboard" className="text-sm underline-offset-4 hover:underline">Open the screen-activity dashboard: cart, purchases, recurring payments and expenses →</Link>
      </div>
      <div className="grid gap-4 md:grid-cols-3">
        {COLUMNS.map((c) => {
          const list = (items ?? []).filter((d) => d.action === c.action && shown(d));
          return (
            <div key={c.action} className="card flex min-h-48 flex-col p-5">
              <div className="flex items-baseline justify-between">
                <h3 className="text-sm font-semibold">{c.title}</h3>
                <span className="num text-xs opacity-60">{items ? list.length : "…"}</span>
              </div>
              {items && !list.length && <p className="mt-4 text-xs opacity-60">{c.empty}</p>}
              <ul className="mt-3 divide-y divide-line">
                <AnimatePresence initial={false}>
                  {list.map((d) => (
                    <motion.li key={d.id} layout initial={{ opacity: 0, transform: "translateY(8px)" }} animate={{ opacity: 1, transform: "translateY(0px)" }}
                      exit={{ opacity: 0 }} transition={{ duration: 0.3, ease: EASE_OUT }} className="flex items-start gap-3 py-3">
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium">{d.detected_name}</p>
                        <p className="mt-0.5 truncate text-xs opacity-60">
                          {[d.site, new Date(d.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })].filter(Boolean).join(" · ")}
                        </p>
                        {d.matched_product && d.matched_product.name !== d.detected_name && (
                          <p className="mt-0.5 truncate text-[11px] opacity-50">Matched to {d.matched_product.name}</p>
                        )}
                      </div>
                      <div className="text-right">
                        {price(d) && <p className="num text-sm">{price(d)}</p>}
                        <button className="mt-1 text-[11px] underline-offset-2 opacity-60 hover:underline hover:opacity-100" onClick={() => undo(d.id)}>Undo</button>
                      </div>
                    </motion.li>
                  ))}
                </AnimatePresence>
              </ul>
            </div>
          );
        })}
      </div>
      <TrainingConsent />
      </div>
    </section>
  );
}
