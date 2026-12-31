"""Standalone local session activity collector for VoPort (All 18 Agents).

Reads local session logs and read-only SQLite databases directly from all 18
CC-Switch-aligned coding agents without requiring any external bridge or daemon:
  1. codex           (~/.codex/sessions/**/*.jsonl)
  2. antigravity     (~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl)
  3. claude          (~/.claude/projects/**/*.jsonl)
  4. claude-desktop  (Claude Desktop local-agent-mode-sessions / claude_code_sessions)
  5. gemini          (~/.gemini/tmp/*/chats/session-*.json & ~/.gemini/sessions/**/*.json*)
  6. grokbuild       (~/.grok/sessions & ~/.grokbuild/sessions)
  7. opencode        (~/.local/share/opencode/opencode.db & storage/session/**/*.json)
  8. openclaw        (~/.openclaw/agents/*/sessions & ~/.openclaw/sessions)
  9. hermes          (~/.hermes/state.db read-only + ~/.hermes/sessions)
 10. pi              (~/.pi/agent/sessions/**/*.jsonl)
 11. mcode           (~/.mcode/projects & ~/.mcode/sessions)
 12. kimi            (~/.kimi/sessions/**/*.jsonl)
 13. dsh             (~/.dsh/projects & ~/.dsh/sessions)
 14. omp             (~/.omp/agent/sessions & ~/.omp/sessions)
 15. copilot         (~/.copilot/session-state & ~/.copilot/sessions)
 16. workbuddy       (~/.workbuddy + Application Support/AppData WorkBuddy)
 17. codebuddy       (~/.codebuddy + Application Support/AppData CodeBuddy)
 18. zcode           (~/.zcode/projects, ~/.zcode/sessions, ~/.zcode/cli/sessions)

Designed to be fast (head/tail seek-only reads, indexed RO SQLite queries)
and cross-platform (macOS / Windows / Linux).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

HEAD_READ_BYTES = 64 * 1024
TAIL_READ_BYTES = 96 * 1024
MAX_FILES_PER_AGENT = 20
MAX_ANTIGRAVITY_ACTIVE_SESSIONS = 60
MAX_AGE_SECONDS = 14 * 24 * 3600
RUNNING_STALE_SEC = 180.0
RUNNING_STALE_AG_SEC = 120.0

AGENT_SPECS: dict[str, dict[str, str]] = {
    "codex": {"name": "Codex", "origin": "Codex", "parser": "codex"},
    "antigravity": {"name": "Antigravity", "origin": "Antigravity", "parser": "antigravity"},
    "claude": {"name": "Claude Code", "origin": "Claude Code", "parser": "claude"},
    "claude-desktop": {"name": "Claude Desktop", "origin": "Claude Desktop", "parser": "generic_jsonl"},
    "gemini": {"name": "Gemini CLI", "origin": "Gemini CLI", "parser": "gemini"},
    "grokbuild": {"name": "Grok Build", "origin": "Grok Build", "parser": "generic_jsonl"},
    "opencode": {"name": "OpenCode", "origin": "OpenCode", "parser": "opencode"},
    "openclaw": {"name": "OpenClaw", "origin": "OpenClaw", "parser": "generic_jsonl"},
    "hermes": {"name": "Hermes", "origin": "Hermes", "parser": "hermes"},
    "pi": {"name": "Pi", "origin": "Pi", "parser": "pi"},
    "mcode": {"name": "MiniMax Code", "origin": "MiniMax Code", "parser": "generic_jsonl"},
    "kimi": {"name": "Kimi Code", "origin": "Kimi Code", "parser": "generic_jsonl"},
    "dsh": {"name": "DeepSeek Harness", "origin": "DeepSeek Harness", "parser": "generic_jsonl"},
    "omp": {"name": "Oh My Pi", "origin": "Oh My Pi", "parser": "pi"},
    "copilot": {"name": "GitHub Copilot CLI", "origin": "Copilot CLI", "parser": "generic_jsonl"},
    "workbuddy": {"name": "WorkBuddy", "origin": "WorkBuddy", "parser": "generic_jsonl"},
    "workbuddy-ai": {"name": "WorkBuddy AI", "origin": "WorkBuddy AI", "parser": "generic_jsonl"},
    "codebuddy": {"name": "CodeBuddy", "origin": "CodeBuddy", "parser": "generic_jsonl"},
    "muse": {"name": "Muse", "origin": "Muse", "parser": "generic_jsonl"},
    "zcode": {"name": "ZCode", "origin": "ZCode", "parser": "generic_jsonl"},
}

SUPPORTED_SESSION_AGENTS: tuple[str, ...] = tuple(AGENT_SPECS.keys())
DESKTOP_AGENT_IDS: frozenset[str] = frozenset({
    "codex",
    "antigravity",
    "claude-desktop",
    "workbuddy",
    "workbuddy-ai",
    "codebuddy",
    "grokbuild",
    "muse",
    "dsh",
})
TARGETABLE_SESSION_AGENTS: frozenset[str] = frozenset({
    "codex",
    "antigravity",
    "claude-desktop",
    "dsh",
    "workbuddy",
    "workbuddy-ai",
    "codebuddy",
})

_USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
_WS_RE = re.compile(r"\s+")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_FMT_RE = re.compile(r"[`*_#>]+")
_WORKSPACE_RE = re.compile(r"Active Workspaces:\s*\n\s*-\s*([^\n]+)")
_PATH_HINT_RE = re.compile(r"(?:/Users/[^/\s]+|C:\\Users\\[^\\\s]+)[/\\][^\s\"'<>|*]+")
_BAD_PROJ_NAMES = {
    "users", "library", "application", "support", "src", "host", "android",
    "app", "main", "assets", "www", "bin", "opt", "local", "adb", "extensions",
    "config", "logs", "brain", "scratch", "downloads", "desktop", "documents",
}


_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_TABLE_SEP_RE = re.compile(r"^\s*\|?[\s:\-]+\|[\s:\-|]*$")
_DIGEST_FMT_RE = re.compile(r"\*\*|__|~~|[`#>*]+")


def _safe_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool) or val is None:
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _clean_line(text: str | None, max_len: int = 110) -> str:
    if not text:
        return ""
    s = _MD_LINK_RE.sub(r"\1", str(text))
    s = _MD_FMT_RE.sub(" ", s)
    cleaned = _WS_RE.sub(" ", s).strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


def _extract_reply_digest(raw: str | None, lead_len: int = 160, tail_len: int = 240) -> tuple[str, str, bool]:
    """Extract (lead_preview, tail_summary, is_long_excerpt) from an agent's markdown reply."""
    if not raw or not isinstance(raw, str):
        return "", "", False
    cleaned = _CODE_FENCE_RE.sub(" [代码片段] ", raw)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)

    paragraphs: list[str] = []
    cur_lines: list[str] = []
    for ln in cleaned.splitlines():
        st = ln.strip()
        if not st or st in ("---", "***", "___") or _TABLE_SEP_RE.match(st):
            if cur_lines:
                paragraphs.append(" ".join(cur_lines))
                cur_lines = []
            continue
        st = re.sub(r"^#{1,6}\s+", "", st)
        st = re.sub(r"^>\s*", "", st)
        st = re.sub(r"^[-*•]\s+", "• ", st)
        st = _DIGEST_FMT_RE.sub("", st)
        st = _WS_RE.sub(" ", st).strip()
        if st:
            cur_lines.append(st)
    if cur_lines:
        paragraphs.append(" ".join(cur_lines))

    if not paragraphs:
        single = _clean_line(raw, lead_len)
        return single, single, False

    full_text = "\n".join(paragraphs)
    lead = _clean_line(" ".join(paragraphs), lead_len)

    if len(full_text) <= tail_len:
        return lead, full_text, False

    picked: list[str] = []
    total = 0
    for para in reversed(paragraphs):
        add_len = len(para) + (1 if picked else 0)
        if not picked:
            if len(para) > tail_len:
                picked.append("…" + para[-(tail_len - 1):].lstrip())
                total = tail_len
            else:
                picked.append(para)
                total += len(para)
        elif total + add_len <= tail_len:
            picked.append(para)
            total += add_len
        else:
            break

    picked.reverse()
    tail_summary = "\n".join(picked)
    return lead, tail_summary, True


from ghost_prompt import derive_ghost_prompt as _derive_ghost_prompt


def _parse_iso_epoch(val: Any) -> float | None:
    if isinstance(val, (int, float)):
        num = float(val)
        return num / 1000.0 if num > 1e12 else num
    if not isinstance(val, str) or not val.strip():
        return None
    s = val.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def _read_head_tail_lines(path: Path) -> tuple[list[str], list[str]]:
    """Read only the first HEAD_READ_BYTES and last TAIL_READ_BYTES of a JSONL file."""
    size = path.stat().st_size
    if size <= 0:
        return [], []
    with path.open("rb") as fp:
        if size <= HEAD_READ_BYTES + TAIL_READ_BYTES:
            raw = fp.read().decode("utf-8", errors="ignore")
            lines = [ln for ln in raw.splitlines() if ln.strip()]
            return lines[:20], lines[-120:]

        head_bytes = fp.read(HEAD_READ_BYTES)
        if b"\n" not in head_bytes and size > HEAD_READ_BYTES:
            # Ensure a large first metadata line (e.g. Codex session_meta) is never truncated
            head_bytes += fp.readline(192 * 1024)
        head_raw = head_bytes.decode("utf-8", errors="ignore")
        head_lines = [ln for ln in head_raw.splitlines() if ln.strip()]
        if len(head_lines) > 1 and not head_raw.endswith("\n"):
            head_lines = head_lines[:-1]

        # Adaptive tail read: 96 KB is instant for normal JSONL files, but when an Agent
        # writes a huge base64 screenshot / image / tool-output line (>96 KB) at the tail,
        # step up the window until we capture enough complete lines to preserve live state.
        tail_lines: list[str] = []
        for win in (TAIL_READ_BYTES, 512 * 1024, 2 * 1024 * 1024, 6 * 1024 * 1024):
            seek_pos = max(0, size - win)
            fp.seek(seek_pos)
            tail_raw = fp.read(size - seek_pos).decode("utf-8", errors="ignore")
            raw_lines = [ln for ln in tail_raw.splitlines() if ln.strip()]
            if seek_pos > 0:
                # First line may be truncated in the middle when seeking into the file
                raw_lines = raw_lines[1:] if len(raw_lines) > 1 else []
            tail_lines = raw_lines
            if len(tail_lines) >= 1 or seek_pos == 0:
                break
        return head_lines[:20], tail_lines[-120:]


def _parse_json_lines(lines: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ln in lines:
        try:
            obj = json.loads(ln)
            if isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    return out


def _classify_tool_activity(tool_name: str) -> str:
    low = (tool_name or "").lower()
    if any(k in low for k in ("ask_question", "askuser", "question", "confirm")):
        return "waiting_answer"
    if any(k in low for k in ("exec", "bash", "shell", "command", "terminal", "run_command")):
        return "executing"
    if any(k in low for k in ("edit", "write", "patch", "replace", "apply_patch", "multi_replace")):
        return "editing"
    if any(k in low for k in ("search", "grep", "find", "glob", "web", "browser")):
        return "searching"
    if any(k in low for k in ("read", "view", "list", "outline", "snippet", "graph")):
        return "reading"
    if any(k in low for k in ("test", "pytest", "unittest")):
        return "testing"
    return "thinking"


UNGROUPED_PROJECT = "未归类对话"
_GENERIC_PROJECT_NAMES = {
    "tmp",
    "temp",
    "outputs",
    "output",
    "users",
    "home",
    "root",
    "desktop",
    "documents",
    "downloads",
    "default",
    "untitled",
    "unknown",
    "workspace",
    "empty",
}


def _normalize_project_name(
    project: str,
    agent_id: str,
    agent_name: str,
    cwd: str = "",
) -> str:
    """Apply a single consistent project-naming rule across all 18 agents."""
    p = str(project or "").strip()
    if not p or p == UNGROUPED_PROJECT:
        return UNGROUPED_PROJECT
    pl = p.lower()
    home_name = Path.home().name.strip().lower()
    agent_names_l = {agent_id.lower(), agent_name.lower(), "codex", "antigravity", "hermes", "claude", "gemini"}
    if pl in agent_names_l or pl in _GENERIC_PROJECT_NAMES or (home_name and pl == home_name):
        return UNGROUPED_PROJECT
    if re.fullmatch(
        r"(?:continuation-\d{6,}|\d{4}-\d{2}-\d{2}(?:-\d{2}-\d{2}-\d{2})?|.*-\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})",
        pl,
    ):
        return UNGROUPED_PROJECT
    if cwd:
        try:
            ncwd = str(cwd).replace("\\", "/").rstrip("/")
            nhome = str(Path.home()).replace("\\", "/").rstrip("/")
            if ncwd in ("", "/", nhome, "/tmp", "/var/tmp"):
                return UNGROUPED_PROJECT
        except Exception:
            pass
    return p


def _norm_match_path(raw: str | None) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if s.startswith("\\\\?\\UNC\\"):
        s = "//" + s[8:]
    elif s.startswith("\\\\?\\"):
        s = s[4:]
    s = s.replace("\\", "/").rstrip("/")
    if len(s) >= 2 and s[1] == ":" and s[0].isalpha():
        s = s.lower()
    return s


from adapters.base import resolve_dir_safe as _resolve_dir_safe


def _project_from_cwd(cwd: str | None, fallback: str = "") -> str:
    if not cwd:
        return fallback
    norm = _norm_match_path(cwd)
    if not norm:
        return fallback
    # Preserve original case for display basename while stripping \\?\ and backslashes
    clean = str(cwd).strip()
    if clean.startswith("\\\\?\\"):
        clean = clean[4:]
    p = Path(clean.replace("\\", "/"))
    name = p.name.strip()
    return name or fallback


def _extract_blocks_text(content: Any, max_len: int = 120) -> tuple[str, str, str]:
    """Return (plain_text, last_tool_name, last_tool_summary) from multi-format message content."""
    if isinstance(content, str):
        return (content[:max_len] if max_len > 300 else _clean_line(content, max_len)), "", ""
    if isinstance(content, dict):
        txt = str(content.get("text") or content.get("content") or content.get("message") or "")
        return (txt[:max_len] if max_len > 300 else _clean_line(txt, max_len)), "", ""
    if not isinstance(content, list):
        return "", "", ""
    texts: list[str] = []
    last_tool = ""
    last_summary = ""
    for block in content:
        if isinstance(block, str) and block.strip():
            texts.append(block.strip())
            continue
        if not isinstance(block, dict):
            continue
        btype = str(block.get("type") or "").lower()
        if btype in ("text", "input_text", "output_text", "") and isinstance(
            block.get("text") or block.get("input_text") or block.get("output_text"), str
        ):
            t = (block.get("text") or block.get("input_text") or block.get("output_text") or "").strip()
            if t:
                texts.append(t)
        elif btype in ("tool_use", "toolcall", "tool_call", "function_call"):
            last_tool = str(block.get("name") or block.get("toolName") or "tool")
            inp = block.get("input") or block.get("arguments") or {}
            if isinstance(inp, str):
                arg = inp
            elif isinstance(inp, dict):
                arg = (
                    inp.get("command")
                    or inp.get("file_path")
                    or inp.get("path")
                    or inp.get("pattern")
                    or inp.get("query")
                    or ""
                )
            else:
                arg = ""
            last_summary = _clean_line(f"{last_tool}: {arg}" if arg else f"调用 {last_tool}", 80)
    joined = "\n\n".join(texts)
    if max_len > 300:
        return joined[:max_len], last_tool, last_summary
    return _clean_line(joined, max_len), last_tool, last_summary


def _make_record(
    *,
    session_id: str,
    agent_id: str,
    origin: str | None = None,
    project: str = "",
    prompt: str = "",
    title_override: str = "",
    latest_step: str = "",
    reply_preview: str = "",
    reply_raw: str = "",
    lifecycle: str = "idle",
    activity: str = "idle",
    model: str = "",
    token_usage: dict[str, int] | None = None,
    started_at: float = 0.0,
    updated_at: float = 0.0,
    now_epoch: float = 0.0,
    cwd: str = "",
    is_desktop: bool | None = None,
    can_target: bool | None = None,
) -> dict[str, Any]:
    spec = AGENT_SPECS.get(agent_id, {"name": agent_id, "origin": agent_id})
    agent_name = spec["name"]
    eff_origin = origin or spec["origin"]
    proj = _normalize_project_name(project, agent_id, agent_name, cwd)
    if title_override:
        title = _clean_line(title_override, 96)
    else:
        title_core = _clean_line(prompt, 72) or f"{agent_name} 会话"
        title = (
            f"{proj} · {title_core}"
            if proj and proj != UNGROUPED_PROJECT and proj.lower() != agent_name.lower()
            else title_core
        )
    eff_start = started_at or updated_at or now_epoch
    eff_upd = updated_at or now_epoch
    end_ref = now_epoch if lifecycle in ("running", "waiting_approval", "waiting_answer") else eff_upd
    elapsed_sec = int(max(0.0, end_ref - eff_start))
    raw_sid = session_id.split(":", 1)[1] if ":" in session_id else session_id
    eff_desktop = (agent_id in DESKTOP_AGENT_IDS) if is_desktop is None else bool(is_desktop)
    eff_targetable = (agent_id in TARGETABLE_SESSION_AGENTS and bool(raw_sid)) if can_target is None else bool(can_target)
    lead_reply, tail_reply, reply_is_tail = _extract_reply_digest(reply_raw or reply_preview)
    ghost_prompt = _derive_ghost_prompt(lifecycle, tail_reply or lead_reply, latest_step)
    return {
        "id": f"{agent_id}:{session_id}" if ":" not in session_id else session_id,
        "raw_session_id": raw_sid,
        "agent": agent_id,
        "agent_name": agent_name,
        "origin": eff_origin,
        "is_desktop": eff_desktop,
        "can_target": eff_targetable,
        "cwd": cwd,
        "project": proj,
        "title": title,
        "user_prompt": _clean_line(prompt, 220),
        "latest_step": latest_step or lead_reply or ("运行中" if lifecycle == "running" else "已完成"),
        "reply_preview": lead_reply,
        "reply_tail": tail_reply,
        "reply_is_tail": reply_is_tail,
        "ghost_prompt": ghost_prompt,
        "lifecycle": lifecycle,
        "activity": activity,
        "model": model,
        "token_usage": token_usage,
        "started_at_epoch": int(eff_start),
        "updated_at_epoch": int(eff_upd),
        "elapsed_sec": elapsed_sec,
    }


def _scan_recent_files(
    roots: list[Path],
    patterns: tuple[str, ...],
    now_epoch: float,
    *,
    exclude_parts: tuple[str, ...] = ("subagents", "node_modules", ".git", "cache"),
    limit: int = MAX_FILES_PER_AGENT,
) -> list[Path]:
    found: list[tuple[float, Path]] = []
    seen: set[Path] = set()
    for root in roots:
        safe_root = _resolve_dir_safe(root)
        if not safe_root.is_dir():
            continue
        for pat in patterns:
            try:
                for p in safe_root.rglob(pat):
                    if p in seen or not p.is_file():
                        continue
                    if any(ex in p.parts for ex in exclude_parts):
                        continue
                    try:
                        mt = p.stat().st_mtime
                    except OSError:
                        continue
                    if (now_epoch - mt) <= MAX_AGE_SECONDS:
                        seen.add(p)
                        found.append((mt, p))
            except OSError:
                continue
    found.sort(key=lambda x: x[0], reverse=True)
    return [p for _, p in found[:limit]]


# ==================== 1. CODEX ====================
_CODEX_INTERNAL_PROMPT_PREFIXES = (
    "<environment_context>",
    "<codex internal context",
    "<in-app-browser-context",
    "<heartbeat",
    "<turn_aborted>",
    "side conversation boundary.",
    "# agents.md",
    "the following is the codex agent history",
)


def _is_codex_internal_prompt(txt: str) -> bool:
    low = (txt or "").strip().lower()
    if not low:
        return True
    return any(low.startswith(p) for p in _CODEX_INTERNAL_PROMPT_PREFIXES)


def _load_codex_thread_names(codex_root: Path) -> dict[str, str]:
    """Read real Codex Desktop sidebar titles from ~/.codex/session_index.jsonl."""
    idx_path = _resolve_dir_safe(codex_root.parent) / "session_index.jsonl"
    if not idx_path.is_file():
        return {}
    names: dict[str, str] = {}
    try:
        raw = idx_path.read_text(encoding="utf-8", errors="ignore")
        for line in raw.splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            tid = str(obj.get("id") or "").strip()
            tname = _clean_line(obj.get("thread_name"), 96)
            if tid and tname:
                names[tid] = tname
    except OSError:
        return {}
    return names


def _find_codex_state_db(codex_home: Path) -> Path | None:
    """Locate the active Codex Desktop SQLite state DB (state_5.sqlite, state_6.sqlite, etc.)."""
    base = _resolve_dir_safe(codex_home)
    if not base.is_dir():
        return None
    candidates: list[tuple[int, float, Path]] = []
    try:
        for p in base.glob("state*.sqlite"):
            if not p.is_file():
                continue
            m = re.match(r"^state_(\d+)\.sqlite$", p.name)
            ver = int(m.group(1)) if m else 0
            try:
                mt = p.stat().st_mtime
            except OSError:
                mt = 0.0
            candidates.append((ver, mt, p))
    except OSError:
        return None
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][2]


