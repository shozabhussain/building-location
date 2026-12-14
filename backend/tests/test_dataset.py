import json
from itertools import combinations
import subprocess
import sys
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

from building_location.domain.geometry import polygon_from_outline, volumes_intersect
from building_location.infrastructure.dataset import DatasetError, DatasetLimits, load_dataset, parse_dataset

FIXTURES = Path(__file__).parent / "fixtures"


def rectangle(x0=0, y0=0, x1=10, y1=10):
    return [[x0, y0], [x0, y1], [x1, y1], [x1, y0], [x0, y0]]


def building(outline=None, height=None, floors=None):
    return {"name": "Test", "outline": outline or rectangle(), "height": height or [0, 10], "floors": floors or []}


def parse(data, **limits):
    return parse_dataset(json.dumps(data).encode(), DatasetLimits(**limits))


class DatasetTests(unittest.TestCase):
    def test_surrogate_names_report_the_affected_field(self):
        for target in ("building", "floor"):
            for name in ["\ud800", "Name\udfff"]:
                floor = {"name": "Floor", "outline": rectangle(), "height": [0, 2]}
                data = building(floors=[floor])
                (data if target == "building" else floor)["name"] = name
                path = "buildings[0]" + (".floors[0]" if target == "floor" else "")
                # json.dumps escapes surrogates: valid JSON bytes can contain invalid names.
                with self.subTest(target=target, name=repr(name)), self.assertRaises(DatasetError) as error:
                    parse([data])
                self.assertEqual(str(error.exception), path + ".name: expected valid Unicode")

    def test_valid_unicode_names_survive_json_loading(self):
        for name in ["Café", "楼层 الطابق", "Office 🏢"]:
            data = building(floors=[{"name": name, "outline": rectangle(), "height": [0, 2]}])
            data["name"] = name
            for escaped in (True, False):
                with self.subTest(name=name, escaped=escaped):
                    records = parse_dataset(json.dumps([data], ensure_ascii=escaped).encode("utf-8"))
                    self.assertEqual(records[0].name, name)
                    self.assertEqual(records[0].floors[0].name, name)

    def test_each_model_polygon_is_validated_once_during_loading(self):
        with patch("building_location.domain.models.polygon_from_outline", wraps=polygon_from_outline) as validate:
            records = load_dataset(FIXTURES / "example_data.json")
        self.assertEqual(validate.call_count, 7)  # One building and six floors.
        self.assertTrue(records[0].polygon.is_valid)

    def test_model_errors_keep_source_field_paths(self):
        for field, value, suffix in [
            ("name", [], "name"),
            ("height", [1], "height"),
            ("outline", [[0, 0, 0]], r"outline\[0\]"),
        ]:
            floor = {"name": "Floor", "height": [0, 2], "outline": rectangle()}
            floor[field] = value
            with self.subTest(field=field), self.assertRaisesRegex(
                DatasetError, r"buildings\[0\].floors\[0\]." + suffix
            ):
                parse([building(floors=[floor])])

    def test_supplied_dataset_is_immutable_and_preserved(self):
        records = load_dataset(FIXTURES / "example_data.json")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].name, "Office building")
        self.assertEqual(len(records[0].floors), 6)
        self.assertEqual(records[0].floors[4].name, "Floor 3")
        self.assertEqual(records[0].floors[5].outline[0], (12, 12))
        self.assertIsInstance(records[0].outline, tuple)
        self.assertIsInstance(records[0].floors, tuple)
        with self.assertRaises(FrozenInstanceError):
            records[0].name = "changed"

    def test_validation_manifest_against_real_geometry(self):
        for case in json.loads((FIXTURES / "validation_cases.json").read_text()):
            with self.subTest(case=case["name"]):
                if case["valid"]:
                    load_dataset(FIXTURES / case["dataset"])
                else:
                    with self.assertRaises(DatasetError):
                        load_dataset(FIXTURES / case["dataset"])

    def test_all_query_fixture_datasets_are_valid(self):
        datasets = {c["dataset"] for c in json.loads((FIXTURES / "query_cases.json").read_text())}
        for dataset in datasets:
            with self.subTest(dataset=dataset):
                load_dataset(FIXTURES / dataset)

    def test_duplicate_building_names_rejected_before_geometry(self):
        other = building(rectangle(20, 0, 30, 10))
        with patch("building_location.domain.models.polygon_from_outline") as constructor:
            with self.assertRaisesRegex(DatasetError, r"buildings\[1\].name: duplicate building name.*buildings\[0\].name"):
                parse([building(), other])
            constructor.assert_not_called()

    def test_duplicate_floor_names_rejected_before_geometry(self):
        floors = [
            {"name": "Floor 1", "outline": rectangle(), "height": [0, 2]},
            {"name": "Floor 1", "outline": rectangle(), "height": [3, 5]},
        ]
        with patch("building_location.domain.models.polygon_from_outline") as constructor:
            with self.assertRaisesRegex(DatasetError, r"floors\[1\].name: duplicate floor name.*floors\[0\].name"):
                parse([building(floors=floors)])
            constructor.assert_not_called()

    def test_floor_names_are_scoped_to_their_building(self):
        first = building(floors=[{"name": "Floor 1", "outline": rectangle(), "height": [0, 2]}])
        second = building(rectangle(20, 0, 30, 10), floors=[{"name": "Floor 1", "outline": rectangle(20, 0, 30, 10), "height": [0, 2]}])
        second["name"] = "Other"
        self.assertEqual(len(parse([first, second])), 2)

    def test_name_comparison_is_exact_and_preserves_display_values(self):
        for name in ["test", " Test "]:
            other = building(rectangle(20, 0, 30, 10))
            other["name"] = name
            self.assertEqual(parse([building(), other])[1].name, name)
        floors = [
            {"name": "Floor", "outline": rectangle(), "height": [0, 2]},
            {"name": "floor", "outline": rectangle(), "height": [3, 5]},
        ]
        self.assertEqual(len(parse([building(floors=floors)])[0].floors), 2)

    def test_strict_json_errors(self):
        for content in [b'{', b'{}', b'null', b'[null]', b'\xff', b'[{"name":"a","name":"b"}]', b'[NaN]', b'[Infinity]', b'[-Infinity]', b'[' * 2000]:
            with self.subTest(content=content[:60]), self.assertRaises(DatasetError):
                parse_dataset(content)
        with self.assertRaisesRegex(DatasetError, "duplicate key 'name'"):
            parse_dataset(b'[{"floors":[{"name":"a","name":"b"}]}]')

    def test_fields_and_types_are_strict(self):
        mutations = [
            ("name", "  "), ("name", True), ("height", [0, 0]),
            ("height", [3, 1]), ("height", [0]), ("height", [0, True]),
            ("height", [0, "10"]), ("height", [0, float("inf")]),
            ("height", [0, 10**400]), ("outline", [[0, 0, 0]] * 4),
            ("outline", [[0, False], [0, 1], [1, 1], [0, False]]),
            ("floors", {}), ("floors", [None]),
        ]
        for field, value in mutations:
            data = building()
            data[field] = value
            with self.subTest(field=field, value=str(value)[:50]), self.assertRaises(DatasetError):
                parse([data])
        for field in ["name", "outline", "height", "floors"]:
            data = building(); del data[field]
            with self.subTest(missing=field), self.assertRaisesRegex(DatasetError, "missing fields"):
                parse([data])
        data = building(); data["unexpected"] = 1
        with self.assertRaisesRegex(DatasetError, "unknown fields"):
            parse([data])

    def test_ring_checks_are_delegated_to_geometry(self):
        outlines = [[], [[0, 0]], rectangle()[:-1],
                    [[0, 0], [1, 1], [0, 0], [0, 0]]]
        for outline in outlines:
            data = building()
            data["outline"] = outline
            with self.subTest(outline=outline), patch(
                "building_location.domain.models.polygon_from_outline",
                wraps=polygon_from_outline,
            ) as geometry:
                with self.assertRaisesRegex(DatasetError, r"buildings\[0\].outline:"):
                    parse([data])
                geometry.assert_called_once_with(tuple(tuple(v) for v in outline))

    def test_invalid_coordinate_format_rejected_before_geometry(self):
        for value in [True, "1", None, float("inf"), float("nan"), 10**400]:
            data = building()
            data["outline"][1][0] = value
            with self.subTest(value=str(value)[:30]), patch(
                "building_location.domain.models.polygon_from_outline"
            ) as geometry:
                with self.assertRaises(DatasetError):
                    parse([data])
                geometry.assert_not_called()

    def test_topology_and_area_rejected(self):
        rings = [
            [[0, 0], [2, 2], [0, 2], [2, 0], [0, 0]],
            [[0, 0], [1, 0], [2, 0], [0, 0]],
            [[0, 0], [1, 1], [0, 0], [0, 0]],
            rectangle(-1e308, -1e308, 1e308, 1e308),
        ]
        for outline in rings:
            with self.subTest(outline=outline), self.assertRaises(DatasetError):
                parse([building(outline)])

    def test_concave_parent_checks_entire_child_not_only_vertices(self):
        # U-shaped parent: all triangle vertices are covered but its top crosses the notch.
        parent = [[0, 0], [6, 0], [6, 6], [4, 6], [4, 2], [2, 2], [2, 6], [0, 6], [0, 0]]
        child = {"name": "Triangle", "height": [1, 2], "outline": [[1, 5], [5, 5], [3, 1], [1, 5]]}
        with self.assertRaisesRegex(DatasetError, "outside its parent"):
            parse([building(parent, floors=[child])])
        child["outline"] = rectangle(0, 0, 2, 2)
        for outline in [parent, list(reversed(parent))]:
            self.assertEqual(len(parse([building(outline, floors=[child])])), 1)

    def test_parent_height_and_boundary(self):
        floor = {"name": "Floor", "outline": rectangle(), "height": [0, 10]}
        self.assertEqual(len(parse([building(floors=[floor])])[0].floors), 1)
        for height in [[-1, 5], [5, 11]]:
            floor["height"] = height
            with self.assertRaisesRegex(DatasetError, "outside its parent"):
                parse([building(floors=[floor])])

    def test_peer_contact_in_all_dimensions(self):
        conflicts = [
            building(rectangle(10, 0, 20, 10)),  # shared face
            building(rectangle(10, 10, 20, 20)),  # shared vertical edge
            building(rectangle(10, 10, 20, 20), [10, 20]),  # one 3D vertex
            building(height=[10, 20]),  # horizontal face
            building(rectangle(2, 2, 8, 8), [2, 8]),  # containment
            building(),  # identical
        ]
        for other in conflicts:
            other["name"] = "Other"
            with self.subTest(other=other), self.assertRaisesRegex(DatasetError, "overlap or touch"):
                parse([building(), other])
        for other in [building(height=[10.001, 20]), building(rectangle(10.001, 0, 20, 10))]:
            other["name"] = "Other"
            self.assertEqual(len(parse([building(), other])), 2)

    def test_vertically_disjoint_sample_skips_all_pair_predicates(self):
        with patch("building_location.infrastructure.dataset.volumes_intersect", wraps=volumes_intersect) as predicate:
            load_dataset(FIXTURES / "example_data.json")
            predicate.assert_not_called()

    def test_height_scan_checks_exactly_the_brute_force_candidates(self):
        # Unsorted, nested, equal lower bounds, negative heights, touching, and isolated intervals.
        heights = [(20, 21), (0, 10), (-5, -2), (3, 4), (0, 2), (10, 12), (11, 13), (-2, -1)]
        expected = {
            frozenset((a, b))
            for a, b in combinations(heights, 2)
            if max(a[0], b[0]) <= min(a[1], b[1])
        }
        for peers in ["buildings", "floors"]:
            records = [
                {"name": f"Record {i}", "outline": rectangle(i * 20, 0, i * 20 + 10, 10), "height": list(height)}
                for i, height in enumerate(heights)
            ]
            if peers == "buildings":
                data = [record | {"floors": []} for record in records]
            else:
                data = [building(rectangle(0, 0, 200, 10), [-10, 30], records)]
            with self.subTest(peers=peers), patch(
                "building_location.infrastructure.dataset.volumes_intersect", wraps=volumes_intersect
            ) as predicate:
                loaded = parse(data)
                actual = [frozenset((call.args[1], call.args[3])) for call in predicate.call_args_list]
                self.assertEqual(set(actual), expected)
                self.assertEqual(len(actual), len(expected))
                output = loaded if peers == "buildings" else loaded[0].floors
                self.assertEqual([record.name for record in output], [record["name"] for record in records])

    def test_height_scan_keeps_touching_pairs_and_original_error_paths(self):
        floors = [
            {"name": "Upper", "outline": rectangle(), "height": [5, 7]},
            {"name": "Isolated", "outline": rectangle(), "height": [8, 9]},
            {"name": "Lower", "outline": rectangle(), "height": [2, 5]},
        ]
        with self.assertRaisesRegex(
            DatasetError, r"buildings\[0\].floors\[2\] and buildings\[0\].floors\[0\]: peer volumes overlap or touch"
        ):
            parse([building(floors=floors)])

    def test_limits_run_before_geometry(self):
        cases = [([building()], {"max_bytes": 2}), ([building(), building()], {"max_buildings": 1}),
                 ([building()], {"max_vertices": 4}),
                 ([building(floors=[{"name": "F", "outline": rectangle(), "height": [0, 1]}] * 2)], {"max_floors_per_building": 1})]
        for data, limits in cases:
            with self.subTest(limits=limits), patch("building_location.domain.models.polygon_from_outline") as constructor:
                with self.assertRaisesRegex(DatasetError, "limit"):
                    parse(data, **limits)
                constructor.assert_not_called()
        self.assertEqual(parse_dataset(b'[]', DatasetLimits(max_bytes=2)), ())
        for value in [0, -1, True]:
            with self.assertRaises(ValueError):
                DatasetLimits(max_bytes=value)

    def test_file_failures_and_bounded_read(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.json"
            with self.assertRaisesRegex(DatasetError, "unable to read"):
                load_dataset(path)
            path.write_bytes(b' ' * 100 + b'[]')
            with self.assertRaisesRegex(DatasetError, "byte limit"):
                load_dataset(path, DatasetLimits(max_bytes=10))

    def test_cli_exit_codes_and_diagnostics(self):
        for filename, code, message in [
            ("example_data.json", 0, "1 building(s), 6 floor(s)"),
            ("touching_floors.json", 1, "overlap or touch"),
            ("missing.json", 1, "unable to read"),
            ("empty.json", 0, "0 building(s), 0 floor(s)"),
        ]:
            result = subprocess.run([sys.executable, "-m", "building_location.cli", str(FIXTURES / filename)], capture_output=True, text=True)
            with self.subTest(filename=filename):
                self.assertEqual(result.returncode, code)
                self.assertIn(message, result.stdout if code == 0 else result.stderr)
                self.assertNotIn("Traceback", result.stderr)
        result = subprocess.run([sys.executable, "-m", "building_location.cli", str(FIXTURES / "empty.json"), "--max-bytes", "0"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
