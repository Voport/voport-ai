"""Claude Desktop communication adapter."""
from __future__ import annotations

from adapters.base import AgentAdapter, AgentCapabilities


class ClaudeDesktopAdapter(AgentAdapter):
    agent_id = "claude-desktop"
    default_composer_placeholders = (
        "how can i help you today",
        "reply to claude",
        "message claude",
    )
    capabilities = AgentCapabilities(
        native_modes=("compact",),
        sidebar_switchable=True,
        allow_cli_fallback_when_desktop_stopped=False,
        forbid_cli_fallback_when_desktop_running=True,
        queue_idle_grace_sec=20.0,
        has_desktop_queue_feedback=False,
        skill_trigger="/",
        supports_project_new_session=True,
        has_quota=False,
        quota_protocol="none",
    )
