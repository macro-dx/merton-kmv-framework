/**
 * Merton & KMV Structural Default Framework — Frontend Controller
 *
 * Hybrid architecture:
 * 1. Loads pre-computed nightly snapshots (<150ms) from /snapshots/{TICKER}.json
 * 2. Calls live FastAPI endpoints (/api/v1/merton/stress & /brief) when available
 * 3. Falls back gracefully to client-side structural recalculation if hosted statically
 */

const state = {
  summary: null,
  currentTicker: "CAT",
  currentData: null,
  modelMode: "kmv_iterative",
  apiAvailable: false,
};

const els = {
  heading: document.getElementById("company-heading"),
  meta: document.getElementById("company-meta"),
  sectorSelect: document.getElementById("sector-select"),
  tickerSelect: document.getElementById("ticker-select"),
  modeRadios: document.querySelectorAll('input[name="model-mode"]'),
  kpiDd: document.getElementById("kpi-dd"),
  kpiDdDelta: document.getElementById("kpi-dd-delta"),
  kpiRating: document.getElementById("kpi-rating"),
  kpiEdfFat: document.getElementById("kpi-edf-fat"),
  kpiEdfGauss: document.getElementById("kpi-edf-gauss"),
  kpiVa: document.getElementById("kpi-va"),
  kpiSa: document.getElementById("kpi-sa"),
  kpiBarrier: document.getElementById("kpi-barrier"),
  kpiSpread: document.getElementById("kpi-spread"),
  kpiLeverage: document.getElementById("kpi-leverage"),
  kpiGreeks: document.getElementById("kpi-greeks"),
  historyChart: document.getElementById("history-chart"),
  stressContainer: document.getElementById("stress-matrix-container"),
  btnBrief: document.getElementById("btn-generate-brief"),
  briefOutput: document.getElementById("brief-output"),
  sliderLtd: document.getElementById("slider-ltd"),
  sliderHorizon: document.getElementById("slider-horizon"),
  sliderTail: document.getElementById("slider-tail"),
  valLtd: document.getElementById("val-ltd"),
  valHorizon: document.getElementById("val-horizon"),
  valTail: document.getElementById("val-tail"),
  chkLeases: document.getElementById("chk-leases"),
  chkNetDebt: document.getElementById("chk-net-debt"),
  btnApply: document.getElementById("btn-apply-overrides"),
  btnReset: document.getElementById("btn-reset-overrides"),
  overrideStatus: document.getElementById("override-status"),
  specRf: document.getElementById("spec-rf"),
  specDrift: document.getElementById("spec-drift"),
  specConv: document.getElementById("spec-conv"),
  auditBsList: document.getElementById("audit-bs-list"),
  auditMetaList: document.getElementById("audit-meta-list"),
  universeTbody: document.getElementById("universe-tbody"),
  footerTimestamp: document.getElementById("footer-timestamp"),
};

// --- Initialization ---

async function init() {
  setupTabs();
  setupSliders();
  setupEvents();

  // Check if FastAPI backend is reachable
  try {
    const h = await fetch("/health");
    state.apiAvailable = h.ok;
  } catch {
    state.apiAvailable = false;
  }

  // Load curated universe summary snapshot
  const resp = await fetch("./snapshots/universe_summary.json");
  if (!resp.ok) {
    els.heading.textContent = "Unable to load curated universe snapshots";
    return;
  }
  state.summary = await resp.json();
  els.footerTimestamp.textContent = `Snapshot updated: ${new Date(
    state.summary.generated_at
  ).toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" })}`;

  populateTickerSelect("ALL");
  renderUniverseTable();
  await loadTickerSnapshot(state.currentTicker);
}

// --- Accessible Tabs (selection follows focus + beforematch sync) ---

function setupTabs() {
  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  const panels = Array.from(document.querySelectorAll('[role="tabpanel"]'));

  function activateTab(selectedTab, moveFocus = false) {
    tabs.forEach((t, i) => {
      const isSelected = t === selectedTab;
      t.setAttribute("aria-selected", String(isSelected));
      t.tabIndex = isSelected ? 0 : -1;
      const panel = panels[i];
      if (isSelected) {
        panel.removeAttribute("hidden");
        panel.tabIndex = 0;
      } else {
        panel.setAttribute("hidden", "until-found");
        panel.removeAttribute("tabindex");
      }
    });
    if (moveFocus) selectedTab.focus();
  }

  tabs.forEach((tab, idx) => {
    tab.addEventListener("click", () => activateTab(tab));
    tab.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight") {
        e.preventDefault();
        activateTab(tabs[(idx + 1) % tabs.length], true);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        activateTab(tabs[(idx - 1 + tabs.length) % tabs.length], true);
      } else if (e.key === "Home") {
        e.preventDefault();
        activateTab(tabs[0], true);
      } else if (e.key === "End") {
        e.preventDefault();
        activateTab(tabs[tabs.length - 1], true);
      }
    });
  });

  panels.forEach((panel, idx) => {
    panel.addEventListener("beforematch", () => activateTab(tabs[idx]));
  });
}

