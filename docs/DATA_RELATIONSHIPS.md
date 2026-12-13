# Data Relationships and Evidence Flow

This document records observed joins and relationship checks across the supplied files. The SQLite schemas declare **no foreign keys**; the joins below are logical key relationships verified against current data, not database-enforced constraints.

## Relationship map

```text
marketing_requests.csv
  case_id ----------------------> case_scopes.case_id
  campaign_id ------------------> campaign_briefs Campaign ID
  campaign_id ------------------> ads.campaign_id (client campaign ads)

case_scopes.scope_id -----------> delivery_report.scope_id
delivery_report.ad_id ----------> ads.ad_id
delivery_report.delivery_id ----> outcome_reports.delivery_id
delivery_report.delivery_id ----> secondary_reports.delivery_id
delivery_report.delivery_id ----> ab_tests.delivery_id
delivery_report.delivery_id ----> video_segment_metrics.delivery_id

(ad_limits.scope_id, ad_limits.ad_id)
  ------------------------------> case_scopes.scope_id + ads.ad_id
```

`case_id` is not a column in `delivery_report`; retrieve its scopes first, then join deliveries by `scope_id`. `campaign_id` on an ad is not a case key. `ad_source` separates client-campaign ads (`campaign`) from peer ads (`peer`).

## Verified join coverage

Read-only join checks found zero unmatched references for:

- All 500 scored request IDs and all 37 sample request IDs into `case_scopes.case_id`.
- All request campaign IDs into the `Campaign ID` values parsed from the 30 briefs.
- `delivery_report.scope_id` into `case_scopes.scope_id`.
- `delivery_report.ad_id` into `ads.ad_id`.
- Both `ad_limits.scope_id` and `ad_limits.ad_id` into their respective scope/ad rows.
- `delivery_id` from each of `outcome_reports`, `secondary_reports`, `ab_tests`, and `video_segment_metrics` into `delivery_report.delivery_id`.
- Every media path referenced by the ad catalog into a file under `dataset/media/` after splitting newline-separated `media_path` entries.

Current cardinalities:

| Entity | Verified count / observation |
|---|---|
| Request-scoped case IDs in `case_scopes` | 537 distinct non-null IDs: 500 scored plus 37 sample; one to four scopes per case |
| `case_scopes` rows | 1,239 total; 45 have null `case_id`, null `eligible`, and no scope cap |
| Scope eligibility | 726 `eligible=1`, 468 `eligible=0`, 45 `eligible=NULL` |
| Scope spend caps | 646 non-null `max_spend_usd`; 593 null |
| `delivery_report` | 2,155 rows, 1,236 distinct scopes, 221 distinct ads; three scope rows have no delivery |
| `ads` | 221 rows: 207 `campaign`, 14 `peer`; client ads cover all 30 campaign IDs |
| Ad media references | 213 ads have nonempty paths; 80 distinct path strings expand to 240 path references and 88 distinct existing files; eight ads have an empty media path |

Null `case_id` scopes are unassigned reference scopes, not a substitute for a request-specific eligible scope. Only `eligible=1` is an affirmative eligibility value; null is not equivalent to eligible. Null spend caps do not establish that spend is unlimited.

## Report and creative joins

- One `delivery_report` row is identified by `delivery_id` and carries its `scope_id`, `ad_id`, delivery date, impressions, clicks, optional interactions/video starts, and spend.
- `ads` resolves that ad ID into campaign/source/brand, ad copy, CTA, and relative `media_path`. Some path values contain multiple newline-delimited files (for example a carousel); resolve each line separately. The media assets were counted and path-checked, not visually inspected in this stage.
- `outcome_reports` may contain multiple records for one `(delivery_id, event, stage)` across reporting dates. There are 167 such repeated key groups, and no repeated `(delivery_id,event,stage,reported_on)` groups. These are dated snapshots/updates, not counts to add blindly.
- `secondary_reports` likewise has 76 repeated `(delivery_id,metric)` groups across dates; there are no repeated `(delivery_id,metric,reported_on)` groups.
- Each A/B row ties a `comparison_id`, `arm_id`, and `delivery_id` to the design text (`assignment_method`, `changed_element`, `held_fixed`). There are 98 distinct comparison IDs, two arm IDs reused across comparisons, and 210 arm-delivery rows. Each observed comparison has two arms and two or three delivery rows.
- `video_segment_metrics.delivery_id` links a segment window to the delivery. There are 594 segment records over 270 distinct deliveries. The problem statement defines these timestamps relative to the original video.
- `ad_limits` is keyed by `limit_id`, not by `(scope_id,ad_id)`. There are 194 scope/ad pairs with multiple dated limit rows; select only the applicable record(s) known and effective at the request cutoff and inspect `reason`.

