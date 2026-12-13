import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qnx_box.core.target_agent import TargetAgentError, ensure_target_agent


class TargetAgentTests(unittest.TestCase):
    def _make_checkout(self, root: Path) -> tuple[Path, Path]:
        project = root / "examples" / "sample"
        project.mkdir(parents=True)
        source = root / "target-agent" / "src" / "main.c"
        source.parent.mkdir(parents=True)
        source.write_text("int main(void) { return 0; }\n", encoding="utf-8")
        return project, source

    def test_builds_architecture_specific_agent_and_reuses_cache(self):
        for architecture, expected_flag, expected_name in (
            ("x86_64", "-Vgcc_ntox86_64", "qnx-agent"),
            ("aarch64le", "-Vgcc_ntoaarch64le", "qnx-agent-aarch64le"),
        ):
            with self.subTest(architecture=architecture), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                project, _ = self._make_checkout(root)
                compiler = unittest.mock.MagicMock()

                def build_and_create(_project, command, _sdp):
                    self.assertIn(expected_flag, command)
                    output = re.search(r'-o "([^"]+)"', command)
                    self.assertIsNotNone(output)
                    Path(output.group(1)).write_bytes(b"QNX ELF")
                    return 0

                compiler.build.side_effect = build_and_create
                with (
                    patch("qnx_box.core.target_agent.platform.system", return_value="Windows"),
                    patch(
                        "qnx_box.core.target_agent.WindowsCompiler",
                        return_value=compiler,
                    ),
                ):
                    first = ensure_target_agent(
                        project,
                        architecture,
                        root / "sdp",
                    )
                    second = ensure_target_agent(
                        project,
                        architecture,
                        root / "sdp",
                    )

                self.assertEqual(first.name, expected_name)
                self.assertEqual(second, first)
                compiler.build.assert_called_once()

    def test_build_failure_is_reported_for_fallback_caller(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            project, _ = self._make_checkout(root)
            compiler = unittest.mock.MagicMock()
            compiler.build.return_value = 1

            with (
                patch("qnx_box.core.target_agent.platform.system", return_value="Windows"),
                patch(
                    "qnx_box.core.target_agent.WindowsCompiler",
                    return_value=compiler,
                ),
                self.assertRaisesRegex(TargetAgentError, "qcc exited with code 1"),
            ):
                ensure_target_agent(project, "x86_64", root / "sdp")

    def test_uses_existing_agent_without_requiring_build_toolchain(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            project, _ = self._make_checkout(root)
            agent = root / "target-agent" / "bin" / "qnx-agent"
            agent.parent.mkdir(parents=True)
            agent.write_bytes(b"prebuilt")

            with patch("qnx_box.core.target_agent.WindowsCompiler") as compiler:
                result = ensure_target_agent(project, "x86_64")

            self.assertEqual(result, agent.resolve())
            compiler.assert_not_called()


if __name__ == "__main__":
    unittest.main()
