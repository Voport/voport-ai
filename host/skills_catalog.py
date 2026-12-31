#!/usr/bin/env python3
"""Local Skill / Slash-Command catalog discovery per agent.

Scans the current machine's local skill directories for Codex, Antigravity,
Claude Code, Hermes, etc., so the mobile app shows only the skills actually
installed on the currently connected computer.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---", re.DOTALL)
_FM_NAME_RE = re.compile(r"^\s*name\s*:\s*(.+?)\s*$", re.MULTILINE)
_FM_DESC_RE = re.compile(r"^\s*description\s*:\s*(.+?)\s*$", re.MULTILINE)

# Built-in Antigravity slash commands (always available in Antigravity Desktop)
ANTIGRAVITY_BUILTIN_SLASH: list[dict[str, str]] = [
    {"id": "plan", "name": "plan", "trigger": "/", "description": "先制定详细分步计划再执行", "source": "builtin"},
    {"id": "grill-me", "name": "grill-me", "trigger": "/", "description": "深度追问并对齐方案细节", "source": "builtin"},
    {"id": "boost", "name": "boost", "trigger": "/", "description": "深度思考 + 多角度严谨验证", "source": "builtin"},
    {"id": "goal", "name": "goal", "trigger": "/", "description": "长程目标模式，持续推进直至完成", "source": "builtin"},
    {"id": "compact", "name": "compact", "trigger": "/", "description": "压缩上下文以释放窗口空间", "source": "builtin"},
    {"id": "teamwork", "name": "teamwork", "trigger": "/", "description": "多智能体协同并行处理大任务", "source": "builtin"},
    {"id": "browser", "name": "browser", "trigger": "/", "description": "调用内置浏览器操作网页与应用", "source": "builtin"},
    {"id": "schedule", "name": "schedule", "trigger": "/", "description": "创建定时或周期性自动化任务", "source": "builtin"},
    {"id": "learn", "name": "learn", "trigger": "/", "description": "沉淀偏好与规范供后续任务复用", "source": "builtin"},
]

# Built-in Claude Desktop / Claude Code slash commands
CLAUDE_BUILTIN_SLASH: list[dict[str, str]] = [
    {"id": "goal", "name": "goal", "trigger": "/", "description": "长程目标模式，持续推进直至完成", "source": "builtin"},
    {"id": "compact", "name": "compact", "trigger": "/", "description": "压缩上下文以释放窗口空间", "source": "builtin"},
    {"id": "deep-research", "name": "deep-research", "trigger": "/", "description": "深入调研并综合整理多方信息", "source": "builtin"},
    {"id": "context", "name": "context", "trigger": "/", "description": "查看当前上下文占用情况", "source": "builtin"},
    {"id": "usage", "name": "usage", "trigger": "/", "description": "查看当前会话用量明细", "source": "builtin"},
    {"id": "effort", "name": "effort", "trigger": "/", "description": "调整模型思考深度与推理强度", "source": "builtin"},
    {"id": "fast", "name": "fast", "trigger": "/", "description": "切换快速响应模式", "source": "builtin"},
]


# Built-in OpenCode slash commands
OPENCODE_BUILTIN_SLASH: list[dict[str, str]] = [
    {"id": "compact", "name": "compact", "trigger": "/", "description": "压缩上下文以释放窗口空间", "source": "builtin"},
    {"id": "plan", "name": "plan", "trigger": "/", "description": "先制定执行计划再动手修改", "source": "builtin"},
]


def _claude_app_data_dirs(home: Path) -> list[Path]:
    bases: list[Path] = []
    if sys.platform == "darwin":
        bases.append(home / "Library" / "Application Support")
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            bases.append(Path(appdata))
        bases.append(home / "AppData" / "Roaming")
    else:
        bases.append(home / ".config")
    out: list[Path] = []
    seen: set[str] = set()
    for base in bases:
        for app_dir in ("Claude", "Claude-3p"):
            cand = base / app_dir
            key = os.path.normcase(str(cand))
            if key not in seen:
                seen.add(key)
                out.append(cand)
    return out


def _unquote(val: str) -> str:
    s = (val or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1].strip()
    return s


def _parse_skill_md(path: Path, fallback_name: str, trigger: str, source: str) -> dict[str, Any]:
    name = fallback_name
    desc = ""
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")[:4096]
    except OSError:
        raw = ""

    fm_match = _FRONTMATTER_RE.match(raw)
    body = raw
    if fm_match:
        fm = fm_match.group(1)
        m_name = _FM_NAME_RE.search(fm)
        if m_name:
            parsed_name = _unquote(m_name.group(1))
            if parsed_name:
                name = parsed_name
        m_desc = _FM_DESC_RE.search(fm)
        if m_desc:
            dval = _unquote(m_desc.group(1))
            if dval in (">", ">-", "|", "|-"):
                after = fm[m_desc.end():].splitlines()
                parts = []
                for ln in after:
                    if ln.startswith((" ", "\t")) and ln.strip():
                        parts.append(ln.strip())
                    elif parts:
                        break
                desc = " ".join(parts)
            else:
                desc = dval
        body = raw[fm_match.end():]

    if not desc:
        for line in body.splitlines():
            st = line.strip()
            if not st or st.startswith("#") or st.startswith("```") or st.startswith("---"):
                continue
            desc = st
            break

    desc = re.sub(r"\s+", " ", desc).strip()
    if len(desc) > 90:
        desc = desc[:89].rstrip() + "…"

    return {
        "id": name,
        "name": name,
        "trigger": trigger,
        "token": f"{trigger}{name}",
        "description": desc or f"{source} skill",
        "source": source,
    }


def _scan_skill_dirs(roots: list[tuple[Path, str, str]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for root, trigger, source in roots:
        if not root.is_dir():
            continue
        try:
            entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                skill_md = entry / "SKILL.md"
                if skill_md.is_file():
                    rec = _parse_skill_md(skill_md, entry.name, trigger, source)
                    key = rec["token"].lower()
                    if key not in seen:
                        seen.add(key)
                        items.append(rec)
            elif entry.is_file() and entry.suffix.lower() == ".md" and entry.name.lower() != "readme.md":
                rec = _parse_skill_md(entry, entry.stem, trigger, source)
                key = rec["token"].lower()
                if key not in seen:
                    seen.add(key)
                    items.append(rec)
    return items


def list_skills_for_agent(agent: str, home: Path | None = None) -> dict[str, Any]:
    """Return local skills & slash commands available for the given agent on this host."""
    ag = (agent or "codex").strip().lower()
    h = home or Path.home()

    if ag == "codex":
        trigger = "$"
        roots = [
            (h / ".codex" / "skills", "$", "codex"),
            (h / ".agents" / "skills", "$", "shared"),
        ]
        skills = _scan_skill_dirs(roots)
        return {"ok": True, "agent": ag, "trigger": trigger, "skills": skills}

    if ag == "antigravity":
        trigger = "/"
        roots = [
            (h / ".gemini" / "config" / "skills", "/", "user"),
            (h / ".gemini" / "antigravity" / "skills", "/", "user"),
        ]
        user_skills = _scan_skill_dirs(roots)
        seen = {s["token"].lower() for s in user_skills}
        merged = list(user_skills)
        for item in ANTIGRAVITY_BUILTIN_SLASH:
            tok = f"{item['trigger']}{item['name']}"
            if tok.lower() not in seen:
                seen.add(tok.lower())
                merged.append({**item, "token": tok})
        return {"ok": True, "agent": ag, "trigger": trigger, "skills": merged}

    if ag in ("claude", "claude-desktop"):
        trigger = "/"
        roots: list[tuple[Path, str, str]] = [
            (h / ".claude" / "skills", "/", "claude"),
            (h / ".claude" / "commands", "/", "command"),
        ]
        # Also discover Claude Desktop plugin skills (Claude & Claude-3p)
        for app_dir in _claude_app_data_dirs(h):
            sp_root = app_dir / "local-agent-mode-sessions" / "skills-plugin"
            if not sp_root.is_dir():
                continue
            try:
                for sk_dir in sp_root.glob("*/*/skills"):
                    if sk_dir.is_dir():
                        roots.append((sk_dir, "/", "claude-plugin"))
            except OSError:
                continue
        user_skills = _scan_skill_dirs(roots)
        seen = {s["token"].lower() for s in user_skills}
        merged = list(user_skills)
        for item in CLAUDE_BUILTIN_SLASH:
            tok = f"{item['trigger']}{item['name']}"
            if tok.lower() not in seen:
                seen.add(tok.lower())
                merged.append({**item, "token": tok})
        return {"ok": True, "agent": ag, "trigger": trigger, "skills": merged}

    if ag == "opencode":
        trigger = "/"
        roots = [
            (h / ".config" / "opencode" / "skills", "/", "opencode"),
            (h / ".opencode" / "skills", "/", "opencode"),
        ]
        user_skills = _scan_skill_dirs(roots)
        seen = {s["token"].lower() for s in user_skills}
        merged = list(user_skills)
        # Merge skills reported by the live OpenCode v2 local server if running.
        try:
            from adapters import get_adapter
            oc_adapter = get_adapter("opencode")
            if hasattr(oc_adapter, "list_skills"):
                for item in oc_adapter.list_skills(home=h):
                    tok = str(item.get("token") or "").strip()
                    if tok and tok.lower() not in seen:
                        seen.add(tok.lower())
                        merged.append(item)
        except Exception:
            pass
        for item in OPENCODE_BUILTIN_SLASH:
            tok = f"{item['trigger']}{item['name']}"
            if tok.lower() not in seen:
                seen.add(tok.lower())
                merged.append({**item, "token": tok})
        return {"ok": True, "agent": ag, "trigger": trigger, "skills": merged}

    if ag == "hermes":
        trigger = "/"
        roots = [
            (h / ".hermes" / "skills", "/", "hermes"),
        ]
        skills = _scan_skill_dirs(roots)
        return {"ok": True, "agent": ag, "trigger": trigger, "skills": skills}

    # Generic fallback for other agents
    roots = [
        (h / ".codex" / "skills", "$", "codex"),
        (h / ".gemini" / "config" / "skills", "/", "user"),
    ]
    skills = _scan_skill_dirs(roots)
    return {"ok": True, "agent": ag, "trigger": "/", "skills": skills}


_TOML_MCP_RE = re.compile(r"^\s*\[mcp_servers\.([A-Za-z0-9_\"'-]+)\]\s*$", re.MULTILINE)


def _read_json_mcp_names(path: Path, source: str) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    try:
        import json
        data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return []
    servers = data.get("mcpServers") or data.get("mcp_servers") or {}
    if not isinstance(servers, dict):
        return []
    out: list[dict[str, str]] = []
    for name, cfg in servers.items():
        clean = str(name or "").strip()
        if not clean:
            continue
        desc = ""
        if isinstance(cfg, dict):
            cmd = cfg.get("command") or cfg.get("url") or cfg.get("serverUrl") or ""
            if cmd:
                desc = str(cmd)[:72]
        out.append({"id": clean, "name": clean, "source": source, "description": desc or f"{source} MCP"})
    return out


def list_mcp_servers_for_agent(agent: str, home: Path | None = None) -> list[dict[str, str]]:
    """Return configured MCP servers on this machine for the given agent."""
    ag = (agent or "codex").strip().lower()
    h = home or Path.home()
    found: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(item: dict[str, str]) -> None:
        key = item["id"].lower()
        if key and key not in seen:
            seen.add(key)
            found.append(item)

    if ag == "codex":
        toml_path = h / ".codex" / "config.toml"
        if toml_path.is_file():
            try:
                raw = toml_path.read_text(encoding="utf-8", errors="ignore")
                for m in _TOML_MCP_RE.finditer(raw):
                    name = _unquote(m.group(1))
                    if name and "." not in name:
                        _add({"id": name, "name": name, "source": "codex", "description": "Codex MCP 服务"})
            except OSError:
                pass
    elif ag == "antigravity":
        for p in (h / ".gemini" / "antigravity" / "mcp_config.json", h / ".gemini" / "settings.json"):
            for item in _read_json_mcp_names(p, "antigravity"):
                _add(item)
        mcp_dir = h / ".gemini" / "antigravity" / "mcp"
        if mcp_dir.is_dir():
            try:
                for entry in sorted(mcp_dir.iterdir(), key=lambda x: x.name.lower()):
                    if entry.is_dir() and not entry.name.startswith("."):
                        _add({"id": entry.name, "name": entry.name, "source": "antigravity", "description": "Antigravity MCP 服务"})
            except OSError:
                pass
    elif ag in ("claude", "claude-desktop"):
        cfg_paths: list[Path] = [h / ".claude.json", h / ".claude" / "settings.json"]
        for app_dir in _claude_app_data_dirs(h):
            cfg_paths.append(app_dir / "claude_desktop_config.json")
        for p in cfg_paths:
            for item in _read_json_mcp_names(p, "claude"):
                _add(item)
    elif ag == "opencode":
        try:
            from adapters import get_adapter
            oc_adapter = get_adapter("opencode")
            if hasattr(oc_adapter, "list_mcps"):
                for item in oc_adapter.list_mcps(home=h):
                    _add(item)
        except Exception:
            pass
        for p in (h / ".config" / "opencode" / "mcp.json", h / ".config" / "opencode" / "opencode.json"):
            for item in _read_json_mcp_names(p, "opencode"):
                _add(item)
    else:
        for p in (h / ".gemini" / "antigravity" / "mcp_config.json", h / ".claude.json"):
            for item in _read_json_mcp_names(p, "mcp"):
                _add(item)

    return found


def list_toolbox_for_agent(agent: str, home: Path | None = None) -> dict[str, Any]:
    """Return both local skills and configured MCP servers for the given agent."""
    res = list_skills_for_agent(agent, home=home)
    res["mcps"] = list_mcp_servers_for_agent(agent, home=home)
    return res
