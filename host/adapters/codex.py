"""Codex Desktop & CLI communication adapter."""
from __future__ import annotations

import html
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from adapters.base import AgentAdapter, AgentCapabilities, resolve_dir_safe


def _format_question_reply_xml(text: str) -> str:
    """Convert Codex `<send_user_message_question_reply>[...]</send_user_message_question_reply>` into clean readable text."""
    if "<send_user_message_question_reply>" not in text:
        return text

    def _repl(match: re.Match[str]) -> str:
        raw_json = (match.group(1) or "").strip()
        try:
            items = json.loads(raw_json)
            if isinstance(items, dict):
                items = [items]
            if isinstance(items, list) and items:
                lines: list[str] = []
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    ans = it.get("answer")
                    if isinstance(ans, list):
                        ans_str = "、".join(str(x).strip() for x in ans if str(x).strip())
                    else:
                        ans_str = str(ans or "").strip()
                    if not ans_str:
                        ans_list = it.get("answers")
                        if isinstance(ans_list, list):
                            ans_str = "、".join(str(x).strip() for x in ans_list if str(x).strip())
                    q = str(it.get("question") or "").strip()
                    if len(items) == 1 and ans_str:
                        lines.append(f"已选择：{ans_str}")
                    elif ans_str:
                        lines.append(f"{q} → {ans_str}" if q else f"已选择：{ans_str}")
                if lines:
                    return "\n".join(lines)
        except Exception:
            pass
        return match.group(0)

    return re.sub(
        r"<send_user_message_question_reply>\s*([\s\S]*?)\s*</send_user_message_question_reply>",
        _repl,
        text,
    )


def _strip_commonmark_hardbreaks(text: str) -> str:
    """Strip CommonMark backslash hard line breaks (trailing `\\` before newline) while keeping fenced code blocks intact."""
    if not text or "\\" not in text:
        return text
    parts = re.split(r"(```[\s\S]*?```)", text)
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(r"[ \t]*\\[ \t]*(\r?\n)", r"\1", parts[i])
        parts[i] = re.sub(r"(?:^|\n)[ \t]*\\[ \t]*$", "", parts[i])
    return "".join(parts)


_CODEX_LEAF_DIRECTIVE_RE = re.compile(
    r"^[ \t]*:{2,3}([a-z][a-z0-9_-]*)\{([^\n}]*)\}[ \t]*$",
    re.MULTILINE,
)
_DIRECTIVE_ATTR_RE = re.compile(
    r"""(?:title|label|summary)\s*=\s*(?:"((?:\\.|[^"\\])*)"|'((?:\\.|[^'\\])*)')""",
    re.IGNORECASE,
)


_CODEX_CLOSING_FENCE_RE = re.compile(r"^[ \t]*:{2,3}[ \t]*$", re.MULTILINE)
_CODEX_QUESTION_BLOCK_RE = re.compile(
    r":::question_for_user(?:\{([^}\n]*)\})?[ \t]*\r?\n([\s\S]*?)(?:\r?\n[ \t]*:::[ \t]*(?:\r?\n|$)|$)",
    re.IGNORECASE,
)


