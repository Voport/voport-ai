#!/usr/bin/env python3
"""VoPort AI — Battle Record (战绩可查) analytics, API value estimator & balance runway engine.

See docs/BATTLE_RECORD_SPEC.md for the full product specification, pricing table,
cross-device account fingerprinting rules, and 14-day smoothed runway formula.
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import socket
import sqlite3
import statistics
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_FX_USD_CNY = 7.25
DEFAULT_SUB_FEE_USD_30D = 20.0  # $20/mo reference subscription fee

# Official API reference pricing in USD per 1M tokens: (input, cached_input, output)
MODEL_PRICING_USD_PER_M: list[tuple[tuple[str, ...], tuple[float, float, float]]] = [
    (("claude-opus", "opus"), (15.00, 1.50, 75.00)),
    (("claude-sonnet", "sonnet", "claude"), (3.00, 0.30, 15.00)),
    (("o4-mini", "gpt-4.1-mini", "gpt-4o-mini", "mini"), (0.40, 0.10, 1.60)),
    (("gpt-5", "codex", "o3", "o1"), (2.50, 0.625, 10.00)),
    (("gemini-flash", "flash"), (0.15, 0.0375, 0.60)),
    (("gemini-2.5-pro", "gemini-3", "gemini"), (1.25, 0.31, 10.00)),
    (("deepseek-reasoner", "deepseek-r1", "r1"), (0.55, 0.14, 2.19)),
    (("deepseek",), (0.27, 0.07, 1.10)),
]
DEFAULT_PRICING_USD_PER_M: tuple[float, float, float] = (2.00, 0.50, 8.00)

AGENT_DISPLAY_NAMES: dict[str, str] = {
    "codex": "Codex",
    "antigravity": "Antigravity",
    "claude": "Claude Code",
    "claude-desktop": "Claude Desktop",
    "gemini": "Gemini CLI",
    "dsh": "DeepSeek",
    "deepseek": "DeepSeek",
    "workbuddy": "WorkBuddy",
    "workbuddy-ai": "WorkBuddy AI",
    "codebuddy": "CodeBuddy",
    "opencode": "OpenCode",
    "openclaw": "OpenClaw",
    "hermes": "Hermes",
    "grokbuild": "Grok Bot",
    "muse": "Muse",
    "mcode": "MiniMax",
    "kimi": "Kimi",
    "copilot": "Copilot",
    "pi": "Pi",
    "omp": "Oh My Pi",
    "zcode": "ZCode",
}

API_BALANCE_AGENTS = {"dsh", "deepseek", "workbuddy", "workbuddy-ai"}


def fx_usd_cny() -> float:
    raw = (os.environ.get("VOPORT_USD_CNY_RATE") or "").strip()
    if raw:
        try:
            v = float(raw)
            if 1.0 <= v <= 30.0:
                return v
        except ValueError:
            pass
    return DEFAULT_FX_USD_CNY


def lookup_model_pricing(model: str, agent_id: str = "") -> tuple[float, float, float]:
    key = f"{model or ''} {agent_id or ''}".lower()
    for needles, prices in MODEL_PRICING_USD_PER_M:
        if any(n in key for n in needles):
            return prices
    return DEFAULT_PRICING_USD_PER_M


def estimate_token_cost_usd(
    model: str = "",
    *,
    agent_id: str = "",
    input_tokens: int = 0,
    cached_tokens: int = 0,
    output_tokens: int = 0,
    total_tokens: int = 0,
) -> float:
    """Convert token counts to equivalent official API USD cost."""
    p_in, p_cached, p_out = lookup_model_pricing(model, agent_id=agent_id)
    t_in = max(0, int(input_tokens or 0))
    t_cached = max(0, int(cached_tokens or 0))
    t_out = max(0, int(output_tokens or 0))
    t_tot = max(0, int(total_tokens or 0))

    if (t_in + t_cached + t_out) <= 0 and t_tot > 0:
        # Fallback split when logs only expose total_tokens:
        # 75% input (half cached) + 25% output
        t_in = int(t_tot * 0.375)
        t_cached = int(t_tot * 0.375)
        t_out = max(0, t_tot - t_in - t_cached)
    else:
        # If input_tokens includes cached_tokens, keep non-negative uncached portion
        if t_cached > 0 and t_in >= t_cached:
            t_in = t_in - t_cached

    usd = (t_in * p_in + t_cached * p_cached + t_out * p_out) / 1_000_000.0
    return round(max(0.0, usd), 6)


def mask_email(email: str) -> str:
    raw = (email or "").strip().lower()
    if "@" not in raw:
        return ""
    local, domain = raw.split("@", 1)
    if not local or not domain:
        return ""
    head = local[0]
    return f"{head}***@{domain}"


def detect_codex_masked_email() -> str:
    """Safely extract masked email from ~/.codex/auth.json JWT payload without exposing tokens."""
    codex_home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    auth_file = codex_home / "auth.json"
    if not auth_file.is_file():
        return ""
    try:
        data = json.loads(auth_file.read_text(encoding="utf-8", errors="replace"))
        tokens = data.get("tokens") if isinstance(data, dict) else None
        id_tok = (tokens or {}).get("id_token") if isinstance(tokens, dict) else ""
        if isinstance(id_tok, str) and id_tok.count(".") == 2:
            payload_b64 = id_tok.split(".")[1]
            payload_b64 += "=" * (-len(payload_b64) % 4)
            payload = json.loads(base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8", "replace"))
            em = str(payload.get("email") or "").strip()
            if "@" in em:
                return mask_email(em)
    except Exception:
        pass
    return ""


def compute_balance_runway(
    daily_balances: list[tuple[str, float]],
    current_balance: float | None = None,
) -> dict[str, Any]:
    """14-day weighted smoothed balance runway estimation (see docs/BATTLE_RECORD_SPEC.md §4.3).

    Args:
        daily_balances: Chronologically ordered list of ``(YYYY-MM-DD, balance)`` snapshots.
        current_balance: Optional latest live balance overriding the last snapshot.
    """
    ordered = sorted(
        [(str(d), float(b)) for d, b in daily_balances if d and b is not None and math.isfinite(float(b))],
        key=lambda x: x[0],
    )
    if current_balance is not None and math.isfinite(float(current_balance)):
        cur_bal = float(current_balance)
    elif ordered:
        cur_bal = ordered[-1][1]
    else:
        cur_bal = 0.0

    if len(ordered) < 2:
        return {
            "balance": round(cur_bal, 2),
            "daily_burn": 0.0,
            "runway_days": None,
            "status": "sampling",
            "spend_7d": 0.0,
            "spend_30d": 0.0,
        }

    # Daily net drops (skipping top-up / bonus days where balance increased)
    deltas: list[tuple[str, float]] = []
    for idx in range(1, len(ordered)):
        d_cur, b_cur = ordered[idx]
        _, b_prev = ordered[idx - 1]
        drop = b_prev - b_cur
        if drop > 0:
            deltas.append((d_cur, drop))
        else:
            deltas.append((d_cur, 0.0))

    spend_7d = round(sum(v for _, v in deltas[-7:]), 2)
    spend_30d = round(sum(v for _, v in deltas[-30:]), 2)

    recent_14 = [v for _, v in deltas[-14:]]
    positive_14 = [v for v in recent_14 if v > 0]
    if not positive_14:
        return {
            "balance": round(cur_bal, 2),
            "daily_burn": 0.0,
            "runway_days": None,
            "status": "idle",
            "spend_7d": spend_7d,
            "spend_30d": spend_30d,
        }

    # Winsorize extreme single-day spikes (> 3x median) when >= 5 samples exist
    smoothed_14 = list(recent_14)
    if len(positive_14) >= 5:
        med = statistics.median(positive_14)
        cap = max(med * 3.0, 0.01)
        smoothed_14 = [min(v, cap) for v in smoothed_14]

    last_7 = smoothed_14[-7:]
    prev_7 = smoothed_14[:-7]
    avg_7 = sum(last_7) / len(last_7) if last_7 else 0.0
    avg_prev = sum(prev_7) / len(prev_7) if prev_7 else 0.0

    if last_7 and prev_7:
        daily_burn = 0.65 * avg_7 + 0.35 * avg_prev
    else:
        daily_burn = avg_7 or avg_prev

    if daily_burn <= 1e-9:
        return {
            "balance": round(cur_bal, 2),
            "daily_burn": 0.0,
            "runway_days": None,
            "status": "idle",
            "spend_7d": spend_7d,
            "spend_30d": spend_30d,
        }

    raw_days = int(math.floor(max(0.0, cur_bal) / daily_burn))
    if raw_days > 90:
        status = "over_90"
    elif raw_days <= 5:
        status = "warn"
    else:
        status = "ok"

    return {
        "balance": round(cur_bal, 2),
        "daily_burn": round(daily_burn, 3),
        "runway_days": raw_days,
        "status": status,
        "spend_7d": spend_7d,
        "spend_30d": spend_30d,
    }


class BattleRecordStore:
    """SQLite-backed daily usage & balance snapshot store for Battle Record."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else (Path.home() / ".voport" / "voport.db")
        self._lock = threading.Lock()
        self._last_sync_at: float = 0.0
        self._last_bal_written: dict[tuple[str, str], float] = {}
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=8.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS daily_usage_stats (
                        date_str      TEXT NOT NULL,
                        account_key   TEXT NOT NULL,
                        agent_id      TEXT NOT NULL,
                        account_label TEXT NOT NULL DEFAULT '',
                        model_hint    TEXT NOT NULL DEFAULT '',
                        turns         INTEGER NOT NULL DEFAULT 0,
                        input_tokens  INTEGER NOT NULL DEFAULT 0,
                        cached_tokens INTEGER NOT NULL DEFAULT 0,
                        output_tokens INTEGER NOT NULL DEFAULT 0,
                        total_tokens  INTEGER NOT NULL DEFAULT 0,
                        est_value_cny REAL NOT NULL DEFAULT 0,
                        updated_at    REAL NOT NULL DEFAULT 0,
                        PRIMARY KEY (date_str, account_key)
                    );
                    CREATE TABLE IF NOT EXISTS daily_balance_snapshots (
                        date_str        TEXT NOT NULL,
                        account_key     TEXT NOT NULL,
                        agent_id        TEXT NOT NULL,
                        display_name    TEXT NOT NULL DEFAULT '',
                        currency        TEXT NOT NULL DEFAULT '',
                        currency_symbol TEXT NOT NULL DEFAULT '',
                        balance         REAL NOT NULL DEFAULT 0,
                        updated_at      REAL NOT NULL DEFAULT 0,
                        PRIMARY KEY (date_str, account_key)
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

    def record_balance_snapshots(self, quotas_data: dict[str, Any] | None, host_name: str = "") -> None:
        """Persist today's balance snapshot for DeepSeek, WorkBuddy, WorkBuddy AI & custom providers."""
        if not isinstance(quotas_data, dict):
            return
        today = datetime.now().strftime("%Y-%m-%d")
        now_ts = time.time()
        hname = (host_name or socket.gethostname()).strip()
        rows: list[tuple[str, str, str, str, str, str, float, float]] = []

        for aid, default_name in (("dsh", "DeepSeek"), ("workbuddy", "WorkBuddy"), ("workbuddy-ai", "WorkBuddy AI")):
            q = quotas_data.get(aid)
            if isinstance(q, dict) and isinstance(q.get("credits"), (int, float)) and math.isfinite(float(q["credits"])):
                cur = str(q.get("currency") or "").upper()
                sym = str(q.get("currency_symbol") or "")
                akey = f"{aid}@{hname}"
                rows.append((today, akey, aid, default_name, cur, sym, float(q["credits"]), now_ts))

        for cq in quotas_data.get("custom_quotas") or []:
            if not isinstance(cq, dict):
                continue
            cid = str(cq.get("id") or "").strip()
            bal = cq.get("credits")
            if cid and isinstance(bal, (int, float)) and math.isfinite(float(bal)):
                name = str(cq.get("name") or cid)
                cur = str(cq.get("currency") or "").upper()
                sym = str(cq.get("currency_symbol") or "")
                akey = f"custom:{cid}@{hname}"
                rows.append((today, akey, f"custom:{cid}", name, cur, sym, float(bal), now_ts))

        if not rows:
            return

        # Skip redundant SQLite writes when today's balance for the same account hasn't changed.
        changed_rows: list[tuple[str, str, str, str, str, str, float, float]] = []
        for row in rows:
            d_str, akey = row[0], row[1]
            bal_rounded = round(row[6], 4)
            if self._last_bal_written.get((d_str, akey)) != bal_rounded:
                changed_rows.append(row)
        if not changed_rows:
            return

        with self._lock:
            conn = self._connect()
            try:
                conn.executemany(
                    """
                    INSERT INTO daily_balance_snapshots
                        (date_str, account_key, agent_id, display_name, currency, currency_symbol, balance, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(date_str, account_key) DO UPDATE SET
                        display_name=excluded.display_name,
                        currency=excluded.currency,
                        currency_symbol=excluded.currency_symbol,
                        balance=excluded.balance,
                        updated_at=excluded.updated_at
                    """,
                    changed_rows,
                )
                conn.commit()
            finally:
                conn.close()
        for row in changed_rows:
            self._last_bal_written[(row[0], row[1])] = round(row[6], 4)

    def sync_from_sessions(
        self,
        sessions: list[dict[str, Any]],
        *,
        host_name: str = "",
        account_fingerprints: dict[str, str] | None = None,
    ) -> int:
        """Idempotently aggregate session records into daily_usage_stats."""
        if not sessions:
            return 0
        hname = (host_name or socket.gethostname()).strip()
        fp_map = dict(account_fingerprints or {})
        if "codex" not in fp_map:
            em = detect_codex_masked_email()
            if em:
                fp_map["codex"] = em
        rate = fx_usd_cny()
        buckets: dict[tuple[str, str], dict[str, Any]] = {}

        for s in sessions:
            if not isinstance(s, dict):
                continue
            aid = str(s.get("agent") or "").strip().lower()
            if not aid:
                continue
            ep = float(s.get("updated_at_epoch") or s.get("created_at_epoch") or 0)
            if ep <= 0:
                continue
            date_str = datetime.fromtimestamp(ep).strftime("%Y-%m-%d")
            fp = fp_map.get(aid, "")
            account_key = f"{aid}:{fp}" if fp else f"{aid}@{hname}"
            account_label = fp if fp else hname
            model = str(s.get("model") or "").strip()

            tu = s.get("token_usage") if isinstance(s.get("token_usage"), dict) else {}
            t_in = int(tu.get("input") or tu.get("input_tokens") or 0)
            t_cached = int(tu.get("cached") or tu.get("cached_input_tokens") or 0)
            t_out = int(tu.get("output") or tu.get("output_tokens") or 0)
            t_tot = int(tu.get("total") or tu.get("total_tokens") or (t_in + t_out))
            turns = max(1, int(s.get("turn_count") or s.get("step_count") or s.get("turns") or 1))

            usd = estimate_token_cost_usd(
                model,
                agent_id=aid,
                input_tokens=t_in,
                cached_tokens=t_cached,
                output_tokens=t_out,
                total_tokens=t_tot,
            )
            cny = round(usd * rate, 4)

            bkey = (date_str, account_key)
            cur = buckets.get(bkey)
            if cur is None:
                buckets[bkey] = {
                    "date_str": date_str,
                    "account_key": account_key,
                    "agent_id": aid,
                    "account_label": account_label,
                    "model_hint": model,
                    "turns": turns,
                    "input_tokens": t_in,
                    "cached_tokens": t_cached,
                    "output_tokens": t_out,
                    "total_tokens": t_tot,
                    "est_value_cny": cny,
                }
            else:
                cur["turns"] += turns
                cur["input_tokens"] += t_in
                cur["cached_tokens"] += t_cached
                cur["output_tokens"] += t_out
                cur["total_tokens"] += t_tot
                cur["est_value_cny"] = round(cur["est_value_cny"] + cny, 4)
                if model and not cur["model_hint"]:
                    cur["model_hint"] = model

        if not buckets:
            return 0

        now_ts = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.executemany(
                    """
                    INSERT INTO daily_usage_stats
                        (date_str, account_key, agent_id, account_label, model_hint,
                         turns, input_tokens, cached_tokens, output_tokens, total_tokens, est_value_cny, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(date_str, account_key) DO UPDATE SET
                        account_label=excluded.account_label,
                        model_hint=CASE WHEN excluded.model_hint != '' THEN excluded.model_hint ELSE daily_usage_stats.model_hint END,
                        turns=MAX(daily_usage_stats.turns, excluded.turns),
                        input_tokens=MAX(daily_usage_stats.input_tokens, excluded.input_tokens),
                        cached_tokens=MAX(daily_usage_stats.cached_tokens, excluded.cached_tokens),
                        output_tokens=MAX(daily_usage_stats.output_tokens, excluded.output_tokens),
                        total_tokens=MAX(daily_usage_stats.total_tokens, excluded.total_tokens),
                        est_value_cny=MAX(daily_usage_stats.est_value_cny, excluded.est_value_cny),
                        updated_at=excluded.updated_at
                    """,
                    [
                        (
                            b["date_str"], b["account_key"], b["agent_id"], b["account_label"],
                            b["model_hint"], b["turns"], b["input_tokens"], b["cached_tokens"],
                            b["output_tokens"], b["total_tokens"], b["est_value_cny"], now_ts,
                        )
                        for b in buckets.values()
                    ],
                )
                conn.commit()
            finally:
                conn.close()
        self._last_sync_at = now_ts
        return len(buckets)

    def build_battle_record(self, *, days: int = 180, host_name: str = "") -> dict[str, Any]:
        """Build the Battle Record payload for the last `days` calendar days."""
        win_days = max(7, min(365, int(days or 180)))
        hname = (host_name or socket.gethostname()).strip()
        rate = fx_usd_cny()
        today = datetime.now().date()
        start_date = today - timedelta(days=win_days - 1)
        start_str = start_date.strftime("%Y-%m-%d")
        d7_str = (today - timedelta(days=6)).strftime("%Y-%m-%d")
        d30_str = (today - timedelta(days=29)).strftime("%Y-%m-%d")

        with self._lock:
            conn = self._connect()
            try:
                usage_rows = conn.execute(
                    "SELECT * FROM daily_usage_stats WHERE date_str >= ? ORDER BY date_str ASC",
                    (start_str,),
                ).fetchall()
                bal_rows = conn.execute(
                    "SELECT * FROM daily_balance_snapshots WHERE date_str >= ? ORDER BY date_str ASC",
                    (start_str,),
                ).fetchall()
            finally:
                conn.close()

        # Build dense date list (values unified in USD)
        daily_map: dict[str, dict[str, Any]] = {}
        for i in range(win_days):
            ds = (start_date + timedelta(days=i)).strftime("%Y-%m-%d")
            daily_map[ds] = {"date": ds, "tokens": 0, "turns": 0, "value_usd": 0.0, "by_account": {}}

        acct_map: dict[str, dict[str, Any]] = {}
        agent_map: dict[str, dict[str, Any]] = {}
        acct_dates: dict[str, set[str]] = {}

        def _ensure_acct(akey: str, aid: str, name: str, sub: str, kind: str) -> dict[str, Any]:
            if akey not in acct_map:
                acct_map[akey] = {
                    "account_key": akey,
                    "agent_id": aid,
                    "name": name,
                    "sub": sub,
                    "kind": kind,
                    "sub_fee_30d": DEFAULT_SUB_FEE_USD_30D if kind == "sub" else 0.0,
                    "value_30d": 0.0,
                    "value_7d": 0.0,
                    "tokens_30d": 0,
                    "tokens_7d": 0,
                    "turns_30d": 0,
                    "turns_7d": 0,
                    "streak": 0,
                    "balance": None,
                    "currency": "",
                    "currency_symbol": "",
                    "daily_burn": 0.0,
                    "runway_days": None,
                    "runway_status": "",
                }
            return acct_map[akey]

        def _ensure_agent(aid: str, name: str = "") -> dict[str, Any]:
            if aid not in agent_map:
                agent_map[aid] = {
                    "agent_id": aid,
                    "name": name or AGENT_DISPLAY_NAMES.get(aid, aid.title()),
                    "value_30d": 0.0,
                    "value_7d": 0.0,
                    "tokens_30d": 0,
                    "tokens_7d": 0,
                    "turns_30d": 0,
                    "turns_7d": 0,
                }
            return agent_map[aid]

        for r in usage_rows:
            ds = str(r["date_str"])
            akey = str(r["account_key"])
            aid = str(r["agent_id"])
            lbl = str(r["account_label"] or hname)
            toks = int(r["total_tokens"] or 0)
            turns = int(r["turns"] or 0)
            val = round(float(r["est_value_cny"] or 0.0) / rate, 4)
            kind = "api" if aid in API_BALANCE_AGENTS else "sub"
            disp_name = AGENT_DISPLAY_NAMES.get(aid, aid.title())

            if ds in daily_map:
                d_entry = daily_map[ds]
                d_entry["tokens"] += toks
                d_entry["turns"] += turns
                d_entry["value_usd"] = round(d_entry["value_usd"] + val, 2)
                d_entry["by_account"][akey] = {
                    "tokens": toks,
                    "turns": turns,
                    "value_usd": round(val, 2),
                }

            acct = _ensure_acct(akey, aid, disp_name, lbl, kind)
            ag = _ensure_agent(aid, disp_name)
            if turns > 0 or toks > 0:
                acct_dates.setdefault(akey, set()).add(ds)
            if ds >= d30_str:
                acct["tokens_30d"] += toks
                acct["turns_30d"] += turns
                acct["value_30d"] = round(acct["value_30d"] + val, 2)
                ag["tokens_30d"] += toks
                ag["turns_30d"] += turns
                ag["value_30d"] = round(ag["value_30d"] + val, 2)
            if ds >= d7_str:
                acct["tokens_7d"] += toks
                acct["turns_7d"] += turns
                acct["value_7d"] = round(acct["value_7d"] + val, 2)
                ag["tokens_7d"] += toks
                ag["turns_7d"] += turns
                ag["value_7d"] = round(ag["value_7d"] + val, 2)

        # Attach balance snapshots & 14-day smoothed runway
        bal_series: dict[str, list[tuple[str, float]]] = {}
        bal_meta: dict[str, dict[str, str]] = {}
        for r in bal_rows:
            akey = str(r["account_key"])
            bal_series.setdefault(akey, []).append((str(r["date_str"]), float(r["balance"])))
            bal_meta[akey] = {
                "agent_id": str(r["agent_id"]),
                "display_name": str(r["display_name"] or r["agent_id"]),
                "currency": str(r["currency"] or ""),
                "currency_symbol": str(r["currency_symbol"] or ""),
            }

        for akey, series in bal_series.items():
            meta = bal_meta[akey]
            rw = compute_balance_runway(series)
            cur = meta["currency"].upper()
            sym = meta["currency_symbol"]
            acct = _ensure_acct(akey, meta["agent_id"], meta["display_name"], hname, "api")
            acct["kind"] = "api"
            acct["sub_fee_30d"] = 0.0
            acct["balance"] = rw["balance"]
            acct["currency"] = cur
            acct["currency_symbol"] = sym
            acct["daily_burn"] = rw["daily_burn"]
            acct["runway_days"] = rw["runway_days"]
            acct["runway_status"] = rw["status"]
            # Convert real API currency spend into USD if available and greater than token estimate
            if cur in ("CNY", "RMB"):
                acct["value_30d"] = max(acct["value_30d"], round(rw["spend_30d"] / rate, 2))
                acct["value_7d"] = max(acct["value_7d"], round(rw["spend_7d"] / rate, 2))
            elif cur == "USD":
                acct["value_30d"] = max(acct["value_30d"], rw["spend_30d"])
                acct["value_7d"] = max(acct["value_7d"], rw["spend_7d"])

        # Compute per-account current/longest streak within window
        for akey, acct in acct_map.items():
            ds_set = acct_dates.get(akey) or set()
            best = 0
            cur_run = 0
            for i in range(win_days):
                ds = (start_date + timedelta(days=i)).strftime("%Y-%m-%d")
                if ds in ds_set:
                    cur_run += 1
                    if cur_run > best:
                        best = cur_run
                else:
                    cur_run = 0
            acct["streak"] = best

        accounts_sorted = sorted(
            acct_map.values(),
            key=lambda x: (x["value_30d"], x["tokens_30d"], x["turns_30d"]),
            reverse=True,
        )
        agents_sorted = sorted(
            agent_map.values(),
            key=lambda x: (x["value_30d"], x["tokens_30d"], x["turns_30d"]),
            reverse=True,
        )

        return {
            "ok": True,
            "host_name": hname,
            "currency": "USD",
            "fx_usd_cny": rate,
            "days": win_days,
            "daily": [daily_map[(start_date + timedelta(days=i)).strftime("%Y-%m-%d")] for i in range(win_days)],
            "accounts": accounts_sorted,
            "agents": agents_sorted[:6],
            "generated_at": time.time(),
        }
