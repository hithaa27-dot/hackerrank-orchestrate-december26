# Data Dictionary

## Scope and verified inventory

This dictionary describes the participant-facing dataset and the implementation inputs after read-only inspection on 2026-12-12. The data files were not edited. CSV values are strings at the file boundary; consumers must parse dates, amounts, counts, and percentages explicitly.

| Resource | Verified contents |
|---|---|
| `dataset/marketing_requests.csv` | 500 scored rows; 500 unique `case_id`; 30 campaign IDs |
| `dataset/sample_marketing_requests.csv` | 37 rows; IDs `case_01` through `case_35`, plus `case_636` and `case_637` |
| `dataset/sample_output.csv` | 37 worked rows, matching the 37 sample request IDs |
| `dataset/output.csv` | Header template, zero data rows |
| `dataset/campaign_briefs/*.md` | 30 briefs |
| SQLite databases | Eight files; one data table in each |
| Media files | 88 distinct referenced files: 60 JPG and 28 MP4 |

Request `as_of` dates range from 2026-01-13 to 2026-12-20; `decision_deadline` dates range from 2026-01-17 to 2026-12-23. Request budgets range from USD 120 to USD 215.

## CSV schemas

### `marketing_requests.csv` and `sample_marketing_requests.csv`

Both use this exact header:

```text
case_id,campaign_id,question,as_of,decision_deadline,budget_usd,objective,success_event,outcome_value_usd,incentive_cost_usd,secondary_metric,secondary_operator,secondary_limit_pct
```

| Column | Meaning and observed notes |
|---|---|
| `case_id` | Unique request identifier; key into `case_scopes.case_id`. |
| `campaign_id` | Key into the `Campaign ID` in a campaign brief and the client ads in `ads.campaign_id`. |
| `question` | Free-text instructions. May add measurement rules, fixed booking amounts, rounding, stock/service constraints, test costs, or timing not represented in other columns. |
| `as_of` | Historical evidence cutoff for this decision. |
| `decision_deadline` | Client decision/result deadline; distinguish it from the evidence cutoff and campaign brief's relative deadline. |
| `budget_usd` | USD budget for this request. Values are CSV text and require numeric parsing. |
| `objective` | One of `cost_per_outcome`, `max_confirmed_outcomes`, or `net_value`. |
| `success_event` | Exact requested qualifying-event name; match it to `outcome_reports.event`, not to a loosely similar funnel event. |
| `outcome_value_usd` | Optional request-specific value per outcome. Empty on 464/500 scored rows; populated only on `net_value` rows in this file. |
| `incentive_cost_usd` | Optional request-specific per-outcome incentive cost. Empty on 490/500 scored rows; populated only on `net_value` rows in this file. |
| `secondary_metric` | Exact protected metric name; match `secondary_reports.metric`. |
| `secondary_operator` | Threshold operator. Observed: `<=` on 490 requests and `>=` on 10. |
| `secondary_limit_pct` | Numeric limit/target in percent units; use the request's operator, not an assumed upper bound. |

Representative scored rows:

- `case_36`, `campaign_02`, objective `net_value`, event `net_fulfilled_featured_apple_unit`, `as_of=2026-12-16`, budget USD 125. Its question gives signed per-unit contributions of USD 22 for `ad_09` and USD 25 for `ad_11`, effective 2026-12-15, already net of returns and offer credits.
- `case_37`, `campaign_21`, objective `cost_per_outcome`, event `fulfilled_first_app_order_from_new_install`, `as_of=2026-10-15`, budget USD 130, secondary `seven_day_uninstall_rate <= 10`.

Representative sample rows:

- `case_01`, Starbucks (`campaign_03`), asks to use a completed Boston comparison and cutoff-visible Seattle reports, and to propose one opening-shot test.
- `case_02`, IKEA (`campaign_01`), explicitly warns that city alone does not establish eligible audience/placement; its scopes include two different Chicago records.

### `sample_output.csv` and the `dataset/output.csv` template

Both headers use the exact required order:

