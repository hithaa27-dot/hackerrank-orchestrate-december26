# merAkI Work Summary

This document records the repository review, dataset analysis, Python scaffold, and data-ingestion work completed through December 12, 2026. It describes completed investigation and implementation; it does not claim that a campaign decision engine or scored submission has been built.

## Project and challenge review

The project is merAkI, an AI Creative Intelligence & Campaign Decision Platform being prepared for HackerRank Orchestrate December 2026. The challenge asks for marketing-budget and campaign decisions based on the request, eligible evidence, campaign constraints, and output contract. The official local requirements reviewed were [problem_statement.md](../problem_statement.md), [dataset/output_json.md](../dataset/output_json.md), [SUBMISSION.md](../SUBMISSION.md), [AGENTS.md](../AGENTS.md), and the existing [README.md](../README.md).

The requirements review covered the 500 scored requests, objectives and metric constraints, campaign briefs and eligibility limits, budgets and unallocated funds, evidence cutoffs such as `as_of`, comparisons and A/B-test evidence, output CSV/JSON requirements, and submission artifacts. Rules were separated from recommendations, and unresolved calculation/date ambiguities were noted rather than turned into assumed formulas.

## Dataset inspection and findings

The read-only inventory found:

- Four CSV files: `marketing_requests.csv`, `sample_marketing_requests.csv`, `sample_output.csv`, and the `output.csv` template.
- Eight SQLite databases: `ab_tests.sqlite`, `ads.sqlite`, `ad_limits.sqlite`, `case_scopes.sqlite`, `delivery_report.sqlite`, `outcome_reports.sqlite`, `secondary_reports.sqlite`, and `video_segment_metrics.sqlite`.
- Thirty campaign brief Markdown files.
- Eighty-eight media assets in total: 60 JPGs and 28 MP4s. The assets were inventoried, not individually inspected.
- 500 scored requests and 37 sample requests/outputs.

The sample and report analysis recorded these findings:

- The three observed objectives are `cost_per_outcome` (418 requests), `max_confirmed_outcomes` (30), and `net_value` (52).
- `outcome_reports` contains 4,571 rows across `funnel` and `outcome` stages. It contains multiple snapshots/revisions; replacing snapshots should not be summed together. Evidence must be limited by each request's `as_of` cutoff.
- `secondary_reports` contains 2,193 rows and 61 metric names. Some metrics have null numerators while unsettled. Numerator/denominator meaning depends on the metric definition.
- Delivery, spend, impressions, clicks, interactions, video metrics, outcome reports, and secondary reports are spread across their respective databases; they are evidence sources, not proof of causal impact by themselves.
- The 37 sample outputs were checked against their requests. Allocations and unallocated budgets reconciled; sample output included analyzed and proposed comparison objects and evidence references. Pending evidence and later reporting/settlement dates were identified as future-data-leakage risks.
- Objective-specific calculations were found to vary by request wording and terms. Ambiguities were recorded for later resolution; no optimization formula was implemented.

## Python scaffold

The requested modular, standard-library-only package structure was created:

- `meraki/__init__.py`
- `meraki/config.py`
- `meraki/data/__init__.py`
- `meraki/data/loader.py`
- `meraki/data/database.py`
- `meraki/intelligence/__init__.py`
- `meraki/decision/__init__.py`
- `meraki/agent/__init__.py`
- `meraki/validation/__init__.py`
- `tests/__init__.py`
- `requirements.txt`

`requirements.txt` does not add third-party packages. The existing challenge-root `README.md` was preserved rather than replaced.

## Data-ingestion implementation

The following modules were subsequently implemented:

- [config.py](./config.py) derives the project root using `pathlib` and uses `MERAKI_DATASET_DIR` when configured; otherwise it points to the repository's `dataset/` directory.
- [loader.py](./data/loader.py) provides `dataset_path`, `load_csv`, `load_marketing_requests`, `load_sample_marketing_requests`, and `load_campaign_briefs`. CSVs are read with Python's standard `csv` module and `utf-8-sig`, which supports UTF-8 files with or without a BOM. Paths are resolved and constrained to the configured dataset directory. Missing files and malformed CSVs produce explicit errors.
- [database.py](./data/database.py) provides `list_databases`, `connect_readonly`, `execute_readonly_query`, and `inspect_table_schema`. Connections use SQLite URI `mode=ro`; a SQLite authorizer rejects non-read operations. Queries accept bound parameters. Schema inspection only temporarily permits the table-info pragma for the validated target table.
- [data/__init__.py](./data/__init__.py) re-exports these helpers for package-level imports.

The loader reads request rows and campaign brief text only. It does not load image or video assets, access databases in write mode, or contain campaign decision logic.

## Validation performed

- Pylance syntax checks passed for all four implemented Python files; the workspace diagnostic reported no issues.
- Runtime checks loaded exactly 500 marketing requests, 37 sample requests, and 30 campaign briefs.
- UTF-8 and UTF-8-SIG CSV parsing, the configured dataset path, path-containment rejection, missing-file handling, and parameterized SELECT queries were exercised.
- All eight SQLite databases were opened using the read-only helper. Their tables were listed and their table schemas inspected:
  - `ab_tests.sqlite`: `ab_tests`
  - `ad_limits.sqlite`: `ad_limits`
  - `ads.sqlite`: `ads`
  - `case_scopes.sqlite`: `case_scopes`
  - `delivery_report.sqlite`: `delivery_report`
  - `outcome_reports.sqlite`: `outcome_reports`
  - `secondary_reports.sqlite`: `secondary_reports`
  - `video_segment_metrics.sqlite`: `video_segment_metrics`
- Write attempts were rejected, including when the query helper was given a writable in-memory connection.
- SHA-256, file sizes, and relative paths for all 131 files under `dataset/` were compared before and after the ingestion work; all matched.
- No dependencies were installed and no challenge dataset files were modified.

## Current scope and remaining work

Completed work is limited to repository/challenge research, dataset inventory and sample analysis, the Python scaffold, and CSV/SQLite ingestion helpers. The following have **not** been implemented or produced:

- Objective-specific decision or budget-allocation logic.
- Evidence selection, campaign recommendations, or an automated agent.
- A generated root `output.csv`, scored run, or evaluator verdicts.
- A completed submission archive or upload.
- Frontend functionality.

The development transcript is maintained separately in the repository's `log.txt`.
