/**
 * Merton & KMV Structural Default Framework — Interactive Frontend Controller
 *
 * Features:
 * - Executive brief toggle + 1-click curated XLP/XLI/XLB issuer strip
 * - Interactive SVG rolling chart with crosshair scrubbing and date readout
 * - Interactive 2D macro stress matrix with scenario detail inspector
 * - Live FastAPI recomputation with client-side Black-Scholes-Merton fallback
 */

const state = {
  summary: null,
  sectorFilter: "ALL",
  currentTicker: "CAT",
  currentData: null,
  modelMode: "kmv_iterative",
  apiAvailable: false,
};

const els = {
  btnToggleBrief: document.getElementById("btn-toggle-brief"),
  execBriefGrid: document.getElementById("exec-brief-grid"),
  heading: document.getElementById("company-heading"),
  meta: document.getElementById("company-meta"),
  sectorRadios: document.querySelectorAll('input[name="sector-filter"]'),
  tickerRail: document.getElementById("ticker-rail"),
  modeRadios: document.querySelectorAll('input[name="model-mode"]'),
  kpiDd: document.getElementById("kpi-dd"),
  kpiDdDelta: document.getElementById("kpi-dd-delta"),
  kpiRatingPill: document.getElementById("kpi-rating-pill"),
  kpiRelContext: document.getElementById("kpi-rel-context"),
  ddGaugeMarker: document.getElementById("dd-gauge-marker"),
  kpiEdfFat: document.getElementById("kpi-edf-fat"),
  kpiEdfGauss: document.getElementById("kpi-edf-gauss"),
  kpiRnPd: document.getElementById("kpi-rn-pd"),
  kpiVa: document.getElementById("kpi-va"),
  kpiSa: document.getElementById("kpi-sa"),
  kpiBarrier: document.getElementById("kpi-barrier"),
  kpiBuffer: document.getElementById("kpi-buffer"),
  kpiSpread: document.getElementById("kpi-spread"),
  kpiLeverage: document.getElementById("kpi-leverage"),
  kpiGreeks: document.getElementById("kpi-greeks"),
  kpiConvInline: document.getElementById("kpi-conv-inline"),
  historyChart: document.getElementById("history-chart"),
  chartReadout: document.getElementById("chart-readout"),
  stressContainer: document.getElementById("stress-matrix-container"),
  stressReadout: document.getElementById("stress-readout"),
  btnBrief: document.getElementById("btn-generate-brief"),
  briefForm: document.getElementById("brief-form"),
  briefCodeInput: document.getElementById("brief-access-code"),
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

  try {
    const h = await fetch("/health");
    state.apiAvailable = h.ok;
  } catch {
    state.apiAvailable = false;
  }

  const resp = await fetch("./snapshots/universe_summary.json");
  if (!resp.ok) {
    els.heading.textContent = "Unable to load curated universe snapshots";
    return;
  }
  state.summary = await resp.json();
  els.footerTimestamp.textContent = `Snapshot updated: ${new Date(
    state.summary.generated_at
  ).toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" })}`;

  renderTickerRail("ALL");
  renderUniverseTable();
  await loadTickerSnapshot(state.currentTicker);
}

// --- Accessible Tabs ---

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

// --- Sliders ---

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

// --- Events ---