def _load_codex_project_meta(codex_root: Path) -> dict[str, Any]:
    """Load Codex Desktop authoritative project names, root paths, and thread assignments."""
    codex_home = _resolve_dir_safe(codex_root.parent)
    projects_by_id: dict[str, str] = {}
    root_map: dict[str, str] = {}
    thread_to_proj: dict[str, str] = {}
    projectless_ids: set[str] = set()

    gs_db = codex_home / ".codex-global-state.sqlite"
    if gs_db.is_file():
        conn = None
        try:
            conn = sqlite3.connect(f"file:{gs_db}?mode=ro", uri=True, timeout=1.0)
            cur = conn.cursor()
            row = cur.execute(
                "SELECT value FROM settings WHERE scope='global' AND key='local-projects'"
            ).fetchone()
            if row and row[0]:
                lp = json.loads(row[0])
                if isinstance(lp, dict):
                    for pid, info in lp.items():
                        if not isinstance(info, dict):
                            continue
                        pname = str(info.get("name") or "").strip()
                        if not pname:
                            continue
                        projects_by_id[str(pid)] = pname
                        for rp in info.get("rootPaths") or []:
                            nrp = str(rp or "").rstrip("/")
                            if nrp:
                                root_map[nrp] = pname
            row2 = cur.execute(
                "SELECT value FROM settings WHERE scope='global' AND key='thread-project-assignments'"
            ).fetchone()
            if row2 and row2[0]:
                assign = json.loads(row2[0])
                if isinstance(assign, dict):
                    for tid, info in assign.items():
                        if not isinstance(info, dict):
                            continue
                        pid = str(info.get("projectId") or "")
                        if pid in projects_by_id:
                            thread_to_proj[str(tid)] = projects_by_id[pid]
            row3 = cur.execute(
                "SELECT value FROM settings WHERE scope='global' AND key='projectless-thread-ids'"
            ).fetchone()
            if row3 and row3[0]:
                pl = json.loads(row3[0])
                if isinstance(pl, list):
                    for tid in pl:
                        ts = str(tid or "").strip()
                        if ts:
                            projectless_ids.add(ts)
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    s5_db = _find_codex_state_db(codex_home)
    if s5_db and s5_db.is_file():
        conn = None
        try:
            conn = sqlite3.connect(f"file:{s5_db}?mode=ro", uri=True, timeout=1.0)
            cur = conn.cursor()
            for pid, pname in cur.execute("SELECT id, name FROM projects"):
                pname_s = str(pname or "").strip()
                if pid and pname_s and str(pid) not in projects_by_id:
                    projects_by_id[str(pid)] = pname_s
            for pid, rpath in cur.execute("SELECT project_id, path FROM project_roots"):
                nrp = _norm_match_path(rpath)
                pname_s = projects_by_id.get(str(pid), "")
                if nrp and pname_s and nrp not in root_map:
                    root_map[nrp] = pname_s
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    root_to_proj = sorted(root_map.items(), key=lambda kv: len(kv[0]), reverse=True)
    return {
        "projects_by_id": projects_by_id,
        "root_to_proj": root_to_proj,
        "thread_to_proj": thread_to_proj,
        "projectless_ids": projectless_ids,
    }


def _match_codex_known_project(
    thread_id: str,
    cwd: str,
    project_meta: dict[str, Any] | None = None,
    project_id: str = "",
) -> str | None:
    if not project_meta:
        return None
    if project_id:
        by_pid = (project_meta.get("projects_by_id") or {}).get(project_id)
        if by_pid:
            return by_pid
    if thread_id:
        by_tid = (project_meta.get("thread_to_proj") or {}).get(thread_id)
        if by_tid:
            return by_tid
    if cwd:
        ncwd = _norm_match_path(cwd)
        for root_path, pname in project_meta.get("root_to_proj") or []:
            nrp = _norm_match_path(root_path)
            if nrp and (ncwd == nrp or ncwd.startswith(nrp + "/")):
                return pname
        # Cross-Mac migration fallback: if a session was migrated from /Users/olduser/ProjectX
        # to /Users/newuser/ProjectX, match by unique project folder basename.
        cwd_base = ncwd.rsplit("/", 1)[-1].lower() if ncwd else ""
        if cwd_base and cwd_base not in ("users", "home", "desktop", "documents", "downloads"):
            for root_path, pname in project_meta.get("root_to_proj") or []:
                nrp = _norm_match_path(root_path)
                rbase = nrp.rsplit("/", 1)[-1].lower() if nrp else ""
                if rbase and rbase == cwd_base:
                    return pname
    if thread_id and thread_id in (project_meta.get("projectless_ids") or set()):
        return "未归类对话"
    return None


def _resolve_codex_project(
    thread_id: str,
    cwd: str,
    project_meta: dict[str, Any] | None = None,
    project_id: str = "",
) -> str:
    matched = _match_codex_known_project(thread_id, cwd, project_meta, project_id)
    if matched:
        return matched
    if project_meta and thread_id and thread_id in (project_meta.get("projectless_ids") or set()):
        return "未归类对话"
    return _project_from_cwd(cwd, "Codex").strip() or "Codex"


def _collect_codex_state_sessions(
    codex_root: Path,
    now_epoch: float,
    seen_ids: set[str],
    existing_by_proj: dict[str, int],
    thread_names: dict[str, str],
    project_meta: dict[str, Any],
    per_project_cap: int = 50,
) -> list[dict[str, Any]]:
    """Supplement Codex Desktop sessions from state_*.sqlite so every project & migrated session is represented."""
    s5_db = _find_codex_state_db(codex_root.parent)
    if not s5_db or not s5_db.is_file():
        return []
    out: list[dict[str, Any]] = []
    counts = dict(existing_by_proj)
    conn = None
    try:
        conn = sqlite3.connect(f"file:{s5_db}?mode=ro", uri=True, timeout=1.0)
        cur = conn.cursor()
        rows = cur.execute(
            """
            SELECT id, cwd, rollout_path, updated_at, created_at, name, title,
                   first_user_message, preview, source, originator, model, project_id
            FROM threads
            WHERE (archived IS NULL OR archived = 0)
              AND (agent_role IS NULL OR agent_role = '')
              AND (source IS NULL OR source NOT LIKE '{%subagent%')
            ORDER BY updated_at DESC
            LIMIT 300
            """
        ).fetchall()
    except Exception:
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    has_known_projects = bool(
        (project_meta.get("projects_by_id") or {}) or (project_meta.get("root_to_proj") or [])
    )

    def _build_rows(strict_known_projects: bool) -> list[dict[str, Any]]:
        built: list[dict[str, Any]] = []
        local_counts = dict(existing_by_proj)
        for row in rows:
            tid, cwd, _rpath, upd_at, crt_at, name, title, first_msg, preview, src_raw, orig_raw, model, pid = row
            tid_s = str(tid or "").strip()
            if not tid_s or tid_s in seen_ids:
                continue
            orig_l = str(orig_raw or "").strip().lower()
            src_l = str(src_raw or "").strip().lower()
            is_pure_cli = (
                (orig_l in ("codex_cli_rs", "codex-cli", "cli") or src_l in ("cli", "exec"))
                and "desktop" not in orig_l
                and src_l != "vscode"
            )
            if is_pure_cli:
                continue
            cwd_s = str(cwd or "").strip()
            if strict_known_projects:
                proj = _match_codex_known_project(tid_s, cwd_s, project_meta, str(pid or ""))
                if not proj:
                    continue
            else:
                proj = _resolve_codex_project(tid_s, cwd_s, project_meta, str(pid or ""))
            if local_counts.get(proj, 0) >= per_project_cap:
                continue

            raw_title = (
                thread_names.get(tid_s)
                or _clean_line(name, 96)
                or _clean_line(title, 96)
            )
            first_clean = _clean_line(first_msg, 180)
            if first_clean and _is_codex_internal_prompt(first_clean):
                first_clean = ""
            if raw_title and _is_codex_internal_prompt(raw_title):
                raw_title = ""
            if not raw_title and not first_clean:
                continue

            title_override = ""
            if raw_title:
                title_override = f"{proj} · {raw_title}" if proj and proj.lower() != "codex" else raw_title

            upd_epoch = float(upd_at or 0)
            crt_epoch = float(crt_at or upd_epoch or now_epoch)
            if upd_epoch <= 0:
                upd_epoch = crt_epoch
            prev_clean = _clean_line(preview, 140)
            if prev_clean and _is_codex_internal_prompt(prev_clean):
                prev_clean = ""

            rec = _make_record(
                session_id=tid_s,
                agent_id="codex",
                origin="Codex",
                project=proj,
                title_override=title_override,
                prompt=first_clean or raw_title,
                latest_step="",
                reply_preview=prev_clean if prev_clean != (first_clean or raw_title) else "",
                reply_raw="",
                lifecycle="idle",
                activity="idle",
                model=str(model or ""),
                token_usage=None,
                started_at=crt_epoch,
                updated_at=upd_epoch,
                now_epoch=now_epoch,
                cwd=cwd_s,
                is_desktop=True,
                can_target=True,
            )
            built.append(rec)
            seen_ids.add(tid_s)
            local_counts[proj] = local_counts.get(proj, 0) + 1
        return built

    out = _build_rows(strict_known_projects=has_known_projects)
    # Cross-Mac migration safety net: if strict project matching returned ZERO total Codex sessions
    # (e.g. every migrated thread has an old-Mac cwd that doesn't match the new Mac's roots),
    # fall back to resolving projects directly from each thread's cwd so the user never sees an empty list.
    if has_known_projects and not out and not existing_by_proj:
        out = _build_rows(strict_known_projects=False)
    return out


