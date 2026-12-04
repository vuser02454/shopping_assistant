"use client";

import { motion, useScroll, useTransform } from "framer-motion";
import { useMemo, useRef, useSyncExternalStore } from "react";
import { subscribeTheme } from "./ThemeSwitcher";
import { Choices, groupColor, inr } from "@/lib/api";
import { InterestOverTime, LabelledBars, MonthlySpend } from "./charts";
import { Counter, Empty, GroupDot, ProductArt, Reveal, StaggerText } from "./ui";

export default function OldExperience({ data, onNext, showBudget = true }: { data: Choices | null; onNext: () => void; showBudget?: boolean }) {
  if (!data) return <div className="mx-auto max-w-5xl px-6 py-32 text-center text-muted">Reading your shopping story…</div>;
  return (
    <main className="lg:pl-48">
      <Identity data={data} showBudget={showBudget} />
      <Interests data={data} showBudget={showBudget} />
      <History data={data} />
      <Transition onNext={onNext} />
    </main>
  );
}

function Identity({ data, showBudget }: { data: Choices; showBudget: boolean }) {
  const ref = useRef<HTMLElement>(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start start", "end start"] });
  const y1 = useTransform(scrollYProgress, [0, 1], [0, -80]);
  const y2 = useTransform(scrollYProgress, [0, 1], [0, -160]);
  const id = data.identity;
  const art = id.most_purchased.slice(0, 5);
  const current = [...data.interests.primary, ...data.interests.secondary];
  return (
    <section id="choices" ref={ref} className="relative mx-auto flex min-h-[92vh] max-w-6xl scroll-mt-32 flex-col justify-center px-4 py-20 sm:px-6">
      <div aria-hidden className="pointer-events-none absolute inset-0 hidden overflow-hidden md:block">
        {art.map((m, i) => (
          <motion.div key={m.product.id} style={{ y: i % 2 ? y2 : y1, right: `${4 + i * 9}%`, top: `${12 + (i % 3) * 22}%` }} className="absolute opacity-80">
            <motion.div initial={{ opacity: 0, scale: 0.8 }} animate={{ opacity: 1, scale: 1 }} transition={{ delay: 0.3 + i * 0.1 }}>
              <ProductArt product={m.product} size="sm" />
            </motion.div>
          </motion.div>
        ))}
      </div>
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-accent">Chapter 1 · Your shopping identity</p>
      <h1 className="display mt-4 max-w-3xl text-6xl leading-none sm:text-8xl"><StaggerText text="Every purchase tells a story." /></h1>
      <p className="mt-6 max-w-xl text-lg text-ink-2">
        {data.customer.kind === "registered" ? data.customer.display_name : "This session"} · built only from your actual activity on ShopWise.
      </p>
      <div className="mt-12 grid grid-cols-2 gap-4 md:grid-cols-4">
        {[
          { label: "Products explored", value: id.products_explored },
          { label: "Orders placed", value: id.total_purchases },
          { label: "Items purchased", value: id.items_purchased },
          // Spending: experiment 2's variant B only.
          ...(showBudget ? [{ label: "Total spent", value: Number(id.total_spend), prefix: "₹" }] : []),
        ].map((s, i) => (
          <Reveal key={s.label} delay={i * 0.08} className="card p-5">
            <p className="text-xs text-muted">{s.label}</p>
            <Counter value={s.value} prefix={s.prefix} className="display mt-1 block text-5xl" />
          </Reveal>
        ))}
      </div>
      <Reveal delay={0.3} className="mt-6 flex flex-wrap gap-6 text-sm">
        <div>
          <p className="text-xs text-muted">Favourite categories</p>
          <p className="mt-1 flex flex-wrap gap-2">{id.favourite_categories.length ? id.favourite_categories.map((g) => <span key={g} className="chip"><GroupDot group={g} />{g}</span>) : "—"}</p>
        </div>
        <div>
          <p className="text-xs text-muted">Current interests</p>
          <p className="mt-1 flex flex-wrap gap-2">{current.length ? current.map((g) => <span key={g} className="chip"><GroupDot group={g} />{g}</span>) : <span className="text-muted">Browse to build this</span>}</p>
        </div>
      </Reveal>
    </section>
  );
}

function Interests({ data, showBudget }: { data: Choices; showBudget: boolean }) {
  const groups = useMemo(() => {
    const set = new Set<string>();
    data.interest_over_time.forEach((w) => Object.keys(w).forEach((k) => k !== "week" && set.add(k)));
    return [...set];
  }, [data]);
  const p = data.interests;
  return (
    <section className="mx-auto grid max-w-6xl gap-10 px-4 py-24 sm:px-6 lg:grid-cols-[0.9fr_1.1fr]">
      <div className="lg:sticky lg:top-40 lg:self-start">
        <p className="text-xs font-semibold uppercase tracking-[0.2em] text-accent">Understanding your interests</p>
        <h2 className="display mt-3 text-5xl leading-tight">What you keep coming back to.</h2>
        <p className="mt-4 text-ink-2">Shares come from your views, clicks, searches, wishlist, cart and purchases. Recent activity counts more.</p>
        <div className="mt-6 space-y-2 text-sm">
          {[["Primary", p.primary], ["Secondary", p.secondary], ["Emerging", p.emerging], ["Declining", p.declining]].map(([label, list]) => (
            <p key={label as string} className="flex flex-wrap items-center gap-2">
              <span className="w-24 text-muted">{label as string}</span>
              {(list as string[]).length ? (list as string[]).map((g) => <span key={g} className="chip"><GroupDot group={g} />{g}</span>) : <span className="text-muted">—</span>}
            </p>
          ))}
        </div>
      </div>
      <div className="space-y-8">
        <Reveal className="card p-6">
          <h3 className="font-semibold">Category distribution</h3>
          <p className="mb-4 text-xs text-muted">Share of all your shopping interactions</p>
          {data.category_distribution.length ? (
            <LabelledBars rows={data.category_distribution.map((c) => ({ label: c.group, value: Math.round(c.share * 100) }))} format={(v) => `${v}%`} />
          ) : <Empty>No activity yet.</Empty>}
        </Reveal>
        <Reveal className="card p-6">
          <h3 className="font-semibold">Interest changes over time</h3>
          <p className="mb-2 text-xs text-muted">Interactions per week, by category</p>
          {data.interest_over_time.length ? <InterestOverTime data={data.interest_over_time} groups={groups} /> : <Empty>No activity yet.</Empty>}
        </Reveal>
        {showBudget && (
          <Reveal className="card p-6">
            <h3 className="font-semibold">Monthly shopping activity</h3>
            <p className="mb-2 text-xs text-muted">Actual spend from completed orders</p>
            {data.monthly_activity.some((m) => m.spend) ? <MonthlySpend data={data.monthly_activity} /> : <Empty>No purchases yet.</Empty>}
          </Reveal>
        )}
      </div>
    </section>
  );
}

function History({ data }: { data: Choices }) {
  const timeline = data.purchase_timeline.slice(0, 24);
  return (
    <section className="mx-auto max-w-6xl px-4 py-24 sm:px-6">
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-accent">Your shopping history</p>
      <h2 className="display mt-3 max-w-2xl text-5xl leading-tight">Some things you buy once. Others, again and again.</h2>
      <div className="mt-12 grid gap-10 lg:grid-cols-[1.2fr_0.8fr]">
        <ol className="relative border-l border-line-strong pl-6">
          {timeline.length === 0 && <Empty>No purchases yet. Your timeline appears after your first order.</Empty>}
          {timeline.map((t, i) => {
            const repeated = t.repeat_count >= 3;
            return (
              <motion.li key={`${t.order_id}-${t.product.id}`} initial={{ opacity: 0, x: -16 }} whileInView={{ opacity: 1, x: 0 }}
                viewport={{ once: true, margin: "-5% 0px" }} transition={{ duration: 0.5, delay: (i % 6) * 0.04 }} className="relative mb-5">
                <span className="absolute -left-[31px] top-4 h-3 w-3 rounded-full border-2 border-bg" style={{ background: repeated ? groupColor(t.product.category.group) : "var(--line-strong)" }} />
                <div className={`card flex items-center gap-4 p-3 ${repeated ? "ring-1 ring-accent/20" : ""}`}>
                  <ProductArt product={t.product} size="sm" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{t.product.name}</p>
                    <p className="num text-xs text-muted">
                      {new Date(t.date).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })} · {t.quantity} × {inr(t.unit_price)}
                    </p>
                  </div>
                  {repeated ? <span className="chip text-accent">Bought {t.repeat_count}×</span> : t.repeat_count === 1 ? <span className="chip">Once</span> : <span className="chip">{t.repeat_count}×</span>}
                </div>
              </motion.li>
            );
          })}
        </ol>
        <div className="space-y-6">
          <Reveal className="card p-5">
            <h3 className="font-semibold">Most frequently purchased</h3>
            <ul className="mt-3 space-y-2">
              {data.identity.most_purchased.map((m) => (
                <li key={m.product.id} className="flex items-center justify-between text-sm">
                  <span className="flex items-center gap-2"><span>{m.product.image}</span>{m.product.name}</span>
                  <span className="num text-muted">{m.times} orders</span>
                </li>
              ))}
              {!data.identity.most_purchased.length && <li className="text-sm text-muted">—</li>}
            </ul>
          </Reveal>
          <ListCard title="Recently viewed" items={data.recently_viewed.map((p) => `${p.image} ${p.name}`)} />
          <ListCard title="Search history" items={data.searches.map((s) => `“${s.query}”`)} />
          <ListCard title="Seen on your screen" items={(data.screen_detections ?? []).map((d) => `${d.matched_product ? d.matched_product.image + " " : ""}${d.detected_name}${d.site ? ` · ${d.site}` : ""}`)} />
          <ListCard title="Wishlist" items={data.wishlist.map((p) => `${p.image} ${p.name}`)} />
          <ListCard title="Cart activity" items={data.cart_activity.map((c) => `${c.type === "add_to_cart" ? "Added" : "Removed"} ${c.product.name}`)} />
        </div>
      </div>
    </section>
  );
}

