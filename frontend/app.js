const DEFAULT_API_BASE =
  window.location.protocol === "file:" ||
  (window.location.port && window.location.port !== "8000")
    ? "http://127.0.0.1:8000"
    : "";

let API_BASE = localStorage.getItem("smartprice_api_base") ?? DEFAULT_API_BASE;
let apiHitCount = 0;
const apiHitLogs = [];

let currentAnalyzedProduct = null;
let currentAnalyzerData = null;
let searchDebounce = null;
let dealOffset = 0;
let selectedCategory = "All";
let selectedDealType = "";

function formatINR(value) {
  return `₹${Number(value || 0).toLocaleString("en-IN", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  })}`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showBanner(message, type = "info") {
  const el = document.getElementById("global-alert");
  el.textContent = message;
  el.className = `banner banner-${type}`;
}

function clearBanner() {
  const el = document.getElementById("global-alert");
  el.className = "banner hidden";
  el.textContent = "";
}

function logApiHit(method, path, status) {
  apiHitCount += 1;
  const timeStr = new Date().toLocaleTimeString();
  apiHitLogs.unshift({ method, path, status, timeStr });
  if (apiHitLogs.length > 12) apiHitLogs.pop();

  const dot = document.getElementById("robot-hit-dot");
  if (dot) {
    dot.classList.add("ping");
    setTimeout(() => dot.classList.remove("ping"), 260);
  }
  const countEl = document.getElementById("bot-hit-count");
  if (countEl) countEl.textContent = apiHitCount;

  const logEl = document.getElementById("bot-api-log");
  if (logEl) {
    logEl.innerHTML = apiHitLogs
      .map(
        (l) => `
        <div class="api-log-item">
          <span><strong>${escapeHtml(l.method)}</strong> ${escapeHtml(l.path.split("?")[0])}</span>
          <span>${l.status} · ${l.timeStr}</span>
        </div>
      `
      )
      .join("");
  }
}

async function apiFetch(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const response = await fetch(`${API_BASE}${path}`, options);
  logApiHit(method, path, response.status);
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || data.message || "Request failed.");
    }
    return data;
  }
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response;
}

function renderTable(containerId, columns, rows) {
  const container = document.getElementById(containerId);
  if (!rows || rows.length === 0) {
    container.innerHTML = '<p class="muted-text">No records found.</p>';
    return;
  }

  const head = columns.map((c) => `<th>${escapeHtml(c.label)}</th>`).join("");
  const body = rows
    .map((row) => {
      const cells = columns
        .map((c) => {
          const val = c.format ? c.format(row[c.key], row) : escapeHtml(row[c.key] ?? "");
          return `<td>${val}</td>`;
        })
        .join("");
      return `<tr>${cells}</tr>`;
    })
    .join("");

  container.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function filterTimelineByDays(timeline, days) {
  if (!days || days <= 0 || !timeline || timeline.length === 0) return timeline;
  const maxDate = new Date(
    Math.max(...timeline.map((r) => new Date(r.date).getTime()).filter((t) => !isNaN(t)))
  );
  const cutoff = new Date(maxDate);
  cutoff.setDate(cutoff.getDate() - days);
  const filtered = timeline.filter((r) => new Date(r.date) >= cutoff);
  return filtered.length >= 2 ? filtered : timeline;
}

async function checkHealth() {
  const catBadge = document.getElementById("catalog-status-badge");
  const botDb = document.getElementById("bot-db-status");
  try {
    const data = await apiFetch("/api/health");
    catBadge.textContent = `${data.catalog_count.toLocaleString("en-IN")} products ready to search & analyze`;
    if (botDb) {
      botDb.textContent = data.db_connected
        ? `DB: Connected (${data.db_name})`
        : "DB: Preview Mode";
    }
    return Boolean(data.db_connected);
  } catch (err) {
    if (botDb) botDb.textContent = "Backend Offline";
    showBanner(`Cannot reach backend API: ${err.message}`, "error");
    return false;
  }
}

async function loadBotConfigPanel() {
  document.getElementById("bot-api-base").value = API_BASE;
  try {
    const cfg = await apiFetch("/api/bot/config");
    document.getElementById("bot-llm-mode").value = cfg.llm_mode || "auto";
    document.getElementById("bot-gemini-stat").textContent = `(${cfg.gemini.preview})`;
    document.getElementById("bot-groq-stat").textContent = `(${cfg.groq.preview})`;
    document.getElementById("bot-serp-stat").textContent = `(${cfg.serpapi.preview})`;
    document.getElementById("bot-db-status").textContent = cfg.db_connected
      ? `DB: Connected (${cfg.db_name})`
      : "DB: Disconnected";
  } catch (_) {}
}

async function handleHeroSearchOrLink(inputText) {
  const q = (inputText || "").trim();
  if (!q) return;
  clearBanner();

  if (q.startsWith("http://") || q.startsWith("https://")) {
    try {
      const res = await apiFetch("/api/scrape-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: q }),
      });
      await switchPage("add-product");
      document.getElementById("scrape-url-input").value = q;
      document.getElementById("url-prod-name").value = res.product.product_name;
      document.getElementById("url-prod-store").value = res.product.store;
      document.getElementById("url-prod-price").value = res.product.price;
      window._scrapedImage = res.product.image_url || "";
      showBanner("Link fetched! Review details and click Save to MongoDB.", "success");
    } catch (err) {
      await switchPage("add-product");
      document.getElementById("scrape-url-input").value = q;
      showBanner(`${err.message} You can enter the details manually below.`, "info");
    }
    return;
  }

  await analyzeProduct(q);
}