```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

`sample_output.csv` has 37 records. `dataset/output.csv` has only the header and no data records.

## Objectives and qualifying events in all 500 requests

Counts are request-row counts, grouped by the exact `objective` and `success_event` values.

### `cost_per_outcome` — 418 requests

| `success_event` | Requests |
|---|---:|
| `attended_eligible_kangoo_e_tech_test_drive` | 14 |
| `attended_qualified_token_spend_demo` | 16 |
| `confirmed_eligible_gift_claim` | 16 |
| `confirmed_eligible_kit_request` | 16 |
| `eligible_attributed_first_app_open` | 16 |
| `first_completed_assigned_test_mode_checkout` | 18 |
| `first_completed_eligible_trade_in_estimate` | 16 |
| `first_confirmed_two_channel_cross_post` | 16 |
| `first_fulfilled_attributed_app_order` | 12 |
| `first_paid_delivered_eligible_app_order` | 18 |
| `first_submitted_review_of_passing_agent_change` | 16 |
| `first_verified_assigned_workflow_after_install` | 16 |
| `four_distinct_lines_active_and_ports_complete` | 14 |
| `fulfilled_eligible_first_grocery_order` | 14 |
| `fulfilled_featured_multipack_order` | 18 |
| `fulfilled_first_app_order_from_new_install` | 16 |
| `fulfilled_paid_featured_tiramisu_drink_order` | 14 |
| `retained_eligible_air_monarch_iv_order` | 14 |
| `retained_eligible_fold8_switcher_order` | 14 |
| `retained_eligible_soundgear_clips_order` | 16 |
| `retained_eligible_stack_case_order` | 14 |
| `retained_order_with_featured_creme_bar` | 14 |
| `unique_confirmed_ai_factory_guide_download` | 16 |
| `unique_confirmed_intended_guide_download` | 16 |
| `verified_eligible_in_store_purchase` | 18 |
| `verified_first_published_working_project` | 16 |
| `verified_first_sandbox_campaign_published` | 14 |

### `max_confirmed_outcomes` — 30 requests

| `success_event` | Requests |
|---|---:|
| `attended_eligible_kangoo_e_tech_test_drive` | 2 |
| `first_fulfilled_attributed_app_order` | 4 |
| `four_distinct_lines_active_and_ports_complete` | 2 |
| `net_fulfilled_featured_apple_unit` | 18 |
| `retained_eligible_fold8_switcher_order` | 2 |
| `verified_first_sandbox_campaign_published` | 2 |

### `net_value` — 52 requests

| `success_event` | Requests |
|---|---:|
| `fulfilled_eligible_first_grocery_order` | 2 |
| `fulfilled_paid_featured_tiramisu_drink_order` | 2 |
| `net_fulfilled_featured_apple_unit` | 2 |
| `retained_eligible_air_monarch_iv_order` | 2 |
| `retained_eligible_coastal_collection_order` | 20 |
| `retained_eligible_playset_order` | 20 |
| `retained_eligible_stack_case_order` | 2 |
| `retained_order_with_featured_creme_bar` | 2 |

Across the three objectives, there are 30 distinct event names. `outcome_reports` also contains funnel events; those are not interchangeable with the request's qualifying event.

## Campaign brief index

All 30 briefs were read. Budgets/testing allowances below are campaign-level figures; use the request's own `budget_usd` and question for the current decision. The linked brief is authoritative for the complete audience, qualification, and timing language.

| Campaign / brief | Primary goal and qualifying outcome (brief summary) | Total / test allowance | Decision timing (brief summary) |
|---|---|---:|---|
| `campaign_01` · [IKEA](../dataset/campaign_briefs/ikea.md) | Cost per unique eligible kit request confirmed in fulfillment log | $600 / $300 | Within 72 hours |
| `campaign_02` · [Target](../dataset/campaign_briefs/target.md) | Net fulfilled featured Apple units; paid/fulfilled units, subtract cancellations and returns | $650 / $320 | Within 72 hours, or sooner if holiday fulfillment closes |
| `campaign_03` · [Starbucks](../dataset/campaign_briefs/starbucks.md) | Cost per first fulfilled in-app order from attributed new install, with stated 24h/48h attribution windows | $580 / $280 | Within 48 hours |
| `campaign_04` · [Cadbury](../dataset/campaign_briefs/cadbury.md) | Cost per confirmed free-gift claim | $640 / $320 | Within 48h and before 2026-12-20 promotion close |
| `campaign_05` · [Postman](../dataset/campaign_briefs/postman.md) | Cost per unique confirmed guide download, intended PDF delivered within 48h | $560 / $280 | Within 72 hours |
| `campaign_06` · [AT&T](../dataset/campaign_briefs/att.md) | Cost per qualifying household with four active lines and required ports within seven days | $700 / $350 | Within four days |
| `campaign_07` · [DailyObjects](../dataset/campaign_briefs/dailyobjects.md) | Cost per retained eligible Stack Leatherette case order | $460 / $230 | Within 48h, before stock refresh |
| `campaign_08` · [Apple](../dataset/campaign_briefs/apple.md) | Cost per completed eligible trade-in estimate | $780 / $390 | Within four days, before modeled values change |
| `campaign_09` · [Samsung](../dataset/campaign_briefs/samsung.md) | Cost per retained Fold8 switcher order | $620 / $310 | Within three days, before promotion changes |
| `campaign_10` · [NVIDIA](../dataset/campaign_briefs/nvidia.md) | Cost per unique confirmed AI factory guide download | $800 / $400 | Within three days |
| `campaign_11` · [Barnes & Noble](../dataset/campaign_briefs/barnes-and-noble.md) | Net contribution from fulfilled playset orders after returns and ad spend | $440 / $220 | Within three days, before last gift-delivery date |
| `campaign_12` · [Ramp](../dataset/campaign_briefs/ramp.md) | Cost per attended qualified demo | $770 / $380 | Within four days, after attendance settles |
| `campaign_13` · [Fanout](../dataset/campaign_briefs/fanout.md) | Cost per first confirmed cross-post reaching publication on both channels | $560 / $280 | Within three days, after posts settle |
| `campaign_14` · [DraftKings](../dataset/campaign_briefs/draftkings.md) | Cost per eligible first app open after attributed new install | $600 / $300 | Within two days, before game window |
| `campaign_15` · [Red Bull](../dataset/campaign_briefs/red-bull.md) | Cost per verified paid/fulfilled featured multipack order | $720 / $360 | Within three days, before holiday fulfillment closes |
| `campaign_16` · [Amul](../dataset/campaign_briefs/amul.md) | Cost per verified in-store purchase confirmed by synthetic receipt | $450 / $220 | Within two days, before weekend promotion |
| `campaign_17` · [Renault](../dataset/campaign_briefs/renault.md) | Cost per attended eligible Kangoo E-Tech test drive | $810 / $420 | Within four days, before dealer appointments release |
| `campaign_18` · [Amazon](../dataset/campaign_briefs/amazon.md) | Cost per fulfilled first grocery order from eligible new customer | $640 / $320 | Within four days and after comparison orders settle |
| `campaign_19` · [Flipkart](../dataset/campaign_briefs/flipkart.md) | Cost per first paid/delivered eligible app order | $670 / $330 | Within three days, before offer changes |
| `campaign_20` · [Nike](../dataset/campaign_briefs/nike.md) | Cost per retained Air Monarch IV order | $540 / $270 | Within three days, use settled returns |
| `campaign_21` · [PUMA](../dataset/campaign_briefs/puma.md) | Cost per fulfilled first app order after attributed new install | $740 / $370 | Within four days, before featured drop expires |
| `campaign_22` · [CHAGEE](../dataset/campaign_briefs/chagee.md) | Cost per fulfilled paid featured-drink order, deduplicated by order ID | $480 / $240 | Within two days, before pickup promotion |
| `campaign_23` · [Stripe](../dataset/campaign_briefs/stripe.md) | Cost per first completed test-mode checkout | $620 / $310 | Within three days, use settled test events |
| `campaign_24` · [Lovable](../dataset/campaign_briefs/lovable.md) | Cost per verified first published project | $600 / $300 | Within three days, after checks settle |
| `campaign_25` · [JBL](../dataset/campaign_briefs/jbl.md) | Cost per retained Soundgear Clips order | $570 / $280 | Within three days, before stock refresh |
| `campaign_26` · [Bose](../dataset/campaign_briefs/bose.md) | Net contribution from eligible Coastal Collection orders after returns and ad spend | $690 / $340 | Within three days, before stock allocation |
| `campaign_27` · [Hershey's](../dataset/campaign_briefs/hersheys.md) | Cost per retained order containing a featured Creme Bar | $620 / $310 | Within four days, before retailer promotion |
| `campaign_28` · [LinkedIn](../dataset/campaign_briefs/linkedin.md) | Cost per verified first sandbox campaign publication | $510 / $250 | Within three days, after outcomes settle |
| `campaign_29` · [Cursor](../dataset/campaign_briefs/cursor.md) | Cost per first verified review of a passing agent change | $660 / $330 | Within three days, after verification |
| `campaign_30` · [GitHub](../dataset/campaign_briefs/github.md) | Cost per first verified completed workflow after install | $530 / $260 | Within three days, after workflow verification |

## SQLite schemas

Notation: `!` = declared `NOT NULL`; `?` = nullable; `PK(n)` = primary-key position. SQLite types below are the declared types, not stricter application-level guarantees. Each database had no declared foreign keys.

### `ab_tests.sqlite` — `ab_tests` (210 rows)

`comparison_id TEXT! PK(1)`, `arm_id TEXT! PK(2)`, `delivery_id TEXT! PK(3)`, `assignment_method TEXT!`, `changed_element TEXT!`, `held_fixed TEXT!`, `reported_on TEXT!`.

Example: `ab-test_01`, `arm_01`, `delivery_01`, reported `2026-06-03`; the record documents assignment, changed creative, and held-fixed conditions.

### `ad_limits.sqlite` — `ad_limits` (792 rows)

`limit_id TEXT! PK(1)`, `scope_id TEXT!`, `ad_id TEXT!`, `max_spend_usd REAL?`, `remaining_capacity INTEGER?`, `effective_on TEXT!`, `reported_on TEXT!`, `reason TEXT!`.

Examples: `ad-limit_01` applies to `scope_110` + `ad_12`, caps additional spend at USD 55 and reports capacity 12; `ad-limit_02` caps `scope_114` + `ad_71` at USD 0 because the creative names another market.

### `ads.sqlite` — `ads` (221 rows)

`ad_id TEXT! PK(1)`, `campaign_id TEXT!`, `ad_copy TEXT?`, `cta TEXT?`, `media_path TEXT! DEFAULT ''`, `ad_source TEXT!`, `brand TEXT!`.

Example: `ad_28` belongs to `campaign_06`, source `campaign`, brand AT&T, with a copy/CTA and a relative media path. Catalog totals: 207 `campaign` ads and 14 `peer` ads.

### `case_scopes.sqlite` — `case_scopes` (1,239 rows)

`scope_id TEXT! PK(1)`, `case_id TEXT?`, `country TEXT!`, `region TEXT?`, `audience TEXT!`, `platform TEXT!`, `channel TEXT!`, `device TEXT?`, `os TEXT?`, `language TEXT?`, `age_band TEXT?`, `eligible INTEGER?`, `max_spend_usd REAL?`.

Example: `scope_01` is a Seoul Facebook scope for `case_10`, with `eligible=0`; `scope_110` is an eligible Boston iPhone audience scope for `case_01`, with a USD 70 scope cap.

### `delivery_report.sqlite` — `delivery_report` (2,155 rows)

`delivery_id TEXT! PK(1)`, `scope_id TEXT!`, `delivery_date TEXT!`, `impressions INTEGER!`, `clicks INTEGER!`, `interactions INTEGER?`, `video_starts INTEGER?`, `spend_usd REAL!`, `ad_id TEXT!`.

Example: `delivery_01` joined to `scope_110` and `ad_13`, delivered 6,400 impressions, 168 clicks, 245 interactions, 1,040 video starts, and USD 72 spend on `2026-05-26`.

### `outcome_reports.sqlite` — `outcome_reports` (4,571 rows)

`report_id TEXT! PK(1)`, `delivery_id TEXT!`, `event TEXT!`, `stage TEXT!`, `count INTEGER?`, `reported_on TEXT!`, `settles_on TEXT?`, `measurement_definition TEXT?`.

Example: `outcome-report_01` is `attributed_new_install` / `funnel` for `delivery_01`, count 25, reported `2026-05-29`. Example pending record `outcome-report_2514` has `count=NULL`, `reported_on=2026-12-13`, `settles_on=2026-12-20`.

### `secondary_reports.sqlite` — `secondary_reports` (2,193 rows)

`report_id TEXT! PK(1)`, `delivery_id TEXT!`, `metric TEXT!`, `numerator INTEGER?`, `denominator INTEGER?`, `window_days INTEGER!`, `reported_on TEXT!`, `settles_on TEXT?`.

Example: `secondary-report_01` for `delivery_01` reports `seven_day_uninstall_rate`, numerator 3 / denominator 25, `window_days=7`, reported `2026-06-03`.

### `video_segment_metrics.sqlite` — `video_segment_metrics` (594 rows)

`segment_report_id TEXT! PK(1)`, `delivery_id TEXT!`, `segment_start_ms INTEGER!`, `segment_end_ms INTEGER!`, `playbacks_at_start INTEGER!`, `playbacks_at_end INTEGER!`, `cta_clicks INTEGER?`, `reported_on TEXT!`.

Example: `video-segment_01` for `delivery_03` covers 0–3,000 ms, with 1,180 playbacks at start, 690 at end, and 14 CTA clicks.

## Requested secondary metrics

There are 33 distinct secondary metric names on requests. Counts below are request rows, not distinct campaigns:

| Metric | Requests | Metric | Requests |
|---|---:|---|---:|
| `approved_poster_share_of_qr_entries` | 2 | `coastal_collection_return_rate` | 20 |
| `correct_practice_org_share_of_workflow_starts` | 2 | `dealer_no_show_rate` | 16 |
| `eligible_air_monarch_iv_return_rate` | 16 | `eligible_case_return_rate` | 16 |
| `eligible_fold8_return_rate` | 16 | `eligible_soundgear_clips_return_rate` | 16 |
| `failed_guide_delivery_rate` | 30 | `featured_bar_substitution_rate` | 16 |
| `first_attempt_assigned_test_link_share` | 2 | `first_exercise_test_failure_rate` | 16 |
| `first_order_delivery_failure_rate` | 18 | `first_sandbox_publish_failure_rate` | 16 |
| `install_eligibility_rejection_rate` | 16 | `intended_audience_share_of_delivered_guides` | 2 |
| `invalid_campaign_code_rate` | 18 | `invalid_estimate_rate` | 16 |
| `kit_eligibility_rejection_rate` | 16 | `late_gift_delivery_rate` | 20 |
| `late_gift_fulfillment_rate` | 20 | `live_mode_misrouting_rate` | 16 |
| `number_transfer_failure_rate` | 16 | `paid_pickup_cancellation_rate` | 16 |
| `post_publish_verification_failure_rate` | 16 | `qualified_demo_no_show_rate` | 14 |
| `rejected_eligible_area_claim_rate` | 14 | `seven_day_uninstall_rate` | 32 |
| `stock_related_cancellation_rate` | 18 | `substitution_rate` | 16 |
| `target_company_share_of_booked_demos` | 2 | `two_channel_publication_failure_rate` | 16 |
| `workflow_verification_failure_rate` | 14 |  |  |

The report database has 61 distinct metric names in total, so some report metrics are not requested in this CSV. Check the report numerator, denominator, window, and request wording; names alone are not a complete measurement definition.
