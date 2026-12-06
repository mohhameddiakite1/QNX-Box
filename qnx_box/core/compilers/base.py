"""Abstract compiler driver interface."""

from abc import ABC, abstractmethod


class CompilerDriver(ABC):
    @abstractmethod
    def build(self, project_dir: str, build_cmd: str) -> int:
        """Run a build command and return its process exit code."""
