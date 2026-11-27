"use client";

import { AnimatePresence, motion } from "framer-motion";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Reveal, { EASE_OUT } from "@/components/Reveal";
import { CrossHeading, Split, SplitCell } from "@/components/Split";
import { useShop } from "@/components/ShopProvider";
import { GroupDot, ProductArt, Stars } from "@/components/ui";
import { api, Category, groupColor, inr, Product, Recommendations, track } from "@/lib/api";

export default function ShopPage() {
  const { customer, activity, bump, setVariant } = useShop();
  const [products, setProducts] = useState<Product[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [group, setGroup] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Product[] | null>(null);
  const [recs, setRecs] = useState<Recommendations | null>(null);
  const [open, setOpen] = useState<{ product: Product; source: "catalog" | "search" | "recommendation" } | null>(null);
  const shownRef = useRef<{ ids: number[]; clicked: Set<number>; variant?: string }>({ ids: [], clicked: new Set() });

  useEffect(() => {
    api<Product[]>("/products").then(setProducts).catch(() => {});
    api<Category[]>("/categories").then(setCategories).catch(() => {});
  }, []);

  const loadRecs = useCallback(async () => {
    const r = await api<Recommendations>("/recommendations?limit=8");
    // Recommendations shown before but never opened count as skipped.
    const prev = shownRef.current;
    const nextIds = r.items.map((i) => i.product_id);
    prev.ids.filter((id) => !prev.clicked.has(id) && !nextIds.includes(id)).slice(0, 4)
      .forEach((id) => track({ event_type: "skip", product_id: id, source: "recommendation" }));
    shownRef.current = { ids: nextIds, clicked: new Set(), variant: r.variant };
    setRecs(r);
    setVariant(r.variant);
  }, [setVariant]);

  useEffect(() => {
    if (!customer) return;
    const t = setTimeout(() => loadRecs().catch(() => {}), 250);
    return () => clearTimeout(t);
  }, [customer, activity, loadRecs]);

  async function search(e: React.FormEvent) {
    e.preventDefault();
    if (!query.trim()) return setResults(null);
    const found = await api<Product[]>(`/products?q=${encodeURIComponent(query.trim())}`);
    setResults(found);
    await track({ event_type: "search", query: query.trim(), source: "search" });
    bump();
  }

  async function pickGroup(g: string | null) {
    setGroup(g);
    setResults(null);
    if (g) {
      const slug = categories.find((c) => c.group === g)?.slug;
      if (slug) await track({ event_type: "category_view", category_slug: slug, source: "catalog" });
      bump();
    }
  }

  function openProduct(product: Product, source: "catalog" | "search" | "recommendation") {
    if (source === "recommendation") shownRef.current.clicked.add(product.id);
    else track({ event_type: "click", product_id: product.id, source });
    setOpen({ product, source });
  }

  const groups = useMemo(() => [...new Set(categories.map((c) => c.group))], [categories]);
  const visible = results ?? products.filter((p) => !group || p.category.group === group);

  return (
    <>
      {/* Editorial opening: one 60/40 black | off-white composition; the headline crosses the boundary. */}
      <section id="shop">
        <Split left="black" right="off-white" at={60} className="lg:content-start lg:py-24">
          <CrossHeading tone="black" className="px-4 pt-16 sm:px-10 lg:pl-[max(2.5rem,calc((100vw-80rem)/2+1.5rem))] lg:pr-16 lg:pt-0">
            <Reveal><p className="text-xs font-semibold uppercase tracking-[0.22em]">Discover → Understand → Predict → Plan → Save</p></Reveal>
            <Reveal delay={0.06}>
              <h1 className="display mt-5 text-[clamp(3.1rem,7.2vw,8.5rem)] leading-[0.93]">
                Shopping that understands <em>what you need next.</em>
              </h1>
            </Reveal>
            <Reveal delay={0.12}>
              <p className="mt-6 max-w-[60rem] text-base leading-relaxed text-night-muted sm:text-lg xl:text-xl">
                ShopWise learns what you are interested in today, spots what you buy again and again, and helps you plan next month’s budget.
              </p>
            </Reveal>
          </CrossHeading>
          <SplitCell side="left" tone="black" className="px-4 pb-12 pt-8 sm:px-10 lg:pb-0 lg:pl-[max(2.5rem,calc((100vw-80rem)/2+1.5rem))] lg:pr-16 lg:pt-8">
            <Reveal delay={0.18} className="flex flex-wrap gap-3">
              <a href="#catalogue" className="btn btn-primary">Start exploring</a>
              <Link href="/me" className="btn btn-ghost">See my shopping story</Link>
            </Reveal>
          </SplitCell>
          <SplitCell side="right" tone="off-white" className="px-4 py-12 sm:px-10 lg:py-0 lg:pl-12 lg:pr-[max(2.5rem,calc((100vw-80rem)/2+1.5rem))] lg:pt-8">
            <InterestPanel recs={recs} />
          </SplitCell>
        </Split>
      </section>

    <main className="mx-auto max-w-7xl px-4 pb-24 pt-16 sm:px-6">
      <Reveal>
        <RecommendationRail recs={recs} onOpen={(p) => openProduct(p, "recommendation")} />
      </Reveal>

      <section id="catalogue" className="scroll-mt-24 pt-14">
        <Reveal className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <h2 className="display text-4xl">The catalogue</h2>
          <form onSubmit={search} className="flex w-full gap-2 sm:w-96" role="search">
            <input className="field flex-1" placeholder="Search gaming mouse, milk, running…" value={query}
              onChange={(e) => setQuery(e.target.value)} aria-label="Search products" />
            <button className="btn btn-primary !py-2">Search</button>
          </form>
        </Reveal>
        <div className="mt-5 flex gap-2 overflow-x-auto pb-2">
          <button className={`chip shrink-0 !px-4 !py-2 text-sm ${!group && !results ? "!bg-ink text-white" : ""}`} onClick={() => pickGroup(null)}>All</button>
          {groups.map((g) => (
            <button key={g} className={`chip shrink-0 !px-4 !py-2 text-sm ${group === g ? "!bg-ink text-white" : ""}`} onClick={() => pickGroup(g)}>
              <GroupDot group={g} /> {g}
            </button>
          ))}
        </div>
        {results && (
          <p className="mt-3 text-sm text-muted">
            {results.length} results for “{query}” · <button className="underline" onClick={() => setResults(null)}>clear</button>
          </p>
        )}
        <div className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
          {visible.map((p, i) => (
            <ProductCard key={p.id} product={p} index={i} onOpen={() => openProduct(p, results ? "search" : "catalog")} />
          ))}
        </div>
      </section>

      <ProductDrawer key={open?.product.id ?? "closed"} open={open} onClose={() => setOpen(null)} variant={recs?.variant} />
    </main>
    </>
  );
}

function InterestPanel({ recs }: { recs: Recommendations | null }) {
  const p = recs?.profile;
  const groups = (p?.groups ?? []).filter((g) => g.share > 0).slice(0, 5);
  return (
    <motion.aside initial={{ opacity: 0, transform: "translateY(32px) scale(0.97)" }} whileInView={{ opacity: 1, transform: "translateY(0px) scale(1)" }}
      viewport={{ once: true, amount: 0.3 }} transition={{ duration: 0.8, ease: EASE_OUT, delay: 0.15 }}
      className="card p-6" aria-live="polite">
      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted">Live interest engine</p>
        {p && <span className="num text-xs text-muted">{p.interaction_count} signals · confidence {Math.round(p.confidence * 100)}%</span>}
      </div>
      {!groups.length ? (
        <p className="mt-6 text-sm text-ink-2">
          Browse a few products. ShopWise will work out what you are into, in real time.
        </p>
      ) : (
        <div className="mt-5 space-y-3">
          {groups.map((g) => {
            const tags = [
              p!.primary.includes(g.group) && "Primary",
              p!.secondary.includes(g.group) && "Secondary",
              p!.emerging.includes(g.group) && "Emerging ↑",
              p!.declining.includes(g.group) && "Declining ↓",
            ].filter(Boolean);
            return (
              <div key={g.group}>
                <div className="mb-1 flex items-center justify-between text-sm">
                  <span className="flex items-center gap-2 font-medium"><GroupDot group={g.group} />{g.group}</span>
                  <span className="flex items-center gap-2 text-xs text-muted">
                    {tags.map((t) => <span key={String(t)} className="chip !py-0.5">{t}</span>)}
                    <span className="num">{Math.round(g.share * 100)}%</span>
                  </span>
                </div>
                <div className="h-2 overflow-hidden rounded-full bg-black/5">
                  <motion.div layout className="h-full rounded-full" style={{ background: groupColor(g.group) }}
                    animate={{ width: `${Math.round(g.share * 100)}%` }} transition={{ type: "spring", damping: 20 }} />
                </div>
                <p className="mt-1 text-[11px] text-muted">{g.signal === "purchase_intent" ? "Purchase intent (cart, wishlist or purchase)" : "Browsing interest"}</p>
              </div>
            );
          })}
        </div>
      )}
    </motion.aside>
  );
}

function RecommendationRail({ recs, onOpen }: { recs: Recommendations | null; onOpen: (p: Product) => void }) {
  if (!recs) return <div className="card h-72 animate-pulse" />;
  const title = recs.strategy === "personalized" ? "Picked for you, right now" : recs.strategy === "cold_start" ? "Popular to get you started" : "Popular on ShopWise";
  return (
    <section aria-label="Recommendations">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="display text-4xl">{title}</h2>
          <p className="mt-1 text-sm text-muted">
            {recs.strategy === "cold_start" && "Not enough activity yet to personalise. Explore a few products. "}
            {recs.strategy === "opted_out" && "Personalisation is off, so these are general best-sellers. "}
            Ranking is deterministic; each card says why it is here.
          </p>
        </div>
        <span className="chip" title="Assigned by the Flagsmith experiment">
          <span className="h-1.5 w-1.5 rounded-full" style={{ background: recs.variant === "personalized" ? "var(--violet)" : "var(--accent-2)" }} />
          Experiment variation {recs.variant_label}
          {recs.assignment_source === "flagsmith" ? (recs.enrolled ? " · enrolled via Flagsmith" : " · not enrolled") : recs.assignment_source === "opted_out" ? " · opted out" : " · Flagsmith not configured"}
        </span>
      </div>
      <div className="-mx-4 flex snap-x gap-4 overflow-x-auto px-4 pb-4 sm:mx-0 sm:px-0">
        <AnimatePresence mode="popLayout">
          {recs.items.map((r, i) => (
            <motion.button key={r.product_id} layout initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.96 }} transition={{ delay: i * 0.03 }}
              onClick={() => { track({ event_type: "click", product_id: r.product_id, source: "recommendation", variant: recs.variant }); onOpen(r.product); }}
              className="card group w-60 shrink-0 snap-start p-3 text-left transition hover:-translate-y-0.5 hover:shadow-lg">
              <ProductArt product={r.product} />
              <p className="mt-3 line-clamp-1 text-sm font-semibold">{r.product.name}</p>
              <p className="num text-sm text-ink-2">{inr(r.product.price)}</p>
              <p className="mt-2 line-clamp-2 min-h-[2.5em] text-xs text-accent">{r.reason}</p>
            </motion.button>
          ))}
        </AnimatePresence>
      </div>
    </section>
  );
}

