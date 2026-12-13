# HackerRank Orchestrate - December 2026

## Are the Campaigns Working?

Build an agent that tells a marketing agency where to spend its clients’ remaining campaign budgets.

Across 30 client campaigns, decide which ads to fund, where to run them, and how much to spend. Use each client’s goal, the metric they need to protect, and the evidence available at the decision date.

Inspect the copy, image, or video when it could change your recommendation. Use completed A/B comparisons to explain what the evidence supports, or propose a future test when the client needs more evidence.

Read [`problem_statement.md`](./problem_statement.md) for the complete challenge contract.

---

## Quick Start

Clone the repository and open it at the root.

```bash
git clone https://github.com/interviewstreet/hackerrank-orchestrate-december26.git
cd hackerrank-orchestrate-december26
```

Start your AI coding tool from the repository root. Follow the per-turn logging format in [`AGENTS.md`](./AGENTS.md).

Build your agent and evaluator in `code/`. Use the Python starter files or another language, and document your setup and run commands in your solution README.

- Read the supplied files in `dataset/` and use the sample requests and worked plans to check your implementation.
- Generate one campaign plan for each request in `dataset/marketing_requests.csv`. Write the generated file to `output.csv` in the repository root.
- Run your evaluator on the agent traces for the scored requests and include the results in `code.zip`.

After implementing the Python starter, run it with the command below.

```bash
python3 code/main.py
```

The blank template at [`dataset/output.csv`](./dataset/output.csv) shows the required header. Submit the `output.csv` generated at the repository root.

---

## Dataset

The supplied performance figures are synthetic. Each request is a separate client decision from the campaign archive. Use `case_id` to find the evidence for that request and `campaign_id` to find the shared brief.

| File or folder | Contents |
| --- | --- |
| [`marketing_requests.csv`](./dataset/marketing_requests.csv) | 500 scored requests with decision dates, budgets, and metric rules |
| [`sample_marketing_requests.csv`](./dataset/sample_marketing_requests.csv) | 37 sample requests |
| [`sample_output.csv`](./dataset/sample_output.csv) | 37 worked plans matched to the sample requests by `case_id` |
| [`campaign_briefs/`](./dataset/campaign_briefs/) | Goals, target audiences, success criteria, budgets, and deadlines for 30 campaigns |
| [`ads.sqlite`](./dataset/ads.sqlite) | Client and competitor ad copy, call-to-action labels, and media paths |
| [`media/`](./dataset/media/) | Creative assets referenced in the ad catalog |
| [`case_scopes.sqlite`](./dataset/case_scopes.sqlite) | Markets, audiences, placements, eligibility, and scope caps |
| [`delivery_report.sqlite`](./dataset/delivery_report.sqlite) | Ads that ran, delivery dates, impressions, engagement, and spend |
| [`outcome_reports.sqlite`](./dataset/outcome_reports.sqlite) | Funnel counts and qualifying outcomes by reporting date |
| [`secondary_reports.sqlite`](./dataset/secondary_reports.sqlite) | Secondary metric counts, denominators, and observation windows |
| [`ad_limits.sqlite`](./dataset/ad_limits.sqlite) | Ad-specific spending and fulfillment limits |
| [`ab_tests.sqlite`](./dataset/ab_tests.sqlite) | Completed A/B comparisons and the deliveries assigned to each arm |
| [`video_segment_metrics.sqlite`](./dataset/video_segment_metrics.sqlite) | Playback and CTA engagement by timestamp range for selected videos |
| [`output.csv`](./dataset/output.csv) | Blank submission template |