def _parse_codex_file(
    path: Path,
    now_epoch: float,
    thread_names: dict[str, str] | None = None,
    project_meta: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    if (now_epoch - mtime) > MAX_AGE_SECONDS:
        return None

    head_lines, tail_lines = _read_head_tail_lines(path)
    head_objs = _parse_json_lines(head_lines)
    tail_objs = _parse_json_lines(tail_lines)
    if not head_objs and not tail_objs:
        return None

    session_id = path.stem
    cwd = ""
    origin = "Codex"
    is_desktop = True
    started_at = mtime
    first_prompt = ""
    latest_prompt = ""
    latest_step = ""
    reply_preview = ""
    reply_raw = ""
    model = ""
    token_usage: dict[str, int] | None = None
    lifecycle = "idle"
    activity = "thinking"

    for obj in head_objs:
        ts = _parse_iso_epoch(obj.get("timestamp"))
        if ts and started_at == mtime:
            started_at = ts
        otype = obj.get("type")
        payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        if otype == "session_meta":
            raw_source = payload.get("source")
            # Skip Codex subagents / guardian / forked internal agent runs
            if isinstance(raw_source, dict) and (
                "subagent" in raw_source or "parent_thread_id" in raw_source
            ):
                return None
            if isinstance(raw_source, str) and "subagent" in raw_source.lower():
                return None
            if payload.get("parent_thread_id") or payload.get("subagent"):
                return None

            session_id = str(payload.get("session_id") or payload.get("id") or session_id)
            cwd = str(payload.get("cwd") or cwd)
            orig_str = str(payload.get("originator") or "").lower()
            src_str = str(raw_source or "").lower()
            if "desktop" in orig_str or "app" in orig_str or "vscode" in orig_str or "vscode" in src_str:
                origin = "Codex App"
                is_desktop = True
            elif orig_str or src_str:
                origin = "Codex CLI"
                is_desktop = False
            if payload.get("model"):
                model = str(payload.get("model"))
        elif otype == "event_msg" and payload.get("type") == "user_message" and not first_prompt:
            cleaned_fp = _get_agent_adapter("codex").clean_user_text(str(payload.get("message") or payload.get("text") or "")) or ""
            first_prompt = _clean_line(cleaned_fp)
        elif otype == "response_item" and payload.get("role") == "user" and not first_prompt:
            txt, _, _ = _extract_blocks_text(payload.get("content"), max_len=8000)
            cleaned_fp = _get_agent_adapter("codex").clean_user_text(txt) or ""
            if cleaned_fp and not _is_codex_internal_prompt(cleaned_fp):
                first_prompt = _clean_line(cleaned_fp, 240)

    # Filter out internal Codex memory/guardian summary rollouts that contain no user prompt
    if first_prompt.startswith("The following is the Codex agent history"):
        return None

    turn_started_at: float | None = None
    first_tail_ts: float | None = None
    last_event_epoch = mtime
    for obj in tail_objs:
        ts = _parse_iso_epoch(obj.get("timestamp"))
        if ts:
            if first_tail_ts is None:
                first_tail_ts = ts
            last_event_epoch = ts
        otype = obj.get("type")
        payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        ptype = payload.get("type") if isinstance(payload, dict) else None

        if otype == "turn_context":
            if payload.get("cwd") and not cwd:
                cwd = str(payload.get("cwd"))
            if payload.get("model"):
                model = str(payload.get("model"))
        elif otype == "event_msg":
            if ptype in ("task_started", "turn_started"):
                lifecycle = "running"
                activity = "thinking"
                turn_started_at = ts or last_event_epoch
                latest_step = "正在分析任务…"
            elif ptype == "user_message":
                raw_u = str(payload.get("message") or payload.get("text") or "")
                cleaned_u = _get_agent_adapter("codex").clean_user_text(raw_u) or ""
                msg = _clean_line(cleaned_u)
                if msg and not _is_codex_internal_prompt(msg):
                    latest_prompt = msg
                    lifecycle = "running"
                    activity = "thinking"
                    turn_started_at = ts or last_event_epoch
            elif ptype == "agent_reasoning":
                lifecycle = "running"
                activity = "thinking"
                txt = _clean_line(payload.get("text"), 80)
                if txt:
                    latest_step = txt
            elif ptype in ("exec_command_begin", "shell_command_begin"):
                lifecycle = "running"
                activity = "executing"
                cmd = payload.get("command") or payload.get("parsed_cmd") or ""
                if isinstance(cmd, list):
                    cmd = " ".join(str(x) for x in cmd)
                latest_step = _clean_line(f"执行: {cmd}" if cmd else "正在执行终端命令", 80)
            elif ptype in ("patch_apply_begin", "file_change_begin"):
                lifecycle = "running"
                activity = "editing"
                latest_step = "正在修改代码文件…"
            elif ptype == "mcp_tool_call_begin":
                lifecycle = "running"
                tname = str(payload.get("tool") or payload.get("name") or "MCP")
                activity = _classify_tool_activity(tname)
                latest_step = _clean_line(f"调用工具: {tname}", 80)
            elif ptype == "token_count":
                info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
                usage = info.get("total_token_usage") or info.get("last_token_usage")
                if isinstance(usage, dict):
                    inp = _safe_int(usage.get("input_tokens"))
                    cached = _safe_int(usage.get("cached_input_tokens"))
                    outp = _safe_int(usage.get("output_tokens"))
                    # Codex total_token_usage sums cached context on every tool turn (inflating to billions);
                    # use net uncached input + output when cached dominates, so displayed tok reflects real work.
                    if cached >= 10_000_000 and inp >= cached:
                        tot = (inp - cached) + outp
                    else:
                        tot = _safe_int(usage.get("total_tokens"), inp + outp)
                    token_usage = {"input": inp, "cached": cached, "output": outp, "total": tot}
            elif ptype == "item_completed":
                item = payload.get("item")
                if isinstance(item, dict) and str(item.get("type") or "") == "AgentMessage":
                    item_id = str(item.get("id") or "").strip()
                    if item_id.startswith("call_"):
                        parts = item.get("content") or []
                        raw_txt = "\n".join(
                            str(p.get("text") or "")
                            for p in parts
                            if isinstance(p, dict) and p.get("text")
                        ).strip()
                        codex_adapter = _get_agent_adapter("codex")
                        pending_qs = (
                            codex_adapter.extract_bullet_question(raw_txt)
                            if hasattr(codex_adapter, "extract_bullet_question")
                            else []
                        )
                        if pending_qs:
                            lifecycle = "waiting_answer"
                            activity = "waiting_answer"
                            q0_title = str(pending_qs[0].get("question") or "").strip()
                            latest_step = f"待你选择：{q0_title}" if q0_title else "待你选择"
                            msg = _clean_line(raw_txt, 120)
                            if msg:
                                reply_preview = msg
                                reply_raw = raw_txt
            elif ptype == "task_complete":
                raw_last = str(payload.get("last_agent_message") or "")
                codex_adapter = _get_agent_adapter("codex")
                pending_qs = (
                    codex_adapter.extract_question_for_user(raw_last)
                    if hasattr(codex_adapter, "extract_question_for_user")
                    else []
                )
                if pending_qs:
                    lifecycle = "waiting_answer"
                    activity = "waiting_answer"
                    raw_msg = codex_adapter.clean_assistant_text(raw_last)
                    q0_title = str(pending_qs[0].get("question") or "").strip()
                    latest_step = f"待你选择：{q0_title}" if q0_title else "待你选择"
                    msg = _clean_line(raw_msg, 120)
                    if msg:
                        reply_preview = msg
                        reply_raw = raw_msg
                else:
                    lifecycle = "succeeded"
                    activity = "idle"
                    raw_msg = codex_adapter.clean_assistant_text(raw_last)
                    msg = _clean_line(raw_msg, 120)
                    if msg:
                        reply_preview = msg
                        reply_raw = raw_msg
                        latest_step = msg
            elif ptype == "turn_aborted":
                lifecycle = "interrupted"
                activity = "idle"
                latest_step = "任务已中断"
        elif otype == "response_item":
            if ptype in ("function_call", "custom_tool_call"):
                tname = str(payload.get("name") or "tool")
                lifecycle = "running"
                activity = _classify_tool_activity(tname)
                latest_step = _clean_line(f"调用 {tname}", 80)
            elif ptype in ("function_call_output", "custom_tool_call_output"):
                lifecycle = "running"
                if activity == "idle":
                    activity = "thinking"
            elif ptype == "reasoning":
                lifecycle = "running"
                activity = "thinking"
            elif ptype == "message" and payload.get("role") == "assistant":
                raw_txt, _, _ = _extract_blocks_text(payload.get("content"), max_len=4000)
                raw_txt = _get_agent_adapter("codex").clean_assistant_text(raw_txt)
                txt = _clean_line(raw_txt, 120)
                if txt:
                    reply_preview = txt
                    reply_raw = raw_txt
                    if payload.get("status") == "completed":
                        latest_step = txt
            elif ptype == "message" and payload.get("role") == "user":
                raw_u, _, _ = _extract_blocks_text(payload.get("content"), max_len=8000)
                cleaned_u = _get_agent_adapter("codex").clean_user_text(raw_u) or ""
                txt = _clean_line(cleaned_u, 240)
                if txt and not _is_codex_internal_prompt(txt):
                    latest_prompt = txt

    if lifecycle == "running" and (now_epoch - mtime) > RUNNING_STALE_SEC:
        lifecycle = "idle"
        activity = "idle"

    proj = _resolve_codex_project(session_id, cwd, project_meta)
    idx_title = (thread_names or {}).get(session_id, "")
    title_override = ""
    if idx_title:
        title_override = f"{proj} · {idx_title}" if proj and proj.lower() != "codex" else idx_title

    eff_started_at = turn_started_at
    if eff_started_at is None:
        if lifecycle == "running":
            eff_started_at = first_tail_ts or last_event_epoch or started_at
        else:
            eff_started_at = started_at

    return _make_record(
        session_id=session_id,
        agent_id="codex",
        origin=origin,
        project=proj,
        title_override=title_override,
        prompt=latest_prompt or first_prompt,
        latest_step=latest_step,
        reply_preview=reply_preview,
        reply_raw=reply_raw,
        lifecycle=lifecycle,
        activity=activity,
        model=model,
        token_usage=token_usage,
        started_at=eff_started_at,
        updated_at=max(mtime, last_event_epoch),
        now_epoch=now_epoch,
        cwd=cwd,
        is_desktop=is_desktop,
        can_target=bool(session_id and not session_id.startswith("rollout-")),
    )


# ==================== 2. ANTIGRAVITY ====================
_PBTXT_TITLE_RE = re.compile(r'title:\s*"((?:\\.|[^"\\])*)"')
_PBTXT_ARCHIVED_RE = re.compile(r'\barchived:\s*true\b', re.IGNORECASE)
_PBTXT_SIDE_Q_RE = re.compile(r'side_question_cascade_ids:\s*"([^"]+)"')


def _uri_to_local_path(uri: str) -> str:
    s = (uri or "").strip()
    if not s:
        return ""
    if s.startswith("file://"):
        parsed = urlparse(s)
        path_part = unquote(parsed.path or "")
        # Windows file:///C:/... -> C:/...
        if re.match(r"^/[A-Za-z]:/", path_part):
            path_part = path_part[1:]
        return path_part
    return unquote(s)


def _load_ag_db_metadata(ag_brain_root: Path) -> dict[str, dict[str, Any]]:
    """Read Antigravity Desktop's official conversation/project metadata from conversation_summaries.db.

    This avoids guessing projects from arbitrary file paths mentioned in transcripts,
    correctly distinguishes Desktop vs CLI sessions, and filters archived or child/side-question
    conversations so the project/session tree matches Antigravity Desktop.
    """
    ag_base = ag_brain_root.parent
    db_path = ag_base / "conversation_summaries.db"
    meta_by_id: dict[str, dict[str, Any]] = {}

    child_ids: set[str] = set()
    # Also scan annotation side_question_cascade_ids as a belt-and-suspenders child filter
    ann_dir = ag_base / "annotations"
    if ann_dir.is_dir():
        try:
            for ann in ann_dir.glob("*.pbtxt"):
                try:
                    txt = ann.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for cid in _PBTXT_SIDE_Q_RE.findall(txt):
                    if cid:
                        child_ids.add(cid)
        except OSError:
            pass

    if not db_path.is_file():
        return meta_by_id

    con: sqlite3.Connection | None = None
    try:
        for uri in (f"file:{db_path}?mode=ro", f"file:{db_path}?mode=ro&immutable=1"):
            try:
                con = sqlite3.connect(uri, uri=True, timeout=0.5)
                con.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
                break
            except sqlite3.Error:
                if con is not None:
                    try:
                        con.close()
                    except Exception:
                        pass
                    con = None
        if con is None:
            return meta_by_id

        try:
            for (child_cid,) in con.execute("SELECT conversation_id FROM conversation_parents").fetchall():
                if child_cid:
                    child_ids.add(str(child_cid))
        except sqlite3.Error:
            pass

        fts_map: dict[str, tuple[str, bool]] = {}
        try:
            for cid, fts_proj, archived in con.execute(
                "SELECT conversation_id, project, archived FROM conversations_fts WHERE chunk_index = -1"
            ).fetchall():
                if cid:
                    is_arch = str(archived or "").strip().lower() in ("1", "true")
                    fts_map[str(cid)] = (str(fts_proj or "").strip(), is_arch)
        except sqlite3.Error:
            pass

        try:
            rows = con.execute(
                """
                SELECT conversation_id, title, project_id, source, app_data_dir,
                       parent_conversation_id, workspace_uris, status,
                       not_fully_idle, step_count
                FROM conversation_summaries
                """
            ).fetchall()
        except sqlite3.Error:
            rows = [
                (*r, 0, 0)
                for r in con.execute(
                    """
                    SELECT conversation_id, title, project_id, source, app_data_dir,
                           parent_conversation_id, workspace_uris, status
                    FROM conversation_summaries
                    """
                ).fetchall()
            ]

        for (
            cid,
            title,
            project_id,
            source,
            app_data_dir,
            parent_cid,
            ws_uris,
            status,
            not_fully_idle,
            step_count,
        ) in rows:
            if not cid:
                continue
            cid_s = str(cid)
            proj_id_s = str(project_id or "").strip()
            src_s = str(source or "").strip()
            app_s = str(app_data_dir or "").strip().lower()
            parent_s = str(parent_cid or "").strip()

            fts_proj, is_archived = fts_map.get(cid_s, ("", False))

            cwd = ""
            if isinstance(ws_uris, str) and ws_uris.strip():
                try:
                    parsed_uris = json.loads(ws_uris)
                    if isinstance(parsed_uris, list) and parsed_uris:
                        cwd = _uri_to_local_path(str(parsed_uris[0]))
                except Exception:
                    pass

            is_cli = (
                app_s == "antigravity-cli"
                or "CLI" in src_s.upper()
                or proj_id_s == "default-cli-project"
            )
            is_child = bool(parent_s) or (cid_s in child_ids)

            if fts_proj:
                project_name = fts_proj
            elif proj_id_s == "outside-of-project":
                project_name = "Antigravity"
            elif cwd:
                project_name = _project_from_cwd(cwd, "Antigravity")
            else:
                project_name = "Antigravity"

            meta_by_id[cid_s] = {
                "title": _clean_line(str(title or ""), 56),
                "project": project_name,
                "project_id": proj_id_s,
                "cwd": cwd,
                "is_desktop": not is_cli,
                "is_child": is_child,
                "is_archived": is_archived,
                "status": str(status or ""),
                "not_fully_idle": bool(not_fully_idle),
                "step_count": int(step_count or 0),
            }
    except sqlite3.Error:
        pass
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
    for child_cid in child_ids:
        if child_cid not in meta_by_id:
            meta_by_id[child_cid] = {"is_child": True}
    return meta_by_id


def _read_ag_annotation_info(conv_id: str, transcript: Path) -> tuple[str, bool]:
    """Read Antigravity Desktop's sidebar title and archived flag from annotations/<conv_id>.pbtxt."""
    try:
        # transcript is <ag_root>/<conv_id>/.system_generated/logs/transcript.jsonl
        ag_base = transcript.parents[3].parent  # ~/.gemini/antigravity
        ann = ag_base / "annotations" / f"{conv_id}.pbtxt"
        if not ann.is_file():
            return "", False
        raw = ann.read_text(encoding="utf-8", errors="ignore")
        is_archived = bool(_PBTXT_ARCHIVED_RE.search(raw))
        m = _PBTXT_TITLE_RE.search(raw)
        if not m:
            return "", is_archived
        val = m.group(1)
        # Decode protobuf text escapes (e.g. \", \\, or octal UTF-8 sequences like \345\256\211)
        if "\\" in val:
            raw_bytes = val.encode("utf-8").decode("unicode_escape").encode("latin1", errors="ignore")
            try:
                val = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                val = val.replace('\\"', '"').replace("\\\\", "\\")
        return _clean_line(val, 56), is_archived
    except Exception:
        return "", False


def _read_ag_annotation_title(conv_id: str, transcript: Path) -> str:
    title, _ = _read_ag_annotation_info(conv_id, transcript)
    return title


def _extract_ag_user_prompt(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    m = _USER_REQ_RE.search(raw)
    if m:
        return _clean_line(m.group(1), 220)
    cleaned = re.sub(r"<[A-Z_]+>.*?</[A-Z_]+>", " ", raw, flags=re.DOTALL)
    return _clean_line(cleaned or raw, 220)


def _guess_ag_project(objs: list[dict[str, Any]]) -> str:
    for obj in objs:
        content = obj.get("content")
        if not isinstance(content, str):
            continue
        m = _WORKSPACE_RE.search(content)
        if m:
            return _project_from_cwd(m.group(1).strip(), "Antigravity")
    counts: dict[str, int] = {}
    for obj in objs:
        content = obj.get("content")
        if not isinstance(content, str):
            continue
        for p_str in _PATH_HINT_RE.findall(content):
            norm = p_str.replace("\\", "/")
            if any(skip in norm for skip in ("/.gemini/", "/.codex/", "/.claude/", "/.local/", "/Library/")):
                continue
            parts = [p for p in norm.split("/") if p]
            for idx, seg in enumerate(parts):
                if seg.startswith(".") or "." in seg or seg.lower() in _BAD_PROJ_NAMES:
                    continue
                if idx >= 2 and seg not in ("My-AI", "AI-Codex", "Projects", "Workspace", "Repos", "Code"):
                    counts[seg] = counts.get(seg, 0) + 1
                    break
    if counts:
        return max(counts.items(), key=lambda kv: kv[1])[0]
    return "Antigravity"


_AG_ERROR_CODE_RE = re.compile(
    r"(FAILED_PRECONDITION|RESOURCE_EXHAUSTED|UNAVAILABLE|DEADLINE_EXCEEDED|"
    r"INTERNAL|PERMISSION_DENIED|UNAUTHENTICATED|INVALID_ARGUMENT|ABORTED)"
    r"[^\x00-\x1f]{0,180}"
)
_AG_ERROR_JSON_MSG_RE = re.compile(r'"message"\s*:\s*"([^"\r\n]{4,180})"')


def _read_ag_conversation_tail_error(
    conv_id: str,
    ag_base: Path | None = None,
) -> tuple[bool, str]:
    """Inspect ~/.gemini/antigravity/conversations/<conv_id>.db for a trailing ERROR step.

    Antigravity writes API/transport/location/quota errors as ``step_type = 17`` into
    ``conversations/<conv_id>.db`` and flips ``conversation_summaries.status`` back to
    ``CASCADE_RUN_STATUS_IDLE`` without appending anything to ``transcript.jsonl``.
    """
    base = ag_base or (Path.home() / ".gemini" / "antigravity")
    db_path = base / "conversations" / f"{conv_id}.db"
    if not db_path.is_file():
        return False, ""

    con = None
    try:
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True, timeout=0.3)
        except sqlite3.Error:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.3)
        row = con.execute(
            "SELECT step_type, step_payload, error_details FROM steps ORDER BY idx DESC LIMIT 1"
        ).fetchone()
    except sqlite3.Error:
        return False, ""
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass

    if not row:
        return False, ""
    step_type, step_payload, error_details = row
    if step_type != 17 and not error_details:
        return False, ""

    raw_bytes = b""
    if isinstance(error_details, (bytes, bytearray)) and error_details:
        raw_bytes = bytes(error_details)
    elif isinstance(step_payload, (bytes, bytearray)) and step_payload:
        raw_bytes = bytes(step_payload)
    elif isinstance(error_details, str) and error_details.strip():
        raw_bytes = error_details.encode("utf-8", errors="ignore")

    text = raw_bytes.decode("utf-8", errors="ignore")
    m = _AG_ERROR_CODE_RE.search(text)
    if m:
        msg = m.group(0).rstrip("()[]{}\"' \t")
        return True, _clean_line(msg, 140)
    m2 = _AG_ERROR_JSON_MSG_RE.search(text)
    if m2:
        return True, _clean_line(m2.group(1), 140)
    return True, "任务执行出错"