function setupEvents() {
  const chev = els.btnToggleBrief.querySelector(".brief-chevron");
  function setBriefOpen(open) {
    if (open) {
      els.execBriefGrid.removeAttribute("hidden");
    } else {
      els.execBriefGrid.setAttribute("hidden", "");
    }
    if (chev) chev.classList.toggle("is-open", open);
    els.btnToggleBrief.setAttribute("aria-expanded", String(open));
    try { sessionStorage.setItem("credit_suite_brief_open", open ? "1" : "0"); } catch {}
  }
  try {
    if (sessionStorage.getItem("credit_suite_brief_open") === "0") setBriefOpen(false);
  } catch {}
  els.btnToggleBrief.addEventListener("click", () => {
    setBriefOpen(els.execBriefGrid.hasAttribute("hidden"));
  });

  els.sectorRadios.forEach((radio) => {
    radio.addEventListener("change", () => {
      if (!radio.checked) return;
      state.sectorFilter = radio.value;
      renderTickerRail(state.sectorFilter);
      const visible = state.summary.tickers.filter(
        (t) => state.sectorFilter === "ALL" || t.etf === state.sectorFilter
      );
      if (visible.length > 0 && !visible.some((t) => t.ticker === state.currentTicker)) {
        loadTickerSnapshot(visible[0].ticker);
      }
    });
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

  els.briefForm.addEventListener("submit", (e) => {
    e.preventDefault();
    generateCreditBrief();
  });
}

function renderTickerRail(etfFilter) {
  const list = state.summary.tickers
    .filter((t) => etfFilter === "ALL" || t.etf === etfFilter)
    .sort((a, b) => a.distance_to_default - b.distance_to_default);

  els.tickerRail.innerHTML = "";
  for (const item of list) {
    const label = document.createElement("label");
    label.className = "ticker-choice";
    const checked = item.ticker === state.currentTicker ? "checked" : "";
    const dotCls =
      item.distance_to_default >= 15
        ? "dot-safe"
        : item.distance_to_default >= 8
        ? "dot-mid"
        : "dot-warn";
    label.innerHTML = `
      <input type="radio" name="issuer-choice" value="${escapeHtml(item.ticker)}" ${checked} />
      <span>${escapeHtml(item.ticker)} <small>${item.distance_to_default.toFixed(1)}&sigma;<i class="risk-dot ${dotCls}"></i></small></span>
    `;
    const input = label.querySelector("input");
    input.addEventListener("change", () => {
      if (input.checked) loadTickerSnapshot(item.ticker);
    });
    els.tickerRail.appendChild(label);
  }
}

// --- Data Loading & Live/Fallback Recomputation ---

async function loadTickerSnapshot(ticker) {
  state.currentTicker = ticker;
  els.briefOutput.hidden = true;
  els.overrideStatus.textContent = "";

  const matchingRadio = els.tickerRail.querySelector(`input[value="${ticker}"]`);
  if (matchingRadio) matchingRadio.checked = true;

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
    els.overrideStatus.textContent = "Recomputing...";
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
        els.overrideStatus.textContent = `Updated (${updated.model.iterations} iterations, residual ${updated.model.residual_error.toExponential(1)}).`;
        return;
      }
    } catch {
      // Fall through to client-side fallback
    }
  }

  // Client-side Black-Scholes-Merton structural fallback for pure static hosting
  const updated = computeClientSideFallback(state.currentData, payload);
  state.currentData = updated;
  renderAll(updated);
  els.overrideStatus.textContent = "Updated with custom assumptions.";
}

function normCdf(x) {
  const a1 = 0.254829592, a2 = -0.284496736, a3 = 1.421413741;
  const a4 = -1.453152027, a5 = 1.061405429, p = 0.3275911;
  const sign = x < 0 ? -1 : 1;
  const z = Math.abs(x) / Math.SQRT2;
  const t = 1.0 / (1.0 + p * z);
  const y = 1.0 - (((((a5 * t + a4) * t + a3) * t + a2) * t + a1) * t) * Math.exp(-z * z);
  return 0.5 * (1.0 + sign * y);
}

function mapDdToRating(dd) {
  if (dd >= 7.5) return "AAA / AA+";
  if (dd >= 6.0) return "AA / AA-";
  if (dd >= 4.75) return "A+ / A";
  if (dd >= 3.75) return "A- / BBB+";
  if (dd >= 2.85) return "BBB / BBB-";
  if (dd >= 2.0) return "BB+ / BB";
  if (dd >= 1.35) return "BB- / B+";
  if (dd >= 0.75) return "B / B-";
  return "CCC / Distressed";
}

