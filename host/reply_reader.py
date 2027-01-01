"""On-demand full multi-turn reply reader for all supported Agents."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from adapters import get_adapter as _get_agent_adapter


def _sm_attr(name: str):
    """Lazy lookup into session_monitor to break the circular import with reply_reader."""
    import session_monitor as _sm
    return getattr(_sm, name)


def _clean_uploaded_files_xml(*args: Any, **kwargs: Any) -> Any:
    return _sm_attr("_clean_uploaded_files_xml")(*args, **kwargs)


def _conversation_request_id(*args: Any, **kwargs: Any) -> Any:
    return _sm_attr("_conversation_request_id")(*args, **kwargs)


def _strip_system_reminders(*args: Any, **kwargs: Any) -> Any:
    return _sm_attr("_strip_system_reminders")(*args, **kwargs)


def _default_agent_roots(*args: Any, **kwargs: Any) -> Any:
    return _sm_attr("_default_agent_roots")(*args, **kwargs)


def _extract_text_blocks(*args: Any, **kwargs: Any) -> Any:
    return _sm_attr("_extract_text_blocks")(*args, **kwargs)


def _extract_user_query(*args: Any, **kwargs: Any) -> Any:
    return _sm_attr("_extract_user_query")(*args, **kwargs)


def _is_codex_internal_prompt(*args: Any, **kwargs: Any) -> Any:
    return _sm_attr("_is_codex_internal_prompt")(*args, **kwargs)


def _is_generated_user_event(*args: Any, **kwargs: Any) -> Any:
    return _sm_attr("_is_generated_user_event")(*args, **kwargs)


def _is_internal_context_message(*args: Any, **kwargs: Any) -> Any:
    return _sm_attr("_is_internal_context_message")(*args, **kwargs)


def _parse_iso_epoch(*args: Any, **kwargs: Any) -> Any:
    return _sm_attr("_parse_iso_epoch")(*args, **kwargs)


def _read_tail_lines(path: Path, max_bytes: int = 512 * 1024) -> list[str]:
    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                raw = f.read()
                nl = raw.find(b"\n")
                if nl >= 0:
                    raw = raw[nl + 1:]
            else:
                raw = f.read()
        return raw.decode("utf-8", errors="ignore").splitlines()
    except OSError:
        return []


FULL_TURNS_MIN_WINDOW_BYTES = 512 * 1024
FULL_TURNS_MAX_WINDOW_BYTES = 48 * 1024 * 1024


def _read_turns_with_growing_window(
    path: Path,
    parse_lines,
    want_messages: int,
    first_window: int = FULL_TURNS_MIN_WINDOW_BYTES,
) -> tuple[list[dict[str, str]], bool]:
    """Parse a session log from the tail, growing the window until enough messages exist.

    Session logs are append-only and a single turn can span hundreds of KB (WorkBuddy
    injects ~15k chars of context into every user message, plus tool results). A fixed
    tail window therefore only ever sees the last few turns, which made the phone
    report ``has_more=False`` and silently refuse to load earlier rounds.

    Returns ``(turns, has_earlier)`` where ``has_earlier`` means the file still has
    unread content before the current window.
    """
    try:
        size = path.stat().st_size
    except OSError:
        return [], False
    window = max(first_window, FULL_TURNS_MIN_WINDOW_BYTES)
    turns: list[dict[str, str]] = []
    while True:
        turns = parse_lines(_read_tail_lines(path, window))
        if window >= size:
            return turns, False
        if want_messages > 0 and len(turns) >= want_messages:
            return turns, True
        if want_messages <= 0:
            return turns, True
        window = min(window * 4, FULL_TURNS_MAX_WINDOW_BYTES)
        if window >= FULL_TURNS_MAX_WINDOW_BYTES:
            return parse_lines(_read_tail_lines(path, window)), size > window



def _extract_obj_epoch(obj: dict[str, Any], extra: dict[str, Any] | None = None) -> float | None:
    for src in (obj, extra):
        if not isinstance(src, dict):
            continue
        for key in ("timestamp", "created_at", "createdAt", "ts", "time"):
            val = src.get(key)
            if val is None or val == "":
                continue
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                num = float(val)
                if num > 1e12:
                    num /= 1000.0
                if num > 1e9:
                    return num
                continue
            ep = _parse_iso_epoch(val)
            if ep is not None:
                return ep
    return None


_IMAGE_EXT_RE = re.compile(r"\.(?:png|jpe?g|webp|gif|bmp|svg)(?:[?#].*)?$", re.IGNORECASE)
_LOCAL_IMG_LINE_RE = re.compile(
    r"(?:^|[\s\-•:])((?:file://)?(?:/[^\s<>\"'()]+|[A-Za-z]:[\\/][^\s<>\"'()]+)\.(?:png|jpe?g|webp|gif|bmp))",
    re.IGNORECASE,
)
_MAX_INLINE_DATA_URI_CHARS = 1_500_000


def _normalize_image_src(raw: str) -> str:
    s = str(raw or "").strip().strip('"').strip("'")
    if not s:
        return ""
    low = s.lower()
    if low.startswith("data:image/"):
        return s if len(s) <= _MAX_INLINE_DATA_URI_CHARS else ""
    if low.startswith(("http://", "https://")):
        return s
    if low.startswith("file://"):
        # Strip file:// prefix (file:///Users/... -> /Users/..., file:///C:/... -> C:/...)
        p = s[7:]
        if len(p) >= 3 and p[0] == "/" and p[2] == ":" and p[1].isalpha():
            p = p[1:]
        return p if _IMAGE_EXT_RE.search(p) else ""
    if (s.startswith("/") or (len(s) >= 3 and s[1] == ":" and s[0].isalpha())) and _IMAGE_EXT_RE.search(s):
        return s
    return ""


def _extract_presented_file_links(content_val: Any) -> list[str]:
    """Extract Claude Desktop `mcp__cowork__present_files` tool calls as clickable markdown file links."""
    if not isinstance(content_val, list):
        return []
    links: list[str] = []
    seen: set[str] = set()
    for blk in content_val:
        if not isinstance(blk, dict) or blk.get("type") != "tool_use":
            continue
        name = str(blk.get("name") or "")
        if not name.endswith("present_files"):
            continue
        inp = blk.get("input")
        files = inp.get("files") if isinstance(inp, dict) else None
        if not isinstance(files, list):
            continue
        for item in files:
            fp = ""
            if isinstance(item, dict):
                fp = str(item.get("file_path") or item.get("path") or "").strip()
            elif isinstance(item, str):
                fp = item.strip()
            if not fp or fp in seen:
                continue
            seen.add(fp)
            label = Path(fp).name or fp
            uri = fp if fp.lower().startswith("file://") else f"file://{fp}"
            ext = Path(fp).suffix.lower()
            # Angle-bracket markdown link keeps spaces in paths like "Application Support" intact
            if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
                links.append(f"![{label}](<{uri}>)")
            else:
                links.append(f"📄 [{label}](<{uri}>)")
    return links


def _extract_image_refs(content: Any) -> list[dict[str, str]]:
    """Extract image references from structured JSONL message content or attachment text."""
    found: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(raw_src: str, alt: str = "") -> None:
        src = _normalize_image_src(raw_src)
        if not src or src in seen:
            return
        seen.add(src)
        found.append({"src": src, "alt": str(alt or "").strip()[:80]})

    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            itype = str(item.get("type") or "").lower()
            if itype in ("input_image", "image", "image_url", "output_image", "localimage"):
                u = item.get("image_url") or item.get("url") or item.get("path") or item.get("file_path") or item.get("local_path")
                if isinstance(u, dict):
                    u = u.get("url") or u.get("path") or ""
                if isinstance(u, str):
                    _add(u, item.get("alt") or item.get("name") or "")
                elif isinstance(item.get("source"), dict):
                    src_obj = item["source"]
                    if src_obj.get("type") == "base64" and src_obj.get("data"):
                        mt = src_obj.get("media_type") or "image/png"
                        _add(f"data:{mt};base64,{src_obj['data']}", item.get("alt") or "")
                    elif src_obj.get("url"):
                        _add(str(src_obj["url"]), item.get("alt") or "")
    elif isinstance(content, str) and ("参考附件" in content or "uploaded" in content.lower() or "/uploads/" in content):
        for m in _LOCAL_IMG_LINE_RE.finditer(content):
            _add(m.group(1))
    return found


_ATTACH_BLOCK_HEADER_RE = re.compile(
    r"(?:^|\n{1,2})参考附件路径[：:][ \t]*\n((?:[ \t]*-[ \t]+[^\n]+\n?)+)"
    r"|(?:^|\n{1,2}|[ \t]+)参考附件路径[：:][ \t]*(-[ \t]+(?:[A-Za-z]:[\\/]|/)[^\n]+)",
    re.MULTILINE,
)


def _hydrate_user_attachment_images(turns: list[dict[str, Any]]) -> None:
    """Convert VoPort '参考附件路径：' image bullets in user turns into real inline image thumbnails
    and strip the raw image paths from visible prose (keeping non-image files intact)."""
    for turn in turns:
        if not isinstance(turn, dict) or turn.get("role") != "user":
            continue
        txt = str(turn.get("text") or "")
        if "参考附件路径" not in txt:
            continue

        extracted: list[dict[str, str]] = []

        def _replace_block(m: re.Match[str]) -> str:
            block_raw = m.group(1) or m.group(2) or ""
            block_lines = block_raw.splitlines()
            kept_lines: list[str] = []
            for raw_line in block_lines:
                line = raw_line.strip()
                if not line:
                    continue
                item_path = re.sub(r"^-\s+", "", line).strip()
                norm_img = _normalize_image_src(item_path)
                if norm_img:
                    # Extract basename across both POSIX '/' and Windows '\' separators.
                    alt = (norm_img.replace("\\", "/").rsplit("/", 1)[-1])[:80] if not norm_img.startswith("data:") else ""
                    extracted.append({"src": norm_img, "alt": alt})
                else:
                    kept_lines.append(raw_line)
            if kept_lines:
                return "\n\n参考附件路径：\n" + "\n".join(kept_lines)
            return ""

        new_txt = _ATTACH_BLOCK_HEADER_RE.sub(_replace_block, txt).strip()
        if extracted:
            _merge_images(turn, extracted)
            turn["text"] = new_txt


def _merge_images(target: dict[str, Any], incoming: list[dict[str, str]]) -> None:
    if not incoming:
        return
    cur: list[dict[str, str]] = list(target.get("images") or [])
    seen = {it.get("src", "") for it in cur}
    for it in incoming:
        src = it.get("src", "")
        if src and src not in seen:
            seen.add(src)
            cur.append(it)
    if cur:
        target["images"] = cur


def _trim_turns(turns: list[dict[str, Any]], max_turns: int = 3, max_chars: int = 48000) -> tuple[list[dict[str, Any]], str, bool, bool]:
    if not turns:
        return [], "", False, False
    # Compute per-assistant-turn duration from the preceding user message timestamp (before slicing)
    last_user_ts: float | None = None
    enriched: list[dict[str, Any]] = []
    for t in turns:
        item = dict(t)
        role = item.get("role", "assistant")
        ts = item.get("ts")
        if role == "user":
            if isinstance(ts, (int, float)):
                last_user_ts = float(ts)
        else:
            dur: float | None = None
            if isinstance(ts, (int, float)) and last_user_ts is not None and ts > last_user_ts:
                dur = float(ts) - last_user_ts
            elif isinstance(ts, (int, float)) and isinstance(item.get("start_ts"), (int, float)) and ts > float(item["start_ts"]):
                dur = float(ts) - float(item["start_ts"])
            if dur is not None and 0.5 <= dur < 86400.0:
                item["duration_sec"] = max(1, int(round(dur)))
        enriched.append(item)

    take = max(1, max_turns) * 2
    has_more = len(enriched) > take
    sliced = enriched[-take:]
    truncated = False
    out: list[dict[str, Any]] = []
    for t in sliced:
        txt = (t.get("text") or "").strip()
        imgs = [it for it in (t.get("images") or []) if isinstance(it, dict) and it.get("src")]
        if not txt and not imgs:
            continue
        if len(txt) > max_chars:
            txt = txt[:max_chars].rstrip() + "\n\n…（内容过长已截断）"
            truncated = True
        row: dict[str, Any] = {"role": t.get("role", "assistant"), "text": txt}
        if imgs:
            row["images"] = imgs[:12]
        if isinstance(t.get("ts"), (int, float)) and t["ts"] > 0:
            row["ts"] = int(round(float(t["ts"])))
        if isinstance(t.get("duration_sec"), int) and t["duration_sec"] > 0:
            row["duration_sec"] = t["duration_sec"]
        out.append(row)
    full_reply = ""
    for item in reversed(out):
        if item["role"] == "assistant":
            full_reply = item["text"]
            break
    return out, full_reply, truncated, has_more


def _resolve_codex_home_dir(home: Path) -> Path:
    from adapters.base import resolve_dir_safe

    env_home = (os.environ.get("CODEX_HOME") or "").strip()
    if env_home and home == Path.home():
        return resolve_dir_safe(Path(env_home).expanduser())
    return resolve_dir_safe(home / ".codex")


def _resolve_antigravity_brain_dir(home: Path) -> Path:
    from adapters.base import resolve_dir_safe

    env_brain = (os.environ.get("ANTIGRAVITY_BRAIN_DIR") or "").strip()
    if env_brain and home == Path.home():
        return resolve_dir_safe(Path(env_brain).expanduser()).resolve()
    return resolve_dir_safe(home / ".gemini" / "antigravity" / "brain").resolve()


def _read_codex_history_db_turns(raw_sid: str, home: Path) -> list[dict[str, str]]:
    """Fallback reader for Codex threads whose .jsonl rollout was pruned, using thread_history_1.sqlite."""
    db_path = _resolve_codex_home_dir(home) / "thread_history_1.sqlite"
    if not db_path.is_file() or not raw_sid:
        return []
    conn = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.5)
        rows = conn.execute(
            """
            SELECT item_type, item_json
            FROM thread_items
            WHERE thread_id = ? AND item_type IN ('userMessage', 'agentMessage')
            ORDER BY rollout_ordinal ASC
            """,
            (raw_sid,),
        ).fetchall()
    except Exception:
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    turns: list[dict[str, str]] = []
    for itype, raw_json in rows:
        try:
            obj = json.loads(raw_json) if isinstance(raw_json, str) else {}
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        if itype == "userMessage":
            txt = _extract_text_blocks(obj.get("content"))
            if not txt or _is_codex_internal_prompt(txt):
                continue
            cleaned = _get_agent_adapter("codex").clean_user_text(txt)
            if not cleaned:
                continue
            txt = cleaned
            role = "user"
        elif itype == "agentMessage":
            txt = _get_agent_adapter("codex").clean_assistant_text(str(obj.get("text") or ""))
            if not txt:
                continue
            role = "assistant"
        else:
            continue
        if turns and turns[-1]["role"] == role:
            turns[-1]["text"] += "\n\n" + txt
        else:
            turns.append({"role": role, "text": txt})
    return turns


def _read_codex_full_turns(raw_sid: str, home: Path, want_messages: int = 0) -> tuple[list[dict[str, str]], bool]:
    root = _resolve_codex_home_dir(home) / "sessions"
    target_file: Path | None = None
    if root.is_dir():
        try:
            for p in root.rglob(f"*{raw_sid}*.jsonl"):
                if p.is_file():
                    target_file = p
                    break
        except OSError:
            target_file = None
    if not target_file:
        return _read_codex_history_db_turns(raw_sid, home), False

    def _parse(lines: list[str]) -> list[dict[str, Any]]:
        parsed: list[dict[str, Any]] = []
        pending_assistant_imgs: list[dict[str, str]] = []
        last_task_complete_msg = ""
        last_task_complete_ts: float | None = None
        for line in lines:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            otype = obj.get("type")
            payload = obj.get("payload") or {}
            if not isinstance(payload, dict):
                continue
            ts = _extract_obj_epoch(obj, payload)
            if otype == "response_item" and payload.get("type") == "message":
                role = str(payload.get("role") or "").lower()
                if role not in ("user", "assistant"):
                    continue
                raw_content = payload.get("content")
                txt = _extract_text_blocks(raw_content)
                imgs = _extract_image_refs(raw_content)
                if not txt and not imgs:
                    continue
                if role == "user":
                    cleaned = _get_agent_adapter("codex").clean_user_text(txt) if txt else ""
                    if not cleaned and not imgs:
                        continue
                    txt = cleaned
                    pending_assistant_imgs.clear()
                    last_task_complete_msg = ""
                    last_task_complete_ts = None
                else:
                    txt = _get_agent_adapter("codex").clean_assistant_text(txt) if txt else ""
                    if pending_assistant_imgs:
                        imgs = pending_assistant_imgs + imgs
                        pending_assistant_imgs = []
                    if not txt and not imgs:
                        continue
                if parsed and parsed[-1]["role"] == role:
                    if txt:
                        parsed[-1]["text"] = (parsed[-1]["text"] + "\n\n" + txt).strip() if parsed[-1]["text"] else txt
                    _merge_images(parsed[-1], imgs)
                    if ts is not None:
                        parsed[-1]["ts"] = ts
                else:
                    entry: dict[str, Any] = {"role": role, "text": txt}
                    _merge_images(entry, imgs)
                    if ts is not None:
                        entry["ts"] = ts
                        entry["start_ts"] = ts
                    parsed.append(entry)
            elif (
                otype == "response_item"
                and payload.get("type") == "function_call_output"
                and str(payload.get("name") or "").strip().lower() == "automation_run"
            ):
                from adapters.codex import extract_scheduled_task_prompt
                sched_txt = extract_scheduled_task_prompt(str(payload.get("output") or ""))
                if sched_txt:
                    pending_assistant_imgs.clear()
                    last_task_complete_msg = ""
                    last_task_complete_ts = None
                    if not parsed or parsed[-1]["role"] != "user" or parsed[-1]["text"] != sched_txt:
                        entry = {"role": "user", "text": sched_txt}
                        if ts is not None:
                            entry["ts"] = ts
                            entry["start_ts"] = ts
                        parsed.append(entry)
            elif (
                otype == "response_item"
                and payload.get("type") == "function_call_output"
                and str(payload.get("name") or "").strip().lower() == "goal_objective"
            ):
                from adapters.codex import extract_codex_goal_objective
                goal_txt = extract_codex_goal_objective(str(payload.get("output") or ""))
                if goal_txt:
                    # Only emit when the preceding user turn isn't already this /goal message.
                    already_shown = bool(
                        parsed
                        and parsed[-1]["role"] == "user"
                        and str(parsed[-1].get("text") or "").strip() == goal_txt
                    )
                    if not already_shown:
                        pending_assistant_imgs.clear()
                        last_task_complete_msg = ""
                        last_task_complete_ts = None
                        entry = {"role": "user", "text": goal_txt}
                        if ts is not None:
                            entry["ts"] = ts
                            entry["start_ts"] = ts
                        parsed.append(entry)
            elif otype == "event_msg" and payload.get("type") == "item_completed":
                item = payload.get("item")
                if isinstance(item, dict):
                    cand_imgs: list[dict[str, str]] = []
                    saved_p = (
                        item.get("savedPath")
                        or item.get("saved_path")
                        or item.get("imagePath")
                        or item.get("image_path")
                    )
                    if isinstance(saved_p, str):
                        norm = _normalize_image_src(saved_p)
                        if norm:
                            alt = str(item.get("revisedPrompt") or item.get("prompt") or "").strip()[:80]
                            cand_imgs.append({"src": norm, "alt": alt})
                    if isinstance(item.get("images"), list):
                        for im in item["images"]:
                            if isinstance(im, str):
                                norm = _normalize_image_src(im)
                                if norm:
                                    cand_imgs.append({"src": norm, "alt": ""})
                            elif isinstance(im, dict):
                                norm = _normalize_image_src(str(im.get("path") or im.get("savedPath") or im.get("url") or ""))
                                if norm:
                                    cand_imgs.append({"src": norm, "alt": str(im.get("alt") or "")[:80]})
                    if cand_imgs:
                        if parsed and parsed[-1]["role"] == "assistant":
                            _merge_images(parsed[-1], cand_imgs)
                        else:
                            pending_assistant_imgs.extend(cand_imgs)
            elif otype == "event_msg" and payload.get("type") == "task_complete":
                msg = _get_agent_adapter("codex").clean_assistant_text(str(payload.get("last_agent_message") or ""))
                if msg:
                    last_task_complete_msg = msg
                    last_task_complete_ts = ts
            elif otype == "event_msg" and payload.get("type") == "user_message":
                msg = _get_agent_adapter("codex").clean_user_text(str(payload.get("message") or "")) or ""
                if msg:
                    last_task_complete_msg = ""
                    last_task_complete_ts = None
                if msg and (not parsed or parsed[-1]["role"] != "user" or parsed[-1]["text"] != msg):
                    entry = {"role": "user", "text": msg}
                    if ts is not None:
                        entry["ts"] = ts
                    parsed.append(entry)

        if last_task_complete_msg or pending_assistant_imgs:
            if not parsed or parsed[-1]["role"] != "assistant":
                entry = {"role": "assistant", "text": last_task_complete_msg}
                _merge_images(entry, pending_assistant_imgs)
                if last_task_complete_ts is not None:
                    entry["ts"] = last_task_complete_ts
                parsed.append(entry)
            else:
                if last_task_complete_msg and len(last_task_complete_msg) > len(parsed[-1]["text"]):
                    parsed[-1]["text"] = last_task_complete_msg
                    if last_task_complete_ts is not None:
                        parsed[-1]["ts"] = last_task_complete_ts
                _merge_images(parsed[-1], pending_assistant_imgs)
        return parsed

    turns, has_earlier = _read_turns_with_growing_window(target_file, _parse, want_messages, 768 * 1024)
    if not turns:
        return _read_codex_history_db_turns(raw_sid, home), False
    return turns, has_earlier


def _is_safe_session_segment(raw_sid: str) -> bool:
    s = (raw_sid or "").strip()
    if not s or "/" in s or "\\" in s or ".." in s or "\x00" in s:
        return False
    return s not in (".", "..")


def _read_antigravity_full_turns(raw_sid: str, home: Path, want_messages: int = 0) -> tuple[list[dict[str, str]], bool]:
    if not _is_safe_session_segment(raw_sid):
        return [], False
    brain_root = _resolve_antigravity_brain_dir(home)
    brain_dir = (brain_root / raw_sid / ".system_generated" / "logs").resolve()
    try:
        brain_dir.relative_to(brain_root)
    except ValueError:
        return [], False
    candidates = [brain_dir / "transcript_full.jsonl", brain_dir / "transcript.jsonl"]
    target_file = next((p for p in candidates if p.is_file()), None)
    if not target_file:
        return [], False

    def _parse(lines: list[str]) -> list[dict[str, str]]:
        turns: list[dict[str, str]] = []
        for line in lines:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            role_raw = str(obj.get("role") or obj.get("author") or obj.get("type") or "").lower()
            if role_raw in ("user", "human", "user_input"):
                role = "user"
            elif role_raw in ("model", "assistant", "agent", "bot", "planner_response"):
                role = "assistant"
            else:
                continue

            txt = ""
            imgs: list[dict[str, str]] = []
            for k in ("text", "content", "message", "response", "parts"):
                if k in obj and obj[k]:
                    if not txt:
                        txt = _extract_text_blocks(obj[k])
                    imgs.extend(_extract_image_refs(obj[k]))
            if not txt and not imgs:
                continue
            # Delegate Antigravity-specific user wrapper unwrapping to its adapter
            if role == "user":
                cleaned = _get_agent_adapter("antigravity").clean_user_text(txt) if txt else ""
                if not cleaned and not imgs:
                    continue
                txt = cleaned
            ts = _extract_obj_epoch(obj)
            if turns and turns[-1]["role"] == role:
                if txt:
                    turns[-1]["text"] = (turns[-1]["text"] + "\n\n" + txt).strip() if turns[-1]["text"] else txt
                _merge_images(turns[-1], imgs)
                if ts is not None:
                    turns[-1]["ts"] = ts
            else:
                entry: dict[str, Any] = {"role": role, "text": txt}
                _merge_images(entry, imgs)
                if ts is not None:
                    entry["ts"] = ts
                    entry["start_ts"] = ts
                turns.append(entry)
        return turns

    return _read_turns_with_growing_window(target_file, _parse, want_messages, 1024 * 1024)


def _read_generic_jsonl_full_turns(agent_id: str, raw_sid: str, home: Path, want_messages: int = 0) -> tuple[list[dict[str, str]], bool]:
    # Resolve roots from the single source of truth. The old implementation read a
    # non-existent spec["roots"] key, so every generic_jsonl agent (workbuddy,
    # claude-desktop, kimi, copilot, codebuddy, zcode, ...) returned zero turns and
    # the phone only ever showed a single fallback reply.
    root_map = _default_agent_roots(home)
    roots = root_map.get(agent_id) or []
    target_file: Path | None = None
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for p in root.rglob(f"*{raw_sid}*.jsonl"):
                if p.is_file():
                    target_file = p
                    break
            if not target_file and agent_id == "claude-desktop":
                short_id = raw_sid[:8]
                for p in root.rglob("audit.jsonl"):
                    if p.is_file() and p.parent.name in (raw_sid, short_id):
                        target_file = p
                        break
        except OSError:
            continue
        if target_file:
            break
    if not target_file:
        # Last resort: search common session roots directly (covers custom layouts).
        for base in (home / ".workbuddy" / "projects", home / ".workbuddy-ai" / "projects", home / f".{agent_id}"):
            if not base.is_dir():
                continue
            try:
                target_file = next(
                    (p for p in base.rglob(f"*{raw_sid}*.jsonl") if p.is_file()), None
                )
            except OSError:
                target_file = None
            if target_file:
                break
    if not target_file:
        return [], False

    def _parse(lines: list[str]) -> list[dict[str, str]]:
        turns: list[dict[str, str]] = []
        adapter = _get_agent_adapter(agent_id)
        # A system notification makes the agent answer "this is not a new
        # instruction". That reply belongs to the notification, not to any
        # real question, so drop the whole request (same conversationRequestId).
        ignored_requests: set[str] = set()
        for line in lines:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            otype_low = str(obj.get("type") or "").lower()
            if otype_low == "result":
                res_sub = str(obj.get("subtype") or "").lower()
                api_err = obj.get("api_error_status")
                if adapter.is_aborted_result(obj):
                    continue
                if bool(obj.get("is_error")) or ("error" in res_sub) or (api_err not in (None, "", 0, False)):
                    err_txt = str(obj.get("result") or obj.get("error") or (f"API error {api_err}" if api_err not in (None, "", 0, False) else "Execution failed")).strip()
                    if err_txt:
                        ts_err = _extract_obj_epoch(obj, None)
                        err_entry: dict[str, Any] = {"role": "assistant", "text": f"⚠️ {err_txt}"}
                        if ts_err is not None:
                            err_entry["ts"] = ts_err
                            err_entry["start_ts"] = ts_err
                        if obj.get("duration_ms"):
                            err_entry["duration_ms"] = int(obj["duration_ms"])
                        turns.append(err_entry)
                elif turns and turns[-1]["role"] == "assistant" and obj.get("duration_ms"):
                    try:
                        turns[-1]["duration_ms"] = max(int(turns[-1].get("duration_ms") or 0), int(obj["duration_ms"]))
                    except (TypeError, ValueError):
                        pass
                continue
            raw_msg = obj.get("message")
            msg = raw_msg if isinstance(raw_msg, dict) and ("role" in raw_msg or "content" in raw_msg or "text" in raw_msg) else obj
            role_raw = str(
                msg.get("role") or obj.get("role") or obj.get("author") or obj.get("type") or ""
            ).lower()
            if role_raw in ("user", "human", "user_message", "user_input"):
                role = "user"
            elif role_raw in ("assistant", "model", "agent", "bot"):
                role = "assistant"
            else:
                continue
            if role == "assistant" and _conversation_request_id(obj) in ignored_requests:
                continue
            content_val = msg.get("content") or msg.get("text") or obj.get("content")
            txt = _extract_text_blocks(content_val)
            imgs = _extract_image_refs(content_val)
            if role == "assistant":
                doc_links = _extract_presented_file_links(content_val)
                if doc_links:
                    links_block = "\n".join(doc_links)
                    txt = f"{links_block}\n\n{txt}".strip() if txt else links_block
            if role == "user":
                # Delegate agent-specific synthetic/replay/compaction user records to adapter.
                if adapter.is_internal_user_event(obj, msg if isinstance(msg, dict) else None):
                    continue
                # Compaction replays / background-task notifications / continuation
                # prompts are role=user but are written by the agent. Drop them
                # structurally as well as by content, so they never surface as
                # "你发送" and never get glued to a real message.
                if _is_generated_user_event(obj, msg) or _is_internal_context_message(txt):
                    rid = _conversation_request_id(obj)
                    if rid:
                        ignored_requests.add(rid)
                    continue
                txt = _clean_uploaded_files_xml(txt)
                # Prefer explicit <user_query>/<USER_REQUEST> wrappers over
                # reminder-stripped text; WorkBuddy buries the real query after
                # ~15k chars of injected context.
                txt = _extract_user_query(txt, preserve_formatting=True)
                if txt:
                    cleaned_user = adapter.clean_user_text(txt)
                    if cleaned_user is None:
                        continue
                    txt = cleaned_user
            if not txt and not imgs:
                continue
            # Only fold successive assistant text blocks (one turn is streamed as
            # several messages with tool calls in between). Two consecutive user
            # messages mean the user sent twice before the first reply landed:
            # merging them made the phone claim both were sent together and
            # attached the second turn's reply to the first question.
            ts = _extract_obj_epoch(obj, msg if isinstance(msg, dict) else None)
            if role == "assistant" and turns and turns[-1]["role"] == role:
                if txt:
                    prev_txt = turns[-1]["text"]
                    dedup_lines = [ln for ln in txt.splitlines() if not (ln.startswith(("📄 [", "![")) and ln in prev_txt)]
                    add_txt = "\n".join(dedup_lines).strip()
                    if add_txt:
                        turns[-1]["text"] = (prev_txt + "\n\n" + add_txt).strip() if prev_txt else add_txt
                _merge_images(turns[-1], imgs)
                if ts is not None:
                    turns[-1]["ts"] = ts
            else:
                entry = {"role": role, "text": txt}
                _merge_images(entry, imgs)
                if ts is not None:
                    entry["ts"] = ts
                    entry["start_ts"] = ts
                turns.append(entry)
        return turns

    return _read_turns_with_growing_window(target_file, _parse, want_messages, FULL_TURNS_MIN_WINDOW_BYTES)


def _decompress_zstd_frames(path: Path) -> str:
    """Decompress a single-frame or concatenated-frame zstd file (e.g. DSH session.v4.jsonl.zstd).

    Tries Python 3.14+ compression.zstd, third-party zstandard, zstd CLI, and Node.js
    (v22.15+ built-in zlib.zstdDecompressSync) in order. Returns "" if none available.
    """
    import shutil
    import subprocess

    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    if not raw:
        return ""

    magic = b"\x28\xb5\x2f\xfd"
    offsets: list[int] = []
    pos = 0
    while True:
        idx = raw.find(magic, pos)
        if idx < 0:
            break
        offsets.append(idx)
        pos = idx + 4
    if not offsets:
        return ""

    def _split_frames() -> list[bytes]:
        return [
            raw[offsets[i] : (offsets[i + 1] if i + 1 < len(offsets) else len(raw))]
            for i in range(len(offsets))
        ]

    # 1. Python 3.14+ stdlib compression.zstd
    try:
        from compression import zstd as _py_zstd  # type: ignore[import-not-found]
        out: list[bytes] = []
        for frame in _split_frames():
            try:
                out.append(_py_zstd.decompress(frame))
            except Exception:
                pass
        if out:
            return b"".join(out).decode("utf-8", errors="replace")
    except Exception:
        pass

    # 2. Third-party zstandard
    try:
        import zstandard as _zstd  # type: ignore[import-not-found]
        dctx = _zstd.ZstdDecompressor()
        out = []
        for frame in _split_frames():
            try:
                out.append(dctx.decompress(frame))
            except Exception:
                pass
        if out:
            return b"".join(out).decode("utf-8", errors="replace")
    except Exception:
        pass

    # 3. zstd CLI (via multi-layer cli_discovery so packaged .app/.exe finds Homebrew/nvm/etc.)
    try:
        from cli_discovery import resolve_binary as _resolve_bin
    except Exception:
        _resolve_bin = lambda name: shutil.which(name)  # noqa: E731

    zstd_bin = _resolve_bin("zstd")
    if zstd_bin:
        try:
            proc = subprocess.run(
                [zstd_bin, "-dc", "--", str(path)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=5.0,
            )
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout.decode("utf-8", errors="replace")
        except Exception:
            pass

    # 4. Node.js (v22.15+ native zlib.zstdDecompressSync)
    node_bin = _resolve_bin("node")
    if node_bin:
        js = (
            "const fs=require('fs'),z=require('zlib');"
            "if(typeof z.zstdDecompressSync!=='function')process.exit(2);"
            "const b=fs.readFileSync(process.argv[1]);"
            "const m=Buffer.from([0x28,0xb5,0x2f,0xfd]);"
            "const o=[];let i=0;"
            "while((i=b.indexOf(m,i))!==-1){o.push(i);i+=4;}"
            "for(let k=0;k<o.length;k++){"
            "const s=b.subarray(o[k],k+1<o.length?o[k+1]:b.length);"
            "try{process.stdout.write(z.zstdDecompressSync(s));}catch(_){}"
            "}"
        )
        try:
            proc = subprocess.run(
                [node_bin, "-e", js, str(path)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=5.0,
            )
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout.decode("utf-8", errors="replace")
        except Exception:
            pass

    return ""


def _read_dsh_full_turns(raw_sid: str, home: Path) -> list[dict[str, str]]:
    """Read DeepSeek Harness (dsh) conversation turns.

    Prefers full untruncated turns from session.v4.jsonl.zstd when a zstd decoder
    is available; gracefully falls back to session_projcache/sessions/<raw_sid>.json
    turnOutline entries otherwise.
    """
    if not raw_sid:
        return []

    # 1. Try full session.v4.jsonl.zstd
    sessions_root = home / ".dsh" / "sessions"
    if sessions_root.is_dir():
        zstd_file: Path | None = None
        try:
            for p in sessions_root.rglob("session.v4.jsonl.zstd"):
                if p.is_file() and p.parent.name == raw_sid:
                    zstd_file = p
                    break
        except OSError:
            zstd_file = None
        if zstd_file is not None:
            text = _decompress_zstd_frames(zstd_file)
            if text:
                turns: list[dict[str, str]] = []
                for ln in text.splitlines():
                    if not ln.strip():
                        continue
                    try:
                        obj = json.loads(ln)
                    except Exception:
                        continue
                    otype = str(obj.get("type") or "")
                    data = obj.get("data")
                    if not isinstance(data, dict):
                        continue
                    if otype == "user/message":
                        src = data.get("source") if isinstance(data.get("source"), dict) else {}
                        kind = str(src.get("kind") or "").lower()
                        if kind not in ("user", "cron", "schedule", "automation", "heartbeat"):
                            continue
                        parts = [
                            str(b.get("text") or "").strip()
                            for b in (data.get("content") or [])
                            if isinstance(b, dict) and str(b.get("type") or "") == "text"
                        ]
                        txt = _strip_system_reminders("\n".join(p for p in parts if p))
                        if not txt:
                            continue
                        if kind != "user":
                            txt = f"⏰ 定时任务：{txt}"
                        ts = _extract_obj_epoch(obj, data)
                        if turns and turns[-1]["role"] == "user":
                            if turns[-1]["text"] != txt:
                                turns[-1]["text"] += "\n\n" + txt
                            if ts is not None:
                                turns[-1]["ts"] = ts
                        else:
                            entry: dict[str, Any] = {"role": "user", "text": txt}
                            if ts is not None:
                                entry["ts"] = ts
                            turns.append(entry)
                    elif otype == "assistant/message":
                        msg = data.get("message") if isinstance(data.get("message"), dict) else data
                        parts = [
                            str(b.get("text") or "").strip()
                            for b in (msg.get("content") or [])
                            if isinstance(b, dict) and str(b.get("type") or "") == "text"
                        ]
                        txt = "\n".join(p for p in parts if p).strip()
                        if not txt:
                            continue
                        ts = _extract_obj_epoch(obj, msg if isinstance(msg, dict) else data)
                        if turns and turns[-1]["role"] == "assistant":
                            turns[-1]["text"] += "\n\n" + txt
                            if ts is not None:
                                turns[-1]["ts"] = ts
                        else:
                            entry = {"role": "assistant", "text": txt}
                            if ts is not None:
                                entry["ts"] = ts
                                entry["start_ts"] = ts
                            turns.append(entry)
                if turns:
                    return turns

    # 2. Fallback: session_projcache turnOutline
    if not _is_safe_session_segment(raw_sid):
        return []
    pc_root = (home / ".dsh" / "storages" / "session_projcache" / "sessions").resolve()
    pc_path = (pc_root / f"{raw_sid}.json").resolve()
    try:
        pc_path.relative_to(pc_root)
    except ValueError:
        return []
    if pc_path.is_file():
        try:
            data = json.loads(pc_path.read_text(encoding="utf-8", errors="ignore"))
            rows = (data.get("record") or {}).get("rows") if isinstance(data, dict) else None
            outline = (rows.get("turnOutline") or {}).get("val") if isinstance(rows, dict) else None
            raw_turns = outline.get("turns") if isinstance(outline, dict) else []
            turns = []
            for item in (raw_turns or []):
                if not isinstance(item, dict):
                    continue
                prompt = str(item.get("prompt") or "").strip()
                response = str(item.get("response") or "").strip()
                if prompt:
                    turns.append({"role": "user", "text": prompt})
                if response:
                    turns.append({"role": "assistant", "text": response})
            if turns:
                return turns
        except Exception:
            pass
    return []


def _read_hermes_full_turns(raw_sid: str, home: Path) -> list[dict[str, str]]:
    """Read full conversation turns for Hermes sessions stored in ~/.hermes/state.db."""
    db_path = home / ".hermes" / "state.db"
    if not db_path.is_file() or not raw_sid:
        return []
    conn = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.5)
        try:
            rows = conn.execute(
                """
                SELECT role, content, timestamp
                FROM messages
                WHERE session_id = ?
                  AND role IN ('user', 'assistant')
                  AND content IS NOT NULL
                  AND trim(content) != ''
                ORDER BY id ASC
                """,
                (raw_sid,),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = [
                (r[0], r[1], None)
                for r in conn.execute(
                    """
                    SELECT role, content
                    FROM messages
                    WHERE session_id = ?
                      AND role IN ('user', 'assistant')
                      AND content IS NOT NULL
                      AND trim(content) != ''
                    ORDER BY id ASC
                    """,
                    (raw_sid,),
                ).fetchall()
            ]
    except Exception:
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    turns: list[dict[str, Any]] = []
    for role_raw, content, ts_raw in rows:
        role = "user" if str(role_raw).lower() == "user" else "assistant"
        txt = str(content or "").strip()
        if not txt:
            continue
        ts = _parse_iso_epoch(ts_raw) if ts_raw is not None else None
        if turns and turns[-1]["role"] == role:
            turns[-1]["text"] += "\n\n" + txt
            if ts is not None:
                turns[-1]["ts"] = ts
        else:
            entry: dict[str, Any] = {"role": role, "text": txt}
            if ts is not None:
                entry["ts"] = ts
                entry["start_ts"] = ts
            turns.append(entry)
    return turns


def _read_opencode_full_turns(raw_sid: str, home: Path) -> list[dict[str, Any]]:
    """Read conversation turns from OpenCode's read-only SQLite opencode.db."""
    if not raw_sid:
        return []
    candidates: list[Path] = []
    xdg_data = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg_data and home == Path.home():
        candidates.append(Path(xdg_data).expanduser() / "opencode" / "opencode.db")
    candidates.extend([
        home / ".local" / "share" / "opencode" / "opencode.db",
        home / ".opencode" / "opencode.db",
    ])
    db_path = next((p for p in candidates if p.is_file()), None)
    if db_path is None:
        return []
    conn: sqlite3.Connection | None = None
    turns: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.6)
        conn.row_factory = sqlite3.Row
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        msg_tbl = (
            "session_message"
            if "session_message" in tables
            else ("message" if "message" in tables else ("messages" if "messages" in tables else ""))
        )
        if not msg_tbl:
            return []
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({msg_tbl})").fetchall()}
        if "session_id" not in cols:
            return []
        ts_col = "time_created" if "time_created" in cols else ("created_at" if "created_at" in cols else "")
        if "seq" in cols and ts_col:
            order_sql = f"ORDER BY seq ASC, {ts_col} ASC, rowid ASC"
        elif ts_col:
            order_sql = f"ORDER BY {ts_col} ASC, rowid ASC"
        else:
            order_sql = "ORDER BY rowid ASC"
        rows = conn.execute(f"SELECT * FROM {msg_tbl} WHERE session_id = ? {order_sql}", (raw_sid,)).fetchall()
        part_tbl = (
            "session_part"
            if "session_part" in tables
            else ("part" if "part" in tables else ("parts" if "parts" in tables else ""))
        )
        parts_by_msg: dict[str, list[str]] = {}
        if part_tbl and "id" in cols:
            pcols = {r[1] for r in conn.execute(f"PRAGMA table_info({part_tbl})").fetchall()}
            if "message_id" in pcols:
                p_ts = "time_created" if "time_created" in pcols else ("created_at" if "created_at" in pcols else "")
                if "ordinal" in pcols:
                    p_ord = "ORDER BY ordinal ASC, rowid ASC"
                elif p_ts:
                    p_ord = f"ORDER BY {p_ts} ASC, rowid ASC"
                else:
                    p_ord = "ORDER BY rowid ASC"
                p_where = "WHERE session_id = ?" if "session_id" in pcols else ""
                p_params = (raw_sid,) if p_where else ()
                for pr in conn.execute(f"SELECT * FROM {part_tbl} {p_where} {p_ord}", p_params).fetchall():
                    mid = str(pr["message_id"] or "")
                    if not mid:
                        continue
                    if "type" in pcols and str(pr["type"] or "").lower() not in ("", "text", "output_text", "input_text"):
                        # Skip reasoning / internal tool parts so replies stay clean
                        continue
                    ptxt = ""
                    if "text" in pcols and pr["text"]:
                        ptxt = str(pr["text"]).strip()
                    elif "content" in pcols and pr["content"]:
                        ptxt = str(pr["content"]).strip()
                    elif "data" in pcols and pr["data"]:
                        try:
                            pd = json.loads(str(pr["data"]))
                            if isinstance(pd, dict) and str(pd.get("type") or "text").lower() in ("text", "output_text", "input_text"):
                                ptxt = str(pd.get("text") or pd.get("content") or "").strip()
                        except Exception:
                            pass
                    if ptxt:
                        parts_by_msg.setdefault(mid, []).append(ptxt)
        for r in rows:
            role_raw = ""
            if "type" in cols and r["type"]:
                mtype = str(r["type"]).strip().lower()
                if mtype in (
                    "idle",
                    "system",
                    "meta",
                    "status",
                    "model-switched",
                    "location-switched",
                    "agent-switched",
                    "compaction",
                    "revert",
                ):
                    continue
                role_raw = mtype
            elif "role" in cols and r["role"]:
                role_raw = str(r["role"]).strip().lower()
            txt = ""
            if "content" in cols and r["content"]:
                txt = str(r["content"]).strip()
            elif "text" in cols and r["text"]:
                txt = str(r["text"]).strip()
            end_ts = None
            err_fallback = ""
            file_paths: list[str] = []
            if "data" in cols and r["data"]:
                try:
                    md = json.loads(str(r["data"]))
                    if isinstance(md, dict):
                        if not role_raw:
                            role_raw = str(md.get("role") or "")
                        if not txt:
                            txt = str(md.get("text") or md.get("content") or "").strip()
                        t_obj = md.get("time")
                        if isinstance(t_obj, dict) and t_obj.get("completed") is not None:
                            end_ts = _parse_iso_epoch(t_obj.get("completed"))
                        if role_raw.lower() == "synthetic":
                            # OpenCode v2 /goal emits a `synthetic` harness message containing
                            # <untrusted_objective>...</untrusted_objective>. Surface it as a
                            # clean user `/goal` turn and hide internal boilerplate.
                            m_goal = re.search(
                                r"<untrusted_objective>\s*(.*?)\s*</untrusted_objective>",
                                txt,
                                flags=re.DOTALL | re.IGNORECASE,
                            )
                            if m_goal and m_goal.group(1).strip():
                                role_raw = "user"
                                txt = f"/goal {m_goal.group(1).strip()}"
                            else:
                                continue
                        if role_raw.lower() == "user" and isinstance(md.get("files"), list):
                            from urllib.parse import urlparse
                            from urllib.request import url2pathname

                            for fobj in md["files"]:
                                if not isinstance(fobj, dict):
                                    continue
                                src = fobj.get("source")
                                uri = str((src.get("uri") if isinstance(src, dict) else "") or fobj.get("uri") or "").strip()
                                if uri.startswith("file://"):
                                    parsed_u = urlparse(uri)
                                    fpath = url2pathname(parsed_u.path)
                                    if fpath and fpath not in file_paths:
                                        file_paths.append(fpath)
                        if role_raw.lower() != "user" and str(md.get("finish") or "").lower() == "error":
                            err_obj = md.get("error")
                            if isinstance(err_obj, dict):
                                err_fallback = str(err_obj.get("message") or err_obj.get("type") or "").strip()
                except Exception:
                    pass
            if role_raw.lower() == "synthetic":
                continue
            if not txt and "id" in cols:
                mid = str(r["id"] or "")
                if mid in parts_by_msg:
                    txt = "\n\n".join(parts_by_msg[mid]).strip()
            if file_paths and "参考附件路径：" not in txt:
                att_block = "参考附件路径：\n" + "\n".join(f"- {fp}" for fp in file_paths)
                txt = f"{txt}\n\n{att_block}".strip() if txt else att_block
            if not txt and err_fallback:
                txt = err_fallback
            if not txt:
                continue
            role = "user" if role_raw.lower() == "user" else "assistant"
            ts = _parse_iso_epoch(r[ts_col]) if ts_col and r[ts_col] is not None else None
            if turns and turns[-1]["role"] == role:
                turns[-1]["text"] += "\n\n" + txt
                if end_ts is not None:
                    turns[-1]["ts"] = end_ts
                elif ts is not None:
                    turns[-1]["ts"] = ts
            else:
                entry: dict[str, Any] = {"role": role, "text": txt}
                if ts is not None:
                    entry["start_ts"] = ts
                    entry["ts"] = end_ts if end_ts is not None else ts
                elif end_ts is not None:
                    entry["ts"] = end_ts
                turns.append(entry)
    except Exception:
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return turns


