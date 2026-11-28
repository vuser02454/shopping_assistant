// Semantic roles before product extraction: delivery people, recommendations and statuses never become purchases.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { detect, toApiBody } = require("../src/detect.cjs");
const { analyseScreen, deliverySentence, PRODUCT_ROLES } = require("../src/semantics.cjs");
const { fillFromViewed } = require("../src/flow.cjs");
const { cases, sequences, L } = require("./fixtures/semantic-suite.cjs");

const role = (r, text) => r.semantic.entities.find((e) => e.text.toLowerCase() === text.toLowerCase())?.role;
const byId = (id) => cases.find((c) => c.id === id).lines;
const MIN = 60_000;

test("FoodNeverComes tracking screen: the rider and the recommendations are not the purchase", () => {
  const r = detect(byId("food-fnc-tracking"));
  assert.equal(r.action, "bought");
  assert.equal(r.product.name, null, "no item of the order is on screen, so no product is named");
  assert.equal(r.product.price, null, "a recommendation's price is not the order's amount");
  assert.equal(r.status, "needs_confirmation");
  assert.equal(role(r, "Whiskers the Cat"), "DELIVERY_PERSON");
  assert.equal(role(r, "Katsu Curry"), "PRODUCT_RECOMMENDATION");
  assert.equal(role(r, "Order confirmed"), "ORDER_CONFIRMATION");
  const rel = r.semantic.relationships.find((x) => x.source_text === "Whiskers the Cat" && x.relation === "DELIVERY_PERSON_FOR");
  assert.equal(rel?.target, "CURRENT_ORDER");
  for (const e of r.semantic.entities) {
    assert.ok(e.role && typeof e.confidence === "number" && e.source && Array.isArray(e.evidence) && e.frame?.at, JSON.stringify(e));
  }
  assert.throws(() => toApiBody({ ...r, product: { ...r.product, name: "" } }), /name/);
});

test("the same food names become the purchase only with order-item evidence", () => {
  const r = detect(byId("food-items-rider-recs"));
  assert.ok(["Chicken Katsu Curry", "Garlic Naan Bread"].includes(r.product.name));
  assert.equal(r.product_role, "PURCHASED_PRODUCT");
  assert.equal(role(r, "Mango Lassi Large"), "PRODUCT_RECOMMENDATION");
  assert.equal(role(r, "Whiskers the Cat"), "DELIVERY_PERSON");
  assert.equal(detect(byId("food-item-in-status")).product.name, "Katsu Curry", "\"Your Katsu Curry is on the way\" names the item");
});

test("a name is not assumed to be a delivery person", () => {
  // product named like a person, on a product page and in an order with a courier who shares a word with it
  assert.equal(detect(byId("ecom-person-named-product")).product.name, "Whiskers the Cat Plush Toy 30 cm");
  const order = detect(byId("order-person-named-product-and-courier"));
  assert.equal(order.product.name, "Whiskers the Cat Plush Toy");
  assert.equal(role(order, "Whiskers"), "DELIVERY_PERSON");
  // "<X> is on the way" without any order / delivery context is not enough
  const { semantic } = analyseScreen([L(100, "Alex is on the way"), L(140, "See you at the cafe")], { action: "needs_choice" });
  assert.notEqual(semantic.entities.find((e) => e.text === "Alex")?.role, "DELIVERY_PERSON");
  // a name alone on a tracking screen, with no rider label: UNKNOWN, never a purchase
  const lone = detect(byId("food-rider-heading-only"));
  assert.equal(lone.product.name, null);
  assert.equal(role(lone, "Whiskers the Cat"), "UNKNOWN");
});

test("delivery sentences: agents, shipments and named items are told apart", () => {
  assert.equal(deliverySentence("Whiskers the Cat is on the way").person, "Whiskers the Cat");
  assert.equal(deliverySentence("Delivery partner Arjun is on the way").person, "Arjun");
  assert.equal(deliverySentence("Rider: Ravi Kumar").person, "Ravi Kumar");
  assert.equal(deliverySentence("Your order is on the way").person, undefined);
  assert.equal(deliverySentence("Rider picked up your order").person, undefined);
  assert.equal(deliverySentence("Your Katsu Curry is on the way").item, "Katsu Curry");
  assert.equal(deliverySentence("Free delivery on orders over $20"), null);
});

