"""Application service and process-local decision storage."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import RLock

from meraki.agent import CampaignDecision, orchestrate_request
from meraki.decision import AllocationQuote, Placement


@dataclass(frozen=True)
class RequestSubmission:
    """Validated request and explicit optimizer controls from an API caller."""

    request: Mapping[str, str]
    question_reviewed: bool
    allocation_quotes: Mapping[Placement, AllocationQuote]

    @property
    def case_id(self) -> str:
        return self.request["case_id"]


@dataclass(frozen=True)
class StoredDecision:
    """One completed decision stored for the lifetime of the API process."""

    submission: RequestSubmission
    decision: CampaignDecision
    created_at: str


class DecisionConflictError(ValueError):
    """Raised when a case ID already has a stored decision."""

    def __init__(self) -> None:
        super().__init__("A decision already exists for one or more case IDs.")


class DecisionProcessingError(RuntimeError):
    """Safe summary of an engine failure during single or batch processing."""

    def __init__(self, failed_index: int, failure_type: str) -> None:
        self.failed_index = failed_index
        self.failure_type = failure_type
        super().__init__("The decision engine failed to process the submission.")


Orchestrator = Callable[..., CampaignDecision]


class DecisionService:
    """Call the real engine and commit completed results atomically."""

    def __init__(
        self,
        *,
        dataset_dir: str | Path | None = None,
        orchestrator: Orchestrator = orchestrate_request,
    ) -> None:
        self.dataset_dir = Path(dataset_dir).expanduser().resolve() if dataset_dir else None
        self._orchestrator = orchestrator
        self._decisions: dict[str, StoredDecision] = {}
        self._lock = RLock()

    def get(self, case_id: str) -> StoredDecision | None:
        with self._lock:
            return self._decisions.get(case_id)

    def list(self) -> tuple[StoredDecision, ...]:
        with self._lock:
            return tuple(self._decisions.values())

    def submit(self, submission: RequestSubmission) -> StoredDecision:
        return self.submit_batch((submission,))[0]

    def submit_batch(
        self,
        submissions: Sequence[RequestSubmission],
    ) -> tuple[StoredDecision, ...]:
        if not submissions:
            raise ValueError("A batch must contain at least one request.")
        case_ids = [submission.case_id for submission in submissions]
        if len(set(case_ids)) != len(case_ids):
            raise DecisionConflictError()
        with self._lock:
            if any(case_id in self._decisions for case_id in case_ids):
                raise DecisionConflictError()

        staged: list[StoredDecision] = []
        for index, submission in enumerate(submissions):
            try:
                decision = self._orchestrator(
                    submission.request,
                    dataset_dir=self.dataset_dir,
                    allocation_quotes=submission.allocation_quotes,
                    question_reviewed=submission.question_reviewed,
                )
            except (OSError, ValueError, sqlite3.Error) as exc:
                raise DecisionProcessingError(index, type(exc).__name__) from exc
            if (
                decision.request.case_id != submission.case_id
                or not decision.validation.passed
            ):
                raise DecisionProcessingError(index, "DecisionValidationError")
            staged.append(
                StoredDecision(
                    submission=submission,
                    decision=decision,
                    created_at=datetime.now().astimezone().isoformat(),
                )
            )

        with self._lock:
            if any(case_id in self._decisions for case_id in case_ids):
                raise DecisionConflictError()
            self._decisions.update(
                {stored.submission.case_id: stored for stored in staged}
            )
        return tuple(staged)
