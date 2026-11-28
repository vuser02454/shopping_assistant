"use client";

// The purchase-driven catalogue (GET /catalogue/personal) and the product intelligence slide-over
// (GET /catalogue/personal/products/:id). Eligibility, matching and authorisation all happen on the server:
// this component only shows what it returns. Nothing is filled in on the client: a missing value reads
// "Not available".
import { AnimatePresence, motion } from "framer-motion";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useShop } from "@/components/ShopProvider";
import { api, apiBlob, inr, type Product, type PersonalCatalogue as Catalogue, type PersonalProduct, type ProductIntelligence, type TimelineEvent } from "@/lib/api";
import { EASE_OUT } from "@/lib/motion";
import { trackBudgetEvent } from "@/lib/experiment";
import { ProductArt, Reveal } from "./ui";

const NA = "Not available";
const ACTION: Record<string, string> = {
  viewed: "Product viewed", added_to_cart: "Added to cart", removed_from_cart: "Removed from cart", wishlisted: "Added to wishlist",
  checkout_started: "Checkout started", bought: "Purchase", payment: "Payment detected", subscription: "Subscription detected",
};
const RELEVANCE: Record<PersonalProduct["relevance"], string> = {
  purchased: "Bought", same_category: "Same category", related_category: "Goes with your purchase",
};
const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "long", year: "numeric", hour: "numeric", minute: "2-digit" }) : NA;
const money = (v: string | null | undefined, cur: string | null | undefined) =>
  v == null ? NA : (cur ?? "INR") === "INR" ? inr(v, Number(v) % 1 ? 2 : 0) : `${cur} ${v}`;

export default function PersonalCatalogue() {
  const { customer, activity } = useShop();
  const [cat, setCat] = useState<Catalogue | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [slug, setSlug] = useState<string | null>(null);
  const [openId, setOpenId] = useState<number | null>(null);

  const load = useCallback(() => {
    api<Catalogue>("/catalogue/personal").then((c) => { setCat(c); setError(null); }).catch((e) => setError(e.message));
  }, []);
  // Recomputed by the server on every request: refetch when the customer changes, after any shopping action in
  // this app (activity), and whenever the tab regains focus (a purchase confirmed in the desktop assistant).
  useEffect(() => { if (customer) load(); }, [customer, activity, load]);
  useEffect(() => {
    const on = () => { if (document.visibilityState === "visible") load(); };
    window.addEventListener("focus", on);
    document.addEventListener("visibilitychange", on);
    return () => { window.removeEventListener("focus", on); document.removeEventListener("visibilitychange", on); };
  }, [load]);

  const visible = useMemo(() => (cat?.products ?? []).filter((p) => !slug || p.category.slug === slug), [cat, slug]);
  const chosen = slug && cat?.categories.some((c) => c.slug === slug) ? slug : null;

  return (
    <section id="catalogue" className="scroll-mt-24 pt-14" aria-labelledby="catalogue-title">
      <Reveal className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.22em]">Your catalogue</p>
          <h2 id="catalogue-title" className="display mt-2 text-4xl">Built from what you actually buy</h2>
        </div>
        {cat?.state === "ready" && (
          <p className="text-sm text-muted">From {cat.evidence_count} confirmed purchase{cat.evidence_count === 1 ? "" : "s"}</p>
        )}
      </Reveal>

      {error && <p className="mt-6 text-sm" role="alert">Couldn’t load your catalogue: {error}</p>}
      {!cat && !error && <p className="mt-6 text-sm text-muted">Loading your catalogue…</p>}

      {cat?.state === "empty" && (
        <Reveal className="card card-major mt-8 px-6 py-14 text-center sm:px-14">
          <p className="text-xs font-semibold uppercase tracking-[0.22em]">Personal catalogue</p>
          <h3 className="display mx-auto mt-4 max-w-2xl text-4xl leading-tight sm:text-5xl">Your catalogue starts with your purchases.</h3>
          <p className="mx-auto mt-4 max-w-xl text-base leading-relaxed text-muted">
            Once you make a confirmed purchase, ShopWise will build a personalized catalogue around the products and categories you actually buy.
          </p>
          <p className="mx-auto mt-6 max-w-xl text-xs text-muted">
            Views, searches, carts, wishlists and unconfirmed detections never add products here.
          </p>
        </Reveal>
      )}

      {cat?.state === "ready" && (
        <>
          <div className="mt-6 flex gap-2 overflow-x-auto pb-2" role="tablist" aria-label="Your categories">
            <button role="tab" aria-selected={!chosen} className={`chip shrink-0 !px-4 !py-2 text-sm ${!chosen ? "!bg-primary text-on-primary" : ""}`}
              onClick={() => setSlug(null)}>All</button>
            {cat.categories.map((c) => (
              <button key={c.slug} role="tab" aria-selected={chosen === c.slug} title={c.kind === "purchased" ? `${c.purchases} confirmed purchase${c.purchases === 1 ? "" : "s"}` : "Related to a category you bought from"}
                className={`chip shrink-0 !px-4 !py-2 text-sm ${chosen === c.slug ? "!bg-primary text-on-primary" : ""}`} onClick={() => setSlug(c.slug)}>
                {c.name}{c.kind === "purchased" ? <span className="num opacity-90">· {c.purchases}</span> : <span aria-hidden>·  related</span>}
              </button>
            ))}
          </div>
          <div className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
            {visible.map((p, i) => <CatalogueCard key={p.id} product={p} index={i} onOpen={() => setOpenId(p.id)} />)}
          </div>
          {visible.length === 0 && <p className="mt-6 text-sm text-muted">No products in this category yet.</p>}
        </>
      )}

      <ProductIntelligencePanel productId={openId} onClose={() => setOpenId(null)} />
    </section>
  );
}

