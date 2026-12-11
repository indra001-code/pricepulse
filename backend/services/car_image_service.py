import time
from fastapi.responses import RedirectResponse, Response
import requests


_wiki_cache = {}
_wiki_offline_until = 0.0

COLOR_MAP = {
    "black": ("#27272f", "#111116"),
    "ebony": ("#27272f", "#111116"),
    "obsidian": ("#27272f", "#111116"),
    "white": ("#f8fafc", "#cbd5e1"),
    "pearl": ("#f8fafc", "#cbd5e1"),
    "ivory": ("#f8fafc", "#cbd5e1"),
    "silver": ("#cbd5e1", "#64748b"),
    "gray": ("#94a3b8", "#475569"),
    "grey": ("#94a3b8", "#475569"),
    "steel": ("#94a3b8", "#475569"),
    "graphite": ("#64748b", "#334155"),
    "red": ("#ef4444", "#991b1b"),
    "crimson": ("#ef4444", "#991b1b"),
    "ruby": ("#e11d48", "#881337"),
    "blue": ("#3b82f6", "#1d4ed8"),
    "navy": ("#2563eb", "#1e3a8a"),
    "green": ("#22c55e", "#15803d"),
    "orange": ("#f97316", "#c2410c"),
    "gold": ("#eab308", "#a16207"),
    "yellow": ("#facc15", "#ca8a04"),
    "brown": ("#a16207", "#713f12"),
    "bronze": ("#b45309", "#78350f"),
}


def _resolve_paint(color_name):
    """Map an exterior color string to a realistic metallic top/bottom gradient pair."""
    low = (color_name or "").lower()
    for key, pair in COLOR_MAP.items():
        if key in low:
            return pair
    return ("#38bdf8", "#0284c7")


def _detect_body_style(model_name):
    """Infer basic vehicle silhouette from model keywords."""
    m = (model_name or "").lower()
    if any(k in m for k in ("f-150", "f-250", "1500", "2500", "silverado", "tacoma", "tundra", "ranger", "titan", "colorado")):
        return "truck"
    if any(k in m for k in ("sienna", "odyssey", "pacifica", "caravan", "quest")):
        return "van"
    if any(k in m for k in ("rx", "gx", "lx", "cr-v", "rav4", "x3", "x5", "x7", "q5", "q7", "explorer", "escape", "wrangler", "cherokee", "tahoe", "suburban", "yukon", "highlander", "pilot", "forester", "outback", "tucson", "sportage", "telluride", "sorento", "mdx", "rdx", "xt5", "escalade", "rogue", "murano", "gle", "glc", "gls", "suv")):
        return "suv"
    return "sedan"


def _fetch_wikipedia_car_photo(make, model):
    """Look up a real public car photo URL via Wikipedia's REST summary API."""
    global _wiki_offline_until
    now = time.time()
    if now < _wiki_offline_until:
        return None

    base_model = " ".join((model or "").split()[:2])
    key = f"{make}_{base_model}".lower().strip()
    if key in _wiki_cache:
        return _wiki_cache[key]

    title = f"{make}_{base_model}".strip().replace(" ", "_")
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{title}"
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": "PricePulseTracker/1.0 (College Project)"},
            timeout=1.5,
        )
        if resp.status_code == 200:
            data = resp.json()
            thumb = (data.get("thumbnail") or {}).get("source")
            if thumb:
                _wiki_cache[key] = thumb
                return thumb
        _wiki_cache[key] = None
        return None
    except requests.exceptions.RequestException:
        _wiki_offline_until = time.time() + 120
        return None


def _build_car_svg(make, model, year, color):
    """Render a clean, glossy metallic SVG vehicle graphic colored to the car's exterior color."""
    c_top, c_bot = _resolve_paint(color)
    body_style = _detect_body_style(model)

    if body_style == "truck":
        body_path = "M36 108 L42 82 L88 80 L114 54 L182 54 L196 80 L264 82 L272 108 Z"
        window_path = "M118 59 L174 59 L186 78 L104 78 Z"
    elif body_style == "suv":
        body_path = "M34 108 L40 80 L84 74 L112 52 L222 52 L252 76 L270 108 Z"
        window_path = "M116 58 L216 58 L238 75 L98 75 Z"
    elif body_style == "van":
        body_path = "M32 108 L42 74 L86 52 L224 52 L258 76 L270 108 Z"
        window_path = "M96 58 L218 58 L242 75 L76 75 Z"
    else:
        body_path = "M32 108 L40 84 L92 78 L126 54 L204 54 L244 78 L272 90 L272 108 Z"
        window_path = "M128 60 L198 60 L226 77 L106 77 Z"

    safe_make = (make or "Car").replace("&", "&amp;").replace("<", "")[:18]
    safe_year = (year or "").replace("<", "")[:6]
    safe_model = (model or "").replace("&", "&amp;").replace("<", "")[:22]

    return f"""<svg viewBox="0 0 304 160" width="304" height="160" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#f1f5f9" />
      <stop offset="100%" stop-color="#e2e8f0" />
    </linearGradient>
    <linearGradient id="paint" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{c_top}" />
      <stop offset="100%" stop-color="{c_bot}" />
    </linearGradient>
  </defs>
  <rect width="304" height="160" rx="16" fill="url(#bg)" />
  <ellipse cx="152" cy="122" rx="115" ry="10" fill="rgba(15,23,42,0.14)" />
  <path d="{body_path}" fill="url(#paint)" stroke="rgba(15,23,42,0.22)" stroke-width="1.5" />
  <path d="{window_path}" fill="#1e293b" opacity="0.86" />
  <circle cx="84" cy="110" r="20" fill="#0f172a" />
  <circle cx="84" cy="110" r="11" fill="#cbd5e1" />
  <circle cx="84" cy="110" r="4" fill="#475569" />
  <circle cx="222" cy="110" r="20" fill="#0f172a" />
  <circle cx="222" cy="110" r="11" fill="#cbd5e1" />
  <circle cx="222" cy="110" r="4" fill="#475569" />
  <text x="16" y="26" font-family="Segoe UI, sans-serif" font-size="13" font-weight="700" fill="#0f172a">{safe_year} {safe_make}</text>
  <text x="16" y="42" font-family="Segoe UI, sans-serif" font-size="11" font-weight="600" fill="#475569">{safe_model}</text>
</svg>"""


def get_car_image_response(make="", model="", year="", color=""):
    """Return a real Wikipedia car photo redirect if available, else a metallic color-matched SVG."""
    photo_url = _fetch_wikipedia_car_photo(make, model)
    if photo_url:
        return RedirectResponse(url=photo_url, status_code=302)

    svg = _build_car_svg(make, model, year, color)
    return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=3600"})
