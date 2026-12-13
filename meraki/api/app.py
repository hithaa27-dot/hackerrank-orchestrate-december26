"""Dependency-free WSGI HTTP interface for merAkI."""

from __future__ import annotations

import json
import logging
import math
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote
from uuid import uuid4

from meraki.config import DATASET_DIR
from meraki.api.service import (
    DecisionConflictError,
    DecisionProcessingError,
    DecisionService,
    RequestSubmission,
    StoredDecision,
)
from meraki.api.creatives import load_creative_catalog
from meraki.data import load_marketing_requests
from meraki.decision import AllocationQuote, Placement


LOGGER = logging.getLogger("meraki.api")
_MAX_BODY_BYTES = 5 * 1024 * 1024
_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_OBJECTIVES = {"cost_per_outcome", "max_confirmed_outcomes", "net_value"}
_REQUEST_FIELDS = (
    "case_id",
    "campaign_id",
    "question",
    "as_of",
    "decision_deadline",
    "budget_usd",
    "objective",
    "success_event",
    "outcome_value_usd",
    "incentive_cost_usd",
    "secondary_metric",
    "secondary_operator",
    "secondary_limit_pct",
)
_NUMERIC_REQUEST_FIELDS = {
    "budget_usd",
    "outcome_value_usd",
    "incentive_cost_usd",
    "secondary_limit_pct",
}
_OPTIONAL_EMPTY_NUMBERS = {"outcome_value_usd", "incentive_cost_usd"}
_CONTROL_FIELDS = {"question_reviewed", "allocation_quotes"}
_REQUIRED_DATASETS = (
    "case_scopes.sqlite",
    "ad_limits.sqlite",
    "ads.sqlite",
    "delivery_report.sqlite",
    "outcome_reports.sqlite",
    "secondary_reports.sqlite",
    "ab_tests.sqlite",
    "video_segment_metrics.sqlite",
)


class APIInputError(ValueError):
    """Validation failure with safe field-level messages."""

    def __init__(self, issues: Sequence[Mapping[str, str]]) -> None:
        self.issues = tuple(dict(issue) for issue in issues)
        super().__init__("The request body is invalid.")


class _DuplicateJSONKeyError(ValueError):
    pass


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJSONKeyError(f"duplicate key: {key}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid numeric constant: {value}")


def _number_string(
    value: object,
    field: str,
    issues: list[dict[str, str]],
    *,
    allow_empty: bool = False,
    non_negative: bool = False,
) -> str:
    if allow_empty and value == "":
        return ""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        issues.append({"field": field, "message": "must be a finite number"})
        return ""
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        issues.append({"field": field, "message": "must be a finite number"})
        return ""
    if not amount.is_finite() or (non_negative and amount < 0):
        message = "must be a finite non-negative number" if non_negative else "must be finite"
        issues.append({"field": field, "message": message})
        return ""
    return format(amount, "f")


def _iso_date(value: object, field: str, issues: list[dict[str, str]]) -> str:
    if not isinstance(value, str) or not value:
        issues.append({"field": field, "message": "must be an ISO-8601 date"})
        return ""
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        issues.append({"field": field, "message": "must be an ISO-8601 date"})
        return ""
    if parsed.isoformat() != value:
        issues.append({"field": field, "message": "must use YYYY-MM-DD format"})
    return value


