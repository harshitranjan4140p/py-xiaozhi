from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class CodexCliService:
    """Bounded bridge to the locally installed official Codex CLI."""

    def __init__(self, project_root: Path, workspace_root: Path) -> None:
        self.project_root = project_root.resolve()
        self.workspace_root = workspace_root.resolve()
        self.improvement_root = self.workspace_root.parent / "self-improvement"
        # The Codex CLI keeps its auth and state under %USERPROFILE%\.codex,
        # which normally means the system drive. Redirect the child's
        # USERPROFILE so Codex state follows Ren's data folder.
        self.codex_home = self.workspace_root.parent / "codex-home"

    def _environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        environment["USERPROFILE"] = str(self.codex_home)
        return environment

    def executable(self) -> str | None:
        candidates = (
            "codex.cmd" if os.name == "nt" else "codex",
            "codex.exe",
            "codex",
        )
        return next((path for name in candidates if (path := shutil.which(name))), None)

    async def status(self) -> dict[str, Any]:
        executable = self.executable()
        if not executable:
            return {
                "available": False,
                "installed": False,
                "logged_in": False,
                "detail": "Install the official Codex CLI and run codex login.",
            }
        version = await asyncio.to_thread(self._run_short, [executable, "--version"])
        login = await asyncio.to_thread(self._run_short, [executable, "login", "status"])
        login_text = str(login["output"])
        auth_method = (
            "chatgpt"
            if "chatgpt" in login_text.casefold()
            else "api_key"
            if "api key" in login_text.casefold()
            else "unknown"
        )
        git = shutil.which("git")
        return {
            "available": version["returncode"] == 0 and login["returncode"] == 0,
            "installed": version["returncode"] == 0,
            "logged_in": login["returncode"] == 0,
            "version": version["output"],
            "login_status": login_text,
            "auth_method": auth_method,
            "executable": executable,
            "execution_policy": "ephemeral workspace-write sandbox",
            "dangerous_bypass_enabled": False,
            "self_edit_supported": bool(git and (self.project_root / ".git").exists()),
            "self_edit_policy": "isolated worktree, validation before apply, reversible patch",
            "sign_in_action": (
                ""
                if login["returncode"] == 0
                else "Run `codex login` and complete the browser flow."
            ),
        }

    async def run(
        self,
        prompt: str,
        *,
        target: str = "workspace",
        path: str = "",
        timeout_seconds: int = 900,
    ) -> dict[str, Any]:
        if not prompt.strip():
            raise ValueError("Codex prompt is required")
        if len(prompt) > 20_000:
            raise ValueError("Codex prompt exceeds 20,000 characters")
        if target == "project":
            raise ValueError(
                "Direct edits to Ren's project are disabled; use the isolated self-edit workflow"
            )
        executable = self.executable()
        if not executable:
            raise RuntimeError("The official Codex CLI is not installed")
        workdir = self._target_path(target, path)
        workdir.mkdir(parents=True, exist_ok=True)
        return await self._execute(executable, prompt.strip(), workdir, timeout_seconds)

    async def self_edit(
        self,
        goal: str,
        *,
        timeout_seconds: int = 1200,
        validation: str = "auto",
    ) -> dict[str, Any]:
        if not goal.strip():
            raise ValueError("Self-edit goal is required")
        if len(goal) > 20_000:
            raise ValueError("Self-edit goal exceeds 20,000 characters")
        executable = self.executable()
        if not executable:
            raise RuntimeError("The official Codex CLI is not installed")
        if not shutil.which("git") or not (self.project_root / ".git").exists():
            raise RuntimeError("Ren self-editing requires Git and a Git project root")
        if validation not in {"auto", "full", "python", "dotnet", "none"}:
            raise ValueError("validation must be auto, full, python, dotnet, or none")

        run_id = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
        run_dir = (self.improvement_root / "runs" / run_id).resolve()
        worktree = (run_dir / "worktree").resolve()
        if not run_dir.is_relative_to(self.improvement_root.resolve()):
            raise RuntimeError("Invalid self-improvement run path")
        run_dir.mkdir(parents=True, exist_ok=False)
        metadata: dict[str, Any] = {
            "run_id": run_id,
            "goal": goal.strip(),
            "created_at": datetime.now(UTC).isoformat(),
            "state": "preparing",
            "applied": False,
            "rolled_back": False,
            "validation_mode": validation,
        }
        self._write_metadata(run_dir, metadata)
        baseline_commit = ""
        candidate_patch = b""
        codex_result: dict[str, Any] = {}
        validation_result: dict[str, Any] = {
            "mode": validation,
            "passed": validation == "none",
            "checks": [],
        }
        apply_result: dict[str, Any] = {"ok": False, "output": "Not attempted"}
        try:
            baseline_commit = await asyncio.to_thread(
                self._prepare_worktree, worktree
            )
            metadata.update(
                {"state": "editing", "baseline_commit": baseline_commit}
            )
            self._write_metadata(run_dir, metadata)
            prompt = self._self_edit_prompt(goal)
            codex_result = await self._execute(
                executable, prompt, worktree, timeout_seconds
            )
            candidate_patch = await asyncio.to_thread(
                self._candidate_patch, worktree, baseline_commit
            )
            if len(candidate_patch) > 20 * 1024 * 1024:
                raise RuntimeError(
                    "Self-edit patch exceeds the 20 MiB safety limit; use a normal scoped coding task for large assets"
                )
            (run_dir / "changes.patch").write_bytes(candidate_patch)
            metadata.update(
                {
                    "state": "validating",
                    "codex_ok": bool(codex_result.get("ok")),
                    "patch_bytes": len(candidate_patch),
                }
            )
            self._write_metadata(run_dir, metadata)
            if codex_result.get("ok") and candidate_patch:
                validation_result = await self._validate(worktree, validation)
            elif not candidate_patch:
                validation_result = {
                    "mode": validation,
                    "passed": False,
                    "checks": [],
                    "detail": "Codex produced no file changes.",
                }
            if codex_result.get("ok") and candidate_patch and validation_result["passed"]:
                apply_result = await asyncio.to_thread(
                    self._apply_patch, candidate_patch, False
                )
            metadata.update(
                {
                    "state": "applied" if apply_result.get("ok") else "candidate",
                    "applied": bool(apply_result.get("ok")),
                    "applied_at": (
                        datetime.now(UTC).isoformat() if apply_result.get("ok") else ""
                    ),
                    "validation_passed": bool(validation_result.get("passed")),
                    "codex_ok": bool(codex_result.get("ok")),
                    "apply_output": str(apply_result.get("output", ""))[-4000:],
                }
            )
            self._write_metadata(run_dir, metadata)
            return {
                "ok": bool(apply_result.get("ok")),
                "run_id": run_id,
                "state": metadata["state"],
                "applied": metadata["applied"],
                "restart_required": bool(metadata["applied"]),
                "patch_path": str(run_dir / "changes.patch"),
                "codex": codex_result,
                "validation": validation_result,
                "apply": apply_result,
                "rollback_available": bool(metadata["applied"]),
                "detail": (
                    "Validated changes were applied to Ren's project. Restart Ren after the job result is delivered."
                    if metadata["applied"]
                    else "The candidate was not applied. Inspect the Codex or validation result and patch."
                ),
            }
        except Exception as exc:
            metadata.update({"state": "failed", "error": str(exc)})
            if candidate_patch and not (run_dir / "changes.patch").exists():
                (run_dir / "changes.patch").write_bytes(candidate_patch)
            self._write_metadata(run_dir, metadata)
            return {
                "ok": False,
                "run_id": run_id,
                "state": "failed",
                "applied": False,
                "error": str(exc),
                "patch_path": (
                    str(run_dir / "changes.patch")
                    if (run_dir / "changes.patch").exists()
                    else ""
                ),
                "codex": codex_result,
                "validation": validation_result,
            }
        finally:
            await asyncio.to_thread(self._remove_worktree, worktree)

    async def rollback(self, run_id: str) -> dict[str, Any]:
        run_dir = self._run_dir(run_id)
        metadata = self._read_metadata(run_dir)
        if not metadata.get("applied"):
            raise ValueError("This self-edit run was not applied")
        if metadata.get("rolled_back"):
            return {
                "ok": True,
                "state": "already_rolled_back",
                "run_id": run_id,
            }
        patch_path = run_dir / "changes.patch"
        if not patch_path.exists():
            raise FileNotFoundError("The self-edit patch is missing")
        result = await asyncio.to_thread(
            self._apply_patch, patch_path.read_bytes(), True
        )
        if result.get("ok"):
            metadata.update(
                {
                    "state": "rolled_back",
                    "rolled_back": True,
                    "rolled_back_at": datetime.now(UTC).isoformat(),
                }
            )
            self._write_metadata(run_dir, metadata)
        return {"run_id": run_id, "state": metadata["state"], **result}

    async def list_runs(self, limit: int = 20) -> dict[str, Any]:
        root = self.improvement_root / "runs"
        items: list[dict[str, Any]] = []
        if root.exists():
            for run_dir in sorted(root.iterdir(), reverse=True):
                if not run_dir.is_dir() or not (run_dir / "metadata.json").exists():
                    continue
                try:
                    metadata = self._read_metadata(run_dir)
                except Exception:
                    continue
                metadata["patch_path"] = str(run_dir / "changes.patch")
                items.append(metadata)
                if len(items) >= max(1, min(int(limit), 100)):
                    break
        return {"ok": True, "runs": items}

    async def _execute(
        self,
        executable: str,
        prompt: str,
        workdir: Path,
        timeout_seconds: int,
    ) -> dict[str, Any]:
        command = [
            executable,
            "exec",
            "--json",
            "--ephemeral",
            "--sandbox",
            "workspace-write",
            "--color",
            "never",
            "-C",
            str(workdir),
        ]
        if not (workdir / ".git").exists() and not any(
            (parent / ".git").exists() for parent in workdir.parents if parent == self.project_root
        ):
            command.append("--skip-git-repo-check")
        command.append(prompt.strip())
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=str(workdir),
            env=self._environment(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), timeout=max(30, min(int(timeout_seconds), 1800))
            )
        except TimeoutError as exc:
            process.kill()
            await process.wait()
            raise TimeoutError("Codex execution timed out and was stopped") from exc
        stdout_text = stdout.decode("utf-8", errors="replace")
        stderr_text = stderr.decode("utf-8", errors="replace")
        events = []
        final_message = ""
        for line in stdout_text.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            events.append(event)
            item = event.get("item") or {}
            if isinstance(item, dict) and item.get("type") == "agent_message":
                final_message = str(item.get("text") or final_message)
        return {
            "ok": process.returncode == 0,
            "returncode": process.returncode,
            "working_directory": str(workdir),
            "sandbox": "workspace-write",
            "ephemeral": True,
            "final_message": final_message[-30_000:],
            "events": events[-30:],
            "stderr": stderr_text[-8_000:],
        }

    def _prepare_worktree(self, worktree: Path) -> str:
        worktree.parent.mkdir(parents=True, exist_ok=True)
        result = self._run_bytes(
            ["git", "worktree", "add", "--detach", str(worktree), "HEAD"],
            cwd=self.project_root,
            timeout=120,
        )
        self._require_success(result, "Could not create isolated self-edit worktree")
        baseline_patch = self._run_bytes(
            ["git", "diff", "--binary", "HEAD", "--", "."],
            cwd=self.project_root,
            timeout=120,
        )
        self._require_success(baseline_patch, "Could not snapshot current tracked changes")
        if baseline_patch["stdout"]:
            applied = self._run_bytes(
                ["git", "apply", "--binary", "--whitespace=nowarn", "-"],
                cwd=worktree,
                input_bytes=baseline_patch["stdout"],
                timeout=120,
            )
            self._require_success(applied, "Could not reproduce current tracked changes")
        untracked = self._run_bytes(
            ["git", "ls-files", "--others", "--exclude-standard", "-z"],
            cwd=self.project_root,
            timeout=120,
        )
        self._require_success(untracked, "Could not snapshot current untracked files")
        for raw_relative in untracked["stdout"].split(b"\0"):
            if not raw_relative:
                continue
            relative = Path(raw_relative.decode("utf-8", errors="surrogateescape"))
            source = (self.project_root / relative).resolve()
            destination = (worktree / relative).resolve()
            if not source.is_relative_to(self.project_root) or not destination.is_relative_to(worktree):
                raise RuntimeError("An untracked path escaped the project root")
            if source.is_file():
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
        added = self._run_bytes(["git", "add", "-A"], cwd=worktree, timeout=120)
        self._require_success(added, "Could not stage the self-edit baseline")
        committed = self._run_bytes(
            [
                "git",
                "-c",
                "user.name=Ren Self Edit",
                "-c",
                "user.email=ren-self-edit@localhost",
                "commit",
                "--allow-empty",
                "--no-gpg-sign",
                "-m",
                "Ren isolated self-edit baseline",
            ],
            cwd=worktree,
            timeout=120,
        )
        self._require_success(committed, "Could not commit the isolated baseline")
        revision = self._run_bytes(
            ["git", "rev-parse", "HEAD"], cwd=worktree, timeout=30
        )
        self._require_success(revision, "Could not identify the isolated baseline")
        return revision["stdout"].decode("ascii", errors="replace").strip()

    def _candidate_patch(self, worktree: Path, baseline_commit: str) -> bytes:
        added = self._run_bytes(["git", "add", "-A"], cwd=worktree, timeout=120)
        self._require_success(added, "Could not stage the candidate changes")
        diff = self._run_bytes(
            ["git", "diff", "--cached", "--binary", baseline_commit, "--", "."],
            cwd=worktree,
            timeout=120,
        )
        self._require_success(diff, "Could not create the candidate patch")
        return diff["stdout"]

    async def _validate(self, worktree: Path, mode: str) -> dict[str, Any]:
        if mode == "none":
            return {
                "mode": mode,
                "passed": True,
                "checks": [],
                "detail": "Validation was explicitly disabled.",
            }
        run_python = mode in {"auto", "full", "python"} and (
            worktree / "services" / "ren-core" / "tests"
        ).exists()
        run_dotnet = mode in {"auto", "full", "dotnet"} and (
            worktree / "Ren.slnx"
        ).exists()
        checks: list[dict[str, Any]] = []
        environment = self._environment()
        python_source = worktree / "services" / "ren-core" / "src"
        environment["PYTHONPATH"] = os.pathsep.join(
            [str(python_source), environment.get("PYTHONPATH", "")]
        ).rstrip(os.pathsep)
        if run_python:
            checks.append(
                await self._run_validation(
                    "python.compile",
                    [
                        sys.executable,
                        "-m",
                        "compileall",
                        "-q",
                        str(python_source),
                    ],
                    worktree,
                    environment,
                    180,
                )
            )
            if checks[-1]["ok"]:
                checks.append(
                    await self._run_validation(
                        "python.tests",
                        [
                            sys.executable,
                            "-m",
                            "pytest",
                            str(worktree / "services" / "ren-core" / "tests"),
                            "-q",
                        ],
                        worktree,
                        environment,
                        900,
                    )
                )
        if run_dotnet:
            checks.append(
                await self._run_validation(
                    "dotnet.build",
                    ["dotnet", "build", str(worktree / "Ren.slnx"), "-c", "Release"],
                    worktree,
                    environment,
                    900,
                )
            )
            if checks[-1]["ok"]:
                checks.append(
                    await self._run_validation(
                        "dotnet.tests",
                        [
                            "dotnet",
                            "test",
                            str(worktree / "Ren.slnx"),
                            "-c",
                            "Release",
                            "--no-build",
                        ],
                        worktree,
                        environment,
                        900,
                    )
                )
        if not checks:
            return {
                "mode": mode,
                "passed": False,
                "checks": [],
                "detail": "No validation workflow matched this project.",
            }
        return {
            "mode": mode,
            "passed": all(check["ok"] for check in checks),
            "checks": checks,
        }

    async def _run_validation(
        self,
        name: str,
        command: list[str],
        cwd: Path,
        environment: dict[str, str],
        timeout: int,
    ) -> dict[str, Any]:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=str(cwd),
            env=environment,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=flags,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
        except TimeoutError:
            process.kill()
            await process.wait()
            return {"name": name, "ok": False, "returncode": -1, "output": "Timed out"}
        output = (stdout + b"\n" + stderr).decode("utf-8", errors="replace")
        return {
            "name": name,
            "ok": process.returncode == 0,
            "returncode": process.returncode,
            "output": output[-12_000:],
        }

    def _apply_patch(self, patch: bytes, reverse: bool) -> dict[str, Any]:
        if not patch:
            return {"ok": False, "output": "Patch is empty"}
        arguments = ["git", "apply", "--binary", "--whitespace=nowarn"]
        if reverse:
            arguments.append("--reverse")
        checked = self._run_bytes(
            [*arguments, "--check", "-"],
            cwd=self.project_root,
            input_bytes=patch,
            timeout=120,
        )
        if checked["returncode"] != 0:
            return {
                "ok": False,
                "output": "Patch no longer applies cleanly: " + self._decode_process(checked),
            }
        applied = self._run_bytes(
            [*arguments, "-"],
            cwd=self.project_root,
            input_bytes=patch,
            timeout=120,
        )
        return {
            "ok": applied["returncode"] == 0,
            "output": self._decode_process(applied),
        }

    def _remove_worktree(self, worktree: Path) -> None:
        if not worktree.exists():
            return
        resolved = worktree.resolve()
        if not resolved.is_relative_to(self.improvement_root.resolve()):
            return
        removed = self._run_bytes(
            ["git", "worktree", "remove", "--force", str(resolved)],
            cwd=self.project_root,
            timeout=120,
        )
        if removed["returncode"] != 0 and resolved.exists():
            shutil.rmtree(resolved)
            self._run_bytes(
                ["git", "worktree", "prune"], cwd=self.project_root, timeout=30
            )

    def _run_dir(self, run_id: str) -> Path:
        if not run_id or any(character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for character in run_id):
            raise ValueError("Invalid self-edit run identifier")
        run_dir = (self.improvement_root / "runs" / run_id).resolve()
        if not run_dir.is_relative_to(self.improvement_root.resolve()):
            raise ValueError("Invalid self-edit run path")
        if not run_dir.exists():
            raise FileNotFoundError("Self-edit run was not found")
        return run_dir

    @staticmethod
    def _self_edit_prompt(goal: str) -> str:
        return f"""You are editing Ren itself inside an isolated Git worktree.

User-approved goal:
{goal.strip()}

Contract:
- Inspect repository instructions and architecture before editing.
- Preserve existing behavior and user work; make only the smallest complete change for the goal.
- Do not weaken authentication, permission, sandbox, audit, path-confinement, installer-allowlist, or secret-handling boundaries unless the goal explicitly and unambiguously requires that exact policy change.
- Do not read or expose credentials, modify files outside this worktree, send external messages, commit, push, or restart Ren.
- Add or update focused tests and run the strongest relevant validation available.
- Review the final diff and report changed files, validation evidence, assumptions, and any restart or setup requirement.
"""

    @staticmethod
    def _run_bytes(
        command: list[str],
        *,
        cwd: Path,
        input_bytes: bytes | None = None,
        timeout: int,
    ) -> dict[str, Any]:
        try:
            completed = subprocess.run(
                command,
                cwd=str(cwd),
                input=input_bytes,
                capture_output=True,
                timeout=timeout,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            return {
                "returncode": completed.returncode,
                "stdout": completed.stdout,
                "stderr": completed.stderr,
            }
        except Exception as exc:
            return {"returncode": -1, "stdout": b"", "stderr": str(exc).encode()}

    @classmethod
    def _require_success(cls, result: dict[str, Any], message: str) -> None:
        if int(result.get("returncode", -1)) != 0:
            raise RuntimeError(f"{message}: {cls._decode_process(result)}")

    @staticmethod
    def _decode_process(result: dict[str, Any]) -> str:
        output = bytes(result.get("stdout", b"")) + b"\n" + bytes(result.get("stderr", b""))
        return output.decode("utf-8", errors="replace").strip()[-8000:]

    @staticmethod
    def _write_metadata(run_dir: Path, metadata: dict[str, Any]) -> None:
        target = run_dir / "metadata.json"
        temporary = run_dir / "metadata.tmp"
        temporary.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, target)

    @staticmethod
    def _read_metadata(run_dir: Path) -> dict[str, Any]:
        payload = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Invalid self-edit metadata")
        return payload

    def _target_path(self, target: str, relative: str) -> Path:
        root = self.workspace_root if target == "workspace" else self.project_root
        if target not in {"workspace", "project"}:
            raise ValueError("target must be workspace or project")
        candidate = (root / relative).resolve() if relative else root
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise ValueError("Codex path cannot escape the selected root") from exc
        return candidate

    def _run_short(self, command: list[str]) -> dict[str, Any]:
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                env=self._environment(),
                text=True,
                timeout=15,
                check=False,
            )
            output = (completed.stdout or completed.stderr).strip()[:1000]
            return {"returncode": completed.returncode, "output": output}
        except Exception as exc:
            return {"returncode": -1, "output": str(exc)}
