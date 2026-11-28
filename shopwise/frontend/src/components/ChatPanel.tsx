"use client";

// "Ask ShopWise": a chat drawer on every page. Answers come from POST /chat, which reads the
// customer's own data (recommendations, interests, regular purchases, budget, cart, recordings,
// product search). Every number is computed by the backend; an optional Gemini rewrite is
// rejected if it changes one. Opened from the header (event OPEN_CHAT).

import { AnimatePresence, motion } from "framer-motion";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { useShop } from "@/components/ShopProvider";
import { ProductArt } from "@/components/ui";
import { api, inr, Product } from "@/lib/api";
import { EASE_OUT } from "@/lib/motion";

export const OPEN_CHAT = "shopwise:open-chat";

type ChatProduct = Product & { reason?: string | null };
// A real-world pick: from the customer's carts/purchases/views, or a popular pick, with a real link to buy it.
type ChatLink = { name: string; price: string | null; currency: string; merchant: string | null; reason: string | null; kind: string;
  url: string; label: string; link_kind: string; product?: ChatProduct };
type Reply = { text: string; products: ChatProduct[]; links?: ChatLink[]; actions: { label: string; href: string }[]; suggestions: string[];
  source: string; web_pending?: boolean; sources?: { title: string; url: string }[] };
type Message = { id: number; role: "user" | "bot"; text: string; reply?: Reply; error?: boolean; searching?: boolean };

const STARTERS = ["What should I buy?", "What am I into right now?", "What do I buy regularly?", "How's my budget next month?", "Find running shoes"];

