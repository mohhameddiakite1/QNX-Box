from pathlib import Path

from setuptools import find_packages, setup


ROOT = Path(__file__).resolve().parent


def read_requirements() -> list[str]:
    requirements_file = ROOT / "requirements.txt"
    if not requirements_file.exists():
        return []

    return [
        line.strip()
        for line in requirements_file.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]


setup(
    name="qnx-box",
    version="1.1",
    description="Cross-platform QNX 8.0 build, run, and CI orchestrator",
    python_requires=">=3.11",
    packages=find_packages(include=("qnx_box", "qnx_box.*")),
    install_requires=read_requirements(),
    entry_points={
        "console_scripts": [
            "qnx-box=qnx_box.cli:main",
        ]
    },
)
