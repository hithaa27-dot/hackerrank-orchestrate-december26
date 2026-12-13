# Decision Rules and Unresolved Questions

This is a data-grounded specification for evidence analysis and deterministic allocation. Statements are labeled **Explicit** when the challenge/request/brief states them, **Observed** when present in data, and **Recommendation** when they are prudent deterministic handling but not a universal challenge formula.

## Deterministic evidence flow

1. **Parse one request.** Read `case_id`, `campaign_id`, `as_of`, `decision_deadline`, `budget_usd`, objective, exact success event, secondary metric/operator/limit, optional monetary fields, and all additional instructions in `question`.
2. **Load brief and scopes.** Match campaign ID to a brief's explicit `Campaign ID`. Select only `case_scopes` rows for this `case_id`; require `eligible=1`. Keep scope dimensions (country/region/audience/platform/channel/device/OS/language/age band) attached to evidence.
3. **Resolve ads and delivery.** Join request scope to `delivery_report` by `scope_id`; join delivery to `ads` by `ad_id`. Treat `ads.ad_source='peer'` as a peer, not the client's own campaign ad. Inspect a referenced creative only if it can change the decision.
4. **Filter historical evidence.** **Explicit:** `as_of` is the historical cutoff. **Recommendation:** exclude records with `reported_on > as_of`; treat an outcome/secondary value as confirmed only when it is reported and settled by cutoff. Keep later-settling or null-count records pending, not zero. Filter capacity records using both report availability and their `effective_on` date.
5. **Match qualification exactly.** Select outcome rows whose `event` exactly equals request `success_event`; interpret `stage`, `measurement_definition`, and the campaign's qualifying-outcome definition. Use same delivery/cohort dates for spend and outcomes. Do not count funnel events as completed outcomes.
6. **Apply constraints before allocating.** Bound allocations by request budget, eligible scope cap, applicable dated ad limit, and any request-specific stock, unit, reservation, service, or booking restriction. Keep unsupported funds unallocated.
7. **Evaluate protected metric.** Match `secondary_reports.metric` to the request name and use its numerator, denominator, `window_days`, reporting and settlement dates. Evaluate the provided `<=`/`>=` operator against the supplied limit. Do not claim a pass from missing/pending/undefined evidence.
8. **Compare and explain.** Analyze completed A/B designs only with the delivery IDs assigned to their arms. Separate causal evidence from descriptive correlation. Propose a future test only when useful, and state what result would change the recommendation.
9. **Validate output deterministically.** Check one output per scored case, exact CSV header, JSON arrays, evidence IDs, no budget/eligibility/cap breaches, secondary status, and allocation plus unallocated budget reconciliation.

## Implemented Stage 3 metrics analysis

`meraki.intelligence.analyze_campaign_metrics(request, evidence_bundle)` is a pure analysis step over Stage 2 evidence; it does not read the dataset or choose an allocation. `EvidenceItem.delivery_id` is the join key for delivery, outcome, secondary, A/B, and video evidence. Results remain separated by delivery so spend and reports from different cohorts are not combined implicitly.

- A qualifying outcome must match both the request's exact `success_event` and `stage="outcome"`. Only `quality="settled"` values are exposed as confirmed. Pending, conflicting, incomplete, un-settled, or missing values do not become confirmed zeroes.
- `cost_per_outcome` is calculated from that delivery's spend and settled outcome count only when the count is positive. A confirmed zero count remains visible, while the ratio is unavailable.
- `max_confirmed_outcomes` reports settled observed counts. Request-specific projections described only in free text are not inferred by this metrics layer.
- `net_value` is calculated only when both `outcome_value_usd` and `incentive_cost_usd` are explicitly present, using confirmed outcomes × (value − incentive) − delivery spend. Other terms or free-text-only formulas are not inferred.
- A secondary rate is calculated as `100 × numerator / denominator` only for settled evidence with a positive denominator and a valid ratio. The supplied `<=` or `>=` operator and percentage limit determine `meets_limit`; unavailable or pending values leave it null.
- Completed A/B arms reference the metrics for their assigned deliveries. The analysis does not pool arm deliveries, declare a causal winner, or propose a future test.

## Objective calculations

### `cost_per_outcome`

- **Explicit:** Optimize cost per request's qualifying outcome, as defined in the relevant brief/request. The campaign examples for AT&T, Cadbury, Postman, and Starbucks explicitly use spend divided by same-cohort confirmed outcomes and require zero outcomes with the ratio left blank.
- **Recommendation:** For an evidence-supported delivery/cohort, use `sum(spend_usd) / qualifying_outcome_count` only when spend and settled outcome counts refer to the same eligible ad/scope/date cohort and denominator is positive. Report numerator, denominator, unit, and status alongside any ratio.
- **Do not:** Substitute clicks, installs, funnel starts, or peer results for the named success event; divide spend from one period by outcomes from another; call a pending count zero.

