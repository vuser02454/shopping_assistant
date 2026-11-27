"use client";

import { motion, MotionValue, useMotionValueEvent, useScroll, useTransform } from "framer-motion";
import { useEffect, useRef } from "react";
import { usePrefersReducedMotion } from "@/lib/motion";

// Share of the scroll distance spent scrubbing the video; the rest is the closing "curtain".
const VIDEO_END = 0.86;
// The ShopWise clip (5 s) opens on a lit phone, so it plays from the first frame.
const START_AT = 0;

// Scene 1 of the landing story. Each line lands with its moment in the clip (video time = p / VIDEO_END × 5 s):
// a phone and products gathering → a laptop recognising headphones → products linked in a network → rising bars.
const BEATS = [
  { from: 0, to: 0.22, kicker: "ShopWise AI", line: "Every product you look at,", em: "wherever you shop." },
  { from: 0.25, to: 0.5, kicker: "Detect", line: "Spotted on your screen,", em: "saved only with your OK." },
  { from: 0.53, to: 0.65, kicker: "Understand", line: "Your interests,", em: "connected in real time." },
  { from: 0.68, to: 1, kicker: "Predict & plan", line: "Next month’s needs,", em: "planned and budgeted." },
];

export default function ScrollVideoHero({ nextId }: { nextId: string }) {
  const reduce = usePrefersReducedMotion();
  return reduce ? <StaticHero nextId={nextId} /> : <ScrubHero nextId={nextId} />;
}

function ScrubHero({ nextId }: { nextId: string }) {
  const sectionRef = useRef<HTMLElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const target = useRef(0);
  const { scrollYProgress: p } = useScroll({ target: sectionRef, offset: ["start start", "end end"] });

  // Pick a source sized for the screen, then nudge iOS into painting frames on seek.
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    v.src = window.matchMedia("(max-width: 767px)").matches ? "/media/hero-app-sm.mp4" : "/media/hero-app.mp4";
    v.load();
    v.play().then(() => v.pause()).catch(() => {});
  }, []);

  // Ease currentTime toward the scroll target so wheel steps don't stutter.
  useEffect(() => {
    let raf = 0;
    let current = START_AT;
    const tick = () => {
      const v = videoRef.current;
      if (v && v.readyState >= 1 && v.duration) {
        const goal = START_AT + target.current * (v.duration - START_AT - 0.05);
        current += (goal - current) * 0.18;
        if (Math.abs(goal - current) < 0.002) current = goal;
        if (!v.seeking && Math.abs(v.currentTime - current) > 1 / 60) v.currentTime = current;
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);

  // Dark header while the dark chapter is on screen.
  useMotionValueEvent(p, "change", (v) => {
    target.current = Math.min(v / VIDEO_END, 1);
    const night = v < 0.93;
    if ((document.body.dataset.theme === "night") !== night) document.body.dataset.theme = night ? "night" : "day";
  });
  useEffect(() => {
    document.body.dataset.theme = "night";
    return () => { delete document.body.dataset.theme; };
  }, []);

  const videoTransform = useTransform(p, [0, VIDEO_END, 1], ["scale(1.12)", "scale(1)", "scale(0.98)"]);
  const clipPath = useTransform(p, [VIDEO_END, 1], ["inset(0% 0% 0% 0% round 0px)", "inset(3% 3% 6% 3% round 32px)"]);
  const hintOpacity = useTransform(p, [0, 0.04], [1, 0]);
  const barTransform = useTransform(p, (v) => `scaleX(${Math.min(v / VIDEO_END, 1)})`);

  return (
    // -mt-16 tucks the stage under the sticky header so the full frame fits the viewport.
    <section ref={sectionRef} className="relative -mt-16 h-[400vh] bg-bg" aria-label="ShopWise introduction">
      <motion.div className="sticky top-0 h-[100svh] overflow-hidden bg-night" style={{ clipPath }}>
        <motion.video ref={videoRef} muted playsInline preload="auto" aria-hidden poster="/media/hero-app-poster.jpg"
          className="absolute inset-0 h-full w-full object-cover" style={{ transform: videoTransform }} />

        {/* Vignette keeps copy legible and fades the clip's edges into the page. */}
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_center,transparent_45%,rgba(0,0,0,0.45)_100%)]" />
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-1/2 bg-gradient-to-t from-night via-night/60 to-transparent" />

        <div className="absolute inset-x-0 bottom-0 mx-auto max-w-7xl px-4 pb-16 sm:px-6 sm:pb-20">
          <div className="relative h-[13rem] sm:h-[16rem]">
            {BEATS.map((b, i) => <Beat key={b.line} p={p} beat={b} first={i === 0} last={i === BEATS.length - 1} />)}
          </div>
        </div>

        <motion.div style={{ opacity: hintOpacity }} className="pointer-events-none absolute inset-x-0 bottom-5 flex justify-center">
          <span className="flex items-center gap-2 text-xs uppercase tracking-[0.2em] text-night-muted">
            Scroll <span className="scroll-hint inline-block">↓</span>
          </span>
        </motion.div>

        <a href={`#${nextId}`} className="absolute right-4 top-20 rounded-full border border-white/15 bg-white/5 px-3 py-1.5 text-xs text-night-ink backdrop-blur transition-colors hover:bg-white/10 sm:right-6">
          Skip intro
        </a>

        <div className="absolute inset-x-0 bottom-0 h-0.5 bg-white/10">
          <motion.div className="h-full origin-left bg-lime" style={{ transform: barTransform }} />
        </div>
      </motion.div>
    </section>
  );
}

