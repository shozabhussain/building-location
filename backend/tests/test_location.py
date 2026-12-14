import json
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import call, patch

from shapely.errors import GEOSException

from building_location.application.location import DatasetInvariantError, InvalidPointError, LocationQueryError, LocationService
from building_location.domain.geometry import contains_point
from building_location.domain.models import DomainValidationError, Point3D
from building_location.infrastructure.dataset import load_dataset, parse_dataset

FIXTURES = Path(__file__).parent / "fixtures"


class LocationTests(unittest.TestCase):
    def test_all_acceptance_queries(self):
        for case in json.loads((FIXTURES / "query_cases.json").read_text()):
            with self.subTest(case=case["name"]):
                service = LocationService(load_dataset(FIXTURES / case["dataset"]))
                result = service.locate(Point3D(*case["point"]))
                self.assertEqual(json.loads(result.model_dump_json()), case["expected"])

    def test_candidate_boundaries_and_complete_floors(self):
        service = LocationService(load_dataset(FIXTURES / "example_data.json"))
        for coordinates in [(10, 10, -6), (30, 20, 15), (11, 11, 2.8)]:
            with self.subTest(point=coordinates):
                self.assertEqual(service.locate(Point3D(*coordinates)).building, "Office building")
        self.assertEqual(service.locate(Point3D(11, 11, 11)).floor, "Floor 3")

    def test_concave_bounding_box_false_positive_is_not_exact_match(self):
        records = parse_dataset(json.dumps([{
            "name": "L-shaped", "outline": [[0, 0], [6, 0], [6, 2], [2, 2], [2, 6], [0, 6], [0, 0]],
            "height": [-2, 5], "floors": [],
        }]).encode())
        service = LocationService(records)
        self.assertEqual(service.locate(Point3D(4, 4, 1)).reason, "OUTSIDE_BUILDINGS")
        self.assertEqual(service.locate(Point3D(2, 4, 1)).outcome, "BUILDING_FOUND")
        self.assertEqual(service.locate(Point3D(2.00001, 4, 1)).reason, "OUTSIDE_BUILDINGS")

    def test_candidate_filter_and_source_order(self):
        original = replace(load_dataset(FIXTURES / "example_data.json")[0], floors=())
        other = replace(original, name="Other", outline=tuple((x + 100, y) for x, y in original.outline))
        service = LocationService((other, original))
        point = Point3D(11, 11, 1)
        with patch("building_location.application.location.contains_point", wraps=contains_point) as contains:
            self.assertEqual(service.locate(point).building, original.name)
            contains.assert_called_once_with(original.polygon, original.height, point)
            contains.reset_mock()
            for point in [Point3D(11, 11, 16), Point3D(0, 0, 1)]:
                self.assertEqual(service.locate(point).reason, "OUTSIDE_BUILDINGS")
            contains.assert_not_called()

        # Deliberately conflicting records exercise candidate order independently of ingestion.
        duplicate = replace(original, name="Duplicate")
        point = Point3D(11, 11, 1)
        with patch("building_location.application.location.contains_point", return_value=False) as contains:
            LocationService((duplicate, original)).locate(point)
            self.assertEqual(contains.call_args_list, [
                call(duplicate.polygon, duplicate.height, point),
                call(original.polygon, original.height, point),
            ])
            self.assertIs(contains.call_args_list[0].args[0], duplicate.polygon)
            self.assertIs(contains.call_args_list[1].args[0], original.polygon)

    def test_service_owns_input_collection(self):
        records = list(load_dataset(FIXTURES / "example_data.json"))
        service = LocationService(records)
        records.clear()
        for _ in range(3):
            self.assertEqual(service.locate(Point3D(11, 11, 11)).floor, "Floor 3")

    def test_queries_reuse_model_polygons_without_revalidation(self):
        records = load_dataset(FIXTURES / "example_data.json")
        with patch("building_location.domain.models.polygon_from_outline", side_effect=AssertionError("unexpected validation")):
            service = LocationService(records)
            with patch("building_location.application.location.contains_point", wraps=contains_point) as contains:
                for _ in range(3):
                    self.assertEqual(service.locate(Point3D(11, 11, 11)).floor, "Floor 3")
                self.assertIs(contains.call_args_list[0].args[0], records[0].polygon)
                self.assertIs(contains.call_args_list[1].args[0], records[0].floors[0].polygon)

    def test_multiple_matches_are_invariant_failures(self):
        building = load_dataset(FIXTURES / "example_data.json")[0]
        cases = [
            (building, replace(building, name="Duplicate geometry")),
            (replace(building, floors=(building.floors[4], replace(building.floors[4], name="Duplicate floor"))),),
        ]
        for records in cases:
            with self.subTest(records=records), self.assertRaises(DatasetInvariantError):
                LocationService(records).locate(Point3D(11, 11, 11))

    def test_geometry_errors_are_translated(self):
        service = LocationService(load_dataset(FIXTURES / "example_data.json"))
        for error in [GEOSException("internal detail"), ValueError("internal detail"), RuntimeWarning("internal detail")]:
            for side_effect in [[error], [True, error]]:
                with self.subTest(error=type(error).__name__, on_floor=len(side_effect) == 2):
                    with patch("building_location.application.location.contains_point", side_effect=side_effect):
                        with self.assertRaisesRegex(LocationQueryError, "Geometry could not be evaluated") as caught:
                            service.locate(Point3D(11, 11, 11))
                    self.assertIs(caught.exception.__cause__, error)

    def test_invalid_points_rejected_before_geometry(self):
        service = LocationService(load_dataset(FIXTURES / "example_data.json"))
        with patch("building_location.application.location.contains_point", side_effect=AssertionError("unexpected geometry")):
            for value in [True, "11", None, float("inf"), float("nan"), 10**400]:
                for axis in range(3):
                    coordinates = [11, 11, 11]
                    coordinates[axis] = value
                    with self.subTest(axis=axis, value=str(value)[:20]), self.assertRaises(DomainValidationError):
                        service.locate(Point3D(*coordinates))
            with self.assertRaises(InvalidPointError):
                service.locate((11, 11, 11))


if __name__ == "__main__":
    unittest.main()
