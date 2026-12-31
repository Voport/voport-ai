"""Claude Code & Claude Desktop communication adapters."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from adapters.base import AgentAdapter, AgentCapabilities

_CLAUDE_COMPACTION_PREFIXES = (
    "this session is being continued from a previous conversation that ran out of context.",
    "this session is being continued from a previous conversation",
)

_CLAUDE_INTERRUPT_PREFIXES = (
    "[request interrupted by user",
)


def is_claude_interrupt_text(text: str) -> bool:
    low = (text or "").strip().lower()
    return any(low.startswith(p) for p in _CLAUDE_INTERRUPT_PREFIXES)


def _read_tail_json_objs(path: Path, max_bytes: int = 262144, max_lines: int = 60) -> list[dict[str, Any]]:
    try:
        size = path.stat().st_size
        if size <= 0:
            return []
        with path.open("rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                raw = f.read()
                nl = raw.find(b"\n")
                if nl != -1:
                    raw = raw[nl + 1 :]
            else:
                raw = f.read()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for ln in raw.decode("utf-8", errors="replace").splitlines()[-max_lines:]:
        ln = ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
            if isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    return out


def _normalize_claude_questions(raw_questions: Any) -> list[dict[str, Any]]:
    """Normalize Claude's AskUserQuestion `questions` array into VoPort's uniform choice schema."""
    parsed = raw_questions
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed.strip())
        except Exception:
            return []
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        return []
    out: list[dict[str, Any]] = []
    for qi, item in enumerate(parsed):
        if not isinstance(item, dict):
            continue
        q_text = str(item.get("question") or item.get("title") or "").strip()
        raw_opts = item.get("options")
        opts: list[dict[str, Any]] = []
        if isinstance(raw_opts, list):
            for oi, opt in enumerate(raw_opts):
                if isinstance(opt, dict):
                    lbl = str(opt.get("label") or opt.get("text") or opt.get("name") or "").strip()
                else:
                    lbl = str(opt or "").strip()
                if lbl:
                    opts.append({"index": oi, "label": lbl, "selected": False})
        if not q_text and not opts:
            continue
        is_multi = bool(
            item.get("multiSelect")
            or item.get("multi_select")
            or item.get("is_multi_select")
        )
        out.append(
            {
                "index": qi,
                "question": q_text or f"Question {qi + 1}",
                "is_multi_select": is_multi,
                "options": opts,
            }
        )
    return out


def _extract_ask_user_question_block(content: Any) -> tuple[str, list[dict[str, Any]]] | None:
    """Return (tool_use_id, normalized_questions) if content contains an AskUserQuestion tool_use block."""
    if not isinstance(content, list):
        return None
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = str(block.get("type") or "").lower()
        if btype != "tool_use":
            continue
        name = str(block.get("name") or "").strip().lower()
        if name not in ("askuserquestion", "ask_user_question", "ask_question"):
            continue
        inp = block.get("input") or {}
        if not isinstance(inp, dict):
            continue
        questions = _normalize_claude_questions(inp.get("questions") or inp)
        if questions:
            return str(block.get("id") or ""), questions
    return None


def _claude_desktop_app_data_bases(home: Path | None = None) -> list[Path]:
    h = home or Path.home()
    bases: list[Path] = []
    if sys.platform == "darwin":
        bases.append(h / "Library" / "Application Support")
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            bases.append(Path(appdata))
        bases.append(h / "AppData" / "Roaming")
    else:
        bases.append(h / ".config")
    # Deduplicate preserving order
    uniq: list[Path] = []
    seen: set[str] = set()
    for b in bases:
        k = os.path.normcase(str(b))
        if k not in seen:
            seen.add(k)
            uniq.append(b)
    return uniq


class _ClaudeAdapterBase(AgentAdapter):
    """Shared transcript filtering, AskUserQuestion parsing, and meta rules for Claude."""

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
        if is_claude_interrupt_text(raw):
            return None
        return raw

    def is_interrupt_user_text(self, text: str) -> bool:
        return is_claude_interrupt_text(text)

    def is_aborted_result(self, obj: dict[str, Any]) -> bool:
        term_reason = str(obj.get("terminal_reason") or "").lower()
        if term_reason.startswith("aborted") or "interrupt" in term_reason:
            return True
        res_sub = str(obj.get("subtype") or "").lower()
        api_err = obj.get("api_error_status")
        return (
            res_sub == "error_during_execution"
            and api_err in (None, "", 0, False)
            and not obj.get("result")
            and not obj.get("error")
        )

    def parse_pending_ask_question(
        self,
        transcript_path: Path,
        tail_objs: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        """Return structured pending AskUserQuestion prompt if the conversation awaits user choice."""
        objs = tail_objs if tail_objs is not None else _read_tail_json_objs(transcript_path)
        if not objs:
            return None

        answered_ids: set[str] = set()
        for obj in reversed(objs):
            otype = str(obj.get("type") or "").lower()
            if otype == "result":
                # Turn already finished; no pending AskUserQuestion from earlier records.
                return None
            if otype == "command_lifecycle" and str(obj.get("state") or "").lower() == "completed":
                return None
            raw_msg = obj.get("message")
            msg = raw_msg if isinstance(raw_msg, dict) else obj
            role = str(msg.get("role") or obj.get("role") or otype or "").lower()
            content = msg.get("content") if isinstance(msg, dict) else None
            if role in ("user", "human"):
                if isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and str(block.get("type") or "").lower() in ("tool_result", "toolresult"):
                            tid = str(block.get("tool_use_id") or "")
                            if tid:
                                answered_ids.add(tid)
                            else:
                                # Anonymous tool result after assistant closes any open question
                                return None
                elif not self.is_internal_user_event(obj, msg if isinstance(msg, dict) else None):
                    # A new human message superseded the prompt.
                    return None
                continue
            if role == "assistant":
                hit = _extract_ask_user_question_block(content)
                if hit is not None:
                    tool_id, questions = hit
                    if tool_id and tool_id in answered_ids:
                        return None
                    first_q = questions[0]
                    return {
                        "found": True,
                        "source": "transcript",
                        "kind": "choice",
                        "created_at": str(obj.get("timestamp") or obj.get("created_at") or ""),
                        "title": first_q["question"],
                        "is_multi_select": bool(first_q["is_multi_select"]),
                        "options": list(first_q["options"]),
                        "questions": questions,
                        "actions": [{"id": "submit", "label": "Submit"}],
                    }
        return None

    def _iter_candidate_transcripts(
        self,
        session_id: str | None = None,
        home: Path | None = None,
    ) -> list[tuple[str, Path]]:
        return []

    def find_pending_prompt(
        self,
        session_id: str | None = None,
        home: Path | None = None,
        max_age_sec: float = 12 * 3600,
    ) -> dict[str, Any] | None:
        now = time.time()
        raw_sid = (session_id or "").strip()
        if ":" in raw_sid:
            raw_sid = raw_sid.split(":", 1)[1].strip()
        for sid, path in self._iter_candidate_transcripts(session_id=raw_sid or None, home=home):
            try:
                if (now - path.stat().st_mtime) > max_age_sec:
                    continue
            except OSError:
                continue
            res = self.parse_pending_ask_question(path)
            if res:
                res["session_id"] = f"{self.agent_id}:{sid}" if sid else ""
                return res
        return None


class ClaudeCodeAdapter(_ClaudeAdapterBase):
    agent_id = "claude"
    capabilities = AgentCapabilities(
        native_modes=("goal", "compact"),
        sidebar_switchable=False,
        allow_cli_fallback_when_desktop_stopped=False,
        forbid_cli_fallback_when_desktop_running=False,
        queue_idle_grace_sec=15.0,
        has_desktop_queue_feedback=False,
        skill_trigger="/",
        supports_project_new_session=False,
        supports_retry=False,
        has_quota=False,
        quota_protocol="none",
    )

    def _iter_candidate_transcripts(
        self,
        session_id: str | None = None,
        home: Path | None = None,
    ) -> list[tuple[str, Path]]:
        h = home or Path.home()
        proj_root = h / ".claude" / "projects"
        if not proj_root.is_dir():
            return []
        cands: list[tuple[float, str, Path]] = []
        try:
            for p in proj_root.rglob("*.jsonl"):
                if not p.is_file():
                    continue
                if session_id and session_id not in p.stem:
                    continue
                try:
                    cands.append((p.stat().st_mtime, p.stem, p))
                except OSError:
                    continue
        except OSError:
            return []
        cands.sort(key=lambda x: x[0], reverse=True)
        return [(sid, p) for _, sid, p in cands[:20]]


class ClaudeDesktopAdapter(_ClaudeAdapterBase):
    agent_id = "claude-desktop"
    default_composer_placeholders = (
        "how can i help you today",
        "write your prompt to claude",
        "reply to claude",
        "message claude",
        "reply",
    )
    capabilities = AgentCapabilities(
        native_modes=("goal", "compact"),
        sidebar_switchable=True,
        allow_cli_fallback_when_desktop_stopped=False,
        forbid_cli_fallback_when_desktop_running=True,
        queue_idle_grace_sec=20.0,
        has_desktop_queue_feedback=False,
        skill_trigger="/",
        supports_project_new_session=True,
        supports_retry=True,
        has_quota=False,
        quota_protocol="none",
    )

    def steer_submit_shortcut(self) -> str:
        return "enter"

    def _iter_candidate_transcripts(
        self,
        session_id: str | None = None,
        home: Path | None = None,
    ) -> list[tuple[str, Path]]:
        cands: list[tuple[float, str, Path]] = []
        short_sid = session_id[:8] if session_id else ""
        for base in _claude_desktop_app_data_bases(home=home):
            for app_dir in ("Claude", "Claude-3p"):
                root = base / app_dir / "local-agent-mode-sessions"
                if not root.is_dir():
                    continue
                try:
                    for p in root.rglob("audit.jsonl"):
                        if not p.is_file():
                            continue
                        parent_name = p.parent.name
                        if session_id and parent_name not in (session_id, short_sid):
                            continue
                        try:
                            cands.append((p.stat().st_mtime, parent_name, p))
                        except OSError:
                            continue
                except OSError:
                    continue
        cands.sort(key=lambda x: x[0], reverse=True)
        return [(sid, p) for _, sid, p in cands[:20]]
