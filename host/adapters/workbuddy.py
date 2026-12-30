"""WorkBuddy & CodeBuddy desktop communication adapters."""
from __future__ import annotations

import re
from urllib.parse import quote

from adapters.base import AgentAdapter, AgentCapabilities

_SESSION_ID_SAFE_RE = re.compile(r"^[A-Za-z0-9._-]{6,96}$")


def _clean_workbuddy_sid(raw_session_id: str) -> str:
    sid = (raw_session_id or "").strip()
    if ":" in sid:
        sid = sid.split(":", 1)[1].strip()
    return sid if _SESSION_ID_SAFE_RE.fullmatch(sid) else ""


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

    def session_deeplink_url(self, raw_session_id: str) -> str:
        sid = _clean_workbuddy_sid(raw_session_id)
        return f"workbuddy://chat/{quote(sid, safe='')}" if sid else ""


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

    def session_deeplink_url(self, raw_session_id: str) -> str:
        sid = _clean_workbuddy_sid(raw_session_id)
        return f"workbuddy-ai://chat/{quote(sid, safe='')}" if sid else ""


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
