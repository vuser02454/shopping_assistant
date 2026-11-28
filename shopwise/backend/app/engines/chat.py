"""ShopWise chat: answers questions from the customer's own ShopWise data.

Pure functions, no database or network access:
- `classify(message)` picks an intent with keyword rules (and a product query for searches).
- `compose(intent, data, query)` turns data the backend already computed into a reply.
- `rephrase(...)` optionally lets Gemini make the reply more conversational. Like the insights
  engine, a rewrite is used only if every number in it also appears in the computed reply;
  otherwise the template reply is kept. The chat never invents prices, dates or quantities.
"""

from __future__ import annotations

import json
import logging
import re
from decimal import Decimal

import httpx

from app.engines.insights import NUMBER
from app.engines.shopping_links import shopping_link

log = logging.getLogger("shopwise.chat")

INTENTS = ("help", "recommend", "interests", "recurring", "budget", "cart", "activity", "privacy", "search")

SUGGESTIONS = [
    "What should I buy?",
    "What am I into right now?",
    "What do I buy regularly?",
    "How's my budget next month?",
    "What's in my cart?",
    "Find running shoes",
]

# Order matters: the first rule that matches wins.
_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("privacy", ("privacy", "my data", "screenshot", "tracking", "track me", "personalis", "personaliz", "delete my")),
    ("activity", ("recorded", "record", "screen", "detection", "other site", "other websites", "shopping activity", "saved from")),
    ("budget", ("budget", "spend", "spending", "next month", "forecast", "afford", "how much will")),
    ("recurring", ("regular", "often", "repeat", "again and again", "restock", "run out", "recurring", "usually buy", "habit")),
    ("cart", ("cart", "basket", "bag")),
    ("interests", ("interest", "into right now", "what am i into", "what do i like", "my profile", "my taste", "what i like")),
    ("recommend", ("recommend", "suggest", "what should i buy", "for me", "picked", "ideas", "what to buy", "gift")),
    ("help", ("help", "what can you", "who are you", "how does this work", " hello ", " hi ", " hey ")),
]
_SEARCH_TRIGGERS = re.compile(
    r"^\s*(?:please\s+)?(?:find|search(?:\s+for)?|show(?:\s+me)?|look(?:ing)?\s+for|i\s+(?:want|need)|do\s+you\s+have|any|get\s+me)\s+",
    re.I,
)
_FILLER = re.compile(r"\b(?:some|a|an|the|please|for me|cheap|good|best)\b", re.I)


def classify(message: str) -> tuple[str, str | None]:
    text = f" {message.lower().strip()} "
    if _SEARCH_TRIGGERS.match(message):
        query = _FILLER.sub(" ", _SEARCH_TRIGGERS.sub("", message, count=1))
        query = re.sub(r"[?!.]+$", "", re.sub(r"\s+", " ", query)).strip()
        if query:
            return "search", query
    for intent, words in _RULES:
        if any(w in text for w in words):
            return intent, None
    if text.strip() in {"hi", "hey", "hello"}:
        return "help", None
    # Anything else: try it as a product search (the caller falls back to help when nothing matches).
    query = re.sub(r"[?!.]+$", "", message.strip())
    return "search", query or None


