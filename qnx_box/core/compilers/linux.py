"""Native Linux and GitHub Actions QNX SDP compiler driver."""

from qnx_box.core.compilers.base import CompilerDriver


class LinuxCompiler(CompilerDriver):
    def build(self, project_dir: str, build_cmd: str) -> int:
        raise NotImplementedError
