"use client";

// Favourites (both variants of experiment 2): the products this customer comes back to most, from their own
// screen activity, wishlist and confirmed purchases (GET /shopping/favourites). Opening one shows its product
// intelligence and related products.
import { useEffect, useState } from "react";
import { ProductIntelligencePanel } from "@/components/PersonalCatalogue";
import { useShop } from "@/components/ShopProvider";
import { api, inr, type Product } from "@/lib/api";
import { trackBudgetEvent } from "@/lib/experiment";
import { ProductArt } from "./ui";

type Favourite = Product & { score: number; last_seen_on_screen: { merchant: string | null; price: string | null; currency: string | null; at: string } | null };

export default function Favourites() {
  const { customer, activity } = useShop();
  const [rows, setRows] = useState<Favourite[] | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  useEffect(() => { if (customer) api<Favourite[]>("/shopping/favourites").then(setRows).catch(() => setRows([])); }, [customer, activity]);
  if (!rows) return null;
  return (
    <section aria-labelledby="fav-title">
      <h2 id="fav-title" className="text-lg font-semibold">Favourites</h2>
      {rows.length === 0 ? (
        <p className="mt-2 text-sm text-muted">Products you view, cart, wishlist or buy again and again will appear here.</p>
      ) : (
        <ul className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
          {rows.map((p) => (
            <li key={p.id}>
              <button className="card w-full p-3 text-left hover:-translate-y-0.5" aria-label={`${p.name}: open product intelligence`}
                onClick={() => { trackBudgetEvent("favourite_click", { product_id: p.id }); setOpen(p.id); }}>
                <ProductArt product={p} size="sm" />
                <p className="mt-2 line-clamp-1 text-sm font-semibold">{p.name}</p>
                <p className="text-[11px] text-muted">{p.brand} · {p.category.name}</p>
                <p className="mt-1 text-[11px] text-muted">
                  {p.last_seen_on_screen?.price
                    ? `Seen at ${p.last_seen_on_screen.merchant ?? "a shop"} for ${p.last_seen_on_screen.currency === "INR" || !p.last_seen_on_screen.currency ? inr(p.last_seen_on_screen.price) : `${p.last_seen_on_screen.currency} ${p.last_seen_on_screen.price}`}`
                    : "Not seen on screen with a price"}
                </p>
              </button>
            </li>
          ))}
        </ul>
      )}
      <ProductIntelligencePanel productId={open} onClose={() => setOpen(null)} />
    </section>
  );
}