// --- Range Sliders with CSS Custom Property Sync ---

function syncSlider(input, labelEl, formatter) {
  const update = () => {
    input.style.setProperty("--attr-min", input.min || "0");
    input.style.setProperty("--attr-max", input.max || "100");
    input.style.setProperty("--control-value", input.value);
    const formatted = formatter(Number(input.value));
    labelEl.textContent = formatted;
    input.setAttribute("aria-valuetext", formatted);
  };
  update();
  input.addEventListener("input", update);
}

function setupSliders() {
  syncSlider(els.sliderLtd, els.valLtd, (v) => `${v}%`);
  syncSlider(els.sliderHorizon, els.valHorizon, (v) => `${v.toFixed(1)} yr`);
  syncSlider(els.sliderTail, els.valTail, (v) => `${v.toFixed(1)}`);
}

// --- Event Listeners ---

function setupEvents() {
  els.sectorSelect.addEventListener("change", () => {
    populateTickerSelect(els.sectorSelect.value);
    const first = els.tickerSelect.value;
    if (first && first !== state.currentTicker) {
      loadTickerSnapshot(first);
    }
  });

  els.tickerSelect.addEventListener("change", () => {
    loadTickerSnapshot(els.tickerSelect.value);
  });

  els.modeRadios.forEach((radio) => {
    radio.addEventListener("change", async () => {
      if (!radio.checked) return;
      state.modelMode = radio.value;
      await recomputeWithOverrides();
    });
  });

  els.btnApply.addEventListener("click", recomputeWithOverrides);
  els.btnReset.addEventListener("click", async () => {
    els.sliderLtd.value = "50";
    els.sliderHorizon.value = "1.0";
    els.sliderTail.value = "5";
    els.chkLeases.checked = false;
    els.chkNetDebt.checked = false;
    els.sliderLtd.dispatchEvent(new Event("input"));
    els.sliderHorizon.dispatchEvent(new Event("input"));
    els.sliderTail.dispatchEvent(new Event("input"));
    els.overrideStatus.textContent = "Reset to KMV defaults.";
    await loadTickerSnapshot(state.currentTicker);
  });

  els.btnBrief.addEventListener("click", generateCreditBrief);
}

function populateTickerSelect(etfFilter) {
  const list = state.summary.tickers.filter(
    (t) => etfFilter === "ALL" || t.etf === etfFilter
  );
  els.tickerSelect.innerHTML = "";
  for (const item of list) {
    const opt = document.createElement("option");
    opt.value = item.ticker;
    opt.textContent = `${item.ticker} (${item.etf})  ${item.name}`;
    els.tickerSelect.appendChild(opt);
  }
  if (list.some((t) => t.ticker === state.currentTicker)) {
    els.tickerSelect.value = state.currentTicker;
  } else if (list.length > 0) {
    state.currentTicker = list[0].ticker;
    els.tickerSelect.value = state.currentTicker;
  }
}

// --- Data Loading & Live Overrides ---

async function loadTickerSnapshot(ticker) {
  state.currentTicker = ticker;
  els.tickerSelect.value = ticker;
  els.briefOutput.hidden = true;
  els.overrideStatus.textContent = "";

  const resp = await fetch(`./snapshots/${ticker}.json`);
  if (!resp.ok) return;
  const data = await resp.json();
  state.currentData = data;
  renderAll(data);
  highlightActiveUniverseRow(ticker);
}

