"use client";

// Landing story, scenes 2–6 (scene 1 is ScrollVideoHero). Each scene pins its visual while the
// copy and the mock UI advance with scroll. All figures here are an illustrative example and are
// labelled as such; the customer's real data lives in /me.

import { motion, MotionValue, useInView, useMotionValue, useScroll, useSpring, useTransform } from "framer-motion";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import Reveal from "@/components/Reveal";
import { CrossHeading, Split, SplitCell } from "@/components/Split";
import { groupColor, inr } from "@/lib/api";
import { useDesktopAssistant } from "@/lib/desktop";
import { usePrefersReducedMotion } from "@/lib/motion";

function useSceneProgress(ref: React.RefObject<HTMLElement | null>) {
  const reduce = usePrefersReducedMotion();
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start 0.65", "end end"] });
  const done = useMotionValue(1);
  return reduce ? done : scrollYProgress; // reduced motion: show each scene's finished state
}

// Fades and lifts an element in once progress passes `at`.
function useAppear(p: MotionValue<number>, at: number, span = 0.06, dy = 14) {
  const opacity = useTransform(p, [at, at + span], [0, 1]);
  const transform = useTransform(p, [at, at + span], [`translateY(${dy}px)`, "translateY(0px)"]);
  return { opacity, transform };
}

function Example() {
  return <span className="chip !py-0.5 text-[11px] text-muted">Illustrative example</span>;
}

// A scene is one split composition (40/60, alternating white|black and black|white). The headline
// spans the full width and crosses the boundary (dark over white, white over black, see Split.tsx);
// the supporting copy sits on the left half and the visual on the right. Cards on black stay white.
// `pin={false}` lets a tall scene scroll normally. Pinning also needs a screen at least 800px tall (`pin:` variant);
// shorter screens scroll every scene normally so nothing is cut off.
function Scene({ sceneRef, n, kicker, title, body, tall = "pin:h-[230vh]", pin = true, flip = false, extra, children }: {
  sceneRef: React.RefObject<HTMLElement | null>; n: number; kicker: string; title: React.ReactNode; body: string; tall?: string;
  pin?: boolean; flip?: boolean; extra?: React.ReactNode; children: React.ReactNode;
}) {
  const left = flip ? "black" : "white";
  const right = flip ? "white" : "black";
  return (
    <section ref={sceneRef} className={`relative ${pin ? tall : ""}`}>
      <div className={pin ? "pin:sticky pin:top-0 pin:h-screen" : ""}>
        <Split left={left} right={right} at={40} className={pin ? "lg:py-24 pin:h-full pin:content-center pin:py-0 pin:pt-16" : "lg:min-h-screen lg:content-center lg:py-28"}>
          {/* Title and its copy read as one block that crosses the boundary (Inter for the copy, as before). */}
          <CrossHeading tone={left} className="px-4 pt-24 sm:px-10 lg:px-16 lg:pt-0">
            <Reveal><p className="text-xs font-semibold uppercase tracking-[0.22em]"><span className="num">0{n}</span> · {kicker}</p></Reveal>
            <Reveal delay={0.06}><h2 className="display mt-4 text-[clamp(2.9rem,6.2vw,7.25rem)] leading-[0.95]">{title}</h2></Reveal>
            <Reveal delay={0.12}><p className={`mt-6 max-w-[52rem] text-base leading-relaxed sm:text-lg xl:text-xl ${flip ? "text-night-muted" : "text-ink-2"}`}>{body}</p></Reveal>
          </CrossHeading>
          <SplitCell side="left" tone={left} className={`px-4 sm:px-10 lg:px-16 ${extra ? "pb-12 pt-8 lg:pb-0" : "pb-6 lg:pb-0"}`}>
            {extra && <Reveal delay={0.18} className="lg:pt-8">{extra}</Reveal>}
          </SplitCell>
          <SplitCell side="right" tone={right} dark={false} className="flex items-start px-4 py-14 sm:px-10 lg:px-16 lg:py-0 lg:pt-8">
            <Reveal delay={0.1} y={40} className="mx-auto w-full max-w-2xl">{children}</Reveal>
          </SplitCell>
        </Split>
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ 02 Understand
const SIGNALS = [
  { at: 0.1, kind: "Search", text: "“running shoes”", group: "Fitness" },
  { at: 0.26, kind: "View", text: "Trail running sneakers", group: "Fitness" },
  { at: 0.42, kind: "Cart", text: "Whey protein, 1 kg", group: "Fitness" },
  { at: 0.58, kind: "View", text: "Wireless earbuds", group: "Electronics" },
];
const PROFILE = [
  { group: "Electronics", v: [52, 41, 34] },
  { group: "Fitness", v: [12, 30, 44] },
  { group: "Gaming", v: [28, 19, 10] },
  { group: "Groceries", v: [8, 10, 12] },
];
const PROFILE_AT = [0.05, 0.45, 0.8];

function SignalRow({ p, s }: { p: MotionValue<number>; s: (typeof SIGNALS)[number] }) {
  const style = useAppear(p, s.at);
  return (
    <motion.li style={style} className="flex items-center gap-3 text-sm">
      <span className="w-12 shrink-0 text-[11px] font-semibold uppercase tracking-wider text-muted">{s.kind}</span>
      <span className="flex-1 truncate">{s.text}</span>
      <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: groupColor(s.group) }} />
    </motion.li>
  );
}