def _extract_codex_questions(text: str) -> list[dict[str, Any]]:
    """Parse Codex `:::question_for_user{recommend=1} ... :::` blocks into structured choice prompts."""
    if not text or ":::question_for_user" not in text:
        return []
    questions: list[dict[str, Any]] = []
    for m in _CODEX_QUESTION_BLOCK_RE.finditer(text):
        attrs = (m.group(1) or "").strip()
        body = (m.group(2) or "").strip()
        if not body:
            continue
        rec_match = re.search(r"\brecommend\s*=\s*(\d+)", attrs, re.IGNORECASE)
        rec_idx = int(rec_match.group(1)) - 1 if rec_match else -1
        is_multi = bool(re.search(r"\bmulti(?:ple|_select)?\s*=\s*(?:true|1|yes)", attrs, re.IGNORECASE))

        q_title = ""
        opts: list[dict[str, Any]] = []
        for raw_ln in body.splitlines():
            ln = raw_ln.strip()
            if not ln:
                continue
            # Heading line -> question title
            hm = re.match(r"^#{1,6}\s+(.+)$", ln)
            if hm and not q_title:
                q_title = hm.group(1).strip()
                continue
            # Numbered or bulleted option line (e.g. `1. **直接接口优先**` or `- 选项`)
            om = re.match(r"^(?:\d+[.)]|[-*+])\s+(.+)$", ln)
            if om:
                opt_raw = om.group(1).strip()
                # Strip bold/italic wrappers around option label
                opt_clean = re.sub(r"^\*\*(.+?)\*\*$", r"\1", opt_raw).strip()
                opt_clean = re.sub(r"^\*(.+?)\*$", r"\1", opt_clean).strip()
                if opt_clean:
                    oi = len(opts)
                    if oi == rec_idx and not re.match(r"^\(\s*Recommended\s*\)", opt_clean, re.IGNORECASE):
                        opt_clean = f"(Recommended) {opt_clean}"
                    opts.append({"index": oi, "label": opt_clean, "selected": False})
                continue
            # Italicized description line under an option -> skip
            if opts and (ln.startswith("*") and ln.endswith("*")):
                continue
            if not q_title and not opts:
                q_title = ln

        if opts:
            questions.append({
                "index": len(questions),
                "question": q_title or "请选择一个选项",
                "is_multi_select": is_multi,
                "options": opts,
            })
    return questions


def _read_codex_tail_objs(path: Path) -> list[dict[str, Any]]:
    try:
        size = path.stat().st_size
    except OSError:
        return []
    if size <= 0:
        return []
    with path.open("rb") as fp:
        raw_lines: list[str] = []
        for win in (128 * 1024, 512 * 1024, 2 * 1024 * 1024):
            seek_pos = max(0, size - win)
            fp.seek(seek_pos)
            chunk = fp.read(size - seek_pos).decode("utf-8", errors="ignore")
            lines = [ln for ln in chunk.splitlines() if ln.strip()]
            if seek_pos > 0:
                lines = lines[1:] if len(lines) > 1 else []
            raw_lines = lines
            if len(raw_lines) >= 6 or seek_pos == 0:
                break
    out: list[dict[str, Any]] = []
    for ln in raw_lines[-60:]:
        try:
            obj = json.loads(ln)
            if isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    return out


def _clean_codex_directives(text: str) -> str:
    """Convert Codex custom Markdown directives like `::browser-complete{title="..."}` into clean readable lines."""
    if not text or "::" not in text:
        return text

    def _repl(match: re.Match[str]) -> str:
        name = (match.group(1) or "").strip().lower()
        attrs = (match.group(2) or "").strip()
        # Ignore CSS pseudo-element selectors that happen to look similar
        if name in ("after", "before", "placeholder", "selection", "marker", "backdrop", "first-line", "first-letter"):
            return match.group(0)
        am = _DIRECTIVE_ATTR_RE.search(attrs)
        if am:
            val = (am.group(1) if am.group(1) is not None else am.group(2) or "")
            val = val.replace('\\"', '"').replace("\\'", "'").strip()
            if val:
                prefix = "✓ " if any(k in name for k in ("complete", "done", "success")) else "· "
                return f"{prefix}{val}"
        return ""

    parts = re.split(r"(```[\s\S]*?```)", text)
    for i in range(0, len(parts), 2):
        if "::" in parts[i]:
            parts[i] = _CODEX_LEAF_DIRECTIVE_RE.sub(_repl, parts[i])
            parts[i] = _CODEX_CLOSING_FENCE_RE.sub("", parts[i])
            parts[i] = re.sub(r"\n{3,}", "\n\n", parts[i])
    return "".join(parts).strip()