def validate_submission(payload: object) -> RequestSubmission:
    """Validate a request payload and normalize engine fields to strings."""
    if not isinstance(payload, dict):
        raise APIInputError(
            ({"field": "$", "message": "must be a JSON object"},)
        )
    issues: list[dict[str, str]] = []
    allowed_fields = set(_REQUEST_FIELDS) | _CONTROL_FIELDS
    for key in sorted(set(payload) - allowed_fields):
        issues.append({"field": key, "message": "is not a supported field"})
    for key in _REQUEST_FIELDS:
        if key not in payload:
            issues.append({"field": key, "message": "is required"})

    normalized: dict[str, str] = {}
    for key in _REQUEST_FIELDS:
        if key not in payload:
            continue
        value = payload[key]
        if key in _NUMERIC_REQUEST_FIELDS:
            normalized[key] = _number_string(
                value,
                key,
                issues,
                allow_empty=key in _OPTIONAL_EMPTY_NUMBERS,
                non_negative=key in {"budget_usd", "secondary_limit_pct"},
            )
        elif key in {"as_of"}:
            normalized[key] = _iso_date(value, key, issues)
        elif key == "decision_deadline":
            normalized[key] = (
                ""
                if value == ""
                else _iso_date(value, key, issues)
            )
        elif isinstance(value, str):
            normalized[key] = value.strip() if key != "question" else value
            if key in {
                "case_id",
                "campaign_id",
                "question",
                "objective",
                "success_event",
                "secondary_metric",
            } and not normalized[key]:
                issues.append({"field": key, "message": "must not be empty"})
        else:
            normalized[key] = ""
            issues.append({"field": key, "message": "must be a string"})

    for field in ("case_id", "campaign_id"):
        identifier = normalized.get(field, "")
        if identifier and not _ID_PATTERN.fullmatch(identifier):
            issues.append(
                {
                    "field": field,
                    "message": "must contain only letters, digits, dot, underscore, or hyphen",
                }
            )
    if normalized.get("objective") not in _OBJECTIVES:
        issues.append(
            {
                "field": "objective",
                "message": "must be cost_per_outcome, max_confirmed_outcomes, or net_value",
            }
        )
    if normalized.get("secondary_operator") not in {"<=", ">="}:
        issues.append(
            {"field": "secondary_operator", "message": "must be <= or >="}
        )

    question_reviewed = payload.get("question_reviewed", False)
    if not isinstance(question_reviewed, bool):
        issues.append(
            {"field": "question_reviewed", "message": "must be a boolean"}
        )
        question_reviewed = False

    quotes: dict[Placement, AllocationQuote] = {}
    raw_quotes = payload.get("allocation_quotes", [])
    if not isinstance(raw_quotes, list):
        issues.append(
            {"field": "allocation_quotes", "message": "must be an array"}
        )
    else:
        for index, quote in enumerate(raw_quotes):
            prefix = f"allocation_quotes[{index}]"
            if not isinstance(quote, dict):
                issues.append({"field": prefix, "message": "must be an object"})
                continue
            allowed_quote_fields = {
                "ad_id",
                "scope_id",
                "amount_usd",
                "source_reference",
            }
            for key in sorted(set(quote) - allowed_quote_fields):
                issues.append(
                    {"field": f"{prefix}.{key}", "message": "is not supported"}
                )
            for key in allowed_quote_fields:
                if key not in quote:
                    issues.append(
                        {"field": f"{prefix}.{key}", "message": "is required"}
                    )
            ad_id = quote.get("ad_id")
            scope_id = quote.get("scope_id")
            source_reference = quote.get("source_reference")
            if not isinstance(ad_id, str) or not _ID_PATTERN.fullmatch(ad_id):
                issues.append(
                    {"field": f"{prefix}.ad_id", "message": "must be a valid ID"}
                )
            if not isinstance(scope_id, str) or not _ID_PATTERN.fullmatch(scope_id):
                issues.append(
                    {"field": f"{prefix}.scope_id", "message": "must be a valid ID"}
                )
            if (
                not isinstance(source_reference, str)
                or not source_reference.strip()
            ):
                issues.append(
                    {
                        "field": f"{prefix}.source_reference",
                        "message": "must be a non-empty string",
                    }
                )
            amount = _number_string(
                quote.get("amount_usd"),
                f"{prefix}.amount_usd",
                issues,
                non_negative=True,
            )
            if (
                isinstance(ad_id, str)
                and isinstance(scope_id, str)
                and isinstance(source_reference, str)
                and source_reference.strip()
            ):
                placement = (ad_id, scope_id)
                if placement in quotes:
                    issues.append(
                        {
                            "field": prefix,
                            "message": "duplicates another quote placement",
                        }
                    )
                else:
                    quotes[placement] = AllocationQuote(
                        amount_usd=amount,
                        source_reference=source_reference.strip(),
                    )

    if issues:
        raise APIInputError(issues)
    return RequestSubmission(
        request=normalized,
        question_reviewed=question_reviewed,
        allocation_quotes=quotes,
    )


