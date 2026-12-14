"""Planar predicates with explicit height rules for extruded geometry."""

from __future__ import annotations

from typing import TYPE_CHECKING
import math
import warnings

from shapely import Point, Polygon, is_valid_reason
from shapely.errors import GEOSException

if TYPE_CHECKING:
    from building_location.domain.models import Height, Outline, Point3D


def contains_point(polygon: Polygon, height: Height, point: Point3D) -> bool:
    """Boundary-inclusive containment; the caller validates coordinate format."""
    return height[0] <= point.z <= height[1] and bool(polygon.covers(Point(point.x, point.y)))


def polygon_from_outline(outline: Outline) -> Polygon:
    """Validate ring geometry; callers supply finite numeric coordinate pairs."""
    if len(outline) < 4:
        raise ValueError("outline requires at least four coordinate pairs")
    if outline[0] != outline[-1]:
        raise ValueError("outline must be an explicitly closed ring")
    if len(set(outline[:-1])) < 3:
        raise ValueError("outline requires at least three distinct vertices")
    try:
        polygon = Polygon(outline)
        if not polygon.is_valid:
            raise ValueError(f"invalid polygon: {is_valid_reason(polygon)}")
        with warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            area = polygon.area
        if not math.isfinite(area) or area <= 0:
            raise ValueError("polygon area must be finite and positive")
        return polygon
    except (GEOSException, RuntimeWarning) as exc:
        raise ValueError("geometry construction or numerical evaluation failed") from exc


def volumes_intersect(a: Polygon, a_height: Height, b: Polygon, b_height: Height) -> bool:
    """True for any shared 3D point, including face, edge, or vertex contact."""
    if max(a_height[0], b_height[0]) > min(a_height[1], b_height[1]):
        return False
    ax0, ay0, ax1, ay1 = a.bounds
    bx0, by0, bx1, by1 = b.bounds
    if ax1 < bx0 or bx1 < ax0 or ay1 < by0 or by1 < ay0:
        return False
    return bool(a.intersects(b))


def covers_volume(parent: Polygon, parent_height: Height, child: Polygon, child_height: Height) -> bool:
    """Parent contact is allowed; containment includes the parent boundary."""
    return (
        parent_height[0] <= child_height[0]
        and child_height[1] <= parent_height[1]
        and bool(parent.covers(child))
    )