function ProfileBar({ p, row }: { p: MotionValue<number>; row: (typeof PROFILE)[number] }) {
  const transform = useTransform(p, PROFILE_AT, row.v.map((v) => `scaleX(${v / 100})`));
  const pct = useTransform(p, PROFILE_AT, row.v);
  const label = useTransform(pct, (v) => `${Math.round(v)}%`);
  const emerging = useTransform(p, [0.46, 0.52], [0, 1]);
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between text-sm">
        <span className="flex items-center gap-2 font-medium">
          <span className="h-2 w-2 rounded-full" style={{ background: groupColor(row.group) }} />{row.group}
          {row.group === "Fitness" && <motion.span style={{ opacity: emerging }} className="chip !py-0.5 text-[11px] text-accent">Emerging ↑</motion.span>}
        </span>
        <motion.span className="num text-xs text-muted">{label}</motion.span>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-black/5">
        <motion.div className="h-full origin-left rounded-full" style={{ background: groupColor(row.group), transform }} />
      </div>
    </div>
  );
}

function UnderstandScene() {
  const ref = useRef<HTMLElement>(null);
  const p = useSceneProgress(ref);
  return (
    <Scene sceneRef={ref} n={2} kicker="Understand" title={<>Your interests are <em className="text-accent">constantly changing.</em></>}
      body="Searches, product views and cart activity are read as they happen, and your interest profile is re-weighed in real time. Browsing and buying are always kept apart.">
      <div className="card p-6 shadow-[0_30px_80px_-40px_rgba(0,0,0,0.35)]">
        <div className="flex items-center justify-between">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted">Live interest profile</p>
          <Example />
        </div>
        <div className="mt-6 grid gap-8 sm:grid-cols-[1fr_1.1fr]">
          <div>
            <p className="mb-3 text-xs text-muted">Latest signals</p>
            <ul className="space-y-3">{SIGNALS.map((s) => <SignalRow key={s.text} p={p} s={s} />)}</ul>
          </div>
          <div className="space-y-4">{PROFILE.map((r) => <ProfileBar key={r.group} p={p} row={r} />)}</div>
        </div>
      </div>
    </Scene>
  );
}

// ------------------------------------------------------------------ 03 Detect
function Ring({ p, at }: { p: MotionValue<number>; at: number }) {
  const opacity = useTransform(p, [at, at + 0.05], [0, 1]);
  return <motion.span style={{ opacity }} className="pointer-events-none absolute -inset-1.5 rounded-lg border-2 border-black" aria-hidden />;
}

