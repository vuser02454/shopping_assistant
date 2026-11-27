"""Natural-language insights grounded in computed facts.

The backend computes every fact (numbers included) deterministically. Each
fact has a template sentence. When a Gemini key is configured, Gemini may
rephrase the facts, but:

* it only sees the facts, never raw tables;
* every sentence it returns must cite a fact id;
* every number in a returned sentence must appear in the cited fact.

Sentences that fail validation are replaced by the fact's template, so no
invented number, price or quantity can reach the customer.
"""

from __future__ import annotations

import json
import logging
import re

import httpx

log = logging.getLogger("shopwise.insights")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUMBER.findall(text)}


def _allowed_numbers(fact: dict) -> set[str]:
    allowed = _numbers(fact["text"])
    for value in fact.get("numbers", {}).values():
        allowed |= _numbers(str(value))
    # Accept integer forms of decimals (e.g. 480.00 -> 480).
    allowed |= {a.split(".")[0] for a in allowed if a.endswith((".0", ".00"))}
    return allowed


def validate(sentence: str, fact: dict) -> bool:
    return _numbers(sentence) <= _allowed_numbers(fact)


def template_insights(facts: list[dict]) -> list[dict]:
    return [{"fact_id": f["id"], "kind": f["kind"], "text": f["text"], "source": "template"} for f in facts]


def gemini_insights(facts: list[dict], api_key: str, model: str, *, client: httpx.Client | None = None) -> list[dict]:
    if not facts:
        return []
    prompt = (
        "You are a friendly shopping assistant. Rewrite each fact below as one short, warm sentence "
        "addressed to the customer (second person). Rules: use ONLY information in the fact; do not add, "
        "round, or change any number, price, quantity, date or percentage; do not invent products. "
        "Return JSON: a list of objects {\"fact_id\": <id>, \"text\": <sentence>} in the same order.\n\nFacts:\n"
        + json.dumps([{"id": f["id"], "fact": f["text"]} for f in facts], ensure_ascii=False)
    )
    http = client or httpx.Client(timeout=20)
    try:
        response = http.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": api_key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
            },
        )
        response.raise_for_status()
        text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        proposed = {str(p["fact_id"]): p["text"] for p in json.loads(text) if "fact_id" in p and "text" in p}
    finally:
        if client is None:
            http.close()

    out = []
    for fact in facts:
        sentence = proposed.get(str(fact["id"]))
        if sentence and validate(sentence, fact):
            out.append({"fact_id": fact["id"], "kind": fact["kind"], "text": sentence.strip(), "source": "gemini"})
        else:
            if sentence:
                log.warning("Rejected Gemini sentence for fact %s (unsupported numbers)", fact["id"])
            out.append({"fact_id": fact["id"], "kind": fact["kind"], "text": fact["text"], "source": "template"})
    return out


def generate(facts: list[dict], api_key: str, model: str) -> tuple[list[dict], str]:
    """Returns (insights, source) where source is 'gemini', 'template' or 'mixed'."""
    if not api_key:
        return template_insights(facts), "template"
    try:
        insights = gemini_insights(facts, api_key, model)
    except Exception as exc:  # network, quota, malformed JSON
        log.warning("Gemini unavailable, using templates: %s", exc)
        return template_insights(facts), "template"
    sources = {i["source"] for i in insights}
    return insights, (sources.pop() if len(sources) == 1 else "mixed")
