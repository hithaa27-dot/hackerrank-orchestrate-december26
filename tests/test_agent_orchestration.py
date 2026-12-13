import unittest
from dataclasses import replace
from decimal import Decimal

from meraki.agent import orchestrate_request, validate_decision
from meraki.data.loader import load_sample_marketing_requests


_REPRESENTATIVE_CASES = {"case_01", "case_03", "case_12", "case_34"}


class AgentOrchestrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        rows = load_sample_marketing_requests()
        cls.requests = {
            row["case_id"]: row
            for row in rows
            if row["case_id"] in _REPRESENTATIVE_CASES
        }

    def test_representative_sample_requests_complete_the_local_workflow(self) -> None:
        self.assertEqual(set(self.requests), _REPRESENTATIVE_CASES)
        objectives: set[str] = set()

        for case_id in sorted(_REPRESENTATIVE_CASES):
            with self.subTest(case_id=case_id):
                decision = orchestrate_request(self.requests[case_id])
                objectives.add(decision.request.objective)
                self.assertEqual(decision.reasoning_mode, "deterministic")
                self.assertTrue(decision.validation.passed)
                self.assertEqual(
                    decision.budget.allocated_budget_usd
                    + decision.budget.unallocated_budget_usd,
                    decision.request.budget_usd,
                )
                self.assertEqual(decision.budget.allocations, ())
                if case_id == "case_34":
                    self.assertEqual(decision.request.budget_usd, Decimal("0"))
                self.assertEqual(
                    decision.evidence_review.checked_evidence_count,
                    len(decision.evidence_bundle.evidence),
                )
                self.assertTrue(
                    any(
                        statement.category == "missing_evidence"
                        for statement in decision.statements
                    )
                )

        self.assertEqual(
            objectives,
            {"cost_per_outcome", "max_confirmed_outcomes", "net_value"},
        )

    def test_final_validator_rejects_non_reconciling_budget(self) -> None:
        decision = orchestrate_request(self.requests["case_01"])
        invalid_budget = replace(
            decision.budget,
            unallocated_budget_usd=Decimal("0"),
        )

        report = validate_decision(
            decision.request,
            decision.evidence_bundle,
            decision.metrics,
            invalid_budget,
            decision.creative,
            {},
            decision.statements,
        )

        self.assertFalse(report.passed)
        self.assertIn(
            "budget_reconciliation_failed",
            {finding.code for finding in report.findings},
        )


if __name__ == "__main__":
    unittest.main()