async function analyzeProduct(productName, store = null) {
  clearBanner();
  const quickBox = document.getElementById("quick-track-box");
  const section = document.getElementById("analyzer-result");
  try {
    const params = new URLSearchParams({ product_name: productName });
    if (store) params.set("store", store);
    const data = await apiFetch(`/api/analyze?${params.toString()}`);

    if (data.found === false) {
      section.classList.add("hidden");
      quickBox.classList.remove("hidden");
      document.getElementById("qt-title").textContent = data.product_name;
      window._quickTrackName = data.product_name;
      document.getElementById("qt-store-links").innerHTML = (data.store_search_links || [])
        .map(
          (l) =>
            `<a href="${escapeHtml(l.url)}" target="_blank" rel="noopener" class="platform-link-pill">${escapeHtml(l.platform)} ↗</a>`
        )
        .join("");
      return;
    }

    quickBox.classList.add("hidden");
    currentAnalyzedProduct = data.product;
    currentAnalyzerData = data;
    section.classList.remove("hidden");

    const imgEl = document.getElementById("an-img");
    if (data.product.image_url) {
      imgEl.src = data.product.image_url;
      imgEl.classList.remove("hidden");
    } else {
      imgEl.classList.add("hidden");
    }

    document.getElementById("an-title").textContent = data.product.product_name;
    document.getElementById("an-category").textContent = data.product.category || "General";

    const badge = document.getElementById("an-source-badge");
    badge.textContent = data.is_tracked ? "Tracked in MongoDB" : data.product.store || "Catalog";
    badge.className = data.is_tracked ? "pill pill-mint" : "pill pill-soft";

    const verdictEl = document.getElementById("an-verdict");
    const verdictText = (data.deal && data.deal.verdict) || "Analyzed";
    verdictEl.textContent = verdictText;
    verdictEl.className = verdictText.includes("Wait") ? "pill pill-rose" : "pill pill-mint";

    document.getElementById("an-current").textContent = formatINR(data.metrics.latest_price);
    document.getElementById("an-min").textContent = formatINR(data.metrics.min_price);
    document.getElementById("an-avg").textContent = formatINR(data.metrics.average_price);
    document.getElementById("an-max").textContent = formatINR(data.metrics.max_price);
    document.getElementById("an-extremes-sub").textContent =
      `All-time low: ${formatINR(data.metrics.min_price)} · All-time high: ${formatINR(data.metrics.max_price)}`;

    const extLink = document.getElementById("an-ext-link");
    const fallbackSearch = `https://www.amazon.in/s?k=${encodeURIComponent(data.product.product_name.split(" ").slice(0, 6).join(" "))}`;
    extLink.href = data.product.product_url || fallbackSearch;
    extLink.classList.remove("hidden");

    const trackBtn = document.getElementById("btn-an-track");
    trackBtn.textContent = data.is_tracked ? "Tracked ✓" : "Track Price";
    trackBtn.disabled = data.is_tracked;

    document.querySelectorAll("#an-timeframe-pills .tf-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.days === "0");
    });

    // 1. Clean Price History Graph
    renderRiseFallChart("an-rise-fall-chart", data.timeline, "", data.product.target_price);

    // 2. Semi-Circular Buy Score Gauge
    const dealScore = data.deal ? data.deal.deal_score : 50;
    renderSemiCircularGauge("buy-score-gauge", dealScore);
    document.getElementById("buy-verdict-box").innerHTML = `
      <strong>${escapeHtml(verdictText)}</strong>
      <p class="muted-text">${escapeHtml((data.deal && data.deal.advice) || "")}</p>
    `;

    // 3. Deal Score Breakup (4 Circular /25 Rings)
    const miniColor = dealScore >= 70 ? "#10b981" : dealScore >= 45 ? "#f59e0b" : "#f43f5e";
    document.getElementById("deal-score-mini-ring").innerHTML = buildMiniRingSvg(
      dealScore,
      100,
      miniColor,
      `${dealScore}/100`
    );

    const breakup = (data.deal && data.deal.breakup) || [];
    document.getElementById("deal-breakup-grid").innerHTML = breakup
      .map((item) => {
        const ringCol = item.score >= 18 ? "#10b981" : item.score >= 12 ? "#f59e0b" : "#f43f5e";
        return `
          <div class="breakup-item">
            ${buildMiniRingSvg(item.score, item.max, ringCol, `${item.score}/${item.max}`)}
            <div>
              <strong>${escapeHtml(item.label)}</strong>
              <p class="muted-text">${escapeHtml(item.detail)}</p>
            </div>
          </div>
        `;
      })
      .join("");

    // 4. Cheapest Platform Offers + Direct Store Links
    const offers = (data.platform_offers && data.platform_offers.recorded_offers) || [];
    document.getElementById("platform-offers-list").innerHTML = offers.length
      ? offers
          .map(
            (o) => `
          <div class="offer-row ${o.is_cheapest ? "cheapest" : ""}">
            <div>
              <strong>${escapeHtml(o.platform)}</strong>
              ${o.is_cheapest ? '<span class="pill pill-mint">CHEAPEST</span>' : ""}
              <span class="mini-label">${escapeHtml(o.source_type)}</span>
            </div>
            <div class="form-row-inline">
              <strong>${formatINR(o.price)}</strong>
              ${
                o.url
                  ? `<a href="${escapeHtml(o.url)}" target="_blank" rel="noopener" class="btn btn-sm btn-soft">Visit ↗</a>`
                  : ""
              }
            </div>
          </div>
        `
          )
          .join("")
      : '<p class="muted-text">No store comparison prices recorded yet.</p>';

    const storeLinks = (data.platform_offers && data.platform_offers.store_search_links) || [];
    document.getElementById("platform-search-links").innerHTML = storeLinks
      .map(
        (l) =>
          `<a href="${escapeHtml(l.url)}" target="_blank" rel="noopener" class="platform-link-pill">${escapeHtml(l.platform)} ↗</a>`
      )
      .join("");

    // 5. Customer Reviews (Amazon, Flipkart & Stores)
    const rev = data.review || {};
    document.getElementById("review-rating-badge").textContent = rev.rating
      ? `★ ${rev.rating} (${rev.reviews_count || "Verified"})`
      : "★ N/A";
    document.getElementById("review-mode-note").textContent =
      rev.mode && rev.mode.startsWith("llm")
        ? "AI-synthesized buyer sentiment & original store review links"
        : "Original marketplace ratings, price analysis & direct store review links";
    document.getElementById("review-summary-text").textContent = rev.summary || "";

    const extBox = document.getElementById("extracted-reviews-list");
    const extracted = rev.extracted_reviews || [];
    if (extracted.length > 0) {
      extBox.classList.remove("hidden");
      extBox.innerHTML = extracted
        .map(
          (r) => `
          <div class="review-feed-item">
            <div class="deal-card-top">
              <strong>${escapeHtml(r.author)}</strong>
              ${r.rating ? `<span class="pill pill-sky">★ ${escapeHtml(r.rating)}</span>` : ""}
            </div>
            <p class="mt-8">${escapeHtml(r.text)}</p>
          </div>
        `
        )
        .join("");
    } else {
      extBox.classList.add("hidden");
      extBox.innerHTML = "";
    }

    document.getElementById("review-pros").innerHTML = (rev.pros || [])
      .map((p) => `<li>${escapeHtml(p)}</li>`)
      .join("");
    document.getElementById("review-cons").innerHTML = (rev.cons || [])
      .map((c) => `<li>${escapeHtml(c)}</li>`)
      .join("");

    document.getElementById("store-review-links").innerHTML = (rev.store_review_links || [])
      .map(
        (l) =>
          `<a href="${escapeHtml(l.url)}" target="_blank" rel="noopener" class="platform-link-pill">${escapeHtml(l.platform)} ↗</a>`
      )
      .join("");

    renderBottomFeedbackList(data.user_reviews || []);

    // 6. Specifications
    document.getElementById("specs-table").innerHTML = (data.specifications || [])
      .map(
        (s) => `
        <div class="spec-row">
          <span>${escapeHtml(s.label)}</span>
          <strong>${escapeHtml(s.value)}</strong>
        </div>
      `
      )
      .join("");

    resizeVisibleCharts();
  } catch (err) {
    showBanner(err.message, "error");
  }
}

