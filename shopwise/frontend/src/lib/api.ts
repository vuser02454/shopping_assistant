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

// ---------------------------------------------------------------- purchase-driven personal catalogue
export type PersonalCategory = { slug: string; name: string; group: string; kind: "purchased" | "related"; purchases: number;
  last_purchased_at: string | null; because_of: string[] };
export type PersonalProduct = Product & { relevance: "purchased" | "same_category" | "related_category"; reason: string;
  last_purchased_at: string | null };
export type PersonalCatalogue = { state: "empty" | "ready"; evidence_count: number; categories: PersonalCategory[];
  products: PersonalProduct[]; computed_at: string };
export type TimelineEvent = {
  at: string; kind: "screen" | "purchase"; action: string; status: string; detection_id?: number; purchase_id?: number;
  name_read?: string; price_read?: string | null; currency?: string | null; quantity?: number; site?: string | null;
  merchant?: string | null; product_url?: string | null; order_reference?: string | null; source?: string; source_label?: string;
  unit_price?: string; refunded_or_cancelled?: boolean;
  evidence?: {
    ai_detected: { detector: string | null; source: string; detection_confidence: number | null; extraction_confidence: number | null;
      match_score: number; detected_at: string } | null;
    customer_confirmed: { how: string; at: string } | null;
    transaction: { status: string; amount: string; currency: string; order_reference: string | null;
      confirmation_source: string | null; verified: boolean } | null;
    screenshot_sample_id: number | null;
  };
};
export type ProductIntelligence = {
  product: Product;
  identity: { name: string; brand: string; category: string; group: string; merchants: string[]; sites: string[];
    product_urls: string[]; names_read: string[] };
  in_catalogue: boolean;
  summary: { confirmed_purchases: number; confirmed_spending: Record<string, string>; last_confirmed_purchase: string | null;
    status: "purchased" | "refunded" | "cancelled" | "awaiting_confirmation" | "not_purchased";
    purchase_statuses: { purchase_id: number; status: string; at: string }[] };
  insights: { views: number; added_to_cart: number; removed_from_cart: number; wishlisted: number; checkouts_started: number;
    purchase_frequency: { median_days_between: number; purchases: number } | null;
    recorded_prices: { at: string; price: string; currency: string | null; how: string }[] };
  timeline: TimelineEvent[];
};

/** A binary response (a stored screenshot) with the session headers an <img src> can't send. */
export async function apiBlob(path: string): Promise<Blob | null> {
  const headers: Record<string, string> = { "X-Session-Id": sessionId() };
  const cid = customerId();
  if (cid) headers["X-Customer-Id"] = cid;
  const res = await fetch(`${API}${path}`, { headers });
  return res.ok ? res.blob() : null;
}

// ---------------------------------------------------------------- budget intelligence (GET /budget/intelligence)
export type BudgetAlert = { key: string; level: "info" | "warning" | "danger"; text: string };
export type BudgetUpcoming = { key: string; kind: "recurring" | "replenishment"; name: string; merchant: string | null; date: string;
  amount: string; currency: string; confidence: number; status: string; quantity?: number; category?: string;
  monthly_equivalent?: string; decision: { decision: "accepted" | "dismissed"; amount: string | null } | null };
export type ModelScore = { points: number; mae?: number; rmse?: number; mape_pct?: number | null; wape_pct?: number | null; bias?: number };
export type BudgetIntelligence = {
  currency: string; other_currencies: string[]; today: string;
  planned: { monthly_budget: string | null; savings_target: string | null; allocations: Record<string, string>; alert_thresholds: number[] };
  actual: { this_month: string; by_category: Record<string, string> };
  predicted: { next_month: string | null; method: string | null; confidence: number; reason: string; projected_month_end: string | null;
    by_category: Record<string, string>; recurring_commitment_monthly: string; one_off_excluded: number };
  history: {
    series: { month: string; total: string | null; transactions: number; coverage: "full" | "partial" | "in_progress" | "not_tracked" }[];
    coverage: { tracking_start: string | null; full_months: number; note: string | null };
    windows: Record<string, { available: boolean; total?: string; average?: string; median?: string; transactions?: number; full_months?: number }>;
    categories: { category: string; total: string; share_pct: number | null; need: string }[];
    top_products: { name: string; total: string; count: number; category: string }[];
    average_transaction: string | null; purchase_frequency_per_month: number | null;
    growth: { month: string; change_pct: number | null }[]; unusual_months: { month: string; total: string; z: number }[];
  };
  monitor: { month: string; actual: string; projected_month_end: string | null; elapsed_days: number; days_in_month: number;
    total: { budget: string; actual: string; remaining: string; utilization_pct: number; variance: string; overspent: string } | null;
    categories: { category: string; actual: string; allocated: string | null; remaining: string | null; utilization_pct: number | null; variance: string | null }[];
    alerts: BudgetAlert[] };
  allocation_suggestion: { budget: string; savings: string; unallocated: string; insufficient: boolean; shortfall: string; notes: string[];
    allocations: { category: string; suggested: string; forecast: string; need: string; why: string }[] } | null;
  upcoming: BudgetUpcoming[];
  price_intelligence: { product_id: number; name: string; category: string; purchases: number; previous_price: string | null; latest_price: string;
    average_price: string; change_pct: number | null; significant: boolean; observed_price: { price: string; currency: string | null; at: string } | null }[];
  needs_vs_wants: { month: string | null } & Record<string, { total: string; share_pct: number | null } | string | null>;
  performance: { method: string | null; models: Record<string, ModelScore>; note: string;
    months: { month: string; actual: string; planned: string | null; budget_variance: string | null; backtest_forecast: string | null; product_forecast: string | null }[] };
  categories: string[];
  transactions: { key: string; date: string; name: string; amount: string; currency: string; category: string; basis: string; uncertain: boolean;
    need: string; one_off: boolean; recurring: boolean }[];
  saved_scenarios: { name: string; at: string }[];
  annual: { from: string; to: string; currency: string; total: string; transactions: number; average_full_month: string | null;
    full_months: number; tracked_months: number; highest_month: { month: string; total: string } | null; lowest_month: { month: string; total: string } | null;
    months: { month: string; total: string | null; coverage: string; target: string | null; variance: string | null }[];
    by_category: { category: string; total: string; share_pct: number | null }[] };
  tips: BudgetTip[];
};
export type BudgetTip = { id: string; condition: string; title: string; why: string; action: string; period: string; currency: string;
  figures: Record<string, string | number>; text?: string };
export type ScenarioResult = {
  current: { budget: string | null; savings: string | null; projected_spending: string };
  scenario: { budget: string | null; savings: string | null; projected_spending: string };
  expected_change: string; fits_budget: boolean | null; headroom: string | null;
  categories: { category: string; current: string; scenario: string; change: string }[];
};