// Inside the desktop app this scene can start the real assistant.
function StartAssistant() {
  const desktop = useDesktopAssistant();
  if (!desktop) return null;
  const on = !!desktop.state?.running;
  return (
    <button className="btn btn-accent" disabled={on} onClick={() => desktop.start()}>
      {on ? <><span className="live-dot h-2 w-2 rounded-full bg-ink" /> Assistant is watching</> : "Start Shopping Assistant"}
    </button>
  );
}

function DetectScene() {
  const ref = useRef<HTMLElement>(null);
  const p = useSceneProgress(ref);
  const scanTransform = useTransform(p, [0.08, 0.4], ["translateY(-100%)", "translateY(700%)"]);
  const scanOpacity = useTransform(p, [0.06, 0.1, 0.36, 0.42], [0, 1, 1, 0]);
  const panelOpacity = useTransform(p, [0.46, 0.56], [0, 1]);
  const panelTransform = useTransform(p, [0.46, 0.56], ["translateX(32px)", "translateX(0px)"]);
  const askOpacity = useTransform(p, [0.66, 0.72], [1, 0]);
  const statusOpacity = useTransform(p, [0.7, 0.76], [0, 1]);
  return (
    <Scene sceneRef={ref} n={3} flip kicker="Detect" title={<>Your shopping companion, <em className="text-accent">wherever you shop.</em></>}
      body="Share a whole screen or a single window. ShopWise Assistant reads it on your computer, spots the product and price, and asks before saving anything. Screenshots never leave your device."
      extra={<StartAssistant />}>
      <div className="relative pb-24 sm:pb-10 lg:pr-16">
        {/* The shopping site the customer chose to share */}
        <div className="card overflow-hidden shadow-[0_30px_80px_-40px_rgba(0,0,0,0.35)]">
          <div className="flex items-center gap-2 border-b border-line bg-surface-2 px-4 py-2.5">
            <span className="h-2.5 w-2.5 rounded-full bg-black/10" /><span className="h-2.5 w-2.5 rounded-full bg-black/10" /><span className="h-2.5 w-2.5 rounded-full bg-black/10" />
            <span className="ml-3 truncate rounded-full bg-surface px-3 py-1 text-xs text-muted">shop.example.com/audio/headphones</span>
          </div>
          <div className="relative grid gap-5 p-5 sm:grid-cols-[0.9fr_1.1fr]">
            <motion.div style={{ transform: scanTransform, opacity: scanOpacity }} aria-hidden
              className="pointer-events-none absolute inset-x-0 top-0 z-10 h-12 bg-gradient-to-b from-transparent via-black/10 to-transparent" />
            <div className="flex aspect-square items-center justify-center rounded-2xl bg-gradient-to-br from-surface-2 to-[#e5e5e5] text-7xl" aria-hidden>🎧</div>
            <div className="flex flex-col">
              <p className="text-[11px] uppercase tracking-wider text-muted">Audio · Headphones</p>
              <p className="relative mt-1 self-start text-lg font-semibold leading-snug">Aurora Wireless Headphones<Ring p={p} at={0.22} /></p>
              <p className="mt-1 text-xs text-muted">★★★★☆ 2,184 ratings</p>
              <p className="num relative mt-3 self-start text-2xl font-semibold">₹4,999<Ring p={p} at={0.28} /></p>
              <div className="mt-auto flex gap-2 pt-5">
                <span className="btn btn-primary relative !py-2 text-xs">Add to cart<Ring p={p} at={0.34} /></span>
                <span className="btn btn-ghost !py-2 text-xs">Buy now</span>
              </div>
            </div>
          </div>
        </div>

        {/* ShopWise Assistant docked on the right */}
        <motion.div style={{ opacity: panelOpacity, transform: panelTransform }}
          className="night absolute -bottom-2 right-0 w-[min(310px,88%)] rounded-3xl bg-night p-4 text-night-ink shadow-2xl ring-1 ring-white/10 sm:-bottom-6">
          <div className="flex items-center justify-between text-[11px]">
            <span className="flex items-center gap-2 text-night-muted"><span className="live-dot h-2 w-2 rounded-full bg-lime" />Watching: browser window</span>
            <span className="flex gap-2 text-night-muted"><span>Pause</span><span>Stop</span></span>
          </div>
          <div className="mt-3 grid">
            <motion.div style={{ opacity: askOpacity }} className="[grid-area:1/1]">
              <p className="display text-xl leading-tight">Looks like you’re exploring <em className="text-lime">headphones.</em></p>
              <dl className="mt-3 space-y-1 text-xs">
                <div className="flex justify-between gap-3"><dt className="text-night-muted">Product</dt><dd className="truncate">Aurora Wireless Headphones</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-night-muted">Price</dt><dd className="num">₹4,999</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-night-muted">Website</dt><dd>shop.example.com</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-night-muted">Confidence</dt><dd className="text-right">High: name, price and “Add to cart”</dd></div>
              </dl>
              <div className="mt-3 flex gap-1.5">
                <span className="btn btn-accent flex-1 !px-2 !py-1.5 text-[11px]">Save to ShopWise</span>
                <span className="btn btn-ghost !px-2.5 !py-1.5 text-[11px]">Edit</span>
                <span className="btn btn-ghost !px-2.5 !py-1.5 text-[11px]">Ignore</span>
              </div>
            </motion.div>
            <motion.div style={{ opacity: statusOpacity }} className="[grid-area:1/1]" aria-hidden>
              <p className="display text-xl leading-tight">What is the current status?</p>
              <div className="mt-3 space-y-1.5 text-xs">
                <p className="rounded-xl bg-lime px-3 py-2 font-semibold text-ink">Interested ✓</p>
                <p className="rounded-xl border border-white/15 px-3 py-2">Added to cart</p>
                <p className="rounded-xl border border-white/15 px-3 py-2">Bought</p>
              </div>
              <p className="mt-2 text-[11px] text-night-muted">“Bought” is never chosen for you.</p>
            </motion.div>
          </div>
        </motion.div>
      </div>
    </Scene>
  );
}