See the [problem statement](problem_statement.md#input) for how to use the request fields and reporting cutoff.

Creative insight analysis is available through `meraki.intelligence.analyze_creative_intelligence`. It connects ads, assets, eligible audiences, delivery metrics, settled Stage 3 metrics, and comparison records by verified IDs. It uses catalog/media metadata and numeric segment reports only; it does not visually inspect image or video files, and it labels recommendations as test hypotheses rather than observed effects.

The local per-request workflow is available through `meraki.agent.orchestrate_request`. It composes retrieval, cutoff/eligibility review, Stage 3 metrics, deterministic budget optimization, creative insights, categorized evidence-backed statements, and final invariant checks. It does not call an external LLM. Structured request fields are extracted directly; free-text constraints are deliberately not inferred, so callers must attest `question_reviewed=True` before the optimizer can allocate. Future quote packages must be supplied explicitly; this API does not process the full 500-case set.

The local merAkI workspace combines the browser interface and HTTP API without adding dependencies. Run `python code/api.py` and open `http://127.0.0.1:8000/`. The interface uses the real request catalog and engine responses for its dashboard, decision, evidence, analysis, and selected-batch screens; its decision assistant answers from the loaded evidence rather than generic advice. The Creative gallery shows actual media files mapped from `ads.sqlite`, and can load eligible, cutoff-aware performance evidence for a selected request. Media previews are served only from inside the configured `dataset/media/` directory; visual content is not automatically labeled. See [`docs/API.md`](./docs/API.md) for request schemas and API endpoints.

## Run the merAkI local demo

### Prerequisites

- Git.
- Python 3.10 or later (verified here with Python 3.10.7).
- SQLite support provided by Python's standard-library `sqlite3` module.
- No third-party Python packages, Node.js, or separate frontend build are required. `requirements.txt` currently declares no third-party dependencies.

### Install and start

Clone the repository:

```bash
git clone https://github.com/interviewstreet/hackerrank-orchestrate-december26.git
cd hackerrank-orchestrate-december26
```

On Windows PowerShell, create and activate a virtual environment, then install the (currently empty) dependency manifest and start the combined frontend/API server:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python code\api.py
```

On macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python code/api.py
```

Open `http://127.0.0.1:8000/`. The API serves the static frontend from the same origin; there is no separate frontend installation or development server. `GET http://127.0.0.1:8000/health` verifies that the local dataset is available.

The supplied SQLite databases and campaign briefs are already initialized in `dataset/`; no migrations or database setup command is needed. By default, merAkI reads the repository's `dataset/` directory. To use another complete dataset directory, set `MERAKI_DATASET_DIR` before starting the server. For example:

```powershell
$env:MERAKI_DATASET_DIR = "C:\path\to\dataset"
```

```bash
export MERAKI_DATASET_DIR=/path/to/dataset
```

The directory must contain the supplied SQLite files, `campaign_briefs/`, and `media/`. The application reads supplied evidence without modifying it. Optional server settings are `MERAKI_API_HOST` (default `127.0.0.1`), `MERAKI_API_PORT` (default `8000`), and `MERAKI_API_LOG_LEVEL` (default `INFO`). The application does not load a `.env` file; configure variables in the shell that launches it.

### Authentication and demo access

Authentication and user accounts are not implemented. No login or demo credentials are required or available. The API is unauthenticated and is intended for local development; do not expose it to an untrusted network. Decisions are kept in process memory and are cleared when the server stops.

### Demonstration workflow

1. Start the server and open the dashboard at `http://127.0.0.1:8000/`.
2. Open **Creative gallery** to view actual ads and their supplied image/video assets. Select a request to attach its eligible, cutoff-aware delivery evidence.
3. Open **Requests**, select a real marketing request, and review its objective, budget, success event, protected metric, cutoff, and free-text question. Attest that the question was reviewed before analysis.
4. Submit the request with **Analyze**. The browser sends the selected dataset row to `POST /requests`; the API validates it and calls the deterministic intelligence pipeline.
5. Review the returned budget allocation and unallocated amount in **Decision**, then inspect categorized reasoning, constraint results, and source citations in **Evidence**.
6. Open **Intelligence** for the returned campaign metrics, comparisons, and creative insights. These come from the API decision, not frontend sample data.

The request form currently sends no future placement quotes. Since the optimizer requires explicit quotes as well as confirmed eligible primary and protected-metric evidence, it may correctly leave the request budget unallocated. Do not interpret historical spend as a future quote or recommendation. Authentication, persistent decision storage, automatic visual asset analysis, and a frontend quote-entry flow are unavailable.

Generate the submission file from the scored requests through the same API:

```bash
python code/main.py
```

This writes and validates UTF-8 `output.csv` at the repository root using the official column order, compact JSON arrays, request order, citations, and budget reconciliation. The output validator rejects unknown JSON fields, invalid IDs/citations, duplicate decisions, invalid budget totals, and paths other than the root `output.csv`; it does not modify the supplied sample files.

Run the full deterministic evaluation against all 500 scored requests and the generated submission:

```bash
python code/evaluation/main.py
```

The evaluator writes per-case verdicts to `code/evaluation/evaluation.md`, token and cost accounting to `code/evaluation/usage_report.md`, and detailed machine-readable checks to `code/evaluation/results.json`. It separately compares the 37 worked sample plans as examples, not accuracy labels. The evaluator does not call an external model or rewrite `output.csv`.

---

## Output

Write `output.csv` with these columns in this exact order.

```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

Include exactly 500 data rows, one per scored `case_id`. Each plan gives the recommended ad variants, scopes, and amounts, plus the unallocated budget, supporting metrics and citations, and a brief rationale. Include a creative recommendation or A/B comparison where the request calls for one.

Each `_json` column holds a JSON array of objects. Use `[]` for an empty array, `null` for a pending or undefined value, and `0` for a measured zero. Use the [JSON field guide](./dataset/output_json.md) as references.

---

## Evaluation

Scoring considers whether each plan uses eligible ads and placements, reconciles to the request budget, and supports the client’s objective and secondary limit. It also considers whether the metrics, creative recommendations, comparison findings or test proposals, citations, and rationale follow from the evidence available by `as_of`.

Build and run an evaluator on your agent’s full scored run. Check how the agent retrieved evidence, reasoned about the available results, and reached its final decision. Include the following files in `code.zip`.

```text
evaluation/evaluation.md
evaluation/usage_report.md
```
---

## Chat Transcript

Keep an append-only `log.txt` beside `AGENTS.md`. Each turn should include `User Prompt`, `Agent Response Summary`, `Actions`, and `Context`. Mark any summaries, omissions, and redactions. Follow the [development transcript format](./AGENTS.md#development-transcript).

Export the coding-agent sessions you used to build the solution into `agent-trace.zip`. Put it alongside `log.txt` at the root of `chat_transcript.zip`. Follow the [trace export instructions](./agent_trace_instructions.md).

```text
chat_transcript.zip
├── log.txt
└── agent-trace.zip
```

---

## Packaging and Submission

| Item | Description |
| --- | --- |
| `code.zip` | Runnable agent, evaluator, and tools, plus prompts, dependencies, configuration templates, a solution README, scored agent traces, and both evaluation reports |
| `output.csv` | Generated campaign plans for the 500 scored requests |
| `chat_transcript.zip` | Development log and exported coding-agent session traces |

Include setup instructions and commands to reproduce `output.csv` and the evaluator results in your solution README. Explain how your agent uses comparisons, how your evaluator reviews decisions, and any nondeterminism that affects reproducibility.

From the repository root, archive the contents of `code/` so the reports land at `evaluation/evaluation.md` and `evaluation/usage_report.md` inside the ZIP. Follow the [Code ZIP instructions](SUBMISSION.md#code-zip) to exclude local files, and move any earlier `code.zip` aside before packaging.

**macOS and Linux**

```bash
(cd code && zip -r ../code.zip . -x '__pycache__/*' '*/__pycache__/*' '.venv/*' '*/.venv/*' 'node_modules/*' '*/node_modules/*')
```

**Windows PowerShell**

```powershell
Compress-Archive -Path .\code\* -DestinationPath .\code.zip
```

### Submit with Orchestrate MCP

1. Open the [December challenge](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working), click **Setup MCP**, and follow the instructions for your coding assistant. If prompted, sign in with the HackerRank account you registered with and authorize the connection.
2. Open this repository in your assistant. When your solution is ready, ask **“Help me prepare my December Orchestrate submission.”** Your assistant can check the live requirements and help prepare `code.zip`, `output.csv`, and `chat_transcript.zip` using [SUBMISSION.md](SUBMISSION.md).
3. Review the files, then ask **“Upload my prepared files and ask me before final submission.”** Check the file list and any warnings before confirming. After final submission, complete the AI interview before its deadline.

You can also upload directly on the challenge page. See [Step 3 · Submit your work](https://help.hackerrank.com/articles/3728112689-hackerrank-orchestrate?lang=en#step-3-submit-your-work) for both options.