test("status sentences containing 'your order' do not open an order-items section", () => {
  const r = detect([L(100, "Order confirmed", 28), L(140, "Rider picked up your order"), L(200, "Katsu Curry Bowl", 20), L(224, "$12.50"),
    L(280, "Pad Thai Noodles", 20), L(304, "$10.00")]);
  assert.equal(r.product.name, null);
});

test("financial integrity: checkout, payment options, recommendations and viewed products are never purchases", () => {
  assert.equal(detect(byId("checkout-review")).action, "checkout_started");
  assert.equal(detect(byId("payment-options")).action, "checkout_started");
  for (const c of cases) {
    const r = detect(c.lines);
    if (!r?.product) continue;
    if (["bought", "payment", "subscription"].includes(r.action) && r.product.name) {
      assert.equal(r.product_role, "PURCHASED_PRODUCT", c.id);
    }
    const named = r.semantic.entities.find((e) => e.text === r.product.name);
    if (named) assert.ok(PRODUCT_ROLES.has(named.role), `${c.id}: product named from a ${named.role} line`);
  }
  assert.throws(() => toApiBody({ ...detect(byId("food-fnc-tracking")), product: { name: "Whiskers the Cat" }, product_role: "DELIVERY_PERSON" }), /not a product/);
});

test("temporal context: identity carried from earlier frames is marked and never proves a purchase", () => {
  const seq = sequences.find((s) => s.id === "seq-food-cart-to-delivery").frames;
  let viewed = null;
  const out = seq.map((f) => {
    const now = f.at * MIN;
    let r = detect(f.lines, { now: new Date(now) });
    if (r.action !== "needs_choice") r = fillFromViewed(r, viewed, { now, memoryMs: 30 * MIN });
    if (r.product.name) viewed = { product: r.product, site: r.site, at: now, role: r.product_role, role_confidence: r.product_role_confidence };
    return r;
  });
  assert.deepEqual(out.map((r) => r.product.name), Array(5).fill("Katsu Curry Set"), "the rider never replaces the product");
  assert.equal(out[1].product_role_source, "earlier_frame");
  assert.equal(out[2].product_role_source, "this_screen");
  for (const r of out.slice(3)) {
    const body = toApiBody(r, { confirmation: "auto" });
    assert.equal(body.product_role_source, "earlier_frame");
    assert.notEqual(body.product_role, "PURCHASED_PRODUCT");
    assert.ok(r.temporal_evidence?.[0]?.frame_at);
  }
  assert.equal(role(out[4], "Whiskers the Cat"), "DELIVERY_PERSON");
});

test("regression suite: no false purchases, no delivery person or recommendation as a purchase", () => {
  for (const c of cases) {
    const r = detect(c.lines);
    assert.equal(r?.action ?? null, c.expect.action, c.id);
    if (["bought", "payment", "subscription"].includes(c.expect.action) && c.expect.product == null) assert.equal(r.product.name, null, c.id);
    for (const [text, want] of Object.entries(c.expect.roles)) {
      const got = role(r, text);
      if (want === "DELIVERY_PERSON" || want === "PRODUCT_RECOMMENDATION") assert.notEqual(got, "PURCHASED_PRODUCT", `${c.id}: ${text}`);
    }
  }
});

test("element-detector boxes add evidence but cannot make a rider a product", () => {
  const lines = [L(100, "Order confirmed", 28), L(140, "Whiskers the Cat is on the way"), L(190, "Whiskers the Cat", 24, 20, 160)];
  const r = detect(lines, { elements: [{ label: "PRODUCT_NAME", box: [10, 185, 200, 220], score: 0.9 }] });
  assert.equal(r.product.name, null);
  const e = r.semantic.entities.find((x) => x.text === "Whiskers the Cat" && x.frame.left === 20);
  assert.equal(e.role, "UNKNOWN");
  assert.ok(e.evidence.some((x) => x.startsWith("element detector")));
});