function Beat({ p, beat, first, last }: { p: MotionValue<number>; beat: (typeof BEATS)[number]; first: boolean; last: boolean }) {
  const f = 0.035; // fade window
  const input = first ? [0, beat.to - f, beat.to] : last ? [beat.from, beat.from + f, 1] : [beat.from, beat.from + f, beat.to - f, beat.to];
  const opacity = useTransform(p, input, first ? [1, 1, 0] : last ? [0, 1, 1] : [0, 1, 1, 0]);
  const transform = useTransform(p, input,
    first ? ["translateY(0px)", "translateY(0px)", "translateY(-28px)"]
      : last ? ["translateY(28px)", "translateY(0px)", "translateY(0px)"]
        : ["translateY(28px)", "translateY(0px)", "translateY(0px)", "translateY(-28px)"]);
  const Heading = first ? "h1" : "p";
  return (
    <motion.div style={{ opacity, transform }} className="absolute inset-x-0 bottom-0" aria-hidden={!first}>
      <p className="chip mb-4 !border-white/15 !bg-white/5 text-night-ink">{beat.kicker}</p>
      <Heading className="display max-w-3xl text-5xl leading-[1.02] text-night-ink sm:text-7xl">
        {beat.line} <em className="text-lime">{beat.em}</em>
      </Heading>
    </motion.div>
  );
}

// Reduced motion: no scrubbing or movement — the finished frame with all the copy.
function StaticHero({ nextId }: { nextId: string }) {
  return (
    <section className="relative -mt-16 flex min-h-[100svh] items-end overflow-hidden bg-night" aria-label="ShopWise introduction">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/media/hero-app-final.jpg" alt="" className="absolute inset-0 h-full w-full object-cover" />
      <div className="absolute inset-0 bg-gradient-to-t from-night via-night/60 to-transparent" />
      <div className="relative mx-auto w-full max-w-7xl px-4 pb-16 sm:px-6">
        <h1 className="display max-w-3xl text-5xl leading-[1.02] text-night-ink sm:text-7xl">
          Every product you look at, <em className="text-lime">wherever you shop.</em>
        </h1>
        <ul className="mt-5 space-y-1 text-lg text-night-muted">
          {BEATS.slice(1).map((b) => <li key={b.line}>{b.line} {b.em}</li>)}
        </ul>
        <a href={`#${nextId}`} className="btn btn-accent mt-7">Explore ShopWise AI</a>
      </div>
    </section>
  );
}
