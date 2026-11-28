// Opt-in training samples (pure helpers). After the assistant SAVES a shopping action (added to cart, removed,
// wishlisted, checkout, bought, payment, subscription) and the customer has agreed in My ShopWise, the moment is sent
// to ShopWise as a training sample: the OCR lines (the server redacts emails / phone numbers / long digit runs) and,
// only at the "text_and_screenshot" level, a downscaled JPEG of the screen. Never for views, duplicates, sensitive
// screens (those are never saved at all) or stale captures. The server re-checks every rule.

const SAMPLE_ACTIONS = new Set(["added_to_cart", "removed_from_cart", "wishlisted", "checkout_started", "bought", "subscription", "payment"]);
const CONSENT = new Set(["off", "text", "text_and_screenshot"]);
const MAX_CAPTURE_AGE_MS = 2 * 60 * 1000;
const DETECTOR = "screen-activity/rules-ocr-v1";

function shouldSample({ action, consent, result, capture, now = Date.now() }) {
  if (!SAMPLE_ACTIONS.has(action)) return false;
  if (!CONSENT.has(consent) || consent === "off") return false;
  if (!result || !Number.isInteger(result.id) || result.duplicate) return false;
  return !!capture && now - capture.at <= MAX_CAPTURE_AGE_MS && Array.isArray(capture.lines);
}

function sampleBody({ detectionId, lines, jpegB64 = null, consent }) {
  return {
    detection_id: detectionId,
    detector: DETECTOR,
    lines: lines.slice(0, 400).map((l) => ({
      text: String(l.text ?? "").slice(0, 300), top: l.top, left: l.left, width: l.width, height: l.height, confidence: l.confidence,
    })),
    screenshot_jpeg_b64: consent === "text_and_screenshot" ? jpegB64 : null,
  };
}

module.exports = { SAMPLE_ACTIONS, MAX_CAPTURE_AGE_MS, DETECTOR, shouldSample, sampleBody };
