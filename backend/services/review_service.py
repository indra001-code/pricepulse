import json
import os
from urllib.parse import quote_plus

from bs4 import BeautifulSoup
import requests


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-IN,en;q=0.9",
}


def build_store_review_links(product_name, product_url=""):
    """Build direct links to read original customer reviews on Amazon, Flipkart, and other sites."""
    short_query = quote_plus(" ".join(str(product_name or "").split()[:6]))
    amazon_url = (
        f"{product_url}#customerReviews"
        if product_url and "amazon" in product_url.lower()
        else f"https://www.amazon.in/s?k={short_query}"
    )
    flipkart_url = (
        product_url
        if product_url and "flipkart" in product_url.lower()
        else f"https://www.flipkart.com/search?q={short_query}"
    )

    return [
        {"platform": "Amazon.in Reviews", "url": amazon_url},
        {"platform": "Flipkart Reviews", "url": flipkart_url},
        {"platform": "Croma Reviews", "url": f"https://www.croma.com/searchB?q={short_query}%3Arelevance"},
        {"platform": "MouthShut Reviews", "url": f"https://www.mouthshut.com/search/results.aspx?q={short_query}"},
        {"platform": "YouTube Video Reviews", "url": f"https://www.youtube.com/results?search_query={short_query}+review"},
    ]


def fetch_public_page_reviews(product_url):
    """Extract real JSON-LD reviews from an open public product page if permitted."""
    url = (product_url or "").strip()
    if not url.startswith(("http://", "https://")):
        return []
    lowered = url.lower()
    if any(k in lowered for k in ("/s?", "/search?", "results/", "keyword=", "amazon.", "flipkart.", "cars.com")):
        return []

    try:
        resp = requests.get(url, headers=HEADERS, timeout=1.5)
        if resp.status_code in (403, 429, 503):
            return []
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception:
        return []

    extracted = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except Exception:
            continue

        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            reviews = item.get("review")
            if isinstance(reviews, dict):
                reviews = [reviews]
            if isinstance(reviews, list):
                for r in reviews[:4]:
                    if not isinstance(r, dict):
                        continue
                    body = str(r.get("reviewBody") or r.get("description") or "").strip()
                    if not body:
                        continue
                    author = r.get("author")
                    author_name = author.get("name") if isinstance(author, dict) else str(author or "Verified Buyer")
                    rating_obj = r.get("reviewRating")
                    r_val = rating_obj.get("ratingValue") if isinstance(rating_obj, dict) else None
                    extracted.append(
                        {
                            "author": author_name,
                            "rating": r_val,
                            "source": "Public Product Page",
                            "text": body[:240],
                        }
                    )
    return extracted


def _fallback_review(product, metrics):
    """Build an honest, data-grounded public review summary from ratings and price stats."""
    rating = product.get("rating")
    reviews_count = product.get("no_of_ratings")
    latest = float(metrics.get("latest_price") or product.get("current_price") or 0)
    avg_p = float(metrics.get("average_price") or latest)
    max_p = float(metrics.get("max_price") or latest)
    discount_pct = round(((max_p - latest) / max_p) * 100, 1) if max_p > latest else 0.0

    pros = []
    cons = []

    if rating and float(rating) >= 4.2:
        pros.append(f"Strong public rating ({rating}/5) across {reviews_count or 'verified'} buyer reviews.")
    elif rating and float(rating) >= 3.7:
        pros.append(f"Solid overall buyer feedback ({rating}/5 rating).")
    elif rating:
        cons.append(f"Mixed buyer rating ({rating}/5) — inspect original store reviews before ordering.")
    else:
        cons.append("Public rating count is not listed in the local dataset for this item.")

    if discount_pct >= 20:
        pros.append(f"Significant {discount_pct}% price reduction compared to peak/MRP (₹{max_p:,.0f}).")
    elif latest <= avg_p:
        pros.append(f"Currently priced at or below the historical average (₹{avg_p:,.0f}).")
    else:
        cons.append(f"Currently priced above historical average (₹{avg_p:,.0f}); waiting for a sale may save money.")

    if reviews_count:
        pros.append(f"Backed by {reviews_count} public marketplace ratings/reviews.")
    else:
        cons.append("Check original Amazon/Flipkart review links below for latest buyer photos and feedback.")

    summary = (
        f"Based on marketplace rating ({rating or 'N/A'}/5"
        + (f", {reviews_count}" if reviews_count else "")
        + f") and price history (₹{latest:,.0f} vs avg ₹{avg_p:,.0f}), "
        + (
            "this looks like a reliable value buy."
            if latest <= avg_p and (not rating or float(rating) >= 4.0)
            else "compare original store reviews below and wait for a target price drop if not urgent."
        )
    )

    return {
        "mode": "data_summary",
        "rating": rating,
        "reviews_count": reviews_count,
        "summary": summary,
        "pros": pros,
        "cons": cons,
    }


def generate_honest_review(product, metrics):
    """Generate customer review summary, original page snippets if open, and store review links."""
    fallback = _fallback_review(product, metrics)
    llm_mode = os.getenv("LLM_MODE", "auto").strip().lower()
    result = dict(fallback)

    if llm_mode != "data_summary":
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        groq_key = os.getenv("GROQ_API_KEY", "").strip()

        prompt = (
            "You are an honest consumer product analyst. Based strictly on the following facts, "
            "write a concise, unbiased public review summary in JSON with keys "
            '{"summary": string, "pros": [2 short strings], "cons": [2 short strings]}. '
            "Do not invent fake specs or pretend to browse live reviews.\n"
            f"Product: {product.get('product_name')}\n"
            f"Category: {product.get('category')}\n"
            f"Public Rating: {product.get('rating')} ({product.get('no_of_ratings')} reviews)\n"
            f"Current Price: ₹{metrics.get('latest_price')} | Average: ₹{metrics.get('average_price')} | Peak: ₹{metrics.get('max_price')}"
        )

        if gemini_key and llm_mode in ("auto", "gemini"):
            try:
                from google import genai

                client = genai.Client(api_key=gemini_key)
                resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
                text = (resp.text or "").strip().strip("`").replace("json\n", "", 1)
                parsed = json.loads(text)
                result.update(
                    {
                        "mode": "llm_gemini",
                        "summary": parsed.get("summary", fallback["summary"]),
                        "pros": parsed.get("pros", fallback["pros"]),
                        "cons": parsed.get("cons", fallback["cons"]),
                    }
                )
            except Exception:
                pass

        if result["mode"] == "data_summary" and groq_key and llm_mode in ("auto", "groq"):
            try:
                from groq import Groq

                client = Groq(api_key=groq_key)
                resp = client.chat.completions.create(
                    model="llama-3.1-8b-instant",
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.3,
                )
                text = (resp.choices[0].message.content or "").strip().strip("`").replace("json\n", "", 1)
                parsed = json.loads(text)
                result.update(
                    {
                        "mode": "llm_groq",
                        "summary": parsed.get("summary", fallback["summary"]),
                        "pros": parsed.get("pros", fallback["pros"]),
                        "cons": parsed.get("cons", fallback["cons"]),
                    }
                )
            except Exception:
                pass

    result["store_review_links"] = build_store_review_links(
        product.get("product_name", ""), product.get("product_url", "")
    )
    result["extracted_reviews"] = fetch_public_page_reviews(product.get("product_url", ""))
    return result