def _validate_batch(payload: object) -> tuple[RequestSubmission, ...]:
    if not isinstance(payload, dict) or set(payload) != {"requests"}:
        raise APIInputError(
            ({"field": "$", "message": "must contain only a requests array"},)
        )
    raw_requests = payload.get("requests")
    if not isinstance(raw_requests, list) or not raw_requests:
        raise APIInputError(
            ({"field": "requests", "message": "must be a non-empty array"},)
        )
    submissions: list[RequestSubmission] = []
    issues: list[dict[str, str]] = []
    for index, item in enumerate(raw_requests):
        try:
            submissions.append(validate_submission(item))
        except APIInputError as exc:
            issues.extend(
                {
                    "field": f"requests[{index}].{issue['field']}",
                    "message": issue["message"],
                }
                for issue in exc.issues
            )
    case_ids = [submission.case_id for submission in submissions]
    if len(set(case_ids)) != len(case_ids):
        issues.append(
            {
                "field": "requests",
                "message": "case_id values must be unique within a batch",
            }
        )
    if issues:
        raise APIInputError(issues)
    return tuple(submissions)


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Non-finite result cannot be serialized")
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: _jsonable(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [_jsonable(item) for item in sorted(value, key=str)]
    raise TypeError(f"Unsupported response value type: {type(value).__name__}")


def _decision_payload(stored: StoredDecision) -> dict[str, Any]:
    decision = stored.decision
    deliveries = decision.metrics.deliveries
    return {
        "case_id": decision.request.case_id,
        "campaign_id": decision.request.campaign_id,
        "created_at": stored.created_at,
        "decision": {
            "request": _jsonable(decision.request),
            "budget": _jsonable(decision.budget),
            "validation": _jsonable(decision.validation),
            "reasoning_mode": decision.reasoning_mode,
            "evidence_issue_count": len(decision.evidence_bundle.issues),
            "metric_issue_count": len(decision.metrics.issues),
            "creative_issue_count": len(decision.creative.issues),
            "metric_summary": {
                "delivery_cohorts": len(deliveries),
                "confirmed_primary_cohorts": sum(
                    item.primary.status == "confirmed" for item in deliveries
                ),
                "confirmed_secondary_cohorts": sum(
                    item.secondary.status == "confirmed" for item in deliveries
                ),
            },
        },
        "links": {
            "decision": f"/decisions/{decision.request.case_id}",
            "evidence": f"/decisions/{decision.request.case_id}/evidence",
            "reasoning": f"/decisions/{decision.request.case_id}/reasoning",
            "analysis": f"/decisions/{decision.request.case_id}/analysis",
        },
    }


def _read_json_body(environ: Mapping[str, Any]) -> object:
    content_type = str(environ.get("CONTENT_TYPE", "")).split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise _HTTPError(
            HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            "unsupported_media_type",
            "Content-Type must be application/json.",
        )
    raw_length = str(environ.get("CONTENT_LENGTH", "")).strip()
    if not raw_length:
        raise _HTTPError(
            HTTPStatus.BAD_REQUEST,
            "invalid_body",
            "A JSON request body is required.",
        )
    try:
        length = int(raw_length)
    except ValueError as exc:
        raise _HTTPError(
            HTTPStatus.BAD_REQUEST,
            "invalid_body",
            "Content-Length must be a non-negative integer.",
        ) from exc
    if length <= 0:
        raise _HTTPError(
            HTTPStatus.BAD_REQUEST,
            "invalid_body",
            "A JSON request body is required.",
        )
    if length > _MAX_BODY_BYTES:
        raise _HTTPError(
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            "body_too_large",
            f"Request body exceeds {_MAX_BODY_BYTES} bytes.",
        )
    stream = environ.get("wsgi.input")
    if stream is None:
        raise _HTTPError(
            HTTPStatus.BAD_REQUEST,
            "invalid_body",
            "Request body stream is unavailable.",
        )
    raw = stream.read(length)
    if len(raw) != length:
        raise _HTTPError(
            HTTPStatus.BAD_REQUEST,
            "invalid_body",
            "Request body length does not match Content-Length.",
        )
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, _DuplicateJSONKeyError, ValueError) as exc:
        raise _HTTPError(
            HTTPStatus.BAD_REQUEST,
            "invalid_json",
            "Request body must be valid UTF-8 JSON without duplicate keys or non-finite numbers.",
        ) from exc


