const SHORT_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const LINE_PALETTE = ["#2563eb", "#10b981", "#0ea5e9", "#f59e0b", "#6366f1", "#f43f5e"];

function formatShortDate(dateStr) {
  const parts = String(dateStr || "").slice(0, 10).split("-");
  if (parts.length !== 3) return String(dateStr || "");
  const m = Number(parts[1]) - 1;
  const d = Number(parts[2]);
  if (m < 0 || m > 11 || Number.isNaN(d)) return String(dateStr);
  return `${d} ${SHORT_MONTHS[m]}`;
}

function buildMiniRingSvg(score, maxScore, color, labelText) {
  const radius = 23;
  const circ = 2 * Math.PI * radius;
  const ratio = Math.max(0, Math.min(1, Number(score) / (Number(maxScore) || 100)));
  const offset = circ - ratio * circ;
  return `
    <div class="ring-wrap">
      <svg class="ring-svg" viewBox="0 0 58 58">
        <circle class="ring-bg" cx="29" cy="29" r="${radius}"></circle>
        <circle
          class="ring-fg"
          cx="29"
          cy="29"
          r="${radius}"
          stroke="${color}"
          stroke-dasharray="${circ.toFixed(2)}"
          stroke-dashoffset="${offset.toFixed(2)}"
        ></circle>
      </svg>
      <div class="ring-text" style="color: ${color};">${labelText}</div>
    </div>
  `;
}

function renderSemiCircularGauge(containerId, score) {
  const container = document.getElementById(containerId);
  if (!container) return;

  const val = Math.max(0, Math.min(100, Number(score) || 50));
  const angle = Math.PI * (1 - val / 100);
  const cx = 130;
  const cy = 122;
  const r = 92;
  const dotX = cx + r * Math.cos(angle);
  const dotY = cy - r * Math.sin(angle);
  const scoreColor = val >= 70 ? "#10b981" : val >= 45 ? "#f59e0b" : "#f43f5e";

  container.innerHTML = `
    <svg viewBox="0 0 260 150" style="width: 100%; height: auto;">
      <defs>
        <linearGradient id="buyArcGrad" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stop-color="#f43f5e" />
          <stop offset="50%" stop-color="#f59e0b" />
          <stop offset="100%" stop-color="#10b981" />
        </linearGradient>
      </defs>
      <path d="M 38 122 A 92 92 0 0 1 222 122" fill="none" stroke="url(#buyArcGrad)" stroke-width="18" stroke-linecap="round" />
      <circle cx="${dotX.toFixed(1)}" cy="${dotY.toFixed(1)}" r="10" fill="#ffffff" stroke="${scoreColor}" stroke-width="5" />
      <text x="130" y="96" text-anchor="middle" font-size="34" font-weight="800" fill="${scoreColor}">${Math.round(val)}</text>
      <text x="130" y="118" text-anchor="middle" font-size="11" font-weight="700" fill="#64748b" letter-spacing="1.2">BUY SCORE</text>
      <text x="38" y="144" text-anchor="middle" font-size="11" font-weight="600" fill="#94a3b8">Wait</text>
      <text x="222" y="144" text-anchor="middle" font-size="11" font-weight="600" fill="#94a3b8">Buy</text>
    </svg>
  `;
}

function buildChronologicalLabels(records) {
  const sorted = [...records].sort((a, b) => {
    const da = String(a.date || "");
    const db = String(b.date || "");
    if (da !== db) return da.localeCompare(db);
    return String(a.checked_at || "").localeCompare(String(b.checked_at || ""));
  });

  const dateCounts = {};
  sorted.forEach((r) => {
    const key = `${r.product_name || ""}|${r.store || ""}|${r.date || ""}`;
    dateCounts[key] = (dateCounts[key] || 0) + 1;
  });

  const seenPerDay = {};
  const xVals = sorted.map((r) => {
    const dateStr = String(r.date || "").slice(0, 10);
    const shortLabel = formatShortDate(dateStr);
    const key = `${r.product_name || ""}|${r.store || ""}|${dateStr}`;
    if (dateCounts[key] > 1) {
      seenPerDay[key] = (seenPerDay[key] || 0) + 1;
      const timePart = r.checked_at ? String(r.checked_at).slice(11, 16) : `#${seenPerDay[key]}`;
      return `${shortLabel} ${timePart}`;
    }
    return shortLabel;
  });

  return { sorted, xVals };
}