// ------------------------------------------------------------------ 04 Predict
const AXIS = 90; // days shown; "today" sits at day 60
const TODAY = 60;
const HISTORY = [
  { name: "Milk, 1 L", group: "Groceries", buys: [32, 39, 46, 53, 60], next: 67, rhythm: "Every ~7 days · 5 purchases", conf: "Steady", restock: "Restock in about 7 days" },
  { name: "Whey protein, 1 kg", group: "Fitness", buys: [27, 58], next: 89, rhythm: "~31 days apart · 2 purchases", conf: "Uncertain", restock: "Possible restock in ~4 weeks" },
  { name: "Shampoo, 340 ml", group: "Personal Care", buys: [44], next: null, rhythm: "Bought once", conf: "Not a pattern", restock: "No prediction from one purchase" },
];
const atFor = (day: number) => 0.06 + (day / TODAY) * 0.5;
const x = (day: number) => `${(day / AXIS) * 100}%`;

function Dot({ p, day, color }: { p: MotionValue<number>; day: number; color: string }) {
  const at = atFor(day);
  const opacity = useTransform(p, [at, at + 0.04], [0, 1]);
  const transform = useTransform(p, [at, at + 0.04], ["translate(-50%,-50%) scale(0.5)", "translate(-50%,-50%) scale(1)"]);
  return <motion.span style={{ left: x(day), opacity, transform, background: color }} className="absolute top-1/2 h-3 w-3 rounded-full ring-2 ring-surface" />;
}

