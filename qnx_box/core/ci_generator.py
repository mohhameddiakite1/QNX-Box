"""GitHub Actions workflow generation."""

from pathlib import Path
from typing import Any

from qnx_box.core.config import ConfigError, load_project


DEFAULT_CI_PATH = Path(".github") / "workflows" / "qnx-ci.yml"


def _project_name(config: dict[str, Any]) -> str:
    name = str(config["project"]["name"]).strip()
    return name or "QNX 8.0 CI"


def generate_ci_workflow(
    project_dir: str | Path | dict[str, Any] = ".",
) -> str:
    """Generate a GitHub Actions workflow for a QNX-Box project."""
    if isinstance(project_dir, dict):
        config = project_dir
        project_path = Path(".")
    else:
        project_path = Path(project_dir).resolve()
        config = load_project(project_path)

    name = _project_name(config)
    test_cmd = str(config["run"].get("test_cmd") or "").strip()
    test_step = "      - name: Run QNX tests\n"
    test_step += "        run: qnx-box test --ci\n"

    workflow = f"""name: {name} CI

on:
  push:
  pull_request:

jobs:
  build-and-test:
    runs-on: ubuntu-latest

    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Install QNX-Box
        run: |
          python -m pip install --upgrade pip
          python -m pip install -r requirements.txt
          python -m pip install -e .

      - name: Generate QNX toolchain
        run: qnx-box init

{test_step}
"""

    if test_cmd:
        workflow = workflow.replace(
            "      - name: Run QNX tests\n        run: qnx-box test --ci\n",
            "      - name: Run QNX tests\n"
            "        env:\n"
            "          QNX_BOX_TEST_CMD: "
            f'"{test_cmd}"\n'
            "        run: qnx-box test --ci\n",
        )

    return workflow


def export_ci(
    project_dir: str | Path = ".",
    write_file: bool = True,
) -> dict[str, Any]:
    """Generate the workflow and optionally write it to the repository."""
    project_path = Path(project_dir).resolve()
    yaml_text = generate_ci_workflow(project_path)
    ci_path = project_path / DEFAULT_CI_PATH

    written = False
    if write_file:
        ci_path.parent.mkdir(parents=True, exist_ok=True)
        ci_path.write_text(yaml_text, encoding="utf-8")
        written = True

    return {
        "yaml": yaml_text,
        "path": str(DEFAULT_CI_PATH).replace("\\", "/"),
        "written": written,
    }


def generate_workflow(
    project_dir: str | Path | dict[str, Any] = ".",
) -> str:
    """Compatibility alias for workflow generation."""
    return generate_ci_workflow(project_dir)


def write_ci_workflow(project_dir: str | Path = ".") -> dict[str, Any]:
    """Compatibility alias for writing the workflow."""
    return export_ci(project_dir, write_file=True)
