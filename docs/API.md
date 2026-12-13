# merAkI API

The API is a dependency-free WSGI adapter over the existing deterministic
`meraki.agent.orchestrate_request` workflow. It does not call an external model.
Decision state is held in process memory and is lost when the server stops.

## Run locally

From the repository root:

```powershell
python code\api.py
```

The server serves the merAkI browser workspace at `http://127.0.0.1:8000/` and
the JSON API from that same origin. The server binds to `127.0.0.1:8000` by
default. Configure it with
`MERAKI_API_HOST`, `MERAKI_API_PORT`, and `MERAKI_API_LOG_LEVEL`. Do not expose
this unauthenticated development server to an untrusted network.

All request bodies use `Content-Type: application/json`. Request fields are
validated strictly; unsupported fields, duplicate JSON object keys, non-finite
numbers, and duplicate case IDs are rejected. Request bodies are limited to
5 MiB. Every response is JSON and includes an `X-Request-ID` header. Logs contain
method, route template, status, duration, and request ID, but not request bodies.

## Marketing request

`POST /requests` accepts one request object:

```json
{
  "case_id": "case_api_001",
  "campaign_id": "campaign_01",
  "question": "Review this campaign's remaining budget.",
  "as_of": "2026-12-01",
  "decision_deadline": "",
  "budget_usd": "250",
  "objective": "cost_per_outcome",
  "success_event": "qualified_lead",
  "outcome_value_usd": "",
  "incentive_cost_usd": "",
  "secondary_metric": "workflow_verification_failure_rate",
  "secondary_operator": "<=",
  "secondary_limit_pct": "6",
  "question_reviewed": false,
  "allocation_quotes": []
}
```

The 13 request fields correspond to `dataset/marketing_requests.csv`.
`objective` must be `cost_per_outcome`, `max_confirmed_outcomes`, or `net_value`.
Dates use `YYYY-MM-DD`; budget and limit values must be finite and
non-negative. Empty economic values and `decision_deadline` are permitted where
the source request may leave them unspecified. `question_reviewed` defaults to
`false`; free-text constraints are never inferred. `allocation_quotes` defaults
to an empty array and can only provide explicit, caller-supplied placement
quotes:

```json
{
  "ad_id": "ad_001",
  "scope_id": "scope_001",
  "amount_usd": "100",
  "source_reference": "client-approved quote"
}
```

Quotes and a `question_reviewed: true` attestation do not bypass engine
eligibility, evidence, budget, or validation rules. The actual engine makes the
decision.

## Endpoints

| Method and path | Behavior |
| --- | --- |
| `GET /health` | Reports whether the configured campaign briefs and required dataset databases are present; returns `503` if incomplete. |
| `GET /requests` | Returns the actual marketing request records from the configured dataset for dashboard and request selection. |
| `GET /creatives` | Returns actual client campaign ads, campaign brief names, verified media metadata, and platforms observed in delivery scopes. |
| `GET /creatives?case_id=<case_id>` | Adds delivery, primary-outcome, and secondary-metric evidence retrieved for that real request, its eligible scopes, and its `as_of` cutoff. |
| `POST /requests` | Runs the actual workflow and returns a decision summary; `201` with a `Location` header on success. |
| `POST /requests/batch` | Accepts `{"requests": [<request>, ...]}` and processes the batch atomically; returns `200` with `count` and decision summaries. |
| `GET /decisions` | Lists decision summaries stored in the current process. |
| `GET /decisions/{case_id}` | Retrieves a decision stored in the current process. |
| `GET /decisions/{case_id}/evidence` | Returns the retrieved evidence records and retrieval issues. |
| `GET /decisions/{case_id}/reasoning` | Returns categorized statements, evidence review, and validation details. |
| `GET /decisions/{case_id}/analysis` | Returns campaign metrics and creative insights produced by the engine. |

The creative catalog is read from `ads.sqlite`; campaign labels come from the matching campaign briefs. Asset paths are accepted only when they resolve to existing supported files under `dataset/media/`. The `platforms_observed` field is derived from ad deliveries joined to scope records. The API omits peer ads from the client gallery.

The optional `case_id` must match a record in `marketing_requests.csv`. Performance evidence is produced by the existing evidence retriever and metrics analyzer; it includes only deliveries in that request's affirmatively eligible scopes and available by its reporting cutoff. Metrics remain per delivery so primary outcomes and protected rates are not combined across different cohorts. Reach is not present in the supplied delivery schema. The gallery reports unavailable asset references and does not infer visual content from metadata.

`/media/{path}` serves only supported image/video files whose resolved path stays inside the configured dataset's `media/` directory. The route is a static asset handler, not a second decision or evidence API.

Decision retrieval is process-local: a server restart clears decisions, and
separate server workers do not share state. Batch results are staged before
storage, so engine failures do not leave partial batch decisions. Existing
case IDs are not overwritten.

The browser UI consumes these same-origin endpoints, including the creative catalog and safe media handler. Its evaluation statistics
are calculated from the selected batch response and client-observed duration;
they are not a substitute for the full offline evaluation reports.

## Responses and errors

Decision summaries include `case_id`, `campaign_id`, creation time, structured
request/budget/validation data, evidence issue counts, and links to the
retrieval endpoints. Evidence, reasoning, and analysis resources serialize the
corresponding engine dataclasses without inventing fields in the submission
CSV schema.

| Status | Meaning |
| --- | --- |
| `200` | Health or decision retrieval succeeded; batch completed. |
| `201` | A single decision was created. |
| `400` | Malformed JSON or invalid body framing. |
| `404` | Unknown endpoint, decision, marketing case, or unavailable media path. |
| `405` | Unsupported method; includes `Allow`. |
| `409` | Case ID already has a decision. |
| `413` | Request body exceeds the configured limit. |
| `415` | Request is not `application/json`. |
| `422` | Request structure or field validation failed; includes field-level issues. |
| `500` | Engine or internal failure; response omits internal details. |
| `503` | Required local dataset files are unavailable to the health check. |

Errors use an object with `error.code`, `error.message`, and `error.request_id`.
Validation errors also include an `issues` array. Engine exceptions are logged
without request bodies and are not returned to clients.

## Integration boundary

`meraki.api.service.DecisionService` owns request processing and in-memory
storage. `meraki.api.app` handles WSGI routing, transport validation, and safe
serialization. The API does not modify datasets, submission output, or the
deterministic engine.