### `max_confirmed_outcomes`

- **Explicit:** Maximize the named qualifying outcome under the case budget, secondary guardrail, eligibility, and capacity. Requests may impose one complete booking, prohibit partial blocks, and specify a formula.
- **Observed exception to a simple “confirmed only” reading:** `case_54` (Samsung) says to estimate each quoted block by `quoted budget / historical spend on that ad * qualifying outcomes from that same delivery`, round down to a whole outcome, and check the settled historical secondary rate. This is a request-specific projection, not a general permission to scale historical outcomes.
- **Recommendation:** Mark that estimate as `projected`, identify the historical delivery and signed quote, honor complete-block amounts/rounding exactly, and do not describe the estimate as confirmed historical outcomes.

### `net_value`

- **Explicit:** Follow the individual question's signed contribution/value, qualifying event, incentives/offer credits, reservation price, and rounding instructions.
- **Observed examples:** `case_36` gives Target unit contributions of USD 22 (`ad_09`) and USD 25 (`ad_11`), already reflecting returns/offer credits. `case_59`, `case_145`, and `case_626` explicitly say to project whole outcomes by scaling historical qualifying outcomes per historical ad dollar, round down, compute contribution before incentives, subtract the request's per-order incentive, then subtract reservation price. The request asks to leave the budget open if neither option has positive net value.
- **Recommendation:** Apply a formula only when every required term and population is specified. Do not subtract returns/credits twice if the signed contribution already includes them. Do not infer a value from a campaign's retail price or a peer's result. When the request and data leave value/eligibility/evidence uncertain, keep that spend unallocated and state why.
- **Input fields are not universally populated:** 36 requests have `outcome_value_usd`; 10 have `incentive_cost_usd`; all such populated values occur on `net_value` requests. The rest of the economic detail can be in free-text questions. Never treat blank fields as zero without explicit wording.

## Deterministic budget optimizer

`meraki.decision.optimize_budget` consumes the request, its Stage 2 evidence bundle, the matching Stage 3 metrics, explicit future package quotes keyed by `(ad_id, scope_id)`, and caller attestation that the request question was reviewed. It returns recommended allocations, blocker/constraint records, and the request-budget reconciliation; it does not change or report historical spend as recommended spend.

- A campaign brief must provide one unambiguous `**Total budget** USD ...` value. Permitted spend is capped at the lower of that value and the request budget for each independent request. The unallocated amount is reconciled against the full request budget, so a lower campaign cap remains visibly unallocated.
- Each package requires an explicit positive whole-cent quote and source reference. The optimizer never scales historical spend, outcomes, or value to invent a future price or forecast. A package that exceeds its scope cap, ad cap, remaining permitted budget, or shared scope capacity is skipped and reported as a constraint.
- Allocation requires affirmative request-specific scope eligibility, a numeric scope cap, an unambiguous observed ad cap, settled positive historical spend, confirmed qualifying outcomes, and a confirmed passing secondary metric. Pending, unavailable, conflicting, or failed evidence blocks that package.
- **`cost_per_outcome`:** rank packages by confirmed historical spend divided by confirmed outcomes and select at most the single lowest-cost complete quote package. With no spend-response curve, do not infer that adding other packages will preserve the lowest historical rate.
- **`net_value`:** require explicit economics to calculate Stage 3 net value, reject packages whose confirmed historical net value is not positive, then rank remaining complete packages by historical net value per quoted dollar. This is a package ranking heuristic, not a forecast of future net value.
- **`max_confirmed_outcomes`:** rank complete packages by confirmed historical outcomes per quoted dollar and select packages greedily while the complete quotes fit. Historical outcomes are ranking evidence only; they are not promised future counts.
- Net-value and confirmed-outcome package selection is deterministic greedy selection, not a globally optimal knapsack solution. It does not divide indivisible quoted packages or estimate marginal returns.
- `question_reviewed=True` is required to allocate because free-text booking, inventory, timing, secondary, and economic constraints are not inferred by this engine. The attestation means a caller reviewed them; the engine does not parse or verify their application. Without it, funds remain unallocated.
- When the current data lacks confirmed primary evidence by the request cutoff, the engine deliberately returns no allocation and records the relevant evidence gate. This is a limitation of available evidence, not a performance-zero finding.

## Deterministic request orchestration

