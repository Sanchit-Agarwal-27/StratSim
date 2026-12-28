/* Quant Sandbox PRO — TradingView Charts, Buy & Hold Alpha, Strategy Chips & Auto-Recalculate */

const OPERATORS = [
  { value: ">", label: ">" },
  { value: "<", label: "<" },
  { value: ">=", label: ">=" },
  { value: "<=", label: "<=" },
  { value: "crosses_above", label: "crosses above" },
  { value: "crosses_below", label: "crosses below" },
];

const state = {
  templates: [],
  savedStrategies: [],
  currentSpec: null,
  activeListingId: null,
  lastResult: null,
  selectedCompany: null,
  searchTimer: null,
  autoRunTimer: null,
  activeRunToken: 0,
  tvPriceChart: null,
  tvEquityChart: null,
};

const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

function showBanner(msg, type = "info") {
  const el = $("global-banner");
  el.textContent = msg;
  el.className = `banner banner-${type}`;
  if (type === "ok" || type === "error") pushToast(msg, type);
}

function hideBanner() {
  $("global-banner").className = "banner hidden";
}

function pushToast(msg, type = "info") {
  const container = $("toast-container");
  if (!container) return;
  const t = document.createElement("div");
  t.className = `toast toast-${type}`;
  t.textContent = msg;
  container.appendChild(t);
  setTimeout(() => t.remove(), 3500);
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

// ---- Navigation ----

function switchMainView(view) {
  const map = {
    backtest: ["nav-backtest", "view-backtest"],
    marketplace: ["nav-marketplace", "view-marketplace"],
    automation: ["nav-automation", "view-automation"],
  };
  Object.entries(map).forEach(([k, [btnId, viewId]]) => {
    $(btnId).classList.toggle("active", k === view);
    $(viewId).classList.toggle("hidden", k !== view);
  });
  if (view === "marketplace") loadMarketplace();
  if (view === "automation") refreshAutomation();
  if (view === "backtest" && state.lastResult) {
    resizeTvCharts();
    drawMonteCarloChart(state.lastResult.robustness);
  }
}

// ---- Strategy Preset Chips ----

function renderStrategyChips() {
  const host = $("strategy-chips");
  if (!host) return;
  host.innerHTML = "";
  state.templates.forEach((tpl) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `strat-chip ${state.currentSpec?.id === tpl.id ? "active" : ""}`;
    btn.textContent = tpl.name.replace(/\s*\(.*?\)/, "");
    btn.title = tpl.description;
    btn.onclick = () => {
      $("template-select").value = tpl.id;
      loadSelectedTemplateAndRun();
    };
    host.appendChild(btn);
  });
}

// ---- Visual Rule Builder ----

function getOperandRefs() {
  const refs = ["price.close", "price.open", "price.high", "price.low"];
  $("indicators-container").querySelectorAll(".ind-row").forEach((row) => {
    const id = row.querySelector(".ind-id").value.trim();
    if (id) refs.push(id);
  });
  return refs;
}

function renderIndicatorRow(ind = { id: "sma_1", type: "SMA", period: 20 }) {
  const row = document.createElement("div");
  row.className = "ind-row";
  row.innerHTML = `
    <input class="ind-id" type="text" value="${escapeHtml(ind.id)}" placeholder="id" />
    <select class="ind-type">
      ${["SMA", "EMA", "RSI", "ROC"].map((t) => `<option value="${t}" ${t === ind.type ? "selected" : ""}>${t}</option>`).join("")}
    </select>
    <input class="ind-period" type="number" min="1" max="500" value="${ind.period}" />
    <button class="btn btn-danger" type="button">&times;</button>
  `;
  row.querySelector(".btn-danger").onclick = () => {
    row.remove();
    refreshRuleOperandDropdowns();
    scheduleAutoBacktest();
  };
  row.querySelector(".ind-id").oninput = refreshRuleOperandDropdowns;
  $("indicators-container").appendChild(row);
}

function renderRuleRow(containerId, cond = { left: "price.close", operator: ">", right: "" }) {
  const refs = getOperandRefs();
  const row = document.createElement("div");
  row.className = "rule-row";
  const leftOpts = refs.map((r) => `<option value="${escapeHtml(r)}" ${r === cond.left ? "selected" : ""}>${escapeHtml(r)}</option>`).join("");
  const opOpts = OPERATORS.map((op) => `<option value="${op.value}" ${op.value === cond.operator ? "selected" : ""}>${op.label}</option>`).join("");
  row.innerHTML = `
    <select class="rule-left">${leftOpts}</select>
    <select class="rule-op">${opOpts}</select>
    <input class="rule-right" type="text" value="${escapeHtml(String(cond.right ?? ""))}" placeholder="value or ref" list="operand-datalist" />
    <button class="btn btn-danger" type="button">&times;</button>
  `;
  row.querySelector(".btn-danger").onclick = () => {
    row.remove();
    scheduleAutoBacktest();
  };
  $(containerId).appendChild(row);
}

function refreshRuleOperandDropdowns() {
  const refs = getOperandRefs();
  let dl = $("operand-datalist");
  if (!dl) {
    dl = document.createElement("datalist");
    dl.id = "operand-datalist";
    document.body.appendChild(dl);
  }
  dl.innerHTML = refs.map((r) => `<option value="${escapeHtml(r)}">`).join("");
  document.querySelectorAll(".rule-left").forEach((sel) => {
    const prev = sel.value;
    sel.innerHTML = refs.map((r) => `<option value="${escapeHtml(r)}" ${r === prev ? "selected" : ""}>${escapeHtml(r)}</option>`).join("");
  });
}

