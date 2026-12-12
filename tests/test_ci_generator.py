import tempfile
import unittest
from pathlib import Path

from qnx_box.core.ci_generator import export_ci, generate_ci_workflow


class CiGeneratorTests(unittest.TestCase):
    def _make_project(self, project: Path) -> None:
        (project / "qnx.yaml").write_text(
            """
project:
  name: ci-test
target:
  arch: x86_64
build:
  system: single-file
  cmd: qcc main.c -o app
  artifact: app
run:
  cmd: ./app
  test_cmd: ./app --test
  timeout_sec: 30
""".strip(),
            encoding="utf-8",
        )

    def test_generate_ci_workflow_contains_required_sections(self):
        workflow = generate_ci_workflow(
            {
                "project": {"name": "ci-test"},
                "target": {"arch": "x86_64"},
                "build": {"cmd": "qcc main.c -o app", "artifact": "app"},
                "run": {"cmd": "./app", "test_cmd": "./app --test"},
            }
        )

        self.assertIn("name: ci-test CI", workflow)
        self.assertIn("actions/checkout@v4", workflow)
        self.assertIn("  push:\n  workflow_dispatch:", workflow)
        self.assertIn("permissions:\n  contents: read", workflow)
        self.assertNotIn("pull_request:", workflow)
        self.assertIn(
            "if: github.event_name == 'push' || "
            "github.event_name == 'workflow_dispatch'",
            workflow,
        )
        self.assertIn(
            'runs-on: [self-hosted, "${{ github.actor }}"]',
            workflow,
        )
        self.assertIn("timeout-minutes: 5", workflow)
        self.assertIn(
            "# For one shared runner, change runs-on to: [self-hosted]",
            workflow,
        )
        self.assertIn(
            "      - name: Install QNX-Box\n"
            "        working-directory: ${{ github.workspace }}\n",
            workflow,
        )
        self.assertIn("python -m pip install -e .", workflow)
        self.assertIn("run: qnx-box test\n", workflow)
        self.assertNotIn("ubuntu-latest", workflow)
        self.assertNotIn("QNX_BOX_TEST_CMD", workflow)

    def test_export_ci_writes_workflow_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir)
            self._make_project(project)

            result = export_ci(project)

            output = project / ".github" / "workflows" / "qnx-ci.yml"
            self.assertTrue(result["written"])
            self.assertTrue(output.is_file())
            self.assertEqual(output.read_text(encoding="utf-8"), result["yaml"])


if __name__ == "__main__":
    unittest.main()