function renderBottomFeedbackList(uRevs) {
  document.getElementById("user-reviews-count").textContent = uRevs.length;
  document.getElementById("user-reviews-list").innerHTML = uRevs.length
    ? uRevs
        .map(
          (r) => `
        <div class="review-feed-item">
          <div class="deal-card-top">
            <strong>${escapeHtml(r.reviewer_name)}</strong>
            <span class="pill pill-sky">★ ${r.rating}</span>
          </div>
          <p class="mt-8">${escapeHtml(r.comment)}</p>
        </div>
      `
        )
        .join("")
    : '<p class="muted-text">No feedback posted yet. Be the first to share your thoughts!</p>';
}

async function loadBottomFeedback() {
  try {
    const productKey = currentAnalyzedProduct ? currentAnalyzedProduct.product_name : "PricePulse Feedback";
    const data = await apiFetch(`/api/reviews?product_name=${encodeURIComponent(productKey)}`);
    renderBottomFeedbackList(data.reviews || []);
  } catch (_) {}
}

async function loadDashboardKpis() {
  try {
    const data = await apiFetch("/api/dashboard");
    document.getElementById("kpi-total").textContent = data.kpis.total_tracked;
    document.getElementById("kpi-below").textContent = data.kpis.below_target;
    document.getElementById("kpi-decreasing").textContent = data.kpis.decreasing;
    document.getElementById("kpi-increasing").textContent = data.kpis.increasing;
  } catch (_) {}
}

