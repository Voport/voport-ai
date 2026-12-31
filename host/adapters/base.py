"""Base abstractions for per-Agent communication rules and capability declarations.

External APIs (phone App <-> VoPort host) stay uniform, while each Agent's
specific quirks (native slash modes, sidebar switching, CLI fallback rules,
queue grace windows, quota protocol) live cleanly inside its own adapter.
"""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


def resolve_dir_safe(p: Path, max_hops: int = 4) -> Path:
    """Safely resolve a path and chained symlink/NTFS-junction ancestors (guards against Windows WinError 448)."""
    cur_path = p
    visited: set[str] = set()
    try:
        for _ in range(max(1, max_hops)):
            key = os.path.normcase(str(cur_path))
            if key in visited:
                break
            visited.add(key)
            tail_parts: list[str] = []
            cur = cur_path
            resolved_hop: Path | None = None
            for _ in range(12):
                try:
                    target = os.readlink(str(cur))
                except OSError:
                    target = ""
                if target:
                    if target.startswith("\\\\?\\UNC\\"):
                        target = "//" + target[8:]
                    elif target.startswith("\\\\?\\"):
                        target = target[4:]
                    tp = Path(target)
                    if not tp.is_absolute():
                        tp = cur.parent / tp
                    resolved_hop = tp.joinpath(*reversed(tail_parts)) if tail_parts else tp
                    break
                parent = cur.parent
                if parent == cur:
                    break
                tail_parts.append(cur.name)
                cur = parent
            if resolved_hop is None or os.path.normcase(str(resolved_hop)) == key:
                break
            cur_path = resolved_hop
    except Exception:
        pass
    return cur_path

_GENERIC_COMPOSER_PLACEHOLDERS: tuple[str, ...] = (
    "ask anything",
    "message input",
    "type a message",
    "send a message",
    "write a message",
    "enter a message",
    "@ to mention",
    "/ for actions",
    "输入消息",
    "输入内容",
    "请输入",
    "@ 添加上下文",
    "/调用技能与指令",
)


@dataclass(frozen=True)
class AgentCapabilities:
    native_modes: tuple[str, ...] = ("compact",)
    sidebar_switchable: bool = False
    allow_cli_fallback_when_desktop_stopped: bool = False
    forbid_cli_fallback_when_desktop_running: bool = True
    queue_idle_grace_sec: float = 15.0
    has_desktop_queue_feedback: bool = False
    skill_trigger: str = "/"
    supports_project_new_session: bool = True
    strict_project_new_session: bool = False
    supports_retry: bool = False
    has_quota: bool = False
    quota_protocol: str = "none"

    def to_dict(self) -> dict[str, Any]:
        raw = asdict(self)
        raw["native_modes"] = list(self.native_modes)
        return raw


class AgentAdapter:
    """Per-Agent communication policy & metadata."""

    agent_id: str = "generic"
    capabilities: AgentCapabilities = AgentCapabilities()
    default_composer_placeholders: tuple[str, ...] = ()

    def capabilities_dict(self) -> dict[str, Any]:
        return self.capabilities.to_dict()

    def sanitize_desktop_ghost_prompt(self, raw: str) -> str:
        """Filter out static default composer placeholders and return only a real ghost prompt."""
        s = re.sub(r"\s+", " ", (raw or "").replace("\ufeff", "").replace("\u00a0", " ")).strip()
        if len(s) < 2 or len(s) > 200:
            return ""
        low = s.lower()
        for ph in _GENERIC_COMPOSER_PLACEHOLDERS + self.default_composer_placeholders:
            p = ph.strip().lower()
            if p and (low == p or p in low):
                return ""
        return s

    def can_use_sidebar_switch(self) -> bool:
        return bool(self.capabilities.sidebar_switchable)

    def requires_strict_project_new_session(self) -> bool:
        """Whether creating a project-scoped new session must strictly locate that project
        in the sidebar and abort rather than falling back to global Cmd+N (e.g. single-window
        multi-project desktop apps like Codex Desktop / WorkBuddy)."""
        return bool(self.capabilities.strict_project_new_session)

    def should_fallback_to_cli(self, *, desktop_running: bool, auto_send: bool) -> bool:
        if not auto_send:
            return False
        if desktop_running and self.capabilities.forbid_cli_fallback_when_desktop_running:
            return False
        return bool(self.capabilities.allow_cli_fallback_when_desktop_stopped)

    def queue_idle_grace_sec(self) -> float:
        return float(self.capabilities.queue_idle_grace_sec)

    def steer_uses_stop_only(self) -> bool:
        """Whether interrupting the current turn alone submits an already-injected queued message.

        WorkBuddy/CodeBuddy keep app-queued text in the composer and auto-submit on stop,
        so re-injecting would duplicate the message. Antigravity cancels the turn with
        'User cancelled agent execution.' without auto-submitting, so it must steer via
        native steer button or interrupt_first re-injection.
        """
        return False

    def steer_submit_shortcut(self) -> str:
        """Submit shortcut used when steering a queued message while the agent is busy
        without cancelling the active turn.
        - Confirmed desktop agents override with ``'enter'`` (Codex, WorkBuddy,
          WorkBuddy AI, CodeBuddy, Claude Desktop) or ``'alt+enter'`` (Antigravity).
        - Generic/terminal agents default to ``''`` (interrupt-first before injecting).
        """
        return ""

    def session_deeplink_url(self, raw_session_id: str) -> str:
        """Return a native desktop deep-link URL to jump straight to a session, if supported."""
        return ""

    def clean_user_text(self, text: str) -> str | None:
        """Normalize an Agent-specific serialized user message for display.

        Returns the cleaned string, or ``None`` if the message is an internal
        system/harness wrapper that should be hidden from the user.
        """
        cleaned = (text or "").strip()
        return cleaned or None

    def is_internal_user_event(
        self,
        obj: dict[str, Any],
        msg: dict[str, Any] | None = None,
    ) -> bool:
        """Return True when a role=user transcript record is an Agent-generated
        synthetic/meta/compaction event that must be hidden from user history."""
        return False

    def is_interrupt_user_text(self, text: str) -> bool:
        """Whether a user-role transcript line is an agent-emitted user-interrupt marker."""
        return False

    def is_aborted_result(self, obj: dict[str, Any]) -> bool:
        """Whether a terminal `result` record represents a user-aborted turn rather than a failure."""
        return False

    def clean_assistant_text(self, text: str) -> str:
        """Normalize an Agent-specific serialized assistant message for display."""
        return (text or "").strip()
