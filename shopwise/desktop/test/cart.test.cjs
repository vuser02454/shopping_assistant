// Product-centric cart understanding: every cart row read on its own (title, price, quantity, stock), add-ons and
// charges kept apart from product prices, and the product carried across screens. Layouts are generic; one case is
// the Flipkart cart from a real capture (test/fixtures/flipkart-cart.lines.json, personal details removed).
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { detect, toApiBody } = require("../src/detect.cjs");
const { fillFromViewed } = require("../src/flow.cjs");

// One OCR line: text at (left, top), height = text size.
const L = (text, top, left = 300, height = 14) => ({ text, top, left, width: Math.max(20, text.length * height * 0.5), height, confidence: 92 });
const at = (r, name) => r.items.find((i) => i.name.startsWith(name));
const run = (lines) => detect(lines, { homeCurrency: "INR" });

// The two-item Flipkart cart from the supplied screenshot (scrolled so the first item's title is off screen).
const flipkartTwoItems = () => [
  L("flipkart.com/viewcart?explore=true&marketplace=FLIPKART", 100, 150, 14),
  L("Price Details", 189, 1006, 16),
  L("Qty: 1  ₹160", 238, 262, 16),
  L("Selling Price", 242, 1020), L("Fees", 283, 1020), L("Discounts", 326, 1020), L("Total Amount", 371, 1020),
  L("EXPRESS Delivery in 2 days, Tue", 281, 255, 12),
  L("Save for later", 324, 316), L("Remove", 324, 585), L("Buy this now", 324, 812),
  L("OnePlus Nord Buds 4 TWS Earbuds with 52dB Real-time ANC, 12mm Ti...", 382, 340, 16),
  L("Stellar Black, In the Ear", 404, 340, 11),
  L("4.2 (5,170) Assured", 428, 340, 11),
  L("Qty: 1", 466, 262, 14), L("↓5% ₹3,499 ₹3,299", 460, 340, 18),
  L("+ ₹39 Protect Promise Fee", 486, 340, 12),
  L("EXPRESS Delivery by tomorrow", 522, 255, 12),
  L("3,498", 537, 1020, 20),
  L("Save for later", 565, 316), L("Remove", 565, 585), L("Buy this now", 565, 812),
  L("Extended Warranty Plan by OneAssist", 612, 250, 12),
  L("Extended Warranty for Headphone", 658, 318, 12), L("₹279 • 1 Year", 679, 318, 12), L("Add", 669, 894, 14),
  L("OnePlus Nord Buds 4 Pro TWS Earbuds with Upto 55dB Real-time ANC...", 747, 340, 16),
  L("Raven Black, True Wireless", 769, 340, 11),
  L("4.4 (9,403)", 792, 340, 11),
  L("Currently out of stock for 000000", 820, 340, 13),
  L("Save for later", 871, 378), L("Remove", 871, 768),
];

test("1. single product in a cart: name, price, quantity read from its row", () => {
  const r = run([
    L("www.shop.example/cart", 10, 100), L("Shopping Cart", 80, 100, 28),
    L("Aurora Wireless Headphones Black", 150, 300, 18), L("₹2,499", 180, 300, 18), L("Qty: 1", 205, 300),
    L("Remove", 240, 300), L("Save for later", 240, 400),
    L("Subtotal ₹2,499", 150, 1100), L("Proceed to checkout", 200, 1100),
  ]);
  assert.equal(r.action, "added_to_cart");
  assert.deepEqual([r.product.name, r.product.price, r.product.currency, r.quantity], ["Aurora Wireless Headphones Black", "2499", "INR", 1]);
  assert.equal(r.product_role, "CART_PRODUCT");
  assert.deepEqual(r.uncertain_fields, []);
});

test("2. multiple products: each row extracted on its own; the screen alone doesn't say which was added", () => {
  const r = run([
    L("www.shop.example/cart", 10, 100),
    L("Aurora Wireless Headphones Black", 150, 300, 18), L("₹2,499", 180, 300, 18), L("Remove", 220, 300),
    L("Lumen Desk Lamp With Dimmer", 300, 300, 18), L("₹1,299", 330, 300, 18), L("Remove", 370, 300),
    L("Total Amount ₹3,798", 150, 1100),
  ]);
  assert.equal(r.items.length, 2);
  assert.deepEqual(r.items.map((i) => [i.name, i.price]), [["Aurora Wireless Headphones Black", "2499"], ["Lumen Desk Lamp With Dimmer", "1299"]]);
  assert.equal(r.product.name, null, "nothing on a cart page says which of the two was just added");
  assert.equal(r.product.price, null, "the total is never an item's price");
});