async function loadDealsExplorer(reset = true) {
  if (reset) dealOffset = 0;
  const params = new URLSearchParams({
    limit: "12",
    offset: String(dealOffset),
  });
  if (selectedCategory && selectedCategory !== "All") params.set("category", selectedCategory);
  if (selectedDealType) params.set("deal_type", selectedDealType);

  try {
    const data = await apiFetch(`/api/deals?${params.toString()}`);
    document.getElementById("deals-count-label").textContent = `${data.total.toLocaleString("en-IN")} deals matched`;

    if (reset && document.getElementById("deal-categories-list").children.length === 0) {
      const cats = ["All", ...(data.categories || [])];
      document.getElementById("deal-categories-list").innerHTML = cats
        .map(
          (c, i) => `
          <label class="filter-opt">
            <input type="radio" name="dealCat" value="${escapeHtml(c)}" ${i === 0 ? "checked" : ""} />
            ${escapeHtml(c)}
          </label>
        `
        )
        .join("");
      document.querySelectorAll('input[name="dealCat"]').forEach((r) => {
        r.addEventListener("change", () => {
          selectedCategory = r.value;
          loadDealsExplorer(true);
        });
      });
    }

    const grid = document.getElementById("deals-cards-grid");
    const cardsHtml = (data.deals || [])
      .map((item) => {
        const ringColor = item.deal_score >= 75 ? "#10b981" : item.deal_score >= 55 ? "#f59e0b" : "#f43f5e";
        return `
          <div class="deal-card" data-name="${escapeHtml(item.product_name)}" data-store="${escapeHtml(item.store)}">
            <div>
              <div class="deal-card-top">
                <span class="pill pill-soft">${escapeHtml(item.category)}</span>
                ${item.discount_pct > 0 ? `<span class="discount-badge">${item.discount_pct}% off</span>` : ""}
              </div>
              <div class="deal-img-box mt-16">
                ${
                  item.image_url
                    ? `<img src="${escapeHtml(item.image_url)}" alt="Product" loading="lazy" />`
                    : '<span class="muted-text">No Image</span>'
                }
              </div>
              <div class="deal-title mt-16">${escapeHtml(item.product_name)}</div>
            </div>
            <div class="deal-card-bottom">
              <div>
                <span class="deal-price">${formatINR(item.current_price)}</span>
                ${item.actual_price > item.current_price ? `<span class="deal-mrp">${formatINR(item.actual_price)}</span>` : ""}
              </div>
              ${buildMiniRingSvg(item.deal_score, 100, ringColor, `${item.deal_score}%`)}
            </div>
          </div>
        `;
      })
      .join("");

    if (reset) {
      grid.innerHTML = cardsHtml || '<p class="muted-text">No deals match your filters.</p>';
    } else {
      grid.insertAdjacentHTML("beforeend", cardsHtml);
    }

    grid.querySelectorAll(".deal-card").forEach((card) => {
      card.onclick = async () => {
        const name = card.dataset.name;
        const store = card.dataset.store;
        document.getElementById("hero-search-input").value = name;
        await analyzeProduct(name, store);
        document.getElementById("analyzer-result").scrollIntoView({ behavior: "smooth" });
      };
    });

    const moreBtn = document.getElementById("btn-load-more-deals");
    moreBtn.classList.toggle("hidden", dealOffset + 12 >= data.total);
  } catch (err) {
    showBanner(err.message, "error");
  }
}

async function loadTrackedProducts() {
  const grid = document.getElementById("tracked-cards-grid");
  try {
    const data = await apiFetch("/api/products");
    const products = data.products || [];
    if (products.length === 0) {
      grid.innerHTML = '<div class="bubble-card"><p class="muted-text">No tracked products yet.</p></div>';
      return;
    }

    grid.innerHTML = products
      .map((p, idx) => {
        const dir = p.price_direction || "stable";
        const dirClass = dir === "falling" ? "pill-mint" : dir === "rising" ? "pill-rose" : "pill-sky";
        return `
          <div class="bubble-card">
            <div class="deal-card-top">
              <span class="pill ${dirClass}">${dir.toUpperCase()}</span>
              ${
                p.product_url
                  ? `<a href="${escapeHtml(p.product_url)}" target="_blank" rel="noopener" class="platform-link-pill">Link ↗</a>`
                  : ""
              }
            </div>
            <h4 class="mt-16">${escapeHtml(p.product_name)}</h4>
            <p class="muted-text">${escapeHtml(p.store)} · ${escapeHtml(p.category || "General")}</p>
            <div class="price-summary-strip">
              <div><span class="mini-label">Current</span><strong>${p.current_price ? formatINR(p.current_price) : "—"}</strong></div>
              <div><span class="mini-label">Previous</span><strong>${p.previous_price ? formatINR(p.previous_price) : "—"}</strong></div>
              <div><span class="mini-label">Target</span><strong>${p.target_price ? formatINR(p.target_price) : "—"}</strong></div>
            </div>
            <div class="form-row-inline mt-16">
              ${p.product_url ? `<button class="btn btn-sm btn-primary" onclick="checkPriceUrl(${idx})">Scrape</button>` : ""}
              <button class="btn btn-sm btn-soft" onclick="openModal('manual', ${idx})">Update Price</button>
              <button class="btn btn-sm btn-soft" onclick="openModal('target', ${idx})">Target</button>
              <button class="btn btn-sm btn-soft" onclick="jumpToAnalytics(${idx})">Graph</button>
              <button class="btn btn-sm btn-danger" onclick="removeTracked(${idx})">Remove</button>
            </div>
          </div>
        `;
      })
      .join("");
    window._trackedCache = products;
  } catch (err) {
    grid.innerHTML = `<div class="bubble-card"><p class="muted-text">${escapeHtml(err.message)}</p></div>`;
  }
}

window.checkPriceUrl = async function (idx) {
  const p = (window._trackedCache || [])[idx];
  if (!p) return;
  clearBanner();
  try {
    const res = await apiFetch("/api/products/check-price", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product_name: p.product_name, store: p.store }),
    });
    showBanner(res.message, "success");
    await loadTrackedProducts();
  } catch (err) {
    showBanner(`${err.message} Use "Update Price" for manual entry.`, "error");
  }
};

window.openModal = function (mode, idx) {
  const p = (window._trackedCache || [])[idx];
  if (!p) return;
  document.getElementById("modal-mode").value = mode;
  document.getElementById("modal-name").value = p.product_name;
  document.getElementById("modal-store").value = p.store;
  document.getElementById("modal-title").textContent =
    mode === "manual" ? `Update Price: ${p.product_name}` : `Set Target Price: ${p.product_name}`;
  document.getElementById("modal-label").textContent =
    mode === "manual" ? "New Recorded Price (INR)" : "Target Price (INR)";
  document.getElementById("modal-input").value =
    mode === "manual" ? p.current_price || "" : p.target_price || "";
  document.getElementById("action-modal").classList.remove("hidden");
};

