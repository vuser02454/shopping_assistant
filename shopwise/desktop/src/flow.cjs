// Follows the customer's actions across screens: product page -> "Added to cart" -> "Order placed".
// Cart and order screens often show the product badly or not at all (Amazon's added-to-cart page has only a photo),
// so the product page seen just before fills in the name and item price. Pure functions, unit-tested.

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

/** viewed: { product, site, at } from the last product page, or null. Returns the record, filled in where it helps. */
function fillFromViewed(record, viewed, { now, memoryMs }) {
  if (!viewed || now - viewed.at > memoryMs) return record;
  if (record.site && viewed.site && bareSite(record.site) !== bareSite(viewed.site)) return record;
  const name = record.product.name;
  if (name && !sameProduct(name, viewed.product.name)) return record; // the page names a different product: trust it
  const v = viewed.product;
  return {
    ...record,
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

module.exports = { fillFromViewed, sameProduct };
