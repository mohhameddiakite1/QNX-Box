---
name: verify
description: Run syntax, import, unit test, and CLI smoke checks to verify QNX-Box Core/CLI changes before concluding a task.
---

# QNX-Box Core/CLI Verification Skill

Verify all created or modified Core/CLI files using deterministic checks before reporting a task as complete. Use the contributor's active project Python environment, such as `.venv` or Conda, when running Python commands.

## 1. Python Static & Import Checks (Always Run on Modified `.py` Files)
1. **Syntax & Bytecode Check:**
   `python -m py_compile <modified_file.py>`
2. **Import & Startup Sanity Check:**
   `python -c "import <module_path>"` (e.g., `import qnx_box.core.config`) to verify there are no missing imports, circular dependencies, or top-level errors.
3. **Dependency Check (If `requirements.txt` was modified):**
   `python -m pip check`
4. **Linter & Type Checks (Run if installed in the active environment):**
   - `ruff check <modified_file.py>`
   - `mypy <modified_file.py>`

## 2. Automated Unit Tests (Run Whenever `tests/` Exists)
- Run `pytest` (or `python -m unittest discover -s tests`) and confirm all unit tests pass.

## 3. Core/CLI Functional Smoke Checks
- **CLI Entrypoint (`qnx_box.py` / `qnx_box/cli.py`):**
  Run `python qnx_box.py --help` and execute the modified subcommand (`init`, `build`, `run`, `test`, or `export-ci`) in an isolated temporary directory or against `examples/01-hello-qnx`.
- **Config & YAML Output (`qnx.yaml` / `.github/workflows/qnx-ci.yml`):**
  Validate generated YAML files with:
  `python -c "import yaml; yaml.safe_load(open('<file>'))"`
- **QNX Toolchain Integration (When testing `compilers/windows.py`, `bundler.py`, or `qemu_manager.py`):**
  Verify against the local QNX SDP 8.0 installation (`C:\Users\Utilisateur\qnx806`) and QEMU (`qemu-system-x86_64`) following `docs/QNX_Windows_Setup_Guide.md`. Clean up temporary test artifacts afterward.

## 4. Failure Policy
- If any check fails, diagnose the root cause from the error output, fix the code properly, and re-run the failing check until it passes cleanly.
- Never suppress errors with broad `except: pass` blocks or `# type: ignore` comments unless strictly necessary and documented.