window.jumpToAnalytics = async function (idx) {
  const p = (window._trackedCache || [])[idx];
  if (!p) return;
  await switchPage("dashboard");
  document.getElementById("hero-search-input").value = p.product_name;
  await analyzeProduct(p.product_name, p.store);
  document.getElementById("analyzer-result").scrollIntoView({ behavior: "smooth" });
};

window.removeTracked = async function (idx) {
  const p = (window._trackedCache || [])[idx];
  if (!p) return;
  clearBanner();
  try {
    const params = new URLSearchParams({
      product_name: p.product_name,
      store: p.store,
      delete_history: "false",
    });
    const res = await apiFetch(`/api/products?${params.toString()}`, { method: "DELETE" });
    showBanner(res.message, "success");
    await loadTrackedProducts();
  } catch (err) {
    showBanner(err.message, "error");
  }
};

async function loadPriceHistoryPage(initFilters = false) {
  try {
    const prod = document.getElementById("hist-product").value || "All";
    const store = document.getElementById("hist-store").value || "All";
    const start = document.getElementById("hist-start").value;
    const end = document.getElementById("hist-end").value;

    const params = new URLSearchParams();
    if (prod !== "All") params.set("product_name", prod);
    if (store !== "All") params.set("store", store);
    if (start) params.set("start_date", start);
    if (end) params.set("end_date", end);

    const data = await apiFetch(`/api/prices?${params.toString()}`);

    if (initFilters) {
      document.getElementById("hist-product").innerHTML =
        '<option value="All">All</option>' +
        data.filters.products.map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join("");
      document.getElementById("hist-store").innerHTML =
        '<option value="All">All</option>' +
        data.filters.stores.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join("");
      if (data.filters.date_bounds.min && !document.getElementById("hist-start").value) {
        document.getElementById("hist-start").value = data.filters.date_bounds.min;
        document.getElementById("hist-end").value = data.filters.date_bounds.max;
      }
    }

    document.getElementById("h-max").textContent = formatINR(data.metrics.max_price);
    document.getElementById("h-min").textContent = formatINR(data.metrics.min_price);
    document.getElementById("h-avg").textContent = formatINR(data.metrics.average_price);
    document.getElementById("h-latest").textContent = formatINR(data.metrics.latest_price);

    renderMultiTrendChart("hist-chart", data.records, "Price History Over Time", data.target_price);
    renderTable(
      "hist-table",
      [
        { key: "date", label: "Date" },
        { key: "product_name", label: "Product" },
        { key: "store", label: "Store" },
        { key: "price", label: "Price (₹)", format: (v) => formatINR(v) },
        { key: "source", label: "Source" },
      ],
      [...data.records].reverse()
    );
    resizeVisibleCharts();
  } catch (err) {
    showBanner(err.message, "error");
  }
}

async function loadAnalyticsPage() {
  try {
    const data = await apiFetch("/api/dashboard");
    const summary = data.summary || [];
    const chips = document.getElementById("comp-chips");
    if (summary.length === 0) {
      chips.innerHTML = '<p class="muted-text">Track products or import CSV data to compare.</p>';
      return;
    }

    chips.innerHTML = summary
      .map((s, idx) => {
        const label = `${s.product_name} (${s.store})`;
        return `
          <label class="chip-item">
            <input type="checkbox" class="comp-check" value="${escapeHtml(label)}" ${idx < 3 ? "checked" : ""} />
            <span>${escapeHtml(label.length > 38 ? label.slice(0, 36) + "…" : label)}</span>
          </label>
        `;
      })
      .join("");

    await runComparison();
  } catch (err) {
    showBanner(err.message, "error");
  }
}

async function runComparison() {
  const selected = Array.from(document.querySelectorAll(".comp-check:checked")).map((el) => el.value);
  if (selected.length === 0) return;

  try {
    const data = await apiFetch("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ selected_labels: selected }),
    });
    renderComparisonBarChart("comp-bar-chart", data.summary, "Lowest, Average, Latest & Highest Comparison");
    renderTable(
      "comp-table",
      [
        { key: "product_name", label: "Product" },
        { key: "store", label: "Store" },
        { key: "min_price", label: "Lowest (₹)", format: (v) => formatINR(v) },
        { key: "average_price", label: "Average (₹)", format: (v) => formatINR(v) },
        { key: "max_price", label: "Highest (₹)", format: (v) => formatINR(v) },
        { key: "latest_price", label: "Latest (₹)", format: (v) => formatINR(v) },
        { key: "overall_change_pct", label: "Change (%)", format: (v) => `${Number(v) >= 0 ? "+" : ""}${Number(v).toFixed(2)}%` },
      ],
      data.summary
    );
    resizeVisibleCharts();
  } catch (err) {
    showBanner(err.message, "error");
  }
}

async function loadNotificationsPage() {
  try {
    const [settingsData, notifData] = await Promise.all([
      apiFetch("/api/notifications/settings"),
      apiFetch("/api/notifications"),
    ]);

    document.getElementById("notif-email").value = settingsData.settings.email || "";
    document.getElementById("notif-enabled").checked = Boolean(settingsData.settings.alerts_enabled);

    const smtp = settingsData.smtp;
    document.getElementById("smtp-status-box").textContent = smtp.configured
      ? `SMTP Ready: ${smtp.user} via ${smtp.host}:${smtp.port}`
      : "SMTP not configured in .env (in-app MongoDB alerts remain active).";

    renderTable(
      "active-targets-table",
      [
        { key: "product_name", label: "Product" },
        { key: "latest_price", label: "Current", format: (v) => formatINR(v) },
        { key: "target_price", label: "Target", format: (v) => formatINR(v) },
        { key: "savings", label: "Savings", format: (v) => formatINR(v) },
        {
          key: "status",
          label: "Status",
          format: (v, r) => `<span class="pill ${r.alert_triggered ? "pill-mint" : "pill-soft"}">${escapeHtml(v)}</span>`,
        },
      ],
      notifData.alerts
    );

    renderTable(
      "notif-log-table",
      [
        { key: "created_at", label: "Timestamp", format: (v) => escapeHtml(String(v).slice(0, 19).replace("T", " ")) },
        { key: "product_name", label: "Product" },
        { key: "triggered_price", label: "Price", format: (v) => formatINR(v) },
        { key: "target_price", label: "Target", format: (v) => formatINR(v) },
        { key: "recipient_email", label: "Email" },
        { key: "status_message", label: "Status" },
      ],
      notifData.notifications
    );
  } catch (err) {
    showBanner(err.message, "error");
  }
}