function loadSpecIntoBuilder(spec) {
  state.activeListingId = null;
  $("protected-notice").classList.add("hidden");
  state.currentSpec = spec;
  $("strat-name").value = spec.name || "";
  $("strat-desc").value = spec.description || "";
  $("indicators-container").innerHTML = "";
  (spec.indicators || []).forEach(renderIndicatorRow);
  refreshRuleOperandDropdowns();

  $("entry-logic").value = spec.entry_rules?.logic || "AND";
  $("entry-rules-container").innerHTML = "";
  (spec.entry_rules?.conditions || []).forEach((c) => renderRuleRow("entry-rules-container", c));

  $("exit-logic").value = spec.exit_rules?.logic || "AND";
  $("exit-rules-container").innerHTML = "";
  (spec.exit_rules?.conditions || []).forEach((c) => renderRuleRow("exit-rules-container", c));

  const risk = spec.risk || {};
  $("risk-alloc").value = risk.allocation_pct != null ? Math.round(risk.allocation_pct * 100) : 95;
  $("risk-sl").value = risk.stop_loss_pct != null ? +(risk.stop_loss_pct * 100).toFixed(2) : "";
  $("risk-tp").value = risk.take_profit_pct != null ? +(risk.take_profit_pct * 100).toFixed(2) : "";
  $("raw-json-editor").value = JSON.stringify(spec, null, 2);
  renderStrategyChips();
}

function collectSpecFromBuilder() {
  const indicators = [];
  $("indicators-container").querySelectorAll(".ind-row").forEach((row) => {
    const id = row.querySelector(".ind-id").value.trim();
    const type = row.querySelector(".ind-type").value;
    const period = parseInt(row.querySelector(".ind-period").value, 10);
    if (id && !Number.isNaN(period)) indicators.push({ id, type, period, source: "close" });
  });
  const collectRules = (cid) => {
    const out = [];
    $(cid).querySelectorAll(".rule-row").forEach((row) => {
      const left = row.querySelector(".rule-left").value;
      const operator = row.querySelector(".rule-op").value;
      const rawR = row.querySelector(".rule-right").value.trim();
      const num = Number(rawR);
      out.push({ left, operator, right: rawR !== "" && !Number.isNaN(num) ? num : rawR });
    });
    return out;
  };
  const slRaw = $("risk-sl").value.trim();
  const tpRaw = $("risk-tp").value.trim();
  return {
    id: state.currentSpec?.id || null,
    name: $("strat-name").value.trim() || "Custom Strategy",
    description: $("strat-desc").value.trim(),
    author: state.currentSpec?.author || "User",
    difficulty: state.currentSpec?.difficulty || "Beginner",
    indicators,
    entry_rules: { logic: $("entry-logic").value, conditions: collectRules("entry-rules-container") },
    exit_rules: { logic: $("exit-logic").value, conditions: collectRules("exit-rules-container") },
    risk: {
      allocation_pct: Math.min(100, Math.max(1, parseFloat($("risk-alloc").value) || 95)) / 100.0,
      stop_loss_pct: slRaw ? parseFloat(slRaw) / 100.0 : null,
      take_profit_pct: tpRaw ? parseFloat(tpRaw) / 100.0 : null,
    },
  };
}

function getActiveSpec() {
  if (!$("builder-json").classList.contains("hidden")) {
    return JSON.parse($("raw-json-editor").value);
  }
  return collectSpecFromBuilder();
}

// ---- 10,331-Company Directory, Preload & Datasets ----

async function searchCompanies(query = "") {
  const data = await api(`/api/companies?q=${encodeURIComponent(query)}&limit=150`);
  $("company-count-hint").textContent = `${data.total_count.toLocaleString()} Companies`;
  const sel = $("company-select");
  const prev = state.selectedCompany || sel.value;

  const opts = [`<option value="">-- Use Local / Uploaded CSV or Synthetic --</option>`];
  data.items.forEach((c) => {
    opts.push(`<option value="${escapeHtml(c.symbol)}">${escapeHtml(c.symbol)} &mdash; ${escapeHtml(c.name)}</option>`);
  });
  sel.innerHTML = opts.join("");

  if (prev && data.items.some((c) => c.symbol === prev)) {
    sel.value = prev;
  }
}

async function onCompanySelected(autoRun = true) {
  const sym = $("company-select").value;
  state.selectedCompany = sym || null;
  $("local-dataset-panel").classList.toggle("hidden", Boolean(sym));

  if (!sym) {
    $("company-preload-status").textContent = "Using Local CSV or Synthetic Dataset below.";
    $("company-preload-status").className = "preload-pill muted";
    return;
  }

  const range = $("cfg-range").value;
  $("company-preload-status").textContent = `Preloading real ${range} historical market data for ${sym}...`;
  $("company-preload-status").className = "preload-pill";
  showBanner(`Preloading ${sym} stock data (${range})...`, "info");

  try {
    const meta = await api(`/api/companies/${encodeURIComponent(sym)}/preload?range=${encodeURIComponent(range)}`, {
      method: "POST",
    });
    $("company-preload-status").textContent =
      `Ready: ${meta.symbol} (${meta.name}) | ${meta.bars_count} trading days (${meta.start} to ${meta.end}) | Latest: $${Number(meta.latest_price).toFixed(2)} [${meta.source}]`;
    $("company-preload-status").className = "preload-pill pos";

    if ($("bot-symbol")) $("bot-symbol").value = meta.symbol;
    if (autoRun) await runBacktest();
  } catch (err) {
    $("company-preload-status").textContent = `Could not preload ${sym}: ${err.message}`;
    $("company-preload-status").className = "preload-pill neg";
    showBanner(`Preload failed for ${sym}: ${err.message}`, "error");
  }
}

async function refreshDatasets() {
  const datasets = await api("/api/datasets");
  const prev = $("cfg-dataset").value;
  $("cfg-dataset").innerHTML = datasets
    .map((d) => `<option value="${escapeHtml(d.id)}">${escapeHtml(d.label)}</option>`)
    .join("");
  if (prev && datasets.some((d) => d.id === prev)) $("cfg-dataset").value = prev;
  toggleSyntheticFields();
}

function toggleSyntheticFields() {
  const isSyn = $("cfg-dataset").value === "synthetic";
  $("wrap-symbol").classList.toggle("hidden", !isSyn);
  $("wrap-days").classList.toggle("hidden", !isSyn);
}

