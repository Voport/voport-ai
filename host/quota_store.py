"""VoPort built-in SQLite quota store (`~/.voport/voport.db`) and custom provider/relay balance engine.

Zero external dependencies (Python stdlib `sqlite3` in WAL mode, `0600` permissions).
Supports 5 built-in templates:
  1. `deepseek`     — DeepSeek official (`GET https://api.deepseek.com/user/balance`)
  2. `openrouter`   — OpenRouter (`GET https://openrouter.ai/api/v1/credits`)
  3. `siliconflow`  — SiliconFlow / 硅基流动 (`GET https://api.siliconflow.cn/v1/user/info`)
  4. `newapi`       — One API / New API / OpenAI-compatible relay
                      (tries `<base>/api/user/self` and `<base>/v1/dashboard/billing/subscription` + `/usage`)
  5. `custom`       — Custom HTTP JSON endpoint with configurable header & JSON path (e.g. `data.balance`)
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path.home() / ".voport" / "voport.db"

PROVIDER_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "name": "DeepSeek 官方",
        "default_base_url": "https://api.deepseek.com",
        "currency": "CNY",
        "currency_symbol": "¥",
        "needs_base_url": False,
        "key_placeholder": "sk-...",
        "hint": "DeepSeek 开放平台 API Key，调用官方 /user/balance 查询实时余额",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "default_base_url": "https://openrouter.ai",
        "currency": "USD",
        "currency_symbol": "$",
        "needs_base_url": False,
        "key_placeholder": "sk-or-v1-...",
        "hint": "OpenRouter API Key，查询总充值与已用美元额度",
    },
    {
        "id": "siliconflow",
        "name": "硅基流动 (SiliconFlow)",
        "default_base_url": "https://api.siliconflow.cn",
        "currency": "CNY",
        "currency_symbol": "¥",
        "needs_base_url": False,
        "key_placeholder": "sk-...",
        "hint": "硅基流动 API Key，查询账户剩余余额",
    },
    {
        "id": "newapi",
        "name": "One API / New API 兼容接口",
        "default_base_url": "https://api.example.com",
        "currency": "USD",
        "currency_symbol": "$",
        "needs_base_url": True,
        "key_placeholder": "sk-... 或 System Access Token",
        "hint": "兼容 One API / New API 接口标准（自动探测 billing 与 /api/user/self）",
    },
    {
        "id": "custom",
        "name": "自定义 HTTP 余额接口",
        "default_base_url": "https://api.example.com/v1/balance",
        "currency": "USD",
        "currency_symbol": "$",
        "needs_base_url": True,
        "key_placeholder": "Bearer Token / API Key",
        "hint": "任意返回 JSON 的余额接口，可自定义 JSON 路径（如 data.balance）与货币符号",
    },
]

_TEMPLATE_BY_ID = {t["id"]: t for t in PROVIDER_TEMPLATES}
_CURRENCY_SYMBOLS = {"CNY": "¥", "RMB": "¥", "USD": "$", "EUR": "€"}


def mask_secret(secret: str) -> str:
    s = str(secret or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}…{s[-4:]}"


def mask_email(email: str) -> str:
    s = str(email or "").strip()
    if not s:
        return ""
    if "@" not in s:
        return s[:2] + "***" if len(s) > 2 else s
    local, domain = s.split("@", 1)
    keep = 2 if len(local) >= 4 else 1
    return f"{local[:keep]}***@{domain}"


def _json_path_get(obj: Any, path_expr: str) -> Any:
    """Resolve dot-separated JSON path such as `data.balance` or `balance_infos.0.total_balance`."""
    cur = obj
    for part in (path_expr or "").split("."):
        key = part.strip()
        if not key:
            continue
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        elif isinstance(cur, list):
            try:
                cur = cur[int(key)]
            except Exception:
                return None
        else:
            return None
    return cur


def _to_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        return round(float(val), 2)
    except (TypeError, ValueError):
        return None


def _http_get_json(url: str, headers: dict[str, str], timeout: float = 6.0) -> Any:
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("Invalid provider URL: only http:// and https:// are allowed")
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def query_provider_balance(provider: dict[str, Any], timeout: float = 6.0) -> dict[str, Any]:
    """Query live balance for a single provider config dict."""
    pid = str(provider.get("id") or "")
    name = str(provider.get("name") or "未命名额度源").strip()
    template = str(provider.get("template") or "custom").strip().lower()
    base_url = str(provider.get("base_url") or "").strip().rstrip("/")
    api_key = str(provider.get("api_key") or "").strip()
    extra = provider.get("extra") if isinstance(provider.get("extra"), dict) else {}
    agent_id = str(provider.get("agent_id") or "").strip()

    if not api_key and template != "custom":
        return {
            "ok": False,
            "stale": False,
            "id": pid,
            "name": name,
            "template": template,
            "agent_id": agent_id,
            "error": "缺少 API Key",
            "credits": None,
        }

    base_headers = {
        "Accept": "application/json",
        "User-Agent": "VoPort/1.4",
    }
    if api_key:
        auth_header = str(extra.get("auth_header") or "Authorization").strip() or "Authorization"
        auth_prefix = str(extra.get("auth_prefix") if "auth_prefix" in extra else "Bearer ").strip()
        base_headers[auth_header] = f"{auth_prefix} {api_key}".strip() if auth_prefix else api_key
    user_id_hdr = str(extra.get("user_id") or "").strip()
    if user_id_hdr:
        base_headers["New-Api-User"] = user_id_hdr
        base_headers["Rix-Api-User"] = user_id_hdr

    try:
        if template == "deepseek":
            url = f"{base_url or 'https://api.deepseek.com'}/user/balance"
            payload = _http_get_json(url, base_headers, timeout=timeout)
            infos = payload.get("balance_infos") if isinstance(payload, dict) else None
            if not isinstance(infos, list) or not infos:
                raise RuntimeError("返回中无 balance_infos")
            chosen = next(
                (x for x in infos if isinstance(x, dict) and str(x.get("currency") or "").upper() in ("CNY", "RMB")),
                infos[0],
            )
            cur = str(chosen.get("currency") or "CNY").upper()
            sym = _CURRENCY_SYMBOLS.get(cur, f"{cur} ")
            total_bal = _to_float(chosen.get("total_balance")) or 0.0
            granted = _to_float(chosen.get("granted_balance")) or 0.0
            topup = _to_float(chosen.get("topped_up_balance")) or 0.0
            avail = bool(payload.get("is_available", total_bal > 0))
            return {
                "ok": True,
                "stale": False,
                "error": None,
                "id": pid,
                "name": name,
                "template": template,
                "agent_id": agent_id,
                "source": f"VoPort · {name}",
                "is_available": avail,
                "credits": total_bal,
                "credits_total": None,
                "remaining_pct": 100.0 if avail and total_bal > 0 else 0.0,
                "currency": cur,
                "currency_symbol": sym,
                "granted_balance": granted,
                "topped_up_balance": topup,
                "plan": f"按量付费 · {cur}",
            }

        if template == "openrouter":
            url = f"{base_url or 'https://openrouter.ai'}/api/v1/credits"
            payload = _http_get_json(url, base_headers, timeout=timeout)
            data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
            total_credits = _to_float(data.get("total_credits"))
            total_usage = _to_float(data.get("total_usage")) or 0.0
            if total_credits is None:
                raise RuntimeError("返回中无 total_credits")
            rem = round(max(0.0, total_credits - total_usage), 2)
            pct = round((rem / total_credits) * 100.0, 1) if total_credits > 0 else 0.0
            return {
                "ok": True,
                "stale": False,
                "error": None,
                "id": pid,
                "name": name,
                "template": template,
                "agent_id": agent_id,
                "source": f"VoPort · {name}",
                "is_available": rem > 0,
                "credits": rem,
                "credits_total": total_credits,
                "remaining_pct": pct,
                "currency": "USD",
                "currency_symbol": "$",
                "topped_up_balance": rem,
                "granted_balance": 0.0,
                "plan": f"已用 ${total_usage:.2f} / ${total_credits:.2f}",
            }

        if template == "siliconflow":
            url = f"{base_url or 'https://api.siliconflow.cn'}/v1/user/info"
            payload = _http_get_json(url, base_headers, timeout=timeout)
            data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
            bal = _to_float(data.get("totalBalance") if "totalBalance" in data else data.get("balance"))
            if bal is None:
                raise RuntimeError("返回中无 totalBalance / balance")
            charge = _to_float(data.get("chargeBalance"))
            gift = _to_float(data.get("balance"))
            return {
                "ok": True,
                "stale": False,
                "error": None,
                "id": pid,
                "name": name,
                "template": template,
                "agent_id": agent_id,
                "source": f"VoPort · {name}",
                "is_available": bal > 0,
                "credits": bal,
                "credits_total": None,
                "remaining_pct": 100.0 if bal > 0 else 0.0,
                "currency": "CNY",
                "currency_symbol": "¥",
                "topped_up_balance": charge if charge is not None else bal,
                "granted_balance": gift if (charge is not None and gift is not None) else 0.0,
                "plan": "按量付费 · CNY",
            }

        if template == "newapi":
            if not base_url:
                raise RuntimeError("请填写 API 接口地址（Base URL）")
            # Strategy 1: OpenAI-compatible billing subscription + usage (works with standard sk- key)
            last_err = None
            try:
                sub = _http_get_json(f"{base_url}/v1/dashboard/billing/subscription", base_headers, timeout=timeout)
                hard_limit = _to_float(sub.get("hard_limit_usd") or sub.get("system_hard_limit_usd"))
                if hard_limit is not None:
                    now_ts = int(time.time())
                    start_dt = time.strftime("%Y-%m-%d", time.gmtime(now_ts - 90 * 86400))
                    end_dt = time.strftime("%Y-%m-%d", time.gmtime(now_ts + 86400))
                    used_usd = 0.0
                    try:
                        usage = _http_get_json(
                            f"{base_url}/v1/dashboard/billing/usage?start_date={start_dt}&end_date={end_dt}",
                            base_headers,
                            timeout=timeout,
                        )
                        tu = _to_float(usage.get("total_usage"))
                        if tu is not None:
                            used_usd = round(tu / 100.0, 2)
                    except Exception:
                        pass
                    rem = round(max(0.0, hard_limit - used_usd), 2)
                    pct = round((rem / hard_limit) * 100.0, 1) if hard_limit > 0 else 0.0
                    cur = str(extra.get("currency") or "USD").upper()
                    sym = str(extra.get("currency_symbol") or _CURRENCY_SYMBOLS.get(cur, "$"))
                    return {
                        "ok": True,
                        "stale": False,
                        "error": None,
                        "id": pid,
                        "name": name,
                        "template": template,
                        "agent_id": agent_id,
                        "source": f"VoPort · {name}",
                        "is_available": rem > 0,
                        "credits": rem,
                        "credits_total": hard_limit,
                        "remaining_pct": pct,
                        "currency": cur,
                        "currency_symbol": sym,
                        "topped_up_balance": rem,
                        "granted_balance": 0.0,
                        "plan": f"已用 {sym}{used_usd:.2f} / {sym}{hard_limit:.2f}",
                    }
            except Exception as exc:
                last_err = exc

            # Strategy 2: New API / One API `/api/user/self` (works with System Access Token + New-Api-User)
            try:
                self_res = _http_get_json(f"{base_url}/api/user/self", base_headers, timeout=timeout)
                udata = self_res.get("data") if isinstance(self_res, dict) and isinstance(self_res.get("data"), dict) else {}
                raw_q = _to_float(udata.get("quota"))
                raw_used = _to_float(udata.get("used_quota")) or 0.0
                if raw_q is not None:
                    # One API / New API default quota unit: 500000 = $1
                    unit = _to_float(extra.get("quota_per_unit")) or 500000.0
                    rem = round(raw_q / unit, 2)
                    used = round(raw_used / unit, 2)
                    total = round(rem + used, 2) if used > 0 else None
                    pct = round((rem / total) * 100.0, 1) if total and total > 0 else (100.0 if rem > 0 else 0.0)
                    cur = str(extra.get("currency") or "USD").upper()
                    sym = str(extra.get("currency_symbol") or _CURRENCY_SYMBOLS.get(cur, "$"))
                    return {
                        "ok": True,
                        "stale": False,
                        "error": None,
                        "id": pid,
                        "name": name,
                        "template": template,
                        "agent_id": agent_id,
                        "source": f"VoPort · {name}",
                        "is_available": rem > 0,
                        "credits": rem,
                        "credits_total": total,
                        "remaining_pct": pct,
                        "currency": cur,
                        "currency_symbol": sym,
                        "topped_up_balance": rem,
                        "granted_balance": 0.0,
                        "plan": f"已用 {sym}{used:.2f}",
                    }
            except Exception as exc:
                last_err = exc
            raise RuntimeError(f"API 余额查询失败：{last_err}")

        # template == "custom"
        if not base_url:
            raise RuntimeError("请填写接口 URL")
        payload = _http_get_json(base_url, base_headers, timeout=timeout)
        jpath = str(extra.get("json_path") or "balance").strip()
        val = _to_float(_json_path_get(payload, jpath))
        if val is None:
            raise RuntimeError(f"未在路径 `{jpath}` 读取到数值")
        cur = str(extra.get("currency") or "USD").upper()
        sym = str(extra.get("currency_symbol") or _CURRENCY_SYMBOLS.get(cur, "$"))
        total_path = str(extra.get("total_path") or "").strip()
        total_val = _to_float(_json_path_get(payload, total_path)) if total_path else None
        pct = round((val / total_val) * 100.0, 1) if (total_val and total_val > 0) else (100.0 if val > 0 else 0.0)
        return {
            "ok": True,
            "stale": False,
            "error": None,
            "id": pid,
            "name": name,
            "template": template,
            "agent_id": agent_id,
            "source": f"VoPort · {name}",
            "is_available": val > 0,
            "credits": val,
            "credits_total": total_val,
            "remaining_pct": pct,
            "currency": cur,
            "currency_symbol": sym,
            "topped_up_balance": val,
            "granted_balance": 0.0,
            "plan": f"自定义 · {cur}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "stale": True,
            "id": pid,
            "name": name,
            "template": template,
            "agent_id": agent_id,
            "source": f"VoPort · {name}",
            "error": str(exc),
            "credits": None,
        }


class QuotaStore:
    """Thread-safe WAL SQLite store for custom quota/relay providers and snapshots."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or DEFAULT_DB_PATH
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS quota_providers (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        template TEXT NOT NULL DEFAULT 'custom',
                        base_url TEXT NOT NULL DEFAULT '',
                        api_key TEXT NOT NULL DEFAULT '',
                        extra_json TEXT NOT NULL DEFAULT '{}',
                        agent_id TEXT NOT NULL DEFAULT '',
                        enabled INTEGER NOT NULL DEFAULT 1,
                        sort_order INTEGER NOT NULL DEFAULT 0,
                        created_at INTEGER NOT NULL,
                        updated_at INTEGER NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS quota_snapshots (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        provider_id TEXT NOT NULL,
                        ok INTEGER NOT NULL DEFAULT 0,
                        credits REAL,
                        credits_total REAL,
                        remaining_pct REAL,
                        currency TEXT NOT NULL DEFAULT '',
                        payload_json TEXT NOT NULL DEFAULT '{}',
                        fetched_at INTEGER NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_qsnap_pid_time
                        ON quota_snapshots(provider_id, fetched_at DESC);
                    CREATE TABLE IF NOT EXISTS upload_hashes (
                        sha256 TEXT PRIMARY KEY,
                        path TEXT NOT NULL,
                        filename TEXT NOT NULL,
                        size INTEGER NOT NULL DEFAULT 0,
                        mime TEXT NOT NULL DEFAULT '',
                        created_at INTEGER NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS codex_accounts (
                        id TEXT PRIMARY KEY,
                        account_key TEXT UNIQUE NOT NULL,
                        label TEXT NOT NULL DEFAULT '',
                        email_masked TEXT NOT NULL DEFAULT '',
                        plan_type TEXT NOT NULL DEFAULT '',
                        codex_home TEXT NOT NULL DEFAULT '',
                        is_active INTEGER NOT NULL DEFAULT 0,
                        enabled INTEGER NOT NULL DEFAULT 1,
                        snapshot_json TEXT NOT NULL DEFAULT '{}',
                        fetched_at INTEGER NOT NULL DEFAULT 0,
                        created_at INTEGER NOT NULL,
                        updated_at INTEGER NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS paired_devices (
                        device_id TEXT PRIMARY KEY,
                        device_name TEXT NOT NULL DEFAULT '',
                        token_hash TEXT NOT NULL UNIQUE,
                        created_at REAL NOT NULL,
                        last_seen REAL NOT NULL,
                        last_ip TEXT NOT NULL DEFAULT ''
                    );
                    """
                )
                conn.commit()
            finally:
                conn.close()
            try:
                os.chmod(self.db_path, 0o600)
            except OSError:
                pass

    def _row_to_dict(self, row: sqlite3.Row, *, include_secret: bool = False) -> dict[str, Any]:
        try:
            extra = json.loads(row["extra_json"] or "{}")
            if not isinstance(extra, dict):
                extra = {}
        except Exception:
            extra = {}
        raw_key = str(row["api_key"] or "")
        out: dict[str, Any] = {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "template": str(row["template"]),
            "base_url": str(row["base_url"]),
            "api_key_masked": mask_secret(raw_key),
            "has_api_key": bool(raw_key),
            "extra": extra,
            "agent_id": str(row["agent_id"] or ""),
            "enabled": bool(row["enabled"]),
            "sort_order": int(row["sort_order"] or 0),
            "created_at": int(row["created_at"] or 0),
            "updated_at": int(row["updated_at"] or 0),
        }
        if include_secret:
            out["api_key"] = raw_key
        return out

    def list_providers(self, *, include_secret: bool = False, enabled_only: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                sql = "SELECT * FROM quota_providers"
                if enabled_only:
                    sql += " WHERE enabled = 1"
                sql += " ORDER BY sort_order ASC, created_at ASC"
                rows = conn.execute(sql).fetchall()
                return [self._row_to_dict(r, include_secret=include_secret) for r in rows]
            finally:
                conn.close()

    def get_provider(self, pid: str, *, include_secret: bool = False) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM quota_providers WHERE id = ?", (pid,)).fetchone()
                return self._row_to_dict(row, include_secret=include_secret) if row else None
            finally:
                conn.close()

    def upsert_provider(self, data: dict[str, Any]) -> dict[str, Any]:
        pid = str(data.get("id") or "").strip() or f"qp_{uuid.uuid4().hex[:10]}"
        template = str(data.get("template") or "custom").strip().lower()
        if template not in _TEMPLATE_BY_ID:
            template = "custom"
        tpl = _TEMPLATE_BY_ID[template]
        name = str(data.get("name") or tpl["name"]).strip()[:64]
        base_url = str(data.get("base_url") or tpl["default_base_url"]).strip().rstrip("/")
        if base_url and not (base_url.startswith("http://") or base_url.startswith("https://")):
            raise ValueError("Invalid base_url: must start with http:// or https://")
        api_key = str(data.get("api_key") or "").strip()
        agent_id = str(data.get("agent_id") or ("dsh" if template == "deepseek" else "")).strip()
        enabled = 1 if data.get("enabled", True) else 0
        raw_sort = data.get("sort_order", 0)
        try:
            sort_order = int(0 if raw_sort in (None, "") else raw_sort)
        except (TypeError, ValueError):
            raise ValueError("Invalid sort_order: must be an integer")
        extra = data.get("extra") if isinstance(data.get("extra"), dict) else {}
        now = int(time.time())

        with self._lock:
            conn = self._connect()
            try:
                existing = conn.execute("SELECT api_key, created_at FROM quota_providers WHERE id = ?", (pid,)).fetchone()
                if existing:
                    # Keep existing secret when caller submits empty key during edit
                    final_key = api_key if api_key else str(existing["api_key"] or "")
                    conn.execute(
                        """
                        UPDATE quota_providers
                        SET name=?, template=?, base_url=?, api_key=?, extra_json=?,
                            agent_id=?, enabled=?, sort_order=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            name, template, base_url, final_key,
                            json.dumps(extra, ensure_ascii=False),
                            agent_id, enabled, sort_order, now, pid,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO quota_providers
                        (id, name, template, base_url, api_key, extra_json, agent_id, enabled, sort_order, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            pid, name, template, base_url, api_key,
                            json.dumps(extra, ensure_ascii=False),
                            agent_id, enabled, sort_order, now, now,
                        ),
                    )
                conn.commit()
                row = conn.execute("SELECT * FROM quota_providers WHERE id = ?", (pid,)).fetchone()
                return self._row_to_dict(row, include_secret=False)
            finally:
                conn.close()

    def delete_provider(self, pid: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM quota_providers WHERE id = ?", (pid,))
                conn.execute("DELETE FROM quota_snapshots WHERE provider_id = ?", (pid,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def save_snapshot(self, pid: str, result: dict[str, Any]) -> None:
        now = int(time.time())
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO quota_snapshots
                    (provider_id, ok, credits, credits_total, remaining_pct, currency, payload_json, fetched_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pid,
                        1 if result.get("ok") else 0,
                        result.get("credits"),
                        result.get("credits_total"),
                        result.get("remaining_pct"),
                        str(result.get("currency") or ""),
                        json.dumps(result, ensure_ascii=False),
                        now,
                    ),
                )
                # Keep last 200 snapshots per provider to bound DB size
                conn.execute(
                    """
                    DELETE FROM quota_snapshots
                    WHERE provider_id = ?
                      AND id NOT IN (
                        SELECT id FROM quota_snapshots
                        WHERE provider_id = ?
                        ORDER BY fetched_at DESC, id DESC
                        LIMIT 200
                      )
                    """,
                    (pid, pid),
                )
                conn.commit()
            finally:
                conn.close()

    def latest_snapshot(self, pid: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    """
                    SELECT payload_json, fetched_at
                    FROM quota_snapshots
                    WHERE provider_id = ? AND ok = 1
                    ORDER BY fetched_at DESC, id DESC
                    LIMIT 1
                    """,
                    (pid,),
                ).fetchone()
                if not row:
                    return None
                data = json.loads(row["payload_json"] or "{}")
                if isinstance(data, dict):
                    data["fetched_at_epoch"] = int(row["fetched_at"] or 0)
                    return data
            except Exception:
                return None
            finally:
                conn.close()
        return None

    def fetch_all_enabled(self, timeout: float = 6.0) -> list[dict[str, Any]]:
        providers = self.list_providers(include_secret=True, enabled_only=True)
        if not providers:
            return []

        def _run_one(p: dict[str, Any]) -> dict[str, Any]:
            res = query_provider_balance(p, timeout=timeout)
            if res.get("ok"):
                self.save_snapshot(p["id"], res)
                return res
            snap = self.latest_snapshot(p["id"])
            if snap:
                snap["stale"] = True
                snap["error"] = res.get("error")
                return snap
            return res

        if len(providers) == 1:
            return [_run_one(providers[0])]
        with ThreadPoolExecutor(max_workers=min(6, len(providers))) as pool:
            return list(pool.map(_run_one, providers))

    # ---- Upload SHA-256 deduplication index ----

    def lookup_upload_hash(self, sha256: str) -> dict[str, Any] | None:
        h = str(sha256 or "").strip().lower()
        if len(h) != 64:
            return None
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT sha256, path, filename, size, mime, created_at FROM upload_hashes WHERE sha256 = ?",
                    (h,),
                ).fetchone()
                if not row:
                    return None
                p = Path(str(row["path"]))
                if not p.is_file():
                    conn.execute("DELETE FROM upload_hashes WHERE sha256 = ?", (h,))
                    conn.commit()
                    return None
                try:
                    os.utime(p, None)
                except OSError:
                    pass
                return {
                    "sha256": str(row["sha256"]),
                    "path": str(p),
                    "filename": str(row["filename"]),
                    "size": int(row["size"] or p.stat().st_size),
                    "mime": str(row["mime"] or ""),
                    "created_at": int(row["created_at"] or 0),
                }
            finally:
                conn.close()

    def prune_upload_hashes(self, removed_paths: list[str] | None = None) -> int:
        """Delete upload_hashes rows for explicitly removed paths and any missing files on disk."""
        removed_set = {str(p) for p in (removed_paths or []) if p}
        pruned = 0
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT sha256, path FROM upload_hashes").fetchall()
                stale_hashes: list[str] = []
                for row in rows:
                    sha = str(row["sha256"])
                    p_str = str(row["path"] or "")
                    if p_str in removed_set or not p_str or not Path(p_str).is_file():
                        stale_hashes.append(sha)
                if stale_hashes:
                    conn.executemany(
                        "DELETE FROM upload_hashes WHERE sha256 = ?",
                        [(h,) for h in stale_hashes],
                    )
                    conn.commit()
                    pruned = len(stale_hashes)
            finally:
                conn.close()
        return pruned

    def record_upload_hash(self, sha256: str, path: str, filename: str, size: int, mime: str = "") -> None:
        h = str(sha256 or "").strip().lower()
        if len(h) != 64 or not path:
            return
        now = int(time.time())
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO upload_hashes
                    (sha256, path, filename, size, mime, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (h, str(path), str(filename), int(size or 0), str(mime or ""), now),
                )
                conn.commit()
            finally:
                conn.close()

    # -------------------- Multi-Account Codex Store --------------------

    def upsert_codex_account_snapshot(
        self,
        account_key: str,
        *,
        email: str = "",
        plan_type: str = "",
        workspace_name: str = "",
        codex_home: str = "",
        label: str = "",
        is_active: bool = False,
        snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        key = str(account_key or "").strip()
        if not key:
            return {}
        now = int(time.time())
        masked = mask_email(email) if email else ""
        default_label = (label or "").strip() or (workspace_name or "").strip() or masked or key[:12]
        plan = str(plan_type or (snapshot or {}).get("plan_type") or "").strip().upper()
        home_str = str(codex_home or "").strip()
        snap_payload = {}
        if isinstance(snapshot, dict):
            snap_payload = {
                "ok": bool(snapshot.get("ok")),
                "plan_type": plan or str(snapshot.get("plan_type") or ""),
                "windows": list(snapshot.get("windows") or []),
                "credits": snapshot.get("credits"),
                "has_credits": bool(snapshot.get("has_credits")),
                "unlimited": bool(snapshot.get("unlimited")),
            }
        snap_json = json.dumps(snap_payload, ensure_ascii=False)
        with self._lock:
            conn = self._connect()
            try:
                if is_active:
                    conn.execute("UPDATE codex_accounts SET is_active = 0 WHERE codex_home = ''")
                existing = conn.execute(
                    "SELECT id, label, email_masked, codex_home FROM codex_accounts WHERE account_key = ?",
                    (key,),
                ).fetchone()
                if existing:
                    acc_id = str(existing["id"])
                    final_label = (label or "").strip() or str(existing["label"] or "") or default_label
                    final_email = masked or str(existing["email_masked"] or "")
                    final_home = home_str or str(existing["codex_home"] or "")
                    conn.execute(
                        """
                        UPDATE codex_accounts
                        SET label=?, email_masked=?, plan_type=?, codex_home=?,
                            is_active=?, snapshot_json=?, fetched_at=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            final_label,
                            final_email,
                            plan,
                            final_home,
                            1 if is_active else 0,
                            snap_json,
                            now if snap_payload.get("ok") else 0,
                            now,
                            acc_id,
                        ),
                    )
                else:
                    acc_id = f"cx_{uuid.uuid4().hex[:10]}"
                    conn.execute(
                        """
                        INSERT INTO codex_accounts
                        (id, account_key, label, email_masked, plan_type, codex_home,
                         is_active, enabled, snapshot_json, fetched_at, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                        """,
                        (
                            acc_id,
                            key,
                            default_label,
                            masked,
                            plan,
                            home_str,
                            1 if is_active else 0,
                            snap_json,
                            now if snap_payload.get("ok") else 0,
                            now,
                            now,
                        ),
                    )
                conn.commit()
            finally:
                conn.close()
        return {"id": acc_id, "account_key": key, "label": default_label, "email_masked": masked, "plan_type": plan}

    def add_codex_profile(self, label: str, codex_home: str) -> dict[str, Any]:
        raw_home = str(codex_home or "").strip()
        if not raw_home:
            raise ValueError("CODEX_HOME 目录不能为空")
        expanded = str(Path(raw_home).expanduser().resolve())
        if not Path(expanded).is_dir():
            raise ValueError(f"目录不存在：{expanded}")
        key = f"profile:{expanded}"
        clean_label = str(label or "").strip() or Path(expanded).name
        return self.upsert_codex_account_snapshot(
            key,
            label=clean_label,
            codex_home=expanded,
            is_active=False,
            snapshot=None,
        )

    def delete_codex_account(self, account_id: str) -> bool:
        aid = str(account_id or "").strip()
        if not aid:
            return False
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM codex_accounts WHERE id = ?", (aid,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def list_codex_accounts(self) -> list[dict[str, Any]]:
        now = int(time.time())
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT id, account_key, label, email_masked, plan_type, codex_home,
                           is_active, enabled, snapshot_json, fetched_at, updated_at
                    FROM codex_accounts
                    WHERE enabled = 1
                    ORDER BY is_active DESC, (CASE WHEN codex_home != '' THEN 0 ELSE 1 END) ASC, updated_at DESC
                    CREATE TABLE IF NOT EXISTS paired_devices (
                        device_id TEXT PRIMARY KEY,
                        device_name TEXT NOT NULL DEFAULT '',
                        token_hash TEXT NOT NULL UNIQUE,
                        created_at REAL NOT NULL,
                        last_seen REAL NOT NULL,
                        last_ip TEXT NOT NULL DEFAULT ''
                    );
                    """
                ).fetchall()
            finally:
                conn.close()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                snap = json.loads(r["snapshot_json"] or "{}")
                if not isinstance(snap, dict):
                    snap = {}
            except Exception:
                snap = {}
            fetched_at = int(r["fetched_at"] or 0)
            has_home = bool(str(r["codex_home"] or "").strip())
            out.append({
                "id": str(r["id"]),
                "account_key": str(r["account_key"]),
                "label": str(r["label"] or r["email_masked"] or "Codex"),
                "email_masked": str(r["email_masked"] or ""),
                "plan_type": str(r["plan_type"] or snap.get("plan_type") or ""),
                "codex_home": str(r["codex_home"] or ""),
                "has_codex_home": has_home,
                "is_active": bool(r["is_active"]),
                "fetched_at": fetched_at,
                "age_sec": max(0, now - fetched_at) if fetched_at > 0 else None,
                "windows": list(snap.get("windows") or []),
                "credits": snap.get("credits"),
                "ok": bool(snap.get("ok")),
            })
        return out

    # -------------------- Per-Device Independent Tokens --------------------

    @staticmethod
    def hash_device_token(raw_token: str) -> str:
        return hashlib.sha256(str(raw_token or "").encode("utf-8")).hexdigest()

    def issue_paired_device(
        self,
        device_id: str,
        device_name: str,
        raw_token: str,
        ip: str = "",
    ) -> dict[str, Any]:
        did = str(device_id or "").strip()[:80]
        if not did:
            did = f"dev_{uuid.uuid4().hex[:12]}"
        dname = str(device_name or "").strip()[:80] or did
        thash = self.hash_device_token(raw_token)
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO paired_devices (device_id, device_name, token_hash, created_at, last_seen, last_ip)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(device_id) DO UPDATE SET
                        device_name = excluded.device_name,
                        token_hash = excluded.token_hash,
                        last_seen = excluded.last_seen,
                        last_ip = excluded.last_ip
                    """,
                    (did, dname, thash, now, now, str(ip or "").strip()[:64]),
                )
                conn.commit()
            finally:
                conn.close()
        return {
            "client_id": did,
            "name": dname,
            "ip": str(ip or "").strip(),
            "created_at": now,
            "last_seen": now,
            "independent_token": True,
        }

    def verify_device_token(
        self,
        raw_token: str,
        *,
        ip: str = "",
        client_name: str = "",
    ) -> dict[str, Any] | None:
        tok = str(raw_token or "").strip()
        if not tok:
            return None
        thash = self.hash_device_token(tok)
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT device_id, device_name, created_at, last_seen, last_ip FROM paired_devices WHERE token_hash = ?",
                    (thash,),
                ).fetchone()
                if not row:
                    return None
                did = str(row["device_id"])
                dname = str(client_name or "").strip()[:80] or str(row["device_name"] or did)
                last_ip = str(ip or "").strip()[:64] or str(row["last_ip"] or "")
                # Throttle DB write to at most once every 15s per device
                if (now - float(row["last_seen"] or 0)) >= 15.0 or last_ip != str(row["last_ip"] or "") or dname != str(row["device_name"] or ""):
                    conn.execute(
                        "UPDATE paired_devices SET device_name = ?, last_seen = ?, last_ip = ? WHERE device_id = ?",
                        (dname, now, last_ip, did),
                    )
                    conn.commit()
                return {
                    "client_id": did,
                    "name": dname,
                    "ip": last_ip,
                    "created_at": float(row["created_at"] or now),
                    "last_seen": now,
                    "independent_token": True,
                }
            finally:
                conn.close()

    def list_paired_devices(self) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT device_id, device_name, created_at, last_seen, last_ip FROM paired_devices ORDER BY last_seen DESC"
                ).fetchall()
            finally:
                conn.close()
        out: list[dict[str, Any]] = []
        for r in rows:
            last_seen = float(r["last_seen"] or 0)
            age = max(0.0, now - last_seen) if last_seen > 0 else 9999.0
            out.append({
                "client_id": str(r["device_id"]),
                "name": str(r["device_name"] or r["device_id"]),
                "ip": str(r["last_ip"] or ""),
                "first_seen": float(r["created_at"] or last_seen),
                "last_seen": last_seen,
                "active": age <= 300.0,
                "age_sec": int(age),
                "independent_token": True,
            })
        return out

    def revoke_paired_device(self, device_id: str) -> bool:
        did = str(device_id or "").strip()
        if not did:
            return False
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM paired_devices WHERE device_id = ?", (did,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def revoke_all_paired_devices(self) -> int:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM paired_devices")
                conn.commit()
                return int(cur.rowcount or 0)
            finally:
                conn.close()
