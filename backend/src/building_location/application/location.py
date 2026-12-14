"""Point-location use case; independent of HTTP and concrete storage."""


import logging

from shapely.errors import GEOSException

from building_location.application.results import BuildingFound, FloorFound, LocationResult, NoBuilding
from building_location.domain.geometry import contains_point
from building_location.domain.models import Building, Floor, Point3D
from building_location.logging import correlation_id

logger = logging.getLogger(__name__)


class InvalidPointError(ValueError):
    """A caller supplied something other than three finite numeric coordinates."""


class LocationQueryError(RuntimeError):
    """The query could not be evaluated safely; never a no-match result."""


class DatasetInvariantError(LocationQueryError):
    """The dataset allows multiple exact peer matches."""


class LocationService:
    def __init__(self, buildings: tuple[Building, ...]) -> None:
        """Own records already validated by the loader; do not repeat ingestion."""
        self._buildings = tuple(buildings)
        self._bounds = tuple(b.polygon.bounds for b in self._buildings)

    def locate(self, point: Point3D) -> LocationResult:
        if not isinstance(point, Point3D):
            raise InvalidPointError("Expected Point3D")
        logger.debug("point_accepted correlation_id=%s", correlation_id.get())
        if not self._buildings:
            logger.debug("empty_dataset correlation_id=%s", correlation_id.get())
            logger.debug("final_result correlation_id=%s outcome=NO_BUILDING", correlation_id.get())
            return NoBuilding(outcome="NO_BUILDING", building=None, floor=None, reason="EMPTY_DATASET")

        building_match = None
        candidates = 0
        logger.debug("building_candidate_filtering correlation_id=%s buildings=%d", correlation_id.get(), len(self._buildings))
        for building, (x0, y0, x1, y1) in zip(self._buildings, self._bounds):
            if not (building.height[0] <= point.z <= building.height[1]
                    and x0 <= point.x <= x1 and y0 <= point.y <= y1):
                continue
            candidates += 1
            if self._contains(building, point):
                if building_match is not None:
                    raise DatasetInvariantError("Multiple buildings contain the point")
                building_match = building
        logger.debug("exact_building_matching correlation_id=%s candidates=%d matches=%d",
                     correlation_id.get(), candidates, int(building_match is not None))
        if building_match is None:
            logger.debug("final_result correlation_id=%s outcome=NO_BUILDING", correlation_id.get())
            return NoBuilding(outcome="NO_BUILDING", building=None, floor=None, reason="OUTSIDE_BUILDINGS")

        floor_match = None
        logger.debug("floor_checks correlation_id=%s floors=%d", correlation_id.get(), len(building_match.floors))
        for floor in building_match.floors:
            if self._contains(floor, point):
                if floor_match is not None:
                    raise DatasetInvariantError("Multiple floors contain the point")
                floor_match = floor
        logger.debug("floor_matching correlation_id=%s matches=%d", correlation_id.get(), int(floor_match is not None))
        if floor_match is None:
            logger.debug("final_result correlation_id=%s outcome=BUILDING_FOUND", correlation_id.get())
            return BuildingFound(outcome="BUILDING_FOUND", building=building_match.name, floor=None, reason="NO_FLOOR_AT_LOCATION")
        logger.debug("final_result correlation_id=%s outcome=FLOOR_FOUND", correlation_id.get())
        return FloorFound(outcome="FLOOR_FOUND", building=building_match.name, floor=floor_match.name)

    def _contains(self, volume: Building | Floor, point: Point3D) -> bool:
        try:
            return contains_point(volume.polygon, volume.height, point)
        except (ValueError, GEOSException, RuntimeWarning) as exc:
            raise LocationQueryError("Geometry could not be evaluated") from exc
