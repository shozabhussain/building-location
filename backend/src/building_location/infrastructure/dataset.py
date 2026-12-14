"""Strict, bounded JSON ingestion followed by whole-dataset geometry validation."""

import json
from dataclasses import dataclass, fields
from pathlib import Path

from shapely.errors import GEOSException

from building_location.domain.geometry import covers_volume, volumes_intersect
from building_location.domain.models import Building, DomainValidationError, Floor


class DatasetError(ValueError):
    """An actionable ingestion failure; no partial dataset is returned."""


@dataclass(frozen=True, slots=True)
class DatasetLimits:
    """Initial admission limits; production sizing requires measurement."""

    max_bytes: int = 10 * 1024 * 1024
    max_buildings: int = 1000
    max_floors_per_building: int = 200
    max_vertices: int = 100000

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{field.name}: expected a positive integer")


def _object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise DatasetError(f"JSON object: duplicate key {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise DatasetError(f"JSON: non-finite numeric constant {value!r}")


def _fields(value: object, required: set[str], path: str) -> dict:
    if not isinstance(value, dict):
        raise DatasetError(f"{path}: expected an object")
    missing, extra = required - value.keys(), value.keys() - required
    if missing:
        raise DatasetError(f"{path}: missing fields {', '.join(sorted(missing))}")
    if extra:
        raise DatasetError(f"{path}: unknown fields {', '.join(sorted(extra))}")
    return value


def _parse_records(data: object, limits: DatasetLimits) -> tuple[Building, ...]:
    if not isinstance(data, list):
        raise DatasetError("buildings: expected an array")
    if len(data) > limits.max_buildings:
        raise DatasetError("buildings: building count exceeds limit")
    buildings = []
    building_names: dict[str, str] = {}
    vertex_count = 0

    def read_geometry(record: dict, path: str) -> tuple:
        nonlocal vertex_count
        raw = record["outline"]
        if isinstance(raw, list):
            vertex_count += len(raw)
            if vertex_count > limits.max_vertices:
                raise DatasetError(f"{path}.outline: total vertex count exceeds limit")
        return record["name"], raw, record["height"]

    for i, raw in enumerate(data):
        path = f"buildings[{i}]"
        record = _fields(raw, {"name", "outline", "height", "floors"}, path)
        name, outline, height = read_geometry(record, path)
        if isinstance(name, str) and name in building_names:
            raise DatasetError(f"{path}.name: duplicate building name {name!r}; first used at {building_names[name]}")
        if isinstance(name, str):
            building_names[name] = f"{path}.name"
        raw_floors = record["floors"]
        if not isinstance(raw_floors, list):
            raise DatasetError(f"{path}.floors: expected an array")
        if len(raw_floors) > limits.max_floors_per_building:
            raise DatasetError(f"{path}.floors: floor count exceeds limit")
        floors = []
        floor_names: dict[str, str] = {}
        for j, raw_floor in enumerate(raw_floors):
            floor_path = f"{path}.floors[{j}]"
            floor_record = _fields(raw_floor, {"name", "outline", "height"}, floor_path)
            floor_name, floor_outline, floor_height = read_geometry(floor_record, floor_path)
            if isinstance(floor_name, str) and floor_name in floor_names:
                raise DatasetError(f"{floor_path}.name: duplicate floor name {floor_name!r}; first used at {floor_names[floor_name]}")
            if isinstance(floor_name, str):
                floor_names[floor_name] = f"{floor_path}.name"
            floors.append((floor_name, floor_outline, floor_height))
        buildings.append((name, outline, height, floors))

    # Finish JSON shape/name/size checks across the entire file before constructing
    # domain values (which validate geometric invariants).
    records = []
    for i, (name, outline, height, floor_values) in enumerate(buildings):
        floors = []
        for j, values in enumerate(floor_values):
            try:
                floors.append(Floor(*values))
            except DomainValidationError as exc:
                raise DatasetError(f"buildings[{i}].floors[{j}].{exc}") from exc
        try:
            records.append(Building(name, outline, height, tuple(floors)))
        except DomainValidationError as exc:
            raise DatasetError(f"buildings[{i}].{exc}") from exc
    return tuple(records)


def _validate_geometry(buildings: tuple[Building, ...]) -> None:
    """Validate relationships using polygons already validated by the models."""

    def separated(records: tuple, paths: list[str]) -> None:
        # Sort indices so polygon associations, source paths, and output order stay intact.
        ordered = sorted(range(len(records)), key=lambda i: records[i].height[0])
        for position, a in enumerate(ordered):
            upper = records[a].height[1]
            for next_position in range(position + 1, len(ordered)):
                b = ordered[next_position]
                # Equality is contact, so it must still reach the geometry predicate.
                if records[b].height[0] > upper:
                    break
                try:
                    conflict = volumes_intersect(records[a].polygon, records[a].height, records[b].polygon, records[b].height)
                except GEOSException as exc:
                    raise DatasetError(f"{paths[a]} and {paths[b]}: geometry intersection failed") from exc
                if conflict:
                    raise DatasetError(f"{paths[a]} and {paths[b]}: peer volumes overlap or touch")

    building_paths = []
    for i, building in enumerate(buildings):
        path = f"buildings[{i}]"
        parent = building.polygon
        building_paths.append(path)
        floor_paths = []
        for j, floor in enumerate(building.floors):
            floor_path = f"{path}.floors[{j}]"
            child = floor.polygon
            try:
                contained = covers_volume(parent, building.height, child, floor.height)
            except GEOSException as exc:
                raise DatasetError(f"{floor_path}: geometry containment failed") from exc
            if not contained:
                raise DatasetError(f"{floor_path}: floor extends outside its parent building")
            floor_paths.append(floor_path)
        separated(building.floors, floor_paths)
    separated(buildings, building_paths)


def parse_dataset(content: bytes, limits: DatasetLimits = DatasetLimits()) -> tuple[Building, ...]:
    """Return immutable records only after every structural and geometric check passes."""
    if len(content) > limits.max_bytes:
        raise DatasetError("dataset: file size exceeds byte limit")
    try:
        data = json.loads(content.decode("utf-8"), object_pairs_hook=_object, parse_constant=_reject_constant)
    except DatasetError:
        raise
    except UnicodeDecodeError as exc:
        raise DatasetError("dataset: expected UTF-8 text") from exc
    except json.JSONDecodeError as exc:
        raise DatasetError(f"JSON line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    except (ValueError, RecursionError) as exc:
        raise DatasetError("JSON: numeric value or nesting exceeds parser limits") from exc
    records = _parse_records(data, limits)
    _validate_geometry(records)
    return records


def load_dataset(path: str | Path, limits: DatasetLimits = DatasetLimits()) -> tuple[Building, ...]:
    """Read at most the byte ceiling plus one; do not trust a file-size precheck."""
    try:
        with Path(path).open("rb") as source:
            content = source.read(limits.max_bytes + 1)
    except OSError as exc:
        raise DatasetError(f"dataset: unable to read file ({exc.strerror or 'I/O error'})") from exc
    return parse_dataset(content, limits)