function CatalogueCard({ product, index, onOpen }: { product: PersonalProduct; index: number; onOpen: () => void }) {
  return (
    <motion.button initial={{ opacity: 0, transform: "translateY(20px)" }} whileInView={{ opacity: 1, transform: "translateY(0px)" }}
      viewport={{ once: true, amount: 0.2 }} transition={{ duration: 0.6, ease: EASE_OUT, delay: (index % 4) * 0.06 }} onClick={onOpen}
      className="card group p-3 text-left hover:-translate-y-0.5" aria-label={`${product.name}: open shopping history`}>
      <ProductArt product={product} />
      <p className="mt-3 text-[11px] font-semibold uppercase tracking-wider">{RELEVANCE[product.relevance]}</p>
      <p className="line-clamp-1 text-sm font-semibold">{product.name}</p>
      <p className="text-xs text-muted">{product.brand} · {product.category.name}</p>
      <div className="mt-2 flex items-end justify-between gap-2 border-t border-line pt-2">
        <span className="text-[11px] text-muted">Catalogue price<br /><span className="num text-sm text-ink">{inr(product.price)}</span></span>
        {product.last_purchased_at && (
          <span className="text-right text-[11px] text-muted">Last bought<br /><span className="text-ink">{new Date(product.last_purchased_at).toLocaleDateString()}</span></span>
        )}
      </div>
      <p className="mt-2 line-clamp-2 text-[11px] text-muted">{product.reason}</p>
    </motion.button>
  );
}