function computePriceRange(prices, extraValues = []) {
  const nums = [...prices, ...extraValues]
    .map((v) => Number(v))
    .filter((v) => Number.isFinite(v) && v > 0);
  if (nums.length === 0) return [0, 100];

  const minP = Math.min(...nums);
  const maxP = Math.max(...nums);
  const span = maxP - minP;
  const pad = span > 0 ? span * 0.2 : maxP * 0.08;
  return [Math.max(0, Math.floor(minP - pad)), Math.ceil(maxP + pad)];
}

function isDarkTheme() {
  return document.documentElement.getAttribute("data-theme") === "dark";
}

function getLightLayout(title = "") {
  const dark = isDarkTheme();
  const textCol = dark ? "#9898b0" : "#64748b";
  const titleCol = dark ? "#f3f4f8" : "#0f172a";
  const gridCol = dark ? "rgba(255, 255, 255, 0.07)" : "#edf2f7";
  const lineCol = dark ? "#2e2e42" : "#e2ebf5";
  const legendCol = dark ? "#d4d4e3" : "#334155";

  return {
    title: title ? { text: title, font: { size: 14, color: titleCol }, x: 0.01 } : undefined,
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: { color: textCol, size: 12 },
    autosize: true,
    xaxis: {
      type: "category",
      tickangle: 0,
      nticks: 6,
      showgrid: false,
      linecolor: lineCol,
      tickfont: { size: 11, color: textCol },
    },
    yaxis: {
      tickprefix: "₹",
      tickformat: ",.0f",
      gridcolor: gridCol,
      showline: false,
      zeroline: false,
      tickfont: { size: 11, color: textCol },
    },
    legend: { orientation: "h", y: -0.22, x: 0, font: { size: 11, color: legendCol } },
    hovermode: "x unified",
    hoverlabel: { bgcolor: "#0f172a", bordercolor: "#334155", font: { color: "#ffffff", size: 12 } },
    margin: { l: 66, r: 16, t: title ? 40 : 12, b: 38 },
  };
}

function renderRiseFallChart(elementId, timeline, _title = "", targetPrice = null) {
  const container = document.getElementById(elementId);
  if (!container) return;

  if (!timeline || timeline.length === 0) {
    Plotly.purge(container);
    container.innerHTML = '<p class="muted-text">No price timeline available.</p>';
    return;
  }

  container.innerHTML = "";
  const { sorted, xVals } = buildChronologicalLabels(timeline);
  const yVals = sorted.map((p) => Number(p.price));

  const isFalling = yVals.length >= 2 && yVals[yVals.length - 1] <= yVals[0];
  const lineColor = isFalling ? "#0ea5e9" : "#f43f5e";
  const fillColor = isFalling ? "rgba(14, 165, 233, 0.12)" : "rgba(244, 63, 94, 0.12)";

  const trace = {
    x: xVals,
    y: yVals,
    type: "scatter",
    mode: "lines+markers",
    name: "Price",
    line: { color: lineColor, width: 3, shape: "spline" },
    marker: { size: 7, color: lineColor, line: { color: "#ffffff", width: 2 } },
    fill: "tozeroy",
    fillcolor: fillColor,
    hovertemplate: "%{x}<br><b>₹%{y:,.0f}</b><extra></extra>",
  };

  const extraBounds = targetPrice && Number(targetPrice) > 0 ? [Number(targetPrice)] : [];
  const layout = getLightLayout("");
  layout.showlegend = false;
  layout.yaxis.range = computePriceRange(yVals, extraBounds);

  if (targetPrice && Number(targetPrice) > 0) {
    layout.shapes = [
      {
        type: "line",
        xref: "paper",
        x0: 0,
        x1: 1,
        y0: Number(targetPrice),
        y1: Number(targetPrice),
        line: { color: "#10b981", width: 2, dash: "dash" },
      },
    ];
    layout.annotations = [
      {
        xref: "paper",
        x: 0.99,
        xanchor: "right",
        y: Number(targetPrice),
        yshift: 10,
        text: `Target ₹${Number(targetPrice).toLocaleString("en-IN")}`,
        showarrow: false,
        font: { color: "#059669", size: 11 },
      },
    ];
  }

  Plotly.newPlot(container, [trace], layout, { responsive: true, displayModeBar: false });
}

