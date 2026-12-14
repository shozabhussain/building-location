"""Immutable geometry values that validate themselves regardless of input source."""

from dataclasses import dataclass, field
import math

from shapely import Polygon

from building_location.domain.geometry import polygon_from_outline

Coordinate2D = tuple[float, float]
Outline = tuple[Coordinate2D, ...]
Height = tuple[float, float]


class DomainValidationError(ValueError):
    """A value violates a model invariant; field is relative to that model."""

    def __init__(self, field: str, message: str) -> None:
        self.field = field
        self.message = message
        super().__init__(f"{field}: {message}")


def _number(value: object, field: str) -> float:
    if type(value) not in (int, float):
        raise DomainValidationError(field, "expected a finite number")
    try:
        result = float(value)
    except (ValueError, OverflowError) as exc:
        raise DomainValidationError(field, "expected a finite number") from exc
    if not math.isfinite(result):
        raise DomainValidationError(field, "expected a finite number")
    return result


def _validate_volume(volume: "Building | Floor") -> None:
    if not isinstance(volume.name, str) or not volume.name.strip():
        raise DomainValidationError("name", "expected a nonblank name")
    try:
        volume.name.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise DomainValidationError("name", "expected valid Unicode") from exc
    if not isinstance(volume.height, (tuple, list)) or len(volume.height) != 2:
        raise DomainValidationError("height", "expected two endpoints")
    height = tuple(_number(v, f"height[{i}]") for i, v in enumerate(volume.height))
    if height[0] >= height[1]:
        raise DomainValidationError("height", "endpoints must be strictly increasing")
    if not isinstance(volume.outline, (tuple, list)):
        raise DomainValidationError("outline", "expected a sequence of coordinate pairs")
    vertices = []
    for i, vertex in enumerate(volume.outline):
        if not isinstance(vertex, (tuple, list)) or len(vertex) != 2:
            raise DomainValidationError(f"outline[{i}]", "expected exactly two coordinates")
        vertices.append(tuple(_number(v, f"outline[{i}][{j}]") for j, v in enumerate(vertex)))
    outline = tuple(vertices)
    # Inspect ring semantics before float normalization can merge unequal large integers.
    try:
        polygon = polygon_from_outline(tuple(tuple(vertex) for vertex in volume.outline))
    except ValueError as exc:
        raise DomainValidationError("outline", str(exc)) from exc
    object.__setattr__(volume, "height", height)
    object.__setattr__(volume, "outline", outline)
    object.__setattr__(volume, "polygon", polygon)


@dataclass(frozen=True, slots=True)
class Point3D:
    x: float
    y: float
    z: float

    def __post_init__(self) -> None:
        for axis in ("x", "y", "z"):
            object.__setattr__(self, axis, _number(getattr(self, axis), axis))


@dataclass(frozen=True, slots=True)
class Floor:
    name: str
    outline: Outline
    height: Height
    polygon: Polygon = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _validate_volume(self)


@dataclass(frozen=True, slots=True)
class Building:
    name: str
    outline: Outline
    height: Height
    floors: tuple[Floor, ...]
    polygon: Polygon = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _validate_volume(self)
        if not isinstance(self.floors, (tuple, list)):
            raise DomainValidationError("floors", "expected a sequence of Floor instances")
        for i, floor in enumerate(self.floors):
            if not isinstance(floor, Floor):
                raise DomainValidationError(f"floors[{i}]", "expected a Floor instance")
        object.__setattr__(self, "floors", tuple(self.floors))
