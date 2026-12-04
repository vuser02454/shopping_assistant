// Cross-application regression suite for semantic roles (hand-written OCR-line screens, several entities per screen).
// Each line: L(top, text, height = 18, left?, width?). Expectations are what a person reading the screen would say.
//   expect.action          detect() action (null = no record)
//   expect.product         the product the record should name (string, list of acceptable names, or null = none)
//   expect.roles           { "<text on screen>": "<ROLE>" } for entities on the screen
// Multi-frame cases (frames: [...]) replay main.cjs's flow: product page remembered, later screens filled from it.
// These screens were written by the same author as the rules; they are a regression check, not proof of generality.

const L = (top, text, height = 18, left = null, width = null) =>
  ({ text, top, height, confidence: 90, ...(left != null ? { left, width: width ?? text.length * 8 } : {}) });

const cases = [
  // ------------------------------------------------------------------ food delivery tracking
  { id: "food-fnc-tracking", app: "food_delivery_tracking", lines: [
      L(90, "foodnevercomes.com/track/FNC-58213"), L(160, "Order confirmed", 28), L(210, "Kitchen is cooking your food"),
      L(240, "Rider picked up your order"), L(300, "Your rider", 16), L(320, "Whiskers the Cat", 26),
      L(352, "Whiskers the Cat is on the way"), L(420, "You might also like", 22),
      L(450, "Katsu Curry", 20, 40, 120), L(474, "$12.50", 18, 40, 60), L(450, "Pad Thai Noodles", 20, 300, 150), L(474, "$10.00", 18, 300, 60)],
    expect: { action: "bought", product: null, roles: { "Whiskers the Cat": "DELIVERY_PERSON", "Katsu Curry": "PRODUCT_RECOMMENDATION",
      "Pad Thai Noodles": "PRODUCT_RECOMMENDATION", "Order confirmed": "ORDER_CONFIRMATION", "Kitchen is cooking your food": "ORDER_STATUS",
      "Rider picked up your order": "DELIVERY_STATUS" } } },
  { id: "food-items-rider-recs", app: "food_delivery_tracking", lines: [
      L(100, "Order confirmed", 28), L(140, "Arriving in 25 mins"), L(190, "Your order", 22), L(220, "Chicken Katsu Curry", 20),
      L(244, "1 x $12.50"), L(280, "Garlic Naan Bread", 20), L(304, "2 x $3.00"), L(350, "Your rider", 18), L(372, "Whiskers the Cat", 22),
      L(400, "Whiskers the Cat is on the way"), L(460, "You might also like", 22), L(490, "Mango Lassi Large", 20), L(514, "$4.00")],
    expect: { action: "bought", product: ["Chicken Katsu Curry", "Garlic Naan Bread"], roles: { "Chicken Katsu Curry": "PURCHASED_PRODUCT",
      "Garlic Naan Bread": "PURCHASED_PRODUCT", "Whiskers the Cat": "DELIVERY_PERSON", "Mango Lassi Large": "PRODUCT_RECOMMENDATION",
      "Arriving in 25 mins": "ESTIMATED_DELIVERY_TIME" } } },
  { id: "food-rider-label", app: "food_delivery_tracking", lines: [
      L(100, "Thanks for your order", 26), L(140, "Order #FD-99821"), L(180, "Out for delivery"), L(220, "Delivery partner: Ravi Kumar"),
      L(280, "Paneer Butter Masala", 20), L(304, "Qty 1"), L(328, "₹289")],
    expect: { action: "bought", product: "Paneer Butter Masala", roles: { "Ravi Kumar": "DELIVERY_PERSON", "Paneer Butter Masala": "PURCHASED_PRODUCT",
      "Order #FD-99821": "ORDER_ID", "Out for delivery": "DELIVERY_STATUS" } } },
  { id: "food-rider-name-only", app: "food_delivery_tracking", lines: [
      L(100, "Order confirmed", 28), L(150, "Your rider is nearby"), L(190, "Sam Carter", 24), L(230, "Arriving in 5 min")],
    expect: { action: "bought", product: null, roles: { "Sam Carter": "DELIVERY_PERSON", "Arriving in 5 min": "ESTIMATED_DELIVERY_TIME" } } },
  { id: "food-item-in-status", app: "food_delivery_tracking", lines: [
      L(100, "Order confirmed", 28), L(140, "Your Katsu Curry is on the way"), L(180, "Arriving in 12 mins"),
      L(240, "Katsu Curry", 20), L(264, "$12.50"), L(300, "Order total $14.20")],
    expect: { action: "bought", product: "Katsu Curry", roles: { "Katsu Curry": "PURCHASED_PRODUCT", "Order total $14.20": "PAYMENT_AMOUNT" } } },
  { id: "food-restaurant-and-rider", app: "food_delivery_tracking", lines: [
      L(100, "Order confirmed", 28), L(140, "Restaurant: Tokyo Curry House"), L(180, "Preparing your order"), L(230, "Your order", 22),
      L(260, "Chicken Katsu Don", 20), L(284, "1 x ₹349"), L(330, "Rider: Whiskers the Cat")],
    expect: { action: "bought", product: "Chicken Katsu Don", roles: { "Tokyo Curry House": "MERCHANT_NAME", "Chicken Katsu Don": "PURCHASED_PRODUCT",
      "Whiskers the Cat": "DELIVERY_PERSON", "Preparing your order": "ORDER_STATUS" } } },
  { id: "food-no-headers", app: "food_delivery_tracking", lines: [
      L(100, "Order confirmed", 28), L(140, "Rider picked up your order"), L(170, "Whiskers the Cat is on the way"),
      L(240, "Katsu Curry Bowl", 20), L(264, "$12.50"), L(320, "Pad Thai Noodles", 20), L(344, "$10.00")],
    expect: { action: "bought", product: null, roles: { "Katsu Curry Bowl": "PRODUCT_RECOMMENDATION", "Pad Thai Noodles": "PRODUCT_RECOMMENDATION" } } },
  { id: "food-rider-heading-only", app: "food_delivery_tracking", lines: [
      L(100, "Order confirmed", 28), L(140, "Rider picked up your order"), L(190, "Whiskers the Cat", 26), L(230, "Arriving in 8 mins")],
    expect: { action: "bought", product: null, roles: { "Whiskers the Cat": "DELIVERY_PERSON" } } },
  { id: "food-order-again", app: "food_delivery_tracking", lines: [
      L(100, "Thanks for your order", 26), L(140, "Order ID: SW-44120"), L(190, "Margherita Pizza Medium", 20), L(214, "Qty: 1"), L(238, "₹399"),
      L(290, "Order again", 22), L(320, "Farmhouse Pizza Large", 20), L(344, "₹549")],
    expect: { action: "bought", product: "Margherita Pizza Medium", roles: { "Margherita Pizza Medium": "PURCHASED_PRODUCT",
      "Farmhouse Pizza Large": "PRODUCT_RECOMMENDATION" } } },

  // ------------------------------------------------------------------ grocery / quick commerce
  { id: "grocery-cart", app: "grocery", lines: [
      L(80, "Your cart", 24), L(120, "Amul Taaza Toned Milk 1 L", 20), L(144, "₹54"), L(180, "Delivery in 8 minutes"),
      L(230, "Add more items", 22), L(260, "Britannia Brown Bread 400 g", 20), L(284, "₹45"), L(340, "Proceed to Checkout")],
    expect: { action: "added_to_cart", product: "Amul Taaza Toned Milk 1 L", roles: { "Amul Taaza Toned Milk 1 L": "CART_PRODUCT",
      "Britannia Brown Bread 400 g": "PRODUCT_RECOMMENDATION" } } },
  { id: "grocery-order-placed", app: "grocery", lines: [
      L(80, "Order placed", 28), L(120, "Delivery partner Arjun is on the way"), L(170, "Items in this order", 22),
      L(200, "Fresh Bananas Robusta 6 pcs", 20), L(224, "x 1  ₹42"), L(260, "Tata Salt Iodised 1 kg", 20), L(284, "x 2  ₹56"), L(330, "Bill total ₹98")],
    expect: { action: "bought", product: ["Fresh Bananas Robusta 6 pcs", "Tata Salt Iodised 1 kg"], roles: { "Arjun": "DELIVERY_PERSON",
      "Fresh Bananas Robusta 6 pcs": "PURCHASED_PRODUCT", "Tata Salt Iodised 1 kg": "PURCHASED_PRODUCT" } } },
  { id: "grocery-search", app: "grocery", lines: [
      L(80, "Showing results for milk", 22), L(120, "Amul Gold Full Cream Milk 500 ml", 20, 20, 170), L(120, "Mother Dairy Toned Milk 500 ml", 20, 210, 160),
      L(150, "₹34", 18, 20, 30), L(150, "₹28", 18, 210, 30), L(180, "Add to cart", 18, 20, 90), L(180, "Add to cart", 18, 210, 90)],
    expect: { action: "needs_choice", product: null, roles: { "Amul Gold Full Cream Milk 500 ml": "SEARCH_RESULT_PRODUCT",
      "Mother Dairy Toned Milk 500 ml": "SEARCH_RESULT_PRODUCT" } } },

  // ------------------------------------------------------------------ e-commerce product pages
  { id: "ecom-product-recs", app: "ecommerce_product_page", lines: [
      L(90, "shop.example.com/p/sony-wh1000xm5"), L(150, "Sony WH-1000XM5 Wireless Headphones", 34), L(200, "$348.00", 26),
      L(250, "Add to Cart"), L(280, "Buy Now"), L(360, "Customers who viewed this item also viewed", 20),
      L(400, "Bose QuietComfort 45 Headphones", 16, 40, 200), L(400, "Apple AirPods Max Silver", 16, 300, 180),
      L(424, "$279.00", 16, 40, 60), L(424, "$449.00", 16, 300, 60)],
    expect: { action: "needs_choice", product: "Sony WH-1000XM5 Wireless Headphones", roles: { "Sony WH-1000XM5 Wireless Headphones": "VIEWED_PRODUCT",
      "Bose QuietComfort 45 Headphones": "PRODUCT_RECOMMENDATION", "Apple AirPods Max Silver": "PRODUCT_RECOMMENDATION" } } },
  { id: "ecom-person-named-product", app: "ecommerce_product_page", lines: [
      L(150, "Whiskers the Cat Plush Toy 30 cm", 32), L(200, "$19.99", 24), L(240, "Free delivery by Tuesday"), L(280, "Add to Cart")],
    expect: { action: "needs_choice", product: "Whiskers the Cat Plush Toy 30 cm", roles: { "Whiskers the Cat Plush Toy 30 cm": "VIEWED_PRODUCT" } } },
  { id: "ecom-search-grid", app: "search_results", lines: [
      L(80, "1-24 of 300 results for running shoes", 18), L(140, "Nike Pegasus 40 Running Shoes", 18, 20, 220),
      L(140, "Adidas Ultraboost Light Shoes", 18, 400, 220), L(166, "$129.99", 18, 20, 60), L(166, "$189.99", 18, 400, 60),
      L(200, "Add to Cart", 18, 20, 90), L(200, "Add to Cart", 18, 400, 90)],
    expect: { action: "needs_choice", product: null, roles: { "Nike Pegasus 40 Running Shoes": "SEARCH_RESULT_PRODUCT",
      "Adidas Ultraboost Light Shoes": "SEARCH_RESULT_PRODUCT" } } },

  // ------------------------------------------------------------------ carts, checkout, wishlist, removal
  { id: "cart-with-fbt", app: "shopping_cart", lines: [
      L(80, "Shopping Cart", 28), L(130, "Logitech MX Master 3S Mouse", 20), L(154, "Qty: 1"), L(178, "$99.99"),
      L(220, "Subtotal (1 item): $99.99"), L(250, "Proceed to checkout"), L(310, "Frequently bought together", 20),
      L(340, "Logitech MX Keys Keyboard", 18), L(364, "$109.99")],
    expect: { action: "added_to_cart", product: "Logitech MX Master 3S Mouse", roles: { "Logitech MX Master 3S Mouse": "CART_PRODUCT",
      "Logitech MX Keys Keyboard": "PRODUCT_RECOMMENDATION", "Subtotal (1 item): $99.99": "PAYMENT_AMOUNT" } } },
  { id: "checkout-review", app: "checkout", lines: [
      L(80, "Secure checkout", 24), L(120, "Review your order", 22), L(160, "Deliver to: Priya Sharma, 12 MG Road"), L(210, "Order summary", 20),
      L(240, "Kindle Paperwhite 16 GB", 20), L(264, "Qty 1"), L(288, "£149.99"), L(330, "Place your order")],
    expect: { action: "checkout_started", product: "Kindle Paperwhite 16 GB", roles: { "Kindle Paperwhite 16 GB": "CART_PRODUCT",
      "Deliver to: Priya Sharma, 12 MG Road": "DELIVERY_ADDRESS" } } },
  { id: "wishlist-similar", app: "wishlist", lines: [
      L(80, "Added to wishlist", 22), L(120, "Levi's 511 Slim Fit Jeans", 22), L(150, "$59.50"), L(200, "Similar products", 20),
      L(230, "Wrangler Regular Fit Jeans", 18), L(254, "$45.00")],
    expect: { action: "wishlisted", product: "Levi's 511 Slim Fit Jeans", roles: { "Levi's 511 Slim Fit Jeans": "WISHLIST_PRODUCT",
      "Wrangler Regular Fit Jeans": "PRODUCT_RECOMMENDATION" } } },
  { id: "removed-recs", app: "shopping_cart", lines: [
      L(80, "Apple Watch SE was removed from cart", 20), L(140, "Recommended for you", 20), L(170, "Apple Watch Sport Band", 18), L(194, "$49.00")],
    expect: { action: "removed_from_cart", product: "Apple Watch SE", roles: { "Apple Watch Sport Band": "PRODUCT_RECOMMENDATION" } } },

  // ------------------------------------------------------------------ order confirmation pages
  { id: "order-confirm-also-bought", app: "order_confirmation", lines: [
      L(80, "Thank you for your order!", 28), L(120, "Order number: 112-5532219-7781"), L(170, "Kindle Paperwhite 16 GB", 20), L(194, "Qty 1"),
      L(218, "£149.99"), L(250, "Arriving Thursday"), L(300, "Customers also bought", 20), L(330, "Kindle Paperwhite Leather Cover", 18), L(354, "£24.99")],
    expect: { action: "bought", product: "Kindle Paperwhite 16 GB", roles: { "Kindle Paperwhite 16 GB": "PURCHASED_PRODUCT",
      "Kindle Paperwhite Leather Cover": "PRODUCT_RECOMMENDATION", "Order number: 112-5532219-7781": "ORDER_ID" } } },
  { id: "order-tracking-driver", app: "delivery_tracking", lines: [
      L(80, "Order placed: Nov 12", 18), L(120, "Out for delivery", 24), L(160, "Tracking ID: 1Z999AA10123456784"), L(200, "Driver: Maria Gonzalez"),
      L(250, "Instant Pot Duo 7-in-1 Cooker", 20), L(274, "Qty: 1"), L(298, "$89.95")],
    expect: { action: "bought", product: "Instant Pot Duo 7-in-1 Cooker", roles: { "Maria Gonzalez": "DELIVERY_PERSON",
      "Tracking ID: 1Z999AA10123456784": "TRACKING_INFORMATION", "Instant Pot Duo 7-in-1 Cooker": "PURCHASED_PRODUCT" } } },
  { id: "order-person-named-product-and-courier", app: "order_confirmation", lines: [
      L(80, "Order confirmed", 28), L(120, "Your order", 22), L(150, "Whiskers the Cat Plush Toy", 20), L(174, "Qty 1"), L(198, "$19.99"),
      L(240, "Your courier Whiskers is on the way")],
    expect: { action: "bought", product: "Whiskers the Cat Plush Toy", roles: { "Whiskers the Cat Plush Toy": "PURCHASED_PRODUCT", "Whiskers": "DELIVERY_PERSON" } } },
  { id: "order-confirm-grid-recs", app: "order_confirmation", lines: [
      L(80, "Order confirmed", 28), L(120, "Order ID: OD-77812"), L(200, "Philips Air Fryer HD9252", 18, 20, 200),
      L(200, "Prestige Induction Cooktop", 18, 300, 200), L(224, "₹6,999", 18, 20, 60), L(224, "₹2,199", 18, 300, 60)],
    expect: { action: "bought", product: null, roles: { "Philips Air Fryer HD9252": "PRODUCT_RECOMMENDATION", "Prestige Induction Cooktop": "PRODUCT_RECOMMENDATION" } } },

  // ------------------------------------------------------------------ subscriptions, payments
  { id: "subscription-confirmed", app: "subscription", lines: [
      L(80, "Welcome to Premium", 28), L(130, "Spotify Premium Individual", 22), L(160, "£11.99/month"), L(190, "Next billing date 28 Dec 2026"),
      L(230, "Payment successful")],
    expect: { action: "subscription", product: "Spotify Premium Individual", roles: { "Spotify Premium Individual": "PURCHASED_PRODUCT", "Payment successful": "PAYMENT_STATUS" } } },
  { id: "subscription-plans", app: "subscription", lines: [
      L(80, "Choose your plan", 28), L(130, "Premium Family", 22), L(160, "£17.99/month"), L(200, "Premium Duo", 22), L(230, "£14.99/month"),
      L(270, "Cancel anytime. Plan auto-renews monthly.")],
    expect: { action: null, product: null, roles: {} } },
  { id: "payment-utility", app: "payment", lines: [
      L(80, "Payment successful", 28), L(130, "Bescom Electricity Bill", 22), L(160, "₹1,250", 24), L(200, "Transaction ID TXN44556677")],
    expect: { action: "payment", product: "Bescom Electricity Bill", roles: { "Bescom Electricity Bill": "PURCHASED_PRODUCT", "Transaction ID TXN44556677": "ORDER_ID" } } },
  { id: "payment-options", app: "payment", lines: [
      L(80, "Payment options", 24), L(120, "boAt Airdopes 141 Earbuds", 20), L(150, "Pay ₹1,299", 22), L(200, "UPI / Wallets")],
    expect: { action: "checkout_started", product: "boAt Airdopes 141 Earbuds", roles: { "boAt Airdopes 141 Earbuds": "CART_PRODUCT" } } },
];