test("3. quantity greater than one", () => {
  const r = run([
    L("www.grocer.example/basket", 10, 100),
    L("Organic Toned Milk 1 Litre Pouch", 150, 300, 18), L("₹68", 180, 300, 18), L("Qty: 3", 180, 420),
    L("Remove", 220, 300),
  ]);
  assert.deepEqual([r.product.name, r.product.price, r.quantity], ["Organic Toned Milk 1 Litre Pouch", "68", 3]);
});

test("4. discounted product: the selling price, not the MRP", () => {
  const r = run(flipkartTwoItems());
  assert.equal(at(r, "OnePlus Nord Buds 4 TWS").price, "3299");
});

test("5. extended warranty: a separate add-on, its price never the product's", () => {
  const r = run(flipkartTwoItems());
  assert.deepEqual(r.addons.map((a) => [a.name, a.price]), [["Extended Warranty Plan by OneAssist", null], ["Extended Warranty for Headphone", "279"]]);
  assert.ok(!r.items.some((i) => /warranty/i.test(i.name)));
  assert.ok(!r.items.some((i) => i.price === "279"));
});

test("6. delivery fees, taxes and totals are not product prices", () => {
  const r = run([
    L("www.shop.example/cart", 10, 100),
    L("Aurora Wireless Headphones Black", 150, 300, 18), L("Delivery charges ₹40", 175, 300), L("GST ₹90", 195, 300),
    L("₹2,499", 215, 300, 18), L("Remove", 250, 300),
    L("Order total ₹2,629", 150, 1100),
  ]);
  assert.equal(r.product.price, "2499");
});

test("7. out-of-stock cart product is never the item being bought", () => {
  const r = run(flipkartTwoItems());
  const pro = at(r, "OnePlus Nord Buds 4 Pro");
  assert.equal(pro.available, false);
  assert.equal(r.product.name, "OnePlus Nord Buds 4 TWS Earbuds with 52dB Real-time ANC, 12mm Ti...", "the one orderable row");
  assert.deepEqual([r.product.price, r.product.currency, r.quantity], ["3299", "INR", 1]);
});

test("8. recommendations below the cart are not cart items", () => {
  const r = run([
    L("www.shop.example/cart", 10, 100),
    L("Aurora Wireless Headphones Black", 150, 300, 18), L("₹2,499", 180, 300, 18), L("Remove", 220, 300),
    L("Customers also bought", 320, 300, 20),
    L("Lumen Desk Lamp With Dimmer", 360, 300, 16), L("₹1,299", 385, 300), L("Add to cart", 410, 300),
    L("Nimbus Travel Pillow Grey", 360, 700, 16), L("₹799", 385, 700), L("Add to cart", 410, 700),
  ]);
  assert.deepEqual(r.items.map((i) => i.name), ["Aurora Wireless Headphones Black"]);
  assert.deepEqual([r.product.name, r.product.price], ["Aurora Wireless Headphones Black", "2499"]);
});

test("9. similar names in several sections: the cart row's own name and price", () => {
  const r = run([
    L("www.shop.example/cart", 10, 100),
    L("Aurora Wireless Headphones Black", 150, 300, 18), L("₹2,499", 180, 300, 18), L("Remove", 220, 300),
    L("Similar products", 320, 300, 20),
    L("Aurora Wireless Headphones White", 360, 300, 16), L("₹2,299", 385, 300), L("Add to cart", 410, 300),
  ]);
  assert.deepEqual([r.product.name, r.product.price], ["Aurora Wireless Headphones Black", "2499"]);
});

test("10. missing product title: that row is not named from its variant line", () => {
  const lines = flipkartTwoItems().filter((l) => !l.text.startsWith("OnePlus Nord Buds 4 TWS"));
  const r = run(lines);
  assert.ok(!r.items.some((i) => /Stellar Black/.test(i.name)));
  assert.equal(r.product.name, null);
});

