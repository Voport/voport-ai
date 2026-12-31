"""Registry of per-Agent communication adapters."""
from __future__ import annotations

from adapters.antigravity import AntigravityAdapter
from adapters.base import AgentAdapter, AgentCapabilities
from adapters.claude import ClaudeCodeAdapter, ClaudeDesktopAdapter
from adapters.codex import CodexAdapter
from adapters.opencode import OpenCodeAdapter
from adapters.workbuddy import CodeBuddyAdapter, WorkBuddyAIAdapter, WorkBuddyAdapter

_GENERIC_ADAPTER = AgentAdapter()

_REGISTRY: dict[str, AgentAdapter] = {
    "codex": CodexAdapter(),
    "antigravity": AntigravityAdapter(),
    "workbuddy": WorkBuddyAdapter(),
    "workbuddy-ai": WorkBuddyAIAdapter(),
    "codebuddy": CodeBuddyAdapter(),
    "claude": ClaudeCodeAdapter(),
    "claude-desktop": ClaudeDesktopAdapter(),
    "opencode": OpenCodeAdapter(),
}


def get_adapter(agent_id: str) -> AgentAdapter:
    key = (agent_id or "").strip().lower()
    return _REGISTRY.get(key, _GENERIC_ADAPTER)


def list_registered_adapters() -> dict[str, AgentAdapter]:
    return dict(_REGISTRY)


__all__ = [
    "AgentAdapter",
    "AgentCapabilities",
    "AntigravityAdapter",
    "ClaudeCodeAdapter",
    "ClaudeDesktopAdapter",
    "CodeBuddyAdapter",
    "CodexAdapter",
    "OpenCodeAdapter",
    "WorkBuddyAdapter",
    "WorkBuddyAIAdapter",
    "get_adapter",
    "list_registered_adapters",
]