`meraki.agent.orchestrate_request` composes request parsing, Stage 2 retrieval, cutoff and eligibility review, Stage 3 metrics, the deterministic optimizer, creative analysis, and final decision validation for one request. The result retains the evidence bundle and classifies statements as confirmed facts, inferences, recommendations, missing evidence, contradictions, ruled-out options, or uncertainty. Validation blocks a return if request identities, citations, eligible scopes, caps, protected-metric gates, or budget reconciliation fail.

- No external LLM is used; the reasoning path is deterministic and does not transmit request or evidence data to a provider. The module is therefore the deterministic fallback rather than a model-dependent workflow.
- Structured fields (objective, budget, success event, dates, and secondary guardrail) are read directly. Free-text constraints are not automatically parsed or claimed as understood. A caller must supply `question_reviewed=True` as an explicit attestation before allocations can be considered; absent that attestation, the optimizer withholds spend.
- Future quote packages are caller-supplied using explicit amounts and source references. Missing quotes, unavailable settled outcomes, or other optimizer blockers remain visible as categorized statements and unallocated budget.
- Representative integration tests exercise one request per supported objective and a zero-budget request. The workflow is not run over all 500 scored cases by these tests.

## Eligibility, caps, and budgets

- **Explicit:** Client eligibility is request-scoped. In `case_02`, two Chicago scopes differ: `scope_35` is ineligible while `scope_40` is eligible with a USD 77 cap. City matching alone is insufficient.
- **Explicit:** Do not allocate to `eligible=0`. **Recommendation:** treat `eligible=NULL` as unknown/not approved, never as true.
- **Explicit:** `case_scopes.max_spend_usd` and the matching `ad_limits` row constrain placement spend. `ad_limits.max_spend_usd=0` is a zero-spend cap. Example `ad-limit_01` allows at most USD 55 for `scope_110` + `ad_12`; `ad-limit_02` sets USD 0 for an ad naming the wrong market.
- **Observed:** `ad_limits` is a dated history, with 194 repeated `(scope_id,ad_id)` groups. Example `scope_287` + `ad_01` progresses from provisional USD 91 to signed USD 47 to revised USD 42. Do not choose the maximum or sum revisions.
- **Recommendation:** A candidate spend cannot exceed any applicable request, campaign, scope, ad, capacity, and explicit question limit. `remaining_capacity` is an integer and has no schema unit; use it only as directed by the request/reason or when its unit is established. Never convert it to dollars by guesswork.
- **Explicit:** A brief's campaign total and test allowance are context/limits; a testing allowance is not a required allocation. The tested request budget is the per-case rollout budget. Do not double-spend a campaign budget across independent scored cases unless the request explicitly makes them cumulative.
- **Explicit:** Preserve unsupported or infeasible budget as `unallocated_budget_usd`. A test's estimated cost is distinct from rollout allocation; the guide defines unallocated using rollout allocations alone.

## Secondary metric handling

- **Explicit:** Use the request's `secondary_metric`, `secondary_operator`, and `secondary_limit_pct`. `<=` appears on 490 requests and `>=` on 10. A few metrics are minimum-share requirements, not failure-rate ceilings.
- **Observed:** `secondary_reports` stores `numerator`, `denominator`, `window_days`, `reported_on`, and nullable `settles_on`. There are 77 null numerators, 95 zero numerators, no null/zero denominators in the current table. These states differ: null is not a confirmed zero.
- **Recommendation:** If and only if numerator and denominator represent the named rate/share for the eligible cohort and the denominator is positive, calculate `100 * numerator / denominator` for a percent metric; compare using the supplied operator. Otherwise set the value/status to unavailable or pending as supported by evidence and `meets_limit=null`.
- **Explicit output statuses:** `confirmed` = settled by cutoff; `pending` = still expected; `unavailable` = no usable value (including missing report/zero denominator); `partial_window` = partial measurement; `projected` = forecast.

## Reporting windows and snapshots

- **Explicit:** Historical evidence must be available by `as_of`; campaign briefs and requests can impose attribution, fulfillment, return, verification, or event windows.
- **Observed:** `outcome_reports` has 4,571 rows, stages `funnel` (2,289) and `outcome` (2,282). There are 62 null outcome counts, all on outcome-stage rows with a settlement date. Repeated `(delivery_id,event,stage)` keys occur in 167 groups at different `reported_on` dates.
- **Observed:** `secondary_reports` has 2,193 rows, 61 metric names and windows of 2–8 days; 77 numerators are null. There are 76 repeated `(delivery_id,metric)` groups across report dates.
- **Recommendation:** Select the latest report snapshot available by the case cutoff for a delivery/event/metric, using `measurement_definition` and dates to understand whether it replaces an earlier snapshot. Never sum successive snapshots unless the definition explicitly says rows are incremental.
- **Future leakage example:** `outcome-report_1955` is dated 2026-12-19; it cannot support a request with an earlier `as_of`. `outcome-report_2514` was reported 2026-12-13 but remains null until its 2026-12-20 settlement; at `as_of=2026-12-16`, it is pending.