async function switchPage(pageName) {
  clearBanner();
  document.querySelectorAll(".nav-pill").forEach((b) => {
    b.classList.toggle("active", b.dataset.page === pageName);
  });
  document.querySelectorAll(".page").forEach((p) => {
    p.classList.toggle("active", p.id === `page-${pageName}`);
  });

  if (pageName === "dashboard") await loadDashboardKpis();
  if (pageName === "tracked-products") await loadTrackedProducts();
  if (pageName === "price-history") await loadPriceHistoryPage(true);
  if (pageName === "price-analytics") await loadAnalyticsPage();
  if (pageName === "notifications") await loadNotificationsPage();
  resizeVisibleCharts();
}

function applyTheme(theme) {
  const isDark = theme === "dark";
  document.documentElement.setAttribute("data-theme", isDark ? "dark" : "light");
  localStorage.setItem("pricepulse_theme", isDark ? "dark" : "light");
  const btn = document.getElementById("theme-toggle-btn");
  if (btn) btn.textContent = isDark ? "☀️ Light" : "🌙 Dark";

  if (currentAnalyzerData) {
    renderRiseFallChart(
      "an-rise-fall-chart",
      currentAnalyzerData.timeline,
      "",
      currentAnalyzerData.product.target_price
    );
  }
}