## Reporting-time behavior

`reported_on` is present on outcome, secondary, A/B, ad-limit, and video records. `delivery_date` records delivery timing; `effective_on` records ad-limit validity; `settles_on` signals an outcome/secondary settlement date.

Observed ranges:

| Field | Earliest | Latest |
|---|---|---|
| Delivery date | 2025-02-18 | 2026-12-09 |
| Outcome report date | 2025-02-19 | 2026-12-22 |
| Outcome settlement date (non-null) | 2026-01-12 | 2026-12-20 |
| Secondary report date | 2025-02-21 | 2026-12-25 |
| Secondary settlement date (non-null) | 2026-01-18 | 2026-12-23 |
| Ad-limit effective date / report date | 2026-01-08 / 2026-01-08 | 2026-12-21 / 2026-12-17 |
| A/B report date | 2025-07-28 | 2026-12-17 |
| Video segment report date | 2026-02-05 | 2026-12-12 |

The scored requests' latest `as_of` is 2026-12-20. Three outcome and three secondary rows have `reported_on` after that maximum cutoff; request-specific cutoffs are earlier for most cases. For example, `outcome-report_1955` is reported 2026-12-19 and cannot be used for a request with an earlier cutoff. `outcome-report_2514` was reported 2026-12-13 but has a null count and settles 2026-12-20; it is not confirmed at a 2026-12-16 cutoff.

## Worked sample audit

All 37 sample request IDs match a row in `sample_output.csv`. Every JSON column parsed as an array; every output allocation referenced a scope belonging to that case with `eligible=1` and an existing ad ID. For every sample, `sum(allocations_json[].allocation_usd) + unallocated_budget_usd` equals the request budget within cent tolerance.

Aggregate sample facts:

- Total request budgets: USD 5,827; allocations: USD 4,407; unallocated: USD 1,420.
- 59 allocation objects, 270 decision-metric objects, 7 creative recommendations, 9 comparisons (2 `analyzed`, 7 `proposed`), and 752 evidence references.
- Sample objectives: 34 `cost_per_outcome`, 1 `max_confirmed_outcomes`, 2 `net_value`.
- All 270 primary metric objects are marked `confirmed`; secondary metric objects include 206 `confirmed` and 64 `pending`.
- `case_13` keeps its full USD 200 budget unallocated; `case_34` has a zero budget and no allocation. These examples show that an allocation is not required merely because a request exists.

Stage 3 analyzed all 37 sample requests against the current evidence and produced 270 per-delivery primary results, all with `unavailable` status under the settled-only rule in `DECISION_RULES.md`. This conflicts with the sample output's 270 `confirmed` primary statuses. The analyzer follows the settled-only rule; reconcile this reference-output discrepancy before using its statuses to build scored output.

Per-case audit (`A` = analyzed comparison, `P` = proposed comparison; unallocated amounts are USD):

