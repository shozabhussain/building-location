"""Application query results shared directly with the API."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

Name = Annotated[str, Field(min_length=1, pattern=r"\S")]


class ResultModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class FloorFound(ResultModel):
    outcome: Literal["FLOOR_FOUND"]
    building: Name
    floor: Name


class BuildingFound(ResultModel):
    outcome: Literal["BUILDING_FOUND"]
    building: Name
    floor: None
    reason: Literal["NO_FLOOR_AT_LOCATION"]


class NoBuilding(ResultModel):
    outcome: Literal["NO_BUILDING"]
    building: None
    floor: None
    reason: Literal["OUTSIDE_BUILDINGS", "EMPTY_DATASET"]


LocationResult = Annotated[FloorFound | BuildingFound | NoBuilding, Field(discriminator="outcome")]
location_result = TypeAdapter(LocationResult)