async function recomputeWithOverrides() {
  if (!state.currentData) return;

  const payload = {
    ticker: state.currentTicker,
    model_mode: state.modelMode,
    horizon_years: Number(els.sliderHorizon.value),
    ltd_weight: Number(els.sliderLtd.value) / 100,
    include_leases: els.chkLeases.checked,
    use_net_debt: els.chkNetDebt.checked,
    vol_method: "ewma",
    tail_df: Number(els.sliderTail.value),
  };

  if (state.apiAvailable) {
    els.overrideStatus.textContent = "Solving via FastAPI backend...";
    try {
      const resp = await fetch("/api/v1/merton/stress", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (resp.ok) {
        const updated = await resp.json();
        state.currentData = updated;
        renderAll(updated);
        els.overrideStatus.textContent = `Solved live (${updated.model.iterations} iter, residual ${updated.model.residual_error.toExponential(1)}).`;
        return;
      }
    } catch {
      // Fall through to static message
    }
  }
  els.overrideStatus.textContent =
    "Static snapshot mode active. Start FastAPI backend for live server-side re-solving.";
}

async function generateCreditBrief() {
  els.btnBrief.disabled = true;
  els.btnBrief.textContent = "Generating...";
  els.briefOutput.hidden = false;

  if (!state.apiAvailable) {
    els.briefOutput.innerHTML = `<p class="muted-copy">Live OpenAI credit brief requires the FastAPI backend with OPENAI_API_KEY configured.</p>`;
    els.btnBrief.disabled = false;
    els.btnBrief.textContent = "Generate credit brief";
    return;
  }

  try {
    const resp = await fetch(`/api/v1/merton/${state.currentTicker}/brief`, { method: "POST" });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.detail || "Unable to generate brief.");
    }
    const { brief, verification } = data;
    const bulletsHtml = (brief.bullets || []).map((b) => `<li>${escapeHtml(b)}</li>`).join("");
    const badge = verification.passed
      ? "Numeric audit passed: all figures match solver output."
      : `Numeric audit note: check ${verification.unverified_floats.join(", ")}.`;

    els.briefOutput.innerHTML = `
      <p><strong>${escapeHtml(brief.headline || "")}</strong></p>
      <ul>${bulletsHtml}</ul>
      <p><strong>Primary risk:</strong> ${escapeHtml(brief.key_risk || "")}</p>
      <p class="muted-copy">${escapeHtml(badge)}</p>
    `;
  } catch (err) {
    els.briefOutput.innerHTML = `<p class="muted-copy">${escapeHtml(err.message)}</p>`;
  } finally {
    els.btnBrief.disabled = false;
    els.btnBrief.textContent = "Generate credit brief";
  }
}

// --- Rendering ---

function renderAll(data) {
  const { company, model, audit, dd_90d_delta, stress_matrix, history } = data;

  els.heading.textContent = `${company.name} (${company.ticker})`;
  els.meta.textContent = `${company.etf} ${company.sector} | Last price $${company.latest_price.toFixed(
    2
  )} | Market cap $${company.market_cap_b.toFixed(1)}B | SEC ${audit.form_type} (${audit.filing_date})`;

  // KPIs
  els.kpiDd.textContent = `${model.distance_to_default.toFixed(2)}\u03c3`;
  const sign = dd_90d_delta >= 0 ? "+" : "";
  els.kpiDdDelta.textContent = `${sign}${dd_90d_delta.toFixed(2)} (90d)`;
  els.kpiRating.textContent = `Implied rating: ${model.implied_rating}`;

  els.kpiEdfFat.textContent = `${(model.fat_tail_edf * 100).toFixed(4)}%`;
  els.kpiEdfGauss.textContent = `Gaussian PD: ${(model.gaussian_edf * 100).toFixed(4)}%`;

  els.kpiVa.textContent = `$${(model.asset_value / 1e9).toFixed(1)}B`;
  els.kpiSa.textContent = `${(model.asset_vol * 100).toFixed(1)}% vol`;
  els.kpiBarrier.textContent = `Default barrier D: $${(model.default_barrier / 1e9).toFixed(2)}B`;

  els.kpiSpread.textContent = `${model.implied_spread_bps.toFixed(1)} bps`;
  els.kpiLeverage.textContent = `${(model.leverage_ratio * 100).toFixed(1)}% D/V`;
  els.kpiGreeks.textContent = `\u0394 ${model.credit_delta_1pct_eq.toFixed(2)} bps | \u03bd ${model.credit_vega_1pct_vol.toFixed(2)} bps`;

  // Methodology specs
  els.specRf.textContent = `${(model.risk_free_rate * 100).toFixed(2)}% (${audit.treasury_source})`;
  els.specDrift.textContent = `${(model.asset_drift * 100).toFixed(2)}%`;
  els.specConv.textContent = `${model.converged ? "Converged" : "Check"} (${model.iterations} iter, err ${model.residual_error.toExponential(1)})`;

  renderHistoryChart(history);
  renderStressMatrix(stress_matrix);
  renderAudit(audit, model);
}

