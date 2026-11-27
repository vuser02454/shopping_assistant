"use client";

// The landing page: the ShopWise video playing full-screen on a loop with its own soundtrack, one headline per loop,
// and the way into the app. Browsers only autoplay muted video, so sound starts after one click on "Sound on"
// (the desktop app allows sound straight away). Reduced motion: a still frame with all the lines, nothing plays.

import { AnimatePresence, motion } from "framer-motion";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { EASE_OUT, usePrefersReducedMotion } from "@/lib/motion";

const LINES = [
  { kicker: "ShopWise AI", line: "Every product you look at,", em: "wherever you shop." },
  { kicker: "Detect", line: "Spotted on your screen,", em: "saved only with your OK." },
  { kicker: "Understand", line: "Your interests,", em: "connected in real time." },
  { kicker: "Predict & plan", line: "Next month’s needs,", em: "planned and budgeted." },
];

function Actions() {
  return (
    <div className="mt-8 flex flex-wrap gap-3">
      <Link href="/shop" className="btn btn-accent !px-6 !py-3 text-[15px]">Explore ShopWise AI</Link>
      <Link href="/me" className="btn btn-ghost !px-6 !py-3 text-[15px]">See my shopping story</Link>
    </div>
  );
}

export default function LandingVideo() {
  const reduce = usePrefersReducedMotion();
  const videoRef = useRef<HTMLVideoElement>(null);
  const lastTime = useRef(0);
  const [beat, setBeat] = useState(0);
  const [muted, setMuted] = useState(true);

  // Dark header over the video.
  useEffect(() => {
    document.body.dataset.theme = "night";
    return () => { delete document.body.dataset.theme; };
  }, []);

  useEffect(() => {
    const v = videoRef.current;
    if (reduce || !v) return;
    if (!v.getAttribute("src")) {
      v.src = window.matchMedia("(max-width: 767px)").matches ? "/media/landing-sm.mp4" : "/media/landing.mp4";
    }
    v.volume = 0.6;
    v.muted = false;
    // Try with sound first (allowed in the desktop app). Only when the browser blocks autoplay with sound
    // (NotAllowedError) fall back to muted; an interrupted attempt (AbortError) is not a refusal.
    v.play().catch((e: DOMException) => {
      if (e.name !== "NotAllowedError") return;
      v.muted = true;
      v.play().catch(() => {});
    });
  }, [reduce]);

  // The button always shows the video's real state (set from its own events, never assumed).
  // One headline per loop: the time jumping back to the start means the clip looped.
  function onTimeUpdate() {
    const t = videoRef.current?.currentTime ?? 0;
    if (t < lastTime.current - 1) setBeat((b) => (b + 1) % LINES.length);
    lastTime.current = t;
  }

  function toggleSound() {
    const v = videoRef.current;
    if (!v) return;
    v.muted = !v.muted;
    if (!v.muted && v.paused) v.play().catch(() => {});
  }

  if (reduce) {
    return (
      <section className="night relative -mt-16 flex min-h-[100svh] items-end overflow-hidden bg-night" aria-label="ShopWise introduction">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/media/hero-app-final.jpg" alt="" className="absolute inset-0 h-full w-full object-cover" />
        <div className="absolute inset-0 bg-gradient-to-t from-night via-night/60 to-transparent" />
        <div className="relative mx-auto w-full max-w-7xl px-4 pb-16 sm:px-6">
          <h1 className="display max-w-3xl text-5xl leading-[1.02] text-night-ink sm:text-7xl">
            {LINES[0].line} <em className="text-lime">{LINES[0].em}</em>
          </h1>
          <ul className="mt-5 space-y-1 text-lg text-night-muted">
            {LINES.slice(1).map((l) => <li key={l.line}>{l.line} {l.em}</li>)}
          </ul>
          <Actions />
        </div>
      </section>
    );
  }

  const b = LINES[beat];
  return (
    <section className="night relative -mt-16 h-[100svh] overflow-hidden bg-night" aria-label="ShopWise introduction">
      <video ref={videoRef} loop playsInline preload="auto" poster="/media/hero-app-poster.jpg" onTimeUpdate={onTimeUpdate}
        onVolumeChange={(e) => setMuted(e.currentTarget.muted)} onPlay={(e) => setMuted(e.currentTarget.muted)}
        aria-label="ShopWise product film" className="absolute inset-0 h-full w-full object-cover" />
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_center,transparent_45%,rgba(0,0,0,0.45)_100%)]" />
      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-1/2 bg-gradient-to-t from-night via-night/60 to-transparent" />

      <button onClick={toggleSound} aria-pressed={!muted}
        className="absolute right-4 top-20 z-10 flex items-center gap-2 rounded-full border border-white/20 bg-black/40 px-3 py-1.5 text-xs text-night-ink backdrop-blur transition-colors hover:bg-black/60 sm:right-6">
        <span aria-hidden>{muted ? "🔇" : "🔊"}</span> {muted ? "Sound on" : "Sound off"}
      </button>

      <div className="absolute inset-x-0 bottom-0 mx-auto max-w-7xl px-4 pb-32 sm:px-6 sm:pb-20">
        <div className="relative min-h-[11rem] sm:min-h-[13rem]" aria-live="polite">
          <AnimatePresence mode="wait" initial={false}>
            <motion.div key={beat} className="absolute inset-x-0 bottom-0"
              initial={{ opacity: 0, transform: "translateY(20px)" }} animate={{ opacity: 1, transform: "translateY(0px)" }}
              exit={{ opacity: 0, transform: "translateY(-12px)" }} transition={{ duration: 0.6, ease: EASE_OUT }}>
              <p className="chip mb-4 !border-white/15 !bg-white/5 text-night-ink">{b.kicker}</p>
              {beat === 0
                ? <h1 className="display max-w-3xl text-5xl leading-[1.02] text-night-ink sm:text-7xl">{b.line} <em className="text-lime">{b.em}</em></h1>
                : <p className="display max-w-3xl text-5xl leading-[1.02] text-night-ink sm:text-7xl">{b.line} <em className="text-lime">{b.em}</em></p>}
            </motion.div>
          </AnimatePresence>
        </div>
        <Actions />
        <div className="mt-8 flex gap-1.5" aria-hidden>
          {LINES.map((l, i) => <span key={l.line} className={`h-0.5 w-10 rounded-full transition-colors duration-500 ${i === beat ? "bg-white" : "bg-white/25"}`} />)}
        </div>
      </div>
    </section>
  );
}
