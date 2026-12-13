import csv
import json
import unittest
from dataclasses import replace
from pathlib import Path

from meraki.agent import orchestrate_request
from meraki.data import load_sample_marketing_requests
from meraki.validation import (
    OUTPUT_COLUMNS,
    OutputValidationError,
    build_output_rows,
    validate_output_location,
    validate_output_rows,
)
from meraki.validation.output import _validate_metric_record


_ROOT = Path(__file__).resolve().parents[1]


class OutputGenerationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.request = next(
            request
            for request in load_sample_marketing_requests()
            if request["case_id"] == "case_01"
        )
        cls.decision = orchestrate_request(cls.request)
        cls.row = build_output_rows([cls.request], [cls.decision])[0]

    def test_supplied_sample_header_and_json_shapes_are_supported(self) -> None:
        requests = load_sample_marketing_requests()
        with (_ROOT / "dataset" / "sample_output.csv").open(
            "r",
            encoding="utf-8-sig",
            newline="",
        ) as stream:
            reader = csv.DictReader(stream)
            self.assertEqual(tuple(reader.fieldnames or ()), OUTPUT_COLUMNS)
            rows = list(reader)

        self.assertEqual(len(rows), len(requests))
        self.assertEqual(
            [row["case_id"] for row in rows],
            [request["case_id"] for request in requests],
        )
        for row in rows:
            for column in OUTPUT_COLUMNS:
                if column.endswith("_json"):
                    self.assertIsInstance(json.loads(row[column]), list)
            for item in json.loads(row["allocations_json"]):
                self.assertEqual(
                    set(item),
                    {"ad_variant_id", "scope", "allocation_usd"},
                )
            for item in json.loads(row["decision_metrics_json"]):
                self.assertTrue(
                    {"ad_variant_id", "scope", "primary", "secondary"}
                    <= set(item)
                )
                self.assertLessEqual(
                    set(item),
                    {
                        "ad_variant_id",
                        "scope",
                        "spend_usd",
                        "qualifying_outcomes",
                        "primary",
                        "secondary",
                    },
                )
            for item in json.loads(row["creative_recommendations_json"]):
                self.assertTrue(
                    {"ad_variant_id", "element", "proposed_change"} <= set(item)
                )
                self.assertLessEqual(
                    set(item),
                    {
                        "ad_variant_id",
                        "element",
                        "proposed_change",
                        "reference",
                        "reason",
                        "source_id",
                    },
                )
            for item in json.loads(row["comparisons_json"]):
                required = (
                    {
                        "status",
                        "comparison_id",
                        "arms",
                        "varied",
                        "held_fixed",
                        "finding",
                    }
                    if item["status"] == "analyzed"
                    else {
                        "status",
                        "comparison_id",
                        "arms",
                        "varied",
                        "held_fixed",
                        "decision_rule",
                    }
                )
                self.assertTrue(required <= set(item))
                allowed = required
                if item["status"] == "proposed":
                    allowed = required | {
                        "estimated_cost_usd",
                        "available_for_test_usd",
                        "fits_budget",
                        "fits_deadline",
                        "sample_size",
                        "timing",
                        "forecast",
                    }
                self.assertLessEqual(set(item), allowed)
            for item in json.loads(row["evidence_refs_json"]):
                self.assertEqual(set(item), {"source_id", "detail"})

    def test_sample_secondary_counts_are_valid_optional_fields(self) -> None:
        record = {
            "ad_variant_id": "ad_sample",
            "scope": {"scope_id": "scope_sample"},
            "primary": {
                "name": "cost_per_outcome",
                "value": 4.21,
                "unit": "USD",
                "status": "confirmed",
            },
            "secondary": {
                "name": "workflow_verification_failure_rate",
                "value": 5.0,
                "unit": "percent",
                "status": "confirmed",
                "operator": "<=",
                "limit": 6,
                "meets_limit": True,
                "numerator": 1,
                "denominator": 20,
            },
        }
        errors: list[str] = []

        _validate_metric_record(record, 1, errors)

        self.assertEqual(errors, [])

    def test_generated_row_matches_required_schema_and_reconciles(self) -> None:
        self.assertEqual(tuple(self.row), OUTPUT_COLUMNS)
        validate_output_rows([self.request], [self.row], [self.decision])
        self.assertEqual(
            float(self.row["unallocated_budget_usd"]),
            float(self.request["budget_usd"]),
        )
        evidence_refs = json.loads(self.row["evidence_refs_json"])
        source_ids = [item["source_id"] for item in evidence_refs]
        self.assertEqual(len(source_ids), len(set(source_ids)))

    def test_evidence_gap_is_not_serialized_as_a_creative_recommendation(self) -> None:
        insight = replace(
            self.decision.creative.insights[0],
            recommendation_type="evidence_gap",
        )
        creative = replace(self.decision.creative, insights=(insight,))
        decision = replace(self.decision, creative=creative)
        row = build_output_rows([self.request], [decision])[0]

        self.assertEqual(json.loads(row["creative_recommendations_json"]), [])

    def test_validator_rejects_bad_ids_budgets_citations_and_extra_fields(self) -> None:
        invalid_cases = []

        wrong_id = dict(self.row)
        wrong_id["case_id"] = "case_not_in_input"
        invalid_cases.append(wrong_id)

        wrong_budget = dict(self.row)
        wrong_budget["unallocated_budget_usd"] = "0"
        invalid_cases.append(wrong_budget)

        bad_citation = dict(self.row)
        bad_citation["evidence_refs_json"] = json.dumps(
            [{"source_id": "not-a-source", "detail": "unsupported citation"}]
        )
        invalid_cases.append(bad_citation)

        unsupported_metric_field = dict(self.row)
        metrics = json.loads(unsupported_metric_field["decision_metrics_json"])
        metrics[0]["made_up"] = True
        unsupported_metric_field["decision_metrics_json"] = json.dumps(metrics)
        invalid_cases.append(unsupported_metric_field)

        missing_required_metric = dict(self.row)
        metrics = json.loads(missing_required_metric["decision_metrics_json"])
        metrics[0]["primary"].pop("unit")
        missing_required_metric["decision_metrics_json"] = json.dumps(metrics)
        invalid_cases.append(missing_required_metric)

        invalid_metric_type = dict(self.row)
        metrics = json.loads(invalid_metric_type["decision_metrics_json"])
        metrics[0]["primary"]["value"] = "not-a-number"
        invalid_metric_type["decision_metrics_json"] = json.dumps(metrics)
        invalid_cases.append(invalid_metric_type)

        missing_output_field = dict(self.row)
        missing_output_field.pop("rationale")
        invalid_cases.append(missing_output_field)

        for row in invalid_cases:
            with self.subTest(row=row):
                with self.assertRaises(OutputValidationError):
                    validate_output_rows(
                        [self.request],
                        [row],
                        [self.decision],
                    )

    def test_validator_rejects_duplicate_output_decisions(self) -> None:
        with self.assertRaises(OutputValidationError):
            validate_output_rows(
                [self.request],
                [self.row, self.row],
                [self.decision],
            )

    def test_output_must_be_named_output_csv_at_repository_root(self) -> None:
        self.assertEqual(
            validate_output_location(_ROOT / "output.csv", _ROOT),
            _ROOT / "output.csv",
        )
        for invalid_path in (
            _ROOT / "dataset" / "output.csv",
            _ROOT / "submission.csv",
        ):
            with self.subTest(path=invalid_path):
                with self.assertRaises(OutputValidationError):
                    validate_output_location(invalid_path, _ROOT)


if __name__ == "__main__":
    unittest.main()