def _parse_antigravity_transcript(
    conv_id: str,
    transcript: Path,
    now_epoch: float,
    db_meta: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    meta = (db_meta or {}).get(conv_id)
    if meta is not None:
        if meta.get("is_child") or meta.get("is_archived"):
            return None

    try:
        mtime = transcript.stat().st_mtime
    except OSError:
        return None
    # Unarchived, non-child sessions tracked in Antigravity's conversation_summaries.db
    # bypass the 14-day cutoff so active desktop projects stay visible regardless of age.
    if meta is None and (now_epoch - mtime) > MAX_AGE_SECONDS:
        return None

    ann_title, ann_archived = _read_ag_annotation_info(conv_id, transcript)
    if ann_archived:
        return None

    head_lines, tail_lines = _read_head_tail_lines(transcript)
    head_objs = _parse_json_lines(head_lines)
    tail_objs = _parse_json_lines(tail_lines)
    if not head_objs and not tail_objs:
        return None

    first_prompt = ""
    latest_prompt = ""
    started_at = mtime
    turn_started_at: float | None = None
    last_event_epoch = mtime
    model = ""
    reply_preview = ""
    reply_raw = ""
    latest_step = ""
    lifecycle = "idle"
    activity = "thinking"
    total_in = 0
    total_cached = 0
    total_out = 0
    has_tokens = False
    last_step_index = -1

    has_user_input = False
    for obj in head_objs:
        ts = _parse_iso_epoch(obj.get("created_at"))
        if ts and started_at == mtime:
            started_at = ts
        if obj.get("type") == "USER_INPUT":
            has_user_input = True
            if not first_prompt:
                p = _extract_ag_user_prompt(obj.get("content"))
                if p:
                    first_prompt = p

    # Filter out Antigravity subagent / system-spawned transcripts:
    # Real user conversations begin with USER_INPUT; subagents begin with SYSTEM_MESSAGE (source=SYSTEM)
    if head_objs:
        first_obj = head_objs[0]
        first_type = str(first_obj.get("type") or "")
        first_src = str(first_obj.get("source") or "").upper()
        if (first_type == "SYSTEM_MESSAGE" or first_src == "SYSTEM") and not has_user_input:
            return None

    for obj in tail_objs:
        ts = _parse_iso_epoch(obj.get("created_at"))
        if ts:
            last_event_epoch = ts
        s_idx = obj.get("step_index")
        if isinstance(s_idx, int) and s_idx > last_step_index:
            last_step_index = s_idx
        stype = str(obj.get("type") or "")
        status = str(obj.get("status") or "").upper()
        content = obj.get("content")

        if obj.get("model"):
            model = str(obj.get("model"))
        if isinstance(obj.get("input_tokens"), int) or isinstance(obj.get("output_tokens"), int):
            has_tokens = True
            total_in += int(obj.get("input_tokens") or 0)
            total_cached += int(obj.get("cache_read_tokens") or 0)
            total_out += int(obj.get("output_tokens") or 0)

        if stype == "USER_INPUT":
            p = _extract_ag_user_prompt(content)
            if p:
                latest_prompt = p
                turn_started_at = ts or last_event_epoch
                lifecycle = "running"
                activity = "thinking"
                latest_step = "正在思考回复…"
        elif stype == "PLANNER_RESPONSE":
            ag_adapter = _get_agent_adapter("antigravity")
            ask_info = (
                ag_adapter.extract_ask_question_from_obj(obj)
                if hasattr(ag_adapter, "extract_ask_question_from_obj")
                else None
            )
            txt = _clean_line(content, 120) if isinstance(content, str) else ""
            if ask_info is not None:
                lifecycle = "waiting_answer"
                activity = "waiting_answer"
                qs = ask_info.get("questions") or []
                if len(qs) > 1:
                    latest_step = f"等待你的选择确认（{len(qs)} 题）"
                elif len(qs) == 1 and qs[0].get("question"):
                    latest_step = f"等待选择：{_clean_line(qs[0]['question'], 60)}"
                else:
                    latest_step = "等待你的选择确认"
            elif txt and status == "DONE":
                reply_preview = txt
                reply_raw = content if isinstance(content, str) else ""
                latest_step = txt
                lifecycle = "succeeded"
                activity = "idle"
            else:
                lifecycle = "running"
                activity = "thinking"
                latest_step = "正在调度工具与规划…"
        else:
            lifecycle = "running"
            c_str = str(content or "")
            if "Command exited" in c_str or "RUN_COMMAND" in stype:
                activity = "executing"
                latest_step = "正在执行命令与检查输出"
            elif "Made " in c_str or "Applied " in c_str or "EDIT" in stype or "WRITE" in stype:
                activity = "editing"
                latest_step = "正在编辑项目代码"
            elif "Showing lines" in c_str or "VIEW" in stype or "READ" in stype:
                activity = "reading"
                latest_step = "正在阅读代码文件"
            elif "ask_question" in c_str.lower():
                lifecycle = "waiting_answer"
                activity = "waiting_answer"
                latest_step = "等待你的选择确认"
            else:
                activity = _classify_tool_activity(stype)
                body_lines = [
                    ln.strip() for ln in c_str.splitlines()
                    if ln.strip() and not ln.strip().startswith(("Created At:", "Completed At:"))
                ]
                cand = _clean_line(" ".join(body_lines), 70)
                cand_low = cand.strip().lower()
                is_trivial_ack = (
                    not cand
                    or cand_low in ("ok", "done", "true", "false", "success", "{}", "[]", "null", "none")
                    or (len(cand) <= 4 and cand.isascii())
                )
                if not is_trivial_ack:
                    latest_step = cand
                elif not latest_step or latest_step.strip().lower() == "ok":
                    latest_step = "正在执行工具步骤…"

    db_is_actively_running = False
    if meta is not None:
        db_status = str(meta.get("status") or "").upper()
        db_not_idle = bool(meta.get("not_fully_idle"))
        db_is_actively_running = (db_status == "CASCADE_RUN_STATUS_RUNNING") or db_not_idle
        if lifecycle == "running":
            db_steps = int(meta.get("step_count") or 0)
            db_has_newer_steps = last_step_index >= 0 and db_steps > (last_step_index + 1)
            if db_status == "CASCADE_RUN_STATUS_IDLE" and not db_not_idle and (
                db_has_newer_steps or (now_epoch - mtime) > 5.0
            ):
                ag_base = (
                    transcript.parents[4]
                    if len(transcript.parents) >= 5 and transcript.parents[3].name == "brain"
                    else None
                )
                has_err, err_msg = _read_ag_conversation_tail_error(conv_id, ag_base=ag_base)
                if has_err:
                    lifecycle = "failed"
                    activity = "idle"
                    latest_step = f"报错：{err_msg}" if err_msg else "任务执行出错"
                    reply_preview = ""
                    reply_raw = ""
                else:
                    lifecycle = "interrupted"
                    activity = "idle"
                    latest_step = "任务已中断"
                    reply_preview = ""
                    reply_raw = ""
        elif lifecycle in ("succeeded", "idle") and db_is_actively_running:
            # Antigravity emits mid-turn PLANNER_RESPONSE progress messages while a
            # background command or subagent is still running; trust the DB's live
            # RUNNING / not_fully_idle flag so hosted queues never dispatch prematurely.
            lifecycle = "running"
            activity = "executing"
            if not latest_step:
                latest_step = "正在执行后台任务…"

    if lifecycle == "running" and not db_is_actively_running and (now_epoch - mtime) > RUNNING_STALE_AG_SEC:
        lifecycle = "succeeded" if reply_preview else "idle"
        activity = "idle"

    if not (latest_prompt or first_prompt) and not has_user_input:
        return None

    token_usage = (
        {"input": total_in, "cached": total_cached, "output": total_out, "total": total_in + total_out}
        if has_tokens
        else None
    )
    if meta is not None:
        proj = str(meta.get("project") or "Antigravity")
        cwd = str(meta.get("cwd") or "")
        is_desktop = bool(meta.get("is_desktop", True))
        origin = "Antigravity" if is_desktop else "Antigravity CLI"
        effective_title = str(meta.get("title") or "") or ann_title
    else:
        proj = _guess_ag_project(tail_objs + head_objs)
        cwd = ""
        is_desktop = True
        origin = "Antigravity"
        effective_title = ann_title

    title_override = ""
    if effective_title:
        if proj and proj.lower() != "antigravity" and proj.lower() not in effective_title.lower():
            title_override = f"{proj} · {effective_title}"
        else:
            title_override = effective_title

    return _make_record(
        session_id=conv_id,
        agent_id="antigravity",
        origin=origin,
        project=proj,
        cwd=cwd,
        prompt=latest_prompt or first_prompt,
        title_override=title_override,
        latest_step=latest_step,
        reply_preview=reply_preview,
        reply_raw=reply_raw,
        lifecycle=lifecycle,
        activity=activity,
        model=model,
        token_usage=token_usage,
        started_at=turn_started_at or started_at,
        updated_at=max(mtime, last_event_epoch),
        now_epoch=now_epoch,
        is_desktop=is_desktop,
        can_target=is_desktop,
    )


# ==================== 3. HERMES (Read-only SQLite + JSONL fallback) ====================
def _collect_hermes_db(db_path: Path, now_epoch: float) -> list[dict[str, Any]]:
    if not db_path.is_file():
        return []
    out: list[dict[str, Any]] = []
    con: sqlite3.Connection | None = None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.4)
        con.row_factory = sqlite3.Row
        cutoff = now_epoch - MAX_AGE_SECONDS

        active_lease_ids: set[str] = set()
        try:
            for lr in con.execute("SELECT session_id FROM session_turn_leases").fetchall():
                if lr[0]:
                    active_lease_ids.add(str(lr[0]))
        except sqlite3.Error:
            pass

        rows = con.execute(
            """
            SELECT id, source, title, display_name, model, cwd, started_at, ended_at,
                   end_reason, last_activity_at, last_activity_description,
                   input_tokens, output_tokens, cache_read_tokens
            FROM sessions
            WHERE COALESCE(hidden, 0) = 0
              AND COALESCE(last_activity_at, started_at) >= ?
            ORDER BY COALESCE(last_activity_at, started_at) DESC
            LIMIT ?
            """,
            (cutoff, MAX_FILES_PER_AGENT),
        ).fetchall()

        for r in rows:
            sid = str(r["id"])
            started = _parse_iso_epoch(r["started_at"]) or now_epoch
            ended = _parse_iso_epoch(r["ended_at"])
            last_act = _parse_iso_epoch(r["last_activity_at"]) or ended or started

            in_tok = int(r["input_tokens"] or 0)
            out_tok = int(r["output_tokens"] or 0)
            cache_tok = int(r["cache_read_tokens"] or 0)
            tok_usage = (
                {"input": in_tok, "cached": cache_tok, "output": out_tok, "total": in_tok + out_tok}
                if (in_tok or out_tok)
                else None
            )

            # Pull latest user prompt & assistant reply snippet quickly via session_id index
            prompt = ""
            reply = ""
            try:
                mrows = con.execute(
                    "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT 6",
                    (sid,),
                ).fetchall()
                for mr in mrows:
                    role = str(mr["role"] or "").lower()
                    txt = _clean_line(mr["content"], 110)
                    if not txt:
                        continue
                    if role == "assistant" and not reply:
                        reply = txt
                    elif role == "user" and not prompt:
                        prompt = txt
            except sqlite3.Error:
                pass

            is_leased = sid in active_lease_ids
            if is_leased or (ended is None and (now_epoch - last_act) <= RUNNING_STALE_SEC):
                lifecycle = "running"
                desc = _clean_line(r["last_activity_description"], 80)
                activity = _classify_tool_activity(desc) if desc else "thinking"
                latest_step = desc or "Hermes 正在处理任务…"
            elif str(r["end_reason"] or "").lower() in ("interrupted", "cancelled", "error"):
                lifecycle = "interrupted"
                activity = "idle"
                latest_step = f"已中断（{r['end_reason']}）"
            else:
                lifecycle = "succeeded"
                activity = "idle"
                latest_step = reply or _clean_line(r["last_activity_description"], 90) or "已完成"

            title_raw = str(r["title"] or r["display_name"] or "").strip()
            src = str(r["source"] or "Hermes")
            origin = f"Hermes ({src})" if src and src.lower() != "hermes" else "Hermes"
            out.append(
                _make_record(
                    session_id=sid,
                    agent_id="hermes",
                    origin=origin,
                    project=_project_from_cwd(r["cwd"], "Hermes"),
                    prompt=prompt or title_raw,
                    title_override=title_raw,
                    latest_step=latest_step,
                    reply_preview=reply,
                    lifecycle=lifecycle,
                    activity=activity,
                    model=str(r["model"] or ""),
                    token_usage=tok_usage,
                    started_at=started,
                    updated_at=last_act,
                    now_epoch=now_epoch,
                )
            )
    except Exception:
        return []
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
    return out


