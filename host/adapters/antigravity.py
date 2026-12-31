"""Antigravity Desktop & CLI communication adapter."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from adapters.base import AgentAdapter, AgentCapabilities, resolve_dir_safe


def _read_tail_json_lines(path: Path, max_bytes: int = 131072, max_lines: int = 40) -> list[dict[str, Any]]:
    try:
        size = path.stat().st_size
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
    lines = raw.decode("utf-8", errors="replace").splitlines()[-max_lines:]
    out: list[dict[str, Any]] = []
    for ln in lines:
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


def _lookup_full_transcript_step(transcript_path: Path, step_index: Any) -> dict[str, Any] | None:
    """Read the untruncated step from sibling transcript_full.jsonl when transcript.jsonl truncated tool_calls."""
    full_path = transcript_path.with_name("transcript_full.jsonl")
    if not full_path.is_file():
        return None
    # Scan from the tail first since pending ask_question is always at the end.
    for chunk_size in (262144, 1048576, 4194304):
        objs = _read_tail_json_lines(full_path, max_bytes=chunk_size, max_lines=60)
        for obj in reversed(objs):
            if step_index is not None and obj.get("step_index") == step_index:
                return obj
            if step_index is None and obj.get("type") == "PLANNER_RESPONSE":
                return obj
        try:
            if full_path.stat().st_size <= chunk_size:
                break
        except OSError:
            break
    return None


def _normalize_questions(raw_questions: Any) -> list[dict[str, Any]]:
    parsed = raw_questions
    if isinstance(parsed, str):
        s = parsed.strip()
        if not s:
            return []
        try:
            parsed = json.loads(s)
        except Exception:
            return []
    if not isinstance(parsed, list):
        return []
    result: list[dict[str, Any]] = []
    for qi, item in enumerate(parsed):
        if not isinstance(item, dict):
            continue
        q_text = str(item.get("question") or item.get("title") or "").strip()
        raw_opts = item.get("options")
        opts: list[dict[str, Any]] = []
        if isinstance(raw_opts, list):
            for oi, opt in enumerate(raw_opts):
                if isinstance(opt, dict):
                    lbl = str(opt.get("label") or opt.get("text") or "").strip()
                else:
                    lbl = str(opt or "").strip()
                if lbl:
                    opts.append({"index": oi, "label": lbl, "selected": False})
        if not q_text and not opts:
            continue
        result.append(
            {
                "index": qi,
                "question": q_text or f"Question {qi + 1}",
                "is_multi_select": bool(item.get("is_multi_select", False)),
                "options": opts,
            }
        )
    return result


class AntigravityAdapter(AgentAdapter):
    agent_id = "antigravity"
    default_composer_placeholders = (
        "ask anything, @ to mention, / for actions",
        "ask anything",
        "message input",
        "输入任何内容",
    )
    capabilities = AgentCapabilities(
        native_modes=(
            "goal",
            "plan",
            "boost",
            "grill-me",
            "teamwork",
            "browser",
            "schedule",
            "compact",
            "learn",
        ),
        sidebar_switchable=True,
        allow_cli_fallback_when_desktop_stopped=False,
        forbid_cli_fallback_when_desktop_running=True,
        queue_idle_grace_sec=4.0,
        has_desktop_queue_feedback=True,
        skill_trigger="/",
        supports_project_new_session=True,
        strict_project_new_session=False,
        supports_retry=True,
        has_quota=True,
        quota_protocol="cli_json",
    )

    def steer_submit_shortcut(self) -> str:
        # Antigravity native "Send now / 立即发送" shortcut: Option+Return (macOS) / Alt+Enter (Windows)
        return "alt+enter"

    def clean_user_text(self, text: str) -> str | None:
        raw = (text or "").strip()
        if not raw:
            return None
        m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, re.DOTALL)
        if m:
            cleaned = m.group(1).strip()
        else:
            if raw.startswith("<CONTEXT_SUMMARY>") or raw.startswith("The following is a <SYSTEM_MESSAGE>"):
                return None
            cleaned = raw
        # Strip any harness-injected metadata/mode/workflow wrapper blocks
        cleaned = re.sub(
            r"\n*<(ADDITIONAL_METADATA|SYSTEM_MESSAGE|CONTEXT_SUMMARY|mode_instructions|workflow_instructions)(?:\s+[^>\n]*)?>[\s\S]*?</\1>\s*",
            "\n",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        return cleaned or None

    @staticmethod
    def extract_ask_question_from_obj(obj: dict[str, Any]) -> dict[str, Any] | None:
        """Inspect a PLANNER_RESPONSE transcript record for an ask_question tool call."""
        if not isinstance(obj, dict):
            return None
        tool_calls = obj.get("tool_calls")
        if not isinstance(tool_calls, list):
            return None
        for tc in tool_calls:
            if not isinstance(tc, dict):
                continue
            name = str(tc.get("name") or "").strip().lower()
            if name != "ask_question":
                continue
            args = tc.get("args") or {}
            raw_q = args.get("questions") if isinstance(args, dict) else None
            questions = _normalize_questions(raw_q)
            truncated_fields = obj.get("truncated_fields") or []
            is_truncated = (not questions) or ("tool_calls" in truncated_fields)
            return {
                "step_index": obj.get("step_index"),
                "created_at": str(obj.get("created_at") or ""),
                "questions": questions,
                "truncated": is_truncated,
            }
        return None

    def parse_pending_ask_question(
        self,
        transcript_path: Path,
        tail_objs: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        """Return structured pending ask_question prompt if the conversation is currently awaiting user choice."""
        objs = tail_objs if tail_objs is not None else _read_tail_json_lines(transcript_path)
        if not objs:
            return None
        # Walk backwards: if a USER_INPUT or GENERIC (tool result) follows the ask_question,
        # the user has already answered or moved on.
        pending_obj: dict[str, Any] | None = None
        pending_info: dict[str, Any] | None = None
        for obj in reversed(objs):
            stype = str(obj.get("type") or "")
            if stype == "PLANNER_RESPONSE":
                info = self.extract_ask_question_from_obj(obj)
                if info is not None:
                    pending_obj = obj
                    pending_info = info
                break
            if stype in ("USER_INPUT", "GENERIC"):
                return None
            # Ignore auxiliary non-blocking records if any appear after PLANNER_RESPONSE
            if stype not in ("", "SYSTEM_MESSAGE"):
                return None

        if pending_obj is None or pending_info is None:
            return None

        questions = pending_info["questions"]
        if pending_info["truncated"]:
            full_obj = _lookup_full_transcript_step(transcript_path, pending_info.get("step_index"))
            if full_obj is not None:
                full_info = self.extract_ask_question_from_obj(full_obj)
                if full_info and full_info["questions"]:
                    questions = full_info["questions"]

        if not questions:
            return None

        first_q = questions[0]
        return {
            "found": True,
            "source": "transcript",
            "kind": "choice",
            "step_index": pending_info.get("step_index"),
            "created_at": pending_info.get("created_at") or "",
            "title": first_q["question"],
            "is_multi_select": bool(first_q["is_multi_select"]),
            "options": list(first_q["options"]),
            "questions": questions,
            "actions": [{"id": "submit", "label": "Submit"}],
        }

    def find_pending_prompt(
        self,
        session_id: str | None = None,
        brain_root: Path | None = None,
        max_age_sec: float = 12 * 3600,
    ) -> dict[str, Any] | None:
        """Locate an active Antigravity ask_question prompt from local transcript files."""
        root = brain_root
        if root is None:
            env_root = os.environ.get("ANTIGRAVITY_BRAIN_DIR", "").strip()
            root = Path(env_root).expanduser() if env_root else (Path.home() / ".gemini" / "antigravity" / "brain")
        root = resolve_dir_safe(root)
        if not root.is_dir():
            return None

        sid = (session_id or "").strip()
        if ":" in sid:
            sid = sid.split(":", 1)[1].strip()
        if sid:
            # Guard against path traversal
            if "/" not in sid and "\\" not in sid and ".." not in sid:
                tp = root / sid / ".system_generated" / "logs" / "transcript.jsonl"
                if tp.is_file():
                    res = self.parse_pending_ask_question(tp)
                    if res:
                        res["session_id"] = sid
                        return res

        now = time.time()
        candidates: list[tuple[float, str, Path]] = []
        try:
            for entry in os.scandir(root):
                if not entry.is_dir():
                    continue
                if sid and entry.name == sid:
                    continue
                tp = Path(entry.path) / ".system_generated" / "logs" / "transcript.jsonl"
                try:
                    st = tp.stat()
                except OSError:
                    continue
                if (now - st.st_mtime) <= max_age_sec:
                    candidates.append((st.st_mtime, entry.name, tp))
        except OSError:
            return None

        candidates.sort(key=lambda item: item[0], reverse=True)
        for _mtime, conv_id, tp in candidates[:8]:
            res = self.parse_pending_ask_question(tp)
            if res:
                res["session_id"] = conv_id
                return res
        return None
