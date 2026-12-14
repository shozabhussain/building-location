import json
import unittest
from pathlib import Path

from pydantic import ValidationError

from building_location.application import results
from building_location.application.results import location_result
from scripts.export_contract import build_contract

FIXTURES = Path(__file__).parent / "fixtures"


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads((FIXTURES / "query_cases.json").read_text())

    def test_all_expected_responses_round_trip(self):
        # These are acceptance specifications, not execution of a geometry engine.
        for case in self.cases:
            with self.subTest(case=case["name"]):
                response = location_result.validate_json(json.dumps(case["expected"]))
                self.assertEqual(json.loads(response.model_dump_json()), case["expected"])

    def test_service_can_construct_and_serialize_results_directly(self):
        samples = [
            results.FloorFound(outcome="FLOOR_FOUND", building="Office building", floor="Floor 3"),
            results.BuildingFound(outcome="BUILDING_FOUND", building="Office building", floor=None, reason="NO_FLOOR_AT_LOCATION"),
            results.NoBuilding(outcome="NO_BUILDING", building=None, floor=None, reason="OUTSIDE_BUILDINGS"),
            results.NoBuilding(outcome="NO_BUILDING", building=None, floor=None, reason="EMPTY_DATASET"),
        ]
        expected_names = ["sample_floor", "sample_slab", "outside_xy", "empty"]
        for result, name in zip(samples, expected_names):
            with self.subTest(name=name):
                expected = next(c["expected"] for c in self.cases if c["name"] == name)
                self.assertEqual(json.loads(result.model_dump_json()), expected)

    def test_inconsistent_outcomes_and_reasons_rejected(self):
        patches = [
            ("sample_floor", {"building": None}),
            ("sample_floor", {"floor": None}),
            ("sample_floor", {"reason": None}),
            ("sample_floor", {"outcome": "BUILDING_ONLY"}),
            ("sample_slab", {"floor": "Floor 0"}),
            ("sample_slab", {"reason": "EMPTY_DATASET"}),
            ("sample_slab", {"building": None}),
            ("outside_xy", {"building": "Office building"}),
            ("outside_xy", {"reason": "NO_FLOOR_AT_LOCATION"}),
        ]
        for name, patch in patches:
            expected = next(c["expected"] for c in self.cases if c["name"] == name)
            with self.subTest(name=name, patch=patch), self.assertRaises(ValidationError):
                location_result.validate_json(json.dumps(expected | patch))

    def test_required_fields_cannot_be_omitted(self):
        for case in self.cases:
            for field in case["expected"]:
                response = dict(case["expected"])
                del response[field]
                with self.subTest(case=case["name"], field=field), self.assertRaises(ValidationError):
                    location_result.validate_json(json.dumps(response))

    def test_removed_metadata_rejected(self):
        for field in ["id", "boundary", "dataset_revision", "multiple_match_reasons", "matches", "explanation", "floor_below", "floor_above"]:
            response = self.cases[0]["expected"] | {field: None}
            with self.subTest(field=field), self.assertRaises(ValidationError):
                location_result.validate_json(json.dumps(response))

    def test_names_are_nonblank_strings_not_nested_objects(self):
        for field in ["building", "floor"]:
            for value in ["", "  ", True, 7, {"name": "Office building"}]:
                response = self.cases[0]["expected"] | {field: value}
                with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                    location_result.validate_json(json.dumps(response))

    def test_export_is_current_and_get_only(self):
        contract = build_contract()
        saved = json.loads((FIXTURES.parents[2] / "contracts" / "openapi.json").read_text())
        self.assertEqual(contract, saved)
        operation = contract["paths"]["/api/v1/locations/query"]
        self.assertEqual(set(operation), {"get"})
        self.assertNotIn("requestBody", operation["get"])
        self.assertEqual([p["name"] for p in operation["get"]["parameters"]], list("xyz"))
        for parameter in operation["get"]["parameters"]:
            self.assertEqual(parameter["in"], "query")
            self.assertTrue(parameter["required"])
            self.assertEqual(parameter["schema"]["type"], "number")
        responses = operation["get"]["responses"]
        self.assertEqual(responses["422"]["content"]["application/json"]["schema"]["$ref"],
                         "#/components/schemas/HTTPValidationError")
        self.assertNotIn("414", responses)
        self.assertNotIn("400", responses)
        self.assertNotIn("ErrorResponse", contract["components"]["schemas"])
        self.assertNotIn("X-Request-ID", json.dumps(contract))
        def walk(value):
            if isinstance(value, dict):
                if "discriminator" in value:
                    self.assertTrue(all(isinstance(ref, str) for ref in value["discriminator"]["mapping"].values()))
                if "$ref" in value:
                    self.assertIn(value["$ref"].split("/")[-1], contract["components"]["schemas"])
                for child in value.values(): walk(child)
            elif isinstance(value, list):
                for child in value: walk(child)
        walk(contract)

    def test_fixture_manifest_is_complete(self):
        names = [c["name"] for c in self.cases]
        self.assertEqual(len(names), len(set(names)))
        for case in self.cases:
            data = json.loads((FIXTURES / case["dataset"]).read_text())
            self.assertIsInstance(data, list)
            self.assertEqual(len(case["point"]), 3)
        for case in json.loads((FIXTURES / "validation_cases.json").read_text()):
            self.assertIsInstance(json.loads((FIXTURES / case["dataset"]).read_text()), list)


if __name__ == "__main__":
    unittest.main()