# ==================== 4. PI & OH MY PI (JSONL v3) ====================
def _parse_pi_file(agent_id: str, path: Path, now_epoch: float) -> dict[str, Any] | None:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    if (now_epoch - mtime) > MAX_AGE_SECONDS:
        return None

    head_lines, tail_lines = _read_head_tail_lines(path)
    head_objs = _parse_json_lines(head_lines)
    tail_objs = _parse_json_lines(tail_lines)
    if not head_objs and not tail_objs:
        return None

    session_id = path.stem
    cwd = ""
    started_at = mtime
    turn_started_at: float | None = None
    last_event_epoch = mtime
    first_prompt = ""
    latest_prompt = ""
    latest_step = ""
    reply_preview = ""
    reply_raw = ""
    model = ""
    lifecycle = "idle"
    activity = "idle"
    total_in = 0
    total_cached = 0
    total_out = 0
    has_tokens = False
    last_step_index = -1

    for obj in head_objs:
        ts = _parse_iso_epoch(obj.get("timestamp"))
        if ts and started_at == mtime:
            started_at = ts
        if obj.get("type") == "session":
            session_id = str(obj.get("id") or session_id)
            cwd = str(obj.get("cwd") or cwd)
        elif obj.get("type") == "message" and not first_prompt:
            msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
            if str(msg.get("role") or "").lower() == "user":
                txt, _, _ = _extract_blocks_text(msg.get("content"))
                if txt:
                    first_prompt = txt

    for obj in tail_objs:
        ts = _parse_iso_epoch(obj.get("timestamp"))
        if ts:
            last_event_epoch = ts
        if obj.get("type") != "message":
            continue
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        role = str(msg.get("role") or "").lower()
        if msg.get("model"):
            model = str(msg["model"])
        usage = msg.get("usage")
        if isinstance(usage, dict):
            inp = _safe_int(usage.get("input") or usage.get("input_tokens"))
            outp = _safe_int(usage.get("output") or usage.get("output_tokens"))
            cached = _safe_int(usage.get("cacheRead") or usage.get("cache_read_input_tokens"))
            if inp or outp:
                has_tokens = True
                total_in += inp
                total_out += outp
                total_cached += cached

        txt, tool_name, tool_sum = _extract_blocks_text(msg.get("content"))
        if role == "user":
            if txt:
                latest_prompt = txt
                turn_started_at = ts or last_event_epoch
                lifecycle = "running"
                activity = "thinking"
                latest_step = "正在思考回复…"
        elif role in ("toolresult", "tool_result", "tool"):
            lifecycle = "running"
            activity = "thinking"
            latest_step = "正在处理工具结果…"
        elif role == "assistant":
            stop_reason = str(msg.get("stopReason") or msg.get("stop_reason") or "").lower()
            if tool_name or stop_reason == "tooluse":
                act = _classify_tool_activity(tool_name)
                lifecycle = "waiting_answer" if act == "waiting_answer" else "running"
                activity = act
                latest_step = tool_sum or "正在调用工具…"
            elif txt:
                reply_preview = txt
                latest_step = txt
                lifecycle = "succeeded"
                activity = "idle"

    if lifecycle == "running" and (now_epoch - mtime) > RUNNING_STALE_SEC:
        lifecycle = "succeeded" if reply_preview else "idle"
        activity = "idle"

    tok_usage = (
        {"input": total_in, "cached": total_cached, "output": total_out, "total": total_in + total_out}
        if has_tokens
        else None
    )
    return _make_record(
        session_id=session_id,
        agent_id=agent_id,
        project=_project_from_cwd(cwd, AGENT_SPECS[agent_id]["name"]),
        prompt=latest_prompt or first_prompt,
        latest_step=latest_step,
        reply_preview=reply_preview,
        reply_raw=reply_raw,
        lifecycle=lifecycle,
        activity=activity,
        model=model,
        token_usage=tok_usage,
        started_at=turn_started_at or started_at,
        updated_at=max(mtime, last_event_epoch),
        now_epoch=now_epoch,
    )


# ==================== 5. GEMINI CLI (JSON chats) ====================
def _parse_gemini_json(path: Path, now_epoch: float) -> dict[str, Any] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    mtime = st.st_mtime
    if (now_epoch - mtime) > MAX_AGE_SECONDS or st.st_size > 16 * 1024 * 1024:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None

    messages = data.get("messages") or data.get("history") or []
    if not isinstance(messages, list):
        return None

    session_id = str(data.get("sessionId") or data.get("id") or path.stem)
    started_at = _parse_iso_epoch(data.get("startTime") or data.get("createdAt")) or mtime
    updated_at = _parse_iso_epoch(data.get("lastUpdated") or data.get("updatedAt")) or mtime
    project = _project_from_cwd(data.get("cwd") or data.get("projectRoot"), "Gemini CLI")
    prompt = ""
    reply = ""
    latest_step = ""
    model = str(data.get("model") or "")
    lifecycle = "idle"
    activity = "idle"
    total_in = 0
    total_out = 0
    has_tok = False

    for m in messages[-30:]:
        if not isinstance(m, dict):
            continue
        mtype = str(m.get("type") or m.get("role") or "").lower()
        if m.get("model"):
            model = str(m["model"])
        toks = m.get("tokens")
        if isinstance(toks, dict):
            inp = int(toks.get("input") or 0)
            outp = int(toks.get("output") or 0)
            if inp or outp:
                has_tok = True
                total_in += inp
                total_out += outp
        txt, tool_name, tool_sum = _extract_blocks_text(m.get("content") or m.get("parts"))
        if mtype in ("user", "human"):
            if txt:
                prompt = txt
                lifecycle = "running"
                activity = "thinking"
                latest_step = "正在思考回复…"
        elif mtype in ("gemini", "model", "assistant"):
            tcalls = m.get("toolCalls")
            if isinstance(tcalls, list) and tcalls and not txt:
                last_tc = tcalls[-1] if isinstance(tcalls[-1], dict) else {}
                tname = str(last_tc.get("name") or tool_name or "tool")
                lifecycle = "running"
                activity = _classify_tool_activity(tname)
                latest_step = _clean_line(f"调用 {tname}", 80)
            elif txt:
                reply = txt
                latest_step = txt
                lifecycle = "succeeded"
                activity = "idle"

    if lifecycle == "running" and (now_epoch - mtime) > RUNNING_STALE_SEC:
        lifecycle = "succeeded" if reply else "idle"
        activity = "idle"

    tok_usage = (
        {"input": total_in, "cached": 0, "output": total_out, "total": total_in + total_out}
        if has_tok
        else None
    )
    return _make_record(
        session_id=session_id,
        agent_id="gemini",
        project=project,
        prompt=prompt,
        title_override=str(data.get("summary") or data.get("title") or ""),
        latest_step=latest_step,
        reply_preview=reply,
        lifecycle=lifecycle,
        activity=activity,
        model=model,
        token_usage=tok_usage,
        started_at=started_at,
        updated_at=max(mtime, updated_at),
        now_epoch=now_epoch,
    )


# ==================== 6. OPENCODE (SQLite + storage/session JSON) ====================
def _collect_opencode(roots: list[Path], now_epoch: float) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # A) Read-only SQLite opencode.db if present
    for root in roots:
        db = root / "opencode.db"
        if not db.is_file():
            continue
        con: sqlite3.Connection | None = None
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=0.4)
            con.row_factory = sqlite3.Row
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            tbl = (
                "session_v2"
                if "session_v2" in tables
                else ("session" if "session" in tables else ("sessions" if "sessions" in tables else ""))
            )
            if tbl:
                cols = {r[1] for r in con.execute(f"PRAGMA table_info({tbl})").fetchall()}
                upd_col = "time_updated" if "time_updated" in cols else ("updated_at" if "updated_at" in cols else "")
                crt_col = "time_created" if "time_created" in cols else ("created_at" if "created_at" in cols else upd_col)
                dir_col = "directory" if "directory" in cols else ("cwd" if "cwd" in cols else "")
                has_v2_msgs = tbl == "session_v2" and "session_message" in tables and "session_part" in tables
                if upd_col:
                    extra_cols = [
                        c
                        for c in (
                            "parent_id",
                            "time_archived",
                            "time_busy",
                            "time_idle",
                            "idle_outcome",
                            "model",
                            "tokens_input",
                            "tokens_output",
                            "tokens_reasoning",
                            "tokens_cache_read",
                            "cost",
                        )
                        if c in cols
                    ]
                    q_cols = [c for c in ("id", "title", dir_col, crt_col, upd_col, *extra_cols) if c and c in cols]
                    where_parts: list[str] = []
                    if "time_archived" in cols:
                        where_parts.append("time_archived IS NULL")
                    if "parent_id" in cols:
                        where_parts.append("parent_id IS NULL")
                    where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
                    rows = con.execute(
                        f"SELECT {', '.join(q_cols)} FROM {tbl} {where_sql} ORDER BY {upd_col} DESC LIMIT ?",
                        (MAX_FILES_PER_AGENT,),
                    ).fetchall()
                    for r in rows:
                        rkeys = r.keys()
                        upd = _parse_iso_epoch(r[upd_col]) or 0.0
                        if (now_epoch - upd) > MAX_AGE_SECONDS:
                            continue
                        sid = str(r["id"])
                        seen_ids.add(sid)
                        crt = _parse_iso_epoch(r[crt_col]) if crt_col else upd
                        title_raw = str(r["title"] or "") if "title" in rkeys else ""
                        cwd_val = str(r[dir_col] or "") if dir_col and dir_col in rkeys else ""

                        # Authoritative v2 busy/idle/outcome state when available
                        lifecycle = ""
                        activity = ""
                        idle_outcome = ""
                        if "time_busy" in rkeys and "time_idle" in rkeys:
                            t_busy = _parse_iso_epoch(r["time_busy"]) if r["time_busy"] is not None else 0.0
                            t_idle = _parse_iso_epoch(r["time_idle"]) if r["time_idle"] is not None else 0.0
                            idle_outcome = str(r["idle_outcome"] or "").strip().lower() if "idle_outcome" in rkeys else ""
                            if t_busy and (not t_idle or t_busy > t_idle):
                                lifecycle = "running"
                                activity = "thinking"
                            elif idle_outcome in ("failed", "error"):
                                lifecycle = "failed"
                                activity = "idle"
                            else:
                                lifecycle = "succeeded"
                                activity = "idle"
                        if not lifecycle:
                            is_live = (now_epoch - upd) <= 45.0
                            lifecycle = "running" if is_live else "succeeded"
                            activity = "thinking" if is_live else "idle"

                        model_name = ""
                        if "model" in rkeys and r["model"]:
                            raw_model = str(r["model"]).strip()
                            try:
                                m_obj = json.loads(raw_model)
                                if isinstance(m_obj, dict):
                                    pid = str(m_obj.get("providerID") or "").strip()
                                    mid = str(m_obj.get("id") or m_obj.get("modelID") or "").strip()
                                    model_name = f"{pid}/{mid}" if pid and mid else (mid or pid)
                            except Exception:
                                model_name = raw_model

                        tk_in = int(r["tokens_input"] or 0) if "tokens_input" in rkeys else 0
                        tk_out = int(r["tokens_output"] or 0) if "tokens_output" in rkeys else 0
                        tk_reas = int(r["tokens_reasoning"] or 0) if "tokens_reasoning" in rkeys else 0
                        tk_cached = int(r["tokens_cache_read"] or 0) if "tokens_cache_read" in rkeys else 0
                        tokens_total = tk_in + tk_out + tk_reas
                        token_usage = (
                            {
                                "input": tk_in,
                                "output": tk_out + tk_reas,
                                "cached": tk_cached,
                                "total": tokens_total,
                            }
                            if tokens_total > 0
                            else None
                        )

                        last_prompt = ""
                        last_reply = ""
                        last_error = ""
                        if has_v2_msgs:
                            try:
                                u_row = con.execute(
                                    "SELECT data FROM session_message WHERE session_id = ? AND type = 'user' "
                                    "ORDER BY seq DESC, time_created DESC LIMIT 1",
                                    (sid,),
                                ).fetchone()
                                if u_row and u_row[0]:
                                    ud = json.loads(str(u_row[0]))
                                    if isinstance(ud, dict):
                                        last_prompt = str(ud.get("text") or "").strip()
                                a_row = con.execute(
                                    "SELECT id, data FROM session_message WHERE session_id = ? AND type = 'assistant' "
                                    "ORDER BY seq DESC, time_created DESC LIMIT 1",
                                    (sid,),
                                ).fetchone()
                                if a_row:
                                    if a_row[1]:
                                        try:
                                            ad = json.loads(str(a_row[1]))
                                            if isinstance(ad, dict):
                                                if not model_name and isinstance(ad.get("model"), dict):
                                                    pid = str(ad["model"].get("providerID") or "").strip()
                                                    mid = str(ad["model"].get("id") or ad["model"].get("modelID") or "").strip()
                                                    model_name = f"{pid}/{mid}" if pid and mid else (mid or pid)
                                                err_obj = ad.get("error")
                                                if isinstance(err_obj, dict):
                                                    last_error = str(err_obj.get("message") or err_obj.get("type") or "").strip()
                                        except Exception:
                                            pass
                                    if a_row[0]:
                                        p_rows = con.execute(
                                            "SELECT data FROM session_part WHERE message_id = ? AND type = 'text' "
                                            "ORDER BY ordinal ASC",
                                            (str(a_row[0]),),
                                        ).fetchall()
                                        chunks = []
                                        for pr in p_rows:
                                            if not pr[0]:
                                                continue
                                            pd = json.loads(str(pr[0]))
                                            if isinstance(pd, dict):
                                                pt = str(pd.get("text") or "").strip()
                                                if pt:
                                                    chunks.append(pt)
                                        last_reply = "\n".join(chunks).strip()
                                if not model_name:
                                    ms_row = con.execute(
                                        "SELECT data FROM session_message WHERE session_id = ? AND type = 'model-switched' "
                                        "ORDER BY seq DESC, time_created DESC LIMIT 1",
                                        (sid,),
                                    ).fetchone()
                                    if ms_row and ms_row[0]:
                                        msd = json.loads(str(ms_row[0]))
                                        if isinstance(msd, dict) and isinstance(msd.get("model"), dict):
                                            pid = str(msd["model"].get("providerID") or "").strip()
                                            mid = str(msd["model"].get("id") or msd["model"].get("modelID") or "").strip()
                                            model_name = f"{pid}/{mid}" if pid and mid else (mid or pid)
                            except Exception:
                                pass

                        is_live = lifecycle == "running"
                        if is_live:
                            latest_step = "OpenCode 会话活跃中…"
                        elif last_reply:
                            latest_step = last_reply
                        elif lifecycle == "failed":
                            latest_step = last_error or "OpenCode 执行出错"
                        elif idle_outcome == "interrupted":
                            latest_step = "Step interrupted"
                        else:
                            latest_step = "OpenCode 会话已保存"
                        results.append(
                            _make_record(
                                session_id=sid,
                                agent_id="opencode",
                                project=_project_from_cwd(cwd_val, "OpenCode"),
                                prompt=last_prompt or title_raw,
                                title_override=title_raw,
                                latest_step=latest_step,
                                reply_preview=last_reply,
                                reply_raw=last_reply,
                                lifecycle=lifecycle,
                                activity=activity,
                                started_at=crt or upd,
                                updated_at=upd,
                                now_epoch=now_epoch,
                                model=model_name,
                                cwd=cwd_val,
                                token_usage=token_usage,
                            )
                        )
        except Exception:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass

    # B) storage/session/**/*.json files
    for p in _scan_recent_files(roots, ("*.json", "*.jsonl"), now_epoch):
        if p.suffix == ".jsonl":
            rec = _parse_generic_jsonl("opencode", p, now_epoch)
            if rec and rec["id"] not in seen_ids:
                results.append(rec)
            continue
        try:
            if p.stat().st_size > 2 * 1024 * 1024:
                continue
            obj = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        sid = str(obj.get("id") or p.stem)
        if sid in seen_ids or f"opencode:{sid}" in seen_ids:
            continue
        time_obj = obj.get("time") if isinstance(obj.get("time"), dict) else {}
        upd = _parse_iso_epoch(time_obj.get("updated") or obj.get("updatedAt") or obj.get("updated_at")) or p.stat().st_mtime
        if (now_epoch - upd) > MAX_AGE_SECONDS:
            continue
        crt = _parse_iso_epoch(time_obj.get("created") or obj.get("createdAt") or obj.get("created_at")) or upd
        title_raw = str(obj.get("title") or obj.get("summary") or "")
        cwd_val = str(obj.get("directory") or obj.get("cwd") or "")
        is_live = (now_epoch - upd) <= 45.0
        seen_ids.add(sid)
        results.append(
            _make_record(
                session_id=sid,
                agent_id="opencode",
                project=_project_from_cwd(cwd_val, "OpenCode"),
                prompt=title_raw,
                title_override=title_raw,
                latest_step="OpenCode 会话活跃中…" if is_live else (title_raw or "已完成"),
                lifecycle="running" if is_live else "succeeded",
                activity="thinking" if is_live else "idle",
                started_at=crt,
                updated_at=upd,
                now_epoch=now_epoch,
            )
        )
    return results


