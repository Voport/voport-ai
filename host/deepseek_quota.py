"""DeepSeek official account balance fetcher (read-only).

Discovers a standard DeepSeek API key (`sk-...`) from:
  1. `DEEPSEEK_API_KEY` environment variable
  2. `~/.dsh/` local config / credentials (if an `sk-...` key is configured)
  3. `~/.cc-switch/cc-switch.db` (read-only `providers` table entries pointing to
     `api.deepseek.com` or named DeepSeek, mirroring CC Switch's balance query)
  4. `~/.claude/settings.json` (if `ANTHROPIC_BASE_URL` points to `api.deepseek.com`)

Queries the official documented endpoint `GET https://api.deepseek.com/user/balance`,
persists a local snapshot under `~/.voport/last_deepseek_balance.json`, and returns
a normalized quota dict compatible with VoPort's `/api/quotas` payload.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEEPSEEK_BALANCE_URL = "https://api.deepseek.com/user/balance"
SNAPSHOT_PATH = Path.home() / ".voport" / "last_deepseek_balance.json"

_CURRENCY_SYMBOLS = {
    "CNY": "¥",
    "RMB": "¥",
    "USD": "$",
    "EUR": "€",
}


def _extract_sk_from_mapping(d: dict[str, Any]) -> str:
    for k in ("DEEPSEEK_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "API_KEY", "apiKey", "api_key", "token"):
        v = str(d.get(k) or "").strip()
        if v.startswith("sk-") and len(v) >= 16:
            return v
    return ""


def discover_deepseek_api_key(home: Path | None = None) -> tuple[str, str]:
    """Return `(api_key, source_label)` or `("", "")` if no standard `sk-` key is found."""
    h = home or Path.home()

    # 1. Explicit environment variable
    env_key = str(os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if env_key.startswith("sk-") and len(env_key) >= 16:
        return env_key, "DEEPSEEK_API_KEY"

    # 2. ~/.dsh local config/credentials (if an API key provider is configured)
    for rel in (".dsh/.credentials.yaml", ".dsh/profiles/desktop/cordis.patch.yml"):
        p = h / rel
        if p.is_file():
            try:
                txt = p.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r"\b(sk-[A-Za-z0-9_-]{16,})\b", txt)
                if m:
                    return m.group(1), "~/.dsh"
            except OSError:
                pass

    # 3. CC Switch local SQLite DB (read-only)
    cc_db = h / ".cc-switch" / "cc-switch.db"
    if cc_db.is_file():
        conn = None
        try:
            conn = sqlite3.connect(f"file:{cc_db}?mode=ro", uri=True, timeout=1.5)
            rows = conn.execute(
                """
                SELECT name, settings_config, is_current
                FROM providers
                WHERE lower(name) LIKE '%deepseek%'
                   OR lower(settings_config) LIKE '%api.deepseek.com%'
                ORDER BY is_current DESC, created_at DESC
                """
            ).fetchall()
            for name, sc, _is_cur in rows:
                try:
                    cfg = json.loads(sc or "{}")
                except Exception:
                    continue
                if not isinstance(cfg, dict):
                    continue
                env = cfg.get("env") if isinstance(cfg.get("env"), dict) else {}
                key = _extract_sk_from_mapping(env) or _extract_sk_from_mapping(cfg)
                if key:
                    return key, f"CC Switch ({name})"
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    # 4. ~/.claude/settings.json when pointed at api.deepseek.com
    cl_settings = h / ".claude" / "settings.json"
    if cl_settings.is_file():
        try:
            cfg = json.loads(cl_settings.read_text(encoding="utf-8", errors="ignore"))
            env = cfg.get("env") if isinstance(cfg, dict) and isinstance(cfg.get("env"), dict) else {}
            base_url = str(env.get("ANTHROPIC_BASE_URL") or "").lower()
            if "api.deepseek.com" in base_url:
                key = _extract_sk_from_mapping(env)
                if key:
                    return key, "~/.claude/settings.json"
        except Exception:
            pass

    return "", ""


def parse_deepseek_balance_payload(payload: dict[str, Any], source: str = "DeepSeek API") -> dict[str, Any]:
    """Normalize DeepSeek `GET /user/balance` response into VoPort quota format."""
    infos = payload.get("balance_infos") if isinstance(payload, dict) else None
    if not isinstance(infos, list) or not infos:
        return {
            "ok": False,
            "stale": False,
            "error": "DeepSeek 余额返回为空",
            "source": source,
            "credits": None,
        }

    # Prefer CNY if present, otherwise first available currency entry
    chosen = next(
        (x for x in infos if isinstance(x, dict) and str(x.get("currency") or "").upper() in ("CNY", "RMB")),
        infos[0] if isinstance(infos[0], dict) else {},
    )
    currency = str(chosen.get("currency") or "CNY").upper()
    symbol = _CURRENCY_SYMBOLS.get(currency, f"{currency} ")

    def _to_float(val: Any) -> float:
        try:
            return round(float(val), 2)
        except (TypeError, ValueError):
            return 0.0

    total_bal = _to_float(chosen.get("total_balance"))
    granted_bal = _to_float(chosen.get("granted_balance"))
    topped_up_bal = _to_float(chosen.get("topped_up_balance"))
    is_avail = bool(payload.get("is_available", total_bal > 0))

    return {
        "ok": True,
        "stale": False,
        "error": None,
        "source": source,
        "is_available": is_avail,
        "credits": total_bal,
        "credits_total": None,
        "remaining_pct": 100.0 if is_avail and total_bal > 0 else 0.0,
        "currency": currency,
        "currency_symbol": symbol,
        "granted_balance": granted_bal,
        "topped_up_balance": topped_up_bal,
        "plan": f"按量付费 · {currency}",
        "balance_infos": infos,
    }


def _save_snapshot(data: dict[str, Any], snapshot_path: Path | None = None) -> None:
    sp = snapshot_path or SNAPSHOT_PATH
    try:
        sp.parent.mkdir(parents=True, exist_ok=True)
        out = dict(data)
        out["saved_at_epoch"] = int(time.time())
        tmp = sp.with_suffix(".tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, sp)
    except OSError:
        pass


def load_deepseek_snapshot(snapshot_path: Path | None = None) -> dict[str, Any] | None:
    sp = snapshot_path or SNAPSHOT_PATH
    if not sp.is_file():
        return None
    try:
        data = json.loads(sp.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(data, dict) and isinstance(data.get("credits"), (int, float)):
            return data
    except Exception:
        pass
    return None


def fetch_deepseek_balance(
    *,
    home: Path | None = None,
    timeout: float = 5.0,
    snapshot_path: Path | None = None,
) -> dict[str, Any]:
    """Fetch live DeepSeek balance via official API, falling back to cached snapshot on failure."""
    api_key, key_src = discover_deepseek_api_key(home=home)
    if not api_key:
        snap = load_deepseek_snapshot(snapshot_path)
        if snap:
            snap["stale"] = True
            snap["error"] = "未检测到 DeepSeek API Key，显示上次缓存余额"
            return snap
        return {
            "ok": False,
            "stale": False,
            "error": "未检测到 DeepSeek API Key（可配置 DEEPSEEK_API_KEY 或在 CC Switch 中配置 DeepSeek）",
            "source": "DeepSeek API",
            "credits": None,
        }

    try:
        req = urllib.request.Request(
            DEEPSEEK_BALANCE_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        payload = json.loads(raw)
        parsed = parse_deepseek_balance_payload(payload, source=f"DeepSeek API ({key_src})")
        if parsed.get("ok"):
            _save_snapshot(parsed, snapshot_path)
        return parsed
    except Exception as exc:
        snap = load_deepseek_snapshot(snapshot_path)
        if snap:
            snap["stale"] = True
            snap["error"] = f"DeepSeek 余额暂不可用：{exc}"
            return snap
        return {
            "ok": False,
            "stale": True,
            "error": f"DeepSeek 余额查询失败：{exc}",
            "source": "DeepSeek API",
            "credits": None,
        }
