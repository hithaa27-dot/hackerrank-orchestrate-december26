# Challenge Requirements

This specification consolidates the checked local challenge files. It distinguishes stated requirements from observations and implementation recommendations. See the [official problem statement](../problem_statement.md), [JSON field guide](../dataset/output_json.md), [submission guide](../SUBMISSION.md), [repository README](../README.md), [transcript instructions](../AGENTS.md), and [agent trace instructions](../agent_trace_instructions.md).

## Required decision

Produce one evidence-backed plan for every row in `dataset/marketing_requests.csv` (500 scored requests). The plan recommends which eligible ad variants to fund, in which request-specific scopes, and with what USD allocations. It must support the request's primary objective, respect the secondary metric limit, honor campaign and placement constraints, and leave unsupported spend unallocated. Relevant creative edits and completed/proposed comparisons should be explained where requested.

Each request is a separate client decision with its own `case_id`, `campaign_id`, `as_of`, `decision_deadline`, `budget_usd`, `objective`, `success_event`, optional value/cost fields, secondary metric/operator/limit, and free-text `question`.

## Evidence and constraints

### Eligibility and budgets

- Use `case_id` to find request scopes and `campaign_id` to find the shared campaign brief.
- Use only eligible scopes and ads relevant to the client campaign. The problem explicitly warns that location/audience/placement dimensions matter; the same city label does not guarantee eligibility.
- Check scope `max_spend_usd` and ad-specific `ad_limits` for the `(scope_id, ad_id)` pair. Date/reason fields matter; zero limits are binding, not missing data.
- Total rollout allocations must not exceed the request budget. Campaign brief total budgets and testing allowances provide additional campaign context; testing allowance is not a mandate to spend.
- Keep any amount not supportably allocatable as `unallocated_budget_usd`. Test costs are not rollout allocations: the submission guide says unallocated is computed from rollout allocations alone.

### Evidence cutoff and qualification

- `as_of` is the cutoff for historical evidence. Do not rely on records reported after it.
- The qualifying outcome must match the request's exact `success_event` and the campaign brief's definition. An upstream funnel event (click, install, start) is not a qualifying outcome unless the request names it.
- Treat outcome/secondary rows as confirmed only when the evidence has settled by the cutoff. The JSON guide defines `confirmed`, `pending`, `unavailable`, `partial_window`, and `projected`; do not turn null/pending into zero.
- Compare spend and outcomes from matched deliveries/cohorts and the relevant reporting windows. Avoid summing replacement snapshots.
- Respect explicit attribution, fulfillment, return, cancellation, verification, stock, service, and qualification conditions in the brief, data definition, and request question.
- Secondary limits use the exact `secondary_operator` (`<=` or `>=`) and `secondary_limit_pct`. Report whether the limit is met, failed, or cannot be established.

### Creative and comparisons

- Join deliveries to `ads` by `ad_id`. Inspect text/image/video only when a creative detail could alter the recommendation. Cite the line, image detail, or exact video timestamp; video segment timestamps are relative to the original asset.
- Use completed comparison arms when relevant. The challenge requires describing movement in both primary and secondary metrics and whether the comparison changes the plan.
- Credit a specific creative element only if the comparison isolates it. If several elements vary, compare the full ads.
- Proposed tests must specify arms, what changes, what is held fixed, the result that changes the plan, and relevant costs/timing. When prices are supplied, include both arm costs and fees and check remaining budget after rollout; check delivery plus reporting timing if a result date is specified.
- Peer performance is a benchmark only when goal, audience, and measurement window are comparable; it is not proof of causal effect.

## Objective interpretation

The exact request counts are 418 `cost_per_outcome`, 30 `max_confirmed_outcomes`, and 52 `net_value`. There are 30 distinct qualifying-event names; the complete event-count mapping and campaign definitions are in [DATA_DICTIONARY.md](./DATA_DICTIONARY.md).

- `cost_per_outcome`: support the lowest cost per qualifying outcome with matched spend/outcome evidence. Campaign briefs for several events explicitly say to report spend and zero outcomes and leave the ratio blank for a zero-outcome cohort.
- `max_confirmed_outcomes`: prefer the larger qualifying count when evidence is settled. Some request questions instead specify fixed booking prices and a particular projection procedure; follow only the explicit request formula, label projected outcomes, and honor whole-booking/no-partial-block rules.
- `net_value`: use the request's explicit signed contribution/value, offer or incentive cost, reservation amount, and outcome definition. Some questions say the signed contribution already includes returns/offer credits; do not subtract them twice. Do not assume one universal `net_value` formula when values are missing or question wording differs.

These are calculation interpretations of the request/brief language, not an implemented optimizer. More detailed cautions and unresolved cases are in [DECISION_RULES.md](./DECISION_RULES.md).