def collect_opencode_projects(roots: list[Path]) -> list[dict[str, Any]]:
    """Read known OpenCode projects (including empty projects with 0 sessions yet)."""
    projects: list[dict[str, Any]] = []
    seen_cwds: set[str] = set()
    home_norm = os.path.normcase(os.path.normpath(str(Path.home())))
    for root in roots:
        db = root / "opencode.db"
        if not db.is_file():
            continue
        con: sqlite3.Connection | None = None
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=0.4)
            con.row_factory = sqlite3.Row
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "project" not in tables:
                continue
            cols = {r[1] for r in con.execute("PRAGMA table_info(project)").fetchall()}
            if "worktree" not in cols:
                continue
            where_sql = "WHERE time_archived IS NULL" if "time_archived" in cols else ""
            ord_col = "time_active" if "time_active" in cols else ("time_updated" if "time_updated" in cols else "rowid")
            name_expr = "name" if "name" in cols else "NULL AS name"
            rows = con.execute(
                f"SELECT worktree, {name_expr}, {ord_col} AS ts FROM project {where_sql} ORDER BY {ord_col} DESC LIMIT 50"
            ).fetchall()
            for r in rows:
                wt = str(r["worktree"] or "").strip()
                if not wt:
                    continue
                norm = os.path.normcase(os.path.normpath(wt))
                if norm == home_norm or norm in seen_cwds:
                    continue
                seen_cwds.add(norm)
                proj_name = str(r["name"] or "").strip() or _project_from_cwd(wt, "OpenCode")
                ts_val = _parse_iso_epoch(r["ts"]) or 0.0
                projects.append({
                    "name": proj_name,
                    "cwd": wt,
                    "updated_at_epoch": ts_val,
                })
        except Exception:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
    return projects


# ==================== 7. CLAUDE & GENERIC JSONL (Claude / Claude Desktop / OpenClaw / Grok / Kimi / MCode / DSH / Copilot / WorkBuddy / CodeBuddy / ZCode) ====================
# Explicit user-prompt wrapper tags used by WorkBuddy / Antigravity / several agents.
# When present, the text inside these tags is the real user input and everything
# around it is injected context (system reminders, IDE state, memory, ...).
_USER_WRAPPER_RE = re.compile(
    r"<(user[_ ]?query|user[_ ]?request|user[_ ]?message|user_prompt)\b[^>]*>(.*?)</\1\s*>",
    re.DOTALL | re.IGNORECASE,
)

# Internal metadata blocks that must never surface as user-visible prompt text.
_META_TAG_NAMES = (
    "system-reminder", "attached_files", "ide_opened_file", "ide_selection",
    "additional_metadata", "environment_context", "user_info", "identity_context",
    "memory", "project_context", "connector-status", "user-context",
)

# WorkBuddy/CodeBuddy (and Claude Code / Kimi ...) append agent-generated
# messages with role="user" into the session log: context-compaction replays
# (<cb_summary>, <conversation_history_summary>, <compact_summary>), background
# task notifications (<task-notification>) and "continue" continuation prompts.
# They carry NO real user input, but they used to show up on the phone as
# "你发送" and flip a finished session back to "处理中".
_INTERNAL_EVENT_TAG_NAMES = (
    "conversation_history_summary", "cb_summary", "compact_summary",
    "conversation_summary", "context_summary", "context_summary_block",
    "summary", "task-notification",
)
_INTERNAL_EVENT_OPEN_RE = re.compile(
    r"^\s*<(%s)\b" % "|".join(_INTERNAL_EVENT_TAG_NAMES),
    re.IGNORECASE,
)
_SUMMARY_MARKER_PHRASES = (
    "summary of the conversation between an ai agent and a user",
    "all tasks described below are already completed",
    "**do not re-run, re-do or re-execute any of the tasks mentioned!**",
    "use this summary only for context understanding",
    "the conversation is between an ai agent and a user",
    "maintain the same level of detail and helpfulness as before the summarization",
)
_SYSTEM_EVENT_MARKERS = (
    "[system notification - not user input]",
    "this is an automated background-task event",
    "please continue with the conversation based on the summarized context",
)


def _is_internal_context_message(text: str) -> bool:
    """True when a role=user message was generated by the agent, not typed by the user."""
    if not text:
        return False
    if _INTERNAL_EVENT_OPEN_RE.match(text):
        return True
    head = text[:2000].lower()
    if any(marker in head for marker in _SYSTEM_EVENT_MARKERS):
        return True
    return sum(1 for phrase in _SUMMARY_MARKER_PHRASES if phrase in head) >= 2


def _internal_event_tail(text: str) -> str:
    """Text after an agent-generated wrapper closes (a real question may follow it)."""
    opened = _INTERNAL_EVENT_OPEN_RE.match(text)
    if not opened:
        return ""
    close = re.search(r"</%s\s*>" % re.escape(opened.group(1)), text, re.IGNORECASE)
    return text[close.end():] if close else ""


def _is_generated_user_event(obj: dict, container: dict) -> bool:
    """Structural marker WorkBuddy/CodeBuddy put on injected context messages.

    Real user messages carry ``__codebuddyLocal`` + ``_meta`` and no
    ``logicalParentId``; compaction replays and continuation prompts carry
    ``logicalParentId`` instead. Background-task notifications additionally
    carry ``providerData.isMeta`` / ``backgroundTaskNotification``. Content
    heuristics alone cannot tell a replay of historical <user_query> blocks
    from a genuinely new question.
    """
    if obj.get("logicalParentId") or container.get("logicalParentId"):
        return True
    pd = obj.get("providerData")
    if not isinstance(pd, dict):
        return False
    return bool(pd.get("isMeta") or pd.get("backgroundTaskNotification")) or (
        str(pd.get("__codebuddyInteractionType") or "").lower() == "notification"
    )


def _conversation_request_id(obj: dict) -> str:
    """WorkBuddy tags every message of one turn with the same request id."""
    pd = obj.get("providerData")
    return str(pd.get("conversationRequestId") or "") if isinstance(pd, dict) else ""


_UPLOADED_FILES_BLOCK_RE = re.compile(
    r"<uploaded_files\b[^>]*>(.*?)</uploaded_files\s*>",
    re.DOTALL | re.IGNORECASE,
)
_UPLOADED_FILE_ITEM_RE = re.compile(
    r"<file\b[^>]*>\s*<file_path>(.*?)</file_path>\s*<file_content>(.*?)</file_content>\s*</file\s*>",
    re.DOTALL | re.IGNORECASE,
)


def _clean_uploaded_files_xml(text: str) -> str:
    """Convert Claude Desktop <uploaded_files> XML wrappers into clean quotes / attachment chips."""
    if not text or "<uploaded_files" not in text.lower():
        return text

    def _repl(match: re.Match) -> str:
        inner = match.group(1) or ""
        parts: list[str] = []
        for fpath, fcontent in _UPLOADED_FILE_ITEM_RE.findall(inner):
            name = Path(fpath.strip()).name if fpath.strip() else ""
            body = _clean_line(fcontent.strip(), 160)
            if name.lower().startswith("excerpt_"):
                if body:
                    parts.append(f"> 引用：{body}")
            elif name:
                parts.append(f"📎 {name}")
        return ("\n".join(parts) + "\n\n") if parts else ""

    cleaned = _UPLOADED_FILES_BLOCK_RE.sub(_repl, text)
    return cleaned.strip()


def _extract_user_query(text: str, preserve_formatting: bool = False) -> str:
    """Return the real user input from explicit wrapper tags, else reminder-stripped text.

    Must be called on the FULL content (before any max_len truncation): some agents
    (notably WorkBuddy) prepend ~15k chars of system reminders ahead of a short
    <user_query> block, so truncating first would lose the actual prompt entirely.
    When preserve_formatting=True, keep newlines and underscores intact (required
    for full chat bubbles and Windows/POSIX attachment file paths).
    """
    if not text:
        return ""
    text = _clean_uploaded_files_xml(text)
    # Internal events FIRST: a <cb_summary> replay verbatim replays historical
    # <user_query> blocks. Taking "the last wrapper" there (old behaviour) made
    # the phone show an old question as if the user had just typed it again.
    if _is_internal_context_message(text):
        after = _USER_WRAPPER_RE.findall(_internal_event_tail(text))
        if not after:
            return ""
        raw_inner = after[-1][1].strip()
        return raw_inner[:4000].strip() if preserve_formatting else _clean_line(raw_inner, 4000)
    matches = _USER_WRAPPER_RE.findall(text)
    if matches:
        inner = matches[-1][1].strip()
        if inner:
            return inner[:4000].strip() if preserve_formatting else _clean_line(inner, 4000)
    return _strip_system_reminders(text)


