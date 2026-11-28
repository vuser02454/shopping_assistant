"use client";

// The landing page: the ShopWise video playing full-screen on a loop with its own soundtrack, the four lines told
// within ONE play of the clip (the headline, then each line appears at its quarter of the clip and stays; later loops
// don't restart the text), and the way into the app. Browsers only autoplay muted video, so sound starts after one click on "Sound on"
// (the desktop app allows sound straight away). Reduced motion: a still frame with all the lines, nothing plays.

import { motion } from "framer-motion";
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
  const [shown, setShown] = useState(1); // how many of the lines are on screen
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
  // All four lines within one play: line i appears at i/4 of the clip. The time jumping back means the clip looped,
  // so by then every line is shown.
  function onTimeUpdate() {
    const v = videoRef.current;
    if (!v) return;
    const t = v.currentTime, d = v.duration;
    const looped = t < lastTime.current - 1;
    lastTime.current = t;
    const due = looped ? LINES.length : Number.isFinite(d) && d > 0 ? 1 + Math.floor((t / d) * LINES.length) : 1;
    setShown((n) => Math.max(n, Math.min(LINES.length, due)));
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

  const [first, ...rest] = LINES;
  return (
    <section className="night relative -mt-16 h-[100svh] overflow-hidden bg-night" aria-label="ShopWise introduction">
      <video ref={videoRef} loop playsInline preload="auto" poster="/media/hero-app-poster.jpg" onTimeUpdate={onTimeUpdate}
        onVolumeChange={(e) => setMuted(e.currentTarget.muted)} onPlay={(e) => setMuted(e.currentTarget.muted)}
        aria-label="ShopWise product film" className="absolute inset-0 h-full w-full object-cover" />
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_center,transparent_45%,color-mix(in_srgb,var(--night)_55%,transparent)_100%)]" />
      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-2/3 bg-gradient-to-t from-night via-night/70 to-transparent" />

      <button onClick={toggleSound} aria-pressed={!muted}
        className="absolute right-4 top-20 z-10 flex items-center gap-2 rounded-full border border-chapter-border bg-night/70 px-3 py-1.5 text-xs text-night-ink backdrop-blur transition-colors hover:bg-night sm:right-6">
        <span aria-hidden>{muted ? "🔇" : "🔊"}</span> {muted ? "Sound on" : "Sound off"}
      </button>

      <div className="absolute inset-x-0 bottom-0 mx-auto max-w-7xl px-4 pb-24 sm:px-6 sm:pb-16">
        <p className="chip mb-4">{first.kicker}</p>
        <h1 className="display max-w-3xl text-4xl leading-[1.02] text-night-ink sm:text-6xl">{first.line} <em className="text-lime">{first.em}</em></h1>
        {/* Space for all three lines is kept from the start, so nothing below moves as they appear. */}
        <ul className="mt-6 grid gap-3 sm:grid-cols-3 sm:gap-6" aria-live="polite">
          {rest.map((l, i) => (
            <motion.li key={l.line} initial={false} aria-hidden={i + 2 > shown}
              animate={i + 2 <= shown ? { opacity: 1, transform: "translateY(0px)" } : { opacity: 0, transform: "translateY(16px)" }}
              transition={{ duration: 0.5, ease: EASE_OUT }} className="border-t border-chapter-border pt-3">
              <p className="text-xs uppercase tracking-[0.14em] text-night-muted">{l.kicker}</p>
              <p className="mt-1 text-lg leading-snug text-night-ink sm:text-xl">{l.line} <em className="text-lime">{l.em}</em></p>
            </motion.li>
          ))}
        </ul>
        <Actions />
        <div className="mt-8 flex gap-1.5" aria-hidden>
          {LINES.map((l, i) => <span key={l.line} className={`h-0.5 w-10 rounded-full transition-colors duration-500 ${i < shown ? "bg-night-ink" : "bg-night-ink/25"}`} />)}
        </div>
      </div>
    </section>
  );
}
