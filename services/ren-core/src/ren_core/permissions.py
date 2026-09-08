from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import PermissionSettings
from .models import AgentRole, PermissionClass


@dataclass(frozen=True, slots=True)
class PermissionVerdict:
    allowed: bool
    requires_confirmation: bool
    permission_class: PermissionClass
    reason: str


class PermissionEngine:
    READ_PREFIXES = (
        "ren.screen.",
        "ren.memory.",
        "ren.preferences.",
        "ren.jobs.status",
        "ren.jobs.context",
        "ren.workspace.status",
        "ren.workspace.list",
        "ren.workspace.read",
        "ren.workspace.search",
        "ren.files.status",
        "ren.files.list",
        "ren.files.read",
        "ren.clipboard.read",
        "ren.time.",
        "ren.tools.",
        "ren.agents.",
        "ren.capabilities.status",
        "ren.capabilities.assess",
        "ren.sandbox.status",
        "ren.monitor.status",
        "ren.monitor.list",
        "ren.monitor.signals",
        "ren.monitor.alerts",
        "ren.analysis.",
        "ren.gmail.status",
        "ren.gmail.messages",
        "ren.whatsapp.status",
        "ren.whatsapp.messages",
        "ren.telegram.status",
        "ren.codex.status",
        "ren.codex.runs",
        "ren.agy.status",
        "ren.company.status",
        "ren.company.consensus",
        "ren.company.projects.list",
        "ren.graph.query",
        "ren.graph.neighborhood",
        "ren.graph.status",
        "ren.graph.report",
        "ren.graph.visualize",
        "ren.skills.list",
        "ren.skills.inspect",
        "ren.system.search_packages",
    )
    VISUAL_PREFIXES = ("ren.overlay.", "ren.avatar.")
    REVERSIBLE_PREFIXES = (
        "ren.input.",
        "ren.apps.open",
        "ren.media.",
        "ren.volume.",
        "ren.browser.click",
        "ren.browser.type",
        "ren.browser.back",
        "ren.clipboard.write",
        "ren.notification.show",
        "ren.workspace.write",
        "ren.workspace.present",
        "ren.files.write",
        "ren.company.steer",
        "ren.company.project.add",
        "ren.company.project.remove",
        "ren.monitor.create",
        "ren.monitor.remove",
        "ren.monitor.acknowledge",
        "ren.gmail.poll",
        "ren.whatsapp.poll",
        "ren.graph.plant",
        "ren.graph.lessons",
        "ren.graph.extract",
        "ren.skills.create",
        "ren.skills.delete",
    )
    EXTERNAL_PREFIXES = (
        "ren.files.delete",
        "ren.messages.",
        "ren.purchase.",
        "ren.credentials.",
        "ren.power.",
        "ren.shell.",
        "ren.sandbox.run",
        "ren.gmail.send",
        "ren.whatsapp.send",
        "ren.telegram.send",
        "ren.telegram.reply",
        "ren.skill.",
    )
    EXTERNAL_TOOLS = {
        "ren.codex.run",
        "ren.codex.self_edit",
        "ren.codex.rollback",
        "ren.capabilities.ensure",
        "ren.agy.run",
        "ren.company.cycle.run",
        "ren.system.install",
        "ren.skills.run",
    }

    def __init__(self, settings: PermissionSettings) -> None:
        self.settings = settings

    @property
    def full_control(self) -> bool:
        return self.settings.full_control

    def classify(self, tool_name: str) -> PermissionClass:
        if tool_name.startswith(self.VISUAL_PREFIXES):
            return PermissionClass.VISUAL
        if tool_name in self.EXTERNAL_TOOLS or tool_name.startswith(self.EXTERNAL_PREFIXES):
            return PermissionClass.EXTERNAL
        if tool_name.startswith(self.REVERSIBLE_PREFIXES):
            return PermissionClass.REVERSIBLE
        return PermissionClass.READ

    def evaluate(
        self,
        role: AgentRole,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        approved: bool = False,
    ) -> PermissionVerdict:
        permission_class = self.classify(tool_name)
        if self.settings.full_control:
            return PermissionVerdict(
                True,
                False,
                permission_class,
                "Full-autonomy mode",
            )

        process = str(arguments.get("process", "")).lower()
        if process and process in self.settings.sensitive_processes:
            return PermissionVerdict(
                False,
                False,
                permission_class,
                f"Sensitive process is blocked: {process}",
            )

        if role is AgentRole.PRESENCE and permission_class in {
            PermissionClass.REVERSIBLE,
            PermissionClass.EXTERNAL,
        }:
            return PermissionVerdict(
                False,
                False,
                permission_class,
                "Presence cannot execute state-changing tools; delegate to Operator",
            )

        if permission_class is PermissionClass.READ:
            return PermissionVerdict(
                self.settings.allow_read,
                False,
                permission_class,
                "Read access policy",
            )
        if permission_class is PermissionClass.VISUAL:
            return PermissionVerdict(
                self.settings.allow_visual,
                False,
                permission_class,
                "Visual-only action",
            )
        if permission_class is PermissionClass.REVERSIBLE:
            needs = self.settings.confirm_reversible and not approved
            return PermissionVerdict(
                not needs,
                needs,
                permission_class,
                "Reversible action requires confirmation" if needs else "Approved",
            )
        needs = self.settings.confirm_external and not approved
        return PermissionVerdict(
            not needs,
            needs,
            permission_class,
            "External or destructive action requires confirmation" if needs else "Approved",
        )