class _HTTPError(Exception):
    def __init__(
        self,
        status: HTTPStatus,
        code: str,
        message: str,
        *,
        issues: Sequence[Mapping[str, str]] = (),
        headers: Sequence[tuple[str, str]] = (),
    ) -> None:
        self.status = status
        self.code = code
        self.message = message
        self.issues = tuple(dict(issue) for issue in issues)
        self.headers = tuple(headers)
        super().__init__(message)


class MerakiAPI:
    """WSGI application that exposes the existing deterministic backend."""

    def __init__(self, service: DecisionService | None = None) -> None:
        self.service = service or DecisionService()

    def __call__(self, environ: Mapping[str, Any], start_response: Any) -> list[bytes]:
        request_id = uuid4().hex
        started = time.perf_counter()
        method = str(environ.get("REQUEST_METHOD", "GET")).upper()
        path = str(environ.get("PATH_INFO", "/"))
        route = self._route_label(path)
        extra_headers: Sequence[tuple[str, str]] = ()
        try:
            status, response, extra_headers = self._dispatch(
                method,
                path,
                environ,
            )
        except APIInputError as exc:
            status = HTTPStatus.UNPROCESSABLE_ENTITY
            response = {
                "error": {
                    "code": "invalid_request",
                    "message": str(exc),
                    "request_id": request_id,
                    "issues": list(exc.issues),
                }
            }
        except _HTTPError as exc:
            status = exc.status
            extra_headers = exc.headers
            response = {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "request_id": request_id,
                }
            }
            if exc.issues:
                response["error"]["issues"] = list(exc.issues)
        except DecisionConflictError:
            status = HTTPStatus.CONFLICT
            response = {
                "error": {
                    "code": "decision_conflict",
                    "message": "A decision already exists for one or more case IDs.",
                    "request_id": request_id,
                }
            }
        except DecisionProcessingError as exc:
            LOGGER.error(
                "Decision processing failed request_id=%s failed_index=%d error_type=%s; request body omitted",
                request_id,
                exc.failed_index,
                exc.failure_type,
            )
            status = HTTPStatus.INTERNAL_SERVER_ERROR
            response = {
                "error": {
                    "code": "decision_processing_failed",
                    "message": "Decision processing failed; no batch results were stored.",
                    "request_id": request_id,
                    "failed_index": exc.failed_index,
                }
            }
        except Exception:
            LOGGER.exception(
                "Unhandled API error request_id=%s route=%s; request body omitted",
                request_id,
                route,
            )
            status = HTTPStatus.INTERNAL_SERVER_ERROR
            response = {
                "error": {
                    "code": "internal_error",
                    "message": "The request could not be completed.",
                    "request_id": request_id,
                }
            }

        payload = json.dumps(
            _jsonable(response),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(payload))),
            ("Cache-Control", "no-store"),
            ("X-Request-ID", request_id),
            *extra_headers,
        ]
        elapsed_ms = (time.perf_counter() - started) * 1000
        LOGGER.info(
            "api_request method=%s route=%s status=%d request_id=%s elapsed_ms=%.2f",
            method,
            route,
            int(status),
            request_id,
            elapsed_ms,
        )
        start_response(f"{int(status)} {status.phrase}", headers)
        return [payload]

    def _route_label(self, path: str) -> str:
        parts = path.strip("/").split("/")
        if path == "/health":
            return "/health"
        if path == "/requests":
            return "/requests"
        if path == "/creatives":
            return "/creatives"
        if path == "/decisions":
            return "/decisions"
        if path == "/requests/batch":
            return "/requests/batch"
        if len(parts) == 2 and parts[0] == "decisions":
            return "/decisions/{case_id}"
        if len(parts) == 3 and parts[0] == "decisions":
            if parts[2] in {"evidence", "reasoning", "analysis"}:
                return f"/decisions/{{case_id}}/{parts[2]}"
        return "/{unmatched}"

    def _dispatch(
        self,
        method: str,
        path: str,
        environ: Mapping[str, Any],
    ) -> tuple[HTTPStatus, dict[str, Any], Sequence[tuple[str, str]]]:
        if path == "/health":
            if method != "GET":
                raise _HTTPError(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    "method_not_allowed",
                    "Use GET for this endpoint.",
                    headers=(("Allow", "GET"),),
                )
            return self._health()
        if path == "/requests":
            if method == "GET":
                requests = load_marketing_requests(self.service.dataset_dir)
                return (
                    HTTPStatus.OK,
                    {"count": len(requests), "requests": requests},
                    (),
                )
            if method != "POST":
                raise _HTTPError(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    "method_not_allowed",
                    "Use GET or POST for this endpoint.",
                    headers=(("Allow", "GET, POST"),),
                )
            submission = validate_submission(_read_json_body(environ))
            stored = self.service.submit(submission)
            return (
                HTTPStatus.CREATED,
                _decision_payload(stored),
                (("Location", f"/decisions/{stored.decision.request.case_id}"),),
            )
        if path == "/creatives":
            if method != "GET":
                raise _HTTPError(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    "method_not_allowed",
                    "Use GET for this endpoint.",
                    headers=(("Allow", "GET"),),
                )
            try:
                query_string = str(environ.get("QUERY_STRING", ""))
                query = (
                    parse_qs(
                        query_string,
                        keep_blank_values=True,
                        strict_parsing=True,
                    )
                    if query_string
                    else {}
                )
            except ValueError as exc:
                raise APIInputError(
                    ({"field": "query", "message": "must be a valid query string"},)
                ) from exc
            issues: list[dict[str, str]] = []
            for key in sorted(set(query) - {"case_id"}):
                issues.append(
                    {"field": key, "message": "is not a supported query parameter"}
                )
            case_ids = query.get("case_id", [])
            if len(case_ids) > 1:
                issues.append(
                    {"field": "case_id", "message": "must be supplied at most once"}
                )
            case_id = case_ids[0] if case_ids else None
            if case_id == "":
                issues.append(
                    {"field": "case_id", "message": "must not be empty"}
                )
            if issues:
                raise APIInputError(issues)
            try:
                gallery = load_creative_catalog(
                    self.service.dataset_dir,
                    case_id=case_id,
                )
            except KeyError:
                raise _HTTPError(
                    HTTPStatus.NOT_FOUND,
                    "not_found",
                    "The requested marketing case was not found.",
                ) from None
            return HTTPStatus.OK, gallery, ()
        if path == "/requests/batch":
            if method != "POST":
                raise _HTTPError(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    "method_not_allowed",
                    "Use POST for this endpoint.",
                    headers=(("Allow", "POST"),),
                )
            submissions = _validate_batch(_read_json_body(environ))
            stored = self.service.submit_batch(submissions)
            return (
                HTTPStatus.OK,
                {
                    "count": len(stored),
                    "decisions": [_decision_payload(item) for item in stored],
                },
                (),
            )

        parts = path.strip("/").split("/")
        if path == "/decisions":
            if method != "GET":
                raise _HTTPError(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    "method_not_allowed",
                    "Use GET for this endpoint.",
                    headers=(("Allow", "GET"),),
                )
            decisions = self.service.list()
            return (
                HTTPStatus.OK,
                {
                    "count": len(decisions),
                    "decisions": [_decision_payload(item) for item in decisions],
                },
                (),
            )
        if len(parts) in {2, 3} and parts[0] == "decisions":
            if method != "GET":
                raise _HTTPError(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    "method_not_allowed",
                    "Use GET for this endpoint.",
                    headers=(("Allow", "GET"),),
                )
            case_id = unquote(parts[1])
            if not _ID_PATTERN.fullmatch(case_id):
                raise _HTTPError(
                    HTTPStatus.NOT_FOUND,
                    "not_found",
                    "The requested decision was not found.",
                )
            stored = self.service.get(case_id)
            if stored is None:
                raise _HTTPError(
                    HTTPStatus.NOT_FOUND,
                    "not_found",
                    "The requested decision was not found.",
                )
            if len(parts) == 2:
                return HTTPStatus.OK, _decision_payload(stored), ()
            return self._decision_subresource(parts[2], stored)

        raise _HTTPError(
            HTTPStatus.NOT_FOUND,
            "not_found",
            "The requested endpoint was not found.",
        )

    def _health(self) -> tuple[HTTPStatus, dict[str, Any], Sequence[tuple[str, str]]]:
        root = self.service.dataset_dir or DATASET_DIR
        files_ready = all((root / name).is_file() for name in _REQUIRED_DATASETS)
        briefs = root / "campaign_briefs"
        briefs_ready = briefs.is_dir() and any(briefs.glob("*.md"))
        ready = files_ready and briefs_ready
        status = HTTPStatus.OK if ready else HTTPStatus.SERVICE_UNAVAILABLE
        return (
            status,
            {
                "service": "meraki",
                "status": "ready" if ready else "degraded",
                "engine": "deterministic",
                "dataset_ready": ready,
            },
            (),
        )

    def _decision_subresource(
        self,
        resource: str,
        stored: StoredDecision,
    ) -> tuple[HTTPStatus, dict[str, Any], Sequence[tuple[str, str]]]:
        decision = stored.decision
        if resource == "evidence":
            return (
                HTTPStatus.OK,
                {
                    "case_id": decision.request.case_id,
                    "campaign_id": decision.request.campaign_id,
                    "as_of": decision.request.as_of,
                    "evidence": _jsonable(decision.evidence_bundle.evidence),
                    "issues": _jsonable(decision.evidence_bundle.issues),
                },
                (),
            )
        if resource == "reasoning":
            return (
                HTTPStatus.OK,
                {
                    "case_id": decision.request.case_id,
                    "request": _jsonable(decision.request),
                    "evidence_review": _jsonable(decision.evidence_review),
                    "statements": _jsonable(decision.statements),
                    "validation": _jsonable(decision.validation),
                },
                (),
            )
        if resource == "analysis":
            return (
                HTTPStatus.OK,
                {
                    "case_id": decision.request.case_id,
                    "campaign_id": decision.request.campaign_id,
                    "as_of": decision.request.as_of,
                    "objective": decision.request.objective,
                    "metrics": _jsonable(decision.metrics),
                    "creative": _jsonable(decision.creative),
                },
                (),
            )
        raise _HTTPError(
            HTTPStatus.NOT_FOUND,
            "not_found",
            "The requested decision resource was not found.",
        )


def create_app(service: DecisionService | None = None) -> MerakiAPI:
    """Create a WSGI application around the real merAkI decision service."""
    return MerakiAPI(service)
