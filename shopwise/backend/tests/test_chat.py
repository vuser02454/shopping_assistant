import uuid

import httpx

from app.engines import chat


def anon():
    return {"X-Session-Id": f"test-{uuid.uuid4().hex}"}


# ---------------------------------------------------------------- engine
def test_classify__routes_common_questions():
    assert chat.classify("What should I buy?") == ("recommend", None)
    assert chat.classify("How is my budget next month?") == ("budget", None)
    assert chat.classify("What do I buy regularly?") == ("recurring", None)
    assert chat.classify("what's in my cart") == ("cart", None)
    assert chat.classify("what did you record from my screen?") == ("activity", None)
    assert chat.classify("is my data private?") == ("privacy", None)
    assert chat.classify("hi") == ("help", None)


def test_classify__search_strips_trigger_words():
    assert chat.classify("Find running shoes") == ("search", "running shoes")
    assert chat.classify("do you have some milk?") == ("search", "milk")
    assert chat.classify("gaming mouse") == ("search", "gaming mouse")


def test_classify__greeting_inside_a_word_is_not_a_greeting():
    assert chat.classify("this is nice")[0] == "search"


def test_inr__indian_grouping():
    assert chat.inr(123456) == "₹1,23,456"
    assert chat.inr("2199.00") == "₹2,199"
    assert chat.inr("60.5") == "₹60.50"


def test_compose__budget_uses_computed_total_and_budget():
    r = chat.compose("budget", {"prediction": {"total_predicted": "6200.00", "budget_status": "over_budget"},
                                "monthly_budget": "6000.00"})
    assert "₹6,200" in r["text"] and "over your ₹6,000 budget" in r["text"]


def test_compose__no_prediction__says_so_instead_of_guessing():
    r = chat.compose("budget", {"prediction": None})
    assert "haven’t made a budget forecast" in r["text"]
    assert not any(ch.isdigit() for ch in r["text"])


def test_compose__one_purchase_is_never_a_pattern():
    rows = [{"classification": "one_time", "product": {"name": "Shampoo"}, "median_interval_days": None}]
    assert "never a pattern" in chat.compose("recurring", {"rows": rows})["text"]


def test_compose__search_without_results__falls_back_to_help():
    r = chat.compose("search", {"products": []}, "unicorn saddle")
    assert "couldn’t find" in r["text"] and r["suggestions"]


def _fake_gemini(text: str) -> httpx.Client:
    def handler(request):
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_rephrase__keeps_rewrite_with_the_same_numbers():
    out, source = chat.rephrase("budget?", "Your estimated shopping for next month is ₹6,200.", "key", "m",
                                client=_fake_gemini("Next month you’ll likely spend about ₹6,200 on shopping."))
    assert source == "gemini" and "₹6,200" in out


def test_rephrase__rejects_a_rewrite_that_invents_a_number():
    original = "Your estimated shopping for next month is ₹6,200."
    out, source = chat.rephrase("budget?", original, "key", "m", client=_fake_gemini("You'll spend ₹5,900, saving 300."))
    assert (out, source) == (original, "template")


def test_rephrase__no_key__template():
    assert chat.rephrase("q", "text", "", "m") == ("text", "template")


# ---------------------------------------------------------------- API
def test_chat_api__recurring_for_demo_customer__answers_from_purchases(client):
    h = {**anon(), "X-Customer-Id": "demo_asha"}
    r = client.post("/chat", headers=h, json={"message": "What do I buy regularly?"}).json()
    assert r["intent"] == "recurring" and r["source"] == "template"
    assert r["products"], r["text"]


def test_chat_api__search__returns_catalogue_products(client):
    r = client.post("/chat", headers=anon(), json={"message": "find gaming mouse"}).json()
    assert r["intent"] == "search"
    assert any("Gaming Mouse" in p["name"] for p in r["products"])


def test_chat_api__is_read_only__records_no_events(client, database):
    from sqlalchemy import func, select

    from app import db as dbmod
    from app.models import ActivityEvent

    h = anon()
    client.post("/chat", headers=h, json={"message": "find milk"})
    me = client.get("/me", headers=h).json()
    with dbmod.session() as db:
        assert db.scalar(select(func.count()).select_from(ActivityEvent).where(ActivityEvent.customer_id == me["id"])) == 0


def test_chat_api__validates_message(client):
    assert client.post("/chat", headers=anon(), json={"message": ""}).status_code == 422
    assert client.post("/chat", headers=anon(), json={"message": "x" * 501}).status_code == 422