export default function ChatPanel() {
  const { refreshCart, setCartOpen } = useShop();
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [added, setAdded] = useState<number | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const nextId = useRef(1);

  useEffect(() => {
    const show = () => setOpen(true);
    window.addEventListener(OPEN_CHAT, show);
    return () => window.removeEventListener(OPEN_CHAT, show);
  }, []);
  useEffect(() => {
    if (!open) return;
    inputRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, busy]);

  const ask = useCallback(async (text: string) => {
    const message = text.trim();
    if (!message || busy) return;
    setInput("");
    setMessages((m) => [...m, { id: nextId.current++, role: "user", text: message }]);
    setBusy(true);
    try {
      const reply = await api<Reply>("/chat", { method: "POST", json: { message: message.slice(0, 500) } });
      setMessages((m) => [...m, { id: nextId.current++, role: "bot", text: reply.text, reply }]);
      if (reply.web_pending) {
        // Real-world picks from Gemini + Google Search take a few seconds: show them as a follow-up.
        const id = nextId.current++;
        setMessages((m) => [...m, { id, role: "bot", text: "Searching the web for real products…", searching: true }]);
        api<Reply>("/chat/web-picks")
          .then((web) => setMessages((m) => web.links?.length
            ? m.map((x) => (x.id === id ? { id, role: "bot", text: web.text, reply: { ...web, products: [], actions: [], suggestions: [] } } : x))
            : m.filter((x) => x.id !== id)))
          .catch(() => setMessages((m) => m.filter((x) => x.id !== id)));
      }
    } catch (e) {
      setMessages((m) => [...m, { id: nextId.current++, role: "bot", text: `Sorry, I couldn’t reach ShopWise (${(e as Error).message}). Is the backend running?`, error: true }]);
    } finally {
      setBusy(false);
    }
  }, [busy]);

  async function addToCart(p: ChatProduct) {
    await api("/cart", { method: "POST", json: { product_id: p.id, quantity: 1, source: "search" } });
    await refreshCart();
    setAdded(p.id);
    setTimeout(() => setAdded((a) => (a === p.id ? null : a)), 1800);
  }

  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div className="fixed inset-0 z-[70] bg-overlay" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }} onClick={() => setOpen(false)} />
          <motion.aside role="dialog" aria-label="Ask ShopWise" aria-modal="true"
            className="fixed inset-y-0 right-0 z-[71] flex w-full flex-col bg-surface text-ink shadow-2xl sm:w-[440px]"
            initial={{ transform: "translateX(100%)" }} animate={{ transform: "translateX(0%)" }} exit={{ transform: "translateX(100%)" }}
            transition={{ duration: 0.4, ease: EASE_OUT }}>
            <header className="night flex items-end justify-between bg-night px-6 pb-5 pt-6 text-night-ink">
              <div>
                <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-night-muted">ShopWise assistant</p>
                <h2 className="display mt-1 text-4xl leading-none">Ask <em>ShopWise.</em></h2>
              </div>
              <button className="btn btn-ghost !px-3 !py-1.5 text-xs" onClick={() => setOpen(false)} aria-label="Close chat">Close</button>
            </header>

            <div ref={listRef} className="flex-1 space-y-4 overflow-y-auto px-6 py-6" aria-live="polite">
              {!messages.length && (
                <div>
                  <p className="text-sm leading-relaxed text-ink-2">
                    Ask about what to buy, what you’re into, what you buy regularly, next month’s budget, your cart, or find a product.
                    Answers come from your own ShopWise data.
                  </p>
                  <div className="mt-4 flex flex-wrap gap-2">
                    {STARTERS.map((s) => <button key={s} className="chip !px-3 !py-1.5 text-xs hover:bg-surface-2" onClick={() => ask(s)}>{s}</button>)}
                  </div>
                </div>
              )}
              {messages.map((m) => m.role === "user" ? (
                <motion.div key={m.id} initial={{ opacity: 0, transform: "translateY(6px)" }} animate={{ opacity: 1, transform: "translateY(0px)" }}
                  transition={{ duration: 0.25, ease: EASE_OUT }} className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md bg-primary px-4 py-2.5 text-sm text-on-primary">
                  {m.text}
                </motion.div>
              ) : (
                <motion.div key={m.id} initial={{ opacity: 0, transform: "translateY(6px)" }} animate={{ opacity: 1, transform: "translateY(0px)" }}
                  transition={{ duration: 0.25, ease: EASE_OUT }} className="max-w-[92%]">
                  <div className={`rounded-2xl rounded-bl-md bg-surface-2 px-4 py-3 text-sm leading-relaxed ${m.error ? "text-bad" : ""} ${m.searching ? "animate-pulse text-muted" : ""}`}
                    role={m.searching ? "status" : undefined}>{m.text}</div>
                  {!!m.reply?.links?.length && (
                    <ul className="mt-2 space-y-2">
                      {m.reply.links.map((l) => (
                        <li key={l.url + l.name} className="rounded-2xl border border-line p-3">
                          <div className="flex items-center gap-3">
                            {l.product ? <ProductArt product={l.product} size="sm" /> : (
                              <span aria-hidden className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-surface-2 text-lg">↗</span>
                            )}
                            <div className="min-w-0 flex-1">
                              <p className="truncate text-sm font-medium">{l.name}</p>
                              <p className="truncate text-xs text-muted">
                                {[l.price && inr(l.price), l.reason].filter(Boolean).join(" · ")}
                              </p>
                            </div>
                          </div>
                          <div className="mt-2 flex flex-wrap gap-2">
                            <a href={l.url} target="_blank" rel="noopener noreferrer" className="btn btn-primary !px-3 !py-1.5 text-xs"
                              aria-label={`${l.label}: ${l.name} (opens in a new tab)`}>{l.label} ↗</a>
                            {l.product && (
                              <button className="btn btn-ghost !px-3 !py-1.5 text-xs" onClick={() => addToCart(l.product!)}>
                                {added === l.product.id ? "Added ✓" : "Add to ShopWise cart"}
                              </button>
                            )}
                          </div>
                          {l.link_kind !== "product_page" && (
                            <p className="mt-1 text-[11px] text-muted">{l.link_kind === "merchant_search" ? "Opens a search for this product on that shop." : "Opens a Google Shopping search for this product."}</p>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                  {!!m.reply?.sources?.length && (
                    <p className="mt-2 text-[11px] text-muted">
                      Found with Google Search by Gemini. Sources:{" "}
                      {m.reply.sources.map((src, i) => (
                        <span key={src.url}>{i ? " · " : ""}<a href={src.url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">{src.title}</a></span>
                      ))}. Check price and availability on the shop.
                    </p>
                  )}
                  {!!m.reply?.links?.length && !!m.reply?.products.length && <p className="mt-3 text-xs font-semibold uppercase tracking-[0.14em] text-muted">Also on ShopWise</p>}
                  {!!m.reply?.products.length && (
                    <ul className="mt-2 space-y-2">
                      {m.reply.products.map((p) => (
                        <li key={p.id} className="flex items-center gap-3 rounded-2xl border border-line p-2">
                          <ProductArt product={p} size="sm" />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-sm font-medium">{p.name}</p>
                            <p className="truncate text-xs text-muted"><span className="num">{inr(p.price)}</span>{p.reason ? ` · ${p.reason}` : ` · ${p.category.name}`}</p>
                          </div>
                          <button className="btn btn-primary !px-3 !py-1.5 text-xs" onClick={() => addToCart(p)} aria-label={`Add ${p.name} to cart`}>
                            {added === p.id ? "Added ✓" : "Add"}
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                  {(!!m.reply?.actions.length || !!m.reply?.suggestions.length) && (
                    <div className="mt-2 flex flex-wrap gap-2">
                      {m.reply?.actions.map((a) => (
                        <Link key={a.href + a.label} href={a.href} onClick={() => setOpen(false)} className="chip !px-3 !py-1.5 text-xs hover:bg-surface-2">{a.label} →</Link>
                      ))}
                      {m.reply?.suggestions.map((s) => <button key={s} className="chip !px-3 !py-1.5 text-xs hover:bg-surface-2" onClick={() => ask(s)}>{s}</button>)}
                    </div>
                  )}
                  {m.reply?.source === "gemini" && <p className="mt-1 text-[11px] text-muted">Worded by Gemini from ShopWise’s computed answer.</p>}
                </motion.div>
              ))}
              {busy && <p className="text-xs text-muted" role="status">Thinking…</p>}
            </div>

            <form className="flex gap-2 border-t border-line p-4" onSubmit={(e) => { e.preventDefault(); ask(input); }}>
              <input ref={inputRef} className="field flex-1" value={input} onChange={(e) => setInput(e.target.value)} maxLength={500}
                placeholder="Ask about products, your budget, your cart…" aria-label="Message" />
              <button className="btn btn-primary" disabled={busy || !input.trim()}>Send</button>
            </form>
            <div className="px-4 pb-3 text-right">
              <button className="text-[11px] text-muted underline-offset-2 hover:underline" onClick={() => { setOpen(false); setCartOpen(true); }}>Open cart</button>
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}