| Case | Campaign | Objective | Allocations | Unallocated | Comparison |
|---|---|---|---:|---:|---|
| `case_01` | `campaign_03` | cost_per_outcome | 2 | 15 | A + P |
| `case_02` | `campaign_01` | cost_per_outcome | 2 | 17 | — |
| `case_03` | `campaign_02` | max_confirmed_outcomes | 1 | 112 | — |
| `case_04` | `campaign_03` | cost_per_outcome | 1 | 84 | — |
| `case_05` | `campaign_04` | cost_per_outcome | 2 | 21 | — |
| `case_06` | `campaign_05` | cost_per_outcome | 2 | 0 | — |
| `case_07` | `campaign_06` | cost_per_outcome | 2 | 57 | — |
| `case_08` | `campaign_07` | cost_per_outcome | 1 | 49 | — |
| `case_09` | `campaign_08` | cost_per_outcome | 2 | 36 | — |
| `case_10` | `campaign_09` | cost_per_outcome | 2 | 0 | — |
| `case_11` | `campaign_10` | cost_per_outcome | 2 | 56 | — |
| `case_12` | `campaign_11` | net_value | 2 | 0 | — |
| `case_13` | `campaign_12` | cost_per_outcome | 0 | 200 | — |
| `case_14` | `campaign_13` | cost_per_outcome | 2 | 3 | — |
| `case_15` | `campaign_14` | cost_per_outcome | 1 | 101 | — |
| `case_16` | `campaign_15` | cost_per_outcome | 3 | 36 | — |
| `case_17` | `campaign_16` | cost_per_outcome | 2 | 0 | — |
| `case_18` | `campaign_17` | cost_per_outcome | 2 | 54 | — |
| `case_19` | `campaign_18` | cost_per_outcome | 1 | 101 | — |
| `case_20` | `campaign_19` | cost_per_outcome | 2 | 23 | — |
| `case_21` | `campaign_20` | cost_per_outcome | 2 | 0 | — |
| `case_22` | `campaign_21` | cost_per_outcome | 2 | 44 | — |
| `case_23` | `campaign_22` | cost_per_outcome | 1 | 60 | — |
| `case_24` | `campaign_23` | cost_per_outcome | 2 | 0 | — |
| `case_25` | `campaign_24` | cost_per_outcome | 1 | 106 | — |
| `case_26` | `campaign_25` | cost_per_outcome | 3 | 0 | — |
| `case_27` | `campaign_26` | net_value | 2 | 27 | — |
| `case_28` | `campaign_27` | cost_per_outcome | 2 | 23 | — |
| `case_29` | `campaign_28` | cost_per_outcome | 1 | 49 | — |
| `case_30` | `campaign_29` | cost_per_outcome | 2 | 36 | P |
| `case_31` | `campaign_30` | cost_per_outcome | 2 | 0 | — |
| `case_32` | `campaign_22` | cost_per_outcome | 1 | 0 | A + P |
| `case_33` | `campaign_19` | cost_per_outcome | 1 | 0 | P |
| `case_34` | `campaign_03` | cost_per_outcome | 0 | 0 | P |
| `case_35` | `campaign_17` | cost_per_outcome | 1 | 20 | — |
| `case_636` | `campaign_30` | cost_per_outcome | 1 | 60 | P |
| `case_637` | `campaign_30` | cost_per_outcome | 1 | 30 | P |

Example trace — `case_01` (Starbucks):

- `scope_110` is Boston and `scope_29` is Seattle; both are eligible for the case.
- Output allocates USD 55 to `ad_12` in Boston and USD 110 to `ad_13` in Seattle, leaving USD 15 of the USD 180 request budget unallocated.
- `ad-limit_01` sets the Boston `ad_12` cap at USD 55. The sample reports Boston `ad_13` at USD 6 cost per outcome but a 12% uninstall rate against a 10% ceiling; Boston `ad_12` is USD 9 and 4%. Seattle `ad_13` is USD 6 and 3.33%; Seattle `ad_12` is pending.
- The output analyzes completed `ab-test_01`, proposes a Seattle opening-shot test, and cites the video opening at approximately 00:03–00:04.

Example scope conflict — `case_02` (IKEA): `scope_35` is Chicago but has `eligible=0`; `scope_40` is also Chicago, targets the same dresser-owner audience, is eligible, and has a USD 77 scope cap. New York City `scope_54` is eligible with a USD 77 cap. Region text alone does not determine eligibility.

## Verified examples and limits

