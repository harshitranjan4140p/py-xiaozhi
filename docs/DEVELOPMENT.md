# Development

## Prerequisites

- Windows 10 or later
- .NET SDK 10
- Python 3.12
- A XiaoZhi account capable of creating and binding four agents

## Ren Core

Create a Python 3.12 virtual environment in the workspace, install the
`services/ren-core` package with its development dependencies, and run the
`ren-core` entry point. Runtime data defaults to a project-local `data` folder
(never the system drive) and can be redirected with `REN_DATA_DIR` or
`[app] data_dir` in `config.toml`. A first start migrates an existing legacy
`%LOCALAPPDATA%\Ren` store into the new location automatically.

## Ren Shell

Build `Ren.slnx`, then launch `src/Ren.Shell`. The Shell expects Ren Core at
`http://127.0.0.1:8765` unless overridden with `REN_CORE_URL`.

## Validation

Run Python tests, .NET tests, the architecture checks, and finally the manual
four-agent pairing checklist. Network integration tests are opt-in and never run as
part of the default suite.

## One-command setup

Run the scripts with `powershell -NoProfile -ExecutionPolicy Bypass -File`,
starting with `scripts/setup.ps1` and then `scripts/start-ren.ps1`. The setup script installs
the Python service into `.venv`, publishes the Windows shell to `artifacts/app`,
creates the local config only when missing, and runs both test suites. Optional
sign-in startup is installed with `scripts/install-autostart.ps1` and removed
without deleting data by `scripts/uninstall-autostart.ps1`.