def inr(value) -> str:
    """₹ with Indian digit grouping (₹1,23,456), like the website's formatter."""
    amount = Decimal(str(value))
    whole, _, frac = f"{abs(amount):.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    digits = ",".join(groups + [tail]) if groups else tail
    return f"{'-' if amount < 0 else ''}₹{digits}" + (f".{frac}" if frac != "00" else "")


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def compose(intent: str, data: dict, query: str | None = None) -> dict:
    """Returns {"text", "products", "links", "actions", "suggestions"}. `data` holds what the backend computed."""
    reply = {"text": "", "products": [], "links": [], "actions": [], "suggestions": []}

    if intent == "recommend":
        # 1) Real products from the customer's own history (carts, restocks, views, purchases), with real links.
        # 2) Otherwise popular picks. Either way, ShopWise products keep their Add-to-cart cards.
        history = data.get("history", [])[:4]
        items = data.get("items", [])
        if history:
            reply["text"] = "Based on your carts and purchases, here’s what to get next:"
            reply["links"] = history
        elif items:
            strategy = data.get("strategy")
            reply["text"] = {
                "personalized": "Picked for you from what you’ve been looking at, with links to buy them online:",
                "opted_out": "Personalisation is off, so these are general best-sellers. Each has a link to buy it online:",
            }.get(strategy, "I don’t have your shopping history yet, so here are popular picks with links to buy them online:")
            reply["links"] = [
                {"name": i["product"]["name"], "price": i["product"]["price"], "currency": "INR", "merchant": None,
                 "reason": i.get("reason"), "kind": "popular", "product": i["product"], **shopping_link(i["product"]["name"])}
                for i in items[:4]
            ]
        else:
            reply["text"] = "I don’t have recommendations yet. Browse a few products and ask me again."
        if items:
            reply["products"] = [{**i["product"], "reason": i.get("reason")} for i in items[:4]] if history else []
        reply["actions"] = [{"label": "Open the shop", "href": "/shop"}]

    elif intent == "interests":
        if data.get("personalization_enabled") is False:
            reply["text"] = "Personalisation is off, so I’m not building an interest profile for you."
        else:
            groups = [g for g in data.get("groups", []) if g.get("share", 0) > 0][:4]
            if not groups:
                reply["text"] = "I haven’t seen enough activity yet. Browse or search a few products and I’ll work out what you’re into."
            else:
                parts = [f"{g['group']} ({round(g['share'] * 100)}%)" for g in groups]
                reply["text"] = f"Right now you’re mostly into {_join(parts)}."
                if data.get("emerging"):
                    reply["text"] += f" {_join(data['emerging'])} is rising."
        reply["actions"] = [{"label": "See my shopping story", "href": "/me"}]

    elif intent == "recurring":
        rows = [r for r in data.get("rows", []) if r["classification"] in ("confirmed", "likely")]
        if not rows:
            reply["text"] = ("I haven’t found anything you buy on a regular rhythm yet. It takes at least three purchases "
                             "of the same product. One purchase is never a pattern.")
        else:
            lines = []
            for r in rows[:4]:
                days = r.get("median_interval_days")
                every = f"about every {round(days)} days" if days else "regularly"
                lines.append(f"{r['product']['name']} ({every})")
            reply["text"] = f"You buy {_join(lines)}."
            reply["products"] = [r["product"] for r in rows[:4]]
        reply["actions"] = [{"label": "Open AI budget prediction", "href": "/me"}]

    elif intent == "budget":
        pred = data.get("prediction")
        if not pred or pred.get("total_predicted") is None:
            reply["text"] = ("I haven’t made a budget forecast for you yet. Open My ShopWise → New experience and "
                             "run the prediction; it uses only your confirmed purchases.")
        else:
            total = inr(pred["total_predicted"])
            reply["text"] = f"Your estimated shopping for next month is {total}."
            status = pred.get("budget_status")
            budget = data.get("monthly_budget")
            if budget and status == "over_budget":
                reply["text"] += f" That’s over your {inr(budget)} budget."
            elif budget and status == "approaching_limit":
                reply["text"] += f" That’s close to your {inr(budget)} budget."
            elif budget and status == "within_budget":
                reply["text"] += f" That fits within your {inr(budget)} budget."
            elif not budget:
                reply["text"] += " You haven’t set a monthly budget yet."
        reply["actions"] = [{"label": "Open my budget", "href": "/me"}]

    elif intent == "cart":
        items = data.get("items", [])
        if not items:
            reply["text"] = "Your cart is empty."
        else:
            n = sum(i["quantity"] for i in items)
            reply["text"] = f"You have {n} item{'s' if n != 1 else ''} in your cart, {inr(data['total'])} in total."
            reply["products"] = [i["product"] for i in items[:4]]
        reply["actions"] = [{"label": "Open the shop", "href": "/shop"}]

    elif intent == "activity":
        rows = data.get("rows", [])
        if not rows:
            reply["text"] = ("Nothing recorded from other sites yet. Press Start recording in My ShopWise → Shopping activity "
                             "while you shop; I only save what you confirm.")
        else:
            counts = {a: sum(1 for r in rows if r["action"] == a) for a in ("viewed", "added_to_cart", "bought")}
            labels = {"viewed": "interested", "added_to_cart": "added to cart", "bought": "bought"}
            parts = [f"{counts[a]} {labels[a]}" for a in counts if counts[a]]
            latest = rows[0]
            reply["text"] = (f"From your screen recordings I’ve saved {_join(parts)}. "
                             f"The latest is {latest['detected_name']}" + (f" on {latest['site']}." if latest.get("site") else "."))
        reply["actions"] = [{"label": "Open Shopping activity", "href": "/me#activity"}]

    elif intent == "privacy":
        reply["text"] = ("Screen text is read on your device, and screenshots are never uploaded unless you turn on Help improve detection. "
                         "I only save products you confirm, "
                         "every save can be undone, and you can switch personalisation off or clear your activity in My ShopWise.")
        reply["actions"] = [{"label": "Privacy controls", "href": "/me"}]

    elif intent == "search":
        products = data.get("products", [])
        if products:
            reply["text"] = f"Here’s what I found for “{query}”:"
            reply["products"] = products[:4]
            reply["actions"] = [{"label": "Browse the catalogue", "href": "/shop#catalogue"}]
        else:
            intent = "help"
            reply["text"] = (f"I couldn’t find “{query}” in the ShopWise catalogue. " if query else "") + \
                "I can recommend products, explain your interests, show what you buy regularly, check your budget or your cart."

    if intent == "help" and not reply["text"]:
        reply["text"] = ("Hi! I’m the ShopWise assistant. Ask me what to buy, what you’re into, what you buy regularly, "
                         "how next month’s budget looks, or to find a product.")
    if intent == "help":
        reply["suggestions"] = SUGGESTIONS
    return reply


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUMBER.findall(text)}


def rephrase(question: str, text: str, api_key: str, model: str, *, client: httpx.Client | None = None) -> tuple[str, str]:
    """Returns (text, source). source is 'gemini' only when the rewrite keeps exactly the computed numbers."""
    if not api_key or not text:
        return text, "template"
    prompt = (
        "You are ShopWise, a friendly shopping assistant. The customer asked a question and the system computed the "
        "answer below. Rewrite the answer in a warm, natural tone, at most three sentences. Rules: use ONLY the "
        "information in the answer; do not add, round or change any number, price, quantity, date or percentage; "
        "do not invent products. Reply with plain text only.\n\n"
        f"Question: {json.dumps(question, ensure_ascii=False)}\nAnswer: {json.dumps(text, ensure_ascii=False)}"
    )
    http = client or httpx.Client(timeout=15)
    try:
        response = http.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": api_key},
            json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.4}},
        )
        response.raise_for_status()
        out = response.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception as exc:  # noqa: BLE001 - any failure falls back to the computed reply
        log.warning("Gemini unavailable for chat, using template: %s", exc)
        return text, "template"
    finally:
        if client is None:
            http.close()
    if out and _numbers(out) <= _numbers(text):
        return out, "gemini"
    log.warning("Rejected Gemini chat reply (numbers not in the computed answer)")
    return text, "template"