test("11. missing product price: the name is kept, the price is null and flagged, nothing invented", () => {
  const r = run([
    L("www.shop.example/cart", 10, 100),
    L("Aurora Wireless Headphones Black", 150, 300, 18), L("Remove", 220, 300),
    L("Subtotal ₹2,499", 150, 1100),
  ]);
  assert.deepEqual([r.product.name, r.product.price], ["Aurora Wireless Headphones Black", null]);
  assert.ok(r.uncertain_fields.includes("price"));
});

test("12. product carried over from the previous frame picks its cart row (name, price, qty from the cart)", () => {
  const cart = run([
    L("www.shop.example/cart", 10, 100),
    L("Aurora Wireless Headphones Black", 150, 300, 18), L("₹2,499", 180, 300, 18), L("Qty: 2", 180, 420), L("Remove", 220, 300),
    L("Lumen Desk Lamp With Dimmer", 300, 300, 18), L("₹1,299", 330, 300, 18), L("Remove", 370, 300),
  ]);
  assert.equal(cart.product.name, null);
  const viewed = { product: { name: "Lumen Desk Lamp With Dimmer", price: "1299", currency: "INR" }, site: "www.shop.example", at: 1000, role: "VIEWED_PRODUCT" };
  const r = fillFromViewed(cart, viewed, { now: 2000, memoryMs: 60000 });
  assert.deepEqual([r.product.name, r.product.price, r.quantity], ["Lumen Desk Lamp With Dimmer", "1299", 1]);
  assert.equal(r.product_role_source, "this_screen", "the row is on this screen; the earlier frame only chose it");
  assert.equal(r.temporal_evidence.at(-1).name, "Lumen Desk Lamp With Dimmer");
  // A viewed product that isn't in the cart is not guessed into it.
  const other = fillFromViewed(cart, { ...viewed, product: { name: "Nimbus Travel Pillow Grey" } }, { now: 2000, memoryMs: 60000 });
  assert.equal(other.product.name, null);
});

test("the real Flipkart capture: three rows, two out of stock; the pen is the item", () => {
  const r = run(require("./fixtures/flipkart-cart.lines.json"));
  assert.equal(r.items.length, 3);
  assert.deepEqual(r.items.map((i) => i.available), [true, false, false]);
  assert.match(r.product.name, /^PILOT V7/);
  assert.deepEqual([r.product.price, r.product.currency], ["160", "INR"]);
});

test("generalisation: an Amazon-style cart (price at the row's right end, 'Delete')", () => {
  const r = run([
    L("www.store.example/gp/cart/view.html", 10, 100),
    L("Shopping Cart", 80, 300, 28), L("Price", 120, 1000),
    L("Vedaka Popular Fresh Raisins, 100gm", 160, 400, 18), L("₹79.00", 160, 1000, 18),
    L("In stock", 190, 400, 12), L("Qty: 2", 220, 400), L("Delete", 220, 480), L("Save for later", 220, 560),
    L("Subtotal (2 items): ₹158.00", 300, 800, 18),
    L("Saved for later (3 items)", 400, 300, 22),
  ]);
  assert.equal(r.action, "added_to_cart", "the cart's 'Saved for later' list is not a wishlist action");
  assert.deepEqual([r.product.name, r.product.price, r.quantity], ["Vedaka Popular Fresh Raisins, 100gm", "79", 2]);
});

test("generalisation: a fashion cart ('Move to wishlist', size and discount) and a grocery basket", () => {
  const fashion = run([
    L("www.fashion.example/checkout/cart", 10, 100),
    L("Roadster Men Slim Fit Casual Shirt", 150, 300, 16), L("Size: M  Qty: 1", 175, 300, 12),
    L("₹1,199 ₹599 (50% OFF)", 200, 300, 16), L("Remove", 240, 300), L("Move to wishlist", 240, 420),
  ]);
  assert.deepEqual([fashion.product.name, fashion.product.price], ["Roadster Men Slim Fit Casual Shirt", "599"]);
  const grocery = run([
    L("www.grocer.example/basket", 10, 100),
    L("Fresh Bananas Robusta 1 Dozen", 150, 300, 16), L("₹54", 175, 300, 16), L("Remove", 210, 300),
    L("Handling charge ₹9", 300, 300), L("Delivery fee ₹25", 320, 300), L("To pay ₹88", 350, 300),
  ]);
  assert.deepEqual([grocery.product.name, grocery.product.price], ["Fresh Bananas Robusta 1 Dozen", "54"]);
});