## A/B tests and creative evidence

- **Explicit:** The `ab_tests` record supplies comparison/arm/delivery IDs, `assignment_method`, `changed_element`, `held_fixed`, and `reported_on`. Join the assigned arm deliveries to all relevant delivery/outcome/secondary evidence by `delivery_id`.
- **Explicit:** Hold audience, placement, offer, and other variables fixed to isolate a creative change. If multiple elements differ, describe the full-ad comparison instead of assigning credit to one element.
- **Recommendation:** Require a comparable cohort and settled primary/secondary results before a completed test changes allocation. State both arms' metrics and limit result, not only the winning primary number. A proposed test must name the varied element, held-fixed factors, decision rule, price/fees, available post-rollout budget, and feasible delivery/reporting time when those details are requested.
- **Explicit:** Media details are evidence only when inspected. Cite exact copy, image detail, or video timestamp; segment timing is relative to the original video. Use peer performance only as a comparable benchmark, not causal proof.

### Implemented creative intelligence

`meraki.intelligence.analyze_creative_intelligence(request, evidence_bundle, metrics=None)` returns one structured insight per verified client ad in the request campaign. It uses ad/campaign IDs, linked media paths and file metadata, eligible-scope audience facts, delivery impressions/clicks/interactions, timestamped video playback/CTA metrics, and (when supplied) Stage 3 primary/secondary results and completed comparison arms.

- Image/video files are not opened or visually interpreted. The result explicitly identifies asset references as metadata-only and never describes visual content.
- CTR and video segment retention are descriptive response metrics, not substitutes for the named qualifying outcome. Comparisons are restricted to observed client creatives in shared eligible scopes; cohort differences do not establish creative causation.
- Completed comparison patterns require confirmed primary results for both arms. Secondary status is reported separately; the analyzer does not declare statistical significance or a causal winner.
- Recommendations are labeled as AI-generated test hypotheses or evidence-gap guidance. They retain the existing creative as a baseline, suggest testing one copy/CTA or opening change at a time, and direct evaluation to the request's exact primary objective and protected secondary metric.
- Confidence is moderate only when a consistent two-arm comparison has confirmed primary results, passing secondary results, and one verified client ad per arm; otherwise it is low or unavailable. Missing creative, audience, delivery, outcome, and asset evidence is surfaced rather than filled with assumptions.

## Unresolved questions before implementation

1. **Null scope cap:** `case_scopes.max_spend_usd` is null on 593 rows. The schema does not state whether null means no explicit cap or missing capacity evidence; do not silently treat it as unlimited.
2. **Null capacity/unit:** `ad_limits.remaining_capacity` is null on most rows and has no unit column. Clarify each use from request wording/reason; do not convert to USD by assumption.
3. **Ad-limit revisions:** The data shows provisional/signed/revised approvals for the same scope/ad. Latest applicable `reported_on`/`effective_on` is a plausible selection rule, but replacement semantics are not uniformly declared; preserve source IDs and inspect `reason`.
4. **Outcome snapshot semantics:** Some measurement definitions explicitly call later rows replacements; not every record states this. Confirm before generalizing snapshot selection.
5. **Secondary metric definitions:** No separate metric dictionary exists in `secondary_reports`; numerator/denominator meaning must be grounded in question/brief/report context. Names alone may be ambiguous.
6. **Economics:** Most request `outcome_value_usd` and `incentive_cost_usd` cells are blank. Some questions provide signed value/booking economics; others may not. Do not invent missing amounts or use one generic net-value formula.
7. **Forecasting:** When a question explicitly requests scaling/rounding of historical outcomes for a booked block, its assumptions and projection status must be surfaced. The broader challenge does not authorize unconstrained extrapolation.
8. **Test timing and cost:** Some requests specify full delivery days, review windows, sample sizes, arm floors, or one-time setup cost in free text. These cannot be derived from the A/B schema alone; parse the exact case question and relevant limit reason.
9. **Campaign-level cumulative spend:** Brief totals repeat across many independent request rows. The local contract treats each row as a separate decision, but any case-specific cumulative reservation language overrides a standalone-budget assumption.
10. **Missing media:** Eight ad rows have empty media paths. Missing creative content must not be described as inspected; use other evidence or leave the creative claim unstated.