function ListCard({ title, items }: { title: string; items: string[] }) {
  return (
    <Reveal className="card p-5">
      <h3 className="font-semibold">{title}</h3>
      {items.length ? (
        <ul className="mt-3 space-y-1.5 text-sm text-ink-2">{items.slice(0, 6).map((t, i) => <li key={i} className="truncate">{t}</li>)}</ul>
      ) : <p className="mt-2 text-sm text-muted">Nothing yet.</p>}
    </Reveal>
  );
}

function Transition({ onNext }: { onNext: () => void }) {
  const ref = useRef<HTMLElement>(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start end", "end end"] });
  // The page fades into the chapter colour: a chapter layer fades in, and the text moves from the page's type colour
  // to the chapter's (both read from the active theme, and again when the theme changes).
  const ink = useThemeColors();
  const layer = useTransform(scrollYProgress, [0, 0.8], [0, 1]);
  const color = useTransform(scrollYProgress, [0.3, 0.8], [ink.page, ink.chapter]);
  return (
    <motion.section ref={ref} style={{ color }} className="relative isolate flex min-h-[90vh] flex-col items-center justify-center px-6 pb-24 text-center lg:-ml-48 lg:pl-48">
      <motion.div aria-hidden style={{ opacity: layer }} className="absolute inset-0 -z-10 bg-night" />
      <p className="display text-4xl sm:text-6xl"><StaggerText text="You know what you’ve bought." /></p>
      <p className="display mt-4 max-w-3xl text-4xl italic sm:text-6xl"><StaggerText text="But do you know what you’ll need next month?" /></p>
      <Reveal delay={0.4}>
        <button onClick={onNext} className="btn btn-primary mt-10 !px-6 !py-3">Switch to the New Experience →</button>
      </Reveal>
    </motion.section>
  );
}

/** The active theme's page and chapter type colours, as resolved values (motion values can't animate CSS variables). */
function useThemeColors() {
  const key = useSyncExternalStore(subscribeTheme, () => {
    const st = getComputedStyle(document.documentElement);
    return `${st.getPropertyValue("--text-primary").trim() || "#29251f"}|${st.getPropertyValue("--chapter-text").trim() || "#29251f"}`;
  }, () => "#29251f|#29251f");
  const [page, chapter] = key.split("|");
  return { page, chapter };
}