function renderHistoryChart(history) {
  if (!history || history.length < 2) {
    els.historyChart.innerHTML = `<p class="muted-copy">No rolling history available.</p>`;
    return;
  }

  const W = 580;
  const H = 270;
  const pad = { top: 20, right: 50, bottom: 32, left: 54 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const vaVals = history.map((h) => h.asset_value_b);
  const barrierVal = history[0].default_barrier_b;
  const ddVals = history.map((h) => h.distance_to_default);

  const minVa = Math.min(barrierVal * 0.7, ...vaVals) * 0.92;
  const maxVa = Math.max(...vaVals) * 1.06;
  const minDd = Math.min(...ddVals) * 0.9;
  const maxDd = Math.max(...ddVals) * 1.08;

  const xScale = (i) => pad.left + (i / (history.length - 1)) * plotW;
  const yVa = (v) => pad.top + plotH - ((v - minVa) / Math.max(maxVa - minVa, 1e-6)) * plotH;
  const yDd = (v) => pad.top + plotH - ((v - minDd) / Math.max(maxDd - minDd, 1e-6)) * plotH;

  const vaPath = history.map((h, i) => `${i === 0 ? "M" : "L"}${xScale(i).toFixed(1)},${yVa(h.asset_value_b).toFixed(1)}`).join(" ");
  const ddPath = history.map((h, i) => `${i === 0 ? "M" : "L"}${xScale(i).toFixed(1)},${yDd(h.distance_to_default).toFixed(1)}`).join(" ");
  const barrierY = yVa(barrierVal).toFixed(1);

  const areaPath = `${vaPath} L${xScale(history.length - 1).toFixed(1)},${barrierY} L${xScale(0).toFixed(1)},${barrierY} Z`;

  const firstDate = history[0].date.slice(0, 7);
  const midDate = history[Math.floor(history.length / 2)].date.slice(0, 7);
  const lastDate = history[history.length - 1].date.slice(0, 7);

  els.historyChart.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" aria-hidden="true">
      <line x1="${pad.left}" y1="${pad.top}" x2="${W - pad.right}" y2="${pad.top}" stroke="#e5e5e3" stroke-width="1" />
      <line x1="${pad.left}" y1="${pad.top + plotH / 2}" x2="${W - pad.right}" y2="${pad.top + plotH / 2}" stroke="#e5e5e3" stroke-width="1" />
      <line x1="${pad.left}" y1="${pad.top + plotH}" x2="${W - pad.right}" y2="${pad.top + plotH}" stroke="#d4d4d1" stroke-width="1" />

      <path d="${areaPath}" fill="#111111" fill-opacity="0.06" />
      <line x1="${pad.left}" y1="${barrierY}" x2="${W - pad.right}" y2="${barrierY}" stroke="#8a1c1c" stroke-width="1.25" stroke-dasharray="4 4" />
      <path d="${vaPath}" fill="none" stroke="#111111" stroke-width="2" />
      <path d="${ddPath}" fill="none" stroke="#6b7280" stroke-width="1.5" stroke-dasharray="2 2" />

      <text x="${pad.left - 8}" y="${pad.top + 4}" text-anchor="end" font-size="11" fill="#525252">$${maxVa.toFixed(0)}B</text>
      <text x="${pad.left - 8}" y="${barrierY}" text-anchor="end" font-size="11" fill="#8a1c1c">D $${barrierVal.toFixed(1)}B</text>
      <text x="${pad.left - 8}" y="${pad.top + plotH}" text-anchor="end" font-size="11" fill="#525252">$${minVa.toFixed(0)}B</text>

      <text x="${W - pad.right + 8}" y="${pad.top + 4}" text-anchor="start" font-size="11" fill="#525252">${maxDd.toFixed(1)}\u03c3</text>
      <text x="${W - pad.right + 8}" y="${pad.top + plotH}" text-anchor="start" font-size="11" fill="#525252">${minDd.toFixed(1)}\u03c3</text>

      <text x="${pad.left}" y="${H - 8}" text-anchor="start" font-size="11" fill="#525252">${firstDate}</text>
      <text x="${pad.left + plotW / 2}" y="${H - 8}" text-anchor="middle" font-size="11" fill="#525252">${midDate}</text>
      <text x="${W - pad.right}" y="${H - 8}" text-anchor="end" font-size="11" fill="#525252">${lastDate}</text>
    </svg>
    <p class="muted-copy" style="margin-top:0.5rem;">
      Solid line: Implied asset value ($B, left axis). Dashed red line: Default barrier D. Dotted line: Rolling Distance-to-Default (\u03c3, right axis).
    </p>
  `;
}

function renderStressMatrix(cells) {
  const eqShocks = [...new Set(cells.map((c) => c.equity_shock_pct))];
  const volShocks = [...new Set(cells.map((c) => c.vol_shock_pct))];

  const lookup = new Map(cells.map((c) => [`${c.equity_shock_pct}|${c.vol_shock_pct}`, c]));

  let html = `<table class="stress-table"><thead><tr><th>Eq \\ Vol</th>`;
  for (const v of volShocks) {
    html += `<th scope="col">${v > 0 ? "+" : ""}${v}%</th>`;
  }
  html += `</tr></thead><tbody>`;

  for (const eq of eqShocks) {
    html += `<tr><th scope="row">${eq > 0 ? "+" : ""}${eq}%</th>`;
    for (const v of volShocks) {
      const cell = lookup.get(`${eq}|${v}`);
      const cls =
        cell.distance_to_default >= 4.0
          ? "stress-low"
          : cell.distance_to_default >= 2.2
          ? "stress-med"
          : "stress-high";
      html += `<td><div class="stress-cell ${cls}"><strong>${cell.distance_to_default.toFixed(
        1
      )}\u03c3</strong><span>${cell.fat_tail_edf_pct.toFixed(2)}%</span></div></td>`;
    }
    html += `</tr>`;
  }
  html += `</tbody></table>`;
  els.stressContainer.innerHTML = html;
}

function renderAudit(audit, model) {
  const bs = audit.balance_sheet_raw;
  els.auditBsList.innerHTML = `
    <div><dt>Short-term debt</dt><dd>$${bs.short_term_debt_b.toFixed(3)}B</dd></div>
    <div><dt>Long-term debt</dt><dd>$${bs.long_term_debt_b.toFixed(3)}B</dd></div>
    <div><dt>Cash &amp; equivalents</dt><dd>$${bs.cash_b.toFixed(3)}B</dd></div>
    <div><dt>Operating lease liabilities</dt><dd>$${bs.operating_leases_b.toFixed(3)}B</dd></div>
    <div><dt>Active default barrier (D)</dt><dd>$${(model.default_barrier / 1e9).toFixed(3)}B</dd></div>
  `;

  const tags = Object.entries(audit.xbrl_tags_used || {})
    .map(([k, v]) => `${k}: ${v}`)
    .join(" | ");

  els.auditMetaList.innerHTML = `
    <div><dt>Market data source</dt><dd>${escapeHtml(audit.market_source)}</dd></div>
    <div><dt>Balance sheet source</dt><dd>${escapeHtml(audit.balance_sheet_source)} (${escapeHtml(audit.form_type)})</dd></div>
    <div><dt>Filing period end</dt><dd>${escapeHtml(audit.filing_date)}</dd></div>
    <div><dt>Treasury benchmark</dt><dd>${escapeHtml(audit.treasury_source)}</dd></div>
    <div><dt>Solver iterations / residual</dt><dd>${model.iterations} / ${model.residual_error.toExponential(2)}</dd></div>
    <div><dt>XBRL tags</dt><dd style="font-weight:400;max-width:28ch;word-break:break-word;">${escapeHtml(tags || "N/A")}</dd></div>
  `;
}

function renderUniverseTable() {
  els.universeTbody.innerHTML = "";
  const sorted = [...state.summary.tickers].sort(
    (a, b) => a.distance_to_default - b.distance_to_default
  );

  for (const row of sorted) {
    const tr = document.createElement("tr");
    tr.dataset.ticker = row.ticker;
    tr.innerHTML = `
      <th scope="row">${escapeHtml(row.ticker)} &middot; ${escapeHtml(row.name)}</th>
      <td>${escapeHtml(row.etf)}</td>
      <td>$${row.market_cap_b.toFixed(1)}B</td>
      <td>$${row.asset_value_b.toFixed(1)}B</td>
      <td>$${row.default_barrier_b.toFixed(2)}B</td>
      <td>${row.asset_vol_pct.toFixed(1)}%</td>
      <td><strong>${row.distance_to_default.toFixed(2)}\u03c3</strong></td>
      <td>${row.fat_tail_edf_pct.toFixed(4)}%</td>
      <td>${escapeHtml(row.implied_rating)}</td>
    `;
    tr.addEventListener("click", async () => {
      await loadTickerSnapshot(row.ticker);
      document.getElementById("tab-overview").click();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
    els.universeTbody.appendChild(tr);
  }
}

function highlightActiveUniverseRow(ticker) {
  document.querySelectorAll("#universe-tbody tr").forEach((tr) => {
    tr.classList.toggle("active-row", tr.dataset.ticker === ticker);
  });
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

init();