_CODEX_HARNESS_TAGS = (
    "codex_internal_context",
    "skill",
    "INSTRUCTIONS",
    "environment_context",
    "external_codex_apps_open_page",
    "in-app-browser-context",
    "heartbeat",
    "response-annotations",
    "goal_objective",
    "goal_context",
    "collaboration_mode",
)
_CODEX_HARNESS_BLOCK_RE = re.compile(
    r"\n*<(" + "|".join(_CODEX_HARNESS_TAGS) + r")(?:\s+[^>\n]*)?>[\s\S]*?</\1>\s*",
    re.IGNORECASE,
)
_CODEX_HARNESS_TAIL_RE = re.compile(
    r"\n*<(?:codex_internal_context(?:\s+[^>\n]*)?>|in-app-browser-context(?:\s+[^>\n]*)?>|heartbeat\b[^>]*>|skill>\s*\n\s*<name>|INSTRUCTIONS>|environment_context>|goal_objective>|collaboration_mode>)[\s\S]*$",
    re.IGNORECASE,
)
_CODEX_HEARTBEAT_BLOCK_RE = re.compile(
    r"\n*<heartbeat\b[^>]*>[\s\S]*?</heartbeat>\s*",
    re.IGNORECASE,
)
_CODEX_MEM_CITATION_BLOCK_RE = re.compile(
    r"\n*<oai-mem-citation\b[^>]*>[\s\S]*?</oai-mem-citation>\s*",
    re.IGNORECASE,
)
_CODEX_MEM_CITATION_TAIL_RE = re.compile(
    r"\n*<oai-mem-citation\b[^>]*>[\s\S]*$",
    re.IGNORECASE,
)


def _strip_codex_mem_citations(text: str) -> str:
    """Strip Codex internal `<oai-mem-citation>` metadata blocks outside fenced code blocks."""
    if not text or "<oai-mem-citation" not in text.lower():
        return text
    parts = re.split(r"(```[\s\S]*?```)", text)
    for i in range(0, len(parts), 2):
        seg = _CODEX_MEM_CITATION_BLOCK_RE.sub("\n", parts[i])
        seg = _CODEX_MEM_CITATION_TAIL_RE.sub("", seg)
        parts[i] = seg
    return "".join(parts).strip()
_CODEX_HEARTBEAT_INSTRUCTIONS_RE = re.compile(
    r"<instructions\b[^>]*>([\s\S]*?)</instructions>",
    re.IGNORECASE,
)
_CODEX_HEARTBEAT_DECISION_RE = re.compile(
    r"<decision\b[^>]*>([\s\S]*?)</decision>",
    re.IGNORECASE,
)
_CODEX_HEARTBEAT_MESSAGE_RE = re.compile(
    r"<message\b[^>]*>([\s\S]*?)</message>",
    re.IGNORECASE,
)


def _extract_heartbeat_assistant_message(raw: str) -> str:
    """When a Codex scheduled automation reply lives solely inside `<heartbeat>`, extract its `<message>`."""
    if not raw or "<heartbeat" not in raw.lower():
        return ""
    blocks = _CODEX_HEARTBEAT_BLOCK_RE.findall(raw)
    messages: list[str] = []
    for blk in blocks:
        dm = _CODEX_HEARTBEAT_DECISION_RE.search(blk)
        decision = (dm.group(1) if dm else "").strip().upper()
        if decision in ("SKIP", "NOOP", "SILENT", "NONE"):
            continue
        mm = _CODEX_HEARTBEAT_MESSAGE_RE.search(blk)
        msg = (mm.group(1) if mm else "").strip()
        if msg:
            messages.append(msg)
    return "\n\n".join(messages).strip()


def extract_scheduled_task_prompt(raw_output: str) -> str:
    """Extract human-readable prompt text from a Codex `automation_run` `<heartbeat>` payload."""
    s = (raw_output or "").strip()
    if not s:
        return ""
    m = _CODEX_HEARTBEAT_INSTRUCTIONS_RE.search(s)
    body = (m.group(1) if m else s).strip()
    if not body:
        return ""
    return f"⏰ 定时任务\n{body}"


_CODEX_SKILL_LINK_RE = re.compile(r"\[(\$[a-zA-Z0-9_:\-]+)\]\([^)\n]*SKILL\.md[^)\n]*\)", re.IGNORECASE)
_CODEX_FILES_MENTIONED_RE = re.compile(
    r"^[ \t]*#[ \t]*Files mentioned by the user:[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*##[ \t]*My request:[ \t]*(?:\r?\n|$)",
    re.IGNORECASE,
)
_CODEX_MENTIONED_ENTRY_RE = re.compile(
    r"^[ \t]*##[ \t]+([^\r\n]+?):?[ \t]*\r?\n([\s\S]*?)(?=^[ \t]*##[ \t]+|^[ \t]*Distinguish instructions|\Z)",
    re.IGNORECASE | re.MULTILINE,
)
_CODEX_IMAGE_TAG_RE = re.compile(
    r"\n*<image\b[^>]*>(?:[\s\S]*?</image>)?[ \t]*\n*|\n*<image\b[^>]*/>[ \t]*\n*",
    re.IGNORECASE,
)
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic", ".bmp", ".svg")


