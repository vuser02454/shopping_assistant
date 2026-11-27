// Thin client for the ShopWise API. All business logic lives in the backend.

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8300";

function store(key: string, value?: string | null): string | null {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* storage unavailable */
  }
  return value ?? null;
}

export function sessionId(): string {
  let id = store("sw.session");
  if (!id) id = store("sw.session", crypto.randomUUID().replace(/-/g, ""))!;
  return id;
}

export function customerId(): string | null {
  return store("sw.customer");
}

export function setCustomerId(id: string | null) {
  store("sw.customer", id);
}

export function newSession() {
  store("sw.session", crypto.randomUUID().replace(/-/g, ""));
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown; admin?: string } = {}): Promise<T> {
  const headers: Record<string, string> = { "X-Session-Id": sessionId() };
  const cid = customerId();
  if (cid) headers["X-Customer-Id"] = cid;
  if (init.admin) headers["X-Admin-Token"] = init.admin;
  if (init.json !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(`${API}${path}`, {
    ...init,
    headers: { ...headers, ...(init.headers as Record<string, string>) },
    body: init.json !== undefined ? JSON.stringify(init.json) : init.body,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {}
    throw new ApiError(res.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

// ---------------------------------------------------------------- types
export type Category = { id: number; slug: string; name: string; group: string };
export type Product = {
  id: number;
  sku: string;
  name: string;
  brand: string;
  price: string;
  unit: string;
  tags: string[];
  rating: number;
  rating_count: number;
  image: string;
  is_consumable: boolean;
  units_sold: number;
  category: Category;
};
export type Customer = {
  id: string;
  kind: "registered" | "anonymous";
  display_name: string;
  is_demo: boolean;
  personalization_enabled: boolean;
};
export type GroupInterest = {
  group: string;
  score: number;
  share: number;
  recent_share: number;
  intent_score: number;
  browse_score: number;
  signal: "purchase_intent" | "browsing";
};
export type Profile = {
  primary: string[];
  secondary: string[];
  emerging: string[];
  declining: string[];
  confidence: number;
  interaction_count: number;
  groups: GroupInterest[];
  categories: { slug: string; name: string; group: string; score: number }[];
  computed_at: string;
};
export type Variant = "traditional" | "personalized";
export type Recommendations = {
  variant: Variant;
  variant_label: string;
  enrolled: boolean;
  assignment_source: "flagsmith" | "default" | "opted_out";
  strategy: "popular" | "personalized" | "cold_start" | "opted_out";
  items: { product_id: number; score: number; reason: string; product: Product }[];
  profile: Profile;
};
export type Cart = { items: { product: Product; quantity: number; source: string | null }[]; total: string };

export type Choices = {
  customer: Customer;
  identity: {
    products_explored: number;
    total_purchases: number;
    items_purchased: number;
    total_spend: string;
    favourite_categories: string[];
    most_purchased: { product: Product; times: number }[];
  };
  interests: Profile;
  category_distribution: { group: string; count: number; share: number }[];
  monthly_activity: { month: string; purchases: number; spend: number; views: number }[];
  interest_over_time: ({ week: string } & Record<string, number | string>)[];
  purchase_timeline: { date: string; order_id: string; product: Product; quantity: number; unit_price: string; repeat_count: number }[];
  recently_viewed: Product[];
  searches: { query: string; at: string }[];
  wishlist: Product[];
  screen_detections: { id: number; detected_name: string; detected_price: string | null; site: string | null; matched_product: Product | null; created_at: string }[];
  cart_activity: { type: string; product: Product; at: string }[];
};

export type Classification = "confirmed" | "likely" | "uncertain" | "one_time";
export type RecurringItem = {
  product: Product;
  classification: Classification;
  purchase_count: number;
  median_interval_days: number | null;
  interval_cv: number | null;
  median_quantity: number;
  last_purchased_at: string;
  next_expected_at: string | null;
  confidence: number;
  evidence: { purchase_dates: string[]; intervals_days: number[]; lapsed: boolean; last_unit_price: string };
};
export type PredictionItem = {
  id: number;
  product: Product;
  classification: Classification;
  expected_quantity: number;
  unit_price: string;
  price_source: "last_paid" | "catalog" | "estimate";
  estimated_cost: string;
  expected_dates: string[];
  confidence: number;
  included: boolean;
  evidence: { purchase_dates: string[]; intervals_days: number[]; median_interval_days: number; median_quantity: number; lapsed: boolean; catalog_price: string };
  savings: { product_id: number; name: string; unit_price: string; monthly_saving: string } | null;
};
export type Prediction = {
  id: string;
  status: "running" | "completed" | "failed";
  current_step: string | null;
  steps: { key: string; label: string; status: "pending" | "running" | "done"; detail?: string; started_at?: string; finished_at?: string }[];
  month: string;
  error: string | null;
  total_predicted: string | null;
  actual_last_month: string | null;
  category_totals: Record<string, string>;
  insights: { fact_id: number; kind: string; text: string; source: "gemini" | "template" }[];
  insight_source: "gemini" | "template" | "mixed" | null;
  created_at: string;
  budget_status: string;
  items: PredictionItem[];
};
export type PlanItem = {
  id?: number;
  product_id: number | null;
  name: string;
  category_group: string;
  quantity: number;
  unit_price: string;
  price_is_estimate: boolean;
  source: "predicted" | "manual";
};
export type Plan = {
  id: string;
  month: string;
  prediction_id: string | null;
  budget: string | null;
  total: string;
  status: "within_budget" | "approaching_limit" | "over_budget" | "no_budget";
  saved_at: string;
  category_totals: Record<string, { total: string; limit: string | null; status: string }>;
  items: PlanItem[];
};

// ---------------------------------------------------------------- helpers
export const inr = (v: string | number, digits = 0) =>
  `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;

export const GROUP_COLORS: Record<string, string> = {
  Groceries: "var(--g-groceries)",
  Fitness: "var(--g-fitness)",
  Gaming: "var(--g-gaming)",
  Electronics: "var(--g-electronics)",
  "Personal Care": "var(--g-personal)",
  Other: "var(--muted)",
};
export const groupColor = (g: string) => GROUP_COLORS[g] ?? "var(--muted)";

export function track(body: {
  event_type: "view" | "search" | "category_view" | "click" | "dwell" | "skip" | "impression";
  product_id?: number;
  category_slug?: string;
  query?: string;
  dwell_seconds?: number;
  source?: "catalog" | "search" | "recommendation" | "cart" | "dashboard";
  variant?: Variant;
}) {
  return api<{ recorded: boolean }>("/events", { method: "POST", json: body }).catch(() => null);
}
