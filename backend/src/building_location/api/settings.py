"""Explicit service settings; importing the module never reads a dataset."""

import os
from dataclasses import dataclass, fields
from pathlib import Path

from building_location.infrastructure.dataset import DatasetLimits


@dataclass(frozen=True, slots=True)
class Settings:
    dataset_path: Path
    dataset_limits: DatasetLimits = DatasetLimits()
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1")
    allowed_origins: tuple[str, ...] = ()
    static_dir: Path | None = None

    def __post_init__(self) -> None:
        if not str(self.dataset_path).strip():
            raise ValueError("DATASET_PATH is required")
        object.__setattr__(self, "dataset_path", Path(self.dataset_path))
        if not self.allowed_hosts or any(not host.strip() or "*" in host for host in self.allowed_hosts):
            raise ValueError("ALLOWED_HOSTS must contain exact hostnames, without wildcards")
        if self.static_dir is not None:
            object.__setattr__(self, "static_dir", Path(self.static_dir))
        for origin in self.allowed_origins:
            if origin == "*" or not origin.startswith(("http://", "https://")):
                raise ValueError("ALLOWED_ORIGINS must contain explicit HTTP(S) origins")

    @classmethod
    def from_env(cls) -> "Settings":
        path = os.environ.get("DATASET_PATH", "").strip()
        if not path:
            raise ValueError("DATASET_PATH is required")
        defaults = DatasetLimits()
        limits = DatasetLimits(**{
            item.name: int(os.environ.get("DATASET_" + item.name.upper(), getattr(defaults, item.name)))
            for item in fields(defaults)
        })
        return cls(
            dataset_path=Path(path), dataset_limits=limits,
            static_dir=Path(os.environ["STATIC_DIR"]) if os.environ.get("STATIC_DIR") else None,
            allowed_hosts=tuple(v.strip() for v in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if v.strip()),
            allowed_origins=tuple(v.strip() for v in os.environ.get("ALLOWED_ORIGINS", "").split(",") if v.strip()),
        )