- `case_scopes` stores both scope facts and case-specific eligibility. A scope can be in a nominally eligible city yet be rejected because audience, platform, channel, or other dimensions differ.
- `ad_limits` has `max_spend_usd` from USD 0 to USD 160. All 792 rows have a numeric `max_spend_usd`; 21 are zero. Only 18 rows have `remaining_capacity`; 17 of those are zero and the maximum is 12.
- `ad-limit_02` (`scope_114`,`ad_71`) is a zero-spend limit because the creative names the other market's parlour. `ad-limit_07` is zero because a Renault dealer route has no eligible appointments. `ad-limit_05` caps stock-constrained `ad_69` at USD 30.
- `scope_id`/`ad_id` are the logical pair for the ad cap. The pair can have dated records that change the amount; `ad-limit_09`, `_10`, `_11` for `scope_287` + `ad_01` show provisional USD 91, then signed USD 47, then revised USD 42 clearances. Use dates and reason rather than selecting the largest cap.

## Evidence retrieval implementation

`meraki.intelligence.retrieve_evidence(request, dataset_dir=None)` returns an `EvidenceBundle` with deterministic `EvidenceItem` and `EvidenceIssue` tuples. Each item carries a stable ID, source/reference, campaign/ad/scope IDs when available, metric/value, reporting dates, scope eligibility, a categorical quality, and source-specific details. It reads databases through the existing read-only connection helper.

- Only request-specific scopes with `eligible=1` contribute performance evidence. Ineligible and unknown scopes remain visible as scope facts and diagnostics, but their delivery records are not queried.
- Client campaign ads are retrieved from `ads.campaign_id`; peer ads delivered in an eligible scope are retained with `peer_benchmark_only` quality. Other campaigns' client ads are excluded.
- Deliveries, report publication dates, A/B records, video segment reports, and ad-limit report/effective dates are filtered against request `as_of`. Future records are omitted and referenced in issues.
- Outcome and secondary records are grouped by their logical delivery/event/stage or delivery/metric key. The latest report snapshot available by `as_of` is returned, never added to earlier snapshots. Disagreeing records at the latest report date are all retained with `conflicting` quality and an error issue; earlier snapshots are referenced as superseded.
- For reports, quality distinguishes `settled` (settlement date at or before cutoff), `pending` (settlement date after cutoff), `reported` (non-null value with no settlement date supplied), and `incomplete` (missing value without a future settlement date). A retrieved event remains tagged with its original stage; a funnel stage is not silently promoted to an outcome.
- Applicable ad-limit evidence is chosen by latest `effective_on`, then latest `reported_on`, among records with both dates at/before cutoff. Conflicts at that latest date are surfaced rather than resolved by selecting a larger cap. Scope caps that are null and missing ad-limit rows are reported as unavailable.
- Creative retrieval reads ad copy/CTA and checks media file path, extension, and byte size only; it does not load image/video contents. Video segment evidence includes the supplied timestamp and playback/CTA metadata. Missing and unsafe asset paths are diagnosed.

The retriever does not calculate objective metrics, infer creative content, decide whether a reported value is causally comparable, or allocate budget. Those remain downstream responsibilities.

The Stage 3 `meraki.intelligence.analyze_campaign_metrics(request, evidence_bundle)` layer consumes this bundle without additional dataset access. Delivery-linked `EvidenceItem` records expose `delivery_id` so outcome, secondary, A/B, and video records are matched to the exact delivery rather than inferred from ad/scope/date. Request, scope, ad, brief, asset, and ad-limit evidence has no delivery ID.

Metric analysis is per delivery cohort. It calculates cost per outcome only from matched spend and settled exact-event outcome counts, counts settled outcomes for `max_confirmed_outcomes`, evaluates secondary numerator/denominator rates with the request's operator, and calculates `net_value` only when both per-outcome economics fields are explicit. Completed A/B arms retain their delivery-level metrics; the analyzer does not declare causal winners or allocate budget. Free-text-only projections and missing economic terms are reported as unavailable rather than inferred.

The creative layer, `meraki.intelligence.analyze_creative_intelligence`, joins client ad records to media metadata by `ad_id`, delivery and video-segment observations by `delivery_id`, and eligible audience facts by `scope_id`. It calculates descriptive CTR and segment retention only from available numeric fields, and can consume the Stage 3 metrics result to report settled objective/secondary evidence and completed comparison arms. It never opens image/video files; recommendations are explicitly labeled test hypotheses or evidence gaps, not observed creative effects.