def _strip_system_reminders(txt: str) -> str:
    if not txt:
        return txt
    cleaned = txt
    if "<" in cleaned:
        # Remove fully-closed metadata blocks, including nested tags inside them.
        # Apply repeatedly so nested/adjacent reminder blocks are all consumed.
        pattern = re.compile(
            r"<(?:%s)\b[^>]*>.*?</(?:%s)\s*>" % ("|".join(_META_TAG_NAMES), "|".join(_META_TAG_NAMES)),
            re.DOTALL | re.IGNORECASE,
        )
        prev = None
        while prev != cleaned:
            prev = cleaned
            cleaned = pattern.sub("", cleaned)

        # Drop any remaining OPEN metadata tags plus their body up to the next tag
        # boundary. Never use a bare `.*$` here: that swallowed real user text that
        # followed an unclosed reminder (root cause of empty WorkBuddy prompts).
        cleaned = re.sub(
            r"<(?:%s)\b[^>]*>[^<]*(?=<|$)" % "|".join(_META_TAG_NAMES),
            "",
            cleaned,
            flags=re.DOTALL | re.IGNORECASE,
        )
        cleaned = re.sub(
            r"</(?:%s)\s*>" % "|".join(_META_TAG_NAMES),
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        # Unwrap user prompt wrapper tags (keep inner user text, remove surrounding tags)
        cleaned = re.sub(
            r"</?\s*(?:user[_ ]query|user[_ ]request|user[_ ]message|query)\b[^>]*>?",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
    return cleaned.strip()


def _load_workbuddy_db_meta(agent_roots: list[Path]) -> dict[str, dict[str, Any]]:
    """Read real WorkBuddy Desktop titles, spaces, and deleted flags from ~/.workbuddy/workbuddy.db."""
    meta: dict[str, dict[str, Any]] = {}
    checked: set[Path] = set()
    for root in agent_roots:
        for cand in (root.parent / "workbuddy.db", root / "workbuddy.db"):
            if cand in checked or not cand.is_file():
                continue
            checked.add(cand)
            conn = None
            try:
                conn = sqlite3.connect(f"file:{cand}?mode=ro", uri=True, timeout=1.0)
                rows = conn.execute(
                    """
                    SELECT s.id, s.title, s.custom_title, s.cwd, s.status, s.model,
                           s.is_playground, s.deleted_at, sp.name,
                           s.is_background_automation
                    FROM sessions s
                    LEFT JOIN spaces sp ON s.space_id = sp.id
                    """
                ).fetchall()
                for (sid, title, ctitle, cwd, status, model, is_pg,
                     deleted_at, sp_name, is_automation) in rows:
                    sid_s = str(sid or "").strip()
                    if not sid_s:
                        continue
                    real_title = _clean_line(ctitle or title or "", 96)
                    meta[sid_s] = {
                        "title": real_title,
                        "cwd": str(cwd or "").strip(),
                        "status": str(status or "").strip().lower(),
                        "model": str(model or "").strip(),
                        "is_playground": bool(is_pg),
                        "deleted": deleted_at is not None,
                        "space": str(sp_name or "").strip(),
                        "is_automation": bool(is_automation),
                    }
            except Exception:
                pass
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
    return meta


def _load_claude_desktop_meta(agent_roots: list[Path]) -> dict[str, dict[str, Any]]:
    """Load Claude Desktop session metadata (title, Space/Project name, folder, canonical id)
    from local-agent-mode-sessions/*/*/spaces.json & local_<uuid>.json across both Claude and Claude-3p.
    """
    meta: dict[str, dict[str, Any]] = {}
    space_names: dict[str, str] = {}
    folder_to_space: dict[str, str] = {}
    seen_space_files: set[Path] = set()
    for root in agent_roots:
        if not root.is_dir():
            continue
        try:
            for sp in root.rglob("spaces.json"):
                if sp in seen_space_files or not sp.is_file():
                    continue
                seen_space_files.add(sp)
                try:
                    raw = json.loads(sp.read_text(encoding="utf-8", errors="ignore"))
                except Exception:
                    continue
                items = raw.get("spaces") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    sid = str(item.get("id") or "").strip()
                    sname = _clean_line(str(item.get("name") or item.get("title") or ""), 64)
                    if sid and sname:
                        space_names[sid] = sname
                    if sname and isinstance(item.get("folders"), list):
                        for fobj in item["folders"]:
                            fp = str(fobj.get("path") if isinstance(fobj, dict) else (fobj or "")).strip()
                            if fp:
                                folder_to_space[os.path.normpath(fp).lower()] = sname
        except OSError:
            continue

    seen_files: set[Path] = set()
    for root in agent_roots:
        if not root.is_dir():
            continue
        try:
            for p in root.rglob("local_*.json"):
                if p in seen_files or not p.is_file():
                    continue
                seen_files.add(p)
                try:
                    data = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                raw_sid = str(data.get("sessionId") or p.stem).strip()
                if raw_sid.startswith("local_"):
                    raw_sid = raw_sid[len("local_"):]
                if not raw_sid:
                    continue
                title = _clean_line(str(data.get("title") or data.get("name") or ""), 96)
                cwd = ""
                folders = data.get("userSelectedFolders")
                if isinstance(folders, list):
                    for f in folders:
                        fs = str(f or "").strip()
                        if fs:
                            cwd = fs
                            break
                if not cwd:
                    raw_cwd = str(data.get("cwd") or data.get("workingDirectory") or "").strip()
                    # Ignore Claude's internal sandbox ".../local-agent-mode-sessions/.../outputs"
                    norm_raw = raw_cwd.replace("\\", "/").lower()
                    if raw_cwd and not ("local-agent-mode-sessions/" in norm_raw and norm_raw.endswith("/outputs")):
                        cwd = raw_cwd
                space_id = str(data.get("spaceId") or "").strip()
                space_name = (
                    space_names.get(space_id)
                    or _clean_line(str(data.get("spaceName") or data.get("projectName") or ""), 64)
                    or (folder_to_space.get(os.path.normpath(cwd).lower(), "") if cwd else "")
                )
                entry: dict[str, Any] = {
                    "canonical_id": raw_sid,
                    "title": title,
                    "cwd": cwd,
                    "space": space_name,
                    "prefer_meta_cwd": bool(cwd),
                    "deleted": bool(data.get("isArchived") or data.get("deleted")),
                }
                meta[raw_sid] = entry
                if len(raw_sid) >= 8:
                    meta[raw_sid[:8]] = entry
                cli_sid = str(data.get("cliSessionId") or "").strip()
                if cli_sid:
                    meta[cli_sid] = entry
        except OSError:
            continue
    return meta


def _collect_dsh_sessions(agent_roots: list[Path], now_epoch: float) -> list[dict[str, Any]]:
    """Collect DeepSeek Harness (dsh) desktop sessions from ~/.dsh/storages/session_projcache/sessions/*.json
    plus workspace.json, falling back to any plain *.jsonl files under agent_roots.
    """
    sessions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # Locate workspace.json and session_projcache/sessions directories.
    ws_by_sid: dict[str, tuple[str, str]] = {}
    archived_ids: set[str] = set()
    projcache_dirs: list[Path] = []
    checked_ws: set[Path] = set()

    for root in agent_roots:
        # Candidate storages root: either root itself is .../session_projcache/sessions, or root.parent is ~/.dsh
        candidates_ws = [
            root / "workspace.json",
            root.parent / "workspace.json",
            root.parent.parent / "workspace.json",
            root.parent / "storages" / "workspace.json",
        ]
        for ws_path in candidates_ws:
            if ws_path in checked_ws or not ws_path.is_file():
                continue
            checked_ws.add(ws_path)
            try:
                ws_data = json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(ws_data, dict):
                    g = ws_data.get("global")
                    if isinstance(g, dict):
                        for aid in (g.get("archivedSessionIds") or []):
                            if aid:
                                archived_ids.add(str(aid).strip())
                    tables = ws_data.get("tables")
                    workspaces = tables.get("workspaces") if isinstance(tables, dict) else None
                    if isinstance(workspaces, dict):
                        for ws in workspaces.values():
                            if not isinstance(ws, dict):
                                continue
                            wpath = str(ws.get("path") or "").strip()
                            wtitle = str(ws.get("title") or "").strip()
                            for sid in (ws.get("sessionIds") or []):
                                s = str(sid or "").strip()
                                if s:
                                    ws_by_sid[s] = (wpath, wtitle)
            except Exception:
                pass

        for pc in (
            root if root.name == "sessions" and root.parent.name == "session_projcache" else None,
            root / "storages" / "session_projcache" / "sessions",
            root.parent / "storages" / "session_projcache" / "sessions",
        ):
            if pc and pc.is_dir() and pc not in projcache_dirs:
                projcache_dirs.append(pc)

    for pc_dir in projcache_dirs:
        try:
            json_files = sorted(
                (p for p in pc_dir.glob("session-*.json") if p.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            continue
        for p in json_files[:MAX_FILES_PER_AGENT]:
            try:
                mtime = p.stat().st_mtime
            except OSError:
                continue
            if (now_epoch - mtime) > MAX_AGE_SECONDS:
                continue
            raw_sid = p.stem
            if raw_sid in archived_ids or raw_sid in seen_ids:
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            rec_obj = data.get("record")
            if not isinstance(rec_obj, dict):
                continue
            rows = rec_obj.get("rows")
            if not isinstance(rows, dict):
                continue
            ident = rec_obj.get("identity") if isinstance(rec_obj.get("identity"), dict) else {}

            def _row_val(key: str, default: Any = None) -> Any:
                r = rows.get(key)
                return r.get("val", default) if isinstance(r, dict) else default

            outline = _row_val("turnOutline") or {}
            turns = outline.get("turns") if isinstance(outline, dict) else []
            if not isinstance(turns, list):
                turns = []
            list_meta = _row_val("sessionListMetadata") or {}
            if isinstance(list_meta, dict) and list_meta.get("blank") and not turns:
                continue

            title = _clean_line(str(_row_val("title") or ""), 96)
            if not title:
                tsnap = _row_val("titleSnapshot") or {}
                if isinstance(tsnap, dict):
                    title = _clean_line(str(tsnap.get("title") or ""), 96)

            cwd = str(_row_val("workingDirectory") or ident.get("cwd") or "").strip()
            ws_path, ws_title = ws_by_sid.get(raw_sid, ("", ""))
            if not cwd and ws_path:
                cwd = ws_path
            raw_proj = ws_title or _project_from_cwd(cwd, AGENT_SPECS["dsh"]["name"])

            first_prompt = ""
            latest_prompt = ""
            reply_preview = ""
            reply_raw = ""
            if turns:
                first_prompt = _clean_line(str(turns[0].get("prompt") or ""), 120) if isinstance(turns[0], dict) else ""
                last_t = turns[-1] if isinstance(turns[-1], dict) else {}
                latest_prompt = _clean_line(str(last_t.get("prompt") or ""), 120)
                reply_raw = str(last_t.get("response") or "").strip()
                reply_preview = _clean_line(reply_raw, 120)

            model = ""
            msel = _row_val("modelSelection") or {}
            if isinstance(msel, dict):
                lu = msel.get("lastUsed") or msel.get("pending") or {}
                if isinstance(lu, dict):
                    model = str(lu.get("model") or "").strip()

            tok_usage = None
            tusage = _row_val("tokenUsage") or {}
            if isinstance(tusage, dict):
                totals = tusage.get("totals")
                if isinstance(totals, dict):
                    inp = int(totals.get("uncachedInputTokens") or 0)
                    cached = int(totals.get("cacheReadTokens") or 0)
                    outp = int(totals.get("outputTokens") or 0)
                    if inp or outp:
                        tok_usage = {"input": inp, "cached": cached, "output": outp, "total": inp + outp}

            # Live lifecycle detection from DSH state rows.
            uq = _row_val("userQuestions") or {}
            active_qs = (uq.get("questions") or {}).get("active") if isinstance(uq, dict) else []
            ac = _row_val("actionCards") or {}
            pending_ac = ac.get("pendingStatus") if isinstance(ac, dict) else {}
            ap = _row_val("approvalState") or {}
            tb = _row_val("turnBoundary") or {}
            stats = _row_val("sessionStats") or {}

            lifecycle = "succeeded" if (reply_preview or turns) else "idle"
            activity = "idle"
            latest_step = reply_preview or ""
            if isinstance(active_qs, list) and active_qs:
                lifecycle = "waiting_answer"
                activity = "waiting_answer"
                latest_step = "等待回答问题…"
            elif (isinstance(pending_ac, dict) and pending_ac) or (isinstance(ap, dict) and ap.get("turnOpen")):
                lifecycle = "waiting_approval"
                activity = "waiting_approval"
                latest_step = "等待确认操作…"
            elif (
                (isinstance(tb, dict) and tb.get("openTurnStartSeq") is not None)
                or (isinstance(stats, dict) and (stats.get("openStep") is not None or bool(stats.get("pendingCalls"))))
            ):
                if (now_epoch - mtime) <= RUNNING_STALE_SEC:
                    lifecycle = "running"
                    activity = "thinking"
                    latest_step = "正在思考回复…"

            created_ms = ident.get("createdAt")
            started_at = (float(created_ms) / 1000.0) if isinstance(created_ms, (int, float)) and created_ms > 1e12 else mtime
            last_prompt_ms = list_meta.get("lastPromptAt") if isinstance(list_meta, dict) else None
            updated_at = mtime
            if isinstance(last_prompt_ms, (int, float)) and last_prompt_ms > 1e12:
                updated_at = max(updated_at, float(last_prompt_ms) / 1000.0)

            seen_ids.add(raw_sid)
            sessions.append(
                _make_record(
                    session_id=raw_sid,
                    agent_id="dsh",
                    project=raw_proj,
                    title_override=title,
                    prompt=latest_prompt or first_prompt,
                    latest_step=latest_step,
                    reply_preview=reply_preview,
                    reply_raw=reply_raw,
                    lifecycle=lifecycle,
                    activity=activity,
                    model=model,
                    token_usage=tok_usage,
                    started_at=started_at,
                    updated_at=updated_at,
                    now_epoch=now_epoch,
                    cwd=cwd,
                )
            )

    # Fallback: scan any plain *.jsonl sessions (CLI / older versions)
    for p in _scan_recent_files(agent_roots, ("*.jsonl",), now_epoch):
        rec = _parse_generic_jsonl("dsh", p, now_epoch)
        if not rec:
            continue
        raw_sid = str(rec.get("id") or "").split(":", 1)[-1]
        if raw_sid and raw_sid in seen_ids:
            continue
        if raw_sid:
            seen_ids.add(raw_sid)
        sessions.append(rec)

    return sessions


def _is_background_automation_session(rec: dict[str, Any], db_meta: dict[str, dict[str, Any]] | None) -> bool:
    """True for WorkBuddy scheduled/automation runs (not real user chats).

    These are produced by timers (e.g. daily check-in reminders) with a fresh
    session id each run. They carry no genuine user conversation, so they must
    not appear in the phone's session list. The underlying jsonl is left
    untouched on disk — we only hide it from the list.
    """
    raw_sid = str(rec.get("id") or "")
    if ":" in raw_sid:
        raw_sid = raw_sid.split(":", 1)[1]
    if db_meta and bool((db_meta.get(raw_sid) or {}).get("is_automation")):
        return True
    # Fallback: detect WorkBuddy's built-in automation system prompt / sandbox cwd
    # even when SQLite metadata hasn't flagged is_automation yet.
    prompt_low = str(rec.get("user_prompt") or "").lower()
    title_low = str(rec.get("title") or "").lower()
    cwd_low = str(rec.get("cwd") or "").replace("\\", "/").lower()
    if "do not create a new automation for any trigger time" in prompt_low or "do not create a new automation for any trigger time" in title_low:
        return True
    if "/.workbuddy/automation-" in cwd_low or "/.workbuddy-ai/automation-" in cwd_low:
        return True
    return False


def _parse_generic_jsonl(
    agent_id: str,
    path: Path,
    now_epoch: float,
    db_meta: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    if (now_epoch - mtime) > MAX_AGE_SECONDS:
        return None

    head_lines, tail_lines = _read_head_tail_lines(path)
    head_objs = _parse_json_lines(head_lines)
    tail_objs = _parse_json_lines(tail_lines)
    if not head_objs and not tail_objs:
        return None

    session_id = path.stem
    cwd = ""
    started_at = mtime
    turn_started_at: float | None = None
    last_event_epoch = mtime
    first_prompt = ""
    latest_prompt = ""
    latest_step = ""
    reply_preview = ""
    reply_raw = ""
    model = ""
    lifecycle = "idle"
    activity = "thinking"
    total_in = 0
    total_cached = 0
    total_out = 0
    has_tokens = False
    last_step_index = -1

    def _extract_role_and_content(obj: dict[str, Any]) -> tuple[str, Any, dict[str, Any]]:
        otype = str(obj.get("type") or "").lower()
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        if msg and ("role" in msg or "content" in msg or "text" in msg):
            role = str(msg.get("role") or obj.get("role") or otype or "").lower()
            content = msg.get("content") if "content" in msg else (msg.get("text") if "text" in msg else obj.get("content"))
            return role, content, msg
        role = str(obj.get("role") or otype or "").lower()
        content = obj.get("content") if "content" in obj else obj.get("text")
        return role, content, obj

    adapter = _get_agent_adapter(agent_id)
    for obj in head_objs:
        ts = _parse_iso_epoch(obj.get("timestamp") or obj.get("created_at") or obj.get("createdAt"))
        if ts and started_at == mtime:
            started_at = ts
        if obj.get("sessionId") or obj.get("session_id"):
            session_id = str(obj.get("sessionId") or obj.get("session_id"))
        if (obj.get("cwd") or obj.get("directory")) and not cwd:
            cwd = str(obj.get("cwd") or obj.get("directory"))
        role, content, container = _extract_role_and_content(obj)
        if role in ("user", "human", "user_message") and not first_prompt:
            if adapter.is_internal_user_event(obj, container):
                continue
            txt = _user_prompt_from_content(content)
            if txt and not _is_generated_user_event(obj, container):
                cleaned_fp = adapter.clean_user_text(txt)
                if cleaned_fp:
                    first_prompt = cleaned_fp

    for obj in tail_objs:
        ts = _parse_iso_epoch(obj.get("timestamp") or obj.get("created_at") or obj.get("createdAt"))
        if ts:
            last_event_epoch = ts
        if (obj.get("cwd") or obj.get("directory")) and not cwd:
            cwd = str(obj.get("cwd") or obj.get("directory"))
        otype = str(obj.get("type") or "").lower()
        role, content, container = _extract_role_and_content(obj)

        if container.get("model") or obj.get("model"):
            model = str(container.get("model") or obj.get("model"))
        usage = container.get("usage") or obj.get("usage")
        if isinstance(usage, dict):
            inp = _safe_int(usage.get("input_tokens") or usage.get("prompt_tokens") or usage.get("input"))
            cached = _safe_int(usage.get("cache_read_input_tokens") or usage.get("cached_tokens"))
            outp = _safe_int(usage.get("output_tokens") or usage.get("completion_tokens") or usage.get("output"))
            if inp or outp:
                has_tokens = True
                total_in += inp
                total_cached += cached
                total_out += outp

        if otype == "system" and str(obj.get("subtype") or "") in ("turn_duration", "stop_hook_summary"):
            lifecycle = "succeeded"
            activity = "idle"
            continue
        if otype == "system" and str(obj.get("subtype") or "") == "status":
            st = str(obj.get("status") or "").lower()
            if st in ("requesting", "compacting", "thinking", "working"):
                lifecycle = "running"
                activity = "compacting" if st == "compacting" else "thinking"
                if st == "compacting":
                    latest_step = "正在压缩上下文…"
            continue
        if otype == "command_lifecycle":
            st = str(obj.get("state") or "").lower()
            if st == "completed":
                if lifecycle != "failed":
                    lifecycle = "succeeded" if reply_preview else "idle"
                activity = "idle"
            elif st in ("queued", "started", "running"):
                lifecycle = "running"
                activity = "thinking"
            continue
        if otype == "result":
            sr = str(obj.get("stop_reason") or obj.get("finish_reason") or "").lower()
            res_sub = str(obj.get("subtype") or "").lower()
            api_err = obj.get("api_error_status")
            if adapter.is_aborted_result(obj):
                lifecycle = "interrupted"
                activity = "idle"
                latest_step = "任务已中断"
                continue
            is_err = bool(obj.get("is_error")) or ("error" in res_sub) or (api_err not in (None, "", 0, False))
            if is_err:
                lifecycle = "failed"
                activity = "idle"
                err_txt = _clean_line(str(obj.get("result") or obj.get("error") or api_err or "Execution failed"), 120)
                if err_txt:
                    latest_step = err_txt
                    if not reply_preview:
                        reply_preview = err_txt
            elif sr in ("end_turn", "stop", "stop_sequence", "max_tokens") or res_sub == "success":
                lifecycle = "succeeded" if reply_preview else "idle"
                activity = "idle"
            continue
        if otype == "acp-terminal-state":
            lifecycle = "succeeded" if reply_preview else "idle"
            activity = "idle"
            continue

        # Internal reasoning / tool round-trips are *activity*, never completion.
        # Several agents (WorkBuddy/CodeBuddy/Kimi...) emit `function_call`,
        # `function_call_result` and `reasoning` between assistant text blocks;
        # treating them as visible means a live turn keeps showing "running"
        # instead of flipping to "succeeded" on the first text block.
        if otype in (
            "tool_call", "tool_use", "exec_command_begin",
            "function_call", "custom_tool_call",
            "function_call_result", "custom_tool_call_output", "tool_result",
            "reasoning", "thinking",
        ):
            tname = str(obj.get("name") or obj.get("tool") or obj.get("function") or "tool")
            act = _classify_tool_activity(tname)
            lifecycle = "waiting_answer" if act == "waiting_answer" else "running"
            activity = act
            if otype in ("reasoning", "thinking"):
                activity = "thinking"
                latest_step = "正在思考…"
            else:
                latest_step = _clean_line(f"调用 {tname}", 80)
            continue

        if role in ("user", "human", "user_message"):
            if adapter.is_internal_user_event(obj, container):
                continue
            is_tool_result = isinstance(content, list) and bool(content) and all(
                isinstance(b, dict) and str(b.get("type") or "").lower() in ("tool_result", "toolresult")
                for b in content
                if isinstance(b, dict)
            )
            if not is_tool_result:
                txt = _user_prompt_from_content(content)
                if txt and adapter.is_interrupt_user_text(txt):
                    lifecycle = "interrupted"
                    activity = "idle"
                    latest_step = "任务已中断"
                elif txt and not _is_generated_user_event(obj, container):
                    cleaned_u = adapter.clean_user_text(txt)
                    if cleaned_u:
                        latest_prompt = cleaned_u
                        turn_started_at = ts or last_event_epoch
                        lifecycle = "running"
                        activity = "thinking"
                        latest_step = "正在思考回复…"
            else:
                lifecycle = "running"
                activity = "thinking"
                latest_step = "正在处理工具结果…"
        elif role in ("assistant", "model", "agent"):
            raw_txt, tool_name, tool_sum = _extract_blocks_text(content, max_len=4000)
            txt = _clean_line(raw_txt, 120)
            stop_reason = str(container.get("stop_reason") or container.get("finish_reason") or "").lower()
            if tool_name or stop_reason in ("tool_use", "tool_calls"):
                act = _classify_tool_activity(tool_name)
                if tool_name.strip().lower() in ("askuserquestion", "ask_user_question", "ask_question"):
                    act = "waiting_answer"
                lifecycle = "waiting_answer" if act == "waiting_answer" else "running"
                activity = act
                latest_step = "等待你选择回复…" if act == "waiting_answer" else (tool_sum or "正在执行工具…")
            elif txt:
                reply_preview = txt
                reply_raw = raw_txt
                latest_step = txt
                # Only an EXPLICIT stop signal marks the turn as done. An empty
                # stop_reason is common for agents (WorkBuddy/CodeBuddy...) that
                # stream several text blocks across one turn with tool calls in
                # between: the first text block must stay "running", otherwise
                # the phone App flips the task to "已完成" while the agent is
                # still working. Termination is driven by explicit stop reasons,
                # acp-terminal-state / system turn_duration above, or the stale
                # fallback below.
                if stop_reason in ("end_turn", "stop", "stop_sequence", "max_tokens"):
                    lifecycle = "succeeded"
                    activity = "idle"
                else:
                    lifecycle = "running"
                    activity = "thinking"

    if lifecycle == "running" and (now_epoch - mtime) > RUNNING_STALE_SEC:
        lifecycle = "succeeded" if reply_preview else "idle"
        activity = "idle"

    tok_usage = (
        {"input": total_in, "cached": total_cached, "output": total_out, "total": total_in + total_out}
        if has_tokens
        else None
    )
    meta = (db_meta or {}).get(session_id) or (db_meta or {}).get(path.parent.name)
    if meta:
        if meta.get("deleted"):
            return None
        if meta.get("canonical_id"):
            session_id = str(meta["canonical_id"])
        if meta.get("cwd") and (not cwd or meta.get("prefer_meta_cwd")):
            cwd = meta["cwd"]
        if not model and meta.get("model"):
            model = meta["model"]

    fallback_proj = (
        path.parent.name
        if path.name != "audit.jsonl"
        and path.parent
        and path.parent.name not in ("sessions", "session-state", "projects", "chats", "cli")
        else AGENT_SPECS[agent_id]["name"]
    )
    # Project grouping mirrors WorkBuddy desktop exactly: only real spaces
    # (from the DB) become groups. Sessions with no space — including scheduled
    # automation runs under ~/.workbuddy/automation-* — stay "未归类对话"; the
    # timestamp-like cwd basename is normalized to UNGROUPED by
    # _normalize_project_name. We deliberately do NOT invent groups the user
    # never created on the desktop.
    raw_proj = (meta.get("space") if meta and meta.get("space") else _project_from_cwd(cwd, fallback_proj))
    title_override = meta.get("title", "") if meta else ""
    first_clean = _clean_line(_strip_system_reminders(first_prompt), 120) if first_prompt else ""
    return _make_record(
        session_id=session_id,
        agent_id=agent_id,
        project=raw_proj,
        title_override=title_override,
        prompt=latest_prompt or first_clean,
        latest_step=latest_step,
        reply_preview=reply_preview,
        reply_raw=reply_raw,
        lifecycle=lifecycle,
        activity=activity,
        model=model,
        token_usage=tok_usage,
        started_at=turn_started_at or started_at,
        updated_at=max(mtime, last_event_epoch),
        now_epoch=now_epoch,
        cwd=cwd,
    )


def _default_agent_roots(home: Path) -> dict[str, list[Path]]:
    app_data = (
        Path(os.environ.get("APPDATA") or str(home / "AppData" / "Roaming"))
        if sys.platform == "win32"
        else (home / "Library" / "Application Support" if sys.platform == "darwin" else home / ".config")
    )
    local_share = (
        Path(os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local"))
        if sys.platform == "win32"
        else home / ".local" / "share"
    )
    cx_home = _resolve_dir_safe(Path(os.environ["CODEX_HOME"]) if os.environ.get("CODEX_HOME") else home / ".codex")
    ag_brain = _resolve_dir_safe(Path(os.environ["ANTIGRAVITY_BRAIN_DIR"]) if os.environ.get("ANTIGRAVITY_BRAIN_DIR") else home / ".gemini" / "antigravity" / "brain")
    cl_home = _resolve_dir_safe(Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else home / ".claude")

    codex_roots = [cx_home / "sessions"]
    alt_codex_sessions = app_data / "Codex" / "sessions"
    if alt_codex_sessions.is_dir() and alt_codex_sessions not in codex_roots:
        codex_roots.append(alt_codex_sessions)

    claude_desktop_bases: list[Path] = []
    for cand_base in (
        app_data,
        home / "Library" / "Application Support",
        home / ".config",
        home / "AppData" / "Roaming",
    ):
        if cand_base not in claude_desktop_bases:
            claude_desktop_bases.append(cand_base)
    claude_desktop_roots: list[Path] = []
    for base_d in claude_desktop_bases:
        for app_dir in ("Claude", "Claude-3p"):
            for sub in ("local-agent-mode-sessions", "claude-code-sessions", "claude_code_sessions", "sessions"):
                claude_desktop_roots.append(base_d / app_dir / sub)

    return {
        "codex": codex_roots,
        "antigravity": [ag_brain],
        "claude": [cl_home / "projects"],
        "claude-desktop": claude_desktop_roots,
        "gemini": [home / ".gemini" / "tmp", home / ".gemini" / "sessions", home / ".gemini" / "chats"],
        "grokbuild": [home / ".grok" / "sessions", home / ".grokbuild" / "sessions"],
        "opencode": [local_share / "opencode", home / ".opencode"],
        "openclaw": [home / ".openclaw" / "agents", home / ".openclaw" / "sessions"],
        "hermes": [home / ".hermes"],
        "pi": [home / ".pi" / "agent" / "sessions", home / ".pi" / "sessions"],
        "mcode": [home / ".mcode" / "projects", home / ".mcode" / "sessions"],
        "kimi": [home / ".kimi" / "sessions", home / ".kimi" / "projects"],
        "dsh": [
            home / ".dsh" / "storages" / "session_projcache" / "sessions",
            home / ".dsh" / "projects",
            home / ".dsh" / "sessions",
        ],
        "omp": [home / ".omp" / "agent" / "sessions", home / ".omp" / "sessions"],
        "copilot": [home / ".copilot" / "session-state", home / ".copilot" / "sessions"],
        "workbuddy": [
            home / ".workbuddy" / "projects",
            home / ".workbuddy" / "sessions",
            app_data / "WorkBuddy" / "sessions",
        ],
        "workbuddy-ai": [
            home / ".workbuddy-ai" / "projects",
            home / ".workbuddy-ai" / "sessions",
            app_data / "WorkBuddy AI" / "sessions",
        ],
        "codebuddy": [
            home / ".codebuddy" / "projects",
            home / ".codebuddy" / "sessions",
            app_data / "CodeBuddy" / "sessions",
        ],
        "zcode": [
            home / ".zcode" / "projects",
            home / ".zcode" / "sessions",
            home / ".zcode" / "cli" / "sessions",
            app_data / "ZCode" / "sessions",
        ],
    }


def _lifecycle_sort_key(item: dict[str, Any]) -> tuple[int, float]:
    lc = str(item.get("lifecycle") or "idle")
    rank = {
        "waiting_approval": 0,
        "waiting_answer": 1,
        "running": 2,
        "succeeded": 3,
        "interrupted": 3,
        "failed": 3,
        "idle": 3,
    }.get(lc, 3)
    return (rank, -float(item.get("updated_at_epoch") or 0))


def collect_local_sessions(
    *,
    codex_dir: Path | None = None,
    antigravity_dir: Path | None = None,
    claude_dir: Path | None = None,
    agent_dirs: dict[str, list[Path] | Path] | None = None,
    now_epoch: float | None = None,
    limit: int = 120,
    desktop_only: bool = False,
) -> dict[str, Any]:
    """Collect active and recent sessions across all 18 supported coding agents."""
    now = float(now_epoch if now_epoch is not None else time.time())
    roots = _default_agent_roots(Path.home())

    # Backwards-compatible explicit overrides for tests
    if codex_dir is not None:
        roots["codex"] = [codex_dir]
    if antigravity_dir is not None:
        roots["antigravity"] = [antigravity_dir]
    if claude_dir is not None:
        roots["claude"] = [claude_dir]
    if agent_dirs:
        for aid, val in agent_dirs.items():
            roots[aid] = [val] if isinstance(val, Path) else list(val)

    sessions: list[dict[str, Any]] = []
    agent_projects: dict[str, list[dict[str, Any]]] = {}

    for aid, spec in AGENT_SPECS.items():
        agent_roots = roots.get(aid, [])
        parser = spec["parser"]

        if parser == "codex":
            codex_names: dict[str, str] = {}
            codex_proj_meta: dict[str, Any] = {
                "projects_by_id": {},
                "root_to_proj": [],
                "thread_to_proj": {},
                "projectless_ids": set(),
            }
            for r in agent_roots:
                codex_names.update(_load_codex_thread_names(r))
                pm = _load_codex_project_meta(r)
                codex_proj_meta["projects_by_id"].update(pm["projects_by_id"])
                codex_proj_meta["thread_to_proj"].update(pm["thread_to_proj"])
                codex_proj_meta["projectless_ids"].update(pm.get("projectless_ids") or set())
                if pm["root_to_proj"]:
                    merged_roots = dict(codex_proj_meta["root_to_proj"])
                    for rp, pn in pm["root_to_proj"]:
                        merged_roots[rp] = pn
                    codex_proj_meta["root_to_proj"] = sorted(
                        merged_roots.items(), key=lambda kv: len(kv[0]), reverse=True
                    )
            cx_count = 0
            cx_seen_ids: set[str] = set()
            cx_by_proj: dict[str, int] = {}
            for p in _scan_recent_files(agent_roots, ("*.jsonl",), now, limit=MAX_FILES_PER_AGENT * 6):
                rec = _parse_codex_file(p, now, thread_names=codex_names, project_meta=codex_proj_meta)
                if rec:
                    sessions.append(rec)
                    rid = str(rec.get("id") or "")
                    cx_seen_ids.add(rid.split(":", 1)[-1] if ":" in rid else rid)
                    pr = str(rec.get("project") or "")
                    if pr:
                        cx_by_proj[pr] = cx_by_proj.get(pr, 0) + 1
                    cx_count += 1
                    if cx_count >= MAX_FILES_PER_AGENT:
                        break
            for r in agent_roots:
                extra = _collect_codex_state_sessions(
                    r, now, cx_seen_ids, cx_by_proj, codex_names, codex_proj_meta
                )
                sessions.extend(extra)

        elif parser == "antigravity":
            ag_db_meta: dict[str, dict[str, Any]] = {}
            ag_candidates: list[tuple[float, str, Path]] = []
            for ag_root in agent_roots:
                if not ag_root.is_dir():
                    continue
                ag_db_meta.update(_load_ag_db_metadata(ag_root))
                try:
                    for d in ag_root.iterdir():
                        if not d.is_dir() or d.name.startswith("."):
                            continue
                        tr = d / ".system_generated" / "logs" / "transcript.jsonl"
                        try:
                            if tr.is_file():
                                mt = tr.stat().st_mtime
                                meta = ag_db_meta.get(d.name)
                                in_db_active = (
                                    meta is not None
                                    and not meta.get("is_child")
                                    and not meta.get("is_archived")
                                )
                                if in_db_active or (now - mt) <= MAX_AGE_SECONDS:
                                    ag_candidates.append((mt, d.name, tr))
                        except OSError:
                            continue
                except OSError:
                    continue
            ag_candidates.sort(key=lambda x: x[0], reverse=True)
            ag_limit = MAX_ANTIGRAVITY_ACTIVE_SESSIONS
            ag_count = 0
            for _, cid, tr in ag_candidates[: max(MAX_FILES_PER_AGENT * 6, ag_limit * 2)]:
                rec = _parse_antigravity_transcript(cid, tr, now, db_meta=ag_db_meta)
                if rec:
                    sessions.append(rec)
                    ag_count += 1
                    if ag_count >= ag_limit:
                        break

        elif parser == "hermes":
            hermes_found: list[dict[str, Any]] = []
            for hroot in agent_roots:
                hermes_found.extend(_collect_hermes_db(hroot / "state.db", now))
                for p in _scan_recent_files([hroot / "sessions"], ("*.jsonl",), now):
                    rec = _parse_generic_jsonl("hermes", p, now)
                    if rec:
                        hermes_found.append(rec)
            sessions.extend(hermes_found[:MAX_FILES_PER_AGENT])

        elif parser == "pi":
            for p in _scan_recent_files(agent_roots, ("*.jsonl",), now):
                rec = _parse_pi_file(aid, p, now)
                if rec:
                    sessions.append(rec)

        elif parser == "gemini":
            for p in _scan_recent_files(agent_roots, ("*.json", "*.jsonl"), now):
                rec = _parse_gemini_json(p, now) if p.suffix == ".json" else _parse_generic_jsonl("gemini", p, now)
                if rec:
                    sessions.append(rec)

        elif parser == "opencode":
            sessions.extend(_collect_opencode(agent_roots, now))
            oc_projs = collect_opencode_projects(agent_roots)
            if oc_projs:
                agent_projects["opencode"] = oc_projs

        elif aid == "dsh":
            sessions.extend(_collect_dsh_sessions(agent_roots, now))

        else:
            # claude + generic_jsonl (claude-desktop, grokbuild, openclaw, mcode, kimi, copilot, workbuddy, codebuddy, zcode)
            wb_meta = (
                _load_workbuddy_db_meta(agent_roots)
                if aid in ("workbuddy", "workbuddy-ai")
                else (_load_claude_desktop_meta(agent_roots) if aid == "claude-desktop" else None)
            )
            for p in _scan_recent_files(agent_roots, ("*.jsonl",), now):
                rec = _parse_generic_jsonl(aid, p, now, db_meta=wb_meta)
                if not rec:
                    continue
                # 后台定时任务不是用户真实聊天，不进会话列表（磁盘数据保留）。
                if aid in ("workbuddy", "workbuddy-ai") and _is_background_automation_session(rec, wb_meta):
                    continue
                sessions.append(rec)

    if desktop_only:
        sessions = [s for s in sessions if s.get("is_desktop")]

    sessions.sort(key=_lifecycle_sort_key)
    deduped: list[dict[str, Any]] = []
    seen_session_ids: set[str] = set()
    for s in sessions:
        sid = str(s.get("id") or "")
        if sid and sid in seen_session_ids:
            continue
        if sid:
            seen_session_ids.add(sid)
        deduped.append(s)
    sessions = deduped[: max(1, int(limit))]

    by_agent: dict[str, dict[str, int]] = {
        aid: {"total": 0, "running": 0, "waiting": 0}
        for aid in SUPPORTED_SESSION_AGENTS
    }
    running_total = 0
    waiting_total = 0
    succeeded_total = 0
    for s in sessions:
        aid = s["agent"]
        bucket = by_agent.setdefault(aid, {"total": 0, "running": 0, "waiting": 0})
        bucket["total"] += 1
        lc = s["lifecycle"]
        if lc == "running":
            bucket["running"] += 1
            running_total += 1
        elif lc in ("waiting_approval", "waiting_answer"):
            bucket["waiting"] += 1
            waiting_total += 1
        elif lc == "succeeded":
            succeeded_total += 1

    return {
        "ok": True,
        "updated_at_epoch": int(now),
        "supported_agents": list(SUPPORTED_SESSION_AGENTS),
        "summary": {
            "total": len(sessions),
            "running": running_total,
            "waiting": waiting_total,
            "succeeded": succeeded_total,
            "finished": max(0, len(sessions) - running_total - waiting_total),
            "by_agent": by_agent,
        },
        "sessions": sessions,
        "agent_projects": agent_projects,
    }


def _extract_text_blocks(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str) and item.strip():
                parts.append(item.strip())
            elif isinstance(item, dict):
                itype = str(item.get("type") or "").lower()
                if itype in ("thinking", "reasoning", "tool_use", "tool_result", "function_call"):
                    continue
                txt = item.get("text") or item.get("output_text") or item.get("input_text") or item.get("content")
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt.strip())
        return "\n\n".join(parts).strip()
    return ""


def _user_prompt_from_content(content: Any) -> str:
    """Extract the real user prompt from a message content value, before truncation.

    Handles WorkBuddy-style ``[{type: input_text, text: <huge context><user_query>...}]``
    where the actual query is buried after thousands of chars of system reminders.
    """
    full = _extract_text_blocks(content)
    if not full:
        return ""
    query = _extract_user_query(full)
    return _clean_line(query, 140)


from adapters import get_adapter as _get_agent_adapter  # noqa: E402

# Full multi-turn reply reader extracted to host/reply_reader.py (re-exported for compatibility)
from reply_reader import (  # noqa: E402, F401
    FULL_TURNS_MAX_WINDOW_BYTES,
    FULL_TURNS_MIN_WINDOW_BYTES,
    _read_antigravity_full_turns,
    _read_codex_full_turns,
    _read_codex_history_db_turns,
    _read_generic_jsonl_full_turns,
    _read_hermes_full_turns,
    _read_tail_lines,
    _read_turns_with_growing_window,
    get_session_full_reply,
)