test("confidence: the product read well doesn't make the action a purchase; brand only from on-page evidence", () => {
  const r = run([
    L("www.shop.example/cart", 10, 100),
    L("Aurora Wireless Headphones Black", 150, 300, 18), L("₹2,499", 180, 300, 18), L("Remove", 220, 300),
    L("Brand: Aurora", 260, 300, 12),
  ]);
  assert.equal(r.action, "added_to_cart");
  assert.notEqual(r.action, "bought");
  assert.ok(r.extraction_confidence > 0 && r.detection_confidence > 0);
  assert.equal(r.brand, "Aurora");
  const body = toApiBody(r, { confirmation: "auto" });
  assert.deepEqual([body.name, body.price, body.brand, body.quantity, body.action], ["Aurora Wireless Headphones Black", "2499", "Aurora", 1, "added_to_cart"]);
  const noBrand = run([L("www.shop.example/cart", 10, 100), L("Aurora Wireless Headphones Black", 150, 300, 18), L("Remove", 220, 300)]);
  assert.equal(noBrand.brand, null, "a first word alone is not a brand");
});

// A cart drawer (quick-commerce style) whose rows have "− 1 +" steppers OCR doesn't read, no Remove button.
const drawer = () => [
  L("grocer.example/cn/breakfast-cereals/cid/f804?cart=open", 100, 150),
  L("Buy Breakfast Cereals Online", 330, 300, 30),
  L("Kellogg's Chocos 250 g", 600, 300, 16), L("₹137", 580, 300, 16), L("ADD", 640, 300),
  L("Cart", 149, 1346, 16), L("Coupons & offers", 205, 1327, 18), L("Login to view coupons", 291, 1426, 20),
  L("Delivering in minutes", 419, 1373, 16),
  L("Kellogg's Multigrain Chocos | More Chocolatey", 489, 1375, 15), L("1 pack (250 g)", 521, 1375, 11), L("₹144 ₹137", 530, 1720, 12),
  L("Kellogg's Corn Flakes Almonds & Honey | Power", 558, 1375, 15), L("Breakfast", 583, 1375, 15), L("1 pack (1 kg)", 603, 1375, 11), L("₹540 ₹377", 618, 1720, 12),
  L("Forgot something? Add More Items", 657, 1444, 13), L("Bill Summary", 723, 1369, 18), L("Item Total ₹514", 789, 1326, 14),
];

test("cart drawer without Remove buttons: each item in the drawer read separately, not the page heading or the grid", () => {
  const r = run(drawer());
  assert.equal(r.action, "added_to_cart");
  assert.deepEqual(r.items.map((i) => [i.name, i.price]), [
    ["Kellogg's Multigrain Chocos | More Chocolatey", "137"], ["Kellogg's Corn Flakes Almonds & Honey | Power Breakfast", "377"]]);
  assert.equal(r.product.name, null);
  assert.notEqual(r.product.price, "514", "the item total is no item's price");
});

test("every orderable cart item becomes its own add-to-cart record; out-of-stock ones don't", () => {
  const { cartItemRecords } = require("../src/flow.cjs");
  const recs = cartItemRecords(run(drawer()));
  assert.deepEqual(recs.map((x) => [x.action, x.product.name, x.product.price, x.quantity, x.product_role]), [
    ["added_to_cart", "Kellogg's Multigrain Chocos | More Chocolatey", "137", 1, "CART_PRODUCT"],
    ["added_to_cart", "Kellogg's Corn Flakes Almonds & Honey | Power Breakfast", "377", 1, "CART_PRODUCT"]]);
  assert.ok(recs.every((x) => !x.items && x.uncertain_fields.includes("quantity")));
  assert.deepEqual(cartItemRecords(run(flipkartTwoItems())).map((x) => x.product.name), [], "one orderable row: the record already names it");
});

test("a category heading ('Buy Breakfast Cereals Online') is never a product name", () => {
  const r = run([L("grocer.example/cn/breakfast-cereals", 100, 150), L("Buy Breakfast Cereals Online", 330, 300, 30), L("Added to cart", 230, 1249, 20)]);
  assert.equal(r.action, "added_to_cart");
  assert.equal(r.product.name, null);
});