function computeClientSideFallback(baseData, payload) {
  const clone = structuredClone(baseData);
  const bs = clone.audit.balance_sheet_raw;
  let barrier = bs.short_term_debt_b * 1e9 + payload.ltd_weight * bs.long_term_debt_b * 1e9;
  if (payload.include_leases) barrier += 0.5 * bs.operating_leases_b * 1e9;
  if (payload.use_net_debt) barrier = Math.max(barrier * 0.2, barrier - bs.cash_b * 1e9);
  barrier = Math.max(barrier, 1e6);

  const m = clone.model;
  const T = payload.horizon_years;
  const va = m.equity_value + barrier * Math.exp(-m.risk_free_rate * T);
  const sa = m.asset_vol * (m.asset_value / va);
  const dd = (Math.log(va / barrier) + (m.asset_drift - 0.5 * sa * sa) * T) / (sa * Math.sqrt(T));
  const gauss = normCdf(-dd);
  // Smooth fat-tail inflation factor scaled by tail_df
  const fatMultiplier = 1 + (20 / Math.max(payload.tail_df, 3)) * 0.65;
  const fatEdf = Math.min(0.99, Math.max(gauss * fatMultiplier, 1e-6));

  m.default_barrier = barrier;
  m.asset_value = va;
  m.asset_vol = sa;
  m.distance_to_default = dd;
  m.gaussian_edf = gauss;
  m.fat_tail_edf = fatEdf;
  m.implied_rating = mapDdToRating(dd);
  m.leverage_ratio = barrier / va;
  return clone;
}