function renderMultiTrendChart(elementId, records, title, targetPrice = null) {
  const container = document.getElementById(elementId);
  if (!container) return;

  if (!records || records.length === 0) {
    Plotly.purge(container);
    container.innerHTML = '<p class="muted-text">No historical records available yet.</p>';
    return;
  }

  container.innerHTML = "";
  const { sorted, xVals } = buildChronologicalLabels(records);
  const grouped = {};
  const allPrices = [];

  sorted.forEach((row, idx) => {
    const label = `${row.product_name} (${row.store})`;
    if (!grouped[label]) grouped[label] = { x: [], y: [] };
    const val = Number(row.price);
    grouped[label].x.push(xVals[idx]);
    grouped[label].y.push(val);
    allPrices.push(val);
  });

  const traces = Object.keys(grouped).map((label, idx) => ({
    x: grouped[label].x,
    y: grouped[label].y,
    mode: "lines+markers",
    name: label.length > 28 ? label.slice(0, 26) + "…" : label,
    line: { width: 2.5, color: LINE_PALETTE[idx % LINE_PALETTE.length], shape: "spline" },
    marker: { size: 6 },
    hovertemplate: "%{x}<br><b>₹%{y:,.0f}</b><extra>%{fullData.name}</extra>",
  }));

  const layout = getLightLayout(title);
  layout.yaxis.range = computePriceRange(allPrices, targetPrice && Number(targetPrice) > 0 ? [Number(targetPrice)] : []);
  layout.margin = { l: 66, r: 16, t: 44, b: 68 };
  Plotly.newPlot(container, traces, layout, { responsive: true, displayModeBar: false });
}

function renderComparisonBarChart(elementId, summaryRows, title) {
  const container = document.getElementById(elementId);
  if (!container) return;

  if (!summaryRows || summaryRows.length === 0) {
    Plotly.purge(container);
    container.innerHTML = '<p class="muted-text">Select products above to compare.</p>';
    return;
  }

  container.innerHTML = "";
  const labels = summaryRows.map((r) => `${r.product_name.slice(0, 22)} (${r.store})`);
  const defs = [
    { key: "min_price", name: "Lowest", color: "#10b981" },
    { key: "average_price", name: "Average", color: "#0ea5e9" },
    { key: "latest_price", name: "Latest", color: "#2563eb" },
    { key: "max_price", name: "Highest", color: "#818cf8" },
  ];

  const traces = defs.map((d) => ({
    x: labels,
    y: summaryRows.map((r) => Number(r[d.key])),
    name: d.name,
    type: "bar",
    marker: { color: d.color },
    hovertemplate: "%{x}<br>%{fullData.name}: <b>₹%{y:,.0f}</b><extra></extra>",
  }));

  const layout = getLightLayout(title);
  layout.barmode = "group";
  layout.margin = { l: 66, r: 16, t: 44, b: 68 };
  Plotly.newPlot(container, traces, layout, { responsive: true, displayModeBar: false });
}

function resizeVisibleCharts() {
  setTimeout(() => {
    document.querySelectorAll(".js-plotly-plot").forEach((el) => {
      if (el.offsetParent !== null) {
        Plotly.Plots.resize(el);
      }
    });
  }, 60);
}
