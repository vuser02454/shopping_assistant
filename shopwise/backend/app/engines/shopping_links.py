"""Links to buy a product in the real world. Pure, unit-tested.

Never invents a product page:
1. the exact product URL the screen assistant read, if it is a well-formed https link on the same site;
2. otherwise a search for the product on the merchant the customer used (known search URL formats only);
3. otherwise a Google Shopping search for the product name.
"""

from __future__ import annotations

from urllib.parse import quote_plus, urlparse

# Search URL formats for merchants whose search pages are stable and public.
MERCHANT_SEARCH = {
    "amazon.in": "https://www.amazon.in/s?k={q}",
    "amazon.com": "https://www.amazon.com/s?k={q}",
    "flipkart.com": "https://www.flipkart.com/search?q={q}",
}
GOOGLE_SHOPPING = "https://www.google.com/search?tbm=shop&q={q}"


def _host(site: str | None) -> str | None:
    if not site:
        return None
    host = site.lower().strip()
    if "://" in host:
        host = urlparse(host).netloc
    host = host.split("/")[0].removeprefix("www.")
    return host or None


def safe_product_url(url: str | None, site: str | None) -> str | None:
    """The OCR'd product URL, only if it is a plausible https link on the same site."""
    if not url or " " in url or len(url) > 500:
        return None
    p = urlparse(url)
    host = _host(p.netloc)
    if p.scheme != "https" or not host or "." not in host:
        return None
    site_host = _host(site)
    if site_host and not (host == site_host or host.endswith("." + site_host) or site_host.endswith("." + host)):
        return None
    return url


def shopping_link(name: str, *, site: str | None = None, product_url: str | None = None) -> dict:
    """{"url", "label", "link_kind"}: link_kind is product_page | merchant_search | google_shopping."""
    exact = safe_product_url(product_url, site)
    if exact:
        return {"url": exact, "label": f"Open on {_host(exact)}", "link_kind": "product_page"}
    host = _host(site)
    q = quote_plus(" ".join(name.split())[:120])
    if host in MERCHANT_SEARCH:
        return {"url": MERCHANT_SEARCH[host].format(q=q), "label": f"Search on {host}", "link_kind": "merchant_search"}
    return {"url": GOOGLE_SHOPPING.format(q=q), "label": "Find it online", "link_kind": "google_shopping"}
