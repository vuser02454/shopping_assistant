"use client";

import Link from "next/link";
import ThemeSwitcher from "@/components/ThemeSwitcher";
import { usePathname } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import { useState } from "react";
import { api, inr } from "@/lib/api";
import { OPEN_CHAT } from "./ChatPanel";
import { useShop } from "./ShopProvider";
import { ProductArt } from "./ui";

export default function Header() {
  const path = usePathname();
  const { customer, demoCustomers, signIn, cart, setCartOpen, error } = useShop();
  const [menu, setMenu] = useState(false);
  const count = cart.items.reduce((n, i) => n + i.quantity, 0);
  const links = [
    { href: "/shop", label: "Shop" },
    { href: "/me", label: "My ShopWise" },
    { href: "/admin", label: "Admin" },
  ];
  return (
    <>
      <header className="app-theme sticky top-0 z-40 border-b border-line backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-7xl items-center gap-2 px-4 sm:gap-4 sm:px-6">
          <Link href="/" className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-primary text-sm font-bold text-on-primary">S</span>
            <span className="whitespace-nowrap text-[15px] font-semibold tracking-tight max-[419px]:sr-only">
              ShopWise <span className="text-accent">AI</span>
            </span>
          </Link>
          <nav className="ml-4 hidden gap-1 sm:flex">
            {links.map((l) => (
              <Link key={l.href} href={l.href}
                className={`rounded-full px-3 py-1.5 text-sm transition ${path === l.href ? "bg-primary text-on-primary" : "text-ink-2 hover:bg-surface-2"}`}>
                {l.label}
              </Link>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <div className="hidden sm:block"><ThemeSwitcher /></div>
            <button className="btn btn-ghost !px-3 !py-2 text-xs" onClick={() => window.dispatchEvent(new Event(OPEN_CHAT))} aria-label="Ask ShopWise">
              <svg aria-hidden width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z" /></svg>
              <span className="hidden sm:inline">Ask</span>
            </button>
            <div className="relative">
              <button className="btn btn-ghost max-w-[9.5rem] !px-3 !py-2 text-xs sm:max-w-none" onClick={() => setMenu((m) => !m)} aria-haspopup="menu">
                <span className="h-2 w-2 rounded-full" style={{ background: customer?.kind === "registered" ? "var(--accent)" : "var(--muted)" }} />
                <span className="truncate">{customer ? (customer.kind === "registered" ? customer.display_name : "Guest session") : "…"}</span>
              </button>
              <AnimatePresence>
                {menu && (
                  <motion.div role="menu" initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }}
                    className="card absolute right-0 mt-2 w-72 p-2 shadow-xl">
                    <p className="px-3 py-2 text-xs text-muted">Demo sign-in. These accounts are seeded demo data, not real customers.</p>
                    {demoCustomers.map((c) => (
                      <button key={c.id} role="menuitem" className="w-full rounded-xl px-3 py-2 text-left text-sm hover:bg-surface-2"
                        onClick={() => { setMenu(false); signIn(c.id); }}>
                        {c.display_name}
                      </button>
                    ))}
                    <button role="menuitem" className="w-full rounded-xl px-3 py-2 text-left text-sm hover:bg-surface-2"
                      onClick={() => { setMenu(false); signIn(null); }}>
                      New anonymous session
                    </button>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
            <button className="btn btn-primary !px-4 !py-2" onClick={() => setCartOpen(true)} aria-label={`Cart, ${count} items`}>
              Cart <span className="num rounded-full bg-surface/40 px-1.5 text-xs">{count}</span>
            </button>
          </div>
        </div>
        <nav className="flex gap-1 overflow-x-auto px-4 pb-2 sm:hidden">
          {links.map((l) => (
            <Link key={l.href} href={l.href}
              className={`shrink-0 rounded-full px-3 py-1 text-sm ${path === l.href ? "bg-primary text-on-primary" : "text-ink-2"}`}>
              {l.label}
            </Link>
          ))}
          <div className="ml-auto"><ThemeSwitcher compact /></div>
        </nav>
        {error && <div className="bg-bad px-4 py-2 text-center text-sm text-on-bad">{error}</div>}
      </header>
      <CartDrawer />
    </>
  );
}

function CartDrawer() {
  const { cart, cartOpen, setCartOpen, refreshCart, variant, bump } = useShop();
  const [confirming, setConfirming] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function remove(id: number) {
    await api(`/cart/${id}`, { method: "DELETE" });
    await refreshCart();
    bump();
  }
  async function checkout() {
    setBusy(true);
    try {
      const r = await api<{ order_id: string; total: string }>("/checkout", { method: "POST", json: { confirm: true, variant } });
      setDone(`Order ${r.order_id} placed: ${inr(r.total, 2)}`);
      setConfirming(false);
      await refreshCart();
      bump();
    } finally {
      setBusy(false);
    }
  }
  return (
    <AnimatePresence>
      {cartOpen && (
        <>
          <motion.div className="fixed inset-0 z-50 bg-overlay" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            onClick={() => { setCartOpen(false); setDone(null); }} />
          <motion.aside role="dialog" aria-label="Cart"
            className="fixed right-0 top-0 z-50 flex h-full w-full max-w-md flex-col bg-surface shadow-2xl"
            initial={{ x: "100%" }} animate={{ x: 0 }} exit={{ x: "100%" }} transition={{ type: "spring", damping: 30, stiffness: 300 }}>
            <div className="flex items-center justify-between border-b border-line p-5">
              <h2 className="text-lg font-semibold">Your cart</h2>
              <button className="btn btn-ghost !px-3 !py-1.5" onClick={() => { setCartOpen(false); setDone(null); }}>Close</button>
            </div>
            <div className="flex-1 space-y-3 overflow-y-auto p-5">
              {done && <div className="rounded-2xl bg-accent-soft p-4 text-sm text-accent">{done}</div>}
              {cart.items.length === 0 && !done && <p className="text-sm text-muted">Your cart is empty.</p>}
              {cart.items.map((i) => (
                <div key={i.product.id} className="flex items-center gap-3">
                  <ProductArt product={i.product} size="sm" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{i.product.name}</p>
                    <p className="num text-xs text-muted">{i.quantity} × {inr(i.product.price)}</p>
                  </div>
                  <button className="text-xs text-muted underline" onClick={() => remove(i.product.id)}>Remove</button>
                </div>
              ))}
            </div>
            {cart.items.length > 0 && (
              <div className="border-t border-line p-5">
                <div className="mb-3 flex justify-between text-sm">
                  <span>Total</span>
                  <span className="num font-semibold">{inr(cart.total, 2)}</span>
                </div>
                {!confirming ? (
                  <button className="btn btn-primary w-full" onClick={() => setConfirming(true)}>Checkout</button>
                ) : (
                  <div className="space-y-2">
                    <p className="text-xs text-muted">Demo checkout: no payment is taken. Confirm to place the order.</p>
                    <div className="flex gap-2">
                      <button className="btn btn-ghost flex-1" onClick={() => setConfirming(false)}>Back</button>
                      <button className="btn btn-accent flex-1" disabled={busy} onClick={checkout}>Confirm order</button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}