async function uploadCsvFile() {
  const file = $("csv-file-input").files?.[0];
  if (!file) {
    showBanner("Choose a .csv file first to upload.", "error");
    return;
  }
  try {
    const csvText = await file.text();
    const res = await api("/api/datasets/upload", {
      method: "POST",
      body: JSON.stringify({ filename: file.name, csv_text: csvText }),
    });
    await refreshDatasets();
    $("company-select").value = "";
    state.selectedCompany = null;
    $("local-dataset-panel").classList.remove("hidden");
    $("cfg-dataset").value = res.id;
    toggleSyntheticFields();
    showBanner(`Uploaded ${res.id} (${res.bars_count} bars for ${res.symbol}).`, "ok");
    await runBacktest();
  } catch (err) {
    showBanner(`CSV upload failed: ${err.message}`, "error");
  }
}

// ---- Backtest Execution + Auto-Recalculate ----

function hasCompleteBuilderSpec() {
  try {
    const spec = getActiveSpec();
    if (!spec || !spec.entry_rules || !spec.entry_rules.conditions || !spec.entry_rules.conditions.length) {
      return false;
    }
    const allConds = [
      ...(spec.entry_rules.conditions || []),
      ...((spec.exit_rules && spec.exit_rules.conditions) || []),
    ];
    for (const c of allConds) {
      if (!c.left || c.right === "" || c.right === null || c.right === undefined) return false;
    }
    return true;
  } catch (_) {
    return false;
  }
}

function scheduleAutoBacktest(delayMs = 450) {
  clearTimeout(state.autoRunTimer);
  state.autoRunTimer = setTimeout(() => {
    if (state.activeListingId || hasCompleteBuilderSpec()) {
      runBacktest();
    }
  }, delayMs);
}

async function runBacktest() {
  const myToken = ++state.activeRunToken;
  const btn = $("btn-run-backtest");
  btn.textContent = "Recalculating...";
  $("kpi-grid").classList.add("is-loading");
  switchMainView("backtest");

  try {
    const payload = {
      company_symbol: state.selectedCompany,
      market_range: $("cfg-range").value,
      dataset: $("cfg-dataset").value,
      symbol: $("cfg-symbol").value.trim().toUpperCase() || "DEMO",
      days: parseInt($("cfg-days").value, 10) || 365,
      initial_capital: parseFloat($("cfg-capital").value) || 10000,
      commission_rate: (parseFloat($("cfg-commission").value) || 0) / 100.0,
      slippage_bps: parseFloat($("cfg-slippage").value) || 0,
      include_robustness: true,
      mc_simulations: 1000,
    };
    if (state.activeListingId) {
      payload.listing_id = state.activeListingId;
    } else {
      const spec = getActiveSpec();
      $("raw-json-editor").value = JSON.stringify(spec, null, 2);
      payload.strategy_spec = spec;
    }

    const targetLabel = state.selectedCompany || payload.dataset;
    showBanner(`Recalculating Backtest & Future Prediction on ${targetLabel}...`, "info");
    const { job_id } = await api("/api/backtests", { method: "POST", body: JSON.stringify(payload) });
    if (myToken !== state.activeRunToken) return;
    await pollJob(job_id, myToken);
  } catch (err) {
    if (myToken === state.activeRunToken) {
      showBanner(`Backtest error: ${err.message}`, "error");
    }
  } finally {
    if (myToken === state.activeRunToken) {
      btn.textContent = "Run Backtest";
      $("kpi-grid").classList.remove("is-loading");
    }
  }
}

