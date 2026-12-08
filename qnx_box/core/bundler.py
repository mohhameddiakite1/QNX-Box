"""ELF shared-library dependency resolution."""

import os
import re
import shutil
import subprocess
import platform
import tempfile
from pathlib import Path
from typing import Iterable


def parse_needed_entries(readelf_output: str) -> list[str]:
    """Extract NEEDED shared-library names from readelf -d output."""
    names: list[str] = []
    pattern = re.compile(r"\(NEEDED\).*?\[([^\]]+)\]")
    for match in pattern.finditer(readelf_output):
        name = match.group(1)
        if name not in names:
            names.append(name)
    return names


def _target_roots(sdp_path: str | Path) -> Iterable[Path]:
    sdp = Path(sdp_path)
    qnx_target = os.environ.get("QNX_TARGET")
    if qnx_target:
        yield Path(qnx_target)
    # Prefer the target layout, with the SDP root as a compatibility fallback.
    yield sdp / "target"
    yield sdp


def find_library(
    library_name: str,
    sdp_path: str | Path,
    architecture: str,
) -> Path | None:
    """Find a NEEDED library in QNX target library directories."""
    relative_dirs = (
        Path(architecture) / "lib",
        Path(architecture) / "usr" / "lib",
        Path("qnx" + ("8" if architecture == "x86_64" else "8")) / architecture / "lib",
    )
    for root in _target_roots(sdp_path):
        for relative_dir in relative_dirs:
            candidate = root / relative_dir / library_name
            if candidate.is_file():
                return candidate.resolve()

    # Non-standard SDP layouts are uncommon, but an exact recursive match
    # keeps bundling useful when the target directory structure changes.
    for root in _target_roots(sdp_path):
        if root.is_dir():
            for candidate in root.rglob(library_name):
                if candidate.is_file():
                    return candidate.resolve()
    return None


def bundle_dependencies(
    artifact_path: str | Path,
    sdp_path: str | Path,
    architecture: str,
    bundle_dir: str | Path | None = None,
) -> dict[str, list[str] | str]:
    """Resolve NEEDED entries and copy them into the project bundle."""
    artifact = Path(artifact_path).resolve()
    if bundle_dir is None:
        bundle_dir = artifact.parent / "bundle" / "lib"
    bundle = Path(bundle_dir).resolve()
    bundle.mkdir(parents=True, exist_ok=True)

    readelf = "ntoaarch64-readelf" if architecture == "aarch64le" else "ntox86_64-readelf"
    if platform.system() == "Windows":
        env_bat = Path(sdp_path) / "qnxsdp-env.bat"
        # Loading the batch in the same process context makes architecture-
        # specific nto*-readelf tools available on Windows.
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".bat",
            encoding="utf-8",
            delete=False,
        ) as batch:
            batch.write(
                f'@echo off\r\ncall "{env_bat}"\r\n'
                f'{readelf} -d "{artifact}"\r\n'
            )
            batch_path = Path(batch.name)
        try:
            process = subprocess.run(
                ["cmd.exe", "/d", "/c", str(batch_path)],
                capture_output=True,
                text=True,
                check=False,
            )
        finally:
            batch_path.unlink(missing_ok=True)
    else:
        process = subprocess.run(
            [readelf, "-d", str(artifact)],
            capture_output=True,
            text=True,
            check=False,
        )
    if process.returncode != 0:
        raise RuntimeError(
            f"Failed to inspect ELF dependencies with {readelf}: "
            f"{process.stderr.strip() or 'unknown readelf error'}"
        )

    bundled: list[str] = []
    unresolved: list[str] = []
    for library_name in parse_needed_entries(process.stdout):
        source = find_library(library_name, sdp_path, architecture)
        if source is None:
            unresolved.append(library_name)
            continue
        destination = bundle / library_name
        if not destination.exists() or not source.samefile(destination):
            shutil.copy2(source, destination)
        bundled.append(library_name)

    return {
        "bundle_dir": str(bundle),
        "bundled": bundled,
        "unresolved": unresolved,
    }


def bundle_elf(
    artifact_path: str | Path,
    sdp_path: str | Path,
    architecture: str,
    bundle_dir: str | Path | None = None,
) -> dict[str, list[str] | str]:
    """Backward-compatible descriptive entry point for ELF bundling."""
    return bundle_dependencies(artifact_path, sdp_path, architecture, bundle_dir)
