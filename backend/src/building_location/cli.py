"""Validate a dataset without running a server."""

import argparse
import sys
from dataclasses import fields

from building_location.infrastructure.dataset import DatasetError, DatasetLimits, load_dataset


def positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected a positive integer") from exc
    if number <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate building/floor JSON geometry.")
    parser.add_argument("dataset", help="UTF-8 JSON dataset path")
    defaults = DatasetLimits()
    for field in fields(defaults):
        parser.add_argument("--" + field.name.replace("_", "-"), type=positive_int, default=getattr(defaults, field.name))
    args = parser.parse_args(argv)
    limits = DatasetLimits(**{field.name: getattr(args, field.name) for field in fields(defaults)})
    try:
        buildings = load_dataset(args.dataset, limits)
    except DatasetError as exc:
        print(f"Invalid dataset: {exc}", file=sys.stderr)
        return 1
    print(f"Valid dataset: {len(buildings)} building(s), {sum(len(b.floors) for b in buildings)} floor(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