async function pollJob(jobId, runToken) {
  for (let i = 0; i < 150; i++) {
    if (runToken !== state.activeRunToken) return;
    const job = await api(`/api/backtests/${encodeURIComponent(jobId)}`);
    if (runToken !== state.activeRunToken) return;
    if (job.status === "COMPLETED") {
      renderResult(job.result);
      showBanner(`Updated: ${job.strategy_name} on ${job.symbol}`, "ok");
      await refreshHistory();
      return;
    }
    if (job.status === "FAILED") {
      showBanner(`Backtest failed: ${job.error_message}`, "error");
      return;
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  if (runToken === state.activeRunToken) {
    showBanner("Backtest timed out.", "error");
  }
}

function renderResult(result) {
  state.lastResult = result;
  const m = result.metrics;
  $("price-chart-title").textContent = `${result.strategy_name} — ${result.symbol} Price, Volume & Trades`;
  $("kpi-equity").textContent = `$${m.final_equity.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  setSignedKpi("kpi-return", `${m.total_return_pct >= 0 ? "+" : ""}${m.total_return_pct.toFixed(2)}%`, m.total_return_pct);

  const bhRet = Number(m.buy_hold_return_pct ?? 0);
  const alpha = Number(m.alpha_vs_buy_hold_pct ?? (m.total_return_pct - bhRet));
  setSignedKpi("kpi-alpha", `${alpha >= 0 ? "+" : ""}${alpha.toFixed(2)}%`, alpha);
  setSignedKpi("kpi-bh", `${bhRet >= 0 ? "+" : ""}${bhRet.toFixed(2)}%`, bhRet);

  setSignedKpi("kpi-cagr", `${m.cagr_pct >= 0 ? "+" : ""}${m.cagr_pct.toFixed(2)}%`, m.cagr_pct);
  $("kpi-dd").textContent = `-${m.max_drawdown_pct.toFixed(2)}%`;
  $("kpi-dd").className = "kpi-val neg";
  $("kpi-sharpe").textContent = m.sharpe_ratio.toFixed(2);
  $("kpi-winrate").textContent = `${m.win_rate_pct.toFixed(1)}%`;
  $("kpi-pf").textContent = m.profit_factor === null ? "inf" : m.profit_factor.toFixed(2);
  $("kpi-trades").textContent = `${m.total_trades} ($${m.total_commissions.toFixed(0)} fees)`;

  renderRobustness(result.robustness);
  renderTvPriceChart(result);
  renderTvEquityChart(result);
  renderTradesTable(result.trades);
}

function renderRobustness(rob) {
  if (!rob) return;
  const badge = $("rob-grade-badge");
  badge.textContent = `${rob.health_grade} (${rob.health_score}/100)`;
  badge.className = `status-pill ${rob.health_grade === "Strong" ? "status-ok" : rob.health_grade === "Moderate" ? "status-warn" : "status-bad"}`;

  const profitPct = Number(rob.prob_positive_return_pct ?? 0);
  const lossPct = Number(rob.prob_loss_return_pct ?? Math.max(0, 100 - profitPct));
  $("pred-profit-pct").textContent = `${profitPct.toFixed(1)}%`;
  $("pred-loss-pct").textContent = `${lossPct.toFixed(1)}%`;
  $("prob-bar-profit").style.width = `${Math.max(0, Math.min(100, profitPct))}%`;
  $("prob-bar-loss").style.width = `${Math.max(0, Math.min(100, lossPct))}%`;
  $("rob-prediction-summary").textContent = rob.prediction_summary || "";

  $("rob-score").textContent = `${rob.health_score} / 100`;
  const medRet = Number(rob.expected_median_return_pct ?? 0);
  $("rob-prob").textContent = `${medRet >= 0 ? "+" : ""}${medRet.toFixed(1)}%`;
  $("rob-ruin").textContent = `${rob.prob_20pct_drawdown_pct.toFixed(1)}% (P95 DD: ${rob.p95_worst_drawdown_pct.toFixed(1)}%)`;
  $("rob-percentiles").textContent = `$${Math.round(rob.p5_final_equity).toLocaleString()} / $${Math.round(rob.p50_final_equity).toLocaleString()} / $${Math.round(rob.p95_final_equity).toLocaleString()}`;
  $("rob-oos").textContent = `${rob.in_sample_return_pct >= 0 ? "+" : ""}${rob.in_sample_return_pct.toFixed(1)}% vs ${rob.out_of_sample_return_pct >= 0 ? "+" : ""}${rob.out_of_sample_return_pct.toFixed(1)}%`;
  $("rob-wf").textContent = `${rob.walk_forward_consistency_pct.toFixed(0)}% profitable windows`;
  $("rob-disclaimer").textContent = rob.disclaimer;

  $("rob-warnings").innerHTML = (rob.warnings || [])
    .map((w) => `<div class="warn-item">${escapeHtml(w)}</div>`)
    .join("");

  drawMonteCarloChart(rob);
}

function setSignedKpi(id, text, num) {
  const el = $(id);
  el.textContent = text;
  el.className = `kpi-val ${num > 0 ? "pos" : num < 0 ? "neg" : ""}`;
}

function renderTradesTable(trades) {
  const tbody = $("trades-tbody");
  $("table-meta").textContent = `${trades.length} closed trades`;
  if (!trades.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="muted center">No closed trades during this period.</td></tr>`;
    return;
  }
  tbody.innerHTML = trades.map((t) => {
    const cls = t.net_pnl >= 0 ? "pos" : "neg";
    return `
      <tr>
        <td>${t.entry_time.slice(0, 10)}</td>
        <td>${t.exit_time.slice(0, 10)}</td>
        <td>$${t.entry_price.toFixed(2)}</td>
        <td>$${t.exit_price.toFixed(2)}</td>
        <td class="${cls}">${t.net_pnl >= 0 ? "+" : ""}$${t.net_pnl.toFixed(2)}</td>
        <td class="${cls}">${t.return_pct >= 0 ? "+" : ""}${t.return_pct.toFixed(2)}%</td>
        <td class="wrap-cell muted">${escapeHtml(t.explanation || t.exit_tag || "")}</td>
      </tr>
    `;
  }).join("");
}

async function refreshHistory() {
  const jobs = await api("/api/backtests?limit=15");
  const tbody = $("history-tbody");
  if (!jobs.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="muted center">No previous runs yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = "";
  jobs.forEach((j) => {
    const tr = document.createElement("tr");
    const ret = j.metrics ? `${j.metrics.total_return_pct >= 0 ? "+" : ""}${j.metrics.total_return_pct.toFixed(2)}%` : "—";
    const health = j.robustness ? `${j.robustness.health_grade} (${j.robustness.health_score})` : "—";
    const prob = j.robustness ? `${j.robustness.prob_positive_return_pct.toFixed(1)}%` : "—";
    const cnt = j.metrics ? j.metrics.total_trades : "—";
    tr.innerHTML = `
      <td>${escapeHtml(j.strategy_name)}</td>
      <td>${escapeHtml(j.symbol)}</td>
      <td>${ret}</td>
      <td>${health}</td>
      <td>${prob}</td>
      <td>${cnt}</td>
      <td>${j.created_at.slice(0, 16).replace("T", " ")}</td>
      <td><button class="btn btn-secondary btn-xs" type="button">View</button></td>
    `;
    tr.querySelector("button").onclick = async () => {
      const full = await api(`/api/backtests/${encodeURIComponent(j.job_id)}`);
      if (full.result) {
        renderResult(full.result);
        switchResultTab("trades");
      }
    };
    tbody.appendChild(tr);
  });
}

// ---- TradingView Lightweight Charts (Price + Volume + Buy/Sell & Equity vs Buy&Hold) ----

function toTvTime(isoStr) {
  return Math.floor(Date.parse(isoStr) / 1000);
}

function tvChartTheme(host, height) {
  return {
    width: Math.max(320, host.clientWidth || 760),
    height,
    layout: {
      background: { color: "#070d1b" },
      textColor: "#94a3b8",
      fontFamily: "Inter, -apple-system, sans-serif",
      fontSize: 11,
    },
    grid: {
      vertLines: { color: "rgba(30, 41, 59, 0.55)" },
      horzLines: { color: "rgba(30, 41, 59, 0.55)" },
    },
    crosshair: { mode: 1 },
    rightPriceScale: { borderColor: "rgba(148, 163, 184, 0.2)" },
    timeScale: {
      borderColor: "rgba(148, 163, 184, 0.2)",
      timeVisible: true,
      secondsVisible: false,
    },
  };
}

function renderTvPriceChart(result) {
  const host = $("price-chart-host");
  if (!window.LightweightCharts || !host) return;

  if (state.tvPriceChart) {
    state.tvPriceChart.remove();
    state.tvPriceChart = null;
  }

  const bars = result.bars || [];
  if (!bars.length) return;

  const chart = window.LightweightCharts.createChart(host, tvChartTheme(host, 340));
  state.tvPriceChart = chart;

  const candleSeries = chart.addCandlestickSeries({
    upColor: "#10b981",
    downColor: "#ef4444",
    borderUpColor: "#10b981",
    borderDownColor: "#ef4444",
    wickUpColor: "#10b981",
    wickDownColor: "#ef4444",
  });

  const volumeSeries = chart.addHistogramSeries({
    priceFormat: { type: "volume" },
    priceScaleId: "",
  });
  volumeSeries.priceScale().applyOptions({
    scaleMargins: { top: 0.82, bottom: 0 },
  });

  const seenTimes = new Set();
  const candleData = [];
  const volumeData = [];
  const timeMap = new Map();

  bars.forEach((b) => {
    let t = toTvTime(b.timestamp);
    while (seenTimes.has(t)) t += 1;
    seenTimes.add(t);
    timeMap.set(b.timestamp, t);
    candleData.push({ time: t, open: b.open, high: b.high, low: b.low, close: b.close });
    volumeData.push({
      time: t,
      value: b.volume || 0,
      color: b.close >= b.open ? "rgba(16, 185, 129, 0.26)" : "rgba(239, 68, 68, 0.26)",
    });
  });

  candleSeries.setData(candleData);
  volumeSeries.setData(volumeData);

  const markers = [];
  (result.fills || []).forEach((f) => {
    const t = timeMap.get(f.timestamp);
    if (t === undefined) return;
    const isBuy = f.side === "BUY";
    markers.push({
      time: t,
      position: isBuy ? "belowBar" : "aboveBar",
      color: isBuy ? "#22c55e" : "#f87171",
      shape: isBuy ? "arrowUp" : "arrowDown",
      text: `${isBuy ? "BUY" : "SELL"} $${f.fill_price.toFixed(2)}`,
    });
  });
  markers.sort((a, b) => a.time - b.time);
  candleSeries.setMarkers(markers);

  chart.subscribeCrosshairMove((param) => {
    if (!param || !param.time) return;
    const bar = param.seriesData.get(candleSeries);
    if (bar) {
      const dt = new Date(param.time * 1000).toISOString().slice(0, 10);
      $("price-hover-info").textContent =
        `${dt} | O: $${bar.open.toFixed(2)}  H: $${bar.high.toFixed(2)}  L: $${bar.low.toFixed(2)}  C: $${bar.close.toFixed(2)}`;
    }
  });

  chart.timeScale().fitContent();
}

function renderTvEquityChart(result) {
  const host = $("equity-chart-host");
  if (!window.LightweightCharts || !host) return;

  if (state.tvEquityChart) {
    state.tvEquityChart.remove();
    state.tvEquityChart = null;
  }

  const curve = result.equity_curve || [];
  if (!curve.length) return;

  const chart = window.LightweightCharts.createChart(host, tvChartTheme(host, 225));
  state.tvEquityChart = chart;

  const stratSeries = chart.addAreaSeries({
    lineColor: "#3b82f6",
    topColor: "rgba(59, 130, 246, 0.32)",
    bottomColor: "rgba(59, 130, 246, 0.02)",
    lineWidth: 2,
    title: "Strategy",
  });

  const bhSeries = chart.addLineSeries({
    color: "#94a3b8",
    lineWidth: 1.5,
    lineStyle: 2, // dashed
    title: "Buy & Hold",
  });

  const seen = new Set();
  const stratData = [];
  const bhData = [];
  const ddByTime = new Map();

  curve.forEach((pt) => {
    let t = toTvTime(pt.timestamp);
    while (seen.has(t)) t += 1;
    seen.add(t);
    stratData.push({ time: t, value: pt.equity });
    bhData.push({ time: t, value: pt.buy_hold_equity ?? pt.equity });
    ddByTime.set(t, pt.drawdown_pct);
  });

  stratSeries.setData(stratData);
  bhSeries.setData(bhData);

  chart.subscribeCrosshairMove((param) => {
    if (!param || !param.time) return;
    const sPt = param.seriesData.get(stratSeries);
    const bPt = param.seriesData.get(bhSeries);
    if (sPt) {
      const dt = new Date(param.time * 1000).toISOString().slice(0, 10);
      const dd = ddByTime.get(param.time) ?? 0;
      const bhStr = bPt ? ` | Buy & Hold: $${bPt.value.toFixed(2)}` : "";
      $("equity-hover-info").textContent =
        `${dt} | Strategy: $${sPt.value.toFixed(2)}${bhStr} | Drawdown: -${dd.toFixed(2)}%`;
    }
  });

  chart.timeScale().fitContent();
}

function resizeTvCharts() {
  if (state.tvPriceChart && $("price-chart-host").clientWidth > 0) {
    state.tvPriceChart.applyOptions({ width: $("price-chart-host").clientWidth });
  }
  if (state.tvEquityChart && $("equity-chart-host").clientWidth > 0) {
    state.tvEquityChart.applyOptions({ width: $("equity-chart-host").clientWidth });
  }
}

// ---- Monte Carlo Fan Chart (Canvas inside fixed canvas-box) ----

function setupCanvas(canvas, allowResize = true) {
  const dpr = window.devicePixelRatio || 1;
  const box = canvas.parentElement;
  const w = Math.max(300, Math.floor((box && box.clientWidth) || canvas.clientWidth || 600));
  const h = Math.max(120, Math.floor((box && box.clientHeight) || 190));

  if (allowResize || canvas.width === 0 || canvas.height === 0) {
    const targetW = Math.round(w * dpr);
    const targetH = Math.round(h * dpr);
    if (canvas.width !== targetW) canvas.width = targetW;
    if (canvas.height !== targetH) canvas.height = targetH;
  }

  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, w, h };
}

function drawMonteCarloChart(rob) {
  const canvas = $("mc-canvas");
  if (!rob || !rob.fan_chart || !rob.fan_chart.length) return;
  const { ctx, w, h } = setupCanvas(canvas, true);
  const fan = rob.fan_chart;

  const pad = { top: 12, right: 68, bottom: 18, left: 12 };
  const plotW = w - pad.left - pad.right;
  const plotH = h - pad.top - pad.bottom;

  let minV = Infinity;
  let maxV = -Infinity;
  fan.forEach((pt) => {
    if (pt.p5 < minV) minV = pt.p5;
    if (pt.p95 > maxV) maxV = pt.p95;
  });
  const span = Math.max(1, maxV - minV);
  minV -= span * 0.06;
  maxV += span * 0.06;

  const xFor = (i) => pad.left + (i / Math.max(1, fan.length - 1)) * plotW;
  const yFor = (v) => pad.top + ((maxV - v) / (maxV - minV)) * plotH;

  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = "#1e293b";
  ctx.fillStyle = "#64748b";
  ctx.font = "11px sans-serif";
  [minV, (minV + maxV) / 2, maxV].forEach((val) => {
    const y = yFor(val);
    ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(w - pad.right, y); ctx.stroke();
    ctx.fillText(`$${Math.round(val).toLocaleString()}`, w - pad.right + 6, y + 4);
  });

  ctx.beginPath();
  fan.forEach((pt, i) => (i === 0 ? ctx.moveTo(xFor(i), yFor(pt.p95)) : ctx.lineTo(xFor(i), yFor(pt.p95))));
  for (let i = fan.length - 1; i >= 0; i--) ctx.lineTo(xFor(i), yFor(fan[i].p5));
  ctx.closePath();
  ctx.fillStyle = "rgba(59, 130, 246, 0.14)";
  ctx.fill();

  ctx.beginPath();
  fan.forEach((pt, i) => (i === 0 ? ctx.moveTo(xFor(i), yFor(pt.p75)) : ctx.lineTo(xFor(i), yFor(pt.p75))));
  for (let i = fan.length - 1; i >= 0; i--) ctx.lineTo(xFor(i), yFor(fan[i].p25));
  ctx.closePath();
  ctx.fillStyle = "rgba(59, 130, 246, 0.28)";
  ctx.fill();

  ctx.beginPath();
  fan.forEach((pt, i) => (i === 0 ? ctx.moveTo(xFor(i), yFor(pt.p50)) : ctx.lineTo(xFor(i), yFor(pt.p50))));
  ctx.strokeStyle = "#10b981";
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.lineWidth = 1;
}

// ---- Marketplace & Learning Hub (Phase 4) ----

async function loadMarketplace() {
  const [listings, glossary] = await Promise.all([
    api("/api/marketplace"),
    api("/api/learning/glossary"),
  ]);

  const grid = $("marketplace-grid");
  grid.innerHTML = "";
  listings.forEach((item) => {
    const m = item.verified_metrics;
    const isProtected = item.visibility === "protected";
    const card = document.createElement("div");
    card.className = "mkt-card";
    card.innerHTML = `
      <div class="mkt-top">
        <div>
          <strong>${escapeHtml(item.strategy_name)}</strong>
          <div class="hint">by ${escapeHtml(item.creator)} &bull; ${item.clones_count} tests</div>
        </div>
        <div class="mkt-badges">
          <span class="badge badge-verified">Verified</span>
          <span class="badge ${isProtected ? "badge-protected" : ""}">${isProtected ? "Protected" : "Open Rules"}</span>
        </div>
      </div>
      <div class="hint">${escapeHtml(item.description || "")}</div>
      <div class="mkt-stats">
        <div><span>Return</span><strong class="${m.total_return_pct >= 0 ? "pos" : "neg"}">${m.total_return_pct >= 0 ? "+" : ""}${m.total_return_pct}%</strong></div>
        <div><span>Health</span><strong>${m.health_grade} (${m.health_score})</strong></div>
        <div><span>Profit Prob</span><strong>${m.prob_positive_return_pct}%</strong></div>
      </div>
      <div class="row-inline" style="justify-content: flex-end; margin-top:4px;">
        <button class="btn btn-secondary btn-xs btn-clone" type="button">${isProtected ? "Test Black-Box" : "Clone &amp; Edit"}</button>
      </div>
    `;
    card.querySelector(".btn-clone").onclick = async () => {
      const res = await api(`/api/marketplace/${encodeURIComponent(item.listing_id)}/clone`, { method: "POST" });
      if (res.visibility === "public" && res.saved_strategy) {
        loadSpecIntoBuilder(res.saved_strategy);
        await refreshSavedStrategies();
        switchMainView("backtest");
        showBanner(`Cloned "${res.strategy_name}" — recalculating backtest...`, "ok");
        await runBacktest();
      } else {
        state.activeListingId = item.listing_id;
        switchMainView("backtest");
        const notice = $("protected-notice");
        notice.textContent = `Testing Protected Black-Box Strategy: "${item.strategy_name}" (rules stay hidden; recalculating on your selected company & capital).`;
        notice.classList.remove("hidden");
        await runBacktest();
      }
    };
    grid.appendChild(card);
  });

  $("glossary-grid").innerHTML = glossary.map((g) => `
    <div class="gloss-card">
      <strong>${escapeHtml(g.term)}</strong>
      <div class="hint">${escapeHtml(g.meaning)}</div>
    </div>
  `).join("");
}

async function publishCurrentStrategy() {
  try {
    const spec = getActiveSpec();
    const creator = $("pub-creator").value.trim() || "Trader";
    const visibility = $("pub-visibility").value;
    showBanner("Verifying strategy on benchmark before publishing...", "info");
    await api("/api/marketplace/publish", {
      method: "POST",
      body: JSON.stringify({ spec, creator, visibility }),
    });
    await loadMarketplace();
    showBanner(`Published "${spec.name}" to Verified Marketplace!`, "ok");
  } catch (err) {
    showBanner(`Publish failed: ${err.message}`, "error");
  }
}

// ---- Phase 5: Automation Bots & Broker Vault ----

async function refreshAutomation() {
  const [health, bots, logs, creds] = await Promise.all([
    api("/api/health"),
    api("/api/automation/bots"),
    api("/api/automation/logs?limit=30"),
    api("/api/brokers/credentials"),
  ]);

  const killPill = $("kill-status-pill");
  if (health.kill_switch_active) {
    killPill.textContent = "KILL SWITCH ON";
    killPill.className = "status-pill status-bad";
  } else {
    killPill.textContent = "Guardrails Active";
    killPill.className = "status-pill status-ok";
  }

  $("cred-list-text").textContent = creds.length
    ? `Encrypted keys saved: ${creds.map((c) => `${c.broker_name} (${c.mode})`).join(", ")}`
    : "No broker credentials stored.";

  const tbody = $("bots-tbody");
  if (!bots.length) {
    tbody.innerHTML = `<tr><td colspan="10" class="muted center">No bots running yet.</td></tr>`;
  } else {
    tbody.innerHTML = "";
    bots.forEach((b) => {
      const tr = document.createElement("tr");
      const retCls = b.total_return_pct >= 0 ? "pos" : "neg";
      tr.innerHTML = `
        <td><strong>${escapeHtml(b.name)}</strong><div class="hint">${escapeHtml(b.symbol)} &bull; ${escapeHtml(b.strategy_name)}</div></td>
        <td>${escapeHtml(b.mode.toUpperCase())}</td>
        <td><span class="badge ${b.status === "RUNNING" ? "badge-verified" : "badge-protected"}">${escapeHtml(b.status)}</span></td>
        <td>${b.last_price ? `$${b.last_price.toFixed(2)}` : "&mdash;"}</td>
        <td>$${b.cash.toFixed(2)}</td>
        <td>${b.position_qty.toFixed(4)}</td>
        <td>$${b.equity.toFixed(2)}</td>
        <td class="${retCls}">${b.total_return_pct >= 0 ? "+" : ""}${b.total_return_pct.toFixed(2)}%</td>
        <td>${escapeHtml(b.last_signal)}</td>
        <td class="row-inline">
          <button class="btn btn-secondary btn-xs btn-tick1" type="button">+1 Tick</button>
          <button class="btn btn-secondary btn-xs btn-tick15" type="button">+15 Ticks</button>
          <button class="btn btn-ghost btn-xs btn-toggle" type="button">${b.status === "RUNNING" ? "Pause" : "Resume"}</button>
        </td>
      `;
      tr.querySelector(".btn-tick1").onclick = async () => {
        await api(`/api/automation/bots/${encodeURIComponent(b.bot_id)}/tick`, { method: "POST", body: JSON.stringify({ steps: 1 }) });
        refreshAutomation();
      };
      tr.querySelector(".btn-tick15").onclick = async () => {
        await api(`/api/automation/bots/${encodeURIComponent(b.bot_id)}/tick`, { method: "POST", body: JSON.stringify({ steps: 15 }) });
        refreshAutomation();
      };
      tr.querySelector(".btn-toggle").onclick = async () => {
        const action = b.status === "RUNNING" ? "pause" : "resume";
        try {
          await api(`/api/automation/bots/${encodeURIComponent(b.bot_id)}/${action}`, { method: "POST" });
          refreshAutomation();
        } catch (err) {
          showBanner(err.message, "error");
        }
      };
      tbody.appendChild(tr);
    });
  }

  const lbody = $("bot-logs-tbody");
  lbody.innerHTML = logs.length
    ? logs.map((l) => `
      <tr>
        <td>${l.created_at.slice(11, 19)}</td>
        <td>${escapeHtml(l.bot_id)}</td>
        <td><strong>${escapeHtml(l.level)}</strong></td>
        <td class="wrap-cell">${escapeHtml(l.message)}</td>
      </tr>
    `).join("")
    : `<tr><td colspan="4" class="muted center">No automation events yet.</td></tr>`;
}

async function createBot() {
  try {
    const payload = {
      name: $("bot-name").value.trim() || "Auto Bot",
      symbol: $("bot-symbol").value.trim().toUpperCase() || "DEMO",
      mode: $("bot-mode").value,
      initial_capital: parseFloat($("bot-capital").value) || 10000,
      max_daily_loss_pct: parseFloat($("bot-max-loss").value) || 5.0,
      max_position_pct: parseFloat($("bot-max-pos").value) || 95.0,
      strategy_spec: state.activeListingId ? null : getActiveSpec(),
      listing_id: state.activeListingId,
    };
    const bot = await api("/api/automation/bots", { method: "POST", body: JSON.stringify(payload) });
    showBanner(`Bot "${bot.name}" launched in ${bot.mode.toUpperCase()} mode.`, "ok");
    await refreshAutomation();
  } catch (err) {
    showBanner(`Bot launch failed: ${err.message}`, "error");
  }
}

async function saveCredentials() {
  try {
    const res = await api("/api/brokers/credentials", {
      method: "POST",
      body: JSON.stringify({
        broker_name: $("cred-broker").value,
        mode: $("cred-mode").value,
        api_key: $("cred-key").value.trim(),
        api_secret: $("cred-secret").value.trim(),
      }),
    });
    $("cred-key").value = "";
    $("cred-secret").value = "";
    showBanner(`Encrypted & saved ${res.broker_name} (${res.mode}) credentials.`, "ok");
    await refreshAutomation();
  } catch (err) {
    showBanner(`Credential save failed: ${err.message}`, "error");
  }
}

// ---- Saved Strategies & Event Listeners ----

async function refreshSavedStrategies() {
  const items = await api("/api/strategies");
  state.savedStrategies = items;
  const list = $("saved-strategies-list");
  if (!items.length) {
    list.innerHTML = `<li class="muted">No saved strategies yet.</li>`;
    return;
  }
  list.innerHTML = "";
  items.forEach((s) => {
    const li = document.createElement("li");
    li.className = "saved-item";
    li.innerHTML = `<button class="load-link" type="button">${escapeHtml(s.name)}</button><button class="btn btn-danger" type="button">&times;</button>`;
    li.querySelector(".load-link").onclick = () => {
      loadSpecIntoBuilder(s);
      showBanner(`Loaded "${s.name}" — recalculating...`, "info");
      runBacktest();
    };
    li.querySelector(".btn-danger").onclick = async () => {
      await api(`/api/strategies/${encodeURIComponent(s.id)}`, { method: "DELETE" });
      refreshSavedStrategies();
    };
    list.appendChild(li);
  });
}

async function saveCurrentStrategy() {
  try {
    const spec = getActiveSpec();
    if (spec.id && spec.id.startsWith("tpl_")) spec.id = null;
    const saved = await api("/api/strategies", { method: "POST", body: JSON.stringify(spec) });
    loadSpecIntoBuilder(saved);
    await refreshSavedStrategies();
    showBanner(`Saved strategy "${saved.name}".`, "ok");
  } catch (err) {
    showBanner(`Save failed: ${err.message}`, "error");
  }
}

function switchBuilderTab(tab) {
  const isVisual = tab === "visual";
  if (!isVisual) {
    try { $("raw-json-editor").value = JSON.stringify(collectSpecFromBuilder(), null, 2); } catch (_) {}
  }
  $("tab-visual").classList.toggle("active", isVisual);
  $("tab-json").classList.toggle("active", !isVisual);
  $("builder-visual").classList.toggle("hidden", !isVisual);
  $("builder-json").classList.toggle("hidden", isVisual);
}

function switchResultTab(tab) {
  const isTrades = tab === "trades";
  $("tab-trades").classList.toggle("active", isTrades);
  $("tab-history").classList.toggle("active", !isTrades);
  $("panel-trades").classList.toggle("hidden", !isTrades);
  $("panel-history").classList.toggle("hidden", isTrades);
}

function loadSelectedTemplateAndRun() {
  const tpl = state.templates.find((t) => t.id === $("template-select").value);
  if (tpl) {
    loadSpecIntoBuilder(JSON.parse(JSON.stringify(tpl)));
    showBanner(`Loaded template "${tpl.name}" — recalculating...`, "info");
    runBacktest();
  }
}

async function init() {
  const [templates] = await Promise.all([
    api("/api/templates"),
    searchCompanies(""),
    refreshDatasets(),
    refreshSavedStrategies(),
    refreshHistory(),
  ]);
  state.templates = templates;
  $("template-select").innerHTML = templates
    .map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)} (${escapeHtml(t.difficulty)})</option>`)
    .join("");
  if (templates.length) loadSpecIntoBuilder(templates[0]);
}

$("nav-backtest").onclick = () => switchMainView("backtest");
$("nav-marketplace").onclick = () => switchMainView("marketplace");
$("nav-automation").onclick = () => switchMainView("automation");

$("company-search").oninput = () => {
  clearTimeout(state.searchTimer);
  state.searchTimer = setTimeout(() => {
    searchCompanies($("company-search").value).catch(() => {});
  }, 180);
};
$("company-select").onchange = () => onCompanySelected(true);
$("cfg-range").onchange = () => {
  if (state.selectedCompany) onCompanySelected(true);
};

$("cfg-dataset").onchange = () => { toggleSyntheticFields(); scheduleAutoBacktest(100); };
$("cfg-capital").onchange = () => scheduleAutoBacktest(250);
$("cfg-commission").onchange = () => scheduleAutoBacktest(250);
$("cfg-slippage").onchange = () => scheduleAutoBacktest(250);
$("cfg-days").onchange = () => scheduleAutoBacktest(350);
$("cfg-symbol").onchange = () => scheduleAutoBacktest(350);
$("btn-upload-csv").onclick = uploadCsvFile;

$("template-select").onchange = loadSelectedTemplateAndRun;
$("btn-load-template").onclick = loadSelectedTemplateAndRun;
$("builder-visual").addEventListener("change", (ev) => {
  if (ev.target && ev.target.id !== "strat-name" && ev.target.id !== "strat-desc") {
    scheduleAutoBacktest(350);
  }
});
$("btn-add-indicator").onclick = () => {
  renderIndicatorRow({ id: `ind_${$("indicators-container").children.length + 1}`, type: "SMA", period: 20 });
  refreshRuleOperandDropdowns();
  scheduleAutoBacktest(450);
};
$("btn-add-entry").onclick = () => renderRuleRow("entry-rules-container", { left: "price.close", operator: ">", right: "" });
$("btn-add-exit").onclick = () => renderRuleRow("exit-rules-container", { left: "price.close", operator: "<", right: "" });

$("tab-visual").onclick = () => switchBuilderTab("visual");
$("tab-json").onclick = () => switchBuilderTab("json");
$("btn-apply-json").onclick = () => {
  try {
    loadSpecIntoBuilder(JSON.parse($("raw-json-editor").value));
    switchBuilderTab("visual");
    hideBanner();
    runBacktest();
  } catch (err) {
    showBanner(`Invalid JSON: ${err.message}`, "error");
  }
};

$("tab-trades").onclick = () => switchResultTab("trades");
$("tab-history").onclick = () => switchResultTab("history");
$("btn-save-strategy").onclick = saveCurrentStrategy;
$("btn-run-backtest").onclick = runBacktest;
$("btn-reset-zoom").onclick = () => {
  if (state.tvPriceChart) state.tvPriceChart.timeScale().fitContent();
  if (state.tvEquityChart) state.tvEquityChart.timeScale().fitContent();
};
$("btn-publish-current").onclick = publishCurrentStrategy;
$("btn-create-bot").onclick = createBot;
$("btn-save-cred").onclick = saveCredentials;
$("btn-refresh-logs").onclick = refreshAutomation;

$("btn-kill-switch").onclick = async () => {
  const res = await api("/api/automation/kill-switch", { method: "POST" });
  showBanner(`EMERGENCY KILL SWITCH ACTIVATED — halted ${res.halted_bots} running bot(s).`, "error");
  refreshAutomation();
};

$("btn-reset-kill").onclick = async () => {
  await api("/api/automation/reset-kill-switch", { method: "POST" });
  showBanner("Global Kill Switch reset.", "info");
  refreshAutomation();
};

window.addEventListener("resize", () => {
  resizeTvCharts();
  if (state.lastResult) drawMonteCarloChart(state.lastResult.robustness);
});

init().catch((err) => showBanner(`Initialization failed: ${err.message}`, "error"));
