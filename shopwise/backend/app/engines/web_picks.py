"""Real-world product suggestions found by Gemini with Google Search grounding.

Gemini searches the web (the `google_search` tool) and names specific products that are sold today, either related to
what the customer recently carted or bought, or popular right now. Safeguards:
* only products named in a grounded answer (with web sources) are used; ungrounded answers are discarded;
* no prices are taken from Gemini (prices change and numbers must come from ShopWise);
* every pick links to a real Google Shopping search for its exact name, and the web sources Gemini used are returned
  so the customer can check them;
* any failure returns [] and the chat falls back to ShopWise's own picks.
"""

from __future__ import annotations

import json
import logging
import re

import httpx

from app.engines.shopping_links import shopping_link

log = logging.getLogger("shopwise.web_picks")

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def build_prompt(seeds: list[str], interests: list[str], n: int = 3) -> str:
    if seeds:
        context = ("go well with, or are the natural next purchase after, these items the shopper recently had in their "
                   f"cart or bought: {json.dumps(seeds[:5], ensure_ascii=False)}")
    else:
        cats = ", ".join(interests[:4]) or "electronics, groceries, personal care and fitness"
        context = f"are popular best-sellers right now in India in these categories: {cats}"
    return (
        f"You are helping a shopper in India. Using Google Search, find {n} specific products, with real brand and model "
        f"names, that are currently sold online and that {context}. "
        "Only include products you actually found in the search results. Do not include prices or links. "
        'Reply with ONLY a JSON array, no other text: [{"name": "<brand and model>", "why": "<at most 12 words>"}]'
    )


def _parse(text: str) -> list[dict]:
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        rows = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return []
    out, seen = [], set()
    for r in rows if isinstance(rows, list) else []:
        name = str(r.get("name", "")).strip() if isinstance(r, dict) else ""
        why = str(r.get("why", "")).strip() if isinstance(r, dict) else ""
        key = name.lower()
        if not (2 <= len(name.split()) and len(name) <= 120) or key in seen:
            continue
        if re.search(r"(₹|rs\.?\s?\d|\$\s?\d|https?://)", name, re.I):
            continue  # no prices or links in names
        seen.add(key)
        out.append({"name": name, "why": re.sub(r"(₹|rs\.?|inr|\$)\s?[\d,]+(\.\d+)?", "", why, flags=re.I)[:120]})
    return out


def find(seeds: list[str], interests: list[str], api_key: str, model: str, *, n: int = 3,
         client: httpx.Client | None = None) -> dict:
    """{"picks": [...], "sources": [{"title", "url"}], "queries": [...]}, or empty picks on any problem."""
    empty = {"picks": [], "sources": [], "queries": []}
    if not api_key:
        return empty
    http = client or httpx.Client(timeout=25)
    try:
        r = http.post(ENDPOINT.format(model=model), headers={"x-goog-api-key": api_key}, json={
            "contents": [{"parts": [{"text": build_prompt(seeds, interests, n)}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": {"temperature": 0.3},
        })
        r.raise_for_status()
        cand = r.json()["candidates"][0]
        text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
        meta = cand.get("groundingMetadata") or {}
    except Exception as exc:  # noqa: BLE001 - network, quota, malformed response: fall back quietly
        log.warning("Gemini web picks unavailable: %s", exc)
        return empty
    finally:
        if client is None:
            http.close()
    sources = [{"title": c["web"].get("title") or "source", "url": c["web"]["uri"]}
               for c in meta.get("groundingChunks", []) if c.get("web", {}).get("uri", "").startswith("https://")]
    if not sources:
        log.warning("Gemini answer was not grounded in search results; ignoring it")
        return empty
    picks = [{"name": p["name"], "price": None, "currency": "INR", "merchant": None, "reason": p["why"] or "Found on the web",
              "kind": "web", **shopping_link(p["name"])} for p in _parse(text)[:n]]
    return {"picks": picks, "sources": sources[:5], "queries": meta.get("webSearchQueries", [])[:3]}