async function generateCreditBrief() {
  const accessCode = (els.briefCodeInput.value || "").trim();
  if (!accessCode) {
    els.briefOutput.hidden = false;
    els.briefOutput.innerHTML = `<p class="muted-copy">Enter the access code provided with the application to generate a brief.</p>`;
    els.briefCodeInput.focus();
    return;
  }

  els.btnBrief.disabled = true;
  els.btnBrief.textContent = "Generating...";
  els.briefOutput.hidden = false;

  if (!state.apiAvailable) {
    els.briefOutput.innerHTML = `<p class="muted-copy">Executive brief generation is available when connected to the live model service.</p>`;
    els.btnBrief.disabled = false;
    els.btnBrief.textContent = "Generate credit brief";
    return;
  }

  try {
    const resp = await fetch(`/api/v1/merton/${state.currentTicker}/brief`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ access_code: accessCode }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "Unable to generate brief.");

    const { brief, verification, usage } = data;
    const bulletsHtml = (brief.bullets || []).map((b) => `<li>${escapeHtml(b)}</li>`).join("");
    const verifyText = verification.passed
      ? "All figures verified against current model outputs."
      : `Verification note: review ${verification.unverified_floats.join(", ")}.`;
    const quotaText = usage
      ? ` Remaining allowance: ${usage.remaining} of ${usage.limit}.`
      : "";

    els.briefOutput.innerHTML = `
      <p><strong>${escapeHtml(brief.headline || "")}</strong></p>
      <ul>${bulletsHtml}</ul>
      <p><strong>Primary risk:</strong> ${escapeHtml(brief.key_risk || "")}</p>
      <p class="muted-copy">${escapeHtml(verifyText + quotaText)}</p>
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

  els.heading.innerHTML = `${escapeHtml(company.name)} <span class="font-quant" style="font-size:0.84em;color:var(--ink-muted);font-weight:600;">(${escapeHtml(company.ticker)})</span>`;
  els.meta.innerHTML = `${escapeHtml(company.etf)} ${escapeHtml(company.sector)} &middot; <span class="font-quant" style="color:var(--ink);">$${company.latest_price.toFixed(
    2
  )}</span> &middot; <span class="font-quant" style="color:var(--ink);">$${company.market_cap_b.toFixed(1)}B</span> cap &middot; ${escapeHtml(audit.form_type)} (${escapeHtml(audit.filing_date)})`;

  // Featured KPI 1: Distance-to-Default + Gauge + Sector Median Relative Context
  els.kpiDd.textContent = `${model.distance_to_default.toFixed(2)}\u03c3`;
  const sign = dd_90d_delta >= 0 ? "+" : "";
  els.kpiDdDelta.textContent = `${sign}${dd_90d_delta.toFixed(2)} (90d)`;
  els.kpiRatingPill.textContent = model.implied_rating;
  const gaugePct = Math.max(4, Math.min(96, ((model.distance_to_default - 0.5) / 15.5) * 100));
  els.ddGaugeMarker.style.left = `${gaugePct.toFixed(1)}%`;

  if (state.summary && els.kpiRelContext) {
    const peers = state.summary.tickers
      .filter((t) => t.etf === company.etf)
      .map((t) => t.distance_to_default)
      .sort((a, b) => a - b);
    if (peers.length) {
      const med = peers[Math.floor(peers.length / 2)];
      const diff = model.distance_to_default - med;
      const dSign = diff >= 0 ? "+" : "\u2212";
      els.kpiRelContext.innerHTML = `vs. ${escapeHtml(company.etf)} median <span class="font-quant" style="color:var(--ink);font-weight:600;">${med.toFixed(1)}\u03c3</span> (${dSign}${Math.abs(diff).toFixed(1)}\u03c3)`;
    }
  }

  // KPI 2: EDF
  els.kpiEdfFat.textContent = `${(model.fat_tail_edf * 100).toFixed(4)}%`;
  els.kpiEdfGauss.textContent = `Gaussian PD: ${(model.gaussian_edf * 100).toFixed(4)}%`;
  els.kpiRnPd.textContent = `Risk-neutral PD: ${(model.risk_neutral_pd * 100).toFixed(4)}%`;

  // KPI 3: Asset Value & Buffer
  const vaB = model.asset_value / 1e9;
  const barB = model.default_barrier / 1e9;
  els.kpiVa.textContent = `$${vaB.toFixed(1)}B`;
  els.kpiSa.textContent = `${(model.asset_vol * 100).toFixed(1)}% vol`;
  els.kpiBarrier.textContent = `Default barrier D: $${barB.toFixed(2)}B`;
  els.kpiBuffer.textContent = `Asset cushion: $${Math.max(0, vaB - barB).toFixed(1)}B (${(vaB / barB).toFixed(1)}x D)`;

  // KPI 4: Spread & Leverage
  els.kpiSpread.textContent = `${model.implied_spread_bps.toFixed(1)} bps`;
  els.kpiLeverage.textContent = `${(model.leverage_ratio * 100).toFixed(1)}% D/V`;
  els.kpiGreeks.textContent = `\u0394 ${model.credit_delta_1pct_eq.toFixed(2)} bps | \u03bd ${model.credit_vega_1pct_vol.toFixed(2)} bps`;
  els.kpiConvInline.textContent = `Converged in ${model.iterations} iter (err ${model.residual_error.toExponential(1)})`;

  // Specs
  els.specRf.textContent = `${(model.risk_free_rate * 100).toFixed(2)}% (${audit.treasury_source})`;
  els.specDrift.textContent = `${(model.asset_drift * 100).toFixed(2)}%`;
  els.specConv.textContent = `${model.converged ? "Converged" : "Check"} (${model.iterations} iter, err ${model.residual_error.toExponential(1)})`;

  renderHistoryChart(history);
  renderStressMatrix(stress_matrix, model);
  renderAudit(audit, model);
}

function renderHistoryChart(history) {
  if (!history || history.length < 2) {
    els.historyChart.innerHTML = `<p class="muted-copy">No rolling history available.</p>`;
    return;
  }

  const W = 580;
  const H = 268;
  const pad = { top: 20, right: 50, bottom: 30, left: 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const vaVals = history.map((h) => h.asset_value_b);
  const barrierVal = history[0].default_barrier_b;
  const ddVals = history.map((h) => h.distance_to_default);

  const minVa = Math.min(barrierVal * 0.72, ...vaVals) * 0.92;
  const maxVa = Math.max(...vaVals) * 1.06;
  const minDd = Math.min(...ddVals) * 0.9;
  const maxDd = Math.max(...ddVals) * 1.08;

  const xScale = (i) => pad.left + (i / (history.length - 1)) * plotW;
  const yVa = (v) => pad.top + plotH - ((v - minVa) / Math.max(maxVa - minVa, 1e-6)) * plotH;
  const yDd = (v) => pad.top + plotH - ((v - minDd) / Math.max(maxDd - minDd, 1e-6)) * plotH;

  const vaPath = history
    .map((h, i) => `${i === 0 ? "M" : "L"}${xScale(i).toFixed(1)},${yVa(h.asset_value_b).toFixed(1)}`)
    .join(" ");
  const ddPath = history
    .map((h, i) => `${i === 0 ? "M" : "L"}${xScale(i).toFixed(1)},${yDd(h.distance_to_default).toFixed(1)}`)
    .join(" ");
  const barrierYNum = yVa(barrierVal);
  const barrierY = barrierYNum.toFixed(1);
  const showMinVaTick = Math.abs(barrierYNum - (pad.top + plotH)) > 18;
  const areaPath = `${vaPath} L${xScale(history.length - 1).toFixed(1)},${barrierY} L${xScale(0).toFixed(1)},${barrierY} Z`;

  const lastIdx = history.length - 1;
  const firstDate = history[0].date.slice(0, 7);
  const midDate = history[Math.floor(lastIdx / 2)].date.slice(0, 7);
  const lastDate = history[lastIdx].date.slice(0, 7);

  els.historyChart.innerHTML = `
    <svg id="merton-svg" viewBox="0 0 ${W} ${H}">
      <defs>
        <linearGradient id="vaFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#111111" stop-opacity="0.14" />
          <stop offset="100%" stop-color="#111111" stop-opacity="0.01" />
        </linearGradient>
      </defs>
      <line x1="${pad.left}" y1="${pad.top}" x2="${W - pad.right}" y2="${pad.top}" stroke="#e6e6e2" stroke-width="1" />
      <line x1="${pad.left}" y1="${pad.top + plotH / 2}" x2="${W - pad.right}" y2="${pad.top + plotH / 2}" stroke="#e6e6e2" stroke-width="1" />
      <line x1="${pad.left}" y1="${pad.top + plotH}" x2="${W - pad.right}" y2="${pad.top + plotH}" stroke="#d0d0ca" stroke-width="1" />

      <path d="${areaPath}" fill="url(#vaFill)" />
      <line x1="${pad.left}" y1="${barrierY}" x2="${W - pad.right}" y2="${barrierY}" stroke="#991b1b" stroke-width="1.25" stroke-dasharray="4 4" />
      <path d="${vaPath}" fill="none" stroke="#111111" stroke-width="2" />
      <path d="${ddPath}" fill="none" stroke="#6b7280" stroke-width="1.5" stroke-dasharray="2 2" />

      <line id="scrub-line" x1="${xScale(lastIdx).toFixed(1)}" y1="${pad.top}" x2="${xScale(lastIdx).toFixed(1)}" y2="${pad.top + plotH}" stroke="#111111" stroke-width="1" stroke-opacity="0.35" />
      <circle id="scrub-dot" cx="${xScale(lastIdx).toFixed(1)}" cy="${yVa(history[lastIdx].asset_value_b).toFixed(1)}" r="4.5" fill="#111111" stroke="#ffffff" stroke-width="2" />

      <text x="${pad.left - 8}" y="${pad.top + 4}" text-anchor="end" font-size="11" fill="#525252">$${maxVa.toFixed(0)}B</text>
      <text x="${pad.left - 8}" y="${barrierY}" text-anchor="end" font-size="11" fill="#991b1b">D $${barrierVal.toFixed(1)}B</text>
      ${showMinVaTick ? `<text x="${pad.left - 8}" y="${pad.top + plotH}" text-anchor="end" font-size="11" fill="#525252">$${minVa.toFixed(0)}B</text>` : ""}

      <text x="${W - pad.right + 8}" y="${pad.top + 4}" text-anchor="start" font-size="11" fill="#525252">${maxDd.toFixed(1)}\u03c3</text>
      <text x="${W - pad.right + 8}" y="${pad.top + plotH}" text-anchor="start" font-size="11" fill="#525252">${minDd.toFixed(1)}\u03c3</text>

      <text x="${pad.left}" y="${H - 8}" text-anchor="start" font-size="11" fill="#525252">${firstDate}</text>
      <text x="${pad.left + plotW / 2}" y="${H - 8}" text-anchor="middle" font-size="11" fill="#525252">${midDate}</text>
      <text x="${W - pad.right}" y="${H - 8}" text-anchor="end" font-size="11" fill="#525252">${lastDate}</text>
    </svg>
  `;

  const svg = document.getElementById("merton-svg");
  const scrubLine = document.getElementById("scrub-line");
  const scrubDot = document.getElementById("scrub-dot");

  function setPoint(idx) {
    const pt = history[idx];
    const x = xScale(idx).toFixed(1);
    const y = yVa(pt.asset_value_b).toFixed(1);
    scrubLine.setAttribute("x1", x);
    scrubLine.setAttribute("x2", x);
    scrubDot.setAttribute("cx", x);
    scrubDot.setAttribute("cy", y);
    const cushion = Math.max(0, pt.asset_value_b - pt.default_barrier_b).toFixed(1);
    els.chartReadout.textContent = `${pt.date} | Asset Value $${pt.asset_value_b.toFixed(
      1
    )}B | Cushion $${cushion}B | DD ${pt.distance_to_default.toFixed(2)}\u03c3 | 1Y EDF ${pt.fat_tail_edf_pct.toFixed(4)}%`;
  }

  setPoint(lastIdx);

  svg.addEventListener("pointermove", (e) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((e.clientX - rect.left) / rect.width) * W;
    const clamped = Math.max(pad.left, Math.min(W - pad.right, relX));
    const ratio = (clamped - pad.left) / plotW;
    const idx = Math.round(ratio * (history.length - 1));
    setPoint(idx);
  });
}

function renderStressMatrix(cells, baseModel) {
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
      const isBase = eq === 0 && v === 0;
      const cls =
        cell.distance_to_default >= 4.0
          ? "stress-low"
          : cell.distance_to_default >= 2.2
          ? "stress-med"
          : "stress-high";
      html += `<td><button type="button" class="stress-cell ${cls} ${
        isBase ? "is-base" : ""
      }" data-eq="${eq}" data-vol="${v}" data-dd="${cell.distance_to_default}" data-edf="${
        cell.fat_tail_edf_pct
      }" data-rating="${escapeHtml(cell.implied_rating)}"><strong>${cell.distance_to_default.toFixed(
        1
      )}\u03c3</strong><span>${cell.fat_tail_edf_pct.toFixed(2)}%</span></button></td>`;
    }
    html += `</tr>`;
  }
  html += `</tbody></table>`;
  els.stressContainer.innerHTML = html;

  const baseDd = baseModel.distance_to_default.toFixed(2);
  els.stressReadout.textContent = `Baseline (0% Eq / 0% Vol): DD ${baseDd}\u03c3 | Rating ${baseModel.implied_rating}. Hover any cell to inspect migration.`;

  els.stressContainer.querySelectorAll(".stress-cell").forEach((btn) => {
    const showDetail = () => {
      const eq = Number(btn.dataset.eq);
      const vol = Number(btn.dataset.vol);
      const dd = Number(btn.dataset.dd).toFixed(2);
      const edf = Number(btn.dataset.edf).toFixed(4);
      const rating = btn.dataset.rating;
      const eqLabel = `${eq > 0 ? "+" : ""}${eq}% Eq`;
      const volLabel = `${vol > 0 ? "+" : ""}${vol}% Vol`;
      els.stressReadout.textContent = `Scenario (${eqLabel}, ${volLabel}): DD ${dd}\u03c3 | 1Y EDF ${edf}% | Implied Rating ${rating}`;
    };
    btn.addEventListener("mouseenter", showDetail);
    btn.addEventListener("focus", showDetail);
    btn.addEventListener("click", showDetail);
  });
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
    <div><dt>Price history</dt><dd>${escapeHtml(audit.market_source)}</dd></div>
    <div><dt>Financial statements</dt><dd>${escapeHtml(audit.balance_sheet_source)} (${escapeHtml(audit.form_type)})</dd></div>
    <div><dt>Filing period end</dt><dd>${escapeHtml(audit.filing_date)}</dd></div>
    <div><dt>Treasury benchmark</dt><dd>${escapeHtml(audit.treasury_source)}</dd></div>
    <div><dt>Solver iterations / residual</dt><dd>${model.iterations} / ${model.residual_error.toExponential(2)}</dd></div>
    <div><dt>Reported line items</dt><dd style="font-weight:400;max-width:28ch;word-break:break-word;">${escapeHtml(tags || "N/A")}</dd></div>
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
