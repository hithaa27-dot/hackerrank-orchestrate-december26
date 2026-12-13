"use strict";

const state = {
  page: "dashboard",
  health: null,
  requests: [],
  decisions: [],
  selectedRequestId: "",
  selectedDecisionId: "",
  gallery: null,
  galleryLoading: false,
  galleryError: "",
  galleryCaseId: "",
  gallerySearch: "",
  galleryCampaign: "",
  galleryPlatform: "",
  galleryFormat: "",
  creativeCompareIds: new Set(),
  decision: null,
  evidence: null,
  reasoning: null,
  analysis: null,
  requestSearch: "",
  evidenceSearch: "",
  requestPage: 0,
  batchIds: new Set(),
  batchResult: null,
  submitting: false,
  loading: true,
  loadError: "",
  notice: null,
  assistantOpen: false,
  detailVersion: 0,
};

const PAGE_META = {
  dashboard: {
    title: "Here’s the signal.",
    subtitle: "A live view of requests, decisions and evidence from your merAkI engine.",
    eyebrow: "YOUR SIGNAL, MADE CLEAR",
  },
  requests: {
    title: "Choose what to look into.",
    subtitle: "Select a real request from the supplied campaign set, then run the intelligence workflow.",
    eyebrow: "REQUEST WORKSPACE",
  },
  intelligence: {
    title: "See what the evidence says.",
    subtitle: "Review measured metrics, completed comparisons and creative signals for the selected decision.",
    eyebrow: "CAMPAIGN INTELLIGENCE",
  },
  creatives: {
    title: "Meet the actual creative.",
    subtitle: "Inspect supplied ad assets and compare them against cutoff-aware campaign evidence.",
    eyebrow: "AD CREATIVE GALLERY",
  },
  decision: {
    title: "A recommendation with its reasoning.",
    subtitle: "Every allocation, constraint and unallocated dollar comes from the deterministic engine.",
    eyebrow: "DECISION WORKSPACE",
  },
  evidence: {
    title: "Follow every claim to its source.",
    subtitle: "Inspect retrieved records, evidence quality, missing information and limitations.",
    eyebrow: "EVIDENCE EXPLORER",
  },
  evaluation: {
    title: "Check the run, not just the result.",
    subtitle: "Review validation, reconciliation and processing statistics from a real batch run.",
    eyebrow: "EVALUATION",
  },
};

const pageContent = document.getElementById("pageContent");
const globalMessage = document.getElementById("globalMessage");
const apiStatus = document.getElementById("apiStatus");
const apiDot = document.getElementById("apiDot");

class APIError extends Error {
  constructor(message, status, body) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function displayText(value, fallback = "Not available") {
  return value === null || value === undefined || value === "" ? fallback : String(value);
}

function money(value) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "Not available";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 2,
  }).format(parsed);
}

function number(value, digits = 0) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "Not available";
  return new Intl.NumberFormat("en-US", {
    maximumFractionDigits: digits,
  }).format(parsed);
}

function safePercent(numerator, denominator) {
  const top = Number(numerator);
  const bottom = Number(denominator);
  if (!Number.isFinite(top) || !Number.isFinite(bottom) || bottom <= 0) return null;
  return Math.min(100, Math.max(0, (top / bottom) * 100));
}

function fmtDate(value) {
  if (!value) return "No deadline";
  const parsed = new Date(`${value}T00:00:00`);
  return Number.isNaN(parsed.getTime())
    ? String(value)
    : new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric" }).format(parsed);
}

function objectiveLabel(value) {
  return ({
    cost_per_outcome: "Cost per outcome",
    max_confirmed_outcomes: "Confirmed outcomes",
    net_value: "Net value",
  })[value] || displayText(value);
}

function statusPill(status, label = status) {
  const normalized = String(status || "").toLowerCase();
  const cls = normalized === "confirmed" || normalized === "eligible" || normalized === "passed"
    ? "is-green"
    : normalized === "unavailable" || normalized === "pending" || normalized === "unknown"
      ? "is-muted"
      : normalized === "error" || normalized === "ineligible" || normalized === "failed"
        ? "is-red"
        : "";
  return `<span class="pill ${cls}">${escapeHTML(displayText(label, "Unknown"))}</span>`;
}

function showNotice(message, type = "info") {
  state.notice = { message, type };
  globalMessage.textContent = message;
  globalMessage.hidden = false;
  globalMessage.className = `global-message${type === "error" ? " is-error" : type === "success" ? " is-success" : ""}`;
}

function clearNotice() {
  state.notice = null;
  globalMessage.hidden = true;
  globalMessage.textContent = "";
  globalMessage.className = "global-message";
}