function ProductCard({ product, index, onOpen }: { product: Product; index: number; onOpen: () => void }) {
  return (
    <motion.button initial={{ opacity: 0, transform: "translateY(20px)" }} whileInView={{ opacity: 1, transform: "translateY(0px)" }}
      viewport={{ once: true, amount: 0.2 }} transition={{ duration: 0.6, ease: EASE_OUT, delay: (index % 4) * 0.06 }} onClick={onOpen}
      className="card p-3 text-left transition hover:-translate-y-0.5 hover:shadow-lg">
      <ProductArt product={product} />
      <p className="mt-3 text-[11px] uppercase tracking-wider text-muted">{product.category.name}</p>
      <p className="line-clamp-1 text-sm font-semibold">{product.name}</p>
      <div className="mt-1 flex items-center justify-between">
        <span className="num text-sm">{inr(product.price)}</span>
        <Stars rating={product.rating} />
      </div>
    </motion.button>
  );
}

function ProductDrawer({ open, onClose, variant }: {
  open: { product: Product; source: "catalog" | "search" | "recommendation" } | null; onClose: () => void; variant?: string;
}) {
  const { refreshCart, refreshWishlist, wishlist, bump, setCartOpen } = useShop();
  const opened = useRef<number>(0);
  const [qty, setQty] = useState(1);

  useEffect(() => {
    if (!open) return;
    opened.current = Date.now();
    track({ event_type: "view", product_id: open.product.id, source: open.source });
  }, [open]);

  async function close() {
    if (open) {
      const seconds = (Date.now() - opened.current) / 1000;
      if (seconds >= 2) await track({ event_type: "dwell", product_id: open.product.id, dwell_seconds: Math.min(seconds, 3600), source: open.source });
      bump();
    }
    onClose();
  }
  const exp = open?.source === "recommendation" ? variant : undefined;
  async function addToCart() {
    if (!open) return;
    await api("/cart", { method: "POST", json: { product_id: open.product.id, quantity: qty, source: open.source === "search" ? "search" : open.source, variant: exp } });
    await refreshCart();
    await close();
    setCartOpen(true);
  }
  async function toggleWish() {
    if (!open) return;
    await api("/wishlist", { method: "POST", json: { product_id: open.product.id, source: open.source === "search" ? "search" : open.source, variant: exp } });
    await refreshWishlist();
    bump();
  }
  const p = open?.product;
  return (
    <AnimatePresence>
      {p && (
        <>
          <motion.div className="fixed inset-0 z-50 bg-black/30" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={close} />
          <motion.div role="dialog" aria-label={p.name}
            className="fixed inset-x-0 bottom-0 z-50 mx-auto max-h-[90vh] max-w-3xl overflow-y-auto rounded-t-3xl bg-surface p-6 shadow-2xl sm:bottom-6 sm:rounded-3xl"
            initial={{ y: "100%" }} animate={{ y: 0 }} exit={{ y: "100%" }} transition={{ type: "spring", damping: 30, stiffness: 280 }}>
            <div className="grid gap-6 sm:grid-cols-2">
              <ProductArt product={p} size="lg" />
              <div className="flex flex-col">
                <p className="text-xs uppercase tracking-wider text-muted">{p.brand} · {p.category.name}</p>
                <h3 className="display mt-1 text-3xl">{p.name}</h3>
                <div className="mt-2 flex items-center gap-3">
                  <span className="num text-2xl font-semibold">{inr(p.price)}</span>
                  <span className="text-sm text-muted">/ {p.unit}</span>
                  <Stars rating={p.rating} />
                  <span className="num text-xs text-muted">({p.rating_count.toLocaleString("en-IN")})</span>
                </div>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {p.tags.map((t) => <span key={t} className="chip">{t}</span>)}
                </div>
                <div className="mt-auto flex items-center gap-2 pt-6">
                  <div className="flex items-center rounded-full border border-line-strong">
                    <button className="px-3 py-2" onClick={() => setQty(Math.max(1, qty - 1))} aria-label="Decrease quantity">−</button>
                    <span className="num w-6 text-center">{qty}</span>
                    <button className="px-3 py-2" onClick={() => setQty(Math.min(50, qty + 1))} aria-label="Increase quantity">+</button>
                  </div>
                  <button className="btn btn-primary flex-1" onClick={addToCart}>Add to cart</button>
                  <button className="btn btn-ghost" onClick={toggleWish} aria-pressed={wishlist.includes(p.id)}>
                    {wishlist.includes(p.id) ? "♥ Saved" : "♡ Wishlist"}
                  </button>
                </div>
                <button className="mt-3 text-sm text-muted underline" onClick={close}>Close</button>
              </div>
            </div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );
}
