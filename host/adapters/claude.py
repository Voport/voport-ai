"""Claude Code & Claude Desktop communication adapters."""
from __future__ import annotations

from typing import Any

from adapters.base import AgentAdapter, AgentCapabilities

_CLAUDE_COMPACTION_PREFIXES = (
    "this session is being continued from a previous conversation that ran out of context.",
    "this session is being continued from a previous conversation",
)


class _ClaudeAdapterBase(AgentAdapter):
    """Shared transcript filtering rules for Claude Code and Claude Desktop."""

    def is_internal_user_event(
        self,
        obj: dict[str, Any],
        msg: dict[str, Any] | None = None,
    ) -> bool:
        # Claude Desktop audit.jsonl and Claude Code JSONL emit synthetic role=user
        # records for CLI replays, auto-compaction summaries, and meta notices.
        for container in (obj, msg):
            if not isinstance(container, dict):
                continue
            if (
                container.get("isReplay") is True
                or container.get("isCompactSummary") is True
                or container.get("isMeta") is True
                or container.get("isVisibleInTranscriptOnly") is True
            ):
                return True
        return False

    def clean_user_text(self, text: str) -> str | None:
        raw = (text or "").strip()
        if not raw:
            return None
        low = raw.lower()
        if any(low.startswith(prefix) for prefix in _CLAUDE_COMPACTION_PREFIXES):
            return None
        return raw


class ClaudeCodeAdapter(_ClaudeAdapterBase):
    agent_id = "claude"
    capabilities = AgentCapabilities(
        native_modes=("compact",),
        sidebar_switchable=False,
        allow_cli_fallback_when_desktop_stopped=False,
        forbid_cli_fallback_when_desktop_running=False,
        queue_idle_grace_sec=15.0,
        has_desktop_queue_feedback=False,
        skill_trigger="/",
        supports_project_new_session=False,
        has_quota=False,
        quota_protocol="none",
    )


class ClaudeDesktopAdapter(_ClaudeAdapterBase):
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

    def steer_submit_shortcut(self) -> str:
        return "enter"
