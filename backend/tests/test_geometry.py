import unittest
from unittest.mock import patch

from building_location.domain.geometry import polygon_from_outline


class GeometryTests(unittest.TestCase):
    def test_invalid_rings_rejected_before_polygon_construction(self):
        cases = [
            ((), "at least four"),
            (((0, 0), (1, 0), (0, 0)), "at least four"),
            (((0, 0), (0, 2), (2, 2), (2, 0)), "explicitly closed"),
            (((0, 0), (1, 1), (0, 0), (0, 0)), "three distinct"),
        ]
        for outline, message in cases:
            with self.subTest(outline=outline), patch(
                "building_location.domain.geometry.Polygon"
            ) as constructor:
                with self.assertRaisesRegex(ValueError, message):
                    polygon_from_outline(outline)
                constructor.assert_not_called()


if __name__ == "__main__":
    unittest.main()