## Exact output contract

Root `output.csv` must have exactly this header and order, and exactly 500 data records—one for each scored `case_id`:

```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

Every `_json` cell is a JSON array of objects; use `[]` for none. Use JSON `null` for pending/undefined values and numeric `0` for a confirmed measured zero. `output.csv` must be generated by running the solution through its API; do not hand-edit or patch rows. The final CSV uses UTF-8, LF line endings, and compact single-line JSON in populated JSON cells.

| Column | Required content |
|---|---|
| `case_id` | Scored request ID. |
| `allocations_json` | Array of placements with `ad_variant_id`, nested `scope: {"scope_id": ...}`, and `allocation_usd`. |
| `unallocated_budget_usd` | Request budget less rollout allocations. |
| `decision_metrics_json` | Per ad/scope `primary` and `secondary` metric objects with `name`, `value`, `unit`, and `status`; secondary also has `operator`, `limit`, and `meets_limit` (`true`, `false`, or `null`). |
| `creative_recommendations_json` | `ad_variant_id` (null for a new concept), `element`, `proposed_change`, and a `reference` when a specific creative location matters. |
| `comparisons_json` | Completed comparison (`status="analyzed"`, comparison/arm IDs, `varied`, `held_fixed`, and `finding`) or proposed test (`status="proposed"`, null comparison ID, arms and `decision_rule`). When prices are provided, include `estimated_cost_usd`, `available_for_test_usd`, and `fits_budget`; include `fits_deadline` only when the request gives a test-result date. Add sample-size, timing, or forecast details when relevant. |
| `evidence_refs_json` | Source IDs and the claim each supports (`source_id`, `detail`). |
| `rationale` | Brief explanation connecting objective, budget, evidence, and secondary limit. |

Consult the [JSON field guide](../dataset/output_json.md) for the complete worked examples and conditional fields.

## Evaluation and submission

Required uploads and local files:

1. `code.zip`: runnable agent, evaluator/tool code, prompts/config templates/dependency declaration, setup/reproduction README, scored agent traces, `evaluation/evaluation.md`, and `evaluation/usage_report.md`. No supplied dataset, installed dependencies, caches, credentials, or unrelated files.
2. `output.csv`: generated scored output.
3. `chat_transcript.zip`: root entries `log.txt` and `agent-trace.zip`.

`evaluation/evaluation.md` must contain one verdict per scored `case_id`, reviewing evidence retrieval/cutoff, metric/comparison reasoning, creative claims/test feasibility, and final eligibility/budget/secondary-limit compliance. `evaluation/usage_report.md` reports provider/model, call counts, input/output/total tokens, average tokens per request, and estimated total/per-request cost for the full run; give per-model breakdowns when applicable.

Expected archive shape:

```text
code.zip
├── runnable solution and dependencies at archive root
├── README and reproduction instructions
├── scored agent traces
└── evaluation/
    ├── evaluation.md
    └── usage_report.md

chat_transcript.zip
├── log.txt
└── agent-trace.zip
```

The archives must not contain the supplied dataset or credentials. `code.zip` is a fresh archive of staged solution files, not another archive nested inside it.

The checked local rules also require an append-only `log.txt`, trace export/review, no credentials in artifacts, a fresh code archive without an inner archive, and reproducible setup/run instructions. Current `code/main.py`, `code/evaluation/main.py`, `code/evaluation/evaluation.md`, and `code/evaluation/usage_report.md` are empty placeholders; no scored run, reports, or archives have been produced yet.

No explicit AI model/provider or external-API allowlist was found in the inspected local challenge documentation. Dependencies should still be limited to what the implementation requires, and secrets must not be included.

## Evidence sources and unresolved points

- Request and sample fields: `marketing_requests.csv`, `sample_marketing_requests.csv`.
- Output examples: `sample_output.csv`, `dataset/output_json.md`.
- Campaign qualification/total budget/testing allowance/deadline: `dataset/campaign_briefs/*.md`.
- Scope eligibility/cap: `case_scopes.sqlite`; per-ad/per-scope capacity: `ad_limits.sqlite`.
- Delivery and primary outcomes: `delivery_report.sqlite`, `outcome_reports.sqlite`.
- Protected metrics: `secondary_reports.sqlite`.
- Comparisons: `ab_tests.sqlite`; creative: `ads.sqlite` and `dataset/media/`; segment attention: `video_segment_metrics.sqlite`.
- The SQLite tables declare no foreign keys; use verified keys and validate joins.
- Null caps, unitless/null `remaining_capacity`, report replacement semantics, unusual question-level formulas, and time-dependent signed rates/terms require case-specific inspection; see the unresolved-question list in [DECISION_RULES.md](./DECISION_RULES.md).
