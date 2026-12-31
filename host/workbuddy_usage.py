#!/usr/bin/env python3
"""Read WorkBuddy's own credit balance without sending an AI prompt or touching the UI.

WorkBuddy ships a localhost-only WBIPC broker (``~/.workbuddy/wbipc/endpoint.json``).
Its ``wb.request/http.fetch`` pipe forwards a relative backend path using the
already-authenticated desktop session, so we can ask the official billing summary
for ``TotalCredits`` with zero popups, zero focus stealing and no token handling.

The handshake is deliberately small and defensive: a fresh client nonce, an
HMAC-SHA256 proof derived from the local ticket, a strict protocol check, and a
hard socket timeout. Any failure degrades to the last persisted snapshot with
``stale=True`` so the phone keeps showing a useful number while offline.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any

from version import APP_VERSION

WBIPC_PROTOCOL = 1
WBIPC_PIPE = "wb.request"
WBIPC_METHOD = "http.fetch"
BILLING_SUMMARY_PATH = "/billing/meter/get-user-resource-summary"
SOCKET_TIMEOUT_SEC = 4.0
CACHE_TTL_SEC = 45.0
_LOCK = threading.Lock()
_CACHE: dict[str, Any] | None = None
_CACHE_AT = 0.0


class WorkBuddyUsageError(RuntimeError):
    """WorkBuddy credit snapshot could not be read."""


def _config_dir() -> Path:
    from adapters.base import resolve_dir_safe

    override = (os.environ.get("WORKBUDDY_CONFIG_DIR") or "").strip()
    return resolve_dir_safe(Path(override) if override else Path.home() / ".workbuddy")


def _snapshot_path() -> Path:
    return Path.home() / ".voport" / "last_workbuddy_credits.json"


def _endpoint_info(config_dir: Path | None = None) -> tuple[str, str]:
    path = (config_dir or _config_dir()) / "wbipc" / "endpoint.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise WorkBuddyUsageError(f"本地服务未就绪：{type(exc).__name__}") from exc
    endpoint = str(data.get("endpoint") or "")
    ticket = str(data.get("ticket") or "")
    if not endpoint or not ticket:
        raise WorkBuddyUsageError("本地服务未就绪：缺少连接信息")
    return endpoint, ticket


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _ticket_id(ticket: str) -> str:
    return hashlib.sha256(ticket.encode("utf-8")).hexdigest()[:16]


def _transcript(role: str, endpoint: str, client_nonce: str, server_nonce: str) -> bytes:
    parts = [
        (b"wbipc-s" if role == "server" else b"wbipc-c"),
        str(WBIPC_PROTOCOL).encode("utf-8"),
        endpoint.encode("utf-8"),
        client_nonce.encode("utf-8"),
        server_nonce.encode("utf-8"),
    ]
    return b"".join(len(p).to_bytes(4, "big") + p for p in parts)


def _proof(ticket: str, role: str, endpoint: str, client_nonce: str, server_nonce: str) -> str:
    mac = hmac.new(
        ticket.encode("utf-8"),
        _transcript(role, endpoint, client_nonce, server_nonce),
        hashlib.sha256,
    )
    return _b64url(mac.digest())


class _FrameChannel:
    """Newline-delimited JSON frames over a unix socket or a Windows named pipe."""

    def __init__(self, endpoint: str):
        self._sock: socket.socket | None = None
        self._file: Any = None
        if endpoint.startswith("\\\\.\\pipe\\"):
            # Windows named pipes are opened like files; guard open() with a hard timeout
            # so a hung desktop broker can never deadlock the caller or global _LOCK.
            box: list[Any] = []
            err: list[BaseException] = []

            def _open_pipe() -> None:
                try:
                    box.append(open(endpoint, "r+b", buffering=0))
                except BaseException as exc:
                    err.append(exc)

            t = threading.Thread(target=_open_pipe, name="wbipc-pipe-open", daemon=True)
            t.start()
            t.join(SOCKET_TIMEOUT_SEC)
            if t.is_alive():
                raise WorkBuddyUsageError("本地服务命名管道连接超时")
            if err:
                raise err[0]
            self._file = box[0]
        else:
            if not hasattr(socket, "AF_UNIX"):
                raise WorkBuddyUsageError("当前系统不支持本地套接字")
            self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._sock.settimeout(SOCKET_TIMEOUT_SEC)
            self._sock.connect(endpoint)

    def send(self, obj: dict[str, Any]) -> None:
        line = (json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8")
        if self._sock is not None:
            self._sock.sendall(line)
        else:
            self._file.write(line)

    def recv(self) -> dict[str, Any]:
        if self._sock is not None:
            buf = bytearray()
            while b"\n" not in buf:
                chunk = self._sock.recv(65536)
                if not chunk:
                    raise WorkBuddyUsageError("本地服务连接已关闭")
                buf.extend(chunk)
                if len(buf) > 1_048_576:
                    raise WorkBuddyUsageError("本地服务响应过大")
            raw = bytes(buf).split(b"\n", 1)[0]
        else:
            box: list[bytes] = []
            err: list[BaseException] = []

            def _read_line() -> None:
                try:
                    box.append(self._file.readline())
                except BaseException as exc:
                    err.append(exc)

            t = threading.Thread(target=_read_line, name="wbipc-pipe-read", daemon=True)
            t.start()
            t.join(SOCKET_TIMEOUT_SEC)
            if t.is_alive():
                self.close()
                raise WorkBuddyUsageError("本地服务响应超时")
            if err:
                raise err[0]
            raw = box[0] if box else b""
            if not raw:
                raise WorkBuddyUsageError("本地服务连接已关闭")
        try:
            out = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise WorkBuddyUsageError("本地服务响应格式异常") from exc
        if not isinstance(out, dict):
            raise WorkBuddyUsageError("本地服务响应格式异常")
        return out

    def close(self) -> None:
        try:
            if self._sock is not None:
                self._sock.close()
            if self._file is not None:
                self._file.close()
        except Exception:
            pass


def _handshake(ch: _FrameChannel, endpoint: str, ticket: str) -> None:
    client_nonce = _b64url(os.urandom(16))
    ch.send({
        "type": "session_hello",
        "protocol_min": WBIPC_PROTOCOL,
        "protocol_max": WBIPC_PROTOCOL,
        "client_nonce": client_nonce,
        "ticket_id": _ticket_id(ticket),
        "client": {"kind": "voport", "id": "voport-host", "version": APP_VERSION},
    })
    challenge = ch.recv()
    if challenge.get("type") != "session_challenge" or challenge.get("protocol") != WBIPC_PROTOCOL:
        raise WorkBuddyUsageError("本地服务协议不匹配")
    server_nonce = str(challenge.get("server_nonce") or "")
    server_proof = str(challenge.get("server_proof") or "")
    expected = _proof(ticket, "server", endpoint, client_nonce, server_nonce)
    if not server_nonce or not hmac.compare_digest(expected, server_proof):
        raise WorkBuddyUsageError("本地服务校验失败")
    ch.send({
        "type": "session_prove",
        "client_proof": _proof(ticket, "client", endpoint, client_nonce, server_nonce),
    })
    ack = ch.recv()
    if ack.get("type") != "session_hello_ack":
        raise WorkBuddyUsageError("本地服务握手被拒绝")


def _rpc(ch: _FrameChannel, req_id: int, method: str, params: dict[str, Any], mode: str = "") -> dict[str, Any]:
    frame: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}
    if mode:
        frame["mode"] = mode
    ch.send(frame)
    reply = ch.recv()
    if reply.get("error"):
        detail = reply["error"]
        raise WorkBuddyUsageError(f"本地服务调用失败：{detail.get('message') or detail.get('code')}")
    return dict(reply.get("result") or {})


def _num(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        out = float(value)
        return out if out == out and abs(out) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _fetch_summary(config_dir: Path | None = None) -> dict[str, Any]:
    endpoint, ticket = _endpoint_info(config_dir=config_dir)
    ch = _FrameChannel(endpoint)
    try:
        _handshake(ch, endpoint, ticket)
        pipes = _rpc(ch, 1, "broker/ListPipes", {}).get("pipes") or []
        if WBIPC_PIPE not in pipes:
            raise WorkBuddyUsageError("WorkBuddy 未开放本地请求通道")
        _rpc(ch, 2, "broker/GetPipe", {"pipe": WBIPC_PIPE})
        body = base64.b64encode(b"{}").decode("ascii")
        result = _rpc(
            ch,
            3,
            f"c:{WBIPC_PIPE}/{WBIPC_METHOD}",
            {
                "method": "POST",
                "path": BILLING_SUMMARY_PATH,
                "headers": {"content-type": "application/json", "accept": "application/json"},
                "body_b64": body,
            },
            mode="call",
        )
        if result.get("status") != 200:
            raise WorkBuddyUsageError(f"积分接口返回 {result.get('status')}")
        raw = base64.b64decode(str(result.get("body_b64") or ""))
        payload = json.loads(raw.decode("utf-8", "replace"))
        if payload.get("code") not in (0, "0"):
            raise WorkBuddyUsageError("积分接口返回异常")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise WorkBuddyUsageError("积分接口缺少数据")
        return data
    finally:
        ch.close()


def _parse_summary(data: dict[str, Any]) -> dict[str, Any]:
    credits = _num(data.get("TotalCredits"))
    if credits is None:
        raise WorkBuddyUsageError("积分接口缺少余额")
    groups: list[dict[str, Any]] = []
    total = 0.0
    used = 0.0
    for item in data.get("CreditGroups") or []:
        if not isinstance(item, dict):
            continue
        g_total = _num(item.get("CycleTotalCapacity")) or 0.0
        g_left = _num(item.get("CycleRemainCapacity")) or 0.0
        g_used = _num(item.get("CycleUsedCapacity"))
        total += g_total
        used += g_used if g_used is not None else max(0.0, g_total - g_left)
        if g_total <= 0 and g_left <= 0:
            continue
        groups.append({
            "kind": str(item.get("Kind") or ""),
            "name": str(item.get("Name") or ""),
            "remaining": round(g_left, 2),
            "total": round(g_total, 2),
        })
    if total <= 0:
        for item in data.get("Packages") or []:
            if isinstance(item, dict):
                total += _num(item.get("CycleTotalCapacity")) or 0.0
    remaining_pct = round(max(0.0, min(100.0, credits / total * 100.0)), 1) if total > 0 else None
    return {
        "ok": True,
        "stale": False,
        "error": None,
        "source": "WorkBuddy 本地服务",
        "credits": round(credits, 2),
        "credits_total": round(total, 2),
        "credits_used": round(used, 2),
        "remaining_pct": remaining_pct,
        "plan": str(data.get("SubscriptionPackageName") or ""),
        "is_paid_user": bool(data.get("IsPaidUser")),
        "groups": groups,
    }


def _load_snapshot() -> dict[str, Any] | None:
    try:
        data = json.loads(_snapshot_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("ok") else None
    except Exception:
        return None


def _save_snapshot(result: dict[str, Any]) -> None:
    try:
        path = _snapshot_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


def _unavailable(message: str) -> dict[str, Any]:
    snap = _load_snapshot()
    if snap is not None:
        out = dict(snap)
        out["stale"] = True
        out["error"] = message
        return out
    return {
        "ok": False,
        "stale": True,
        "error": message,
        "source": "WorkBuddy 本地服务",
        "credits": None,
        "credits_total": None,
        "credits_used": None,
        "remaining_pct": None,
        "plan": "",
        "is_paid_user": False,
        "groups": [],
    }


_AI_CACHE: dict[str, Any] | None = None
_AI_CACHE_AT: float = 0.0
_AI_LOCK = threading.Lock()


def read_workbuddy_ai_credits(force: bool = False) -> dict[str, Any]:
    """Return the international WorkBuddy AI credit snapshot from ~/.workbuddy-ai/wbipc."""
    global _AI_CACHE, _AI_CACHE_AT
    with _AI_LOCK:
        if (
            not force
            and _AI_CACHE is not None
            and (time.monotonic() - _AI_CACHE_AT) < CACHE_TTL_SEC
        ):
            return dict(_AI_CACHE)
        from adapters.base import resolve_dir_safe

        cfg_override = (os.environ.get("WORKBUDDY_AI_CONFIG_DIR") or "").strip()
        cfg_dir = resolve_dir_safe(Path(cfg_override) if cfg_override else (Path.home() / ".workbuddy-ai"))
        snap_path = Path.home() / ".voport" / "last_workbuddy_ai_credits.json"
        try:
            result = _parse_summary(_fetch_summary(config_dir=cfg_dir))
            result["source"] = "WorkBuddy AI 本地服务"
            try:
                snap_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = snap_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
                tmp.replace(snap_path)
            except Exception:
                pass
        except Exception as exc:
            detail = str(exc) or type(exc).__name__
            snap = None
            try:
                raw = json.loads(snap_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and raw.get("ok"):
                    snap = raw
            except Exception:
                pass
            if snap is not None:
                result = dict(snap)
                result["stale"] = True
                result["error"] = f"WorkBuddy AI 积分暂不可用：{detail}"
            else:
                result = {
                    "ok": False,
                    "stale": True,
                    "error": f"WorkBuddy AI 积分暂不可用：{detail}",
                    "source": "WorkBuddy AI 本地服务",
                    "credits": None,
                    "credits_total": None,
                    "credits_used": None,
                    "remaining_pct": None,
                    "plan": "",
                    "is_paid_user": False,
                    "groups": [],
                }
        _AI_CACHE = result
        _AI_CACHE_AT = time.monotonic()
        return dict(result)


def read_workbuddy_credits(force: bool = False) -> dict[str, Any]:
    """Return the WorkBuddy credit snapshot (cached, single-flight, offline-safe)."""
    global _CACHE, _CACHE_AT
    with _LOCK:
        if (
            not force
            and _CACHE is not None
            and (time.monotonic() - _CACHE_AT) < CACHE_TTL_SEC
        ):
            return dict(_CACHE)
        try:
            result = _parse_summary(_fetch_summary())
            _save_snapshot(result)
        except Exception as exc:
            detail = str(exc) or type(exc).__name__
            result = _unavailable(f"WorkBuddy 积分暂不可用：{detail}")
        _CACHE = result
        _CACHE_AT = time.monotonic()
        return dict(result)