def _strip_codex_files_mentioned_header(text: str) -> str:
    """Strip Codex Desktop's `# Files mentioned by the user: ... ## My request:` prompt wrapper.

    Image attachments are omitted because the Reader already renders the actual images below;
    non-image file attachments are condensed into a compact `📎 <filename>` line.
    """
    m = _CODEX_FILES_MENTIONED_RE.match(text)
    if not m:
        return text
    header_body = m.group(1) or ""
    rest = text[m.end():].lstrip()
    non_image_names: list[str] = []
    for em in _CODEX_MENTIONED_ENTRY_RE.finditer(header_body):
        raw_name = (em.group(1) or "").strip().rstrip(":").strip()
        entry_body = em.group(2) or ""
        is_img = bool(re.search(r"\bImage attachment\s*:\s*true\b", entry_body, re.IGNORECASE))
        if not is_img and raw_name.lower().endswith(_IMAGE_EXTS):
            is_img = True
        if not is_img and raw_name:
            display = Path(raw_name).name or raw_name
            if display not in non_image_names:
                non_image_names.append(display)
    if non_image_names:
        prefix = "📎 " + "、".join(non_image_names)
        return f"{prefix}\n\n{rest}".strip() if rest else prefix
    return rest


def _strip_codex_image_tags(text: str) -> str:
    """Strip raw `<image name=... path="...">...</image>` tags outside fenced code blocks."""
    if not text or "<image" not in text.lower():
        return text
    parts = re.split(r"(```[\s\S]*?```)", text)
    for i in range(0, len(parts), 2):
        if "<image" in parts[i].lower():
            parts[i] = _CODEX_IMAGE_TAG_RE.sub("\n", parts[i])
    return "".join(parts)


_CODEX_USER_GOAL_BLOCK_RE = re.compile(
    r"<codex_internal_context\s+source=[\"']user_goal[\"'][^>]*>([\s\S]*?)</codex_internal_context>",
    re.IGNORECASE,
)
_CODEX_USER_GOAL_OBJ_RE = re.compile(
    r'User set the goal:\s*"([\s\S]*?)"\s*(?:\r?\n|$)',
    re.IGNORECASE,
)
_CODEX_USER_GOAL_STATUS_RE = re.compile(
    r'User set goal status:\s*"([^"]+)"',
    re.IGNORECASE,
)
_CODEX_RESP_ANNOT_TAIL_RE = re.compile(
    r"\n{1,2}#\s*Response annotations:\s*[\s\S]*$",
    re.IGNORECASE,
)


def extract_codex_user_goal_text(text: str) -> str:
    """Convert Codex `<codex_internal_context source=\"user_goal\">` blocks into `/goal <objective>`."""
    if not text or "user_goal" not in text.lower():
        return text

    def _repl(match: re.Match[str]) -> str:
        body = match.group(1) or ""
        m_status = _CODEX_USER_GOAL_STATUS_RE.search(body)
        status = (m_status.group(1) if m_status else "active").strip().lower()
        if status in ("paused", "completed", "cleared", "cancelled", "canceled"):
            return ""
        m_obj = _CODEX_USER_GOAL_OBJ_RE.search(body)
        if not m_obj:
            return ""
        obj = html.unescape(m_obj.group(1) or "").strip()
        if not obj or obj.startswith("[objective omitted"):
            return ""
        return f"\n/goal {obj}\n"

    parts = re.split(r"(```[\s\S]*?```)", text)
    for i in range(0, len(parts), 2):
        if "user_goal" in parts[i].lower():
            parts[i] = _CODEX_USER_GOAL_BLOCK_RE.sub(_repl, parts[i])
    return "".join(parts)