def get_session_full_reply(
    session_id: str,
    max_turns: int = 3,
    home: Path | None = None,
) -> dict[str, Any]:
    """Load full recent conversation turns for a specific session on demand."""
    sid = (session_id or "").strip()
    if not sid:
        return {"ok": False, "error": "缺少会话 ID"}
    if ":" in sid:
        agent_id, raw_sid = sid.split(":", 1)
    else:
        agent_id, raw_sid = "codex", sid
    agent_id = agent_id.strip().lower()
    raw_sid = raw_sid.strip()
    h = home or Path.home()

    # Ask the reader for one message beyond the display window so has_more stays
    # accurate even when earlier rounds live outside the initial tail window.
    want = max(1, int(max_turns)) * 2 + 1
    turns: list[dict[str, str]] = []
    has_earlier = False
    if agent_id == "codex":
        turns, has_earlier = _read_codex_full_turns(raw_sid, h, want_messages=want)
    elif agent_id == "antigravity":
        turns, has_earlier = _read_antigravity_full_turns(raw_sid, h, want_messages=want)
    elif agent_id == "hermes":
        turns = _read_hermes_full_turns(raw_sid, h)
        if not turns:
            turns, has_earlier = _read_generic_jsonl_full_turns(agent_id, raw_sid, h, want_messages=want)
    elif agent_id == "dsh":
        turns = _read_dsh_full_turns(raw_sid, h)
        if not turns:
            turns, has_earlier = _read_generic_jsonl_full_turns(agent_id, raw_sid, h, want_messages=want)
    elif agent_id == "opencode":
        turns = _read_opencode_full_turns(raw_sid, h)
        if not turns:
            turns, has_earlier = _read_generic_jsonl_full_turns(agent_id, raw_sid, h, want_messages=want)
    else:
        turns, has_earlier = _read_generic_jsonl_full_turns(agent_id, raw_sid, h, want_messages=want)

    _hydrate_user_attachment_images(turns)
    trimmed, full_reply, truncated, has_more = _trim_turns(turns, max_turns=max_turns)
    return {
        "ok": True,
        "id": sid,
        "agent": agent_id,
        "raw_session_id": raw_sid,
        "turns": trimmed,
        "full_reply": full_reply,
        "truncated": truncated,
        "has_more": has_more or has_earlier,
        "requested_turns": max(1, int(max_turns)),
        "available_turns": len(turns),
    }
