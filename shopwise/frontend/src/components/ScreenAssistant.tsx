"use client";

import { AnimatePresence, motion } from "framer-motion";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { OPEN_WEB_ASSISTANT } from "@/components/ShoppingActivity";
import { useDesktopAssistant, useIsDesktop } from "@/lib/desktop";
import { createPortal } from "react-dom";
import type { Worker as OcrWorker } from "tesseract.js";
import { api, ApiError, inr, Product } from "@/lib/api";
import { analyse, Detection, OcrLine } from "@/lib/screenText";
import { useShop } from "./ShopProvider";
import { ProductArt } from "./ui";

// On-screen shopping assistant.
// The browser asks the customer which screen, window or tab to share. Frames are read every few
// seconds with on-device OCR (Tesseract.js served from /tesseract). When the text looks like
// shopping, a popup asks before anything is sent. Only the confirmed text (name, price, site,
// matched keywords) goes to the API; images never leave the browser.
//
// The customer is usually looking at another tab or app while this runs, so the popup can:
//  * float above every window (Document Picture-in-Picture, Chrome/Edge 116+), and
//  * raise a system notification when ShopWise is in the background.
// Scanning is driven by a Web Worker timer and ImageCapture.grabFrame(), which keep working in a
// background tab where page timers and <video> frames are throttled.

const SCAN_MS = 3000;
const SNOOZE_MS = 10 * 60 * 1000; // don't ask about the same product again for 10 minutes
const INTRO_KEY = "sw.screen.intro";

type Phase = "closed" | "intro" | "starting" | "watching" | "detected" | "sending" | "sent" | "error";
type SendResult = {
  detected_name: string;
  matched_product: Product | null;
  category: { name: string; group: string } | null;
  similar: Product[];
  price_comparison: { shopwise_price: string; detected_price: string; difference: string } | null;
};
type PipApi = { requestWindow(opts: { width: number; height: number }): Promise<Window> };
type GrabFrame = { grabFrame(): Promise<ImageBitmap> };

function store(key: string, value?: string) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    localStorage.setItem(key, value);
  } catch {}
  return null;
}

function snoozeUntil() {
  return Date.now() + SNOOZE_MS;
}

function setTitle(title: string) {
  document.title = title;
}

function pipApi(): PipApi | null {
  return typeof window !== "undefined" ? ((window as unknown as { documentPictureInPicture?: PipApi }).documentPictureInPicture ?? null) : null;
}

// A timer that isn't throttled when the tab is hidden.
function startTicker(ms: number, onTick: () => void): () => void {
  const src = `setInterval(() => postMessage(0), ${ms});`;
  const url = URL.createObjectURL(new Blob([src], { type: "text/javascript" }));
  const w = new Worker(url);
  w.onmessage = onTick;
  return () => { w.terminate(); URL.revokeObjectURL(url); };
}

// In the desktop app the native assistant (side panel, on-device OCR) replaces the browser version.
export default function ScreenAssistant() {
  const isDesktop = useIsDesktop();
  return isDesktop ? <DesktopAssistant /> : <BrowserScreenAssistant />;
}