// ------------------------------------------------------------------ multi-frame sequences
const sequences = [
  { id: "seq-food-cart-to-delivery", app: "food_delivery_tracking", frames: [
      { at: 0, lines: [L(90, "foodnevercomes.com/menu/katsu"), L(150, "Katsu Curry Set", 32), L(200, "$12.50", 24), L(250, "Add to cart")],
        expect: { action: "needs_choice", product: "Katsu Curry Set" } },
      { at: 1, lines: [L(90, "foodnevercomes.com/cart"), L(150, "Added to cart", 26), L(190, "Go to cart")],
        expect: { action: "added_to_cart", product: "Katsu Curry Set", role_source: "earlier_frame" } },
      { at: 2, lines: [L(90, "foodnevercomes.com/checkout"), L(150, "Review your order", 24), L(190, "Order summary", 20), L(220, "Katsu Curry Set", 20),
          L(244, "Qty 1"), L(268, "$12.50"), L(300, "Place your order")],
        expect: { action: "checkout_started", product: "Katsu Curry Set", role_source: "this_screen" } },
      { at: 3, lines: [L(90, "foodnevercomes.com/order/FNC-58213"), L(150, "Order confirmed", 28), L(190, "Order ID: FNC-58213"),
          L(240, "You might also like", 22), L(270, "Pad Thai Noodles", 20), L(294, "$10.00")],
        expect: { action: "bought", product: "Katsu Curry Set", role_source: "earlier_frame", auto_confirmable: false } },
      { at: 4, lines: [L(90, "foodnevercomes.com/order/FNC-58213"), L(150, "Order confirmed", 28), L(190, "Rider picked up your order"),
          L(220, "Whiskers the Cat is on the way"), L(280, "Hungry again? Try these", 22), L(310, "Mango Sticky Rice", 20), L(334, "$6.00")],
        expect: { action: "bought", product: "Katsu Curry Set", role_source: "earlier_frame", auto_confirmable: false, duplicate_of_previous: true,
          roles: { "Whiskers the Cat": "DELIVERY_PERSON", "Mango Sticky Rice": "PRODUCT_RECOMMENDATION" } } },
    ] },
  { id: "seq-viewed-then-other-purchase", app: "ecommerce", frames: [
      { at: 0, lines: [L(150, "Sony WH-1000XM5 Wireless Headphones", 34), L(200, "$348.00", 26), L(250, "Add to Cart")],
        expect: { action: "needs_choice", product: "Sony WH-1000XM5 Wireless Headphones" } },
      { at: 2, lines: [L(80, "Thank you for your order!", 28), L(120, "Order #ORD-55821"), L(170, "Bose QuietComfort 45 Headphones", 20), L(194, "Qty 1"), L(218, "$279.00")],
        expect: { action: "bought", product: "Bose QuietComfort 45 Headphones", role_source: "this_screen", auto_confirmable: true } },
    ] },
  { id: "seq-viewed-then-unnamed-order", app: "ecommerce", frames: [
      { at: 0, lines: [L(150, "Sony WH-1000XM5 Wireless Headphones", 34), L(200, "$348.00", 26), L(250, "Add to Cart")],
        expect: { action: "needs_choice", product: "Sony WH-1000XM5 Wireless Headphones" } },
      { at: 3, lines: [L(80, "Thank you for your order!", 28), L(120, "Order #ORD-99120"), L(160, "Order total $348.00")],
        expect: { action: "bought", product: "Sony WH-1000XM5 Wireless Headphones", role_source: "earlier_frame", auto_confirmable: false } },
    ] },
];

module.exports = { cases, sequences, L };
