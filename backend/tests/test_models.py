import unittest
from dataclasses import FrozenInstanceError, replace

from building_location.domain.models import Building, DomainValidationError, Floor, Point3D

RING = ((0, 0), (0, 5), (5, 5), (5, 0), (0, 0))


class ModelTests(unittest.TestCase):
    def test_volume_names_require_valid_unicode(self):
        for model in (Floor, Building):
            extra = {"floors": ()} if model is Building else {}
            for name in ["\ud800", "Name\udfff"]:
                with self.subTest(model=model.__name__, name=repr(name)):
                    with self.assertRaises(DomainValidationError) as error:
                        model(name, RING, (0, 2), **extra)
                    self.assertEqual(error.exception.field, "name")
                    self.assertEqual(error.exception.message, "expected valid Unicode")
                    self.assertIsInstance(error.exception.__cause__, UnicodeEncodeError)
            for name in ["Café", "楼层 الطابق", "Office 🏢"]:
                with self.subTest(model=model.__name__, name=name):
                    self.assertEqual(model(name, RING, (0, 2), **extra).name, name)

    def test_point_rejects_invalid_coordinates_without_loader(self):
        for axis in range(3):
            for value in [True, "1", None, float("inf"), float("nan"), 10**400]:
                values = [0, 1, 2]
                values[axis] = value
                with self.subTest(axis=axis, value=str(value)[:30]), self.assertRaises(DomainValidationError):
                    Point3D(*values)
        self.assertEqual(Point3D(-1, 0, 2.5), Point3D(-1.0, 0.0, 2.5))

    def test_volume_invariants_apply_to_both_models(self):
        for model in (Floor, Building):
            valid = dict(name="Volume", outline=RING, height=(0, 2))
            if model is Building:
                valid["floors"] = ()
            for patch in [
                {"name": " "}, {"name": False}, {"height": (0, 0)},
                {"height": (2, 1)}, {"height": (0, float("inf"))},
                {"height": (0, "2")}, {"height": (0,)},
                {"outline": ()}, {"outline": RING[:-1]},
                {"outline": ((0, 0), (1, 1), (0, 0), (0, 0))},
                {"outline": ((0, 0), (2, 2), (0, 2), (2, 0), (0, 0))},
                {"outline": ((0, 0), (True, 5), (5, 5), (0, 0))},
                {"outline": ((0, 0), (0, float("nan")), (5, 5), (0, 0))},
                {"outline": ((0, 0, 0),) * 4},
            ]:
                with self.subTest(model=model.__name__, patch=patch), self.assertRaises(DomainValidationError):
                    model(**(valid | patch))

    def test_mutable_inputs_are_copied_into_immutable_values(self):
        outline = [list(vertex) for vertex in RING]
        height = [0, 2]
        floor = Floor(" F ", outline, height)
        floors = [floor]
        building = Building("Building", outline, height, floors)
        outline[0][0] = 99
        height[0] = 100
        floors.clear()
        self.assertEqual(building.outline, RING)
        self.assertEqual(floor.height, (0, 2))
        self.assertEqual(building.floors, (floor,))
        self.assertEqual(floor.name, " F ")
        with self.assertRaises(FrozenInstanceError):
            floor.name = "Changed"

    def test_building_requires_floor_instances(self):
        for floors in [None, "Floor", ({"name": "Floor"},), (Point3D(0, 0, 0),)]:
            with self.subTest(floors=floors), self.assertRaises(DomainValidationError):
                Building("Building", RING, (0, 5), floors)

    def test_replace_cannot_bypass_invariants(self):
        floor = Floor("Floor", RING, (0, 2))
        with self.assertRaises(DomainValidationError):
            replace(floor, height=(3, 2))


if __name__ == "__main__":
    unittest.main()