async function api(path, options = {}) {
  const headers = { Accept: "application/json", ...(options.headers || {}) };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(path, {
      ...options,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new APIError("The merAkI API could not be reached. Confirm that the local server is running.", 0, null);
  }
  let body;
  try {
    body = await response.json();
  } catch {
    throw new APIError(`The API returned an unreadable response (${response.status}).`, response.status, null);
  }
  if (!response.ok) {
    const error = body?.error;
    throw new APIError(error?.message || `The API request failed (${response.status}).`, response.status, body);
  }
  return body;
}

function selectedRequest() {
  return state.requests.find((item) => item.case_id === state.selectedRequestId) || null;
}

function selectedDecisionSummary() {
  return state.decisions.find((item) => item.case_id === state.selectedDecisionId) || null;
}

function currentBudget() {
  return state.decision?.decision?.budget || selectedDecisionSummary()?.decision?.budget || null;
}

function currentValidation() {
  return state.decision?.decision?.validation || selectedDecisionSummary()?.decision?.validation || null;
}

function setPage(page) {
  if (!PAGE_META[page]) return;
  state.page = page;
  clearNotice();
  render();
  if (page === "creatives" && !state.gallery && !state.galleryLoading) {
    state.galleryCaseId ||= state.selectedRequestId;
    loadCreativeGallery();
  }
}

async function loadWorkspace() {
  state.loading = true;
  state.loadError = "";
  render();
  try {
    const [health, requestData, decisionData] = await Promise.all([
      api("/health").catch((error) => ({
        ...(error.body || {}),
        status: error.body?.status || "unavailable",
        message: error.message,
      })),
      api("/requests"),
      api("/decisions"),
    ]);
    state.health = health;
    state.requests = Array.isArray(requestData.requests) ? requestData.requests : [];
    state.decisions = Array.isArray(decisionData.decisions) ? decisionData.decisions : [];
    state.selectedRequestId ||= state.requests[0]?.case_id || "";
    if (!state.selectedDecisionId && state.decisions.length) {
      state.selectedDecisionId = state.decisions[state.decisions.length - 1].case_id;
    }
    if (state.selectedDecisionId) await loadDecision(state.selectedDecisionId, false);
    if (health.status !== "ready") {
      showNotice(health.message || "The local dataset health check is not ready.", "error");
    }
  } catch (error) {
    state.loadError = error.message || "Unable to load the workspace.";
    state.health = { status: "unavailable" };
  } finally {
    state.loading = false;
    updateAPIStatus();
    render();
  }
}

function updateAPIStatus() {
  const ready = state.health?.status === "ready";
  const failed = !state.health || state.health.status === "unavailable";
  apiDot.className = `status-dot ${ready ? "is-ready" : failed ? "is-error" : "is-pending"}`;
  apiStatus.textContent = ready ? "Engine connected" : failed ? "Engine unavailable" : "Dataset needs attention";
}

async function loadDecision(caseId, redraw = true) {
  if (!caseId) return;
  const version = ++state.detailVersion;
  state.selectedDecisionId = caseId;
  const [decision, evidence, reasoning, analysis] = await Promise.all([
    api(`/decisions/${encodeURIComponent(caseId)}`),
    api(`/decisions/${encodeURIComponent(caseId)}/evidence`),
    api(`/decisions/${encodeURIComponent(caseId)}/reasoning`),
    api(`/decisions/${encodeURIComponent(caseId)}/analysis`),
  ]);
  if (version !== state.detailVersion) return;
  state.decision = decision;
  state.evidence = evidence;
  state.reasoning = reasoning;
  state.analysis = analysis;
  state.selectedRequestId = caseId;
  if (redraw) render();
}

function setHeading() {
  const meta = PAGE_META[state.page] || PAGE_META.dashboard;
  document.getElementById("viewTitle").textContent = meta.title;
  document.getElementById("viewSubtitle").textContent = meta.subtitle;
  document.getElementById("viewEyebrow").textContent = meta.eyebrow;
  document.getElementById("topbarSection").textContent = ({
    dashboard: "Overview",
    requests: "Requests",
    intelligence: "Intelligence",
    creatives: "Creative gallery",
    decision: "Decision",
    evidence: "Evidence",
    evaluation: "Evaluation",
  })[state.page];
  document.querySelectorAll(".nav-item").forEach((item) => {
    item.classList.toggle("is-active", item.dataset.page === state.page);
    if (item.dataset.page === state.page) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
  document.getElementById("footerAsOf").textContent = state.decision?.decision?.request?.as_of
    ? `Evidence cutoff · ${fmtDate(state.decision.decision.request.as_of)}`
    : "Live workspace";
}

function render() {
  setHeading();
  if (state.loading) {
    pageContent.innerHTML = '<div class="loading-panel"><span class="spinner"></span><span>Loading campaign intelligence…</span></div>';
    return;
  }
  if (state.loadError) {
    pageContent.innerHTML = `<div class="error-state"><span class="empty-icon">!</span><h3>Couldn’t connect to merAkI</h3><p>${escapeHTML(state.loadError)}</p><button class="primary-button" data-action="refresh">Try again</button></div>`;
    return;
  }
  const renderers = {
    dashboard: renderDashboard,
    requests: renderRequests,
    intelligence: renderIntelligence,
    creatives: renderCreativeGallery,
    decision: renderDecision,
    evidence: renderEvidence,
    evaluation: renderEvaluation,
  };
  pageContent.innerHTML = renderers[state.page]();
  syncAssistantContext();
}

function renderDashboard() {
  const count = state.requests.length;
  const decisions = state.decisions;
  const totalBudget = decisions.reduce((sum, item) => sum + Number(item.decision?.budget?.request_budget_usd || 0), 0);
  const allocated = decisions.reduce((sum, item) => sum + Number(item.decision?.budget?.allocated_budget_usd || 0), 0);
  const unallocated = decisions.reduce((sum, item) => sum + Number(item.decision?.budget?.unallocated_budget_usd || 0), 0);
  const utilization = safePercent(allocated, totalBudget);
  const campaigns = new Set(state.requests.map((item) => item.campaign_id)).size;
  const confirmedCohorts = decisions.reduce((sum, item) => sum + Number(item.decision?.metric_summary?.confirmed_primary_cohorts || 0), 0);
  const hasDecisions = decisions.length > 0;
  const recent = [...decisions].reverse().slice(0, 5);
  const budgetBar = safePercent(allocated, totalBudget) || 0;
  return `
    <section class="hero-card">
      <div class="hero-copy">
        <div class="hero-kicker">${state.health?.status === "ready" ? "ENGINE CONNECTED" : "CHECK DATASET CONNECTION"}</div>
        <h2>Make the next budget move with a clearer view of the evidence.</h2>
        <p>Explore the supplied requests, run the real intelligence workflow and inspect every recommendation against its sources.</p>
        <button class="primary-button" data-page="requests">Open request workspace <span aria-hidden="true">→</span></button>
      </div>
      <div class="hero-visual" aria-hidden="true">
        <div class="signal-card">
          <div class="signal-card-top"><span>THE MERAKI METHOD</span><span>✦</span></div>
          <strong>From signal to next move</strong>
          <div class="signal-steps"><span>Evidence</span><i>→</i><span>Insight</span><i>→</i><span>Decision</span></div>
        </div>
      </div>
    </section>
    <section class="metric-grid" aria-label="Workspace overview">
      ${dashboardMetric("Request pool", number(count), "Real requests available to analyze", "R")}
      ${dashboardMetric("Campaigns", number(campaigns), "Distinct campaigns in the request set", "C")}
      ${dashboardMetric("Decisions", number(decisions.length), "Validated decisions in this server session", "D", true)}
      ${dashboardMetric("Confirmed primary cohorts", hasDecisions ? number(confirmedCohorts) : "—", hasDecisions ? "From analyzed decision metrics" : "No analyzed metric records yet", "M")}
    </section>
    <div class="section-heading">
      <div><h2>Budget overview</h2><p>Totals across decisions held by this API process.</p></div>
      <button class="text-link" data-page="evaluation">View evaluation</button>
    </div>
    <section class="dashboard-grid">
      <article class="panel">
        <div class="panel-heading"><div><h3>Budget utilization</h3><p>Recommended allocations versus request budgets</p></div><span class="pill is-butter">${utilization === null ? "No decisions yet" : `${number(utilization, 1)}% allocated`}</span></div>
        <div class="budget-overview">
          <div class="budget-number"><strong>${hasDecisions ? money(allocated) : "—"}</strong><span>${hasDecisions ? `recommended of ${money(totalBudget)}` : "No decision data yet"}</span></div>
          <progress class="progress-meter" aria-label="Budget utilization" value="${budgetBar}" max="100">${number(budgetBar, 1)}%</progress>
          ${hasDecisions ? `<div class="budget-legend"><span><i class="legend-dot"></i>${money(allocated)} allocated</span><span><i class="legend-dot is-unallocated"></i>${money(unallocated)} unallocated</span></div>` : ""}
        </div>
        ${decisions.length ? "" : '<div class="empty-inline">No decisions are stored yet. Analyze a request to populate these figures with engine results.</div>'}
      </article>
      <article class="panel">
        <div class="panel-heading"><div><h3>Recent decisions</h3><p>Created in the current API session</p></div><button class="text-link" data-page="decision">Open decision</button></div>
        ${recent.length ? `<div class="mini-list">${recent.map((item) => `
          <button class="mini-row row-select" data-action="open-decision" data-case-id="${escapeHTML(item.case_id)}">
            <span class="mini-row-main"><strong>${escapeHTML(item.case_id)}</strong><span>${escapeHTML(item.campaign_id)} · ${objectiveLabel(item.decision?.request?.objective)}</span></span>
            <span class="mini-row-value"><strong>${money(item.decision?.budget?.allocated_budget_usd)}</strong><span>allocated</span></span>
          </button>`).join("")}</div>` : '<div class="empty-inline">Your completed decisions will appear here. Results are not persisted after the server stops.</div>'}
      </article>
    </section>
    <div class="section-heading"><div><h2>How the workspace is grounded</h2><p>Only completed engine results are counted in these summaries.</p></div></div>
    <section class="two-column">
      <article class="panel"><div class="panel-heading"><div><h3>Campaign performance</h3><p>Confirmed metric availability from the analyzed set</p></div><span class="tiny-icon">↗</span></div><div class="budget-number"><strong>${hasDecisions ? number(confirmedCohorts) : "—"}</strong><span>${hasDecisions ? "confirmed primary metric cohorts" : "No analyzed metric records yet"}</span></div><div class="confidence-note">Missing, pending and partial-window results remain labeled as such in the Intelligence workspace; they are not treated as measured zero.</div></article>
      <article class="panel"><div class="panel-heading"><div><h3>Evidence posture</h3><p>Traceable by design</p></div><span class="tiny-icon is-butter">✦</span></div><p class="empty-inline">Every decision links back to retrieved evidence, validation findings and the campaign’s reporting cutoff.</p><button class="secondary-button" data-page="evidence">Explore evidence</button></article>
    </section>`;
}

function dashboardMetric(label, value, note, icon, butter = false) {
  return `<article class="metric-card"><div class="metric-card-label"><span>${escapeHTML(label)}</span><i class="tiny-icon ${butter ? "is-butter" : ""}">${escapeHTML(icon)}</i></div><strong class="metric-card-value">${escapeHTML(value)}</strong><div class="metric-card-note">${escapeHTML(note)}</div></article>`;
}

function renderRequests() {
  const search = state.requestSearch.trim().toLowerCase();
  const filtered = state.requests.filter((item) => [
    item.case_id, item.campaign_id, item.question, item.objective, item.success_event,
  ].some((value) => String(value || "").toLowerCase().includes(search)));
  const pageSize = 10;
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  state.requestPage = Math.min(state.requestPage, pageCount - 1);
  const start = state.requestPage * pageSize;
  const shown = filtered.slice(start, start + pageSize);
  const decisionsById = new Map(state.decisions.map((item) => [item.case_id, item]));
  const request = selectedRequest();
  const batchCount = state.batchIds.size;
  return `
    <div class="workspace-layout">
      <section class="panel">
        <div class="panel-heading"><div><h3>Marketing requests</h3><p>${number(filtered.length)} matching records · loaded from the actual request dataset</p></div><span class="pill">${number(state.requests.length)} total</span></div>
        <div class="toolbar"><label class="search-wrap"><span class="sr-only">Search requests</span><input class="search-field" id="requestSearch" type="search" value="${escapeHTML(state.requestSearch)}" placeholder="Search case, campaign or objective"></label></div>
        <div class="table-wrap">
          ${shown.length ? `<table class="data-table"><thead><tr><th>Request</th><th>Objective</th><th>Budget</th><th>As of</th><th>State</th></tr></thead><tbody>${shown.map((item) => {
            const existing = decisionsById.get(item.case_id);
            return `<tr>
              <td class="cell-main"><div class="row-select"><input class="row-check" type="checkbox" aria-label="Select ${escapeHTML(item.case_id)} for batch" data-case-check="${escapeHTML(item.case_id)}" ${state.batchIds.has(item.case_id) ? "checked" : ""} ${existing ? "disabled" : ""}><button class="row-select" data-action="select-request" data-case-id="${escapeHTML(item.case_id)}"><span><strong class="case-id">${escapeHTML(item.case_id)}</strong><small>${escapeHTML(item.campaign_id)}</small></span></button></div></td>
              <td>${escapeHTML(objectiveLabel(item.objective))}</td>
              <td>${money(item.budget_usd)}</td>
              <td>${fmtDate(item.as_of)}</td>
              <td>${existing ? statusPill(existing.decision?.validation?.passed ? "passed" : "failed", "Analyzed") : statusPill("pending", "Ready")}</td>
            </tr>`;
          }).join("")}</tbody></table>` : '<div class="empty-inline">No requests match that search.</div>'}
        </div>
        <div class="pagination"><span>Showing ${filtered.length ? number(start + 1) : 0}–${number(Math.min(start + pageSize, filtered.length))} of ${number(filtered.length)}</span><div class="pagination-controls"><button data-action="request-page" data-page-number="${state.requestPage - 1}" ${state.requestPage <= 0 ? "disabled" : ""} aria-label="Previous page">‹</button><button data-action="request-page" data-page-number="${state.requestPage + 1}" ${state.requestPage >= pageCount - 1 ? "disabled" : ""} aria-label="Next page">›</button></div></div>
        <div class="batch-toolbar"><span>${batchCount} selected for batch · up to 25 at a time</span><div class="form-actions"><button class="quiet-button" data-action="clear-batch" ${batchCount ? "" : "disabled"}>Clear</button><button class="secondary-button" data-action="run-batch" ${batchCount && batchCount <= 25 && !state.submitting ? "" : "disabled"}>${state.submitting ? '<span class="spinner"></span> Running batch' : "Run selected batch"}</button></div></div>
      </section>
      ${request ? renderRequestDetails(request) : '<div class="empty-state"><span class="empty-icon">⌕</span><h3>Select a request</h3><p>Choose a row to inspect its objective, cutoff, success event and protected metric before running analysis.</p></div>'}
    </div>`;
}

function renderRequestDetails(request) {
  const existing = state.decisions.some((item) => item.case_id === request.case_id);
  return `<aside class="selected-request">
    <div class="selected-request-head"><span class="pill is-butter">${escapeHTML(objectiveLabel(request.objective))}</span><h3>${escapeHTML(request.case_id)}</h3><p>${escapeHTML(request.campaign_id)}</p></div>
    <div class="selected-request-body">
      <div class="detail-pair">
        <div class="detail-field"><span>Available budget</span><strong>${money(request.budget_usd)}</strong></div>
        <div class="detail-field"><span>Evidence cutoff</span><strong>${fmtDate(request.as_of)}</strong></div>
        <div class="detail-field"><span>Success event</span><strong>${escapeHTML(request.success_event)}</strong></div>
        <div class="detail-field"><span>Deadline</span><strong>${fmtDate(request.decision_deadline)}</strong></div>
      </div>
      <div class="detail-field"><span>Protected metric</span><strong>${escapeHTML(request.secondary_metric)} ${escapeHTML(request.secondary_operator)} ${escapeHTML(request.secondary_limit_pct)}%</strong></div>
      <div class="detail-field"><span>Client question</span><div class="request-question">${escapeHTML(request.question)}</div></div>
      <label class="checkbox-row"><input id="questionReviewed" type="checkbox"><span>I reviewed the free-text request. The engine will still require explicit quote and evidence inputs before allocating budget.</span></label>
      <div class="form-actions"><button class="primary-button" data-action="analyze-request" ${state.submitting || existing ? "disabled" : ""}>${state.submitting ? '<span class="spinner"></span> Analyzing' : "Start analysis"}</button>${existing ? `<button class="secondary-button" data-action="open-decision" data-case-id="${escapeHTML(request.case_id)}">Open saved decision</button>` : ""}</div>
      ${existing ? '<div class="confidence-note">This request already has a decision in the current server session; duplicate submissions are not overwritten.</div>' : '<div class="confidence-note">No economic assumptions or future placement prices are inferred from the request text. Unallocated funds are preserved when safe allocation evidence is missing.</div>'}
    </div>
  </aside>`;
}

function renderDecision() {
  const summary = selectedDecisionSummary();
  const budget = currentBudget();
  if (!summary || !budget) return emptyDecisionState("Analyze a request to see its decision, allocation and constraint checks.");
  const validation = currentValidation();
  const allocations = Array.isArray(budget.allocations) ? budget.allocations : [];
  const constraints = Array.isArray(budget.constraints) ? budget.constraints : [];
  const statements = state.reasoning?.statements || [];
  const errors = validation?.findings?.filter((item) => item.severity === "error") || [];
  const allocated = Number(budget.allocated_budget_usd || 0);
  const total = Number(budget.request_budget_usd || 0);
  const pct = safePercent(allocated, total) || 0;
  return `
    <section class="decision-hero">
      <div><span class="pill ${validation?.passed ? "is-green" : "is-red"}">${validation?.passed ? "Validation passed" : "Validation needs attention"}</span><h2>${escapeHTML(summary.case_id)} <span class="crumb-separator">/</span> ${escapeHTML(summary.campaign_id)}</h2><p>${escapeHTML(objectiveLabel(summary.decision?.request?.objective))} · cutoff ${fmtDate(summary.decision?.request?.as_of)}</p></div>
      <div class="decision-amount"><strong>${money(budget.unallocated_budget_usd)}</strong><span>preserved as unallocated</span></div>
    </section>
    <section class="metric-grid">
      ${dashboardMetric("Requested budget", money(budget.request_budget_usd), "From the marketing request", "B")}
      ${dashboardMetric("Recommended", money(budget.allocated_budget_usd), `${number(pct,1)}% of request budget`, "↗", true)}
      ${dashboardMetric("Permitted spend", money(budget.permitted_spend_usd), "After applicable budget limits", "P")}
      ${dashboardMetric("Constraint checks", number(constraints.length), `${number(errors.length)} validation errors`, "✓")}
    </section>
    <section class="dashboard-grid">
      <article class="panel"><div class="panel-heading"><div><h3>Recommended allocation</h3><p>Recommendation is separate from historical spend</p></div>${statusPill(validation?.passed ? "passed" : "failed", validation?.passed ? "Validated" : "Review")}</div>
        ${allocations.length ? `<div class="allocation-list">${allocations.map((item) => `<div class="allocation-row"><div><h4>${escapeHTML(item.ad_id)} <span class="crumb-separator">·</span> ${escapeHTML(item.scope_id)}</h4><p>${escapeHTML(item.explanation)}<br>Historical spend: ${money(item.historical_spend_usd)} · Evidence: ${escapeHTML((item.evidence_refs || []).join(", ") || "Not available")}</p></div><strong>${money(item.recommended_amount_usd)}</strong></div>`).join("")}</div>` : '<div class="empty-inline">No allocation was supported for this request. The engine preserves the budget rather than inventing performance certainty.</div>'}
        <div class="subsection-label">Budget reconciliation</div><div class="budget-number"><strong>${money(budget.allocated_budget_usd)} + ${money(budget.unallocated_budget_usd)}</strong><span>permitted ${money(budget.permitted_spend_usd)}</span></div>
        <progress class="progress-meter progress-spaced" aria-label="Recommended share of request budget" value="${pct}" max="100">${number(pct, 1)}%</progress>
      </article>
      <article class="panel"><div class="panel-heading"><div><h3>Constraints applied</h3><p>Why more budget may not be allocated</p></div><span class="pill">${number(constraints.length)} recorded</span></div>
        ${constraints.length ? `<div class="constraint-list">${constraints.map((item) => `<div class="constraint-row"><div class="statement-meta">${statusPill(item.code, item.code.replaceAll("_", " "))}${item.ad_id ? `<span class="pill">${escapeHTML(item.ad_id)}</span>` : ""}${item.scope_id ? `<span class="pill">${escapeHTML(item.scope_id)}</span>` : ""}</div><p>${escapeHTML(item.message)}</p>${item.limit_usd !== null && item.limit_usd !== undefined ? `<p>Limit ${money(item.limit_usd)}${item.requested_usd !== null && item.requested_usd !== undefined ? ` · considered ${money(item.requested_usd)}` : ""}</p>` : ""}${renderCitations(item.evidence_refs)}</div>`).join("")}</div>` : '<div class="empty-inline">The engine returned no optimizer constraints for this decision.</div>'}
      </article>
    </section>
    <section class="panel panel-spaced"><div class="panel-heading"><div><h3>Why this decision</h3><p>Claims are categorized by the backend and linked to their provenance</p></div></div>
      ${statements.length ? `<div class="statement-list">${statements.map((item) => `<div class="statement-row"><div class="statement-meta">${statusPill(item.category, item.category.replaceAll("_", " "))}</div><p>${escapeHTML(item.text)}</p>${renderCitations(item.evidence_refs)}</div>`).join("")}</div>` : '<div class="empty-inline">No reasoning statements are available for this decision.</div>'}
    </section>`;
}

function emptyDecisionState(message) {
  return `<div class="empty-state"><span class="empty-icon">✓</span><h3>No decision selected</h3><p>${escapeHTML(message)}</p><button class="primary-button" data-page="requests">Choose a request</button></div>`;
}

function renderIntelligence() {
  const summary = selectedDecisionSummary();
  const metrics = state.analysis?.metrics;
  const creative = state.analysis?.creative;
  if (!summary || !metrics || !creative) return emptyDecisionState("Run an analysis to view actual campaign metrics, comparisons and creative evidence.");
  const deliveries = metrics.deliveries || [];
  const comparisons = metrics.comparisons || [];
  const insights = creative.insights || [];
  return `
    <div class="decision-hero"><div><span class="pill is-butter">${escapeHTML(objectiveLabel(metrics.objective))}</span><h2>${escapeHTML(metrics.campaign_id)}</h2><p>Case ${escapeHTML(metrics.case_id)} · reporting cutoff ${fmtDate(metrics.as_of)}</p></div><button class="secondary-button" data-page="decision">Review decision</button></div>
    <section class="metric-grid">
      ${dashboardMetric("Delivery cohorts", number(deliveries.length), "Returned by the metrics engine", "D")}
      ${dashboardMetric("Completed comparisons", number(comparisons.length), "Evidence-linked comparison records", "A", true)}
      ${dashboardMetric("Creative insights", number(insights.length), "Observed evidence and qualified hypotheses", "C")}
      ${dashboardMetric("Metric issues", number((metrics.issues || []).length), "Unavailable or incomplete inputs", "i")}
    </section>
    <section class="dashboard-grid section-spaced">
      <article class="panel"><div class="panel-heading"><div><h3>Performance metrics</h3><p>Values are shown with their status and source references</p></div></div>
        ${deliveries.length ? `<div>${deliveries.map(renderDelivery).join("")}</div>` : '<div class="empty-inline">No delivery cohorts were returned for this cutoff.</div>'}
        ${(metrics.issues || []).length ? `<div class="subsection-label">Metric limitations</div><div class="constraint-list">${metrics.issues.map((item) => `<div class="constraint-row"><div class="statement-meta">${statusPill("unavailable", item.code.replaceAll("_", " "))}</div><p>${escapeHTML(item.message)}</p>${renderCitations(item.evidence_refs)}</div>`).join("")}</div>` : ""}
      </article>
      <article class="panel"><div class="panel-heading"><div><h3>Creative intelligence</h3><p>Suggestions are not claimed as observed causal effects</p></div></div>
        ${insights.length ? insights.map(renderCreativeInsight).join("") : '<div class="empty-inline">No creative insights were returned. The UI does not invent recommendations when the backend has none.</div>'}
        ${(creative.issues || []).length ? `<div class="subsection-label">Creative evidence gaps</div>${creative.issues.map((item) => `<div class="callout">${escapeHTML(item.message)}${renderCitations(item.evidence_refs)}</div>`).join("")}` : ""}
      </article>
    </section>
    <section class="panel panel-spaced"><div class="panel-heading"><div><h3>Campaign comparisons</h3><p>Completed test arms and their available measurements</p></div></div>
      ${comparisons.length ? comparisons.map(renderComparison).join("") : '<div class="empty-inline">No comparison records were available for this request by its reporting cutoff.</div>'}
    </section>`;
}

async function loadCreativeGallery(caseId = state.galleryCaseId) {
  state.galleryCaseId = caseId || "";
  state.galleryLoading = true;
  state.galleryError = "";
  render();
  try {
    const query = state.galleryCaseId
      ? `?case_id=${encodeURIComponent(state.galleryCaseId)}`
      : "";
    state.gallery = await api(`/creatives${query}`);
  } catch (error) {
    state.galleryError = error.message || "Unable to load supplied creative assets.";
  } finally {
    state.galleryLoading = false;
    render();
  }
}

function renderCreativeGallery() {
  if (state.galleryLoading) {
    return '<div class="loading-panel"><span class="spinner"></span><span>Loading verified ad creatives and evidence…</span></div>';
  }
  if (state.galleryError) {
    return `<div class="error-state"><span class="empty-icon">!</span><h3>Creative library unavailable</h3><p>${escapeHTML(state.galleryError)}</p><button class="primary-button" data-action="reload-creatives">Try again</button></div>`;
  }
  if (!state.gallery) {
    return '<div class="loading-panel"><span class="spinner"></span><span>Preparing the creative gallery…</span></div>';
  }

  const allCreatives = state.gallery.creatives || [];
  const available = allCreatives.filter((item) => item.assets?.length);
  const campaigns = [...new Map(
    allCreatives.map((item) => [
      item.campaign_id,
      { id: item.campaign_id, name: item.campaign_name || item.campaign_id },
    ]),
  ).values()].sort((a, b) => a.name.localeCompare(b.name));
  const platforms = [...new Set(
    available.flatMap((item) => item.platforms_observed || []),
  )].sort();
  const formats = [...new Set(
    available.flatMap((item) => (item.assets || []).map((asset) => asset.format)),
  )].sort();
  const query = state.gallerySearch.trim().toLowerCase();
  const visible = available.filter((item) => {
    const matchesText = !query || [
      item.ad_id,
      item.campaign_id,
      item.campaign_name,
    ].some((value) => String(value || "").toLowerCase().includes(query));
    const matchesCampaign = !state.galleryCampaign || item.campaign_id === state.galleryCampaign;
    const matchesPlatform = !state.galleryPlatform
      || (item.platforms_observed || []).includes(state.galleryPlatform);
    const matchesFormat = !state.galleryFormat
      || (item.assets || []).some((asset) => asset.format === state.galleryFormat);
    return matchesText && matchesCampaign && matchesPlatform && matchesFormat;
  });
  const selectedIds = [...state.creativeCompareIds];
  const selectedCreatives = available.filter((item) => selectedIds.includes(item.ad_id));
  const context = state.gallery.performance_context;

  return `
    <section class="gallery-overview">
      <div>
        <span class="pill is-butter">Dataset-backed creative library</span>
        <h2>Real ads. Real source files.</h2>
        <p>Each card resolves from the supplied ad catalog to its actual media file. Performance is attached only for the selected request, eligible scopes and its <code>as_of</code> cutoff.</p>
      </div>
      <div class="gallery-count"><strong>${number(available.length)}</strong><span>ads with verified previews</span><small>${number(state.gallery.unavailable_asset_count)} ad media references unavailable</small></div>
    </section>
    <section class="gallery-controls panel" aria-label="Creative gallery filters">
      <div class="gallery-context">
        <label class="detail-field" for="creativeCaseSelect"><span>Evidence context · request cutoff</span>
          <select class="select-field" id="creativeCaseSelect">
            <option value="">No request context</option>
            ${state.requests.map((request) => `<option value="${escapeHTML(request.case_id)}" ${request.case_id === state.galleryCaseId ? "selected" : ""}>${escapeHTML(request.case_id)} · ${escapeHTML(request.campaign_id)} · ${escapeHTML(fmtDate(request.as_of))}</option>`).join("")}
          </select>
        </label>
        <p>${context
          ? `Performance is scoped to ${escapeHTML(context.case_id)} · ${escapeHTML(context.campaign_id)} · ${escapeHTML(objectiveLabel(context.objective))} · cutoff ${escapeHTML(fmtDate(context.as_of))}.`
          : "Select a real request to load cutoff-aware, eligible campaign performance. The catalog remains browsable without it."}</p>
      </div>
      <div class="gallery-filter-row">
        <label class="search-wrap"><span class="sr-only">Search ad IDs and campaign names</span><input class="search-field" id="creativeSearch" type="search" value="${escapeHTML(state.gallerySearch)}" placeholder="Search ad ID or campaign name"></label>
        <label class="sr-only" for="creativeCampaignFilter">Filter by campaign</label>
        <select class="select-field gallery-filter" id="creativeCampaignFilter"><option value="">All campaigns</option>${campaigns.map((campaign) => `<option value="${escapeHTML(campaign.id)}" ${state.galleryCampaign === campaign.id ? "selected" : ""}>${escapeHTML(campaign.name)}</option>`).join("")}</select>
        <label class="sr-only" for="creativePlatformFilter">Filter by observed platform</label>
        <select class="select-field gallery-filter" id="creativePlatformFilter"><option value="">All observed platforms</option>${platforms.map((platform) => `<option value="${escapeHTML(platform)}" ${state.galleryPlatform === platform ? "selected" : ""}>${escapeHTML(platform)}</option>`).join("")}</select>
        <label class="sr-only" for="creativeFormatFilter">Filter by creative format</label>
        <select class="select-field gallery-filter" id="creativeFormatFilter"><option value="">All formats</option>${formats.map((format) => `<option value="${escapeHTML(format)}" ${state.galleryFormat === format ? "selected" : ""}>${escapeHTML(formatLabel(format))}</option>`).join("")}</select>
      </div>
      <div class="gallery-filter-summary"><span>${number(visible.length)} of ${number(available.length)} previewable ads</span><span>Platform labels are observed delivery scopes, not inferred placements.</span></div>
    </section>
    ${available.length < 10
      ? `<div class="gallery-limitation" role="status">Only ${number(available.length)} distinct ads have verified, available media in this dataset. No placeholder creatives are added.</div>`
      : ""}
    ${visible.length
      ? `<section class="creative-gallery-grid" aria-label="Ad creative gallery">${visible.map(renderGalleryCard).join("")}</section>`
      : '<div class="empty-state"><span class="empty-icon">▧</span><h3>No matching creative previews</h3><p>Change the search or filters. Ads without a verified media file are not represented as previews.</p></div>'}
    <section class="comparison-workspace panel" aria-label="Ad comparison">
      <div class="section-heading"><div><h2>Compare creatives</h2><p>Select at least two ads. Performance comparisons remain qualified by evidence scope, objective and period.</p></div><div class="comparison-actions"><span class="pill">${number(selectedIds.length)} selected</span><button class="quiet-button" data-action="clear-creative-comparison" ${selectedIds.length ? "" : "disabled"}>Clear</button></div></div>
      ${selectedCreatives.length >= 2
        ? renderCreativeComparison(selectedCreatives, context)
        : '<div class="empty-inline">Choose two or more cards above to compare actual previews, available metrics and evidence limitations.</div>'}
    </section>
    ${state.gallery.unavailable_assets?.length
      ? `<details class="unavailable-assets"><summary>${number(state.gallery.unavailable_assets.length)} media reference(s) unavailable</summary><ul>${state.gallery.unavailable_assets.map((item) => `<li><code>${escapeHTML(item.ad_id)}</code> · ${escapeHTML(item.reason)}</li>`).join("")}</ul></details>`
      : ""}`;
}

function formatLabel(format) {
  return format === "image" ? "Image" : format === "video" ? "Video" : displayText(format);
}

function renderCreativeMedia(creative, compact = false) {
  return `<div class="creative-media-list${compact ? " is-compact" : ""}">${creative.assets.map((asset) => {
    const url = escapeHTML(asset.asset_url);
    const label = `${formatLabel(asset.format)} preview for ${creative.ad_id}`;
    return asset.format === "video"
      ? `<video class="creative-preview" controls preload="metadata" playsinline aria-label="${escapeHTML(label)}"><source src="${url}" type="${escapeHTML(asset.mime_type)}">Video preview is not supported by this browser.</video>`
      : `<img class="creative-preview" src="${url}" alt="${escapeHTML(label)}" loading="lazy">`;
  }).join("")}</div>`;
}

function renderGalleryCard(creative) {
  const selected = state.creativeCompareIds.has(creative.ad_id);
  const atLimit = state.creativeCompareIds.size >= 4 && !selected;
  const platforms = creative.platforms_observed || [];
  const formats = [...new Set(creative.assets.map((asset) => formatLabel(asset.format)))];
  return `<article class="gallery-card">
    ${renderCreativeMedia(creative)}
    <div class="gallery-card-body">
      <div class="gallery-card-head"><div><span class="pill is-butter">${escapeHTML(creative.ad_id)}</span><h3>${escapeHTML(creative.campaign_name || creative.campaign_id)}</h3><p>${escapeHTML(creative.campaign_id)}</p></div>
        <label class="compare-toggle"><input type="checkbox" data-creative-compare="${escapeHTML(creative.ad_id)}" ${selected ? "checked" : ""} ${atLimit ? "disabled" : ""}><span>Compare</span></label>
      </div>
      <div class="creative-tags">${formats.map((format) => `<span class="pill">${escapeHTML(format)}</span>`).join("")}${platforms.length ? platforms.map((platform) => `<span class="pill">${escapeHTML(platform)}</span>`).join("") : '<span class="pill is-muted">Platform not recorded</span>'}</div>
      ${creative.ad_copy ? `<p class="gallery-copy">${escapeHTML(creative.ad_copy)}</p>` : '<p class="gallery-copy is-muted">Ad copy is not recorded.</p>'}
      <p class="gallery-cta"><strong>CTA:</strong> ${escapeHTML(displayText(creative.cta, "Not recorded"))}</p>
      <div class="visual-observation"><strong>Visual review</strong><span>Inspect the supplied preview directly. merAkI has not automatically labeled image subjects, scenes or visual style.</span></div>
      ${renderCreativePerformance(creative)}
      <div class="gallery-source">Catalog source · <code>${escapeHTML(creative.ad_evidence_ref)}</code>${creative.assets.map((asset) => `<code>${escapeHTML(asset.dataset_reference)}</code>`).join("")}</div>
    </div>
  </article>`;
}

function performanceTotals(records, metric) {
  const values = records
    .map((record) => record.delivery_metrics?.[metric])
    .filter((value) => value !== null && value !== undefined && Number.isFinite(Number(value)))
    .map(Number);
  return values.length
    ? { value: values.reduce((total, value) => total + value, 0), observed: values.length }
    : null;
}

function renderCreativePerformance(creative, compact = false) {
  const context = creative.performance_context;
  if (!state.galleryCaseId) {
    return '<div class="creative-performance"><h4>Performance evidence</h4><p>Select a request above to retrieve its scoped metrics and cutoff.</p></div>';
  }
  if (!context) {
    return `<div class="creative-performance"><h4>Performance evidence</h4><p>This ad belongs to a different campaign than the selected request. No cross-campaign outcome comparison is inferred.</p></div>`;
  }
  const records = creative.performance_by_delivery || [];
  if (!records.length) {
    return `<div class="creative-performance"><h4>Performance evidence · cutoff ${escapeHTML(fmtDate(context.as_of))}</h4><p>No eligible, in-cutoff delivery cohort was returned for this ad in ${escapeHTML(context.case_id)}. Reach is not a field in the supplied delivery schema.</p></div>`;
  }
  const impressions = performanceTotals(records, "impressions");
  const clicks = performanceTotals(records, "clicks");
  const interactions = performanceTotals(records, "interactions");
  const dateRange = creative.performance_period;
  const summary = `<div class="creative-performance-summary">
    <div><span>Impressions</span><strong>${impressions ? number(impressions.value) : "Unavailable"}</strong></div>
    <div><span>Clicks</span><strong>${clicks ? number(clicks.value) : "Unavailable"}</strong></div>
    <div><span>Engagements</span><strong>${interactions ? number(interactions.value) : "Unavailable"}</strong></div>
    <div><span>Reach</span><strong>Not supplied</strong></div>
  </div>
  <p class="evidence-period">${records.length} eligible delivery cohort(s) · ${dateRange ? `${escapeHTML(fmtDate(dateRange.from))}–${escapeHTML(fmtDate(dateRange.to))}` : "period unavailable"} · cutoff ${escapeHTML(fmtDate(context.as_of))}</p>
  <p class="evidence-caveat">Totals above sum delivery-level exposure and engagement in this request’s eligible scopes. Outcomes and protected metrics remain per delivery; upstream engagement does not establish a qualifying conversion.</p>`;
  if (compact) return `<div class="creative-performance"><h4>Observed delivery</h4>${summary}${renderPerDeliveryEvidence(records, true)}</div>`;
  return `<div class="creative-performance">
    <h4>Performance evidence · ${escapeHTML(objectiveLabel(context.objective))}</h4>${summary}
    <p class="evidence-caveat"><strong>Potential strength:</strong> ${escapeHTML(creativeStrength(records, impressions, clicks))}</p>
    <p class="evidence-caveat"><strong>Limitations:</strong> Visual appearance alone does not establish exposure or performance. Read the primary and secondary statuses per cohort; no reach value is available in the source schema.</p>
    ${renderPerDeliveryEvidence(records)}
  </div>`;
}

function creativeStrength(records, impressions, clicks) {
  const confirmedAndProtected = records.some(
    (record) => record.primary?.status === "confirmed"
      && record.secondary?.status === "confirmed"
      && record.secondary?.meets_limit === true,
  );
  if (confirmedAndProtected) {
    return "At least one eligible cohort has confirmed objective evidence and a passing protected metric. This supports consideration for the scoped request, not a causal claim about the visual.";
  }
  if (impressions && clicks) {
    return "Delivery and click activity are observed, but the available cohort does not establish a confirmed qualifying outcome and protected-metric pass.";
  }
  return "No confirmed objective-and-guardrail result supports a performance strength for this cutoff.";
}

function renderPerDeliveryEvidence(records, compact = false) {
  const rows = records.map((record) => {
    const primary = record.primary || {};
    const outcome = record.qualifying_outcomes || {};
    const secondary = record.secondary || {};
    const primaryValue = primary.status === "confirmed"
      ? `${number(primary.value, 3)} ${escapeHTML(primary.unit || "")}`
      : `${escapeHTML(primary.status || "unavailable")}${primary.reason ? ` · ${escapeHTML(primary.reason)}` : ""}`;
    const outcomeValue = outcome.status === "confirmed"
      ? `${number(outcome.value)} ${escapeHTML(outcome.unit || "")}`
      : `${escapeHTML(outcome.status || "unavailable")}${outcome.reason ? ` · ${escapeHTML(outcome.reason)}` : ""}`;
    const secondaryValue = secondary.status === "confirmed"
      ? `${number(secondary.value, 2)}% ${escapeHTML(secondary.operator || "")} ${number(secondary.limit, 2)} · ${secondary.meets_limit === true ? "passes" : secondary.meets_limit === false ? "fails" : "not established"}`
      : `${escapeHTML(secondary.status || "unavailable")}${secondary.reason ? ` · ${escapeHTML(secondary.reason)}` : ""}`;
    const refs = [
      ...(record.spend_evidence_refs || []),
      ...Object.values(record.delivery_metric_evidence_refs || {}),
      ...(primary.evidence_refs || []),
      ...(outcome.evidence_refs || []),
      ...(secondary.evidence_refs || []),
    ];
    return `<div class="delivery-evidence-row">
      <div class="delivery-evidence-title"><strong>${escapeHTML(record.delivery_id)}</strong><span>${escapeHTML(record.scope_id)} · ${escapeHTML(record.platform || "platform not recorded")} · ${escapeHTML(fmtDate(record.reporting_period))}</span></div>
      <p><strong>Primary · ${escapeHTML(primary.name || "not named")}:</strong> ${primaryValue}</p>
      <p><strong>Qualifying outcomes · ${escapeHTML(outcome.name || "not named")}:</strong> ${outcomeValue}</p>
      <p><strong>Secondary · ${escapeHTML(secondary.name || "not named")}:</strong> ${secondaryValue}</p>
      <p><strong>Historical spend:</strong> ${record.spend_usd === null ? "Unavailable" : money(record.spend_usd)} <span class="historical-label">(not a recommendation)</span></p>
      <p class="delivery-citations"><strong>Evidence refs:</strong> ${[...new Set(refs)].map((ref) => `<code>${escapeHTML(ref)}</code>`).join(" ") || "Unavailable"}</p>
    </div>`;
  }).join("");
  return `<details class="delivery-evidence-details"${compact ? "" : " open"}><summary>${number(records.length)} primary/secondary cohort record(s)</summary><div class="delivery-evidence-list">${rows}</div></details>`;
}

function renderCreativeComparison(creatives, context) {
  const campaigns = new Set(creatives.map((item) => item.campaign_id));
  const periods = new Set(
    creatives.map((item) => JSON.stringify(item.performance_period || null)),
  );
  const warnings = [];
  if (campaigns.size > 1) {
    warnings.push("Selected ads belong to different campaigns; objectives, audiences and outcome definitions may not be comparable.");
  }
  if (periods.size > 1) {
    warnings.push("Delivery periods differ or are missing. Review each cohort’s dates; do not treat these totals as a like-for-like test.");
  }
  if (!context || creatives.some((item) => !item.performance_context)) {
    warnings.push("One or more ads have no evidence context for the selected request; their performance cannot be compared here.");
  }
  return `${warnings.length ? `<div class="gallery-limitation" role="note">${warnings.map(escapeHTML).join(" ")}</div>` : '<div class="comparison-compatible">Same campaign and selected request context. Cohort dates and evidence status are still shown per ad.</div>'}
    <div class="creative-comparison-grid">${creatives.map((creative) => `<article class="comparison-creative">
      <h3>${escapeHTML(creative.ad_id)} <span>· ${escapeHTML(creative.campaign_name || creative.campaign_id)}</span></h3>
      ${renderCreativeMedia(creative, true)}
      <p>${escapeHTML(displayText(creative.ad_copy, "Ad copy unavailable"))}</p>
      <p><strong>CTA:</strong> ${escapeHTML(displayText(creative.cta))}</p>
      <p><strong>Observed platforms:</strong> ${escapeHTML((creative.platforms_observed || []).join(", ") || "Not recorded")}</p>
      ${renderCreativePerformance(creative, true)}
    </article>`).join("")}</div>`;
}

function renderDelivery(item) {
  const primary = item.primary || {};
  const secondary = item.secondary || {};
  const outcomes = item.qualifying_outcomes || {};
  return `<article class="metric-record">
    <div class="metric-record-main"><strong>${escapeHTML(item.ad_id)} <span class="crumb-separator">·</span> ${escapeHTML(item.scope_id)}</strong><small>${escapeHTML(item.reporting_period)} · ${escapeHTML(item.delivery_id)}</small></div>
    <div class="metric-value"><strong>${primary.status === "confirmed" ? `${number(primary.value, 3)} ${escapeHTML(primary.unit || "")}` : "Unavailable"}</strong><span>${escapeHTML(primary.name || "Primary")} · ${escapeHTML(primary.status || "unknown")}</span></div>
    <div class="metric-value"><strong>${outcomes.status === "confirmed" ? number(outcomes.value) : "Unavailable"}</strong><span>Qualifying outcomes · ${escapeHTML(outcomes.status || "unknown")}</span></div>
    <div class="metric-value"><strong>${secondary.status === "confirmed" ? `${number(secondary.value, 2)}%` : "Unavailable"}</strong><span>Protected metric · ${escapeHTML(secondary.status || "unknown")}</span></div>
    <div class="metric-value"><strong>${item.spend_usd === null ? "Unavailable" : money(item.spend_usd)}</strong><span>Historical spend</span></div>
    ${renderCitations([...(primary.evidence_refs || []), ...(outcomes.evidence_refs || []), ...(secondary.evidence_refs || []), ...(item.spend_evidence_refs || [])])}
  </article>`;
}

function renderComparison(item) {
  return `<article class="comparison-card"><h4>Comparison ${escapeHTML(item.comparison_id)}</h4>${(item.arms || []).map((arm) => `  <div class="comparison-arm"><strong>${escapeHTML(arm.arm_id)} · ${escapeHTML(arm.assignment_method || "Assignment method unavailable")}</strong><p>Changed: ${escapeHTML(arm.changed_element || "Not recorded")}<br>Held fixed: ${escapeHTML(arm.held_fixed || "Not recorded")}</p>${(arm.deliveries || []).map((delivery) => `<p>${escapeHTML(delivery.ad_id)} / ${escapeHTML(delivery.scope_id)} · primary ${delivery.primary?.status === "confirmed" ? `${number(delivery.primary.value, 3)} ${escapeHTML(delivery.primary.unit || "")}` : escapeHTML(delivery.primary?.status || "unavailable")} · outcomes ${delivery.qualifying_outcomes?.status === "confirmed" ? number(delivery.qualifying_outcomes.value) : escapeHTML(delivery.qualifying_outcomes?.status || "unavailable")}</p>${renderCitations([...(delivery.primary?.evidence_refs || []), ...(delivery.qualifying_outcomes?.evidence_refs || []), ...(delivery.secondary?.evidence_refs || [])])}`).join("")}</div>`).join("")}</article>`;
}

function renderCreativeInsight(item) {
  const typeLabel = String(item.recommendation_type || "").replaceAll("_", " ");
  return `<article class="creative-card">
    <div class="creative-tags">${statusPill(item.confidence || "unavailable", `Confidence · ${item.confidence || "unavailable"}`)}<span class="pill is-butter">${escapeHTML(typeLabel || "Insight")}</span></div>
    <h4>${escapeHTML(item.ad_id)} <span class="crumb-separator">·</span> ${escapeHTML(item.creative_reference)}</h4>
    <p><strong>Observed:</strong> ${escapeHTML((item.observed_evidence || []).join(" ") || "No supporting observations recorded.")}</p>
    <p><strong>Pattern:</strong> ${escapeHTML(item.identified_pattern || "Not established.")}</p>
    <p><strong>Recommendation:</strong> ${escapeHTML(item.recommendation || "No recommendation returned.")}</p>
    <p><strong>Reasoning:</strong> ${escapeHTML(item.reasoning || "Not provided.")}</p>
    ${(item.limitations || []).length ? `<p><strong>Limitations:</strong> ${escapeHTML(item.limitations.join(" "))}</p>` : ""}
    ${renderCitations(item.evidence_refs)}
  </article>`;
}

function renderEvidence() {
  const summary = selectedDecisionSummary();
  if (!summary || !state.evidence || !state.reasoning) return emptyDecisionState("Run an analysis to explore its sources, evidence quality and missing information.");
  const evidence = state.evidence.evidence || [];
  const issues = state.evidence.issues || [];
  const statements = state.reasoning.statements || [];
  const contradictions = statements.filter((item) => item.category === "contradictory_evidence");
  const missingStatements = statements.filter((item) => item.category === "missing_evidence" || item.category === "uncertainty");
  const search = state.evidenceSearch.trim().toLowerCase();
  const visibleEvidence = evidence.filter((item) => [
    item.evidence_id, item.source, item.source_reference, item.metric_name, item.metric_value,
    JSON.stringify(item.details || {}),
  ].join(" ").toLowerCase().includes(search));
  return `
    <div class="decision-hero"><div><span class="pill is-butter">Evidence cutoff · ${fmtDate(state.evidence.as_of)}</span><h2>${escapeHTML(state.evidence.campaign_id)}</h2><p>${escapeHTML(state.evidence.case_id)} · ${number(evidence.length)} retrieved records</p></div><button class="assistant-trigger" id="evidenceAskButton">Ask about this evidence</button></div>
    <section class="metric-grid">
      ${dashboardMetric("Retrieved records", number(evidence.length), "Evidence bundle from the actual retriever", "E")}
      ${dashboardMetric("Retrieval issues", number(issues.length), "Missing, excluded or incomplete records", "i", true)}
      ${dashboardMetric("Contradictory claims", number(contradictions.length), "Statements flagged by the reasoning layer", "↔")}
      ${dashboardMetric("Limitations", number(missingStatements.length), "Missing evidence and uncertainty statements", "…")}
    </section>
    <section class="dashboard-grid section-spaced">
      <article class="panel"><div class="panel-heading"><div><h3>Source records</h3><p>Search by ID, source, metric or reference</p></div><span class="pill">${number(visibleEvidence.length)} shown</span></div>
        <label class="search-wrap"><span class="sr-only">Search evidence</span><input class="search-field" id="evidenceSearch" type="search" value="${escapeHTML(search)}" placeholder="Filter evidence records"></label>
        <div class="evidence-list">${visibleEvidence.length ? visibleEvidence.map(renderEvidenceItem).join("") : '<div class="empty-inline">No evidence records match this filter.</div>'}</div>
      </article>
      <article class="panel"><div class="panel-heading"><div><h3>What is missing or contested</h3><p>Issues are surfaced rather than silently filled in</p></div></div>
        ${issues.length ? `<div class="subsection-label">Retrieval issues</div><div class="constraint-list">${issues.map((item) => `<div class="constraint-row"><div class="statement-meta">${statusPill(item.severity || "warning", item.code.replaceAll("_", " "))}</div><p>${escapeHTML(item.message)}</p>${renderCitations(item.source_references)}</div>`).join("")}</div>` : '<div class="empty-inline">The retriever returned no issue records for this decision.</div>'}
        ${contradictions.length ? `<div class="subsection-label">Contradictory evidence</div>${contradictions.map(renderStatement).join("")}` : ""}
        ${missingStatements.length ? `<div class="subsection-label">Missing evidence and uncertainty</div>${missingStatements.map(renderStatement).join("")}` : ""}
        <div class="subsection-label">Confidence and limitations</div><div class="confidence-note">Evidence quality, reporting dates and eligibility are shown per record. Creative confidence and explicit limitations appear in the Intelligence workspace. No visual inspection is implied by catalog metadata.</div>
      </article>
    </section>`;
}

function renderEvidenceItem(item) {
  const details = Object.entries(item.details || {}).map(([key, value]) => `${key}: ${typeof value === "object" ? JSON.stringify(value) : value}`).join(" · ");
  const metric = item.metric_name ? `${item.metric_name}: ${displayText(item.metric_value, "Not measured")}` : "Descriptive evidence";
  return `<article class="evidence-card">
    <div class="evidence-card-top"><h4>${escapeHTML(metric)}</h4><div class="creative-tags">${statusPill(item.quality || "unknown", item.quality || "quality unknown")}${statusPill(item.eligibility_status || "unknown", item.eligibility_status || "eligibility unknown")}</div></div>
    <p>${escapeHTML(item.source || "Source unavailable")} · ${escapeHTML(item.ad_id || "Campaign-level")} · ${escapeHTML(item.scope_id || "No scope")}</p>
    <p>Reporting ${escapeHTML(item.reporting_date || item.reporting_period || "date not recorded")} · ${escapeHTML(details || "No additional details")}</p>
    <div class="evidence-reference">${escapeHTML(item.source_reference || item.evidence_id || "Reference unavailable")}</div>
  </article>`;
}

function renderStatement(item) {
  return `<div class="statement-row"><div class="statement-meta">${statusPill(item.category, item.category.replaceAll("_", " "))}</div><p>${escapeHTML(item.text)}</p>${renderCitations(item.evidence_refs)}</div>`;
}

function renderCitations(refs) {
  const items = [...new Set((refs || []).filter(Boolean))];
  if (!items.length) return "";
  return `<div class="citation-list">${items.map((item) => `<span class="citation">${escapeHTML(item)}</span>`).join("")}</div>`;
}

function renderEvaluation() {
  const batch = state.batchResult;
  if (!batch) {
    return `<section class="panel"><div class="panel-heading"><div><h3>No batch run in this session</h3><p>Batch evaluation is calculated from the actual batch API response.</p></div><span class="tiny-icon is-butter">✓</span></div>
      <div class="evaluation-intro"><span class="assistant-orbit">✦</span><p><strong>Nothing is pre-filled.</strong> Select up to 25 unprocessed requests in the Request workspace and run a batch. This view will report returned decisions, validation, budget reconciliation, constraint errors and client-observed duration.</p></div>
      <div class="form-actions actions-spaced"><button class="primary-button" data-page="requests">Select requests</button></div></section>
      <section class="panel panel-spaced"><div class="panel-heading"><div><h3>Previously stored decisions</h3><p>Current API process only; these are not represented as a batch unless the batch endpoint was used.</p></div><span class="pill">${number(state.decisions.length)} decisions</span></div>
      ${state.decisions.length ? `<div class="mini-list">${state.decisions.slice(-8).reverse().map((item) => `<div class="mini-row"><span class="mini-row-main"><strong>${escapeHTML(item.case_id)}</strong><span>${escapeHTML(item.campaign_id)}</span></span><span class="mini-row-value">${statusPill(item.decision?.validation?.passed ? "passed" : "failed", item.decision?.validation?.passed ? "Validated" : "Failed")}</span></div>`).join("")}</div>` : '<div class="empty-inline">No decisions have been processed in this session.</div>'}</section>`;
  }
  const rows = batch.response.decisions || [];
  const total = rows.length;
  const passed = rows.filter((item) => item.decision?.validation?.passed).length;
  const errors = rows.reduce((sum, item) => sum + (item.decision?.validation?.findings || []).filter((finding) => finding.severity === "error").length, 0);
  const reconciled = rows.filter((item) => {
    const budget = item.decision?.budget || {};
    return Math.abs(Number(budget.allocated_budget_usd || 0) + Number(budget.unallocated_budget_usd || 0) - Number(budget.permitted_spend_usd || 0)) < 0.005;
  }).length;
  return `<section class="decision-hero"><div><span class="pill is-green">Batch response received</span><h2>${number(total)} ${total === 1 ? "request" : "requests"} processed</h2><p>Completed ${new Date(batch.completedAt).toLocaleString()} · measured in this browser</p></div><div class="decision-amount"><strong>${number(batch.elapsedMs,0)} ms</strong><span>client-observed duration</span></div></section>
    <section class="batch-summary-grid">
      ${dashboardMetric("Decisions returned", number(total), "From POST /requests/batch", "D")}
      ${dashboardMetric("Validation passed", `${number(passed)} / ${number(total)}`, "Backend validation result", "✓", true)}
      ${dashboardMetric("Budget reconciled", `${number(reconciled)} / ${number(total)}`, "Allocated + unallocated = permitted", "B")}
      ${dashboardMetric("Constraint violations", number(errors), "Error-severity validation findings", "!", errors > 0)}
    </section>
    <section class="panel"><div class="panel-heading"><div><h3>Per-request results</h3><p>Constraint records are distinguished from actual validation errors</p></div></div>
      ${rows.length ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>Case</th><th>Status</th><th>Allocated</th><th>Unallocated</th><th>Constraints</th></tr></thead><tbody>${rows.map((item) => `<tr><td><strong class="case-id">${escapeHTML(item.case_id)}</strong><small>${escapeHTML(item.campaign_id)}</small></td><td>${statusPill(item.decision?.validation?.passed ? "passed" : "failed", item.decision?.validation?.passed ? "Passed" : "Failed")}</td><td>${money(item.decision?.budget?.allocated_budget_usd)}</td><td>${money(item.decision?.budget?.unallocated_budget_usd)}</td><td>${number((item.decision?.budget?.constraints || []).length)}</td></tr>`).join("")}</tbody></table></div>` : '<div class="empty-inline">The API returned no decisions for this batch.</div>'}
    </section>`;
}

function syncAssistantContext() {
  const summary = selectedDecisionSummary();
  document.getElementById("assistantContext").textContent = summary
    ? `Decision ${summary.case_id} · ${summary.campaign_id} · ${objectiveLabel(summary.decision?.request?.objective)}`
    : "Select and analyze a request to begin.";
}

function toggleAssistant(open = !state.assistantOpen) {
  state.assistantOpen = open;
  const panel = document.getElementById("assistantPanel");
  const backdrop = document.getElementById("assistantBackdrop");
  panel.classList.toggle("is-open", open);
  panel.setAttribute("aria-hidden", String(!open));
  panel.toggleAttribute("inert", !open);
  backdrop.hidden = !open;
  document.getElementById("assistantToggle").setAttribute("aria-expanded", String(open));
  if (open) document.getElementById("chatInput").focus();
}

function addChatMessage(role, text, citations = []) {
  const container = document.getElementById("chatMessages");
  const message = document.createElement("div");
  message.className = `chat-message ${role === "user" ? "user-message" : "assistant-message"}`;
  const avatar = role === "user" ? "" : '<span class="message-avatar">m</span>';
  const citationMarkup = citations.length
    ? `<div class="chat-citations">${[...new Set(citations)].slice(0, 5).map((citation) => `<span class="chat-citation">${escapeHTML(citation)}</span>`).join("")}</div>`
    : "";
  message.innerHTML = `${avatar}<p>${escapeHTML(text)}${citationMarkup}</p>`;
  container.append(message);
  container.scrollTop = container.scrollHeight;
}

function answerQuestion(question) {
  const summary = selectedDecisionSummary();
  if (!summary || !state.analysis || !state.reasoning || !state.evidence) {
    return {
      text: "I don’t have a loaded decision to answer from yet. Select and analyze a request first.",
      citations: [],
    };
  }
  const query = question.toLowerCase();
  const budget = currentBudget();
  const refs = [];
  if (/budget|allocat|unallocated|spend|fund/.test(query) && budget) {
    (budget.allocations || []).forEach((item) => refs.push(...(item.evidence_refs || [])));
    (budget.constraints || []).forEach((item) => refs.push(...(item.evidence_refs || [])));
    const constraints = (budget.constraints || []).slice(0, 3).map((item) => item.message);
    const allocationText = (budget.allocations || []).length
      ? (budget.allocations || []).map((item) => `${item.ad_id} / ${item.scope_id}: ${money(item.recommended_amount_usd)}`).join("; ")
      : "No placements were funded.";
    return {
      text: `The engine recommended ${money(budget.allocated_budget_usd)} of ${money(budget.request_budget_usd)}, with ${money(budget.unallocated_budget_usd)} unallocated. ${allocationText}${constraints.length ? ` Constraints recorded: ${constraints.join(" ")}` : ""}`,
      citations: refs,
    };
  }
  if (/creative|copy|image|video|asset|ad\b/.test(query)) {
    const insights = state.analysis.creative?.insights || [];
    insights.slice(0, 3).forEach((item) => refs.push(...(item.evidence_refs || [])));
    return {
      text: insights.length
        ? insights.slice(0, 3).map((item) => `${item.ad_id}: ${item.identified_pattern} Recommendation: ${item.recommendation} Confidence: ${item.confidence}. Limitations: ${(item.limitations || []).join(" ") || "None listed."}`).join("\n\n")
        : "The loaded decision contains no creative insights. I can’t infer a creative recommendation beyond the returned evidence.",
      citations: refs,
    };
  }
  if (/comparison|a\/b|test arm|experiment/.test(query)) {
    const comparisons = state.analysis.metrics?.comparisons || [];
    comparisons.forEach((comparison) => comparison.arms?.forEach((arm) => arm.deliveries?.forEach((delivery) => refs.push(...(delivery.primary?.evidence_refs || []), ...(delivery.secondary?.evidence_refs || [])))));
    return {
      text: comparisons.length
        ? comparisons.map((comparison) => `${comparison.comparison_id}: ${(comparison.arms || []).map((arm) => `${arm.arm_id} changed ${arm.changed_element}; held fixed ${arm.held_fixed}; ${arm.deliveries?.length || 0} delivery records`).join(" | ")}`).join("\n")
        : "No comparison records were returned for this request by its reporting cutoff.",
      citations: refs,
    };
  }
  if (/metric|performance|outcome|conversion|result|secondary|protected/.test(query)) {
    const deliveries = state.analysis.metrics?.deliveries || [];
    deliveries.forEach((item) => refs.push(...(item.primary?.evidence_refs || []), ...(item.qualifying_outcomes?.evidence_refs || []), ...(item.secondary?.evidence_refs || [])));
    return {
      text: deliveries.length
        ? deliveries.map((item) => `${item.ad_id} / ${item.scope_id}: ${metricAnswer(item.primary)}; outcomes ${metricAnswer(item.qualifying_outcomes)}; protected metric ${metricAnswer(item.secondary)}.`).join("\n")
        : "No delivery metric cohorts were returned. The engine does not treat an unavailable outcome as zero.",
      citations: refs,
    };
  }
  const documents = [
    ...(state.reasoning.statements || []).map((item) => ({
      text: item.text,
      refs: item.evidence_refs || [],
    })),
    ...(state.evidence.evidence || []).map((item) => ({
      text: [item.source_reference, item.source, item.metric_name, item.metric_value, JSON.stringify(item.details || {})].join(" "),
      refs: [item.source_reference || item.evidence_id].filter(Boolean),
    })),
  ];
  const words = query.split(/[^a-z0-9_-]+/).filter((word) => word.length > 2 && !["what", "why", "how", "does", "this", "that", "with", "from", "about", "the", "and", "for"].includes(word));
  const ranked = documents.map((item) => ({
    ...item,
    score: words.reduce((score, word) => score + (item.text.toLowerCase().includes(word) ? 1 : 0), 0),
  })).filter((item) => item.score > 0).sort((a, b) => b.score - a.score).slice(0, 3);
  ranked.forEach((item) => refs.push(...item.refs));
  return {
    text: ranked.length
      ? ranked.map((item) => item.text).join("\n")
      : "I couldn’t match that question to the loaded decision’s evidence or reasoning. No evidence-backed answer is available in this record.",
    citations: refs,
  };
}

function metricAnswer(metric) {
  if (!metric) return "not returned";
  if (metric.status !== "confirmed") return `${metric.status || "unavailable"}${metric.reason ? ` (${metric.reason})` : ""}`;
  return `${number(metric.value, 3)} ${metric.unit || ""} (confirmed)`;
}

async function analyzeSelectedRequest() {
  const request = selectedRequest();
  if (!request || state.submitting) return;
  const reviewed = document.getElementById("questionReviewed")?.checked || false;
  state.submitting = true;
  render();
  try {
    const result = await api("/requests", {
      method: "POST",
      body: { ...request, question_reviewed: reviewed, allocation_quotes: [] },
    });
    await loadWorkspace();
    await loadDecision(result.case_id, false);
    state.page = "decision";
    showNotice("Analysis completed by the merAkI decision engine.", "success");
    render();
  } catch (error) {
    if (error.status === 409) {
      try {
        await loadWorkspace();
        await loadDecision(request.case_id, false);
        state.page = "decision";
        showNotice("This request already has a decision in the current server session. Showing that saved result.", "info");
        render();
        return;
      } catch {
        showNotice(error.message, "error");
      }
    } else {
      showNotice(error.message || "Analysis failed.", "error");
    }
  } finally {
    state.submitting = false;
    render();
  }
}

async function runBatch() {
  if (!state.batchIds.size || state.batchIds.size > 25 || state.submitting) return;
  const selected = state.requests.filter((item) => state.batchIds.has(item.case_id));
  state.submitting = true;
  state.batchResult = null;
  state.page = "evaluation";
  render();
  const started = performance.now();
  try {
    const response = await api("/requests/batch", {
      method: "POST",
      body: {
        requests: selected.map((request) => ({
          ...request,
          question_reviewed: false,
          allocation_quotes: [],
        })),
      },
    });
    state.batchResult = {
      response,
      elapsedMs: performance.now() - started,
      completedAt: new Date().toISOString(),
    };
    state.batchIds.clear();
    await loadWorkspace();
    state.page = "evaluation";
    showNotice("Batch completed. Results below reflect the backend response.", "success");
  } catch (error) {
    showNotice(error.message || "Batch processing failed; no partial batch results were stored.", "error");
  } finally {
    state.submitting = false;
    render();
  }
}

function handleClick(event) {
  if (event.target.closest("#evidenceAskButton")) {
    toggleAssistant(true);
    return;
  }
  const pageButton = event.target.closest("[data-page]");
  if (pageButton) {
    setPage(pageButton.dataset.page);
    return;
  }
  const action = event.target.closest("[data-action]");
  if (!action) return;
  const { action: name } = action.dataset;
  if (name === "refresh") {
    clearNotice();
    loadWorkspace();
  } else if (name === "reload-creatives") {
    loadCreativeGallery();
  } else if (name === "clear-creative-comparison") {
    state.creativeCompareIds.clear();
    render();
  } else if (name === "select-request") {
    state.selectedRequestId = action.dataset.caseId || "";
    render();
  } else if (name === "open-decision") {
    const caseId = action.dataset.caseId;
    loadDecision(caseId).then(() => setPage("decision")).catch((error) => showNotice(error.message, "error"));
  } else if (name === "analyze-request") {
    analyzeSelectedRequest();
  } else if (name === "request-page") {
    state.requestPage = Number(action.dataset.pageNumber);
    render();
  } else if (name === "clear-batch") {
    state.batchIds.clear();
    render();
  } else if (name === "run-batch") {
    runBatch();
  } else if (name === "open-assistant") {
    toggleAssistant(true);
  }
}

function handleChange(event) {
  if (event.target.matches("[data-case-check]")) {
    const caseId = event.target.dataset.caseCheck;
    if (event.target.checked && state.batchIds.size >= 25) {
      event.target.checked = false;
      showNotice("Select 25 requests or fewer for one batch run.", "info");
      return;
    }
    if (event.target.checked) state.batchIds.add(caseId);
    else state.batchIds.delete(caseId);
    render();
  } else if (event.target.matches("[data-creative-compare]")) {
    const adId = event.target.dataset.creativeCompare;
    if (event.target.checked && state.creativeCompareIds.size >= 4) {
      event.target.checked = false;
      showNotice("Compare up to four ads at a time.", "info");
      return;
    }
    if (event.target.checked) state.creativeCompareIds.add(adId);
    else state.creativeCompareIds.delete(adId);
    render();
  } else if (event.target.id === "creativeCaseSelect") {
    state.galleryCaseId = event.target.value;
    loadCreativeGallery(state.galleryCaseId);
  } else if (event.target.id === "creativeCampaignFilter") {
    state.galleryCampaign = event.target.value;
    render();
  } else if (event.target.id === "creativePlatformFilter") {
    state.galleryPlatform = event.target.value;
    render();
  } else if (event.target.id === "creativeFormatFilter") {
    state.galleryFormat = event.target.value;
    render();
  }
}

function handleInput(event) {
  if (event.target.id === "requestSearch") {
    state.requestSearch = event.target.value;
    state.requestPage = 0;
    const cursor = event.target.selectionStart;
    render();
    const field = document.getElementById("requestSearch");
    field?.focus();
    if (field && cursor !== null) field.setSelectionRange(cursor, cursor);
  } else if (event.target.id === "evidenceSearch") {
    state.evidenceSearch = event.target.value;
    const cursor = event.target.selectionStart;
    render();
    const field = document.getElementById("evidenceSearch");
    field?.focus();
    if (field && cursor !== null) field.setSelectionRange(cursor, cursor);
  } else if (event.target.id === "creativeSearch") {
    state.gallerySearch = event.target.value;
    const cursor = event.target.selectionStart;
    render();
    const field = document.getElementById("creativeSearch");
    field?.focus();
    if (field && cursor !== null) field.setSelectionRange(cursor, cursor);
  }
}

function handleSubmit(event) {
  if (event.target.id !== "chatForm") return;
  event.preventDefault();
  const input = document.getElementById("chatInput");
  const question = input.value.trim();
  if (!question) return;
  addChatMessage("user", question);
  input.value = "";
  const answer = answerQuestion(question);
  addChatMessage("assistant", answer.text, answer.citations);
}

document.addEventListener("click", handleClick);
document.addEventListener("change", handleChange);
document.addEventListener("input", handleInput);
document.addEventListener("submit", handleSubmit);
document.getElementById("refreshButton").addEventListener("click", () => loadWorkspace());
document.getElementById("assistantToggle").addEventListener("click", () => toggleAssistant(true));
document.getElementById("assistantClose").addEventListener("click", () => toggleAssistant(false));
document.getElementById("assistantBackdrop").addEventListener("click", () => toggleAssistant(false));
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && state.assistantOpen) toggleAssistant(false);
});
loadWorkspace();
