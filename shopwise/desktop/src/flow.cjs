// Follows the customer's actions across screens: product page -> "Added to cart" -> "Order placed".
// Cart and order screens often show the product badly or not at all (Amazon's added-to-cart page has only a photo),
// so the product page seen just before fills in the name and item price. Pure functions, unit-tested.
//
// Identity carried from an earlier frame is a suggestion, not proof: the record says so (product_role_source
// "earlier_frame", with the frame's time and role), and the server never auto-confirms a purchase from it. A new text
// element on a later screen (a rider's name, a recommendation) never replaces the product: detect() only names a
// product from a product role, and a different PRODUCT named on the page is trusted over the memory.

const words = (s) => new Set((s ?? "").toLowerCase().match(/[a-z0-9]+/g) ?? []);

/** True when most words of the shorter name appear in the other ("Hydraulic Bottle Jack 3 Ton" vs the full title). */
function sameProduct(a, b) {
  const wa = words(a), wb = words(b);
  if (!wa.size || !wb.size) return false;
  let shared = 0;
  for (const w of wa) if (wb.has(w)) shared++;
  return shared / Math.min(wa.size, wb.size) >= 0.6;
}

const bareSite = (s) => s?.replace(/^www\./, "") ?? null;

const MONEY_ACTIONS = new Set(["bought", "payment", "subscription"]);
const CART_ACTIONS = new Set(["added_to_cart", "removed_from_cart", "checkout_started"]);

// The screen recording keeps only these two actions. Everything else the detector recognises (product pages, checkout,
// payment screens, wishlist, removals, subscriptions) is still classified, so it is never mistaken for one of these,
// but it is not saved and the customer is not asked about it. Product pages are still remembered, so the cart or
// order screen that follows can name the item.
const RECORDED_ACTIONS = new Set(["added_to_cart", "bought"]);
const isRecorded = (action) => RECORDED_ACTIONS.has(action);

/** viewed: { product, site, at, role?, role_confidence? } from the last product / cart screen, or null.
 *  Returns the record, filled in where it helps. */
function fillFromViewed(record, viewed, { now, memoryMs }) {
  if (!viewed || now - viewed.at > memoryMs) return record;
  if (record.site && viewed.site && bareSite(record.site) !== bareSite(viewed.site)) return record;
  const name = record.product.name;
  if (name && !sameProduct(name, viewed.product.name)) return record; // the page names a different product: trust it
  // A cart listing several items: the product viewed just before picks its row. The row is on THIS screen, so its
  // name, price and quantity are this screen's; the earlier frame only says which row. Not in the cart: no guess.
  if (!name && record.items?.length) {
    const row = record.items.find((i) => i.available && sameProduct(i.name, viewed.product.name));
    if (!row) return record; // the viewed product isn't among the cart's rows: the customer picks
    return {
      ...record,
      product: { name: row.name, price: row.price, currency: row.currency, price_is_estimate: row.price_is_estimate },
      quantity: row.quantity,
      brand: row.brand ?? record.brand ?? null,
      product_role: "CART_PRODUCT", product_role_confidence: 0.8, product_role_source: "this_screen",
      uncertain_fields: [...(row.price_is_estimate || !row.price ? ["price"] : []), ...(row.quantity_read ? [] : ["quantity"])],
      temporal_evidence: [...(record.temporal_evidence ?? []),
        { frame_at: new Date(viewed.at).toISOString(), role: viewed.role ?? "VIEWED_PRODUCT", name: viewed.product.name }],
      product_source: "cart row matching the product page viewed before",
    };
  }

  const v = viewed.product;
  const earlier = { frame_at: new Date(viewed.at).toISOString(), role: viewed.role ?? "VIEWED_PRODUCT", name: v.name };
  // Role of the filled-in product. Named on this screen: this screen's role stands. Not named here: a cart screen
  // right after its product page is that product's cart (CART_PRODUCT); on a purchase / payment screen the earlier
  // role is kept as it was (never promoted to PURCHASED_PRODUCT) and the customer confirms.
  const role = name ? { product_role: record.product_role, product_role_confidence: record.product_role_confidence, product_role_source: "this_screen" }
    : CART_ACTIONS.has(record.action) ? { product_role: "CART_PRODUCT", product_role_confidence: 0.6, product_role_source: "earlier_frame" }
    : { product_role: MONEY_ACTIONS.has(record.action) && earlier.role === "PURCHASED_PRODUCT" ? "PURCHASED_PRODUCT" : earlier.role,
        product_role_confidence: Math.min(0.5, viewed.role_confidence ?? 0.5), product_role_source: "earlier_frame" };
  return {
    ...record,
    ...role,
    temporal_evidence: [...(record.temporal_evidence ?? []), earlier],
    product: {
      ...record.product,
      name: v.name,
      price: v.price ?? record.product.price,
      currency: v.price ? v.currency : record.product.currency,
      price_is_estimate: v.price ? v.price_is_estimate : record.product.price_is_estimate,
    },
    product_source: name ? "this page + product page viewed before" : "product page viewed before",
    site: record.site ?? viewed.site,
  };
}

/** One record per cart item: the cart's record with that row as its product (name, price, quantity read on this
 *  screen). Used to record every orderable item of a cart separately. */
function recordForItem(record, item) {
  const { items, addons, ...rest } = record;
  return {
    ...rest,
    product: { name: item.name, price: item.price, currency: item.currency, price_is_estimate: item.price_is_estimate },
    quantity: item.quantity,
    brand: item.brand ?? null,
    product_role: "CART_PRODUCT", product_role_confidence: item.confidence, product_role_source: "this_screen",
    uncertain_fields: [...(item.price_is_estimate || !item.price ? ["price"] : []), ...(item.quantity_read ? [] : ["quantity"])],
    evidence: [...(record.evidence ?? []), ...(item.evidence ?? [])].slice(0, 20),
    extraction_confidence: item.confidence,
  };
}

/** The cart's items that can be ordered, each as its own record (none when the record already names its product). */
function cartItemRecords(record) {
  if (record.product?.name || !record.items) return [];
  return record.items.filter((i) => i.available).map((i) => recordForItem(record, i));
}

module.exports = { fillFromViewed, sameProduct, isRecorded, RECORDED_ACTIONS, recordForItem, cartItemRecords };