def extract_codex_goal_objective(output: str) -> str:
    """Recover a Codex goal objective from `function_call_output` (`name=goal_objective`)."""
    raw = html.unescape(str(output or "")).strip()
    if not raw or raw.startswith("[objective omitted"):
        return ""
    raw = _CODEX_RESP_ANNOT_TAIL_RE.sub("", raw).strip()
    raw = _strip_codex_harness_injections(raw).strip()
    if not raw:
        return ""
    return f"/goal {raw}"


def _strip_codex_harness_injections(text: str) -> str:
    """Remove Codex harness-injected mode/skill/context/attachment blocks outside fenced code blocks."""
    if not text:
        return text
    parts = re.split(r"(```[\s\S]*?```)", text)
    for i in range(0, len(parts), 2):
        seg = _CODEX_HARNESS_BLOCK_RE.sub("\n", parts[i])
        seg = _CODEX_HARNESS_TAIL_RE.sub("", seg)
        seg = _strip_codex_files_mentioned_header(seg.lstrip())
        seg = _strip_codex_image_tags(seg)
        parts[i] = _CODEX_SKILL_LINK_RE.sub(r"\1", seg)
    out = "".join(parts)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


class CodexAdapter(AgentAdapter):
    agent_id = "codex"
    default_composer_placeholders = (
        "和 codex 一起工作",
        "ask codex",
        "work with codex",
        "ask for follow-up changes",
    )
    capabilities = AgentCapabilities(
        native_modes=("goal", "plan", "compact"),
        sidebar_switchable=True,
        # Only fall back to `codex queue --thread ... --resume` when Codex Desktop is NOT running;
        # while Codex Desktop is running, CLI resume steals the thread lock ("已在另一个应用中打开").
        allow_cli_fallback_when_desktop_stopped=True,
        forbid_cli_fallback_when_desktop_running=True,
        queue_idle_grace_sec=12.0,
        has_desktop_queue_feedback=False,
        skill_trigger="$",
        supports_project_new_session=True,
        strict_project_new_session=True,
        has_quota=True,
        quota_protocol="jsonrpc_app_server",
    )

    def steer_submit_shortcut(self) -> str:
        # Codex Desktop natively steers on plain Return/Enter while a turn is running
        # without cancelling the active task (Tab queues for after the turn).
        return "enter"

    def clean_user_text(self, text: str) -> str | None:
        raw = (text or "").strip()
        if not raw:
            return None
        if raw.startswith("<environment_context>") or raw.startswith("# AGENTS.md"):
            return None
        with_goal = extract_codex_user_goal_text(raw)
        cleaned = _strip_codex_harness_injections(_strip_commonmark_hardbreaks(_format_question_reply_xml(with_goal))).strip()
        return cleaned or None

    def session_deeplink_url(self, raw_session_id: str) -> str:
        sid = (raw_session_id or "").strip()
        if sid and re.fullmatch(r"[0-9a-fA-F-]{8,64}", sid):
            return f"codex://threads/{sid}"
        return ""

    @staticmethod
    def extract_question_for_user(text: str) -> list[dict[str, Any]]:
        return _extract_codex_questions(text)

    @staticmethod
    def extract_bullet_question(text: str) -> list[dict[str, Any]]:
        """Parse Codex native `request_user_input` AgentMessage (`question\\n- opt1\\n- opt2`)."""
        raw = str(text or "").strip()
        if not raw:
            return []
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if len(lines) < 3:
            return []
        q_lines: list[str] = []
        opts: list[dict[str, Any]] = []
        for ln in lines:
            m = re.match(r"^(?:[-*•]|\d+[.)、])\s+(.+)$", ln)
            if m:
                label = m.group(1).strip()
                if label:
                    opts.append({
                        "index": len(opts),
                        "label": label,
                        "recommended": bool(re.search(r"推荐|recommended", label, re.IGNORECASE)),
                    })
            elif not opts:
                q_lines.append(ln)
        if len(opts) < 2 or not q_lines:
            return []
        return [{
            "question": " ".join(q_lines).strip(),
            "options": opts,
            "is_multi_select": False,
        }]

    def parse_pending_question_file(self, rollout_path: Path) -> dict[str, Any] | None:
        objs = _read_codex_tail_objs(rollout_path)
        if not objs:
            return None
        answered_call_ids: set[str] = set()
        for obj in reversed(objs):
            otype = str(obj.get("type") or "")
            pl = obj.get("payload")
            if not isinstance(pl, dict):
                continue
            ptype = str(pl.get("type") or "")
            if otype == "response_item" and ptype in ("function_call_output", "custom_tool_call_output"):
                cid = str(pl.get("call_id") or "").strip()
                if cid:
                    answered_call_ids.add(cid)
                continue
            # If user has already replied or turn was aborted after the question, no longer pending
            if (otype == "event_msg" and ptype in ("user_message", "turn_aborted", "task_started")) or (
                otype == "response_item" and ptype == "message" and str(pl.get("role") or "") == "user"
            ):
                return None
            if otype == "event_msg" and ptype == "item_completed":
                item = pl.get("item")
                if isinstance(item, dict) and str(item.get("type") or "") == "AgentMessage":
                    call_id = str(item.get("id") or "").strip()
                    if call_id.startswith("call_") and call_id not in answered_call_ids:
                        parts = item.get("content") or []
                        txt = "\n".join(
                            str(p.get("text") or "")
                            for p in parts
                            if isinstance(p, dict) and p.get("text")
                        ).strip()
                        qs = self.extract_bullet_question(txt)
                        if qs:
                            q0 = qs[0]
                            return {
                                "found": True,
                                "source": "transcript",
                                "kind": "choice",
                                "created_at": str(obj.get("timestamp") or ""),
                                "title": q0["question"],
                                "is_multi_select": bool(q0["is_multi_select"]),
                                "options": list(q0["options"]),
                                "questions": qs,
                                "actions": [{"id": "submit", "label": "Submit"}],
                            }
            if otype == "event_msg" and ptype == "task_complete":
                qs = self.extract_question_for_user(str(pl.get("last_agent_message") or ""))
                if not qs:
                    return None
                q0 = qs[0]
                return {
                    "found": True,
                    "source": "transcript",
                    "kind": "choice",
                    "created_at": str(obj.get("timestamp") or ""),
                    "title": q0["question"],
                    "is_multi_select": bool(q0["is_multi_select"]),
                    "options": list(q0["options"]),
                    "questions": qs,
                    "actions": [{"id": "submit", "label": "Submit"}],
                }
        return None

    def find_pending_prompt(
        self,
        session_id: str | None = None,
        sessions_root: Path | None = None,
        max_age_sec: float = 12 * 3600,
    ) -> dict[str, Any] | None:
        root = sessions_root
        if root is None:
            codex_home = os.environ.get("CODEX_HOME", "").strip()
            base = resolve_dir_safe(Path(codex_home).expanduser() if codex_home else (Path.home() / ".codex"))
            root = base / "sessions"
        else:
            root = resolve_dir_safe(root)
        if not root.is_dir():
            return None

        sid = (session_id or "").strip()
        if ":" in sid:
            sid = sid.split(":", 1)[1].strip()

        if sid and "/" not in sid and "\\" not in sid and ".." not in sid:
            for p in root.rglob(f"*{sid}*.jsonl"):
                if p.is_file():
                    res = self.parse_pending_question_file(p)
                    if res:
                        res["session_id"] = f"codex:{sid}"
                        return res
            return None

        now = time.time()
        candidates: list[tuple[float, Path]] = []
        try:
            for p in root.rglob("rollout-*.jsonl"):
                try:
                    st = p.stat()
                except OSError:
                    continue
                if (now - st.st_mtime) <= max_age_sec:
                    candidates.append((st.st_mtime, p))
        except OSError:
            return None

        candidates.sort(key=lambda item: item[0], reverse=True)
        for _mtime, p in candidates[:8]:
            res = self.parse_pending_question_file(p)
            if res:
                m_uuid = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", p.stem, re.I)
                if m_uuid:
                    res["session_id"] = f"codex:{m_uuid.group(1)}"
                return res
        return None

    def clean_assistant_text(self, text: str) -> str:
        raw = (text or "").strip()
        if not raw:
            return ""
        cleaned = _CODEX_HEARTBEAT_BLOCK_RE.sub("", raw).strip()
        if not cleaned:
            cleaned = _extract_heartbeat_assistant_message(raw)
        if not cleaned:
            return ""
        cleaned = _strip_codex_mem_citations(cleaned)
        return _clean_codex_directives(_strip_commonmark_hardbreaks(cleaned))
