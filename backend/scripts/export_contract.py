"""Export OpenAPI from the real application without loading a dataset."""

import json
from pathlib import Path

from building_location.api.app import create_app
from building_location.api.settings import Settings


def build_contract() -> dict:
    return create_app(Settings(dataset_path=Path("unused-for-schema.json"))).openapi()


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[2] / "contracts" / "openapi.json"
    target.write_text(json.dumps(build_contract(), indent=2) + "\n")
    print(target)