function setupEvents() {
  document.getElementById("brand-home").addEventListener("click", () => switchPage("dashboard"));

  document.getElementById("theme-toggle-btn").addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
    applyTheme(current === "dark" ? "light" : "dark");
  });

  document.querySelectorAll(".nav-pill").forEach((btn) => {
    btn.addEventListener("click", () => switchPage(btn.dataset.page));
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(btn.dataset.tab).classList.add("active");
    });
  });

  document.querySelectorAll("#an-timeframe-pills .tf-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#an-timeframe-pills .tf-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      if (!currentAnalyzerData) return;
      const sliced = filterTimelineByDays(currentAnalyzerData.timeline, Number(btn.dataset.days || 0));
      renderRiseFallChart("an-rise-fall-chart", sliced, "", currentAnalyzerData.product.target_price);
    });
  });

  document.querySelectorAll(".shortcut-card").forEach((card) => {
    card.addEventListener("click", () => {
      selectedDealType = card.dataset.dealfilter;
      const radio = document.querySelector(`input[name="dealType"][value="${selectedDealType}"]`);
      if (radio) radio.checked = true;
      loadDealsExplorer(true);
      document.querySelector(".deals-section").scrollIntoView({ behavior: "smooth" });
    });
  });

  document.querySelectorAll('input[name="dealType"]').forEach((r) => {
    r.addEventListener("change", () => {
      selectedDealType = r.value;
      loadDealsExplorer(true);
    });
  });

  document.getElementById("btn-load-more-deals").addEventListener("click", () => {
    dealOffset += 12;
    loadDealsExplorer(false);
  });

  document.getElementById("form-quick-track").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearBanner();
    const name = window._quickTrackName || document.getElementById("hero-search-input").value.trim();
    const store = document.getElementById("qt-store").value.trim() || "Online Store";
    const price = Number(document.getElementById("qt-price").value);
    const mrpRaw = document.getElementById("qt-mrp").value;
    const targetRaw = document.getElementById("qt-target").value;
    const url = document.getElementById("qt-url").value.trim();

    try {
      const res = await apiFetch("/api/products", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          product_name: name,
          store,
          category: "Tracked Item",
          product_url: url,
          current_price: price,
          previous_price: mrpRaw ? Number(mrpRaw) : null,
          target_price: targetRaw ? Number(targetRaw) : null,
          seed_catalog_history: false,
        }),
      });
      showBanner(res.message, "success");
      e.target.reset();
      await loadDashboardKpis();
      await analyzeProduct(name, store);
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  document.getElementById("form-submit-review").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearBanner();
    const targetName = currentAnalyzedProduct
      ? currentAnalyzedProduct.product_name
      : "PricePulse Feedback";
    try {
      const res = await apiFetch("/api/reviews", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          product_name: targetName,
          reviewer_name: document.getElementById("rev-author").value || "Anonymous User",
          rating: Number(document.getElementById("rev-rating").value),
          comment: document.getElementById("rev-comment").value,
        }),
      });
      showBanner(res.message, "success");
      document.getElementById("rev-comment").value = "";
      await loadBottomFeedback();
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  // Hero Search + Autocomplete
  const heroInput = document.getElementById("hero-search-input");
  const sugBox = document.getElementById("hero-suggestions");

  heroInput.addEventListener("input", () => {
    clearTimeout(searchDebounce);
    const q = heroInput.value.trim();
    if (q.length < 2 || q.startsWith("http")) {
      sugBox.classList.add("hidden");
      return;
    }
    searchDebounce = setTimeout(async () => {
      try {
        const data = await apiFetch(`/api/catalog/search?q=${encodeURIComponent(q)}&limit=8`);
        const items = data.results || [];
        if (items.length === 0) {
          sugBox.classList.add("hidden");
          return;
        }
        sugBox.innerHTML = items
          .map(
            (item, idx) => `
            <div class="suggestion-item" data-idx="${idx}">
              <span>${escapeHtml(item.product_name)}</span>
              <span class="suggestion-price">${formatINR(item.current_price)}</span>
            </div>
          `
          )
          .join("");
        sugBox.classList.remove("hidden");
        sugBox.querySelectorAll(".suggestion-item").forEach((el) => {
          el.addEventListener("click", () => {
            const chosen = items[Number(el.dataset.idx)];
            heroInput.value = chosen.product_name;
            sugBox.classList.add("hidden");
            analyzeProduct(chosen.product_name, chosen.store);
          });
        });
      } catch (_) {
        sugBox.classList.add("hidden");
      }
    }, 200);
  });

  document.getElementById("btn-hero-analyze").addEventListener("click", () => {
    sugBox.classList.add("hidden");
    handleHeroSearchOrLink(heroInput.value);
  });

  heroInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      sugBox.classList.add("hidden");
      handleHeroSearchOrLink(heroInput.value);
    }
  });

  document.getElementById("btn-an-track").addEventListener("click", async () => {
    if (!currentAnalyzedProduct) return;
    clearBanner();
    const targetRaw = document.getElementById("an-target-input").value;
    try {
      const res = await apiFetch("/api/products", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          product_name: currentAnalyzedProduct.product_name,
          store: currentAnalyzedProduct.store,
          category: currentAnalyzedProduct.category || "General",
          product_url: currentAnalyzedProduct.product_url || "",
          image_url: currentAnalyzedProduct.image_url || "",
          current_price: currentAnalyzedProduct.current_price,
          previous_price: currentAnalyzedProduct.actual_price,
          target_price: targetRaw ? Number(targetRaw) : null,
          seed_catalog_history: true,
        }),
      });
      showBanner(res.message, "success");
      await analyzeProduct(currentAnalyzedProduct.product_name, currentAnalyzedProduct.store);
      await loadDashboardKpis();
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  // Add Product Forms
  document.getElementById("btn-scrape-preview").addEventListener("click", async () => {
    clearBanner();
    const url = document.getElementById("scrape-url-input").value.trim();
    if (!url) return;
    try {
      const res = await apiFetch("/api/scrape-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      document.getElementById("url-prod-name").value = res.product.product_name;
      document.getElementById("url-prod-store").value = res.product.store;
      document.getElementById("url-prod-price").value = res.product.price;
      window._scrapedImage = res.product.image_url || "";
      showBanner("Product details extracted! Review and click Save to MongoDB.", "success");
    } catch (err) {
      showBanner(`${err.message} Enter details manually below.`, "error");
    }
  });

  document.getElementById("form-url-save").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearBanner();
    const targetRaw = document.getElementById("url-prod-target").value;
    try {
      const res = await apiFetch("/api/products", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          product_name: document.getElementById("url-prod-name").value,
          store: document.getElementById("url-prod-store").value,
          product_url: document.getElementById("scrape-url-input").value,
          image_url: window._scrapedImage || "",
          current_price: Number(document.getElementById("url-prod-price").value),
          target_price: targetRaw ? Number(targetRaw) : null,
          seed_catalog_history: false,
        }),
      });
      showBanner(res.message, "success");
      e.target.reset();
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  document.getElementById("form-manual-product").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearBanner();
    const prevRaw = document.getElementById("man-prev").value;
    const targetRaw = document.getElementById("man-target").value;
    try {
      const res = await apiFetch("/api/products", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          product_name: document.getElementById("man-name").value,
          store: document.getElementById("man-store").value,
          category: document.getElementById("man-category").value || "General",
          product_url: document.getElementById("man-url").value || "",
          current_price: Number(document.getElementById("man-current").value),
          previous_price: prevRaw ? Number(prevRaw) : null,
          target_price: targetRaw ? Number(targetRaw) : null,
          seed_catalog_history: false,
        }),
      });
      showBanner(res.message, "success");
      e.target.reset();
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  document.getElementById("btn-csv-preview").addEventListener("click", async () => {
    clearBanner();
    const fileInput = document.getElementById("csv-file-input");
    if (!fileInput.files || fileInput.files.length === 0) return;
    const fd = new FormData();
    fd.append("file", fileInput.files[0]);
    try {
      const data = await apiFetch("/api/csv/preview", { method: "POST", body: fd });
      document.getElementById("cs-total").textContent = data.summary.total_rows;
      document.getElementById("cs-valid").textContent = data.summary.valid_rows;
      document.getElementById("cs-miss").textContent = data.summary.missing_values_dropped;
      document.getElementById("cs-price").textContent = data.summary.invalid_prices_dropped;
      document.getElementById("cs-date").textContent = data.summary.invalid_dates_dropped;
      document.getElementById("cs-dup").textContent = data.summary.duplicates_removed;
      document.getElementById("csv-stats-row").classList.remove("hidden");
      renderTable(
        "csv-preview-table",
        [
          { key: "product_name", label: "Product" },
          { key: "store", label: "Store" },
          { key: "price", label: "Price (₹)", format: (v) => formatINR(v) },
          { key: "date", label: "Date" },
        ],
        data.preview
      );
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  document.getElementById("btn-csv-import").addEventListener("click", async () => {
    clearBanner();
    const fileInput = document.getElementById("csv-file-input");
    if (!fileInput.files || fileInput.files.length === 0) return;
    const fd = new FormData();
    fd.append("file", fileInput.files[0]);
    fd.append("register_products", "true");
    try {
      const data = await apiFetch("/api/csv/import", { method: "POST", body: fd });
      showBanner(`Imported ${data.inserted} records (${data.skipped} duplicates skipped).`, "success");
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  document.getElementById("btn-csv-sample").addEventListener("click", async () => {
    clearBanner();
    try {
      const data = await apiFetch("/api/csv/import-sample", { method: "POST" });
      showBanner(`Sample dataset imported: ${data.inserted} added, ${data.skipped} skipped.`, "success");
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  document.getElementById("form-kaggle-import").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearBanner();
    const slug = document.getElementById("kaggle-slug-input").value.trim();
    const box = document.getElementById("kaggle-result-box");
    try {
      showBanner(`Downloading Kaggle dataset '${slug}'...`, "info");
      const data = await apiFetch("/api/kaggle/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dataset_slug: slug }),
      });
      showBanner(data.message, "success");
      box.classList.remove("hidden");
      box.innerHTML = `
        <p><strong>Files Loaded:</strong> ${(data.details.files || []).map((f) => `${escapeHtml(f.filename)} (${f.rows.toLocaleString("en-IN")} rows)`).join(", ")}</p>
        <p class="muted-text mt-8"><strong>Columns:</strong> ${escapeHtml((data.details.columns || []).join(", "))}</p>
      `;
      await checkHealth();
      await loadDealsExplorer(true);
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  document.getElementById("btn-hist-apply").addEventListener("click", () => loadPriceHistoryPage(false));
  document.getElementById("btn-hist-export").addEventListener("click", () => {
    const params = new URLSearchParams();
    const p = document.getElementById("hist-product").value;
    const s = document.getElementById("hist-store").value;
    const st = document.getElementById("hist-start").value;
    const en = document.getElementById("hist-end").value;
    if (p && p !== "All") params.set("product_name", p);
    if (s && s !== "All") params.set("store", s);
    if (st) params.set("start_date", st);
    if (en) params.set("end_date", en);
    window.location.href = `${API_BASE}/api/export-csv?${params.toString()}`;
  });

  document.getElementById("btn-run-compare").addEventListener("click", runComparison);

  document.getElementById("form-notif-settings").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearBanner();
    try {
      const res = await apiFetch("/api/notifications/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: document.getElementById("notif-email").value,
          alerts_enabled: document.getElementById("notif-enabled").checked,
        }),
      });
      showBanner(res.message, "success");
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  document.getElementById("btn-test-email").addEventListener("click", async () => {
    clearBanner();
    try {
      const res = await apiFetch("/api/notifications/test-email", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: document.getElementById("notif-email").value }),
      });
      showBanner(res.message, "success");
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  document.getElementById("btn-modal-cancel").addEventListener("click", () => {
    document.getElementById("action-modal").classList.add("hidden");
  });

  // Robotic Face API Switcher Drawer
  document.getElementById("robot-api-btn").addEventListener("click", async () => {
    const panel = document.getElementById("robot-api-panel");
    panel.classList.toggle("hidden");
    if (!panel.classList.contains("hidden")) {
      await loadBotConfigPanel();
    }
  });

  document.getElementById("btn-close-robot").addEventListener("click", () => {
    document.getElementById("robot-api-panel").classList.add("hidden");
  });

  document.getElementById("btn-apply-api-base").addEventListener("click", async () => {
    const nextUrl = document.getElementById("bot-api-base").value.trim().replace(/\/+$/, "");
    API_BASE = nextUrl;
    localStorage.setItem("smartprice_api_base", API_BASE);
    showBanner(`Switched API endpoint to ${API_BASE || "default origin"}`, "success");
    await checkHealth();
  });

  document.getElementById("form-bot-config").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const payload = {
        llm_mode: document.getElementById("bot-llm-mode").value,
        gemini_api_key: document.getElementById("bot-gemini-key").value || null,
        groq_api_key: document.getElementById("bot-groq-key").value || null,
        serpapi_key: document.getElementById("bot-serp-key").value || null,
      };
      const res = await apiFetch("/api/bot/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      document.getElementById("bot-gemini-key").value = "";
      document.getElementById("bot-groq-key").value = "";
      document.getElementById("bot-serp-key").value = "";
      showBanner(res.message, "success");
      await loadBotConfigPanel();
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  document.getElementById("modal-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearBanner();
    const mode = document.getElementById("modal-mode").value;
    const name = document.getElementById("modal-name").value;
    const store = document.getElementById("modal-store").value;
    const val = Number(document.getElementById("modal-input").value);
    try {
      if (mode === "manual") {
        const res = await apiFetch("/api/products/check-price", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ product_name: name, store, manual_price: val }),
        });
        showBanner(res.message, "success");
      } else {
        const res = await apiFetch("/api/products/target-price", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ product_name: name, store, target_price: val }),
        });
        showBanner(res.message, "success");
      }
      document.getElementById("action-modal").classList.add("hidden");
      await loadTrackedProducts();
    } catch (err) {
      showBanner(err.message, "error");
    }
  });
}

window.addEventListener("DOMContentLoaded", async () => {
  applyTheme(localStorage.getItem("pricepulse_theme") || "light");
  setupEvents();
  const dbOk = await checkHealth();
  if (dbOk) await loadDashboardKpis();
  await loadDealsExplorer(true);
  await analyzeProduct("Redmi 10 Power (Power Black, 8GB RAM, 128GB Storage)");
});