function DesktopAssistant() {
  const desktop = useDesktopAssistant();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  if (!desktop) return null;
  const s = desktop.state;
  const on = !!s?.running;
  const paused = !!s?.panelOpen && !on;
  const run = async (fn: () => Promise<unknown>) => { setBusy(true); try { await fn(); } finally { setBusy(false); } };
  return (
    <div className="fixed bottom-20 right-4 z-[60] flex flex-col items-end gap-2 sm:bottom-6 sm:right-6">
      <AnimatePresence>
        {open && (on || paused) && (
          <motion.div role="dialog" aria-label="Shopping assistant controls"
            initial={{ opacity: 0, transform: "translateY(10px) scale(0.97)" }} animate={{ opacity: 1, transform: "translateY(0px) scale(1)" }}
            exit={{ opacity: 0, transform: "translateY(10px) scale(0.97)" }} transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
            style={{ transformOrigin: "bottom right" }}
            className="night w-72 rounded-3xl bg-night p-4 text-night-ink shadow-2xl ring-1 ring-chapter-border">
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-night-muted">Shopping assistant</p>
            <p className="mt-2 text-sm">{s?.status}</p>
            <p className="mt-2 text-xs text-night-muted">Screen text is read on this computer. Nothing is saved without your OK, and screenshots never leave your device.</p>
            <div className="mt-3 flex gap-2">
              {on
                ? <button className="btn btn-ghost flex-1 !py-2 text-xs" disabled={busy} onClick={() => run(desktop.pause)}>Pause</button>
                : <button className="btn btn-accent flex-1 !py-2 text-xs" disabled={busy} onClick={() => run(desktop.resume)}>Resume</button>}
              <button className="btn btn-ghost flex-1 !py-2 text-xs" disabled={busy} onClick={() => run(async () => { await desktop.stop(); setOpen(false); })}>Stop</button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
      <motion.button initial={{ opacity: 0, transform: "translateY(10px)" }} animate={{ opacity: 1, transform: "translateY(0px)" }} disabled={busy}
        onClick={() => (on || paused ? setOpen((o) => !o) : run(desktop.start))}
        className="flex items-center gap-2 rounded-full bg-primary px-4 py-2.5 text-xs font-semibold text-on-primary shadow-xl transition-transform active:scale-[0.97]"
        aria-expanded={on || paused ? open : undefined}
        aria-label={on ? "Shopping assistant is watching. Open controls" : paused ? "Shopping assistant is paused. Open controls" : "Start the shopping assistant"}>
        {on ? <><span className="live-dot h-2 w-2 rounded-full bg-lime" /> Watching your screen</>
          : paused ? <><span className="h-2 w-2 rounded-full bg-on-primary/40" /> Assistant paused</>
          : <><span aria-hidden>◎</span> Start shopping assistant</>}
      </motion.button>
    </div>
  );
}

function BrowserScreenAssistant() {
  const { bump, customer } = useShop();
  const [phase, setPhase] = useState<Phase>("closed");
  const [watching, setWatching] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [found, setFound] = useState<Detection | null>(null);
  const [form, setForm] = useState({ name: "", price: "", site: "" });
  const [result, setResult] = useState<SendResult | null>(null);
  const [supported, setSupported] = useState(true);
  const [pipWindow, setPipWindow] = useState<Window | null>(null);
  const [pipSupported, setPipSupported] = useState(false);

  const stream = useRef<MediaStream | null>(null);
  const video = useRef<HTMLVideoElement | null>(null);
  const grabber = useRef<GrabFrame | null>(null);
  const worker = useRef<OcrWorker | null>(null);
  const stopTicker = useRef<(() => void) | null>(null);
  const busy = useRef(false);
  const paused = useRef(false);
  const lastSig = useRef<number[] | null>(null);
  const snoozed = useRef(new Map<string, number>());
  const pipRef = useRef<Window | null>(null);
  const baseTitle = useRef("");

  // "Start recording" on the dashboard opens this assistant in a browser.
  useEffect(() => {
    const open = () => setPhase((p) => (p === "closed" ? (watching ? "watching" : "intro") : p));
    window.addEventListener(OPEN_WEB_ASSISTANT, open);
    return () => window.removeEventListener(OPEN_WEB_ASSISTANT, open);
  }, [watching]);

  // Browser capabilities are only known after mount.
  useEffect(() => {
    const ok = typeof navigator !== "undefined" && !!navigator.mediaDevices?.getDisplayMedia;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- browser capabilities are only known after mount
    setSupported(ok);
    setPipSupported(!!pipApi());
  }, []);

  // First visit: show the permission popup once, on the first app page (never over the landing story).
  const pathname = usePathname();
  useEffect(() => {
    const ok = typeof navigator !== "undefined" && !!navigator.mediaDevices?.getDisplayMedia;
    if (pathname === "/" || !ok || store(INTRO_KEY)) return;
    const t = setTimeout(() => setPhase((p) => (p === "closed" ? "intro" : p)), 1500);
    return () => clearTimeout(t);
  }, [pathname]);

  const closePip = useCallback(() => {
    pipRef.current?.close();
    pipRef.current = null;
    setPipWindow(null);
  }, []);

  const stop = useCallback(async () => {
    stopTicker.current?.();
    stopTicker.current = null;
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
    video.current = null;
    grabber.current = null;
    lastSig.current = null;
    const w = worker.current;
    worker.current = null;
    setWatching(false);
    setStatus("");
    setPhase((p) => (p === "watching" ? "closed" : p));
    if (baseTitle.current) setTitle(baseTitle.current);
    closePip();
    await w?.terminate();
  }, [closePip]);

  useEffect(() => () => { stop(); }, [stop]);

  // Restore the tab title once the customer comes back to ShopWise.
  useEffect(() => {
    const onVisible = () => { if (!document.hidden && baseTitle.current) setTitle(baseTitle.current); };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, []);

  const alertCustomer = useCallback((d: Detection) => {
    if (pipRef.current) {
      pipRef.current.focus();
      return; // the floating window is already on top of everything
    }
    if (!document.hidden) return;
    baseTitle.current ||= document.title;
    setTitle("● Shopping detected · ShopWise");
    if ("Notification" in window && Notification.permission === "granted") {
      const n = new Notification("Looks like you're shopping", {
        body: d.name ? `Send “${d.name}” to ShopWise?` : "Click to tell ShopWise which product you're looking at.",
        tag: "shopwise-detect",
        requireInteraction: true,
      });
      n.onclick = () => { window.focus(); n.close(); };
    }
  }, []);

  const readFrame = useCallback(async (): Promise<CanvasImageSource & { width: number; height: number } | null> => {
    if (grabber.current) {
      try {
        return await grabber.current.grabFrame();
      } catch {
        /* fall back to the video element */
      }
    }
    const v = video.current;
    if (!v || v.videoWidth === 0) return null;
    const c = document.createElement("canvas");
    c.width = v.videoWidth;
    c.height = v.videoHeight;
    c.getContext("2d")!.drawImage(v, 0, 0);
    return c;
  }, []);

  const scan = useCallback(async () => {
    if (busy.current || paused.current || !worker.current) return;
    busy.current = true;
    try {
      const frame = await readFrame();
      if (!frame || !frame.width) return;
      // Skip OCR when the screen hasn't changed (tiny greyscale signature).
      const sigCanvas = document.createElement("canvas");
      sigCanvas.width = 32;
      sigCanvas.height = 18;
      const sctx = sigCanvas.getContext("2d", { willReadFrequently: true })!;
      sctx.drawImage(frame, 0, 0, 32, 18);
      const px = sctx.getImageData(0, 0, 32, 18).data;
      const sig: number[] = [];
      for (let i = 0; i < px.length; i += 4) sig.push((px[i] + px[i + 1] + px[i + 2]) / 3);
      const prev = lastSig.current;
      const changed = !prev || sig.reduce((a, s, i) => a + Math.abs(s - prev[i]), 0) / sig.length > 2;
      lastSig.current = sig;
      if (!changed) {
        setStatus(`Watching… screen unchanged · ${new Date().toLocaleTimeString()}`);
        return;
      }

      const scale = Math.min(1, 1600 / frame.width);
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(frame.width * scale);
      canvas.height = Math.round(frame.height * scale);
      canvas.getContext("2d")!.drawImage(frame, 0, 0, canvas.width, canvas.height);
      if ("close" in frame) (frame as ImageBitmap).close();
      setStatus("Reading screen…");
      const { data } = await worker.current.recognize(canvas, {}, { blocks: true });
      const lines: OcrLine[] = (data.blocks ?? []).flatMap((b) =>
        b.paragraphs.flatMap((p) => p.lines.map((l) => ({
          text: l.text, top: l.bbox.y0, height: l.bbox.y1 - l.bbox.y0, confidence: l.confidence,
          words: l.words.map((w) => ({ text: w.text, confidence: w.confidence, symbols: w.symbols.map((s) => ({ text: s.text, confidence: s.confidence })) })),
        }))),
      );
      if (process.env.NODE_ENV === "development") (window as unknown as { __swOcr: OcrLine[] }).__swOcr = lines;
      const d = analyse(lines);
      const now = Date.now();
      const key = (d.name ?? d.keywords.join("|")).toLowerCase();
      if (d.isShopping && (snoozed.current.get(key) ?? 0) < now) {
        paused.current = true;
        setFound(d);
        setForm({ name: d.name ?? "", price: d.price ?? "", site: d.site ?? "" });
        setPhase("detected");
        setStatus("Shopping detected");
        alertCustomer(d);
      } else {
        setStatus(d.isShopping ? "Same product as before. Not asking again for now" : `No shopping on screen · checked ${new Date().toLocaleTimeString()}`);
      }
    } catch (e) {
      setStatus(`Scan failed: ${(e as Error).message}`);
    } finally {
      busy.current = false;
    }
  }, [readFrame, alertCustomer]);

  async function start() {
    store(INTRO_KEY, "seen");
    setError(null);
    setPhase("starting");
    // Ask for notification permission in the same click (no-op if already decided).
    if ("Notification" in window && Notification.permission === "default") Notification.requestPermission().catch(() => {});
    try {
      const s = await navigator.mediaDevices.getDisplayMedia({
        video: { frameRate: 2 },
        audio: false,
        // Don't offer ShopWise's own tab: it would just read our catalogue back.
        selfBrowserSurface: "exclude",
        surfaceSwitching: "include",
      } as DisplayMediaStreamOptions);
      stream.current = s;
      const track = s.getVideoTracks()[0];
      track.addEventListener("ended", () => stop()); // browser's "Stop sharing" button
      const IC = (window as unknown as { ImageCapture?: new (t: MediaStreamTrack) => GrabFrame }).ImageCapture;
      grabber.current = IC ? new IC(track) : null;
      const v = document.createElement("video");
      v.muted = true;
      v.playsInline = true;
      v.srcObject = s;
      await v.play();
      video.current = v;
      setStatus("Loading on-device text recognition…");
      const { createWorker } = await import("tesseract.js");
      worker.current = await createWorker("eng", 1, {
        workerPath: "/tesseract/worker.min.js",
        corePath: "/tesseract",
        langPath: "/tesseract",
        gzip: true,
      });
      paused.current = false;
      setWatching(true);
      setPhase("watching");
      setStatus("Watching for shopping…");
      stopTicker.current = startTicker(SCAN_MS, () => scan());
      scan();
    } catch (e) {
      await stop();
      const name = (e as DOMException).name;
      setError(
        name === "NotAllowedError"
          ? "Screen access was not granted. You can try again any time."
          : name === "NotReadableError" || name === "AbortError"
            ? "Your browser couldn't capture that screen. On a Mac, allow your browser in System Settings → Privacy & Security → Screen Recording, restart it, then try again."
            : `Couldn't start: ${(e as Error).message}`,
      );
      setPhase("error");
    }
  }

  async function popOut() {
    const api_ = pipApi();
    if (!api_) return;
    try {
      const w = await api_.requestWindow({ width: 400, height: 520 });
      // Bring ShopWise's styles and fonts into the floating window.
      w.document.documentElement.className = document.documentElement.className;
      document.querySelectorAll('link[rel="stylesheet"], style').forEach((n) => w.document.head.appendChild(n.cloneNode(true)));
      w.document.title = "ShopWise assistant";
      w.document.body.style.cssText = "margin:0;background:var(--bg);";
      w.addEventListener("pagehide", () => { pipRef.current = null; setPipWindow(null); });
      pipRef.current = w;
      setPipWindow(w);
    } catch (e) {
      setStatus(`Couldn't pop out: ${(e as Error).message}`);
    }
  }

  function resume(snoozeKey?: string) {
    if (snoozeKey) snoozed.current.set(snoozeKey.toLowerCase(), snoozeUntil());
    paused.current = false;
    setFound(null);
    setResult(null);
    setPhase(watching ? "watching" : "closed");
    setStatus(watching ? "Watching for shopping…" : "");
    if (baseTitle.current) setTitle(baseTitle.current);
  }

  async function send() {
    if (form.name.trim().length < 2) return;
    setPhase("sending");
    try {
      const r = await api<SendResult>("/screen-detections", {
        method: "POST",
        json: {
          name: form.name.trim(),
          price: form.price ? form.price : null,
          currency: found?.currency ?? "INR",
          site: form.site || null,
          keywords: found?.keywords ?? [],
        },
      });
      snoozed.current.set((found?.name ?? form.name).toLowerCase(), snoozeUntil());
      setResult(r);
      setPhase("sent");
      bump();
    } catch (e) {
      setError(e instanceof ApiError && e.status === 409 ? "Personalisation is off, so ShopWise isn't saving products from your screen. Turn it on in My ShopWise." : (e as Error).message);
      setPhase("error");
    }
  }

  // ------------------------------------------------------------------ panels
  const floating = "card fixed bottom-20 right-4 z-[60] w-[min(92vw,380px)] p-5 shadow-2xl sm:bottom-6 sm:right-6 text-ink";
  const docked = "p-5 text-ink";

  function panels(inPip: boolean) {
    const card = inPip ? docked : floating;
    return (
      <AnimatePresence>
        {phase === "watching" && watching && (
          <motion.div key="watching" role="status" className={inPip ? docked : `${floating} !bottom-36 sm:!bottom-20`} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 12 }}>
            <p className="flex items-center gap-2 text-sm font-semibold">
              <motion.span className="h-2 w-2 rounded-full bg-red-500" animate={{ opacity: [1, 0.3, 1] }} transition={{ repeat: Infinity, duration: 1.6 }} />
              ShopWise is watching for shopping
            </p>
            <p className="mt-1 text-xs text-muted">{status}</p>
            <p className="mt-3 text-xs text-ink-2">Text is read on this device. Nothing is sent unless you confirm a product.</p>
            {!inPip && pipSupported && (
              <button className="btn btn-accent mt-4 w-full !py-2 text-xs" onClick={popOut}>
                Pop out: keep the assistant on top of every window
              </button>
            )}
            {!inPip && !pipSupported && (
              <p className="mt-3 text-xs text-ink-2">When ShopWise is in the background you’ll get a system notification.</p>
            )}
            <div className="mt-3 flex gap-2">
              {!inPip && <button className="btn btn-ghost flex-1 !py-2 text-xs" onClick={() => setPhase("closed")}>Hide</button>}
              <button className="btn btn-primary flex-1 !py-2 text-xs" onClick={() => stop()}>Stop watching</button>
            </div>
          </motion.div>
        )}

        {!inPip && (phase === "intro" || phase === "starting") && (
          <motion.div key="intro" role="dialog" aria-labelledby="sa-title" className={card} initial={{ opacity: 0, y: 20, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 20 }}>
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-accent">Shopping assistant</p>
            <h2 id="sa-title" className="display mt-1 text-3xl leading-tight">Spot products while you shop anywhere.</h2>
            <p className="mt-2 text-sm text-ink-2">
              Share a window or screen. When ShopWise sees shopping words like “add to cart”, “buy now” or a price, it reads the product
              and asks before saving it to your interests.
            </p>
            <ul className="mt-3 space-y-1 text-xs text-ink-2">
              <li>• Screen text is read <b>on this device</b>. Screenshots are never uploaded.</li>
              <li>• Only the product details you confirm are sent.</li>
              <li>• Stop any time here or with your browser’s “Stop sharing” button.</li>
            </ul>
            {customer && !customer.personalization_enabled && (
              <p className="mt-3 rounded-xl bg-warn/10 p-2 text-xs text-warn">Personalisation is off, so detected products can’t be saved.</p>
            )}
            <div className="mt-5 flex gap-2">
              <button className="btn btn-ghost flex-1" onClick={() => { store(INTRO_KEY, "seen"); setPhase("closed"); }}>Not now</button>
              <button className="btn btn-accent flex-1" onClick={start} disabled={phase === "starting"}>
                {phase === "starting" ? status || "Waiting for permission…" : "Allow screen access"}
              </button>
            </div>
          </motion.div>
        )}

        {(phase === "detected" || phase === "sending") && found && (
          <motion.div key="detected" role="dialog" aria-labelledby="sa-found" className={card} initial={{ opacity: 0, y: 20, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 20 }}>
            <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.16em] text-accent">
              <span className="h-2 w-2 rounded-full bg-accent" /> Looks like you’re shopping
            </p>
            <h2 id="sa-found" className="mt-1 text-lg font-semibold">
              {found.name ? "Send this product to ShopWise?" : "Which product are you looking at?"}
            </h2>
            <p className="mt-1 text-xs text-muted">
              Spotted: {found.keywords.slice(0, 4).map((k) => `“${k}”`).join(", ") || "a price"}. Check what was read and fix anything that’s wrong.
            </p>
            <div className="mt-4 space-y-2">
              <label className="block text-xs text-muted">Product name
                <input className="field mt-1 w-full" value={form.name} autoFocus={!found.name} placeholder="e.g. Wireless gaming mouse"
                  onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </label>
              <div className="flex gap-2">
                <label className="block flex-1 text-xs text-muted">Price {found.currency && found.currency !== "INR" ? `(${found.currency})` : "(₹)"}
                  <input className="field num mt-1 w-full" inputMode="decimal" value={form.price} placeholder="optional"
                    onChange={(e) => setForm({ ...form, price: e.target.value.replace(/[^\d.]/g, "") })} />
                  {found.priceIsGuess && form.price === found.price && <span className="mt-1 block text-[11px] text-warn">Read approximately. Please check.</span>}
                </label>
                <label className="block flex-1 text-xs text-muted">Website
                  <input className="field mt-1 w-full" value={form.site} placeholder="optional" onChange={(e) => setForm({ ...form, site: e.target.value })} />
                </label>
              </div>
            </div>
            <div className="mt-5 flex flex-wrap gap-2">
              <button className="btn btn-ghost !py-2 text-xs" onClick={() => resume(found.name ?? found.keywords.join("|"))}>Not a product</button>
              <button className="btn btn-ghost !py-2 text-xs" onClick={() => { stop(); setPhase("closed"); }}>Stop watching</button>
              <button className="btn btn-accent ml-auto !py-2" onClick={send} disabled={phase === "sending" || form.name.trim().length < 2}>
                {phase === "sending" ? "Sending…" : "Send to ShopWise"}
              </button>
            </div>
          </motion.div>
        )}

        {phase === "sent" && result && (
          <motion.div key="sent" role="dialog" aria-labelledby="sa-sent" className={card} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 20 }}>
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ok">✓ Saved to your interests</p>
            {result.matched_product ? (
              <div className="mt-3 flex items-center gap-3">
                <ProductArt product={result.matched_product} size="sm" />
                <div className="min-w-0">
                  <p id="sa-sent" className="truncate text-sm font-semibold">Matched: {result.matched_product.name}</p>
                  <p className="num text-xs text-muted">
                    ShopWise price {inr(result.matched_product.price)}
                    {result.price_comparison && Number(result.price_comparison.difference) !== 0 &&
                      ` · you saw ${inr(result.price_comparison.detected_price)} (${Number(result.price_comparison.difference) > 0 ? "ShopWise is cheaper by " : "ShopWise costs "}${inr(Math.abs(Number(result.price_comparison.difference)))}${Number(result.price_comparison.difference) > 0 ? "" : " more"})`}
                  </p>
                </div>
              </div>
            ) : (
              <p id="sa-sent" className="mt-2 text-sm">
                “{result.detected_name}” isn’t in the ShopWise catalogue.
                {result.category ? ` We’ve noted your interest in ${result.category.name}.` : " We saved it, but couldn’t link it to a category."}
              </p>
            )}
            {result.similar.length > 0 && (
              <>
                <p className="mt-4 text-xs text-muted">Similar on ShopWise</p>
                <ul className="mt-2 space-y-1.5">
                  {result.similar.slice(0, 3).map((p) => (
                    <li key={p.id} className="flex justify-between text-sm"><span className="truncate">{p.image} {p.name}</span><span className="num ml-2 text-ink-2">{inr(p.price)}</span></li>
                  ))}
                </ul>
              </>
            )}
            <div className="mt-5 flex gap-2">
              <button className="btn btn-ghost flex-1 !py-2 text-xs" onClick={() => { stop(); setPhase("closed"); }}>Stop watching</button>
              <button className="btn btn-primary flex-1 !py-2 text-xs" onClick={() => resume()}>{watching ? "Keep watching" : "Done"}</button>
            </div>
          </motion.div>
        )}

        {phase === "error" && (
          <motion.div key="error" role="alertdialog" className={card} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 20 }}>
            <p className="text-sm font-semibold">Shopping assistant</p>
            <p className="mt-2 text-sm text-ink-2">{error}</p>
            <div className="mt-4 flex gap-2">
              <button className="btn btn-ghost flex-1 !py-2 text-xs" onClick={() => (watching ? resume() : setPhase("closed"))}>Close</button>
              {!watching && !inPip && <button className="btn btn-accent flex-1 !py-2 text-xs" onClick={start}>Try again</button>}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    );
  }

  return (
    <>
      {/* Launcher / watching pill */}
      {supported && (phase === "closed" || phase === "watching" || (pipWindow && phase !== "intro" && phase !== "starting")) && (
        <motion.button initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}
          onClick={() => (pipWindow ? pipWindow.focus() : watching ? setPhase(phase === "watching" ? "closed" : "watching") : setPhase("intro"))}
          className="fixed bottom-20 right-4 z-[60] flex items-center gap-2 rounded-full bg-primary px-4 py-2.5 text-xs font-semibold text-on-primary shadow-xl sm:bottom-6 sm:right-6"
          aria-label={watching ? "Screen assistant is watching. Open controls" : "Open screen shopping assistant"}>
          {watching ? (
            <><motion.span className="h-2 w-2 rounded-full bg-red-500" animate={{ opacity: [1, 0.3, 1] }} transition={{ repeat: Infinity, duration: 1.6 }} /> {pipWindow ? "Assistant popped out" : "Watching your screen"}</>
          ) : (
            <><span aria-hidden>◎</span> Shopping assistant</>
          )}
        </motion.button>
      )}

      {pipWindow ? createPortal(<div className="min-h-screen bg-bg">{panels(true)}</div>, pipWindow.document.body) : panels(false)}
    </>
  );
}