// ---------------------------------------------------------------- product intelligence
export function ProductIntelligencePanel({ productId, onClose }: { productId: number | null; onClose: () => void }) {
  const [data, setData] = useState<ProductIntelligence | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (productId == null) return;
    let live = true;
    trackBudgetEvent("product_intelligence_view", { product_id: productId });
    api<ProductIntelligence>(`/catalogue/personal/products/${productId}`)
      .then((d) => { if (live) { setData(d); setError(null); } })
      .catch((e) => { if (live) { setData(null); setError(e.message); } });
    return () => { live = false; };
  }, [productId]);

  useEffect(() => {
    if (productId == null) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [productId, onClose]);

  const shown = data && data.product.id === productId ? data : null;
  return (
    <AnimatePresence>
      {productId != null && (
        <>
          <motion.div className="fixed inset-0 z-50 bg-overlay" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
          <motion.aside role="dialog" aria-modal="true" aria-label="Product intelligence"
            className="fixed right-0 top-0 z-50 flex h-full w-full max-w-xl flex-col border-l border-line shadow-2xl"
            initial={{ x: "100%" }} animate={{ x: 0 }} exit={{ x: "100%" }} transition={{ type: "spring", damping: 32, stiffness: 300 }}>
            <div className="flex items-center justify-between border-b border-line px-6 py-4">
              <p className="text-xs font-semibold uppercase tracking-[0.22em]">Product intelligence</p>
              <button className="btn btn-ghost !px-3 !py-1.5" onClick={onClose}>Close</button>
            </div>
            <div className="flex-1 overflow-y-auto px-6 pb-10">
              {error && <p className="mt-6 text-sm" role="alert">{error}</p>}
              {!shown && !error && <p className="mt-6 text-sm text-muted">Loading…</p>}
              {shown && <Intelligence d={shown} />}
              {productId != null && <Related productId={productId} />}
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}

function Fact({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="border-t border-line py-3">
      <dt className="text-[11px] uppercase tracking-wider text-muted">{label}</dt>
      <dd className="mt-1 text-sm">{value}</dd>
    </div>
  );
}

const STATUS_TEXT: Record<ProductIntelligence["summary"]["status"], string> = {
  purchased: "Purchased (confirmed)", refunded: "Refunded", cancelled: "Cancelled",
  awaiting_confirmation: "Purchase awaiting your confirmation", not_purchased: "Not purchased",
};

function Intelligence({ d }: { d: ProductIntelligence }) {
  const spend = Object.entries(d.summary.confirmed_spending);
  const ins = d.insights;
  return (
    <>
      <div className="mt-6 flex gap-4">
        <ProductArt product={d.product} size="sm" />
        <div className="min-w-0">
          <h3 className="display text-3xl leading-tight">{d.identity.name}</h3>
          <p className="mt-1 text-sm text-muted">{d.identity.brand} · {d.identity.category}</p>
        </div>
      </div>
      <dl className="mt-5 grid grid-cols-2 gap-x-6">
        <Fact label="Merchant / website" value={d.identity.merchants.join(", ") || d.identity.sites.join(", ") || NA} />
        <Fact label="Product URL" value={d.identity.product_urls[0]
          ? <a className="break-all underline" href={d.identity.product_urls[0]} target="_blank" rel="noreferrer noopener">{d.identity.product_urls[0]}</a> : NA} />
        <Fact label="Name as read on screen" value={d.identity.names_read.join(" · ") || NA} />
        <Fact label="Category" value={`${d.identity.category} (${d.identity.group})`} />
      </dl>

      <h4 className="mt-8 text-sm font-semibold">Purchase summary</h4>
      <dl className="mt-2 grid grid-cols-2 gap-x-6 sm:grid-cols-4">
        <Fact label="Status" value={STATUS_TEXT[d.summary.status]} />
        <Fact label="Confirmed purchases" value={<span className="num text-2xl">{d.summary.confirmed_purchases}</span>} />
        <Fact label="Confirmed spending" value={spend.length ? spend.map(([c, v]) => money(v, c)).join(" + ") : NA} />
        <Fact label="Last confirmed purchase" value={d.summary.last_confirmed_purchase ? new Date(d.summary.last_confirmed_purchase).toLocaleDateString() : NA} />
      </dl>
      <p className="mt-2 text-[11px] text-muted">Spending counts confirmed purchases only; a price read on screen is not the amount paid.</p>

      <h4 className="mt-8 text-sm font-semibold">Shopping journey</h4>
      {d.timeline.length === 0 ? <p className="mt-2 text-sm text-muted">No recorded activity for this product.</p> : (
        <ol className="mt-3 space-y-0 border-l border-line">
          {d.timeline.map((e, i) => <JourneyStep key={`${e.kind}-${e.detection_id ?? e.purchase_id}-${i}`} e={e} />)}
        </ol>
      )}

      <h4 className="mt-8 text-sm font-semibold">Product intelligence</h4>
      <dl className="mt-2 grid grid-cols-3 gap-x-6 sm:grid-cols-5">
        <Fact label="Views" value={<span className="num text-xl">{ins.views}</span>} />
        <Fact label="Added to cart" value={<span className="num text-xl">{ins.added_to_cart}</span>} />
        <Fact label="Removed" value={<span className="num text-xl">{ins.removed_from_cart}</span>} />
        <Fact label="Wishlisted" value={<span className="num text-xl">{ins.wishlisted}</span>} />
        <Fact label="Checkouts" value={<span className="num text-xl">{ins.checkouts_started}</span>} />
      </dl>
      <dl className="grid grid-cols-1 gap-x-6 sm:grid-cols-2">
        <Fact label="Purchase frequency" value={ins.purchase_frequency
          ? `About every ${ins.purchase_frequency.median_days_between} days (${ins.purchase_frequency.purchases} purchases)`
          : "Not enough purchases to tell"} />
        <Fact label="Recorded prices" value={ins.recorded_prices.length
          ? <ul className="space-y-0.5">{ins.recorded_prices.map((p) => <li key={p.at}>{money(p.price, p.currency)} <span className="text-muted">· {p.how}, {new Date(p.at).toLocaleDateString()}</span></li>)}</ul>
          : NA} />
      </dl>
    </>
  );
}

function JourneyStep({ e }: { e: TimelineEvent }) {
  const ev = e.evidence;
  const label = e.kind === "purchase" ? `Purchase · ${e.source_label}` : ACTION[e.action] ?? e.action;
  return (
    <li className="relative py-3 pl-5">
      <span aria-hidden className="absolute -left-[5px] top-[18px] h-2.5 w-2.5 rounded-full border border-line-strong bg-bg" />
      <p className="text-sm font-semibold">{label}{e.status === "rejected" ? " (you said this didn’t happen)" : e.status === "pending_confirmation" ? " (awaiting your confirmation)" : ""}</p>
      <p className="text-xs text-muted">{when(e.at)}{e.site ? ` · ${e.site}` : ""}</p>
      <p className="mt-1 text-xs">
        {e.kind === "purchase"
          ? <>Paid {money(e.unit_price, e.currency)} × {e.quantity}{e.refunded_or_cancelled ? " · refunded or cancelled" : ""}</>
          : <>Price read: {e.price_read ? money(e.price_read, e.currency) : NA} · Qty {e.quantity}{e.order_reference ? ` · Order ${e.order_reference}` : ""}</>}
      </p>
      {ev && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {ev.ai_detected && (
            <span className="chip" title={`Detector ${ev.ai_detected.detector ?? NA}; match ${Math.round(ev.ai_detected.match_score * 100)}%`}>
              AI detected · {ev.ai_detected.detection_confidence != null ? `${Math.round(ev.ai_detected.detection_confidence * 100)}% sure` : "confidence not available"}
              {ev.ai_detected.extraction_confidence != null ? ` · read ${Math.round(ev.ai_detected.extraction_confidence * 100)}%` : ""}
            </span>
          )}
          {ev.customer_confirmed && <span className="chip">Customer confirmed · {when(ev.customer_confirmed.at)}</span>}
          {ev.transaction && (
            <span className="chip">
              {ev.transaction.verified ? "Transaction verified" : `Transaction ${ev.transaction.status.replace("_", " ")}`} · {money(ev.transaction.amount, ev.transaction.currency)}
              {ev.transaction.status === "refunded" || ev.transaction.status === "cancelled" ? ` (${ev.transaction.status})` : ""}
            </span>
          )}
        </div>
      )}
      {ev?.screenshot_sample_id != null && <Screenshot id={ev.screenshot_sample_id} />}
    </li>
  );
}

/** A screenshot the customer chose to store (consent level "text and screenshot"); loaded only when asked for. */
function Screenshot({ id }: { id: number }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);
  if (failed) return <p className="mt-2 text-xs text-muted">Screenshot not available.</p>;
  if (!url) {
    return (
      <button className="btn btn-ghost mt-2 !px-3 !py-1 text-xs" onClick={async () => {
        const b = await apiBlob(`/catalogue/personal/screenshots/${id}`);
        if (b) setUrl(URL.createObjectURL(b)); else setFailed(true);
      }}>Show the screenshot you stored</button>
    );
  }
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={url} alt="Screenshot you stored for this event" className="mt-2 max-h-64 rounded-xl border border-line" />;
}

// ---------------------------------------------------------------- related products (GET /shopping/related/:id)
type RelatedOut = {
  catalogue: (Product & { relation: string; price_kind: string })[];
  seen_on_screen: { name: string; merchant: string | null; price: string | null; currency: string | null; price_kind: string | null;
    seen_at: string; link: { url: string; link_kind: string; label: string } }[];
  web: { name: string; link?: { url: string } ; url?: string; price_kind: string }[];
  web_note: string | null; note: string;
};

function Related({ productId }: { productId: number }) {
  const [r, setR] = useState<RelatedOut | null>(null);
  const [web, setWeb] = useState(false);
  useEffect(() => {
    let live = true;
    api<RelatedOut>(`/shopping/related/${productId}${web ? "?web=true" : ""}`).then((x) => { if (live) setR(x); }).catch(() => {});
    return () => { live = false; };
  }, [productId, web]);
  if (!r) return null;
  const click = () => trackBudgetEvent("related_click", { product_id: productId });
  return (
    <section className="mt-8 border-t border-line pt-6" aria-label="Related products">
      <h4 className="text-sm font-semibold">Related products</h4>
      <p className="mt-1 text-[11px] text-muted">{r.note}</p>
      {r.seen_on_screen.length > 0 && (
        <>
          <p className="mt-4 text-[11px] font-semibold uppercase tracking-wider">Seen by you on other shops</p>
          <ul className="mt-2 space-y-2">
            {r.seen_on_screen.map((x) => (
              <li key={`${x.name}-${x.merchant}`} className="flex items-center justify-between gap-3 border-t border-line pt-2 text-sm">
                <div className="min-w-0">
                  <p className="truncate">{x.name}</p>
                  <p className="text-[11px] text-muted">{x.merchant ?? NA} · {x.price ? `${money(x.price, x.currency)} listed when you saw it` : `price ${NA.toLowerCase()}`}</p>
                </div>
                <a className="btn btn-ghost shrink-0 !px-3 !py-1 text-xs" href={x.link.url} target="_blank" rel="noreferrer noopener" onClick={click}>
                  {x.link.link_kind === "product_page" ? "Open" : "Search"}
                </a>
              </li>
            ))}
          </ul>
        </>
      )}
      {r.catalogue.length > 0 && (
        <>
          <p className="mt-5 text-[11px] font-semibold uppercase tracking-wider">In the ShopWise catalogue</p>
          <ul className="mt-2 grid grid-cols-2 gap-2">
            {r.catalogue.slice(0, 6).map((p) => (
              <li key={p.id} className="card flex items-center gap-2 p-2">
                <ProductArt product={p} size="sm" />
                <div className="min-w-0">
                  <p className="truncate text-xs font-semibold">{p.name}</p>
                  <p className="text-[11px] text-muted">{p.relation} · {inr(p.price)} catalogue price</p>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
      <div className="mt-5">
        {!web ? <button className="btn btn-ghost !py-1.5 text-xs" onClick={() => setWeb(true)}>Find similar products on the web</button> : (
          r.web.length ? (
            <ul className="space-y-1 text-sm">{r.web.map((w) => {
              const url = w.link?.url ?? w.url;
              return <li key={w.name}>{url ? <a className="underline" href={url} target="_blank" rel="noreferrer noopener" onClick={click}>{w.name}</a> : w.name}
                <span className="text-[11px] text-muted"> · price {NA.toLowerCase()}</span></li>;
            })}</ul>
          ) : <p className="text-xs text-muted">{r.web_note ?? "No web suggestions found."}</p>
        )}
      </div>
    </section>
  );
}
