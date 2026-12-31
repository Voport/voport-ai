import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

import mobile_server as ms
import session_monitor as sm


class TestSessionMonitor(unittest.TestCase):
    def test_supported_agents_matches_all_18_catalog_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            from unittest import mock
            with mock.patch.object(ms, "AGENTS_CONFIG_FILE", Path(tmp) / "agents.json"):
                catalog_ids = [a["id"] for a in ms.load_agent_catalog()]
        self.assertEqual(len(sm.SUPPORTED_SESSION_AGENTS), 20)
        self.assertEqual(set(sm.SUPPORTED_SESSION_AGENTS), set(catalog_ids))

    def test_collects_codex_antigravity_and_claude_sessions(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Isolate all 18 agents to empty temp roots first
            agent_dirs = {aid: root / f"empty_{aid}" for aid in sm.SUPPORTED_SESSION_AGENTS}

            cx_dir = root / "codex_sessions" / "2026" / "12" / "10"
            cx_dir.mkdir(parents=True)
            cx_file = cx_dir / "rollout-demo.jsonl"
            cx_lines = [
                json.dumps({
                    "timestamp": "2026-12-10T12:00:00Z",
                    "type": "session_meta",
                    "payload": {
                        "session_id": "cx-1",
                        "cwd": "/tmp/demo-project",
                        "originator": "codex_desktop",
                    },
                }),
                json.dumps({
                    "timestamp": "2026-12-10T12:00:01Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "修复构建脚本"},
                }),
                json.dumps({
                    "timestamp": "2026-12-10T12:00:05Z",
                    "type": "event_msg",
                    "payload": {"type": "exec_command_begin", "command": "pytest -q"},
                }),
                json.dumps({
                    "timestamp": "2026-12-10T12:00:08Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "total_token_usage": {
                                "input_tokens": 5000,
                                "cached_input_tokens": 2000,
                                "output_tokens": 400,
                                "total_tokens": 5400,
                            }
                        },
                    },
                }),
            ]
            cx_file.write_text("\n".join(cx_lines) + "\n", encoding="utf-8")
            os.utime(cx_file, (now - 10, now - 10))
            agent_dirs["codex"] = root / "codex_sessions"

            ag_dir = root / "ag_brain"
            ag_log = ag_dir / "conv-abc" / ".system_generated" / "logs" / "transcript.jsonl"
            ag_log.parent.mkdir(parents=True)
            ag_lines = [
                json.dumps({
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "status": "DONE",
                    "created_at": "2026-12-10T11:50:00Z",
                    "content": "<USER_REQUEST>\n重构界面布局\n</USER_REQUEST>",
                }),
                json.dumps({
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "created_at": "2026-12-10T11:51:00Z",
                    "model": "gemini-4-neon-high",
                    "input_tokens": 3200,
                    "cache_read_tokens": 1100,
                    "output_tokens": 600,
                    "content": "已完成 **布局重构** 并通过 lint。",
                }),
            ]
            ag_log.write_text("\n".join(ag_lines) + "\n", encoding="utf-8")
            os.utime(ag_log, (now - 40, now - 40))
            agent_dirs["antigravity"] = ag_dir

            cl_dir = root / "claude_projects" / "my-repo"
            cl_dir.mkdir(parents=True)
            cl_file = cl_dir / "sess-cl-1.jsonl"
            cl_lines = [
                json.dumps({
                    "type": "user",
                    "sessionId": "cl-1",
                    "cwd": "/tmp/my-repo",
                    "timestamp": "2026-12-10T12:01:00Z",
                    "message": {"content": "帮我检查 API 性能"},
                }),
                json.dumps({
                    "type": "assistant",
                    "sessionId": "cl-1",
                    "timestamp": "2026-12-10T12:01:05Z",
                    "message": {
                        "model": "claude-sonnet-4-6",
                        "stop_reason": "tool_use",
                        "usage": {"input_tokens": 1800, "cache_read_input_tokens": 500, "output_tokens": 220},
                        "content": [
                            {"type": "tool_use", "name": "AskUserQuestion", "input": {"question": "是否开启缓存？"}}
                        ],
                    },
                }),
            ]
            cl_file.write_text("\n".join(cl_lines) + "\n", encoding="utf-8")
            os.utime(cl_file, (now - 5, now - 5))
            agent_dirs["claude"] = root / "claude_projects"

            res = sm.collect_local_sessions(agent_dirs=agent_dirs, now_epoch=now)
            self.assertTrue(res["ok"])
            self.assertEqual(res["summary"]["total"], 3)
            self.assertEqual(res["summary"]["running"], 1)
            self.assertEqual(res["summary"]["waiting"], 1)
            self.assertEqual(res["summary"]["succeeded"], 1)

            ordered_agents = [s["agent"] for s in res["sessions"]]
            self.assertEqual(ordered_agents, ["claude", "codex", "antigravity"])
            self.assertEqual(res["sessions"][0]["lifecycle"], "waiting_answer")
            self.assertEqual(res["sessions"][1]["lifecycle"], "running")
            self.assertEqual(res["sessions"][1]["activity"], "executing")
            self.assertIn("pytest", res["sessions"][1]["latest_step"])
            self.assertEqual(res["sessions"][1]["token_usage"]["total"], 5400)
            self.assertEqual(res["sessions"][2]["lifecycle"], "succeeded")
            self.assertNotIn("**", res["sessions"][2]["latest_step"])

    def test_collects_all_15_additional_agents(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent_dirs = {aid: root / f"dir_{aid}" for aid in sm.SUPPORTED_SESSION_AGENTS}

            # Hermes SQLite DB with active lease
            hdir = agent_dirs["hermes"]
            hdir.mkdir()
            con = sqlite3.connect(hdir / "state.db")
            con.execute(
                """CREATE TABLE sessions (
                    id TEXT, source TEXT, title TEXT, display_name TEXT, model TEXT,
                    cwd TEXT, started_at REAL, ended_at REAL, end_reason TEXT,
                    last_activity_at REAL, last_activity_description TEXT,
                    input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
                    hidden INTEGER DEFAULT 0
                )"""
            )
            con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT)")
            con.execute("CREATE TABLE session_turn_leases (session_id TEXT)")
            con.execute(
                "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
                ("hm-1", "discord", "整理日报", None, "nous-hermes", "/tmp/work", now - 30, None, None, now - 2, "run_command", 1200, 300, 100),
            )
            con.execute("INSERT INTO messages (session_id, role, content) VALUES ('hm-1','user','帮我整理今日日报')")
            con.execute("INSERT INTO session_turn_leases VALUES ('hm-1')")
            con.commit()
            con.close()

            # Pi & Oh My Pi (JSONL v3)
            for pid in ("pi", "omp"):
                pdir = agent_dirs[pid]
                pdir.mkdir()
                pf = pdir / f"sess-{pid}.jsonl"
                pf.write_text(
                    "\n".join([
                        json.dumps({"type": "session", "version": 3, "id": f"{pid}-1", "timestamp": now - 60, "cwd": "/tmp/pi-app"}),
                        json.dumps({"type": "message", "timestamp": now - 20, "message": {"role": "user", "content": [{"type": "text", "text": f"运行 {pid} 任务"}]}}),
                        json.dumps({"type": "message", "timestamp": now - 10, "message": {"role": "assistant", "model": "gpt-5", "content": [{"type": "text", "text": "已完成验证"}]}}),
                    ]) + "\n",
                    encoding="utf-8",
                )
                os.utime(pf, (now - 10, now - 10))

            # Gemini CLI JSON
            gdir = agent_dirs["gemini"]
            gdir.mkdir()
            gf = gdir / "session-1.json"
            gf.write_text(
                json.dumps({
                    "sessionId": "gem-1",
                    "cwd": "/tmp/gem-proj",
                    "messages": [
                        {"type": "user", "content": "优化 SQL 查询"},
                        {"type": "gemini", "model": "gemini-2.5-pro", "content": "已添加复合索引", "tokens": {"input": 900, "output": 200}},
                    ],
                }),
                encoding="utf-8",
            )
            os.utime(gf, (now - 15, now - 15))

            # OpenCode SQLite DB
            odir = agent_dirs["opencode"]
            odir.mkdir()
            ocon = sqlite3.connect(odir / "opencode.db")
            ocon.execute("CREATE TABLE session (id TEXT, title TEXT, directory TEXT, time_created REAL, time_updated REAL)")
            ocon.execute("INSERT INTO session VALUES ('oc-1', '重构鉴权中间件', '/tmp/api', ?, ?)", (now - 80, now - 12))
            ocon.commit()
            ocon.close()

            # All 10 generic JSONL agents
            generic_ids = (
                "claude-desktop", "grokbuild", "openclaw", "mcode", "kimi",
                "dsh", "copilot", "workbuddy", "codebuddy", "zcode",
            )
            for gid in generic_ids:
                gpath = agent_dirs[gid]
                gpath.mkdir()
                f = gpath / f"{gid}-sess.jsonl"
                f.write_text(
                    "\n".join([
                        json.dumps({"type": "user", "sessionId": f"{gid}-1", "cwd": f"/tmp/{gid}-ws", "timestamp": now - 50, "message": {"role": "user", "content": f"测试 {gid}"}}),
                        json.dumps({"type": "assistant", "timestamp": now - 18, "message": {"role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": f"{gid} 已完成"}]}}),
                    ]) + "\n",
                    encoding="utf-8",
                )
                os.utime(f, (now - 18, now - 18))

            res = sm.collect_local_sessions(agent_dirs=agent_dirs, now_epoch=now, limit=30)
            found_agents = {s["agent"] for s in res["sessions"]}
            expected_15 = {"hermes", "pi", "omp", "gemini", "opencode", *generic_ids}
            self.assertEqual(found_agents, expected_15)
            hermes_item = next(s for s in res["sessions"] if s["agent"] == "hermes")
            self.assertEqual(hermes_item["lifecycle"], "running")
            self.assertEqual(hermes_item["activity"], "executing")

    def test_generic_jsonl_text_without_stop_reason_stays_running(self):
        """A live turn with streamed assistant text (no explicit stop) must stay
        'running', not flip to 'succeeded' on the first text block. Regression
        test for: phone App marked a task 已完成 right after the first reply.
        """
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "live.jsonl"
            # Same event shape WorkBuddy/CodeBuddy emit: assistant output_text
            # with empty stop_reason, interleaved with function_call rounds.
            f.write_text(
                "\n".join([
                    json.dumps({"type": "user", "timestamp": now - 30,
                                "content": [{"type": "input_text", "text": "帮我改个 bug"}]}),
                    json.dumps({"type": "message", "role": "assistant", "timestamp": now - 20,
                                "content": [{"type": "output_text", "text": "我先看一下代码"}]}),
                    json.dumps({"type": "function_call", "name": "Bash", "timestamp": now - 12}),
                    json.dumps({"type": "function_call_result", "timestamp": now - 10}),
                    json.dumps({"type": "message", "role": "assistant", "timestamp": now - 2,
                                "content": [{"type": "output_text", "text": "正在修复中"}]}),
                ]) + "\n",
                encoding="utf-8",
            )
            os.utime(f, (now, now))
            rec = sm._parse_generic_jsonl("workbuddy", f, now)
            self.assertEqual(rec["lifecycle"], "running")
            self.assertNotEqual(rec["lifecycle"], "succeeded")

            # An explicit stop reason still means done (unchanged behaviour).
            f2 = Path(tmp) / "done.jsonl"
            f2.write_text(
                "\n".join([
                    json.dumps({"type": "user", "timestamp": now - 30, "content": "hi"}),
                    json.dumps({"type": "message", "role": "assistant", "timestamp": now - 5,
                                "stop_reason": "end_turn",
                                "content": [{"type": "output_text", "text": "已完成"}]}),
                ]) + "\n",
                encoding="utf-8",
            )
            os.utime(f2, (now - 5, now - 5))
            rec2 = sm._parse_generic_jsonl("workbuddy", f2, now)
            self.assertEqual(rec2["lifecycle"], "succeeded")

    def test_stale_running_session_downgrades_to_idle(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent_dirs = {aid: root / f"empty_{aid}" for aid in sm.SUPPORTED_SESSION_AGENTS}
            cx_dir = root / "codex"
            cx_dir.mkdir()
            cx_file = cx_dir / "old-run.jsonl"
            cx_file.write_text(
                json.dumps({
                    "timestamp": "2026-12-10T10:00:00Z",
                    "type": "event_msg",
                    "payload": {"type": "task_started"},
                })
                + "\n",
                encoding="utf-8",
            )
            os.utime(cx_file, (now - 600, now - 600))
            agent_dirs["codex"] = cx_dir
            res = sm.collect_local_sessions(agent_dirs=agent_dirs, now_epoch=now)
            self.assertEqual(len(res["sessions"]), 1)
            self.assertEqual(res["sessions"][0]["lifecycle"], "idle")
            self.assertEqual(res["summary"]["running"], 0)

    def test_filters_subagents_and_supports_desktop_only(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent_dirs = {aid: root / f"empty_{aid}" for aid in sm.SUPPORTED_SESSION_AGENTS}

            # 1. Codex: desktop main session (with >20KB session_meta) + guardian subagent + CLI session
            cx_dir = root / "codex_sessions"
            cx_dir.mkdir()
            pad = "x" * 24000
            desk_f = cx_dir / "rollout-desktop.jsonl"
            desk_f.write_text(
                "\n".join([
                    json.dumps({
                        "timestamp": "2026-12-11T10:00:00Z",
                        "type": "session_meta",
                        "payload": {
                            "id": "01a263cf-7c3c-79d0-8247-c0e830a5471e",
                            "cwd": "/tmp/MyProj",
                            "originator": "Codex Desktop",
                            "source": "vscode",
                            "instructions": pad,
                        },
                    }),
                    json.dumps({
                        "timestamp": "2026-12-11T10:00:01Z",
                        "type": "event_msg",
                        "payload": {"type": "user_message", "message": "桌面主会话问题"},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            os.utime(desk_f, (now - 10, now - 10))

            sub_f = cx_dir / "rollout-subagent.jsonl"
            sub_f.write_text(
                "\n".join([
                    json.dumps({
                        "timestamp": "2026-12-11T10:01:00Z",
                        "type": "session_meta",
                        "payload": {
                            "id": "01a263d1-1ca0-77b3-b0ea-2d54c8467a8a",
                            "cwd": "/tmp/MyProj",
                            "originator": "Codex Desktop",
                            "source": {"subagent": {"other": "guardian"}},
                        },
                    }),
                    json.dumps({
                        "timestamp": "2026-12-11T10:01:01Z",
                        "type": "event_msg",
                        "payload": {"type": "user_message", "message": "guardian internal check"},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            os.utime(sub_f, (now - 5, now - 5))

            cli_f = cx_dir / "rollout-cli.jsonl"
            cli_f.write_text(
                "\n".join([
                    json.dumps({
                        "timestamp": "2026-12-11T10:00:30Z",
                        "type": "session_meta",
                        "payload": {
                            "id": "01a263d2-cli",
                            "cwd": "/tmp/MyProj",
                            "originator": "codex_cli_rs",
                            "source": "cli",
                        },
                    }),
                    json.dumps({
                        "timestamp": "2026-12-11T10:00:31Z",
                        "type": "event_msg",
                        "payload": {"type": "user_message", "message": "终端 CLI 会话"},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            os.utime(cli_f, (now - 8, now - 8))
            agent_dirs["codex"] = cx_dir

            # 2. Antigravity: user root session + SYSTEM subagent transcript
            ag_dir = root / "ag_brain"
            root_tr = ag_dir / "conv-user-1" / ".system_generated" / "logs" / "transcript.jsonl"
            root_tr.parent.mkdir(parents=True)
            root_tr.write_text(
                json.dumps({
                    "step_index": 0,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "status": "DONE",
                    "created_at": "2026-12-11T10:00:00Z",
                    "content": "<USER_REQUEST>\n主会话任务\n</USER_REQUEST>",
                }) + "\n",
                encoding="utf-8",
            )
            os.utime(root_tr, (now - 12, now - 12))

            sub_tr = ag_dir / "conv-sub-1" / ".system_generated" / "logs" / "transcript.jsonl"
            sub_tr.parent.mkdir(parents=True)
            sub_tr.write_text(
                json.dumps({
                    "step_index": 0,
                    "source": "SYSTEM",
                    "type": "SYSTEM_MESSAGE",
                    "status": "DONE",
                    "created_at": "2026-12-11T10:02:00Z",
                    "content": "The following is a <SYSTEM_MESSAGE> not actually sent by the user.",
                }) + "\n",
                encoding="utf-8",
            )
            os.utime(sub_tr, (now - 2, now - 2))
            agent_dirs["antigravity"] = ag_dir

            all_res = sm.collect_local_sessions(agent_dirs=agent_dirs, now_epoch=now, desktop_only=False)
            ids_all = {s["raw_session_id"] for s in all_res["sessions"]}
            self.assertIn("01a263cf-7c3c-79d0-8247-c0e830a5471e", ids_all)
            self.assertIn("01a263d2-cli", ids_all)
            self.assertIn("conv-user-1", ids_all)
            self.assertNotIn("01a263d1-1ca0-77b3-b0ea-2d54c8467a8a", ids_all)
            self.assertNotIn("conv-sub-1", ids_all)

            desk_res = sm.collect_local_sessions(agent_dirs=agent_dirs, now_epoch=now, desktop_only=True)
            ids_desk = {s["raw_session_id"] for s in desk_res["sessions"]}
            self.assertEqual(ids_desk, {"01a263cf-7c3c-79d0-8247-c0e830a5471e", "conv-user-1"})
            cx_rec = next(s for s in desk_res["sessions"] if s["agent"] == "codex")
            self.assertEqual(cx_rec["origin"], "Codex App")
            self.assertTrue(cx_rec["is_desktop"])
            self.assertTrue(cx_rec["can_target"])
            self.assertEqual(cx_rec["cwd"], "/tmp/MyProj")

    def test_extract_reply_digest_captures_tail_summary(self):
        long_reply = (
            "先结合项目文档进行分析：\n\n"
            + ("这是一段较长的中间分析过程，列举了许多实现细节和背景信息。" * 10)
            + "\n\n### 总结\n- 推荐采用 `05_Prompts_And_Scripts` 目录方案\n- 你更倾向哪种方案？"
        )
        lead, tail, is_tail = sm._extract_reply_digest(long_reply)
        self.assertTrue(is_tail)
        self.assertIn("先结合项目文档", lead)
        self.assertIn("05_Prompts_And_Scripts", tail)
        self.assertIn("你更倾向哪种方案？", tail)

        short_reply = "已安装完成，测试通过。"
        s_lead, s_tail, s_is_tail = sm._extract_reply_digest(short_reply)
        self.assertFalse(s_is_tail)
        self.assertEqual(s_tail, short_reply)

    def test_antigravity_uses_db_project_and_filters_children_and_archived(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent_dirs = {aid: root / f"empty_{aid}" for aid in sm.SUPPORTED_SESSION_AGENTS}
            ag_base = root / "antigravity"
            brain = ag_base / "brain"
            brain.mkdir(parents=True)

            # Create SQLite conversation_summaries.db matching Antigravity Desktop schema
            con = sqlite3.connect(ag_base / "conversation_summaries.db")
            con.execute(
                """CREATE TABLE conversation_summaries (
                    conversation_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    project_id TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT '',
                    app_data_dir TEXT NOT NULL DEFAULT '',
                    parent_conversation_id TEXT NOT NULL DEFAULT '',
                    workspace_uris TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT ''
                )"""
            )
            con.execute(
                """CREATE TABLE conversations_fts (
                    conversation_id TEXT,
                    chunk_index INTEGER,
                    project TEXT,
                    archived INTEGER
                )"""
            )
            con.execute(
                "CREATE TABLE conversation_parents (conversation_id TEXT PRIMARY KEY, parent_id TEXT NOT NULL)"
            )
            con.execute(
                "INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?,?,?)",
                (
                    "conv-voicedrop",
                    "DemoApp Product Name Ideas",
                    "proj-1",
                    "",
                    "antigravity",
                    "",
                    '["file:///Users/demo/My-AI/AI-Codex/AI-Passport"]',
                    "CASCADE_RUN_STATUS_IDLE",
                ),
            )
            con.execute("INSERT INTO conversations_fts VALUES ('conv-voicedrop', -1, 'AI-Passport', 0)")
            con.execute(
                "INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?,?,?)",
                (
                    "conv-archived",
                    "Archived Chat",
                    "proj-1",
                    "",
                    "antigravity",
                    "",
                    '["file:///Users/demo/My-AI/AI-Codex/AI-Passport"]',
                    "CASCADE_RUN_STATUS_IDLE",
                ),
            )
            con.execute("INSERT INTO conversations_fts VALUES ('conv-archived', -1, 'AI-Passport', 1)")
            con.execute(
                "INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?,?,?)",
                (
                    "conv-cli",
                    "CLI Run",
                    "default-cli-project",
                    "CORTEX_TRAJECTORY_SOURCE_CLI",
                    "antigravity-cli",
                    "",
                    '["file:///Users/demo/My-AI/Antigravity/discord-bot"]',
                    "CASCADE_RUN_STATUS_IDLE",
                ),
            )
            # Unarchived conversation older than 14 days (25d) must still be returned
            con.execute(
                "INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?,?,?)",
                (
                    "conv-old-active",
                    "Old Active Project",
                    "proj-2",
                    "",
                    "",
                    "",
                    '["file:///Users/demo/My-AI/AI-Codex/MeetingNotes"]',
                    "CASCADE_RUN_STATUS_IDLE",
                ),
            )
            con.execute("INSERT INTO conversations_fts VALUES ('conv-old-active', -1, 'MeetingNotes', 0)")
            # Side-question child only present in conversation_parents (not in conversation_summaries)
            con.execute("INSERT INTO conversation_parents VALUES ('conv-side-q', 'conv-voicedrop')")
            con.commit()
            con.close()

            def write_tr(cid: str, content: str, age: int):
                tr = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
                tr.parent.mkdir(parents=True)
                tr.write_text(
                    "\n".join([
                        json.dumps({
                            "step_index": 0,
                            "type": "USER_INPUT",
                            "status": "DONE",
                            "created_at": "2026-12-14T05:00:00Z",
                            "content": f"<USER_REQUEST>\n{content}\n</USER_REQUEST>",
                        }),
                        json.dumps({
                            "step_index": 1,
                            "type": "PLANNER_RESPONSE",
                            "status": "DONE",
                            "created_at": "2026-12-14T05:01:00Z",
                            "content": "参考路径 /Users/demo/My-AI/AI-Codex/DemoCRM/source/backend/app.py",
                        }),
                    ]) + "\n",
                    encoding="utf-8",
                )
                os.utime(tr, (now - age, now - age))

            write_tr("conv-voicedrop", "讨论 DemoApp 命名", 10)
            write_tr("conv-archived", "已归档会话", 20)
            write_tr("conv-cli", "CLI 任务", 30)
            write_tr("conv-side-q", "侧边追问", 5)
            write_tr("conv-old-active", "25天前未归档", 25 * 86400)
            write_tr("conv-old-orphan", "25天前孤儿会话", 25 * 86400)

            agent_dirs["antigravity"] = brain
            desk = sm.collect_local_sessions(agent_dirs=agent_dirs, now_epoch=now, desktop_only=True)
            ids_desk = [s["raw_session_id"] for s in desk["sessions"]]
            self.assertEqual(ids_desk, ["conv-voicedrop", "conv-old-active"])
            rec = desk["sessions"][0]
            self.assertEqual(rec["project"], "AI-Passport")
            self.assertEqual(rec["cwd"], "/Users/demo/My-AI/AI-Codex/AI-Passport")
            self.assertEqual(rec["title"], "AI-Passport · DemoApp Product Name Ideas")

            all_res = sm.collect_local_sessions(agent_dirs=agent_dirs, now_epoch=now, desktop_only=False)
            ids_all = {s["raw_session_id"] for s in all_res["sessions"]}
            self.assertEqual(ids_all, {"conv-voicedrop", "conv-cli", "conv-old-active"})
            cli_rec = next(s for s in all_res["sessions"] if s["raw_session_id"] == "conv-cli")
            self.assertFalse(cli_rec["is_desktop"])

    def test_codex_project_aliases_state5_dedup_and_history_db_full_reply(self):
        import sqlite3

        now = 1_797_200_000.0
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            codex_home = home / ".codex"
            sessions_dir = codex_home / "sessions"
            sessions_dir.mkdir(parents=True)

            # 1) .codex-global-state.sqlite with custom project display name (GenOffice -> Office)
            gs_db = codex_home / ".codex-global-state.sqlite"
            c1 = sqlite3.connect(gs_db)
            c1.execute("CREATE TABLE settings (scope TEXT, key TEXT, value TEXT)")
            c1.execute(
                "INSERT INTO settings VALUES ('global', 'local-projects', ?)",
                (json.dumps({
                    "p-office": {"id": "p-office", "name": "Office", "rootPaths": ["/work/GenOffice"]},
                    "p-saibo": {"id": "p-saibo", "name": "赛博女友", "rootPaths": ["/work/赛博女友"]},
                }),),
            )
            c1.execute(
                "INSERT INTO settings VALUES ('global', 'thread-project-assignments', ?)",
                (json.dumps({}),),
            )
            c1.execute(
                "INSERT INTO settings VALUES ('global', 'projectless-thread-ids', ?)",
                (json.dumps(["t-projectless"]),),
            )
            c1.commit()
            c1.close()

            # 2) Live .jsonl for Office thread (using folder GenOffice)
            p_office = sessions_dir / "t-office.jsonl"
            p_office.write_text(
                "\n".join([
                    json.dumps({
                        "type": "session_meta",
                        "timestamp": "2026-12-14T05:00:00Z",
                        "payload": {"id": "t-office", "cwd": "/work/GenOffice", "originator": "Codex Desktop", "source": "vscode"},
                    }),
                    json.dumps({
                        "type": "event_msg",
                        "timestamp": "2026-12-14T05:00:05Z",
                        "payload": {"type": "user_message", "message": "查找桌面合同文件"},
                    }),
                    json.dumps({
                        "type": "event_msg",
                        "timestamp": "2026-12-14T05:00:10Z",
                        "payload": {"type": "task_complete", "last_agent_message": "已找到 2 份合同。"},
                    }),
                ]),
                encoding="utf-8",
            )
            os.utime(p_office, (now - 10, now - 10))

            # 3) state_5.sqlite containing duplicate of t-office, old t-saibo (no jsonl), and stray unregistered folder
            s5_db = codex_home / "state_5.sqlite"
            c2 = sqlite3.connect(s5_db)
            c2.execute(
                """CREATE TABLE threads (
                    id TEXT, cwd TEXT, rollout_path TEXT, updated_at REAL, created_at REAL,
                    name TEXT, title TEXT, first_user_message TEXT, preview TEXT,
                    source TEXT, originator TEXT, model TEXT, project_id TEXT,
                    archived INTEGER, agent_role TEXT
                )"""
            )
            c2.executemany(
                "INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    ("t-office", "/work/GenOffice", str(p_office), now - 10, now - 20, "查找桌面合同文件", "", "查找桌面合同文件", "", "vscode", "Codex Desktop", "gpt-5", "", 0, None),
                    ("t-saibo", "/work/赛博女友", "", now - 25 * 86400, now - 25 * 86400, "搭建开源替代方案", "", "搭建开源替代方案", "", "vscode", "Codex Desktop", "gpt-5", "", 0, None),
                    ("t-stray", "/Users/demo/Documents/Codex/2026-10-05/b", "", now - 30 * 86400, now - 30 * 86400, "临时测试", "", "临时测试", "", "vscode", "Codex Desktop", "gpt-5", "", 0, None),
                ],
            )
            c2.commit()
            c2.close()

            # 4) thread_history_1.sqlite for pruned t-saibo full reply
            th_db = codex_home / "thread_history_1.sqlite"
            c3 = sqlite3.connect(th_db)
            c3.execute("CREATE TABLE thread_items (thread_id TEXT, item_type TEXT, item_json TEXT, rollout_ordinal INTEGER)")
            c3.executemany(
                "INSERT INTO thread_items VALUES (?,?,?,?)",
                [
                    ("t-saibo", "userMessage", json.dumps({"content": [{"type": "text", "text": "帮我调研开源替代方案"}]}), 1),
                    ("t-saibo", "agentMessage", json.dumps({"text": "已完成调研，推荐以下 3 个方案。"}), 2),
                ],
            )
            c3.commit()
            c3.close()

            agent_dirs = {aid: home / ("empty_" + aid) for aid in sm.SUPPORTED_SESSION_AGENTS}
            agent_dirs["codex"] = sessions_dir
            res = sm.collect_local_sessions(agent_dirs=agent_dirs, now_epoch=now, desktop_only=True)
            ids = [s["id"] for s in res["sessions"]]
            self.assertEqual(len(ids), len(set(ids)), "Must never emit duplicate session IDs")
            self.assertEqual(set(ids), {"codex:t-office", "codex:t-saibo"})

            by_id = {s["id"]: s for s in res["sessions"]}
            self.assertEqual(by_id["codex:t-office"]["project"], "Office")
            self.assertEqual(by_id["codex:t-office"]["lifecycle"], "succeeded")
            self.assertEqual(by_id["codex:t-saibo"]["project"], "赛博女友")

            # Full-reply fallback from thread_history_1.sqlite
            reply = sm.get_session_full_reply("codex:t-saibo", max_turns=3, home=home)
            self.assertTrue(reply["ok"])
            self.assertEqual(len(reply["turns"]), 2)
            self.assertIn("推荐以下 3 个方案", reply["full_reply"])

            # projectless-thread-ids maps cleanly to 未归类对话
            pm = sm._load_codex_project_meta(sessions_dir)
            self.assertEqual(sm._resolve_codex_project("t-projectless", "/Users/demo/Documents/Codex/b", pm), "未归类对话")


class TestFullReplyGrowingWindow(unittest.TestCase):
    """Long sessions must be readable beyond the last three rounds."""

    def _build_big_workbuddy_log(self, home: Path, sid: str, rounds: int = 12):
        proj = home / ".workbuddy" / "projects" / "demo-project"
        proj.mkdir(parents=True, exist_ok=True)
        target = proj / f"{sid}.jsonl"
        filler = "X" * 140000  # mimics large tool-result / context lines
        lines = []
        for i in range(1, rounds + 1):
            lines.append(json.dumps({"type": "function_call_result", "content": filler}))
            lines.append(json.dumps({
                "type": "message", "role": "user",
                "content": [{"type": "input_text", "text": f"<user_query>问题-{i}</user_query>"}],
            }))
            lines.append(json.dumps({
                "type": "message", "role": "assistant",
                "content": [{"type": "text", "text": f"回复-{i}"}],
            }))
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return target

    def test_short_turns_report_has_more_on_large_log(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            sid = "wb-long-session"
            target = self._build_big_workbuddy_log(home, sid)
            self.assertGreater(target.stat().st_size, 1024 * 1024)

            # A fixed 512KB tail window alone cannot cover this many rounds.
            old_turns, has_earlier = sm._read_generic_jsonl_full_turns(
                "workbuddy", sid, home, want_messages=0
            )
            self.assertLess(len(old_turns), 12)
            self.assertTrue(has_earlier)

            reply = sm.get_session_full_reply(f"workbuddy:{sid}", max_turns=3, home=home)
            self.assertTrue(reply["ok"])
            self.assertEqual(len(reply["turns"]), 6)
            self.assertTrue(reply["has_more"])
            self.assertIn("回复-12", reply["turns"][-1]["text"])

    def test_loading_more_turns_reaches_earlier_rounds(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            sid = "wb-long-session"
            self._build_big_workbuddy_log(home, sid)

            # 9 rounds reaches well before the initial 3-round window.
            reply = sm.get_session_full_reply(f"workbuddy:{sid}", max_turns=9, home=home)
            texts = [t["text"] for t in reply["turns"]]
            self.assertIn("问题-4", texts)
            self.assertTrue(reply["has_more"])

            # Once the whole file has been read, no more "load earlier" prompt.
            full = sm.get_session_full_reply(f"workbuddy:{sid}", max_turns=30, home=home)
            self.assertFalse(full["has_more"])
            self.assertEqual(len(full["turns"]), 24)
            self.assertIn("问题-1", [t["text"] for t in full["turns"]])

    def test_codex_and_antigravity_readers_grow_window(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            filler = "Y" * 140000
            # Codex rollout
            cx = home / ".codex" / "sessions" / "demo"
            cx.mkdir(parents=True, exist_ok=True)
            cx_file = cx / "cx-long.jsonl"
            lines = []
            for i in range(1, 11):
                lines.append(json.dumps({"type": "event_msg", "payload": {"note": filler}}))
                lines.append(json.dumps({
                    "type": "response_item",
                    "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": f"codex-q-{i}"}]},
                }))
                lines.append(json.dumps({
                    "type": "response_item",
                    "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": f"codex-a-{i}"}]},
                }))
            cx_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
            reply = sm.get_session_full_reply("codex:cx-long", max_turns=9, home=home)
            self.assertIn("codex-a-10", [t["text"] for t in reply["turns"]])
            self.assertIn("codex-q-2", [t["text"] for t in reply["turns"]])

            # Antigravity transcript
            ag = home / ".gemini" / "antigravity" / "brain" / "ag-long" / ".system_generated" / "logs"
            ag.mkdir(parents=True, exist_ok=True)
            lines = []
            for i in range(1, 11):
                lines.append(json.dumps({"role": "tool", "text": filler}))
                lines.append(json.dumps({"role": "user", "text": f"ag-q-{i}"}))
                lines.append(json.dumps({"role": "model", "text": f"ag-a-{i}"}))
            (ag / "transcript_full.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
            reply = sm.get_session_full_reply("antigravity:ag-long", max_turns=9, home=home)
            texts = [t["text"] for t in reply["turns"]]
            self.assertIn("ag-a-10", texts)
            self.assertIn("ag-q-2", texts)


class TestInternalContextSummaries(unittest.TestCase):
    """Agent-injected compaction summaries must never show as "你发送".

    Regression for: the phone's full reply drawer displayed a giant
    <conversation_history_summary> block as if the user had typed it.
    """

    PURE_SUMMARY = (
        "<conversation_history_summary>\n"
        "Summary of the conversation between an AI agent and a user.\n"
        "All tasks described below are already completed.\n"
        "**DO NOT re-run, re-do or re-execute any of the tasks mentioned!**\n"
        "Use this summary only for context understanding.\n\n"
        "<analysis>\n按时间复核：项目识别与安装包定位…\n</analysis>\n"
        "<summary>\n1. “你看一下这里面有一个 VoPort 的项目”\n</summary>\n"
        "</conversation_history_summary>"
    )

    def _wb_log(self, home: Path, sid: str, events: list[dict]) -> Path:
        d = home / ".workbuddy" / "projects" / "test-project"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{sid}.jsonl"
        f.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")
        return f

    @staticmethod
    def _user(text: str) -> dict:
        return {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}

    @staticmethod
    def _assistant(text: str, stop: str = "end_turn") -> dict:
        return {"type": "message", "role": "assistant", "stop_reason": stop,
                "content": [{"type": "output_text", "text": text}]}

    def test_pure_summary_filtered_but_embedded_real_query_kept(self):
        self.assertTrue(sm._is_internal_context_message(self.PURE_SUMMARY))
        self.assertEqual(sm._extract_user_query(self.PURE_SUMMARY), "")
        self.assertEqual(sm._user_prompt_from_content([{"type": "input_text", "text": self.PURE_SUMMARY}]), "")

        # A <cb_summary> is a SEPARATE agent-written message that replays
        # historical <user_query> blocks. The real new question is the next
        # message, so treating "last wrapper = new question" showed an old
        # question as if the user had just said it again.
        replay = (
            "<cb_summary>\nSummary of the conversation so far:\n"
            "The conversation is between an AI agent and a user.\n"
            "<user_query>为什么你开始没完没了地给我回复英文呢？</user_query>\n"
            "<user_query>继续</user_query>\n</cb_summary>"
        )
        self.assertEqual(sm._extract_user_query(replay), "")
        self.assertEqual(sm._user_prompt_from_content([{"type": "input_text", "text": replay}]), "")
        # Some clients append a genuine question after the replay block.
        self.assertEqual(
            sm._extract_user_query(replay + "\n<user_query>帮我改个 bug</user_query>"),
            "帮我改个 bug",
        )
        self.assertEqual(sm._extract_user_query("<user_query>帮我改个 bug</user_query>"), "帮我改个 bug")
        self.assertFalse(sm._is_internal_context_message("你看一下这里面有一个 VoPort 的项目"))

    def test_full_reply_drawer_excludes_injected_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            sid = "wb-summary-1"
            self._wb_log(home, sid, [
                self._user("<user_query>第一问：项目在哪</user_query>"),
                self._assistant("在项目目录里"),
                self._user(self.PURE_SUMMARY),
                self._assistant("已复核完成"),
                self._user("<user_query>第二问：开关在哪</user_query>"),
                self._assistant("不在设置里"),
            ])
            turns, has_earlier = sm._read_generic_jsonl_full_turns("workbuddy", sid, home)
            texts = [t["text"] for t in turns]
            joined = "\n".join(texts)
            self.assertFalse(has_earlier)
            self.assertNotIn("All tasks described below are already completed", joined)
            self.assertNotIn("<conversation_history_summary>", joined)
            self.assertNotIn("<analysis>", joined)
            self.assertIn("第一问：项目在哪", joined)
            self.assertIn("第二问：开关在哪", joined)
            self.assertTrue(all(t["role"] in ("user", "assistant") for t in turns))

            reply = sm.get_session_full_reply(f"workbuddy:{sid}", max_turns=3, home=home)
            self.assertTrue(reply.get("ok"))
            self.assertNotIn("All tasks described below", "\n".join(t["text"] for t in reply["turns"]))

    def test_summary_does_not_override_prompt_or_reopen_finished_session(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            f = self._wb_log(Path(tmp), "wb-summary-2", [
                self._user("<user_query>帮我查个问题</user_query>"),
                self._assistant("查清楚了"),
                self._user(self.PURE_SUMMARY),
            ])
            os.utime(f, (now, now))
            rec = sm._parse_generic_jsonl("workbuddy", f, now)
            self.assertIsNotNone(rec)
            self.assertNotIn("All tasks described below", rec["user_prompt"])
            self.assertEqual(rec["user_prompt"], "帮我查个问题")
            # A completed turn must not flip back to 处理中 because of a
            # role=user context-compaction message.
            self.assertEqual(rec["lifecycle"], "succeeded")


class TestGeneratedUserEvents(unittest.TestCase):
    """Agent-written role=user events must not become "你发送" bubbles.

    Regression for two real screenshots: a <task-notification> with English
    shell output shown as a user message, and two separately sent questions
    glued into a single bubble whose reply belonged only to the second one.
    """

    TASK_NOTIFICATION = (
        "<task-notification>\n<task-id>sbAp5I</task-id>\n"
        "<tool-use-id>chatcmpl-tool-832538e8bf724044</tool-use-id>\n"
        "<status>completed</status>\n"
        "<summary>Background command &quot;grep -aoiE usageLeft&quot; completed with exit code 0</summary>\n"
        "</task-notification>\n\n"
        "Use the TaskOutput tool with task_id=\"sbAp5I\" to retrieve unread output.\n"
        "[SYSTEM NOTIFICATION - NOT USER INPUT] This is an automated background-task "
        "event, not a message from the user."
    )
    CB_REPLAY = (
        "<cb_summary>\nSummary of the conversation so far:\n"
        "<user_query>第一问：这段摘要是谁发的</user_query>\n"
        "</cb_summary>"
    )

    def _log(self, home: Path, sid: str, events: list[dict]) -> Path:
        d = home / ".workbuddy" / "projects" / "test-project"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{sid}.jsonl"
        f.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")
        return f

    @staticmethod
    def _user(text: str, **extra) -> dict:
        e = {"type": "message", "role": "user",
             "content": [{"type": "input_text", "text": text}]}
        e.update(extra)
        return e

    @staticmethod
    def _assistant(text: str, stop: str = "end_turn", **extra) -> dict:
        e = {"type": "message", "role": "assistant", "stop_reason": stop,
             "content": [{"type": "output_text", "text": text}]}
        e.update(extra)
        return e

    def test_notification_reply_dropped_with_its_request(self):
        """The agent's answer to a system notification is not a real reply either."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            sid = "wb-notify-reply"
            note = dict(isMeta=True, backgroundTaskNotification=True,
                        __codebuddyInteractionType="notification",
                        conversationRequestId="req-note")
            self._log(home, sid, [
                self._user("<user_query>第一问：积分多少</user_query>",
                           providerData={"conversationRequestId": "req-1"}),
                self._assistant("343.16 积分", providerData={"conversationRequestId": "req-1"}),
                self._user(self.TASK_NOTIFICATION, providerData=note),
                self._assistant("收到的是一条后台任务完成通知，不是新指令",
                                providerData={"conversationRequestId": "req-note"}),
                self._user("<user_query>第二问：通知做完了吗</user_query>",
                           providerData={"conversationRequestId": "req-2"}),
                self._assistant("做完了", providerData={"conversationRequestId": "req-2"}),
            ])
            turns, _ = sm._read_generic_jsonl_full_turns("workbuddy", sid, home)
            self.assertEqual(
                [(t["role"], t["text"]) for t in turns],
                [("user", "第一问：积分多少"), ("assistant", "343.16 积分"),
                 ("user", "第二问：通知做完了吗"), ("assistant", "做完了")],
            )

    def test_task_notification_filtered_from_full_reply_and_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            sid = "wb-tasknote-1"
            f = self._log(home, sid, [
                self._user("<user_query>帮我看一下积分</user_query>"),
                self._assistant("积分是 343.16"),
                self._user(self.TASK_NOTIFICATION),
                self._assistant("收到的是一条后台任务完成通知，不是新指令"),
            ])
            turns, _ = sm._read_generic_jsonl_full_turns("workbuddy", sid, home)
            joined = "\n".join(t["text"] for t in turns)
            self.assertNotIn("SYSTEM NOTIFICATION", joined)
            self.assertNotIn("sbAp5I", joined)
            self.assertNotIn("tool-use-id", joined)
            self.assertIn("帮我看一下积分", joined)
            self.assertIn("收到的是一条后台任务完成通知", joined)
            self.assertEqual(sm._extract_user_query(self.TASK_NOTIFICATION), "")

            now = time.time()
            os.utime(f, (now, now))
            rec = sm._parse_generic_jsonl("workbuddy", f, now)
            self.assertIsNotNone(rec)
            self.assertEqual(rec["user_prompt"], "帮我看一下积分")

    def test_two_separate_questions_stay_two_bubbles_with_matched_replies(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            sid = "wb-two-questions"
            self._log(home, sid, [
                self._user("<user_query>第一问：这段话好像不是我发的</user_query>"),
                self._assistant("查清楚了：那是上下文压缩摘要"),
                # Agent-written replay, structurally marked, immediately before
                # the user's second (independently sent) message.
                self._user(self.CB_REPLAY, logicalParentId="parent-1"),
                self._user("<user_query>第二问：首页额度要显示积分</user_query>"),
                self._assistant("我先摸清额度卡片现在怎么渲染"),
            ])
            turns, _ = sm._read_generic_jsonl_full_turns("workbuddy", sid, home)
            self.assertEqual(
                [(t["role"], t["text"]) for t in turns],
                [
                    ("user", "第一问：这段话好像不是我发的"),
                    ("assistant", "查清楚了：那是上下文压缩摘要"),
                    ("user", "第二问：首页额度要显示积分"),
                    ("assistant", "我先摸清额度卡片现在怎么渲染"),
                ],
            )
            reply = sm.get_session_full_reply(f"workbuddy:{sid}", max_turns=3, home=home)
            self.assertTrue(reply.get("ok"))
            texts = [t["text"] for t in reply["turns"]]
            self.assertNotIn("第一问：这段摘要是谁发的", texts)
            self.assertIn("第一问：这段话好像不是我发的", texts)
            self.assertIn("第二问：首页额度要显示积分", texts)
            # Each question is followed by its own reply.
            self.assertEqual(texts[texts.index("第一问：这段话好像不是我发的") + 1],
                             "查清楚了：那是上下文压缩摘要")
            self.assertEqual(texts[texts.index("第二问：首页额度要显示积分") + 1],
                             "我先摸清额度卡片现在怎么渲染")

    def test_streamed_assistant_blocks_still_folded(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            sid = "wb-stream-1"
            self._log(home, sid, [
                self._user("<user_query>继续</user_query>"),
                self._assistant("第一段", "tool_use"),
                self._assistant("第二段", "tool_use"),
                self._assistant("收尾", "end_turn"),
            ])
            turns, _ = sm._read_generic_jsonl_full_turns("workbuddy", sid, home)
            self.assertEqual(len(turns), 2)
            self.assertEqual(turns[1]["text"], "第一段\n\n第二段\n\n收尾")

    def test_continuation_event_does_not_reopen_finished_session(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            sid = "wb-continuation"
            f = self._log(home, sid, [
                self._user("<user_query>帮我查个问题</user_query>"),
                self._assistant("查清楚了"),
                self._user("Please continue with the conversation based on the summarized context.",
                           logicalParentId="parent-2"),
            ])
            os.utime(f, (now, now))
            rec = sm._parse_generic_jsonl("workbuddy", f, now)
            self.assertIsNotNone(rec)
            self.assertEqual(rec["user_prompt"], "帮我查个问题")
            self.assertEqual(rec["lifecycle"], "succeeded")
            turns, _ = sm._read_generic_jsonl_full_turns("workbuddy", sid, home)
            self.assertNotIn("Please continue with the conversation", "\n".join(t["text"] for t in turns))


class TestWorkbuddyAutomationGrouping(unittest.TestCase):
    """分组必须与 WorkBuddy 桌面端同步：只认真实 space，绝不凭空造分组。

    后台自动化（签到提醒等）在桌面端没有 space，cwd 是 automation-<时间戳>，
    归一化后应落回「未归类对话」。VoPort 曾经自作主张建「定时任务」组，
    用户反馈这不是他创建的分组，看起来很奇怪，故回归到这里。
    """

    def test_automation_runs_stay_ungrouped_like_desktop(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            d = home / ".workbuddy" / "projects" / "test-project"
            d.mkdir(parents=True, exist_ok=True)
            sid = "auto-run-1"
            f = d / f"{sid}.jsonl"
            f.write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in (
                    {"type": "message", "role": "user",
                     "content": [{"type": "input_text", "text": "<user_query>签到</user_query>"}]},
                    {"type": "message", "role": "assistant", "stop_reason": "end_turn",
                     "content": [{"type": "output_text", "text": "已签到"}]},
                )) + "\n",
                encoding="utf-8",
            )
            now = time.time()
            cwd = str(home / "WorkBuddy" / "automation-2026-12-14-15-31-46")
            base = {"title": "签到领积分提醒（早9点）", "cwd": cwd, "deleted": False}

            # 无 space 的自动化运行：即便带 is_automation 标记也一律未归类
            auto = sm._parse_generic_jsonl(
                "workbuddy", f, now,
                {sid: {**base, "is_automation": True, "space": ""}},
            )
            self.assertIsNotNone(auto)
            self.assertEqual(auto["project"], sm.UNGROUPED_PROJECT)
            self.assertNotEqual(auto["project"], "定时任务")
            self.assertEqual(auto["title"], "签到领积分提醒（早9点）")

            # 真实 space 仍忠实同步为分组
            grouped = sm._parse_generic_jsonl(
                "workbuddy", f, now,
                {sid: {**base, "space": "连接测试"}},
            )
            self.assertIsNotNone(grouped)
            self.assertEqual(grouped["project"], "连接测试")

    def test_background_automation_sessions_are_filtered_from_list(self):
        """后台自动化会话必须从会话列表过滤，但磁盘数据不删。

        过滤只依赖 DB 的 is_background_automation 结构化标记（is_automation），
        与 project 分组无关：真实 space 会话即使有 cwd 也不会被误过滤。
        """
        meta = {
            "auto-1": {"is_automation": True},
            "real-1": {"is_automation": False},
            "plain-1": {"title": "无标记会话"},
        }
        # 带冒号的完整 session id：workbuddy:<raw>
        self.assertTrue(sm._is_background_automation_session(
            {"id": "workbuddy:auto-1"}, meta))
        # 裸 id 同样识别
        self.assertTrue(sm._is_background_automation_session(
            {"id": "auto-1"}, meta))
        # 真实会话 / 无标记 / 无 meta 均不过滤
        self.assertFalse(sm._is_background_automation_session(
            {"id": "workbuddy:real-1"}, meta))
        self.assertFalse(sm._is_background_automation_session(
            {"id": "workbuddy:plain-1"}, meta))
        self.assertFalse(sm._is_background_automation_session(
            {"id": "workbuddy:auto-1"}, None))
        self.assertFalse(sm._is_background_automation_session({}, meta))


    def test_codex_migrated_mac_sessions_and_dynamic_state_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            codex_home = home / ".codex"
            (codex_home / "sessions").mkdir(parents=True)
            # Simulate a newer/different schema DB name (state_6.sqlite) with threads migrated from another Mac
            db_path = codex_home / "state_6.sqlite"
            conn = sqlite3.connect(str(db_path))
            conn.execute("CREATE TABLE projects (id TEXT, name TEXT)")
            conn.execute("CREATE TABLE project_roots (project_id TEXT, path TEXT)")
            conn.execute(
                """
                CREATE TABLE threads (
                    id TEXT, cwd TEXT, rollout_path TEXT, updated_at REAL, created_at REAL,
                    name TEXT, title TEXT, first_user_message TEXT, preview TEXT,
                    source TEXT, originator TEXT, model TEXT, project_id TEXT,
                    archived INTEGER, agent_role TEXT
                )
                """
            )
            conn.execute("INSERT INTO projects VALUES ('p1', 'Office')")
            conn.execute("INSERT INTO project_roots VALUES ('p1', '/Users/newowner/Work/Office')")
            now_ts = time.time()
            # 1. Migrated thread whose cwd still references the OLD Mac username (/Users/oldowner/Work/Office)
            conn.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '')",
                (
                    "thr-migrated-1",
                    "/Users/oldowner/Work/Office",
                    "/Users/oldowner/.codex/sessions/rollout-1.jsonl",
                    now_ts - 3600,
                    now_ts - 7200,
                    "搬迁来的会话",
                    "搬迁来的会话",
                    "帮我整理表格",
                    "已完成整理",
                    "desktop",
                    "",
                    "gpt-5.4",
                    "",
                ),
            )
            # 2. Migrated thread from another unmapped folder on the old Mac (must NOT be dropped!)
            conn.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '')",
                (
                    "thr-migrated-2",
                    "/Users/oldowner/OtherRepo",
                    "/Users/oldowner/.codex/sessions/rollout-2.jsonl",
                    now_ts - 7200,
                    now_ts - 9000,
                    "旧电脑项目会话",
                    "旧电脑项目会话",
                    "继续排查",
                    "已排查",
                    "vscode",
                    "Codex Desktop",
                    "gpt-5.4",
                    "",
                ),
            )
            conn.commit()
            conn.close()

            snap = sm.collect_local_sessions(
                codex_dir=codex_home / "sessions",
                antigravity_dir=home / "empty_ag",
                claude_dir=home / "empty_cl",
                desktop_only=True,
            )
            by_id = {s["id"]: s for s in snap["sessions"]}
            self.assertIn("codex:thr-migrated-1", by_id)
            self.assertEqual(by_id["codex:thr-migrated-1"]["project"], "Office")

            # Also verify the safety net when NO thread matches any new-Mac project root
            conn = sqlite3.connect(str(db_path))
            conn.execute("DELETE FROM threads WHERE id = 'thr-migrated-1'")
            conn.commit()
            conn.close()
            snap2 = sm.collect_local_sessions(
                codex_dir=codex_home / "sessions",
                antigravity_dir=home / "empty_ag",
                claude_dir=home / "empty_cl",
                desktop_only=True,
            )
            by_id2 = {s["id"]: s for s in snap2["sessions"]}
            self.assertIn("codex:thr-migrated-2", by_id2)
            self.assertEqual(by_id2["codex:thr-migrated-2"]["project"], "OtherRepo")

    def test_derive_ghost_prompt_extracts_contextual_followups(self) -> None:
        # Plan A vs B comparison
        self.assertEqual(
            sm._derive_ghost_prompt("succeeded", "你更倾向方案 A 还是方案 B？"),
            "按方案 A 继续执行",
        )
        # Specific Chinese closing question
        self.assertEqual(
            sm._derive_ghost_prompt("succeeded", "已完成修复。要不要顺便构建并推送到 测试手机？"),
            "好的，构建并推送到 测试手机",
        )
        # Specific English closing question
        self.assertEqual(
            sm._derive_ghost_prompt("succeeded", "All changes applied. Would you like me to run the test suite?"),
            "Yes, please run the test suite",
        )
        # Explicit next step line
        self.assertEqual(
            sm._derive_ghost_prompt("succeeded", "建议下一步：重新打包 DMG 并在测试机验证"),
            "好的，重新打包 DMG 并在测试机验证",
        )
        # Completed fix/tests passing
        self.assertEqual(
            sm._derive_ghost_prompt("succeeded", "已经修复了该问题，所有单元测试通过。"),
            "好的，帮我检查一下边界情况并收尾",
        )
        # Real-device verification prompt without question mark
        self.assertEqual(
            sm._derive_ghost_prompt("succeeded", "现在请直接在演示工具里扫码一次，确认真实账号能否成功添加。"),
            "我刚实测确认完了，帮我继续下一步",
        )
        # Preview delivery
        self.assertEqual(
            sm._derive_ghost_prompt("succeeded", "32 篇完整连载预览地址：http://192.0.2.170:8766/ 两个地址均可访问。"),
            "我看过了，效果没问题，继续下一步",
        )
        # Running should not fabricate a fake ghost prompt
        self.assertEqual(sm._derive_ghost_prompt("running", "正在执行中..."), "")
        # Waiting approval & interrupted keep direct actionable prompts
        self.assertEqual(sm._derive_ghost_prompt("waiting_approval", ""), "批准并继续执行")
        self.assertEqual(sm._derive_ghost_prompt("interrupted", ""), "继续刚才中断的任务")

    def test_codex_large_running_rollout_uses_tail_ts_not_days_old_created_at(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rollout-big.jsonl"
            now = time.time()
            old_iso = "2026-12-15T10:00:00Z"
            recent_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 35))
            head_line = json.dumps({
                "timestamp": old_iso,
                "type": "session_meta",
                "payload": {"id": "01a2-big-timer", "cwd": "/tmp/demo-proj", "source": "vscode"},
            })
            user_line = json.dumps({
                "timestamp": old_iso,
                "type": "event_msg",
                "payload": {"type": "user_message", "message": "旧任务"},
            })
            # Pad with >200KB so tail_objs does not see the old session_meta/user_message
            pad_line = json.dumps({
                "timestamp": recent_iso,
                "type": "response_item",
                "payload": {"type": "function_call_output", "output": "x" * 220000},
            })
            tail_running = json.dumps({
                "timestamp": recent_iso,
                "type": "event_msg",
                "payload": {"type": "exec_command_begin", "command": "npm test"},
            })
            p.write_text("\n".join([head_line, user_line, pad_line, tail_running]) + "\n", encoding="utf-8")
            rec = sm._parse_codex_file(p, now_epoch=now)
            self.assertIsNotNone(rec)
            self.assertEqual(rec["lifecycle"], "running")
            # Must NOT report 120+ hours from old_iso; should be ~35s
            self.assertLess(rec["elapsed_sec"], 300)

    def test_codex_large_trailing_base64_line_stays_running(self):
        """Regression: a >96KB base64 screenshot/image line at the tail must not flip running Codex to idle."""
        now = time.time()
        recent_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 10))
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rollout-2026-12-21T21-00-00-01a27957-ec49-7662-af10-82a19b2c8657.jsonl"
            head_line = json.dumps({
                "timestamp": recent_iso,
                "type": "session_meta",
                "payload": {"id": "01a27957-ec49-7662-af10-82a19b2c8657", "cwd": "/Users/demo/demo-proj"},
            })
            started = json.dumps({
                "timestamp": recent_iso,
                "type": "event_msg",
                "payload": {"type": "task_started"},
            })
            tool_call = json.dumps({
                "timestamp": recent_iso,
                "type": "event_msg",
                "payload": {"type": "exec_command_begin", "command": "browser_screenshot"},
            })
            # 350 KB base64 image line right at the end of the file (exceeds 96 KB TAIL_READ_BYTES)
            huge_tail = json.dumps({
                "timestamp": recent_iso,
                "type": "response_item",
                "payload": {"type": "custom_tool_call_output", "output": "data:image/png;base64," + ("A" * 350000)},
            })
            p.write_text("\n".join([head_line, started, tool_call, huge_tail]) + "\n", encoding="utf-8")
            rec = sm._parse_codex_file(p, now_epoch=now)
            self.assertIsNotNone(rec)
            self.assertEqual(rec["lifecycle"], "running")

    def test_codex_question_reply_xml_cleaned_in_session_user_prompt(self):
        """Regression: session card '你最近发送' must clean <send_user_message_question_reply> XML."""
        now = time.time()
        recent_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 5))
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rollout-2026-12-21T23-40-00-01a27957-ec49-7662-af10-82a19b2c8657.jsonl"
            head_line = json.dumps({
                "timestamp": recent_iso,
                "type": "session_meta",
                "payload": {"id": "01a27957-ec49-7662-af10-82a19b2c8657", "cwd": "/Users/demo/demo-proj"},
            })
            xml_reply = (
                '<send_user_message_question_reply>'
                '[{"questionItemId":"msg_1","question":"是否批准这份开发计划？","answer":"批准计划，开始全部开发"}]'
                '</send_user_message_question_reply>'
            )
            user_ev = json.dumps({
                "timestamp": recent_iso,
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": xml_reply}],
                },
            })
            p.write_text("\n".join([head_line, user_ev]) + "\n", encoding="utf-8")
            rec = sm._parse_codex_file(p, now_epoch=now)
            self.assertIsNotNone(rec)
            self.assertEqual(rec["user_prompt"], "已选择：批准计划，开始全部开发")
            self.assertNotIn("send_user_message_question_reply", rec["user_prompt"])

    def test_antigravity_trailing_user_input_with_db_idle_and_error_step_marks_failed(self) -> None:
        import sqlite3

        with tempfile.TemporaryDirectory() as tmp:
            ag_base = Path(tmp) / "antigravity"
            cid = "ba3e50b1-bd10-4e03-b987-030a95e81b0f"
            tr_dir = ag_base / "brain" / cid / ".system_generated" / "logs"
            tr_dir.mkdir(parents=True)
            tr_path = tr_dir / "transcript.jsonl"
            now = time.time()
            ev_reply = json.dumps({
                "step_index": 201,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": "2026-12-22T05:44:43Z",
                "content": "上一轮的旧回复内容",
            })
            ev_user = json.dumps({
                "step_index": 202,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "status": "DONE",
                "created_at": "2026-12-22T06:12:57Z",
                "content": "<USER_REQUEST>\n如果要建一个 organization 怎么操作？\n</USER_REQUEST>",
            })
            tr_path.write_text("\n".join([ev_reply, ev_user]) + "\n", encoding="utf-8")

            conv_dir = ag_base / "conversations"
            conv_dir.mkdir(parents=True)
            conv_db = conv_dir / f"{cid}.db"
            con = sqlite3.connect(conv_db)
            con.execute(
                "CREATE TABLE steps (idx INTEGER PRIMARY KEY, step_type INTEGER, status INTEGER, step_payload BLOB, error_details BLOB)"
            )
            err_blob = b'\x08\x11JOFAILED_PRECONDITION (code 400): User location is not supported for the API use.('
            con.execute(
                "INSERT INTO steps (idx, step_type, status, step_payload, error_details) VALUES (?, ?, ?, ?, ?)",
                (203, 17, 3, err_blob, None),
            )
            con.commit()
            con.close()

            db_meta = {
                cid: {
                    "title": "项目开源协议回忆",
                    "project": "VoPort&AI-Passport",
                    "project_id": "p1",
                    "cwd": "/Users/demo/My-AI/AI-Codex/AI-Passport",
                    "is_desktop": True,
                    "is_child": False,
                    "is_archived": False,
                    "status": "CASCADE_RUN_STATUS_IDLE",
                    "not_fully_idle": False,
                    "step_count": 204,
                }
            }
            rec = sm._parse_antigravity_transcript(cid, tr_path, now_epoch=now, db_meta=db_meta)
            self.assertIsNotNone(rec)
            self.assertEqual(rec["lifecycle"], "failed")
            self.assertEqual(rec["activity"], "idle")
            self.assertIn("User location is not supported", rec["latest_step"])
            self.assertEqual(rec["reply_preview"], "")

            # While genuinely running (CASCADE_RUN_STATUS_RUNNING), keep running!
            db_meta[cid]["status"] = "CASCADE_RUN_STATUS_RUNNING"
            db_meta[cid]["not_fully_idle"] = True
            rec_run = sm._parse_antigravity_transcript(cid, tr_path, now_epoch=now, db_meta=db_meta)
            self.assertIsNotNone(rec_run)
            self.assertEqual(rec_run["lifecycle"], "running")

            # Mid-turn PLANNER_RESPONSE while background task is still running in DB
            # must STAY running so hosted queues never dispatch prematurely!
            ev_progress = json.dumps({
                "step_index": 203,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": "2026-12-22T06:13:00Z",
                "content": "正在后台执行打包任务，请稍候…",
            })
            tr_path.write_text("\n".join([ev_reply, ev_user, ev_progress]) + "\n", encoding="utf-8")
            rec_bg = sm._parse_antigravity_transcript(cid, tr_path, now_epoch=now + 600, db_meta=db_meta)
            self.assertIsNotNone(rec_bg)
            self.assertEqual(rec_bg["lifecycle"], "running")

    def test_reply_reader_extracts_structured_images_across_agents(self) -> None:
        import reply_reader as rr

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            codex_dir = home / ".codex" / "sessions" / "2026" / "12" / "22"
            codex_dir.mkdir(parents=True)
            sid = "01a27957-ec49-7662-af10-82a19b2c9999"
            rollout = codex_dir / f"rollout-2026-12-22-{sid}.jsonl"
            u_ev = json.dumps({
                "timestamp": "2026-12-22T14:00:00Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "帮我看看这张图"},
                        {"type": "input_image", "image_url": "file:///Users/ava/demo/shot.png"},
                    ],
                },
            })
            a_ev = json.dumps({
                "timestamp": "2026-12-22T14:00:08Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {"type": "output_text", "text": '请看 <a href="https://example.com">示例页面</a> 和 ![预览](https://example.com/a.png)'},
                    ],
                },
            })
            gen_ev = json.dumps({
                "timestamp": "2026-12-22T14:00:06Z",
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {
                        "type": "Extension",
                        "kind": "image_gen.generation",
                        "status": "completed",
                        "savedPath": "/Users/ava/.codex/generated_images/t1/img1.png",
                        "revisedPrompt": "Cute white duck illustration",
                    },
                },
            })
            rollout.write_text("\n".join([u_ev, gen_ev, a_ev]) + "\n", encoding="utf-8")
            res = rr.get_session_full_reply(f"codex:{sid}", max_turns=3, home=home)
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["turns"]), 2)
            self.assertEqual(res["turns"][0]["images"][0]["src"], "/Users/ava/demo/shot.png")
            self.assertEqual(res["turns"][1]["images"][0]["src"], "/Users/ava/.codex/generated_images/t1/img1.png")
            self.assertIn("https://example.com", res["turns"][1]["text"])

    def test_codex_scheduled_automation_run_splits_turns_and_strips_heartbeat(self):
        import reply_reader as rr
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            sid = "01a28e2e-70f4-7ee0-baf0-58dd046ed5ef"
            sdir = home / ".codex" / "sessions" / "2026" / "12" / "24"
            sdir.mkdir(parents=True, exist_ok=True)
            rollout = sdir / f"rollout-2026-12-24T03-56-00-{sid}.jsonl"
            lines = [
                json.dumps({
                    "timestamp": "2026-12-24T03:56:34Z",
                    "type": "response_item",
                    "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "30分钟后定时检查发布结果"}]},
                }),
                json.dumps({
                    "timestamp": "2026-12-24T03:57:18Z",
                    "type": "response_item",
                    "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "已安排好 12:32 自动检查。"}]},
                }),
                json.dumps({
                    "timestamp": "2026-12-24T04:32:09Z",
                    "type": "response_item",
                    "payload": {
                        "type": "function_call_output",
                        "name": "automation_run",
                        "output": "<heartbeat>\n  <automation_id>abc</automation_id>\n  <instructions>\n核实 12:26:58 知乎自动发布结果。\n  </instructions>\n</heartbeat>",
                    },
                }),
                json.dumps({
                    "timestamp": "2026-12-24T04:33:07Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "本次定时发布检查完成。\n\n<heartbeat>\n  <decision>NOTIFY</decision>\n  <message>检查完成</message>\n</heartbeat>"}],
                    },
                }),
            ]
            rollout.write_text("\n".join(lines) + "\n", encoding="utf-8")
            res = rr.get_session_full_reply(f"codex:{sid}", max_turns=3, home=home)
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["turns"]), 4)
            self.assertEqual(res["turns"][0]["role"], "user")
            self.assertEqual(res["turns"][1]["role"], "assistant")
            self.assertEqual(res["turns"][1]["text"], "已安排好 12:32 自动检查。")
            self.assertEqual(res["turns"][2]["role"], "user")
            self.assertIn("⏰ 定时任务", res["turns"][2]["text"])
            self.assertIn("核实 12:26:58 知乎自动发布结果", res["turns"][2]["text"])
            self.assertEqual(res["turns"][3]["role"], "assistant")
            self.assertEqual(res["turns"][3]["text"], "本次定时发布检查完成。")
            self.assertNotIn("<heartbeat>", res["turns"][3]["text"])

    def test_codex_scheduled_automation_heartbeat_only_notify_reply_is_preserved(self):
        import reply_reader as rr
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            sid = "01a2a7de-8cad-7863-af0f-957ca8afcd0c"
            sdir = home / ".codex" / "sessions" / "2026" / "12" / "27"
            sdir.mkdir(parents=True)
            rollout = sdir / f"rollout-2026-12-27T19-57-00-{sid}.jsonl"
            lines = [
                json.dumps({"timestamp": "2026-12-27T11:57:00Z", "type": "session_meta", "payload": {"id": sid, "cwd": "/tmp/demo"}}),
                json.dumps({
                    "timestamp": "2026-12-27T11:57:01Z",
                    "type": "response_item",
                    "payload": {
                        "type": "function_call_output",
                        "name": "automation_run",
                        "call_id": "automation_run:f572feaa",
                        "output": "<heartbeat>\n  <automation_id>f572feaa</automation_id>\n  <instructions>\n只读监测发发鸭自动发布知乎任务。\n  </instructions>\n</heartbeat>",
                    },
                }),
                json.dumps({
                    "timestamp": "2026-12-27T12:06:43Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "phase": "final_answer",
                        "content": [{"type": "output_text", "text": "<heartbeat>\n  <automation_id>f572feaa</automation_id>\n  <decision>NOTIFY</decision>\n  <message>知乎第 06 篇自动发布失败。文章未提交、未发布。</message>\n</heartbeat>"}],
                    },
                }),
            ]
            rollout.write_text("\n".join(lines) + "\n", encoding="utf-8")
            res = rr.get_session_full_reply(f"codex:{sid}", max_turns=3, home=home)
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["turns"]), 2)
            self.assertEqual(res["turns"][0]["role"], "user")
            self.assertIn("⏰ 定时任务", res["turns"][0]["text"])
            self.assertEqual(res["turns"][1]["role"], "assistant")
            self.assertEqual(res["turns"][1]["text"], "知乎第 06 篇自动发布失败。文章未提交、未发布。")
            self.assertNotIn("<heartbeat>", res["turns"][1]["text"])

    def test_claude_desktop_local_agent_mode_sessions_and_full_reply(self):
        import reply_reader as rr
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            # Simulate Claude-3p local-agent-mode-sessions structure
            base = home / "Library" / "Application Support" / "Claude-3p" / "local-agent-mode-sessions" / "org1" / "acc1"
            sid = "97a32e5e-da22-40f5-b354-ba9bca7608d7"
            short_dir = base / sid[:8]
            short_dir.mkdir(parents=True)
            (base / f"local_{sid}.json").write_text(json.dumps({
                "sessionId": f"local_{sid}",
                "cliSessionId": "724206cf-c56a-4f90-b8c6-8272bc8311af",
                "title": "voport 项目内容",
                "userSelectedFolders": ["/Users/tester/My-AI/AI-Passport"],
                "spaceId": "space-voport-1",
                "createdAt": 1798100677513,
                "lastActivityAt": 1798101725057,
            }), encoding="utf-8")
            (base / "spaces.json").write_text(json.dumps({
                "spaces": [
                    {
                        "id": "space-voport-1",
                        "name": "Voport",
                        "folders": [{"path": "/Users/tester/My-AI/AI-Passport"}],
                    }
                ]
            }), encoding="utf-8")
            audit_lines = [
                json.dumps({
                    "type": "user",
                    "session_id": sid,
                    "timestamp": "2026-12-24T08:24:37Z",
                    "message": {
                        "role": "user",
                        "content": "<uploaded_files>\n<file><file_path>excerpt_from_previous_claude_message.txt</file_path><file_content>\n引用的关键段落\n</file_content></file>\n</uploaded_files>\n\n帮我看一下这个项目",
                    },
                }),
                json.dumps({
                    "type": "user",
                    "isReplay": True,
                    "session_id": "724206cf-c56a-4f90-b8c6-8272bc8311af",
                    "timestamp": "2026-12-24T08:24:41Z",
                    "message": {"role": "user", "content": "帮我看一下这个项目"},
                }),
                json.dumps({
                    "type": "command_lifecycle",
                    "session_id": "724206cf-c56a-4f90-b8c6-8272bc8311af",
                    "state": "started",
                    "timestamp": "2026-12-24T08:24:40Z",
                }),
                json.dumps({
                    "type": "assistant",
                    "session_id": "724206cf-c56a-4f90-b8c6-8272bc8311af",
                    "timestamp": "2026-12-24T08:25:01Z",
                    "message": {
                        "role": "assistant",
                        "model": "claude-sonnet-5",
                        "content": [{"type": "text", "text": "已完成代码和 PRD 审阅。"}],
                    },
                }),
                json.dumps({
                    "type": "result",
                    "stop_reason": "end_turn",
                    "session_id": "724206cf-c56a-4f90-b8c6-8272bc8311af",
                }),
                json.dumps({
                    "type": "command_lifecycle",
                    "session_id": "724206cf-c56a-4f90-b8c6-8272bc8311af",
                    "state": "completed",
                    "timestamp": "2026-12-24T08:25:02Z",
                }),
            ]
            (short_dir / "audit.jsonl").write_text("\n".join(audit_lines) + "\n", encoding="utf-8")

            res = sm.collect_local_sessions(
                agent_dirs={"claude-desktop": [home / "Library" / "Application Support" / "Claude-3p" / "local-agent-mode-sessions"]},
                now_epoch=time.time(),
            )
            cd_items = [s for s in res["sessions"] if s["agent"] == "claude-desktop"]
            self.assertEqual(len(cd_items), 1)
            item = cd_items[0]
            self.assertEqual(item["id"], f"claude-desktop:{sid}")
            self.assertEqual(item["title"], "voport 项目内容")
            self.assertEqual(item["project"], "Voport")
            self.assertEqual(item["lifecycle"], "succeeded")
            self.assertIn("已完成代码和 PRD 审阅", item["reply_preview"])

            full = rr.get_session_full_reply(f"claude-desktop:{sid}", max_turns=3, home=home)
            self.assertTrue(full["ok"])
            self.assertEqual(len(full["turns"]), 2)
            self.assertIn("> 引用：引用的关键段落", full["turns"][0]["text"])
            self.assertIn("帮我看一下这个项目", full["turns"][0]["text"])
            self.assertNotIn("<uploaded_files", full["turns"][0]["text"])
            self.assertEqual(full["turns"][1]["text"], "已完成代码和 PRD 审阅。")

    def test_claude_desktop_error_and_ask_user_question_status(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            sid = "97a32e5e-da22-40f5-b354-ba9bca7608d7"
            acct_dir = home / "Library" / "Application Support" / "Claude-3p" / "local-agent-mode-sessions" / "org1" / "acct1"
            sess_dir = acct_dir / "97a32e5e"
            sess_dir.mkdir(parents=True)
            (acct_dir / f"local_{sid}.json").write_text(
                json.dumps({"sessionId": f"local_{sid}", "title": "Error Test", "isArchived": False}),
                encoding="utf-8",
            )
            audit = sess_dir / "audit.jsonl"
            audit.write_text(
                "\n".join([
                    json.dumps({"type": "user", "message": {"role": "user", "content": "run test"}}),
                    json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "API 429 rate limited"}),
                    json.dumps({"type": "command_lifecycle", "state": "completed"}),
                ]) + "\n",
                encoding="utf-8",
            )
            rec = sm._parse_generic_jsonl(
                "claude-desktop",
                audit,
                time.time(),
                db_meta=sm._load_claude_desktop_meta([home / "Library" / "Application Support" / "Claude-3p" / "local-agent-mode-sessions"]),
            )
            self.assertIsNotNone(rec)
            self.assertEqual(rec["lifecycle"], "failed")
            self.assertIn("429", rec["latest_step"])

            # AskUserQuestion tool_use transitions session to waiting_answer
            audit.write_text(
                "\n".join([
                    json.dumps({"type": "user", "message": {"role": "user", "content": "choose"}}),
                    json.dumps({
                        "type": "assistant",
                        "message": {
                            "role": "assistant",
                            "stop_reason": "tool_use",
                            "content": [{"type": "tool_use", "id": "t1", "name": "AskUserQuestion", "input": {"questions": [{"question": "Q?", "options": [{"label": "A"}, {"label": "B"}]}]}}],
                        },
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            rec2 = sm._parse_generic_jsonl(
                "claude-desktop",
                audit,
                time.time(),
                db_meta=sm._load_claude_desktop_meta([home / "Library" / "Application Support" / "Claude-3p" / "local-agent-mode-sessions"]),
            )
            self.assertIsNotNone(rec2)
            self.assertEqual(rec2["lifecycle"], "waiting_answer")

    def test_deepseek_harness_projcache_sessions_and_full_reply(self):
        import reply_reader as rr
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            storages = home / ".dsh" / "storages"
            pc_dir = storages / "session_projcache" / "sessions"
            pc_dir.mkdir(parents=True)
            sid = "session-408b398f-b93b-480b-b447-b11173bbe3e5"
            (storages / "workspace.json").write_text(json.dumps({
                "global": {"archivedSessionIds": ["session-archived-1"]},
                "tables": {
                    "workspaces": {
                        "ws1": {
                            "path": "/Users/tester/Documents/deepseek-harness/default-workspace",
                            "title": "default-workspace",
                            "sessionIds": [sid],
                        }
                    }
                },
            }), encoding="utf-8")
            (pc_dir / f"{sid}.json").write_text(json.dumps({
                "version": 7,
                "record": {
                    "identity": {"cwd": "/Users/tester/Documents/deepseek-harness/default-workspace", "createdAt": 1798100018704},
                    "rows": {
                        "title": {"ver": 1, "val": "如何获取 DeepSeek API 密钥"},
                        "workingDirectory": {"ver": 3, "val": "/Users/tester/Documents/deepseek-harness/default-workspace"},
                        "modelSelection": {"ver": 3, "val": {"lastUsed": {"model": "deepseek-flash"}}},
                        "turnBoundary": {"ver": 2, "val": {"openTurnStartSeq": None}},
                        "sessionStats": {"ver": 1, "val": {"openStep": None, "pendingCalls": {}}},
                        "sessionListMetadata": {"ver": 1, "val": {"blank": False, "lastPromptAt": 1798100048215}},
                        "turnOutline": {
                            "ver": 2,
                            "val": {
                                "turns": [
                                    {"turn": 1, "prompt": "我如何获得 deepseek 的 apikey", "response": "打开 DeepSeek 开放平台并创建 API Key。"}
                                ]
                            },
                        },
                    },
                },
            }), encoding="utf-8")

            res = sm.collect_local_sessions(agent_dirs={"dsh": [pc_dir]}, now_epoch=time.time())
            dsh_items = [s for s in res["sessions"] if s["agent"] == "dsh"]
            self.assertEqual(len(dsh_items), 1)
            item = dsh_items[0]
            self.assertEqual(item["id"], f"dsh:{sid}")
            self.assertEqual(item["title"], "如何获取 DeepSeek API 密钥")
            self.assertEqual(item["project"], "default-workspace")
            self.assertEqual(item["lifecycle"], "succeeded")
            self.assertEqual(item["model"], "deepseek-flash")

            full = rr.get_session_full_reply(f"dsh:{sid}", max_turns=3, home=home)
            self.assertTrue(full["ok"])
            self.assertEqual(len(full["turns"]), 2)
            self.assertEqual(full["turns"][0]["text"], "我如何获得 deepseek 的 apikey")
            self.assertEqual(full["turns"][1]["text"], "打开 DeepSeek 开放平台并创建 API Key。")

    def test_opencode_sqlite_full_reply_reader(self):
        import sqlite3
        import reply_reader as rr
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            oc_dir = home / ".local" / "share" / "opencode"
            oc_dir.mkdir(parents=True)
            db = oc_dir / "opencode.db"
            con = sqlite3.connect(str(db))
            con.execute("CREATE TABLE session (id TEXT, title TEXT, directory TEXT, time_created REAL, time_updated REAL)")
            con.execute("CREATE TABLE message (id TEXT, session_id TEXT, data TEXT, time_created REAL)")
            con.execute("CREATE TABLE part (id TEXT, message_id TEXT, session_id TEXT, data TEXT, time_created REAL)")
            now = time.time()
            con.execute("INSERT INTO session VALUES (?, ?, ?, ?, ?)", ("oc-s1", "Refactor API", "/tmp/proj", now - 60, now - 5))
            con.execute("INSERT INTO message VALUES (?, ?, ?, ?)", ("m1", "oc-s1", json.dumps({"role": "user"}), now - 60))
            con.execute("INSERT INTO part VALUES (?, ?, ?, ?, ?)", ("p1", "m1", "oc-s1", json.dumps({"type": "text", "text": "帮我重构路由"}), now - 60))
            con.execute("INSERT INTO message VALUES (?, ?, ?, ?)", ("m2", "oc-s1", json.dumps({"role": "assistant"}), now - 10))
            con.execute("INSERT INTO part VALUES (?, ?, ?, ?, ?)", ("p2", "m2", "oc-s1", json.dumps({"type": "text", "text": "已完成路由拆分并通过单测。"}), now - 10))
            con.commit()
            con.close()

            full = rr.get_session_full_reply("opencode:oc-s1", max_turns=3, home=home)
            self.assertTrue(full["ok"])
            self.assertEqual(len(full["turns"]), 2)
            self.assertEqual(full["turns"][0]["role"], "user")
            self.assertEqual(full["turns"][0]["text"], "帮我重构路由")
            self.assertEqual(full["turns"][1]["role"], "assistant")
            self.assertEqual(full["turns"][1]["text"], "已完成路由拆分并通过单测。")

    def test_opencode_v2_sessions_and_full_reply_reader(self):
        import sqlite3
        import reply_reader as rr
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            oc_dir = home / ".local" / "share" / "opencode"
            oc_dir.mkdir(parents=True)
            db = oc_dir / "opencode.db"
            con = sqlite3.connect(str(db))
            con.execute(
                "CREATE TABLE session_v2 ("
                "id TEXT, parent_id TEXT, title TEXT, directory TEXT, model TEXT, "
                "tokens_input INTEGER, tokens_output INTEGER, tokens_reasoning INTEGER, "
                "time_created INTEGER, time_updated INTEGER, time_busy INTEGER, time_idle INTEGER, "
                "idle_outcome TEXT, time_archived INTEGER)"
            )
            con.execute(
                "CREATE TABLE session_message ("
                "id TEXT, session_id TEXT, type TEXT, seq INTEGER, "
                "time_created INTEGER, time_updated INTEGER, data TEXT)"
            )
            con.execute(
                "CREATE TABLE session_part ("
                "message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT, "
                "time_created INTEGER, time_updated INTEGER, data TEXT)"
            )
            now_ms = int(time.time() * 1000)
            model_json = json.dumps({"id": "deepseek-v4.1-flash-free", "providerID": "opencode"})
            # Succeeded top-level session
            con.execute(
                "INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("ses-ok", None, "Greeting", "/tmp/proj", model_json, 100, 20, 10, now_ms - 5000, now_ms - 1000, now_ms - 4000, now_ms - 1000, "succeeded", None),
            )
            # Currently busy session
            con.execute(
                "INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("ses-busy", None, "Refactoring", "/tmp/proj", model_json, 50, 5, 0, now_ms - 5000, now_ms - 500, now_ms - 500, now_ms - 4000, None, None),
            )
            # Archived session (should be excluded)
            con.execute(
                "INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("ses-arch", None, "Old", "/tmp/proj", model_json, 0, 0, 0, now_ms - 9000, now_ms - 8000, None, None, "succeeded", now_ms - 7000),
            )
            # Child sub-agent session (should be excluded)
            con.execute(
                "INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("ses-child", "ses-ok", "Sub", "/tmp/proj", model_json, 0, 0, 0, now_ms - 3000, now_ms - 2000, None, None, "succeeded", None),
            )
            con.execute(
                "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                ("m1", "ses-ok", "user", 1, now_ms - 4000, now_ms - 4000, json.dumps({"text": "nihao"})),
            )
            con.execute(
                "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                ("m2", "ses-ok", "assistant", 2, now_ms - 3500, now_ms - 1000, json.dumps({"time": {"completed": now_ms - 1000}})),
            )
            con.execute(
                "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                ("m3", "ses-ok", "idle", 3, now_ms - 1000, now_ms - 1000, json.dumps({"outcome": "succeeded"})),
            )
            # Reasoning part should be excluded from reply text
            con.execute(
                "INSERT INTO session_part VALUES (?,?,?,?,?,?,?)",
                ("m2", "ses-ok", 0, "reasoning", now_ms - 3400, now_ms - 3000, json.dumps({"type": "reasoning", "text": "internal thought"})),
            )
            con.execute(
                "INSERT INTO session_part VALUES (?,?,?,?,?,?,?)",
                ("m2", "ses-ok", 1, "text", now_ms - 2900, now_ms - 1000, json.dumps({"type": "text", "text": "你好！有什么可以帮你的吗？"})),
            )
            con.commit()
            con.close()

            recs = sm._collect_opencode([oc_dir], time.time())
            by_id = {r["raw_session_id"]: r for r in recs}
            self.assertEqual(set(by_id.keys()), {"ses-ok", "ses-busy"})
            self.assertEqual(by_id["ses-ok"]["lifecycle"], "succeeded")
            self.assertEqual(by_id["ses-ok"]["model"], "opencode/deepseek-v4.1-flash-free")
            self.assertEqual(by_id["ses-ok"]["token_usage"]["total"], 130)
            self.assertEqual(by_id["ses-ok"]["reply_preview"], "你好！有什么可以帮你的吗？")
            self.assertEqual(by_id["ses-busy"]["lifecycle"], "running")

            full = rr.get_session_full_reply("opencode:ses-ok", max_turns=3, home=home)
            self.assertTrue(full["ok"])
            self.assertEqual(len(full["turns"]), 2)
            self.assertEqual(full["turns"][0]["text"], "nihao")
            self.assertEqual(full["turns"][1]["text"], "你好！有什么可以帮你的吗？")
            self.assertNotIn("internal thought", full["turns"][1]["text"])

    def test_opencode_empty_projects_in_collect_local_sessions(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as td:
            oc_dir = Path(td) / "opencode"
            oc_dir.mkdir()
            db = oc_dir / "opencode.db"
            con = sqlite3.connect(str(db))
            con.execute(
                "CREATE TABLE project (id TEXT, worktree TEXT, name TEXT, time_active INTEGER, time_archived INTEGER)"
            )
            con.execute("INSERT INTO project VALUES ('p1', '/tmp/my-empty-proj', NULL, 200, NULL)")
            con.execute("INSERT INTO project VALUES ('p2', '/tmp/archived-proj', 'Arch', 300, 100)")
            con.execute("INSERT INTO project VALUES ('p3', ?, 'Home', 400, NULL)", (str(Path.home()),))
            con.commit()
            con.close()

            projs = sm.collect_opencode_projects([oc_dir])
            self.assertEqual(len(projs), 1)
            self.assertEqual(projs[0]["name"], "my-empty-proj")
            self.assertEqual(projs[0]["cwd"], "/tmp/my-empty-proj")

            res = sm.collect_local_sessions(agent_dirs={"opencode": oc_dir}, limit=10)
            self.assertIn("opencode", res["agent_projects"])
            self.assertEqual(res["agent_projects"]["opencode"][0]["name"], "my-empty-proj")

    def test_opencode_v2_model_fallback_interrupted_and_file_attachments(self):
        import sqlite3
        import reply_reader as rr
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            oc_dir = home / ".local" / "share" / "opencode"
            oc_dir.mkdir(parents=True)
            img = home / "demo.png"
            img.write_bytes(b"\x89PNG\r\n\x1a\n")
            db = oc_dir / "opencode.db"
            con = sqlite3.connect(str(db))
            con.execute(
                "CREATE TABLE session_v2 ("
                "id TEXT, parent_id TEXT, title TEXT, directory TEXT, model TEXT, "
                "tokens_input INTEGER, tokens_output INTEGER, tokens_reasoning INTEGER, "
                "time_created INTEGER, time_updated INTEGER, time_busy INTEGER, time_idle INTEGER, "
                "idle_outcome TEXT, time_archived INTEGER)"
            )
            con.execute(
                "CREATE TABLE session_message ("
                "id TEXT, session_id TEXT, type TEXT, seq INTEGER, time_created INTEGER, time_updated INTEGER, data TEXT)"
            )
            con.execute(
                "CREATE TABLE session_part ("
                "message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT, time_created INTEGER, time_updated INTEGER, data TEXT)"
            )
            now_ms = int(time.time() * 1000)
            con.execute(
                "INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("ses-int", None, "Stopped", "/tmp/proj", None, 10, 2, 0, now_ms - 5000, now_ms - 1000, now_ms - 4000, now_ms - 1000, "interrupted", None),
            )
            con.execute(
                "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                ("m0", "ses-int", "model-switched", 1, now_ms - 4500, now_ms - 4500, json.dumps({"model": {"providerID": "opencode", "id": "big-pickle"}})),
            )
            con.execute(
                "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                ("m1", "ses-int", "user", 2, now_ms - 4000, now_ms - 4000, json.dumps({
                    "text": "look at this",
                    "files": [{"source": {"type": "uri", "uri": img.as_uri()}, "name": "demo.png"}],
                })),
            )
            con.execute(
                "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                ("m2", "ses-int", "assistant", 3, now_ms - 3500, now_ms - 1000, json.dumps({
                    "model": {"providerID": "opencode", "id": "big-pickle"},
                    "finish": "error",
                    "error": {"type": "aborted", "message": "Step interrupted"},
                })),
            )
            con.execute(
                "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                ("m3", "ses-int", "idle", 4, now_ms - 1000, now_ms - 1000, json.dumps({"outcome": "interrupted"})),
            )
            con.commit()
            con.close()

            recs = sm._collect_opencode([oc_dir], time.time())
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["model"], "opencode/big-pickle")
            self.assertEqual(recs[0]["latest_step"], "Step interrupted")

            full = rr.get_session_full_reply("opencode:ses-int", max_turns=3, home=home)
            self.assertTrue(full["ok"])
            self.assertEqual(len(full["turns"]), 2)
            self.assertEqual(full["turns"][0]["text"], "look at this")
            self.assertTrue(any(im["src"].endswith("demo.png") for im in (full["turns"][0].get("images") or [])))
            self.assertEqual(full["turns"][1]["text"], "Step interrupted")

            # Verify synthetic /goal wrapper is surfaced as a clean user turn (not raw AI boilerplate).
            con = sqlite3.connect(str(db))
            con.execute(
                "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                ("m4", "ses-int", "synthetic", 5, now_ms - 500, now_ms - 500, json.dumps({
                    "metadata": {"source": "goal"},
                    "text": "A goal is now active.\n<untrusted_objective>\nShip tests\n</untrusted_objective>\nStart now.",
                })),
            )
            con.execute(
                "INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                ("m5", "ses-int", "synthetic", 6, now_ms - 400, now_ms - 400, json.dumps({"text": "Internal reminder"})),
            )
            con.commit()
            con.close()
            full2 = rr.get_session_full_reply("opencode:ses-int", max_turns=5, home=home)
            self.assertEqual(len(full2["turns"]), 3)
            self.assertEqual(full2["turns"][2]["role"], "user")
            self.assertEqual(full2["turns"][2]["text"], "/goal Ship tests")

    def test_hydrate_user_attachment_images_strips_image_paths_keeps_non_images(self):
        import reply_reader as rr

        turns = [
            {
                "role": "user",
                "text": (
                    "帮我看看这两张截图\n\n"
                    "参考附件路径：\n"
                    "- /Users/ava/.voport/uploads/shot1.png\n"
                    "- /Users/ava/.voport/uploads/spec.pdf\n"
                    "- /Users/ava/.voport/uploads/shot2.jpg"
                ),
            },
            {
                "role": "user",
                "text": "只有图片\n\n参考附件路径：\n- /Users/ava/.voport/uploads/only.webp",
            },
        ]
        rr._hydrate_user_attachment_images(turns)
        self.assertEqual(
            [im["src"] for im in turns[0]["images"]],
            ["/Users/ava/.voport/uploads/shot1.png", "/Users/ava/.voport/uploads/shot2.jpg"],
        )
        self.assertIn("spec.pdf", turns[0]["text"])
        self.assertNotIn("shot1.png", turns[0]["text"])
        self.assertEqual(turns[1]["text"], "只有图片")
        self.assertEqual([im["src"] for im in turns[1]["images"]], ["/Users/ava/.voport/uploads/only.webp"])

    def test_hydrate_user_attachment_images_single_line_windows_path(self):
        import reply_reader as rr

        turns = [
            {
                "role": "user",
                "text": (
                    "请查看图片 "
                    r"参考附件路径： - C:\Users\demo\.voport\uploads\20261230_101500_abcd1234_sample_shot.png"
                ),
            },
        ]
        rr._hydrate_user_attachment_images(turns)
        self.assertEqual(turns[0]["text"], "请查看图片")
        self.assertEqual(
            turns[0]["images"],
            [
                {
                    "src": r"C:\Users\demo\.voport\uploads\20261230_101500_abcd1234_sample_shot.png",
                    "alt": "20261230_101500_abcd1234_sample_shot.png",
                }
            ],
        )

    def test_extract_user_query_preserve_formatting_keeps_windows_underscores_and_newlines(self):
        import session_monitor as sm
        import reply_reader as rr

        raw = (
            "<user_query>参考附件路径：\n"
            r"- C:\Users\demo\.voport\uploads\20261230_102000_ef567890_sample_retest.png"
            "</user_query>"
        )
        preserved = sm._extract_user_query(raw, preserve_formatting=True)
        self.assertIn("\n", preserved)
        self.assertIn("20261230_102000_ef567890_sample_retest.png", preserved)
        turns = [{"role": "user", "text": preserved}]
        rr._hydrate_user_attachment_images(turns)
        self.assertEqual(turns[0]["text"], "")
        self.assertEqual(
            turns[0]["images"],
            [
                {
                    "src": r"C:\Users\demo\.voport\uploads\20261230_102000_ef567890_sample_retest.png",
                    "alt": "20261230_102000_ef567890_sample_retest.png",
                }
            ],
        )

    def test_claude_desktop_interrupted_turn_no_fake_user_or_api_error_none(self):
        import json
        import tempfile
        import time
        from pathlib import Path
        import reply_reader as rr
        import session_monitor as sm

        with tempfile.TemporaryDirectory() as td:
            p_dir = Path(td) / "Library" / "Application Support" / "Claude-3p" / "local-agent-mode-sessions" / "org" / "acc" / "s-int-1"
            p_dir.mkdir(parents=True, exist_ok=True)
            p = p_dir / "audit.jsonl"
            now_iso = "2026-12-30T14:13:25Z"
            lines = [
                {"type": "user", "timestamp": now_iso, "session_id": "s-int-1", "message": {"role": "user", "content": "Write a long novel"}},
                {"type": "user", "timestamp": now_iso, "session_id": "s-int-1", "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}},
                {"type": "result", "subtype": "error_during_execution", "terminal_reason": "aborted_streaming", "is_error": True, "api_error_status": None, "timestamp": now_iso, "session_id": "s-int-1"},
            ]
            p.write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")

            rec = sm._parse_generic_jsonl("claude-desktop", p, time.time())
            self.assertIsNotNone(rec)
            self.assertEqual(rec["lifecycle"], "interrupted")
            self.assertEqual(rec["activity"], "idle")
            self.assertEqual(rec["user_prompt"], "Write a long novel")
            self.assertEqual(rec["latest_step"], "任务已中断")

            turns, _ = rr._read_generic_jsonl_full_turns("claude-desktop", "s-int-1", Path(td), want_messages=10)
            self.assertEqual(len(turns), 1)
            self.assertEqual(turns[0]["role"], "user")
            self.assertEqual(turns[0]["text"], "Write a long novel")

            # Also verify inner CLI jsonl without a trailing result record stops immediately on interrupt marker
            inner = Path(td) / "inner.jsonl"
            inner_lines = [
                {"type": "user", "timestamp": now_iso, "session_id": "s-int-2", "message": {"role": "user", "content": "Keep going"}},
                {"type": "user", "timestamp": now_iso, "session_id": "s-int-2", "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}},
                {"type": "last-prompt", "timestamp": now_iso},
            ]
            inner.write_text("\n".join(json.dumps(x) for x in inner_lines), encoding="utf-8")
            rec2 = sm._parse_generic_jsonl("claude-desktop", inner, time.time())
            self.assertEqual(rec2["lifecycle"], "interrupted")
            self.assertEqual(rec2["activity"], "idle")
            self.assertEqual(rec2["user_prompt"], "Keep going")


if __name__ == "__main__":
    unittest.main()
