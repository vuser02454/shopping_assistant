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


# ---------------------------------------------------------------- real-world links for "What should I buy?"
from app.engines.shopping_links import safe_product_url, shopping_link  # noqa: E402


def test_links__exact_product_page_only_when_safe():
    assert shopping_link("Aurora Headphones", site="www.amazon.in", product_url="https://www.amazon.in/dp/B0ABC")["link_kind"] == "product_page"
    assert safe_product_url("http://www.amazon.in/dp/B0ABC", "amazon.in") is None          # not https
    assert safe_product_url("https://evil.example/dp/B0ABC", "amazon.in") is None           # another site
    assert safe_product_url("https://www.amazon.in/dp/B0 ABC", "amazon.in") is None         # OCR garbage


def test_links__merchant_search_then_google_shopping():
    a = shopping_link("Aurora Wireless Headphones", site="www.amazon.in")
    assert a == {"url": "https://www.amazon.in/s?k=Aurora+Wireless+Headphones", "label": "Search on amazon.in", "link_kind": "merchant_search"}
    g = shopping_link("Toned Milk 1 L", site="shop.example.com")
    assert g["link_kind"] == "google_shopping" and g["url"] == "https://www.google.com/search?tbm=shop&q=Toned+Milk+1+L"


def test_chat_recommend__screen_cart_item_comes_first_with_real_link(client):
    h = anon()
    client.post("/screen-detections", headers=h, json={"name": "Aurora Wireless Headphones", "price": "4999", "site": "www.amazon.in",
                                                      "action": "added_to_cart", "confirmation": "auto"})
    r = client.post("/chat", headers=h, json={"message": "What should I buy?"}).json()
    first = r["links"][0]
    assert first["name"] == "Aurora Wireless Headphones" and first["kind"] == "in_cart"
    assert first["reason"] == "Still in your cart at Amazon"
    assert first["url"] == "https://www.amazon.in/s?k=Aurora+Wireless+Headphones"
    assert "carts and purchases" in r["text"]


def test_chat_recommend__restock_for_customer_with_purchase_history(client):
    h = {**anon(), "X-Customer-Id": "demo_asha"}
    r = client.post("/chat", headers=h, json={"message": "What should I buy?"}).json()
    kinds = {l["kind"] for l in r["links"]}
    assert kinds & {"restock", "in_cart"}, r["links"]
    assert all(l["url"].startswith("https://") for l in r["links"])


def test_chat_recommend__new_visitor_gets_popular_picks_with_links(client):
    r = client.post("/chat", headers=anon(), json={"message": "What should I buy?"}).json()
    assert r["links"] and all(l["kind"] == "popular" and l["url"].startswith("https://www.google.com/search?tbm=shop&q=") for l in r["links"])
    assert all(l["product"]["id"] for l in r["links"])          # ShopWise product attached for "Add"
    assert "popular picks" in r["text"]


# ---------------------------------------------------------------- Gemini + Google Search web picks (simulated responses)
from app.engines import web_picks  # noqa: E402


def _grounded(text, chunks=({"web": {"uri": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/x", "title": "bigbasket.com"}},)):
    def handler(request):
        body = request.read().decode()
        assert '"google_search"' in body  # the search tool is requested
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]},
                                                         "groundingMetadata": {"groundingChunks": list(chunks), "webSearchQueries": ["q"]}}]})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_web_picks__grounded_answer_becomes_linked_picks_without_prices():
    text = 'Here you go: [{"name": "Philips Milk Frother", "why": "Lattes at home for ₹1,299"}, {"name": "Kellogg\'s Muesli", "why": "Breakfast"}]'
    r = web_picks.find(["Toned Milk"], [], "key", "m", client=_grounded(text))
    assert [p["name"] for p in r["picks"]] == ["Philips Milk Frother", "Kellogg's Muesli"]
    assert all(p["price"] is None and p["kind"] == "web" for p in r["picks"])
    assert "1,299" not in r["picks"][0]["reason"]                       # a price in the reason is stripped
    assert r["picks"][0]["url"] == "https://www.google.com/search?tbm=shop&q=Philips+Milk+Frother"
    assert r["sources"] == [{"title": "bigbasket.com", "url": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/x"}]


def test_web_picks__ungrounded_answer_is_ignored():
    r = web_picks.find(["Toned Milk"], [], "key", "m", client=_grounded('[{"name": "Made Up Gadget Pro", "why": "x"}]', chunks=()))
    assert r["picks"] == []


def test_web_picks__names_with_prices_or_links_are_dropped():
    text = '[{"name": "Gadget ₹499 deal", "why": "x"}, {"name": "https://shop.example/x item", "why": "y"}, {"name": "Real Product Name", "why": "z"}]'
    assert [p["name"] for p in web_picks.find([], [], "key", "m", client=_grounded(text))["picks"]] == ["Real Product Name"]


def test_web_picks__no_key_or_failure__empty():
    assert web_picks.find([], [], "", "m")["picks"] == []
    failing = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert web_picks.find([], [], "key", "m", client=failing)["picks"] == []


def test_web_picks__prompt_uses_history_or_interests():
    assert "Toned Milk" in web_picks.build_prompt(["Toned Milk"], [])
    assert "popular best-sellers right now in India in these categories: Fitness" in web_picks.build_prompt([], ["Fitness"])


def test_chat_api__without_gemini_key__no_web_search_pending(client):
    r = client.post("/chat", headers=anon(), json={"message": "What should I buy?"}).json()
    assert r["web_pending"] is False
    assert client.get("/chat/web-picks", headers=anon()).json()["links"] == []