function PredictRow({ p, row }: { p: MotionValue<number>; row: (typeof HISTORY)[number] }) {
  const color = groupColor(row.group);
  const last = row.buys[row.buys.length - 1];
  const nextOpacity = useTransform(p, [0.64, 0.72], [0, 1]);
  const dashTransform = useTransform(p, [0.64, 0.74], ["scaleX(0)", "scaleX(1)"]);
  return (
    <div className="py-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="flex items-center gap-2 text-sm font-semibold"><span className="h-2 w-2 rounded-full" style={{ background: color }} />{row.name}</p>
        <span className={`chip !py-0.5 text-[11px] ${row.conf === "Steady" ? "text-accent" : "text-muted"}`}>{row.conf}</span>
      </div>
      <div className="relative mt-3 h-6">
        <span className="absolute inset-x-0 top-1/2 h-px bg-line-strong" />
        {row.next !== null && (
          <motion.span style={{ left: x(last), width: `${((row.next - last) / AXIS) * 100}%`, transform: dashTransform }}
            className="absolute top-1/2 origin-left border-t-2 border-dashed" aria-hidden>
            <span className="sr-only">estimated</span>
          </motion.span>
        )}
        {row.buys.map((d) => <Dot key={d} p={p} day={d} color={color} />)}
        {row.next !== null && (
          <motion.span style={{ left: x(row.next), opacity: nextOpacity, borderColor: color }}
            className="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-dashed bg-surface" />
        )}
      </div>
      <motion.p style={{ opacity: nextOpacity }} className="mt-2 flex flex-wrap justify-between gap-2 text-xs text-muted">
        <span>{row.rhythm}</span><span className="text-ink-2">{row.restock}</span>
      </motion.p>
    </div>
  );
}

function PredictScene() {
  const ref = useRef<HTMLElement>(null);
  const p = useSceneProgress(ref);
  return (
    <Scene sceneRef={ref} n={4} kicker="Predict" title={<>Know what you <em className="text-accent">may need next.</em></>}
      body="Only confirmed purchases count. ShopWise finds what you buy on a rhythm and estimates when you’ll run out. One purchase is never a pattern, and irregular gaps lower the confidence.">
      <div className="card p-6 shadow-[0_30px_80px_-40px_rgba(0,0,0,0.35)]">
        <div className="flex items-center justify-between">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted">Purchase history → restock estimates</p>
          <Example />
        </div>
        <div className="relative mt-2 divide-y divide-line">
          {HISTORY.map((r) => <PredictRow key={r.name} p={p} row={r} />)}
        </div>
        <div className="relative mt-1 h-5 text-[11px] text-muted">
          {[["60 days ago", 0], ["30 days ago", 30], ["Today", TODAY], ["+30 days", AXIS]].map(([l, d]) => (
            <span key={l} className={`absolute top-0 ${d === 0 ? "" : d === AXIS ? "-translate-x-full" : "-translate-x-1/2"} ${d === TODAY ? "font-semibold text-ink" : ""}`} style={{ left: x(d as number) }}>{l}</span>
          ))}
        </div>
        <p className="mt-4 flex gap-4 text-[11px] text-muted">
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-ink-2" />Confirmed purchase</span>
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full border-2 border-dashed border-ink-2" />Estimated restock</span>
        </p>
      </div>
    </Scene>
  );
}

// ------------------------------------------------------------------ 05 Plan
type PlanItem = { id: string; name: string; group: string; price: number; qty: number; kind: "Predicted need" | "Estimated price" | "Added by you" };
const PLAN: PlanItem[] = [
  { id: "milk", name: "Milk, 1 L", group: "Groceries", price: 68, qty: 4, kind: "Predicted need" },
  { id: "rice", name: "Basmati rice, 5 kg", group: "Groceries", price: 649, qty: 1, kind: "Predicted need" },
  { id: "protein", name: "Whey protein, 1 kg", group: "Fitness", price: 2199, qty: 1, kind: "Predicted need" },
  { id: "shampoo", name: "Shampoo, 340 ml", group: "Personal Care", price: 325, qty: 1, kind: "Estimated price" },
  { id: "earbuds", name: "Wireless earbuds", group: "Electronics", price: 2499, qty: 1, kind: "Added by you" },
];
const BUDGETS = [5000, 6000, 8000];

