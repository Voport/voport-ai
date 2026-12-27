"""WorkBuddy & CodeBuddy desktop communication adapters."""
from __future__ import annotations

from adapters.base import AgentAdapter, AgentCapabilities


class WorkBuddyAdapter(AgentAdapter):
    agent_id = "workbuddy"
    default_composer_placeholders = (
        "今天帮你做些什么",
        "输入你的问题",
    )
    capabilities = AgentCapabilities(
        native_modes=("compact",),
        sidebar_switchable=True,
        allow_cli_fallback_when_desktop_stopped=False,
        forbid_cli_fallback_when_desktop_running=True,
        # WorkBuddy has no AX queue feedback; retain app-queued pills for 120s after turn ends.
        queue_idle_grace_sec=120.0,
        has_desktop_queue_feedback=False,
        skill_trigger="/",
        supports_project_new_session=True,
        strict_project_new_session=True,
        has_quota=True,
        quota_protocol="wbipc_local",
    )

    def steer_uses_stop_only(self) -> bool:
        return True

    def steer_submit_shortcut(self) -> str:
        return "enter"


class WorkBuddyAIAdapter(AgentAdapter):
    """International WorkBuddy AI desktop app (com.workbuddy.workbuddy-ai), distinct from China WorkBuddy."""
    agent_id = "workbuddy-ai"
    default_composer_placeholders = (
        "今天帮你做些什么",
        "输入你的问题",
        "how can i help",
        "ask workbuddy",
    )
    capabilities = AgentCapabilities(
        native_modes=("compact",),
        sidebar_switchable=True,
        allow_cli_fallback_when_desktop_stopped=False,
        forbid_cli_fallback_when_desktop_running=True,
        queue_idle_grace_sec=120.0,
        has_desktop_queue_feedback=False,
        skill_trigger="/",
        supports_project_new_session=True,
        strict_project_new_session=True,
        has_quota=True,
        quota_protocol="wbipc_local",
    )

    def steer_uses_stop_only(self) -> bool:
        return True

    def steer_submit_shortcut(self) -> str:
        return "enter"


class CodeBuddyAdapter(AgentAdapter):
    agent_id = "codebuddy"
    default_composer_placeholders = (
        "今天帮你做些什么",
        "输入你的问题",
    )
    capabilities = AgentCapabilities(
        native_modes=("compact",),
        sidebar_switchable=True,
        allow_cli_fallback_when_desktop_stopped=False,
        forbid_cli_fallback_when_desktop_running=True,
        queue_idle_grace_sec=120.0,
        has_desktop_queue_feedback=False,
        skill_trigger="/",
        supports_project_new_session=True,
        strict_project_new_session=True,
        has_quota=False,
        quota_protocol="none",
    )

    def steer_uses_stop_only(self) -> bool:
        return True

    def steer_submit_shortcut(self) -> str:
        return "enter"
