"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, Cart, Customer, newSession, setCustomerId, Variant } from "@/lib/api";

type Ctx = {
  customer: Customer | null;
  demoCustomers: Customer[];
  cart: Cart;
  wishlist: number[];
  variant: Variant | null;
  setVariant: (v: Variant | null) => void;
  activity: number; // bumps whenever behaviour changes, so views can refetch
  bump: () => void;
  refreshCart: () => Promise<void>;
  refreshWishlist: () => Promise<void>;
  signIn: (id: string | null) => Promise<void>;
  reloadCustomer: () => Promise<void>;
  cartOpen: boolean;
  setCartOpen: (v: boolean) => void;
  error: string | null;
};

const ShopContext = createContext<Ctx | null>(null);

export function useShop() {
  const ctx = useContext(ShopContext);
  if (!ctx) throw new Error("useShop outside ShopProvider");
  return ctx;
}

export default function ShopProvider({ children }: { children: React.ReactNode }) {
  const [customer, setCustomer] = useState<Customer | null>(null);
  const [demoCustomers, setDemo] = useState<Customer[]>([]);
  const [cart, setCart] = useState<Cart>({ items: [], total: "0" });
  const [wishlist, setWishlist] = useState<number[]>([]);
  const [variant, setVariant] = useState<Variant | null>(null);
  const [activity, setActivity] = useState(0);
  const [cartOpen, setCartOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const bump = useCallback(() => setActivity((n) => n + 1), []);
  const refreshCart = useCallback(async () => setCart(await api<Cart>("/cart")), []);
  const refreshWishlist = useCallback(
    async () => setWishlist((await api<{ product_ids: number[] }>("/wishlist")).product_ids),
    [],
  );
  const reloadCustomer = useCallback(async () => {
    try {
      setCustomer(await api<Customer>("/me"));
      setError(null);
    } catch (e) {
      // A stored demo ID that no longer exists: fall back to an anonymous session.
      if ((e as { status?: number }).status === 401) {
        setCustomerId(null);
        setCustomer(await api<Customer>("/me"));
      } else setError("The ShopWise API is not reachable. Start the backend on port 8300.");
    }
  }, []);

  const signIn = useCallback(
    async (id: string | null) => {
      setCustomerId(id);
      newSession();
      setVariant(null);
      await reloadCustomer();
      await Promise.all([refreshCart(), refreshWishlist()]);
      bump();
    },
    [reloadCustomer, refreshCart, refreshWishlist, bump],
  );

  useEffect(() => {
    (async () => {
      await reloadCustomer();
      api<Customer[]>("/demo/customers").then(setDemo).catch(() => {});
      refreshCart().catch(() => {});
      refreshWishlist().catch(() => {});
    })();
  }, [reloadCustomer, refreshCart, refreshWishlist]);

  return (
    <ShopContext.Provider
      value={{ customer, demoCustomers, cart, wishlist, variant, setVariant, activity, bump, refreshCart,
        refreshWishlist, signIn, reloadCustomer, cartOpen, setCartOpen, error }}
    >
      {children}
    </ShopContext.Provider>
  );
}