function Counter({ value }: { value: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const inView = useInView(ref, { once: true, amount: 0.6 });
  const reduce = usePrefersReducedMotion();
  const spring = useSpring(0, { stiffness: 90, damping: 22 });
  const text = useTransform(spring, (v) => inr(Math.round(v)));
  useEffect(() => {
    if (!inView) return;
    if (reduce) spring.jump(value); else spring.set(value);
  }, [inView, value, reduce, spring]);
  return <motion.span ref={ref} className="num">{text}</motion.span>;
}

function PlanScene() {
  const ref = useRef<HTMLElement>(null);
  const [items, setItems] = useState(PLAN);
  const [budget, setBudget] = useState(6000);
  const total = items.reduce((s, i) => s + i.price * i.qty, 0);
  const ratio = total / budget;
  const byGroup = useMemo(() => {
    const m = new Map<string, number>();
    items.forEach((i) => m.set(i.group, (m.get(i.group) ?? 0) + i.price * i.qty));
    return [...m.entries()];
  }, [items]);
  const setQty = (id: string, d: number) => setItems((xs) => xs.map((i) => (i.id === id ? { ...i, qty: Math.max(1, Math.min(20, i.qty + d)) } : i)));
  const meterColor = ratio > 1 ? "var(--bad)" : "var(--ink)";

  return (
    <Scene sceneRef={ref} n={5} flip pin={false} kicker="Plan" title={<>Make next month’s spending <em className="text-accent">intentional.</em></>}
      body="Predicted needs become an editable plan. Change a quantity, drop an item or set a budget. Every total is calculated, never guessed, and nothing is ever bought for you.">
      <div className="card p-6 shadow-[0_30px_80px_-40px_rgba(0,0,0,0.35)]">
        <div className="flex items-center justify-between gap-3">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted">December plan</p>
          <Example />
        </div>
        <div className="mt-4 flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-xs text-muted">Planned spending</p>
            <p className="display text-5xl"><Counter value={total} /></p>
          </div>
          <div className="text-right">
            <p className="mb-1.5 text-xs text-muted">Monthly budget</p>
            <div className="flex gap-1" role="radiogroup" aria-label="Monthly budget">
              {BUDGETS.map((b) => (
                <button key={b} role="radio" aria-checked={budget === b} onClick={() => setBudget(b)}
                  className={`chip num !px-3 !py-1.5 transition-colors ${budget === b ? "!border-ink !bg-ink text-white" : "hover:bg-surface-2"}`}>{inr(b)}</button>
              ))}
            </div>
          </div>
        </div>
        <div className="mt-4 h-2.5 overflow-hidden rounded-full bg-black/5" role="meter" aria-valuemin={0} aria-valuemax={budget} aria-valuenow={total} aria-label="Planned spending against budget">
          <div className="h-full origin-left rounded-full transition-[transform,background-color] duration-300 ease-[cubic-bezier(0.23,1,0.32,1)]"
            style={{ transform: `scaleX(${Math.min(ratio, 1)})`, background: meterColor }} />
        </div>
        <p className="mt-2 text-xs" aria-live="polite" style={{ color: ratio > 0.9 ? meterColor : "var(--muted)" }}>
          {ratio > 1 ? `Over budget by ${inr(total - budget)}. Try removing an item.` : ratio > 0.9 ? `Close to your budget: ${inr(budget - total)} left.` : `${inr(budget - total)} left in your budget.`}
        </p>

        <div className="mt-4 flex h-2 overflow-hidden rounded-full" aria-hidden>
          {byGroup.map(([g, v]) => <span key={g} style={{ flexGrow: v, background: groupColor(g) }} />)}
        </div>
        <p className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted">
          {byGroup.map(([g, v]) => <span key={g} className="flex items-center gap-1"><span className="h-1.5 w-1.5 rounded-full" style={{ background: groupColor(g) }} />{g} <span className="num">{inr(v)}</span></span>)}
        </p>

        <ul className="mt-4 divide-y divide-line">
          {items.map((i) => (
            <li key={i.id} className="flex items-center gap-3 py-2.5 text-sm">
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{i.name}</p>
                <p className="text-[11px] text-muted">{i.kind} · <span className="num">{inr(i.price)}</span> each</p>
              </div>
              <div className="flex items-center rounded-full border border-line-strong">
                <button className="px-2.5 py-1" onClick={() => setQty(i.id, -1)} aria-label={`Fewer ${i.name}`}>−</button>
                <span className="num w-5 text-center text-xs">{i.qty}</span>
                <button className="px-2.5 py-1" onClick={() => setQty(i.id, 1)} aria-label={`More ${i.name}`}>+</button>
              </div>
              <span className="num w-16 text-right text-sm">{inr(i.price * i.qty)}</span>
              <button className="text-xs text-muted underline-offset-2 hover:underline" onClick={() => setItems((xs) => xs.filter((x) => x.id !== i.id))}>Remove</button>
            </li>
          ))}
        </ul>
        {items.length < PLAN.length && (
          <button className="mt-2 text-xs text-accent underline-offset-2 hover:underline" onClick={() => setItems(PLAN)}>Reset example</button>
        )}
      </div>
    </Scene>
  );
}

// ------------------------------------------------------------------ 06 Final reveal
function FinalScene({ ctaHref }: { ctaHref: string }) {
  const ref = useRef<HTMLElement>(null);
  const reduce = usePrefersReducedMotion();
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start end", "end end"] });
  const done = useMotionValue(1);
  const p = reduce ? done : scrollYProgress;
  const textTransform = useTransform(p, [0, 0.75], ["translateY(80px) scale(0.94)", "translateY(0px) scale(1)"]);
  const textOpacity = useTransform(p, [0.1, 0.6], [0, 1]);
  const glowTransform = useTransform(p, [0, 1], ["scale(0.6)", "scale(1.15)"]);

  // Dark header while this dark scene fills the screen (same switch the video intro uses).
  const covering = useInView(ref, { amount: 0.6 });
  useEffect(() => {
    if (!covering) return;
    document.body.dataset.theme = "night";
    return () => { document.body.dataset.theme = "day"; };
  }, [covering]);
  return (
    <section ref={ref} className="night relative flex min-h-[100svh] items-center overflow-hidden bg-night text-night-ink">
      <motion.div aria-hidden style={{ transform: glowTransform }}
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(45%_50%_at_50%_55%,rgba(255,255,255,0.09),transparent_70%)]" />
      <motion.div style={{ transform: textTransform, opacity: textOpacity }} className="relative mx-auto max-w-5xl px-4 text-center sm:px-6">
        <p className="text-xs font-semibold uppercase tracking-[0.22em] text-lime"><span className="num">06</span> · Save</p>
        <h2 className="display mt-5 text-6xl leading-[0.98] sm:text-8xl">Shop smarter.<br /><em className="text-lime">Spend wiser.</em></h2>
        <p className="mx-auto mt-6 max-w-xl text-lg text-night-muted">Understand your interests. Predict your needs. Plan your budget.</p>
        <div className="mt-9 flex flex-wrap justify-center gap-3">
          <Link href={ctaHref} className="btn btn-accent !px-6 !py-3 text-[15px]">Explore ShopWise AI</Link>
          <Link href="/me" className="btn btn-ghost !px-6 !py-3 text-[15px]">See my shopping story</Link>
        </div>
      </motion.div>
    </section>
  );
}

export default function LandingStory({ ctaHref }: { ctaHref: string }) {
  return (
    <div id="story" aria-label="How ShopWise works" className="overflow-x-clip">
      <UnderstandScene />
      <DetectScene />
      <PredictScene />
      <PlanScene />
      <FinalScene ctaHref={ctaHref} />
    </div>
  );
}
