"""qnx.yaml loading, SDP discovery, and project initialization."""

from pathlib import Path
from typing import Any

import yaml


def load_project(project_dir: str | Path = ".") -> dict[str, Any]:
    config_path = Path(project_dir) / "qnx.yaml"
    if not config_path.exists():
        return {}
    with config_path.open("r", encoding="utf-8") as stream:
        return yaml.safe_load(stream) or {}
