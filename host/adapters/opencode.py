"""OpenCode v2 Desktop & CLI communication adapter.

OpenCode v2 runs a local authenticated HTTP background service shared by the
Desktop app (ai.opencode.desktop) and the CLI (`opencode`), backed by SQLite
(`~/.local/share/opencode/opencode.db`). Using the local HTTP API directly
avoids fragile UI clicking and focus stealing across macOS, Windows, and Linux.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from adapters.base import AgentAdapter, AgentCapabilities, resolve_dir_safe


def find_opencode_binary(home: Path | None = None) -> str:
    """Multi-layer discovery for the `opencode` CLI binary (AGENTS.md §2.2)."""
    env_bin = (os.environ.get("OPENCODE_BIN") or "").strip()
    if env_bin:
        p = Path(env_bin).expanduser()
        if p.is_file():
            return str(p)

    found = shutil.which("opencode")
    if found:
        return found

    h = home or Path.home()
    candidates: list[Path] = [
        h / ".opencode" / "bin" / ("opencode.exe" if sys.platform == "win32" else "opencode"),
        h / ".local" / "bin" / ("opencode.exe" if sys.platform == "win32" else "opencode"),
        h / ".bun" / "bin" / ("opencode.exe" if sys.platform == "win32" else "opencode"),
        h / ".cargo" / "bin" / ("opencode.exe" if sys.platform == "win32" else "opencode"),
    ]
    if sys.platform == "darwin":
        candidates.extend([
            Path("/opt/homebrew/bin/opencode"),
            Path("/usr/local/bin/opencode"),
            Path("/Applications/OpenCode.app/Contents/MacOS/opencode"),
            h / "Applications" / "OpenCode.app" / "Contents" / "MacOS" / "opencode",
        ])
    elif sys.platform == "win32":
        local_app = Path(os.environ.get("LOCALAPPDATA") or (h / "AppData" / "Local"))
        appdata = Path(os.environ.get("APPDATA") or (h / "AppData" / "Roaming"))
        candidates.extend([
            local_app / "Programs" / "OpenCode" / "opencode.exe",
            appdata / "npm" / "opencode.cmd",
        ])
    else:
        candidates.extend([
            Path("/usr/local/bin/opencode"),
            Path("/usr/bin/opencode"),
        ])

    for cand in candidates:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return ""


def _opencode_config_dir(home: Path | None = None) -> Path:
    h = home or Path.home()
    xdg = (os.environ.get("XDG_CONFIG_HOME") or "").strip()
    if xdg:
        return resolve_dir_safe(Path(xdg).expanduser() / "opencode")
    return resolve_dir_safe(h / ".config" / "opencode")


def load_service_password(home: Path | None = None) -> str:
    """Load the local OpenCode background service password from service.json."""
    env_pw = (os.environ.get("OPENCODE_SERVER_PASSWORD") or "").strip()
    if env_pw:
        return env_pw
    cfg_file = _opencode_config_dir(home) / "service.json"
    if not cfg_file.is_file():
        return ""
    try:
        data = json.loads(cfg_file.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(data, dict):
            return str(data.get("password") or "").strip()
    except Exception:
        return ""
    return ""


def parse_model_ref(raw: Any) -> tuple[str, str]:
    """Parse an OpenCode model reference into (provider_id, model_id)."""
    if isinstance(raw, dict):
        pid = str(raw.get("providerID") or raw.get("provider_id") or "").strip()
        mid = str(raw.get("id") or raw.get("modelID") or raw.get("model_id") or "").strip()
        return pid, mid
    s = str(raw or "").strip()
    if not s:
        return "", ""
    # Support optional #variant suffix
    s = s.split("#", 1)[0].strip()
    if "/" in s:
        pid, mid = s.split("/", 1)
        return pid.strip(), mid.strip()
    return "opencode", s


def format_model_label(provider_id: str, model_id: str, name: str = "") -> str:
    clean_name = (name or "").strip()
    if clean_name:
        return clean_name
    if provider_id and model_id:
        return f"{provider_id}/{model_id}"
    return model_id or provider_id


_ATT_BLOCK_RE = re.compile(r"(?:\n+|\A)参考附件路径：\s*\n((?:\s*-\s+[^\n]+\n?)+)")


def extract_file_attachments(text: str) -> tuple[str, list[dict[str, str]]]:
    """Extract VoPort local attachment lines into OpenCode v2 PromptInput.FileAttachment dicts."""
    raw = text or ""
    files: list[dict[str, str]] = []
    seen: set[str] = set()

    def _replace(match: re.Match[str]) -> str:
        block = match.group(1) or ""
        remaining_lines: list[str] = []
        for line in block.splitlines():
            st = line.strip()
            if not st.startswith("- "):
                if st:
                    remaining_lines.append(line)
                continue
            cand = st[2:].strip()
            try:
                p = Path(cand).expanduser()
                if p.is_file():
                    resolved = p.resolve()
                    uri = resolved.as_uri()
                    if uri not in seen:
                        seen.add(uri)
                        files.append({"uri": uri, "name": resolved.name})
                    continue
            except OSError:
                pass
            remaining_lines.append(line)
        if remaining_lines:
            return "\n参考附件路径：\n" + "\n".join(remaining_lines) + "\n"
        return ""

    cleaned = _ATT_BLOCK_RE.sub(_replace, raw).strip()
    return (cleaned if cleaned else (raw.strip() if not files else "")), files


class OpenCodeAdapter(AgentAdapter):
    agent_id = "opencode"
    default_composer_placeholders = (
        "ask anything",
        "type a message",
        "send a message",
    )
    capabilities = AgentCapabilities(
        native_modes=(
            "compact",
            "plan",
            "goal",
        ),
        sidebar_switchable=False,
        allow_cli_fallback_when_desktop_stopped=True,
        forbid_cli_fallback_when_desktop_running=False,
        queue_idle_grace_sec=3.0,
        has_desktop_queue_feedback=False,
        skill_trigger="/",
        supports_project_new_session=True,
        strict_project_new_session=False,
        supports_retry=False,
        has_quota=False,
        quota_protocol="none",
    )

    _SSE_EVENT_TYPES = (
        "session.created",
        "session.deleted",
        "session.archived",
        "session.unarchived",
        "session.renamed",
        "session.moved",
        "session.execution.started",
        "session.execution.succeeded",
        "session.execution.failed",
        "session.execution.interrupted",
        "session.idle",
        "session.model.selected",
        "session.agent.selected",
        "permission.asked",
        "permission.replied",
        "form.created",
        "form.replied",
        "form.cancelled",
        "model.updated",
        "skill.updated",
        "command.updated",
        "mcp.status.changed",
    )

    def __init__(self) -> None:
        self._url_lock = threading.Lock()
        self._cached_url: str = ""
        self._cached_url_at: float = 0.0
        self._url_ttl_sec: float = 120.0
        self._negative_ttl_sec: float = 5.0
        # Live SSE-backed in-memory state cache (zero focus steal, sub-ms reads).
        self._state_lock = threading.Lock()
        self._sse_thread: threading.Thread | None = None
        self._sse_stop = threading.Event()
        self._sse_connected: bool = False
        self._sse_hydrated: bool = False
        self._on_event_cb: Any = None
        self._active_sessions: set[str] = set()
        self._session_models: dict[str, str] = {}
        self._pending_permissions: dict[str, dict[str, Any]] = {}
        self._pending_forms: dict[str, dict[str, Any]] = {}
        self._default_model_ref: str = ""
        self._default_model_label: str = ""
        self._default_model_at: float = 0.0
        self._models_cache: tuple[float, list[dict[str, Any]]] | None = None
        self._skills_cache: tuple[float, list[dict[str, str]]] | None = None
        self._mcps_cache: tuple[float, list[dict[str, str]]] | None = None
        self._catalog_ttl_sec: float = 60.0

    def _ping_service_url(self, base_url: str, *, home: Path | None = None, timeout: float = 1.2) -> bool:
        if not base_url:
            return False
        pw = load_service_password(home=home)
        headers: dict[str, str] = {"Accept": "application/json"}
        if pw:
            token = base64.b64encode(f"opencode:{pw}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        req = urllib.request.Request(f"{base_url.rstrip('/')}/api/info", headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return 200 <= int(resp.status) < 300
        except Exception:
            return False

    def session_deeplink_url(self, raw_session_id: str) -> str:
        sid = (raw_session_id or "").strip()
        if not sid:
            return "opencode://"
        return f"opencode://session/{urllib.parse.quote(sid, safe='')}"

    def discover_service_url(self, *, force: bool = False) -> str:
        """Discover the running OpenCode v2 local HTTP service URL (cached & lock-guarded)."""
        env_url = (os.environ.get("OPENCODE_SERVER_URL") or "").strip().rstrip("/")
        if env_url:
            return env_url

        now = time.monotonic()
        with self._url_lock:
            ttl = self._url_ttl_sec if self._cached_url else self._negative_ttl_sec
            if not force and self._cached_url_at > 0 and (now - self._cached_url_at) < ttl:
                return self._cached_url

            # Cheap HTTP ping avoids spawning `opencode service status` repeatedly.
            if not force and self._cached_url and self._ping_service_url(self._cached_url):
                self._cached_url_at = time.monotonic()
                return self._cached_url

            url = ""
            cli = find_opencode_binary()
            if cli:
                try:
                    proc = subprocess.run(
                        [cli, "service", "status"],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        timeout=3.0,
                        check=False,
                    )
                    if proc.returncode == 0:
                        for line in (proc.stdout or "").splitlines():
                            st = line.strip().rstrip("/")
                            if st.startswith("http://127.0.0.1:") or st.startswith("http://localhost:"):
                                url = st
                                break
                except Exception:
                    url = ""

            self._cached_url = url
            self._cached_url_at = time.monotonic()
            return url

    def _invalidate_url_cache(self) -> None:
        with self._url_lock:
            self._cached_url = ""
            self._cached_url_at = 0.0
        with self._state_lock:
            self._sse_connected = False
            self._sse_hydrated = False

    def is_sse_healthy(self) -> bool:
        with self._state_lock:
            return bool(self._sse_connected and self._sse_hydrated)

    def _clear_catalog_caches(self) -> None:
        with self._state_lock:
            self._default_model_ref = ""
            self._default_model_label = ""
            self._default_model_at = 0.0
            self._models_cache = None
            self._skills_cache = None
            self._mcps_cache = None

    @staticmethod
    def _normalize_permission_item(target: dict[str, Any], fallback_sid: str = "") -> dict[str, Any]:
        title = str(target.get("message") or target.get("title") or target.get("action") or "Permission required").strip()
        resources = target.get("resources")
        res_text = ""
        if isinstance(resources, list):
            res_text = ", ".join(str(x).strip() for x in resources if str(x).strip())
        elif target.get("resource") or target.get("pattern"):
            res_text = str(target.get("resource") or target.get("pattern") or "").strip()
        action = str(target.get("action") or "").strip()
        if action and action not in title:
            title = f"[{action}] {title}"
        if res_text and res_text not in title:
            title = f"{title}: {res_text}"
        return {
            "found": True,
            "source": "opencode_api",
            "session_id": str(target.get("sessionID") or target.get("session_id") or fallback_sid),
            "request_id": str(target.get("id") or ""),
            "kind": "approval",
            "title": title,
            "is_multi_select": False,
            "options": [],
            "questions": [],
            "actions": [
                {"id": "once", "label": "Allow once"},
                {"id": "always", "label": "Always allow"},
                {"id": "reject", "label": "Deny"},
            ],
        }

    @staticmethod
    def _normalize_form_item(form: dict[str, Any], fallback_sid: str = "") -> dict[str, Any] | None:
        form_sid = str(form.get("sessionID") or form.get("session_id") or fallback_sid).strip()
        fid = str(form.get("id") or "").strip()
        ftitle = str(form.get("title") or "Question").strip()
        raw_fields = form.get("fields")
        fields_list = (
            raw_fields
            if isinstance(raw_fields, list)
            else (list(raw_fields.values()) if isinstance(raw_fields, dict) else [])
        )
        questions: list[dict[str, Any]] = []
        for field in fields_list:
            if not isinstance(field, dict):
                continue
            if field.get("hidden") is True:
                continue
            ftype = str(field.get("type") or "").strip().lower()
            if ftype == "external":
                continue
            # OpenCode v2 Form.Field schema requires `key` (not `name`/`id`).
            fname = str(field.get("key") or field.get("name") or field.get("id") or field.get("title") or field.get("label") or "").strip()
            q_text = str(field.get("title") or field.get("label") or field.get("description") or fname or ftitle).strip()
            opts: list[dict[str, Any]] = []
            for opt in (field.get("options") or []):
                if isinstance(opt, dict):
                    val = str(opt.get("value") if opt.get("value") is not None else (opt.get("id") or opt.get("label") or "")).strip()
                    lbl = str(opt.get("label") or val).strip()
                    if lbl:
                        opts.append({"index": len(opts), "label": lbl, "value": val or lbl})
                elif isinstance(opt, str) and opt.strip():
                    opts.append({"index": len(opts), "label": opt.strip(), "value": opt.strip()})
            if ftype == "boolean" and not opts:
                opts = [
                    {"index": 0, "label": "Yes", "value": "true"},
                    {"index": 1, "label": "No", "value": "false"},
                ]
            questions.append({
                "index": len(questions),
                "id": fname,
                "field_type": ftype or "string",
                "question": q_text,
                "is_multi_select": ftype == "multiselect",
                "options": opts,
            })
        if not fid or not questions:
            return None
        first_q = questions[0]
        return {
            "found": True,
            "source": "opencode_form",
            "session_id": form_sid,
            "form_id": fid,
            "kind": "choice",
            "title": ftitle,
            "is_multi_select": bool(first_q.get("is_multi_select", False)),
            "options": first_q.get("options") or [],
            "questions": questions,
            "actions": [],
        }

    def _hydrate_live_state(self, *, home: Path | None = None) -> None:
        """Seed active sessions, default model, permissions, and forms on SSE connect."""
        active_set: set[str] = set()
        act_res = self.api_request("GET", "/api/session/active", timeout=2.5, home=home)
        if act_res.get("ok"):
            payload = act_res.get("data") or {}
            raw = payload.get("data") if isinstance(payload, dict) else payload
            if isinstance(raw, dict):
                active_set = {str(k).strip() for k in raw.keys() if str(k).strip()}
            elif isinstance(raw, list):
                for item in raw:
                    if isinstance(item, str) and item.strip():
                        active_set.add(item.strip())
                    elif isinstance(item, dict):
                        sid = str(item.get("id") or item.get("sessionID") or "").strip()
                        if sid:
                            active_set.add(sid)

        perms: dict[str, dict[str, Any]] = {}
        p_res = self.api_request("GET", "/api/permission/request", timeout=2.5, home=home)
        if p_res.get("ok"):
            p_items = (p_res.get("data") or {}).get("data") if isinstance(p_res.get("data"), dict) else p_res.get("data")
            if isinstance(p_items, list):
                for item in p_items:
                    if isinstance(item, dict):
                        norm = self._normalize_permission_item(item)
                        if norm.get("request_id"):
                            perms[norm["request_id"]] = norm

        forms: dict[str, dict[str, Any]] = {}
        f_res = self.api_request("GET", "/api/form", timeout=2.5, home=home)
        if f_res.get("ok"):
            f_items = (f_res.get("data") or {}).get("data") if isinstance(f_res.get("data"), dict) else f_res.get("data")
            if isinstance(f_items, list):
                for form in f_items:
                    if isinstance(form, dict):
                        norm_f = self._normalize_form_item(form)
                        if norm_f and norm_f.get("form_id"):
                            forms[norm_f["form_id"]] = norm_f

        def_ref = ""
        def_lbl = ""
        d_res = self.api_request("GET", "/api/model/default", timeout=2.5, home=home)
        if d_res.get("ok"):
            d_obj = (d_res.get("data") or {}).get("data") if isinstance(d_res.get("data"), dict) else None
            if isinstance(d_obj, dict):
                dpid, dmid = parse_model_ref(d_obj)
                if dmid:
                    def_ref = f"{dpid}/{dmid}" if dpid else dmid
                    def_lbl = format_model_label(dpid, dmid, str(d_obj.get("name") or ""))

        with self._state_lock:
            self._active_sessions = active_set
            self._pending_permissions = perms
            self._pending_forms = forms
            if def_ref:
                self._default_model_ref = def_ref
                self._default_model_label = def_lbl
                self._default_model_at = time.monotonic()
            self._sse_hydrated = True

    def _apply_sse_event(self, evt: dict[str, Any]) -> None:
        """Apply a single OpenCode v2 SSE event dict to in-memory caches."""
        if not isinstance(evt, dict):
            return
        etype = str(evt.get("type") or "").strip()
        if not etype or etype == "server.connected":
            return
        data = evt.get("data") if isinstance(evt.get("data"), dict) else {}
        sid = str(data.get("sessionID") or data.get("session_id") or "").strip()
        cb = None
        with self._state_lock:
            if etype == "session.execution.started" and sid:
                self._active_sessions.add(sid)
            elif etype in (
                "session.execution.succeeded",
                "session.execution.failed",
                "session.execution.interrupted",
                "session.idle",
            ) and sid:
                self._active_sessions.discard(sid)
            elif etype == "session.deleted":
                del_sid = sid or str(data.get("id") or "").strip()
                if del_sid:
                    self._active_sessions.discard(del_sid)
                    self._session_models.pop(del_sid, None)
                    self._pending_permissions = {k: v for k, v in self._pending_permissions.items() if v.get("session_id") != del_sid}
                    self._pending_forms = {k: v for k, v in self._pending_forms.items() if v.get("session_id") != del_sid}
                    sid = del_sid
            elif etype == "session.model.selected" and sid:
                m_obj = data.get("model")
                pid, mid = parse_model_ref(m_obj)
                if mid:
                    self._session_models[sid] = f"{pid}/{mid}" if pid else mid
            elif etype == "permission.asked":
                norm = self._normalize_permission_item(data)
                if norm.get("request_id"):
                    self._pending_permissions[norm["request_id"]] = norm
                    sid = norm.get("session_id") or sid
            elif etype == "permission.replied":
                rid = str(data.get("requestID") or data.get("id") or "").strip()
                if rid:
                    self._pending_permissions.pop(rid, None)
            elif etype == "form.created":
                form_obj = data.get("form") if isinstance(data.get("form"), dict) else data
                norm_f = self._normalize_form_item(form_obj)
                if norm_f and norm_f.get("form_id"):
                    self._pending_forms[norm_f["form_id"]] = norm_f
                    sid = norm_f.get("session_id") or sid
            elif etype in ("form.replied", "form.cancelled"):
                fid = str(data.get("id") or data.get("formID") or "").strip()
                if fid:
                    self._pending_forms.pop(fid, None)
            elif etype == "model.updated":
                self._default_model_ref = ""
                self._default_model_label = ""
                self._default_model_at = 0.0
                self._models_cache = None
            elif etype in ("skill.updated", "command.updated"):
                self._skills_cache = None
            elif etype == "mcp.status.changed":
                self._mcps_cache = None
            cb = self._on_event_cb

        if callable(cb):
            try:
                cb(etype, sid)
            except Exception:
                pass

    def start_event_stream(self, on_event: Any = None, *, home: Path | None = None) -> None:
        """Start the background SSE subscriber daemon (idempotent, auto-reconnecting)."""
        with self._state_lock:
            if on_event is not None:
                self._on_event_cb = on_event
            if self._sse_thread is not None and self._sse_thread.is_alive():
                return
            self._sse_stop.clear()

            def _loop() -> None:
                backoff = 0.5
                q = urllib.parse.urlencode([("types", t) for t in self._SSE_EVENT_TYPES])
                while not self._sse_stop.is_set():
                    base_url = self.discover_service_url()
                    if not base_url:
                        with self._state_lock:
                            self._sse_connected = False
                            self._sse_hydrated = False
                        self._sse_stop.wait(min(backoff, 10.0))
                        backoff = min(backoff * 2.0, 10.0)
                        continue
                    pw = load_service_password(home=home)
                    headers = {"Accept": "text/event-stream"}
                    if pw:
                        token = base64.b64encode(f"opencode:{pw}".encode("utf-8")).decode("ascii")
                        headers["Authorization"] = f"Basic {token}"
                    req = urllib.request.Request(f"{base_url}/api/event?{q}", headers=headers, method="GET")
                    try:
                        with urllib.request.urlopen(req, timeout=45.0) as resp:
                            with self._state_lock:
                                self._sse_connected = True
                            self._hydrate_live_state(home=home)
                            backoff = 0.5
                            data_buf: list[str] = []
                            while not self._sse_stop.is_set():
                                raw_line = resp.readline()
                                if not raw_line:
                                    break
                                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                                if not line:
                                    if data_buf:
                                        payload_txt = "\n".join(data_buf).strip()
                                        data_buf.clear()
                                        try:
                                            self._apply_sse_event(json.loads(payload_txt))
                                        except Exception:
                                            pass
                                elif line.startswith("data:"):
                                    data_buf.append(line[5:].lstrip())
                    except Exception:
                        with self._state_lock:
                            self._sse_connected = False
                            self._sse_hydrated = False
                        self._invalidate_url_cache()
                        self._sse_stop.wait(backoff)
                        backoff = min(backoff * 2.0, 30.0)
                    else:
                        with self._state_lock:
                            self._sse_connected = False
                            self._sse_hydrated = False
                        if not self._sse_stop.is_set():
                            self._sse_stop.wait(backoff)
                            backoff = min(backoff * 2.0, 10.0)

            t = threading.Thread(target=_loop, name="voport-opencode-sse", daemon=True)
            self._sse_thread = t
            t.start()

    def stop_event_stream(self) -> None:
        """Stop the background SSE subscriber daemon cleanly."""
        self._sse_stop.set()
        with self._state_lock:
            self._sse_connected = False
            self._sse_hydrated = False

    def get_cached_session_model(self, session_id: str) -> str:
        raw_sid = (session_id or "").strip()
        if ":" in raw_sid:
            raw_sid = raw_sid.split(":", 1)[1].strip()
        if not raw_sid:
            return ""
        with self._state_lock:
            return self._session_models.get(raw_sid, "")

    def get_default_model(self, *, home: Path | None = None) -> tuple[str, str]:
        now = time.monotonic()
        with self._state_lock:
            if self._default_model_ref and (now - self._default_model_at) < self._catalog_ttl_sec:
                return self._default_model_ref, self._default_model_label
        res = self.api_request("GET", "/api/model/default", timeout=2.5, home=home)
        if res.get("ok"):
            d_obj = (res.get("data") or {}).get("data") if isinstance(res.get("data"), dict) else None
            if isinstance(d_obj, dict):
                dpid, dmid = parse_model_ref(d_obj)
                if dmid:
                    ref = f"{dpid}/{dmid}" if dpid else dmid
                    lbl = format_model_label(dpid, dmid, str(d_obj.get("name") or ""))
                    with self._state_lock:
                        self._default_model_ref = ref
                        self._default_model_label = lbl
                        self._default_model_at = time.monotonic()
                    return ref, lbl
        return "", ""

    def api_request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        timeout: float = 5.0,
        home: Path | None = None,
        _retried: bool = False,
    ) -> dict[str, Any]:
        """Make an authenticated HTTP request to the local OpenCode v2 server."""
        base_url = self.discover_service_url()
        if not base_url:
            return {"ok": False, "error_code": "service_not_running", "error": "OpenCode service is not running"}

        pw = load_service_password(home=home)
        headers: dict[str, str] = {"Accept": "application/json"}
        if pw:
            token = base64.b64encode(f"opencode:{pw}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"

        data: bytes | None = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        m_up = method.upper()
        full_url = f"{base_url}{path if path.startswith('/') else '/' + path}"
        req = urllib.request.Request(full_url, data=data, headers=headers, method=m_up)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                parsed = json.loads(raw) if raw else {}
                return {"ok": True, "status": int(resp.status), "data": parsed}
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            if exc.code in (401, 403):
                return {"ok": False, "status": int(exc.code), "error_code": "auth_failed", "error": err_body or f"HTTP {exc.code}"}
            return {"ok": False, "status": int(exc.code), "error_code": "http_error", "error": err_body or f"HTTP {exc.code}"}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # Clear cached URL so we re-probe if OpenCode restarted on a new port.
            self._invalidate_url_cache()
            # Auto-retry idempotent GET requests once against a freshly discovered port.
            if m_up == "GET" and not _retried:
                new_url = self.discover_service_url(force=True)
                if new_url and new_url != base_url:
                    return self.api_request(method, path, body=body, timeout=timeout, home=home, _retried=True)
            return {"ok": False, "error_code": "service_unreachable", "error": str(exc)}
        except Exception as exc:
            return {"ok": False, "error_code": "request_error", "error": str(exc)}

    def get_session_info(self, session_id: str, *, home: Path | None = None) -> dict[str, Any]:
        """Fetch live session metadata from OpenCode v2 API."""
        raw_sid = (session_id or "").strip()
        if ":" in raw_sid:
            raw_sid = raw_sid.split(":", 1)[1].strip()
        if not raw_sid:
            return {}
        res = self.api_request("GET", f"/api/session/{urllib.parse.quote(raw_sid, safe='')}", timeout=2.5, home=home)
        if not res.get("ok"):
            return {}
        payload = res.get("data") or {}
        info = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
        return info if isinstance(info, dict) else {}

    def get_active_session_ids(self, *, home: Path | None = None) -> set[str]:
        """Return currently running session IDs (SSE live cache first, HTTP fallback)."""
        with self._state_lock:
            if self._sse_connected and self._sse_hydrated:
                return set(self._active_sessions)
        res = self.api_request("GET", "/api/session/active", timeout=2.0, home=home)
        if not res.get("ok"):
            return set()
        payload = res.get("data") or {}
        raw = payload.get("data") if isinstance(payload, dict) else payload
        if isinstance(raw, dict):
            return {str(k).strip() for k in raw.keys() if str(k).strip()}
        if isinstance(raw, list):
            out: set[str] = set()
            for item in raw:
                if isinstance(item, str) and item.strip():
                    out.add(item.strip())
                elif isinstance(item, dict):
                    sid = str(item.get("id") or item.get("sessionID") or "").strip()
                    if sid:
                        out.add(sid)
            return out
        return set()

    def list_models(
        self,
        *,
        current_model: str = "",
        directory: str | None = None,
        refresh: bool = False,
        home: Path | None = None,
    ) -> dict[str, Any]:
        """List available models and default model from the local OpenCode v2 API (cached)."""
        raw_items: list[Any] = []
        clean_dir = (directory or "").strip()
        if not refresh and not clean_dir:
            with self._state_lock:
                if self._models_cache and (time.monotonic() - self._models_cache[0]) < self._catalog_ttl_sec:
                    raw_items = list(self._models_cache[1])
        if not raw_items and clean_dir:
            q = urllib.parse.urlencode({"location[directory]": clean_dir})
            res = self.api_request("GET", f"/api/model?{q}", timeout=4.0, home=home)
            if res.get("ok"):
                payload = res.get("data") or {}
                items = payload.get("data") if isinstance(payload, dict) else payload
                if isinstance(items, list) and items:
                    raw_items = items
        if not raw_items:
            res = self.api_request("GET", "/api/model", timeout=4.0, home=home)
            if not res.get("ok"):
                return {
                    "ok": False,
                    "current_model": "",
                    "models": [],
                    "error": str(res.get("error") or "Failed to connect to OpenCode service"),
                }
            payload = res.get("data") or {}
            items = payload.get("data") if isinstance(payload, dict) else payload
            if isinstance(items, list):
                raw_items = items
                with self._state_lock:
                    self._models_cache = (time.monotonic(), list(raw_items))

        default_ref, default_label = self.get_default_model(home=home)

        cur_pid, cur_mid = parse_model_ref(current_model or default_ref)
        cur_ref = f"{cur_pid}/{cur_mid}" if cur_pid and cur_mid else (cur_mid or default_ref)

        models: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            pid, mid = parse_model_ref(item)
            if not mid:
                continue
            ref = f"{pid}/{mid}" if pid else mid
            if ref in seen:
                continue
            seen.add(ref)
            label = format_model_label(pid, mid, str(item.get("name") or ""))
            is_selected = bool(cur_ref and (ref == cur_ref or (cur_mid and mid == cur_mid)))
            models.append({
                "id": ref,
                "name": ref,
                "label": label,
                "provider_id": pid,
                "model_id": mid,
                "selected": is_selected,
            })

        return {
            "ok": True,
            "current_model": cur_ref or default_ref,
            "current_label": default_label or cur_ref,
            "models": models,
            "message": f"Found {len(models)} models",
        }

    def switch_model(
        self,
        model_name: str,
        *,
        session_id: str | None = None,
        home: Path | None = None,
    ) -> dict[str, Any]:
        """Switch the active model for an OpenCode session via local HTTP API."""
        pid, mid = parse_model_ref(model_name)
        if not mid:
            return {"ok": False, "error_code": "invalid_model", "error": "Model name is required"}
        raw_sid = (session_id or "").strip()
        if ":" in raw_sid:
            raw_sid = raw_sid.split(":", 1)[1].strip()
        if not raw_sid:
            return {"ok": False, "error_code": "missing_session_id", "error": "Select an OpenCode session before switching models"}

        body = {"model": {"providerID": pid or "opencode", "id": mid}}
        res = self.api_request(
            "POST",
            f"/api/session/{urllib.parse.quote(raw_sid, safe='')}/model",
            body=body,
            timeout=5.0,
            home=home,
        )
        if not res.get("ok"):
            return {"ok": False, "error_code": "opencode_api_error", "error": str(res.get("error") or "Failed to switch OpenCode model")}
        ref = f"{pid or 'opencode'}/{mid}"
        with self._state_lock:
            self._session_models[raw_sid] = ref
        return {"ok": True, "currentModel": ref, "switchedTo": ref, "message": f"Switched to {ref}"}

    def create_session(
        self,
        *,
        directory: str | None = None,
        title: str | None = None,
        model: str | None = None,
        agent: str | None = None,
        home: Path | None = None,
    ) -> dict[str, Any]:
        """Create a new OpenCode v2 session at the target project location."""
        body: dict[str, Any] = {}
        clean_title = (title or "").strip()
        if clean_title:
            body["title"] = clean_title
        clean_dir = (directory or "").strip()
        if clean_dir:
            # OpenCode v2 requires `location: {directory}` (top-level `directory` is silently ignored).
            body["location"] = {"directory": clean_dir}
        if model:
            pid, mid = parse_model_ref(model)
            if mid:
                body["model"] = {"providerID": pid or "opencode", "id": mid}
        clean_agent = (agent or "").strip()
        if clean_agent:
            body["agent"] = clean_agent
        res = self.api_request("POST", "/api/session", body=body, timeout=6.0, home=home)
        if not res.get("ok"):
            return res
        payload = res.get("data") or {}
        sess = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
        sid = str(sess.get("id") or "") if isinstance(sess, dict) else ""
        return {"ok": bool(sid), "session_id": sid, "data": sess, "error": "" if sid else "No session ID returned"}

    def list_commands(self, *, directory: str | None = None, home: Path | None = None) -> list[dict[str, str]]:
        """Query built-in/custom slash commands from the local OpenCode v2 server."""
        path = "/api/command"
        clean_dir = (directory or "").strip()
        if clean_dir:
            path += "?" + urllib.parse.urlencode({"location[directory]": clean_dir})
        res = self.api_request("GET", path, timeout=3.0, home=home)
        if not res.get("ok"):
            return []
        payload = res.get("data") or {}
        raw = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(raw, list):
            return []
        out: list[dict[str, str]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if name:
                out.append({"name": name, "description": str(item.get("description") or "").strip()})
        return out

    def send_prompt(
        self,
        session_id: str,
        text: str,
        *,
        delivery: str = "steer",
        files: list[dict[str, str]] | None = None,
        skills: list[str] | None = None,
        home: Path | None = None,
    ) -> dict[str, Any]:
        """Send a prompt, native mode/command, or attachment to an OpenCode v2 session."""
        raw_sid = (session_id or "").strip()
        if ":" in raw_sid:
            raw_sid = raw_sid.split(":", 1)[1].strip()
        if not raw_sid:
            return {"ok": False, "error_code": "missing_session_id", "error": "Missing session ID"}

        clean_text, parsed_files = extract_file_attachments(text)
        merged_files = list(files or []) + parsed_files
        sid_q = urllib.parse.quote(raw_sid, safe="")
        eff_delivery = delivery if delivery in ("steer", "queue") else "steer"

        # Parse explicit slash tokens (from `skills` chips or leading command) for native v2 endpoints.
        raw_tokens = [str(s).strip() for s in (skills or []) if str(s).strip()]
        prompt_body = clean_text
        if not raw_tokens and prompt_body.startswith("/"):
            first, _, rest = prompt_body.partition(" ")
            cand = first.lstrip("/").strip().lower()
            if cand in ("compact", "plan", "goal", "review", "init", "automation"):
                raw_tokens = [f"/{cand}"]
                prompt_body = rest.strip()

        skill_attachments: list[dict[str, str]] = []
        native_cmd = ""
        switch_plan = False
        run_compact = False
        known_commands = {"goal", "review", "init", "automation"}

        for tok in raw_tokens:
            name = tok.lstrip("/$").strip()
            low = name.lower()
            if low == "compact":
                run_compact = True
            elif low == "plan":
                switch_plan = True
            elif low in known_commands and not native_cmd:
                native_cmd = low
            elif name:
                skill_attachments.append({"id": low})

        if switch_plan:
            ag_res = self.api_request(
                "POST",
                f"/api/session/{sid_q}/agent",
                body={"agent": "plan"},
                timeout=5.0,
                home=home,
            )
            if not ag_res.get("ok"):
                return ag_res
            if not prompt_body and not merged_files and not skill_attachments and not native_cmd and not run_compact:
                return ag_res

        if run_compact and not prompt_body and not merged_files and not skill_attachments and not native_cmd:
            return self.api_request(
                "POST",
                f"/api/session/{sid_q}/compact",
                body={"delivery": eff_delivery},
                timeout=8.0,
                home=home,
            )

        if native_cmd:
            cmd_body: dict[str, Any] = {
                "name": native_cmd,
                "text": prompt_body or "",
                "delivery": eff_delivery,
            }
            if merged_files:
                cmd_body["files"] = merged_files
            if skill_attachments:
                cmd_body["skills"] = skill_attachments
            return self.api_request(
                "POST",
                f"/api/session/{sid_q}/command",
                body=cmd_body,
                timeout=10.0,
                home=home,
            )

        body: dict[str, Any] = {"text": prompt_body if (prompt_body or merged_files or skill_attachments) else text}
        if merged_files:
            body["files"] = merged_files
        if skill_attachments:
            body["skills"] = skill_attachments
        body["delivery"] = eff_delivery
        return self.api_request(
            "POST",
            f"/api/session/{sid_q}/prompt",
            body=body,
            timeout=10.0,
            home=home,
        )

    def reply_form(
        self,
        session_id: str,
        form_id: str,
        answer: dict[str, Any],
        *,
        home: Path | None = None,
    ) -> dict[str, Any]:
        """Reply to a pending OpenCode v2 interactive form/question."""
        raw_sid = (session_id or "").strip()
        if ":" in raw_sid:
            raw_sid = raw_sid.split(":", 1)[1].strip()
        fid = (form_id or "").strip()
        if not raw_sid or not fid:
            return {"ok": False, "error_code": "missing_form_id", "error": "Missing session ID or form ID"}
        return self.api_request(
            "POST",
            f"/api/session/{urllib.parse.quote(raw_sid, safe='')}/form/{urllib.parse.quote(fid, safe='')}/reply",
            body={"answer": answer},
            timeout=5.0,
            home=home,
        )

    def reply_permission(
        self,
        session_id: str,
        request_id: str,
        decision: str,
        *,
        message: str = "",
        home: Path | None = None,
    ) -> dict[str, Any]:
        """Reply to a pending OpenCode v2 permission request (once / always / reject)."""
        raw_sid = (session_id or "").strip()
        if ":" in raw_sid:
            raw_sid = raw_sid.split(":", 1)[1].strip()
        req_id = (request_id or "").strip()
        if not raw_sid or not req_id:
            return {"ok": False, "error_code": "missing_request_id", "error": "Missing session ID or permission request ID"}
        dec = (decision or "").strip().lower()
        if dec in ("allow", "approve", "yes", "ok"):
            dec = "once"
        elif dec in ("deny", "cancel", "no"):
            dec = "reject"
        if dec not in ("once", "always", "reject"):
            dec = "once"
        body: dict[str, Any] = {"decision": dec}
        clean_msg = (message or "").strip()
        if clean_msg:
            body["message"] = clean_msg
        return self.api_request(
            "POST",
            f"/api/session/{urllib.parse.quote(raw_sid, safe='')}/permission/{urllib.parse.quote(req_id, safe='')}/reply",
            body=body,
            timeout=5.0,
            home=home,
        )

    def interrupt_session(self, session_id: str, *, home: Path | None = None) -> dict[str, Any]:
        """Interrupt/stop generation on an OpenCode v2 session."""
        raw_sid = (session_id or "").strip()
        if ":" in raw_sid:
            raw_sid = raw_sid.split(":", 1)[1].strip()
        if not raw_sid:
            return {"ok": False, "error_code": "missing_session_id", "error": "Missing OpenCode session ID"}
        res = self.api_request(
            "POST",
            f"/api/session/{urllib.parse.quote(raw_sid, safe='')}/interrupt",
            body=None,
            timeout=5.0,
            home=home,
        )
        return {
            "ok": bool(res.get("ok")),
            "message": "Interrupted" if res.get("ok") else str(res.get("error") or "Interrupt failed"),
        }

    def list_skills(self, *, home: Path | None = None) -> list[dict[str, str]]:
        """Query skills registered in the local OpenCode v2 server (SSE-invalidated cache)."""
        with self._state_lock:
            if self._skills_cache and (time.monotonic() - self._skills_cache[0]) < self._catalog_ttl_sec:
                return list(self._skills_cache[1])
        res = self.api_request("GET", "/api/skill", timeout=3.0, home=home)
        if not res.get("ok"):
            return []
        payload = res.get("data") or {}
        raw = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(raw, list):
            return []
        out: list[dict[str, str]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            skill_id = str(item.get("id") or item.get("name") or "").strip()
            display_name = str(item.get("name") or skill_id).strip()
            if not skill_id:
                continue
            desc = str(item.get("description") or "").strip()
            if len(desc) > 90:
                desc = desc[:89].rstrip() + "…"
            out.append({
                "id": skill_id,
                "name": display_name,
                "trigger": "/",
                "token": f"/{skill_id}",
                "description": desc,
                "source": "opencode",
            })
        with self._state_lock:
            self._skills_cache = (time.monotonic(), list(out))
        return out

    def list_mcps(self, *, home: Path | None = None) -> list[dict[str, str]]:
        """Query configured MCP servers from the local OpenCode v2 server (SSE-invalidated cache)."""
        with self._state_lock:
            if self._mcps_cache and (time.monotonic() - self._mcps_cache[0]) < self._catalog_ttl_sec:
                return list(self._mcps_cache[1])
        res = self.api_request("GET", "/api/mcp", timeout=3.0, home=home)
        if not res.get("ok"):
            return []
        payload = res.get("data") or {}
        raw = payload.get("data") if isinstance(payload, dict) else payload
        out: list[dict[str, str]] = []
        if isinstance(raw, dict):
            for name, cfg in raw.items():
                clean = str(name or "").strip()
                if not clean:
                    continue
                status = str(cfg.get("status") or "") if isinstance(cfg, dict) else ""
                out.append({
                    "id": clean,
                    "name": clean,
                    "source": "opencode",
                    "description": status or "OpenCode MCP",
                })
        elif isinstance(raw, list):
            for item in raw:
                if not isinstance(item, dict):
                    continue
                clean = str(item.get("name") or item.get("id") or "").strip()
                if not clean:
                    continue
                status = str(item.get("status") or "").strip()
                out.append({
                    "id": clean,
                    "name": clean,
                    "source": "opencode",
                    "description": status or "OpenCode MCP",
                })
        with self._state_lock:
            self._mcps_cache = (time.monotonic(), list(out))
        return out

    def find_pending_prompt(
        self,
        session_id: str | None = None,
        *,
        home: Path | None = None,
    ) -> dict[str, Any] | None:
        """Return any pending permission request or interactive form (SSE cache first, HTTP fallback)."""
        sid = (session_id or "").strip()
        if ":" in sid:
            sid = sid.split(":", 1)[1].strip()

        # Fast path: serve instantaneously from live SSE cache when connected & hydrated.
        with self._state_lock:
            sse_ok = bool(self._sse_connected and self._sse_hydrated)
            if sse_ok:
                for p in self._pending_permissions.values():
                    if not sid or p.get("session_id") == sid:
                        return dict(p)
                for f in self._pending_forms.values():
                    if not sid or f.get("session_id") == sid:
                        return dict(f)

        perm_path = f"/api/session/{urllib.parse.quote(sid, safe='')}/permission" if sid else "/api/permission/request"
        res = self.api_request("GET", perm_path, timeout=2.5, home=home)
        if res.get("ok"):
            payload = res.get("data") or {}
            items = payload.get("data") if isinstance(payload, dict) else payload
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    item_sid = str(item.get("sessionID") or item.get("session_id") or "").strip()
                    if sid and item_sid and item_sid != sid:
                        continue
                    return self._normalize_permission_item(item, fallback_sid=sid)

        form_path = f"/api/session/{urllib.parse.quote(sid, safe='')}/form" if sid else "/api/form"
        f_res = self.api_request("GET", form_path, timeout=2.5, home=home)
        if f_res.get("ok"):
            f_payload = f_res.get("data") or {}
            f_items = f_payload.get("data") if isinstance(f_payload, dict) else f_payload
            if isinstance(f_items, list):
                for form in f_items:
                    if not isinstance(form, dict):
                        continue
                    form_sid = str(form.get("sessionID") or form.get("session_id") or sid).strip()
                    if sid and form_sid and form_sid != sid:
                        continue
                    norm_f = self._normalize_form_item(form, fallback_sid=sid)
                    if norm_f:
                        return norm_f
        return None
