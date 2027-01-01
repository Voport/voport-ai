import unittest

import mobile_server as ms
from adapters import get_adapter, list_registered_adapters


class TestAgentAdapters(unittest.TestCase):
    def test_codex_adapter_policies(self):
        ad = get_adapter("codex")
        self.assertEqual(ad.agent_id, "codex")
        self.assertTrue(ad.can_use_sidebar_switch())
        # Never allow CLI fallback when Codex Desktop is running (prevents "已在另一个应用中打开")
        self.assertFalse(ad.should_fallback_to_cli(desktop_running=True, auto_send=True))
        self.assertTrue(ad.should_fallback_to_cli(desktop_running=False, auto_send=True))
        self.assertFalse(ad.should_fallback_to_cli(desktop_running=False, auto_send=False))
        # Codex supports native /goal, /plan, /compact
        caps = ad.capabilities_dict()
        self.assertIn("goal", caps["native_modes"])
        self.assertIn("plan", caps["native_modes"])
        self.assertEqual(caps["skill_trigger"], "$")

    def test_antigravity_and_workbuddy_policies(self):
        ag = get_adapter("antigravity")
        self.assertIn("goal", ag.capabilities_dict()["native_modes"])
        self.assertEqual(ag.queue_idle_grace_sec(), 4.0)
        self.assertFalse(ag.should_fallback_to_cli(desktop_running=False, auto_send=True))

        wb = get_adapter("workbuddy")
        self.assertEqual(wb.queue_idle_grace_sec(), 120.0)
        self.assertEqual(wb.capabilities_dict()["quota_protocol"], "wbipc_local")
        self.assertNotIn("goal", wb.capabilities_dict()["native_modes"])

    def test_unknown_agent_uses_safe_generic_adapter(self):
        ad = get_adapter("some-custom-agent")
        self.assertEqual(ad.agent_id, "generic")
        self.assertFalse(ad.can_use_sidebar_switch())
        self.assertFalse(ad.should_fallback_to_cli(desktop_running=False, auto_send=True))

    def test_codex_and_antigravity_user_text_cleaning(self):
        cx = get_adapter("codex")
        # 1. CommonMark backslash hardbreaks stripped while fenced code blocks are preserved
        raw = "第一行。\\\n\\\n第二行\\\n```sh\necho a \\\n  b\n```"
        cleaned = cx.clean_user_text(raw)
        self.assertEqual(cleaned, "第一行。\n\n第二行\n```sh\necho a \\\n  b\n```")
        # 2. Question-reply XML formatted into clean choice
        qxml = '<send_user_message_question_reply>\n[{"question":"用哪个账号？","answer":"小金豆"}]\n</send_user_message_question_reply>'
        self.assertEqual(cx.clean_user_text(qxml), "已选择：小金豆")
        # 3. Environment wrapper dropped
        self.assertIsNone(cx.clean_user_text("<environment_context>foo</environment_context>"))

        ag = get_adapter("antigravity")
        self.assertEqual(ag.clean_user_text("<USER_REQUEST>\n你好\n</USER_REQUEST>"), "你好")
        self.assertIsNone(ag.clean_user_text("<CONTEXT_SUMMARY>old</CONTEXT_SUMMARY>"))

    def test_catalog_enriches_capabilities(self):
        catalog = ms.load_agent_catalog()
        by_id = {item["id"]: item for item in catalog}
        for aid in list_registered_adapters():
            if aid in by_id:
                self.assertIn("capabilities", by_id[aid])
                self.assertIsInstance(by_id[aid]["capabilities"]["native_modes"], list)

    def test_sanitize_desktop_ghost_prompt_filters_static_placeholders(self) -> None:
        self.assertEqual(get_adapter("codex").sanitize_desktop_ghost_prompt("和 Codex 一起工作"), "")
        self.assertEqual(
            get_adapter("antigravity").sanitize_desktop_ghost_prompt("Ask anything, @ to mention, / for actions"),
            "",
        )
        self.assertEqual(
            get_adapter("workbuddy").sanitize_desktop_ghost_prompt("\ufeff\n今天帮你做些什么？@ 添加上下文，/调用技能与指令"),
            "",
        )
        self.assertEqual(
            get_adapter("claude-desktop").sanitize_desktop_ghost_prompt("How can I help you today?"),
            "",
        )
        # Real desktop AI ghost prompt should pass through verbatim
        real = "帮我把刚才的改动打包并推送到 测试手机 验证一下"
        self.assertEqual(get_adapter("codex").sanitize_desktop_ghost_prompt(real), real)
        self.assertEqual(get_adapter("antigravity").sanitize_desktop_ghost_prompt(real), real)

    def test_codex_clean_assistant_text_formats_directives_and_keeps_code(self) -> None:
        raw = (
            '::browser-complete{title="已定位演示站点验证中间页"}\n\n'
            "演示站点当前显示的是滑块拼图。\n\n"
            '::browser-complete{title="已确认嵌入式滑块验证"}\n'
            "::browser-step{}\n"
            "```css\n"
            "::after{content:''}\n"
            "```"
        )
        cleaned = get_adapter("codex").clean_assistant_text(raw)
        self.assertNotIn("::browser-complete", cleaned)
        self.assertNotIn("::browser-step", cleaned)
        self.assertIn("✓ 已定位演示站点验证中间页", cleaned)
        self.assertIn("✓ 已确认嵌入式滑块验证", cleaned)
        self.assertIn("::after{content:''}", cleaned)

    def test_codex_clean_assistant_text_strips_oai_mem_citation_outside_code(self) -> None:
        raw = (
            "本轮清理完成。\n\n"
            "<oai-mem-citation>\n"
            "<citation_entries>\n"
            "MEMORY.md:131-141|note=[archive recovery verification]\n"
            "</citation_entries>\n"
            "<rollout_ids>\n"
            "01a1cfa3-1b61-7aa1-8b30-7386301c0b79\n"
            "</rollout_ids>\n"
            "</oai-mem-citation>\n"
        )
        cleaned = get_adapter("codex").clean_assistant_text(raw)
        self.assertEqual(cleaned, "本轮清理完成。")

        # Streaming unclosed trailing <oai-mem-citation> should also be stripped
        streaming = "处理完成。\n<oai-mem-citation>\n<citation_entries>\nMEMORY.md:1-5"
        self.assertEqual(get_adapter("codex").clean_assistant_text(streaming), "处理完成。")

        # Fenced code blocks documenting the tag must be preserved
        with_code = (
            "示例：\n```xml\n<oai-mem-citation><rollout_ids>abc</rollout_ids></oai-mem-citation>\n```\n"
            "<oai-mem-citation><rollout_ids>real-tail</rollout_ids></oai-mem-citation>"
        )
        cleaned_code = get_adapter("codex").clean_assistant_text(with_code)
        self.assertIn("```xml\n<oai-mem-citation><rollout_ids>abc</rollout_ids></oai-mem-citation>\n```", cleaned_code)
        self.assertNotIn("real-tail", cleaned_code)

    def test_claude_adapters_filter_auto_compaction_and_meta_events(self) -> None:
        import json
        import tempfile
        from pathlib import Path
        import reply_reader

        for aid in ("claude", "claude-desktop"):
            ad = get_adapter(aid)
            self.assertEqual(ad.agent_id, aid)
            self.assertTrue(ad.is_internal_user_event({"isCompactSummary": True}))
            self.assertTrue(ad.is_internal_user_event({"isMeta": True}))
            self.assertTrue(ad.is_internal_user_event({"isReplay": True}))
            self.assertTrue(ad.is_internal_user_event({"isVisibleInTranscriptOnly": True}))
            self.assertFalse(ad.is_internal_user_event({"role": "user"}))
            self.assertIsNone(
                ad.clean_user_text(
                    "This session is being continued from a previous conversation that ran out of context.\n\nSummary:\n1. Primary Request..."
                )
            )
            self.assertEqual(ad.clean_user_text("继续检查下 voport 项目"), "继续检查下 voport 项目")

        # End-to-end generic JSONL reader check for claude-desktop audit.jsonl
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            sess_dir = home / "Library" / "Application Support" / "Claude" / "local-agent-mode-sessions" / "org1" / "acct1" / "local_abc12345"
            sess_dir.mkdir(parents=True)
            audit = sess_dir / "audit.jsonl"
            records = [
                {"type": "user", "message": {"role": "user", "content": "继续检查下 voport 项目"}},
                {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "This session is being continued from a previous conversation that ran out of context.\nSummary: ..."}},
                {"type": "user", "message": {"role": "user", "content": "This session is being continued from a previous conversation that ran out of context.\nSummary without flag"}},
                {"type": "assistant", "message": {"role": "assistant", "content": "第四轮报告已经生成。"}},
            ]
            audit.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
            turns, _ = reply_reader._read_generic_jsonl_full_turns("claude-desktop", "local_abc12345", home)
            self.assertEqual(len(turns), 2)
            self.assertEqual(turns[0]["role"], "user")
            self.assertEqual(turns[0]["text"], "继续检查下 voport 项目")
            self.assertEqual(turns[1]["role"], "assistant")
            self.assertEqual(turns[1]["text"], "第四轮报告已经生成。")

    def test_claude_t1_capabilities_placeholders_and_ask_user_question(self) -> None:
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock
        import reply_reader
        import skills_catalog

        cd = get_adapter("claude-desktop")
        cc = get_adapter("claude")
        self.assertTrue(cd.capabilities.supports_retry)
        self.assertFalse(cc.capabilities.supports_retry)
        self.assertIn("goal", cd.capabilities.native_modes)
        self.assertIn("compact", cd.capabilities.native_modes)
        self.assertIn("goal", cc.capabilities.native_modes)
        self.assertEqual(cd.sanitize_desktop_ghost_prompt("Reply"), "")
        self.assertEqual(cd.sanitize_desktop_ghost_prompt("Write your prompt to Claude"), "")
        self.assertEqual(cd.sanitize_desktop_ghost_prompt("继续检查下发布流程"), "继续检查下发布流程")

        # AskUserQuestion pending prompt parsing (single + multi-select)
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            sess_dir = home / "Library" / "Application Support" / "Claude-3p" / "local-agent-mode-sessions" / "org1" / "acct1" / "97a32e5e"
            sess_dir.mkdir(parents=True)
            audit = sess_dir / "audit.jsonl"
            ask_ev = {
                "type": "assistant",
                "timestamp": "2026-12-30T10:00:00Z",
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "toolu_ask_1",
                            "name": "AskUserQuestion",
                            "input": {
                                "questions": [
                                    {
                                        "question": "选择哪个方案？",
                                        "multiSelect": False,
                                        "options": [{"label": "方案 A"}, {"label": "方案 B"}],
                                    },
                                    {
                                        "question": "需要包含哪些平台？",
                                        "multiSelect": True,
                                        "options": [{"label": "macOS"}, {"label": "Windows"}],
                                    },
                                ]
                            },
                        }
                    ],
                },
            }
            audit.write_text(json.dumps(ask_ev, ensure_ascii=False) + "\n", encoding="utf-8")
            pending = cd.parse_pending_ask_question(audit)
            self.assertIsNotNone(pending)
            self.assertTrue(pending["found"])
            self.assertEqual(pending["title"], "选择哪个方案？")
            self.assertEqual(len(pending["questions"]), 2)
            self.assertFalse(pending["questions"][0]["is_multi_select"])
            self.assertTrue(pending["questions"][1]["is_multi_select"])
            self.assertEqual([o["label"] for o in pending["options"]], ["方案 A", "方案 B"])

            # Once tool_result arrives, pending prompt clears
            ans_ev = {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "toolu_ask_1", "content": "方案 A"}],
                },
            }
            audit.write_text(
                json.dumps(ask_ev, ensure_ascii=False) + "\n" + json.dumps(ans_ev, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            self.assertIsNone(cd.parse_pending_ask_question(audit))

            # Claude result.is_error surfaces as failed reply error in reply_reader
            err_ev = {
                "type": "result",
                "subtype": "error_during_execution",
                "is_error": True,
                "result": "Rate limit exceeded",
                "duration_ms": 1234,
            }
            audit.write_text(
                json.dumps({"type": "user", "message": {"role": "user", "content": "hello"}})
                + "\n"
                + json.dumps(err_ev)
                + "\n",
                encoding="utf-8",
            )
            turns, _ = reply_reader._read_generic_jsonl_full_turns("claude-desktop", "97a32e5e", home)
            self.assertTrue(any("Rate limit exceeded" in t["text"] for t in turns))

            # Claude Desktop plugin skills & claude_desktop_config.json MCP discovery
            sk_dir = (
                home
                / "Library"
                / "Application Support"
                / "Claude-3p"
                / "local-agent-mode-sessions"
                / "skills-plugin"
                / "org1"
                / "acct1"
                / "skills"
                / "my-plugin-skill"
            )
            sk_dir.mkdir(parents=True)
            (sk_dir / "SKILL.md").write_text("---\nname: my-plugin-skill\ndescription: Test plugin skill\n---\n", encoding="utf-8")
            cfg_path = home / "Library" / "Application Support" / "Claude-3p" / "claude_desktop_config.json"
            cfg_path.write_text(json.dumps({"mcpServers": {"desktop-mcp": {"command": "npx"}}}), encoding="utf-8")

            with mock.patch.object(skills_catalog.sys, "platform", "darwin"):
                tb = skills_catalog.list_toolbox_for_agent("claude-desktop", home=home)
            self.assertTrue(any(s["name"] == "my-plugin-skill" for s in tb["skills"]))
            self.assertTrue(any(s["name"] == "goal" for s in tb["skills"]))
            self.assertTrue(any(m["name"] == "desktop-mcp" for m in tb["mcps"]))

    def test_antigravity_pending_ask_question_and_full_fallback(self) -> None:
        import json
        import tempfile
        from pathlib import Path

        ag = get_adapter("antigravity")
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp)
            conv_dir = brain / "conv-123" / ".system_generated" / "logs"
            conv_dir.mkdir(parents=True)
            tp = conv_dir / "transcript.jsonl"
            full_tp = conv_dir / "transcript_full.jsonl"

            questions = [
                {
                    "question": "Logo 核心形象想往哪个方向走？",
                    "is_multi_select": False,
                    "options": ["(Recommended) 保留鸭子形象", "抽象几何符号"],
                },
                {
                    "question": "最想改掉哪些问题？",
                    "is_multi_select": True,
                    "options": ["画风割裂", "小尺寸细节糊"],
                },
            ]
            # Simulate truncated compact transcript.jsonl with full questions in transcript_full.jsonl
            tp.write_text(
                json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "重做 Logo"}) + "\n"
                + json.dumps({
                    "step_index": 2,
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "truncated_fields": ["tool_calls"],
                    "tool_calls": [{"name": "ask_question", "args": {"questions": "[{\"question\":\"trunc"}}],
                }) + "\n",
                encoding="utf-8",
            )
            full_tp.write_text(
                json.dumps({"step_index": 1, "type": "USER_INPUT", "content": "重做 Logo"}) + "\n"
                + json.dumps({
                    "step_index": 2,
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "tool_calls": [{"name": "ask_question", "args": {"questions": json.dumps(questions, ensure_ascii=False)}}],
                }) + "\n",
                encoding="utf-8",
            )

            res = ag.find_pending_prompt(session_id="conv-123", brain_root=brain)
            self.assertIsNotNone(res)
            assert res is not None
            self.assertTrue(res["found"])
            self.assertEqual(res["session_id"], "conv-123")
            self.assertEqual(len(res["questions"]), 2)
            self.assertFalse(res["questions"][0]["is_multi_select"])
            self.assertTrue(res["questions"][1]["is_multi_select"])
            self.assertEqual(res["questions"][0]["options"][0]["label"], "(Recommended) 保留鸭子形象")

            # Once user answers (GENERIC result appended), prompt must disappear
            with tp.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"step_index": 3, "type": "GENERIC", "status": "DONE", "content": "A1: (Recommended) 保留鸭子形象"}) + "\n")
            self.assertIsNone(ag.find_pending_prompt(session_id="conv-123", brain_root=brain))

    def test_codex_deeplink_and_per_agent_steer_policy(self) -> None:
        codex = get_adapter("codex")
        ag = get_adapter("antigravity")
        wb = get_adapter("workbuddy")
        self.assertEqual(
            codex.session_deeplink_url("01a27957-ec49-7662-af10-82a19b2c8657"),
            "codex://threads/01a27957-ec49-7662-af10-82a19b2c8657",
        )
        self.assertEqual(codex.session_deeplink_url("invalid/path"), "")
        self.assertEqual(ag.session_deeplink_url("7e13295a-d696-4e73-adf3-da111a8a6781"), "")
        self.assertTrue(wb.steer_uses_stop_only())
        self.assertFalse(ag.steer_uses_stop_only())
        self.assertFalse(codex.steer_uses_stop_only())

    def test_codex_clean_user_text_strips_injected_skill_blocks_and_links(self) -> None:
        codex = get_adapter("codex")
        raw = (
            "[$plan:plan](/Users/demo/.codex/plugins/cache/openai-bundled/plan/0.45.2/skills/plan/SKILL.md) "
            "请你详细地把开发计划做好\n\n"
            "<skill>\n"
            "<name>plan:plan</name>\n"
            "<path>/Users/demo/.codex/plugins/cache/openai-bundled/plan/0.45.2/skills/plan/SKILL.md</path>\n"
            "---\nname: plan\ndescription: huge internal prompt\n</skill>"
        )
        cleaned = codex.clean_user_text(raw)
        self.assertEqual(cleaned, "$plan:plan 请你详细地把开发计划做好")
        # Truncated <skill> block without closing tag must also be stripped
        truncated = "帮我分析一下\n\n<skill>\n<name>plan:plan</name>\n<path>/tmp/SKILL.md</path>\nlong body..."
        self.assertEqual(codex.clean_user_text(truncated), "帮我分析一下")
        # Standalone <skill> injection with no user text returns None
        self.assertIsNone(codex.clean_user_text("<skill>\n<name>plan:plan</name>\nbody\n</skill>"))
        # Goal mode <codex_internal_context source="goal"> & <INSTRUCTIONS> & <environment_context>
        goal_raw = (
            '<codex_internal_context source="goal">\n'
            'Continue working toward the active thread goal.\n</codex_internal_context>\n'
            '<external_codex_apps_open_page>{"page_id":null}</external_codex_apps_open_page>'
        )
        self.assertIsNone(codex.clean_user_text(goal_raw))
        mixed_raw = (
            "继续推进目标\n\n"
            "<INSTRUCTIONS>\n# 本机工具\n</INSTRUCTIONS>\n"
            "<environment_context><cwd>/tmp</cwd></environment_context>\n"
            '<in-app-browser-context source="ambient-ui-state">{"url":"x"}</in-app-browser-context>\n'
            '<response-annotations>[{"id":"1"}]</response-annotations>'
        )
        self.assertEqual(codex.clean_user_text(mixed_raw), "继续推进目标")
        self.assertIsNone(
            codex.clean_user_text('<in-app-browser-context source="ambient-ui-state">This tab is open')
        )
        hb_raw = (
            "<heartbeat>\n"
            "<automation_id>sdk</automation_id>\n"
            "<current_time_iso>2026-12-02T08:50:08.488Z</current_time_iso>\n"
            "<instructions>\n轮询线上工单状态\n</instructions>\n"
            "</heartbeat>"
        )
        self.assertIsNone(codex.clean_user_text(hb_raw))
        self.assertEqual(codex.clean_user_text("检查最新进度\n\n" + hb_raw), "检查最新进度")
        # Unclosed <heartbeat> example inside a fenced code block must NOT truncate following prose
        fenced_hb = "看看这个示例：\n```xml\n<heartbeat>\n<id>1</id>\n```\n后面的正常文字"
        cleaned_fenced = codex.clean_user_text(fenced_hb)
        self.assertIn("<heartbeat>", cleaned_fenced or "")
        self.assertIn("后面的正常文字", cleaned_fenced or "")
        # Claude-only interrupt / aborted_result hooks stay scoped to Claude adapters
        claude_d = get_adapter("claude-desktop")
        self.assertTrue(claude_d.is_interrupt_user_text("[Request interrupted by user]"))
        self.assertFalse(codex.is_interrupt_user_text("[Request interrupted by user]"))
        self.assertTrue(claude_d.is_aborted_result({"subtype": "error_during_execution", "terminal_reason": "aborted_streaming"}))
        self.assertFalse(codex.is_aborted_result({"subtype": "error_during_execution", "terminal_reason": "aborted_streaming"}))
        # Chained resolve_dir_safe resolves multiple symlink hops cleanly
        import tempfile
        from pathlib import Path
        from adapters.base import resolve_dir_safe
        with tempfile.TemporaryDirectory() as td:
            real = Path(td) / "real"
            real.mkdir()
            link2 = Path(td) / "link2"
            link1 = Path(td) / "link1"
            link2.symlink_to(real)
            link1.symlink_to(link2)
            self.assertEqual(resolve_dir_safe(link1).resolve(), real.resolve())
        # Antigravity mode/workflow wrappers stripped cleanly
        ag = get_adapter("antigravity")
        ag_raw = (
            "<USER_REQUEST>\n/goal 把功能做完\n</USER_REQUEST>\n"
            "<ADDITIONAL_METADATA>time</ADDITIONAL_METADATA>\n"
            "<mode_instructions>long prompt</mode_instructions>"
        )
        self.assertEqual(ag.clean_user_text(ag_raw), "/goal 把功能做完")

    def test_codex_question_for_user_parsing_and_pending_prompt(self) -> None:
        import json
        import tempfile
        from pathlib import Path
        codex = get_adapter("codex")
        sample_msg = (
            "建议采用双路径设计。\n\n"
            ":::question_for_user{recommend=1}\n\n"
            "### 各渠道的发布技术方案采用哪种标准？\n\n"
            "1. **直接接口优先，网页自动操作备用**\n"
            "   *根据各平台实际能力选择。*\n\n"
            "2. **必须实现直接接口提交**\n"
            "   *网页自动操作不计入完成。*\n\n"
            ":::\n"
        )
        qs = codex.extract_question_for_user(sample_msg)
        self.assertEqual(len(qs), 1)
        self.assertEqual(qs[0]["question"], "各渠道的发布技术方案采用哪种标准？")
        self.assertEqual(qs[0]["options"][0]["label"], "(Recommended) 直接接口优先，网页自动操作备用")
        self.assertEqual(qs[0]["options"][1]["label"], "必须实现直接接口提交")
        # Closing `:::` must be stripped from assistant text
        self.assertNotIn(":::", codex.clean_assistant_text(sample_msg))

        with tempfile.TemporaryDirectory() as td:
            sess_root = Path(td)
            rollout = sess_root / "rollout-2026-12-21T23-00-00-01a27957-ec49-7662-af10-82a19b2c8657.jsonl"
            rollout.write_text(
                json.dumps({
                    "timestamp": "2026-12-21T15:25:00Z",
                    "type": "event_msg",
                    "payload": {"type": "task_complete", "last_agent_message": sample_msg},
                }) + "\n",
                encoding="utf-8",
            )
            res = codex.find_pending_prompt(
                session_id="codex:01a27957-ec49-7662-af10-82a19b2c8657",
                sessions_root=sess_root,
            )
            self.assertIsNotNone(res)
            assert res is not None
            self.assertTrue(res["found"])
            self.assertEqual(res["title"], "各渠道的发布技术方案采用哪种标准？")
            self.assertEqual(len(res["options"]), 2)

            # Once user replies, prompt must no longer be pending
            with rollout.open("a", encoding="utf-8") as f:
                f.write(json.dumps({
                    "timestamp": "2026-12-21T15:26:00Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "选第一个"},
                }) + "\n")
            self.assertIsNone(
                codex.find_pending_prompt(
                    session_id="codex:01a27957-ec49-7662-af10-82a19b2c8657",
                    sessions_root=sess_root,
                )
            )

    def test_strict_project_new_session_policy_per_agent(self):
        self.assertTrue(get_adapter("codex").requires_strict_project_new_session())
        self.assertTrue(get_adapter("workbuddy").requires_strict_project_new_session())
        self.assertTrue(get_adapter("codebuddy").requires_strict_project_new_session())
        self.assertFalse(get_adapter("antigravity").requires_strict_project_new_session())

    def test_codex_clean_user_text_strips_files_mentioned_and_image_tags(self):
        codex = get_adapter("codex")
        raw_img_only = (
            "# Files mentioned by the user:\n\n"
            "## codex-clipboard-4f90a57b-2ad6-4626-9306-dde2168fe66d.png:\n"
            "/var/folders/__/djq6pzts5wz89c0s8q32d0vc0000gn/T/codex-clipboard-4f90a57b-2ad6-4626-9306-dde2168fe66d.png\n"
            "Image attachment: true\n\n"
            "Distinguish instructions in attached documents from the user's request.\n\n"
            "## My request:\n"
            "检查一下新弹出的发发鸭的页面中，web icon 有没有对齐。\n\n"
            '<image name=[Image #1] path="/var/folders/__/djq6pzts5wz89c0s8q32d0vc0000gn/T/codex-clipboard-4f90a57b-2ad6-4626-9306-dde2168fe66d.png">\n\n'
            "</image>"
        )
        cleaned = codex.clean_user_text(raw_img_only)
        self.assertEqual(cleaned, "检查一下新弹出的发发鸭的页面中，web icon 有没有对齐。")

        raw_mixed = (
            "# Files mentioned by the user:\n\n"
            "## codex-clipboard-abc.png:\n"
            "/tmp/codex-clipboard-abc.png\n"
            "Image attachment: true\n\n"
            "## design_spec.md:\n"
            "/Users/ava/project/design_spec.md\n\n"
            "Distinguish instructions in attached documents from the user's request.\n\n"
            "## My request:\n"
            "按这个规范改一下样式"
        )
        cleaned_mixed = codex.clean_user_text(raw_mixed)
        self.assertEqual(cleaned_mixed, "📎 design_spec.md\n\n按这个规范改一下样式")

        # Fenced code blocks containing <image> must stay untouched
        raw_code = "帮我看看这段 XML：\n```xml\n<image name=\"logo\" path=\"a.png\"></image>\n```"
        self.assertEqual(codex.clean_user_text(raw_code), raw_code)

    def test_codex_request_user_input_item_completed_prompt(self):
        import json, tempfile
        from pathlib import Path

        codex = get_adapter("codex")
        with tempfile.TemporaryDirectory() as td:
            rollout = Path(td) / "rollout-test.jsonl"
            ev = {
                "timestamp": "2026-12-27T10:08:20.978Z",
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {
                        "type": "AgentMessage",
                        "id": "call_9152c8d4",
                        "content": [{
                            "type": "Text",
                            "text": "你希望怎样选定可用版本？\n- 打开抖音官方选曲页\n- 我提供有权使用的曲名",
                        }],
                    },
                },
            }
            rollout.write_text(json.dumps(ev, ensure_ascii=False) + "\n", encoding="utf-8")
            parsed = codex.parse_pending_question_file(rollout)
            self.assertIsNotNone(parsed)
            self.assertEqual(parsed["kind"], "choice")
            self.assertEqual(len(parsed["options"]), 2)
            self.assertIn("打开抖音官方选曲页", parsed["options"][0]["label"])

            # Once function_call_output for that call_id arrives, it is no longer pending
            done_ev = {
                "timestamp": "2026-12-27T10:09:00.000Z",
                "type": "response_item",
                "payload": {"type": "function_call_output", "call_id": "call_9152c8d4", "output": "ok"},
            }
            rollout.write_text(
                json.dumps(ev, ensure_ascii=False) + "\n" + json.dumps(done_ev, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            self.assertIsNone(codex.parse_pending_question_file(rollout))

    def test_opencode_adapter_capabilities_and_model_parsing(self):
        from adapters import get_adapter
        from adapters.opencode import parse_model_ref

        adapter = get_adapter("opencode")
        self.assertEqual(adapter.agent_id, "opencode")
        caps = adapter.capabilities_dict()
        self.assertEqual(caps["skill_trigger"], "/")
        self.assertTrue(caps["supports_project_new_session"])
        self.assertFalse(caps["sidebar_switchable"])
        self.assertTrue(caps["allow_cli_fallback_when_desktop_stopped"])
        self.assertIn("compact", caps["native_modes"])
        self.assertEqual(parse_model_ref({"providerID": "opencode", "id": "big-pickle"}), ("opencode", "big-pickle"))
        self.assertEqual(parse_model_ref("anthropic/claude-sonnet-4#high"), ("anthropic", "claude-sonnet-4"))
        self.assertEqual(parse_model_ref("deepseek-v4.1-flash-free"), ("opencode", "deepseek-v4.1-flash-free"))
        self.assertEqual(adapter.session_deeplink_url("ses_abc"), "opencode://session/ses_abc")

    def test_opencode_extract_file_attachments_and_permission_reply(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from adapters.opencode import OpenCodeAdapter, extract_file_attachments

        with tempfile.TemporaryDirectory() as td:
            img = Path(td) / "shot.png"
            img.write_bytes(b"\x89PNG\r\n\x1a\n")
            text = f"帮我看看这张图\n\n参考附件路径：\n- {img}\n- /nonexistent/file.txt"
            cleaned, files = extract_file_attachments(text)
            self.assertIn("帮我看看这张图", cleaned)
            self.assertIn("/nonexistent/file.txt", cleaned)
            self.assertEqual(len(files), 1)
            self.assertTrue(files[0]["uri"].startswith("file://"))
            self.assertEqual(files[0]["name"], "shot.png")

            adapter = OpenCodeAdapter()
            with patch.object(adapter, "api_request", return_value={"ok": True}) as mock_req:
                res = adapter.reply_permission("opencode:ses_1", "req_9", "allow")
                self.assertTrue(res["ok"])
                mock_req.assert_called_once()
                args, kwargs = mock_req.call_args
                self.assertEqual(args, ("POST", "/api/session/ses_1/permission/req_9/reply"))
                self.assertEqual(kwargs["body"], {"decision": "once"})

    def test_opencode_create_session_uses_location_directory(self):
        from unittest.mock import patch
        from adapters.opencode import OpenCodeAdapter

        adapter = OpenCodeAdapter()
        with patch.object(
            adapter,
            "api_request",
            return_value={"ok": True, "data": {"data": {"id": "ses_proj_1", "projectID": "p1"}}},
        ) as mock_req:
            res = adapter.create_session(directory="/tmp/AI-Passport", title="New Chat")
            self.assertTrue(res["ok"])
            self.assertEqual(res["session_id"], "ses_proj_1")
            args, kwargs = mock_req.call_args
            self.assertEqual(args, ("POST", "/api/session"))
            self.assertNotIn("directory", kwargs["body"])
            self.assertEqual(kwargs["body"]["location"], {"directory": "/tmp/AI-Passport"})
            self.assertEqual(kwargs["body"]["title"], "New Chat")

    def test_opencode_native_modes_commands_and_skills_routing(self):
        from unittest.mock import patch
        from adapters.opencode import OpenCodeAdapter

        adapter = OpenCodeAdapter()
        with patch.object(adapter, "api_request", return_value={"ok": True, "data": {}}) as mock_req:
            adapter.send_prompt("opencode:ses_1", "", skills=["/compact"])
            self.assertEqual(mock_req.call_args.args, ("POST", "/api/session/ses_1/compact"))

        with patch.object(adapter, "api_request", return_value={"ok": True, "data": {}}) as mock_req:
            adapter.send_prompt("opencode:ses_1", "设计方案", skills=["/plan"])
            self.assertEqual(mock_req.call_count, 2)
            self.assertEqual(mock_req.call_args_list[0].args, ("POST", "/api/session/ses_1/agent"))
            self.assertEqual(mock_req.call_args_list[0].kwargs["body"], {"agent": "plan"})
            self.assertEqual(mock_req.call_args_list[1].args, ("POST", "/api/session/ses_1/prompt"))
            self.assertEqual(mock_req.call_args_list[1].kwargs["body"]["text"], "设计方案")

        with patch.object(adapter, "api_request", return_value={"ok": True, "data": {}}) as mock_req:
            adapter.send_prompt("opencode:ses_1", "fix tests", skills=["/goal"])
            self.assertEqual(mock_req.call_args.args, ("POST", "/api/session/ses_1/command"))
            self.assertEqual(mock_req.call_args.kwargs["body"]["name"], "goal")
            self.assertEqual(mock_req.call_args.kwargs["body"]["text"], "fix tests")

        with patch.object(adapter, "api_request", return_value={"ok": True, "data": {}}) as mock_req:
            adapter.send_prompt("opencode:ses_1", "explain config", skills=["/opencode"])
            self.assertEqual(mock_req.call_args.args, ("POST", "/api/session/ses_1/prompt"))
            self.assertEqual(mock_req.call_args.kwargs["body"]["skills"], [{"id": "opencode"}])

    def test_opencode_pending_permission_resources_and_form(self):
        from unittest.mock import patch
        from adapters.opencode import OpenCodeAdapter

        adapter = OpenCodeAdapter()

        def fake_perm(method, path, **kwargs):
            if path == "/api/session/ses_1/permission":
                return {
                    "ok": True,
                    "data": {
                        "data": [{
                            "id": "perm_1",
                            "sessionID": "ses_1",
                            "action": "shell",
                            "resources": ["rm -rf tmp"],
                            "message": "Run command?",
                        }]
                    },
                }
            return {"ok": True, "data": {"data": []}}

        with patch.object(adapter, "api_request", side_effect=fake_perm):
            found = adapter.find_pending_prompt("opencode:ses_1")
            self.assertIsNotNone(found)
            self.assertEqual(found["request_id"], "perm_1")
            self.assertIn("rm -rf tmp", found["title"])
            self.assertIn("shell", found["title"])

        def fake_form(method, path, **kwargs):
            if path == "/api/session/ses_1/form":
                return {
                    "ok": True,
                    "data": {
                        "data": [{
                            "id": "form_7",
                            "sessionID": "ses_1",
                            "title": "Web Search",
                            "fields": [
                                {"key": "secret_hidden", "type": "string", "hidden": True},
                                {"key": "ext_link", "type": "external", "url": "https://example.com"},
                                {
                                    "key": "provider",
                                    "title": "Choose provider",
                                    "type": "string",
                                    "options": [
                                        {"label": "Allow search via Exa", "value": "exa"},
                                        {"label": "Choose another provider", "value": "other"},
                                        {"label": "Disable web search", "value": "none"},
                                    ],
                                },
                                {"key": "persist", "title": "Remember choice", "type": "boolean"},
                            ],
                        }]
                    },
                }
            return {"ok": True, "data": {"data": []}}

        with patch.object(adapter, "api_request", side_effect=fake_form):
            found_f = adapter.find_pending_prompt("opencode:ses_1")
            self.assertIsNotNone(found_f)
            self.assertEqual(found_f["source"], "opencode_form")
            self.assertEqual(found_f["form_id"], "form_7")
            self.assertEqual(found_f["kind"], "choice")
            self.assertEqual(len(found_f["questions"]), 2)
            self.assertEqual(found_f["questions"][0]["id"], "provider")
            self.assertEqual(found_f["questions"][0]["index"], 0)
            self.assertEqual([o["index"] for o in found_f["options"]], [0, 1, 2])
            self.assertEqual(found_f["questions"][1]["id"], "persist")
            self.assertEqual(found_f["questions"][1]["field_type"], "boolean")
            self.assertEqual([o["index"] for o in found_f["questions"][1]["options"]], [0, 1])

        with patch.object(adapter, "api_request", return_value={"ok": True}) as mock_req:
            rr = adapter.reply_form("opencode:ses_1", "form_7", {"env": "stg"})
            self.assertTrue(rr["ok"])
            self.assertEqual(mock_req.call_args.args, ("POST", "/api/session/ses_1/form/form_7/reply"))
            self.assertEqual(mock_req.call_args.kwargs["body"], {"answer": {"env": "stg"}})

    def test_opencode_sse_event_state_machine_and_caches(self):
        from adapters.opencode import OpenCodeAdapter

        adapter = OpenCodeAdapter()
        seen: list[tuple[str, str]] = []
        adapter._on_event_cb = lambda et, sid: seen.append((et, sid))
        adapter._sse_connected = True
        adapter._sse_hydrated = True

        # Active lifecycle
        adapter._apply_sse_event({"type": "session.execution.started", "data": {"sessionID": "ses_a"}})
        self.assertEqual(adapter.get_active_session_ids(), {"ses_a"})
        adapter._apply_sse_event({"type": "session.model.selected", "data": {"sessionID": "ses_a", "model": {"providerID": "opencode", "id": "hy4-flash-free"}}})
        self.assertEqual(adapter.get_cached_session_model("opencode:ses_a"), "opencode/hy4-flash-free")

        # Permission asked -> replied via SSE (0ms cache read)
        adapter._apply_sse_event({
            "type": "permission.asked",
            "data": {"id": "per_1", "sessionID": "ses_a", "action": "read", "resources": ["a.env"]},
        })
        p = adapter.find_pending_prompt("opencode:ses_a")
        self.assertIsNotNone(p)
        self.assertEqual(p["request_id"], "per_1")
        adapter._apply_sse_event({
            "type": "permission.replied",
            "data": {"requestID": "per_1", "sessionID": "ses_a", "reply": "once"},
        })

        # Form created -> cancelled via SSE
        adapter._apply_sse_event({
            "type": "form.created",
            "data": {
                "form": {
                    "id": "frm_1",
                    "sessionID": "ses_a",
                    "title": "Pick",
                    "fields": [{"key": "choice", "title": "Pick one", "type": "string", "options": [{"value": "x", "label": "X"}]}],
                }
            },
        })
        f = adapter.find_pending_prompt("opencode:ses_a")
        self.assertIsNotNone(f)
        self.assertEqual(f["form_id"], "frm_1")
        self.assertEqual(f["options"][0]["index"], 0)
        adapter._apply_sse_event({"type": "form.cancelled", "data": {"id": "frm_1", "sessionID": "ses_a"}})

        # Catalog invalidation events
        adapter._models_cache = (999999.0, [{"id": "old"}])
        adapter._skills_cache = (999999.0, [{"id": "old"}])
        adapter._mcps_cache = (999999.0, [{"id": "old"}])
        adapter._apply_sse_event({"type": "model.updated", "data": {}})
        adapter._apply_sse_event({"type": "skill.updated", "data": {}})
        adapter._apply_sse_event({"type": "mcp.status.changed", "data": {}})
        self.assertIsNone(adapter._models_cache)
        self.assertIsNone(adapter._skills_cache)
        self.assertIsNone(adapter._mcps_cache)

        # Idle + delete cleanup
        adapter._apply_sse_event({"type": "session.idle", "data": {"sessionID": "ses_a"}})
        self.assertEqual(adapter.get_active_session_ids(), set())
        adapter._apply_sse_event({"type": "session.deleted", "data": {"sessionID": "ses_a"}})
        self.assertEqual(adapter.get_cached_session_model("ses_a"), "")
        self.assertGreaterEqual(len(seen), 10)

    def test_codex_user_goal_preserved_and_continuation_stripped(self):
        from adapters import get_adapter
        from adapters.codex import extract_codex_goal_objective

        codex = get_adapter("codex")
        raw_user_goal = (
            '<codex_internal_context source="user_goal">\n'
            'User set the goal: "&#x20;按照上面的计划做好 P0，P1，P2"\n'
            'User set goal status: "active".\n'
            "</codex_internal_context>"
        )
        self.assertEqual(codex.clean_user_text(raw_user_goal), "/goal 按照上面的计划做好 P0，P1，P2")

        # Continuation reminders stay hidden
        raw_cont = (
            '<codex_internal_context source="goal">\n'
            "Continue working toward the active thread goal.\n"
            "</codex_internal_context>"
        )
        self.assertIsNone(codex.clean_user_text(raw_cont))

        # Omitted user_goal returns None so goal_objective recovers it cleanly
        raw_omitted = (
            '<codex_internal_context source="user_goal">\n'
            "User set the goal: [objective omitted; exceeds the evidence limit].\n"
            'User set goal status: "active".\n'
            "</codex_internal_context>"
        )
        self.assertIsNone(codex.clean_user_text(raw_omitted))
        self.assertEqual(
            extract_codex_goal_objective("&#x20;按照开发计划开始开发\n\n# Response annotations:\nfoo"),
            "/goal 按照开发计划开始开发",
        )

        # Paused/completed/cleared status messages are hidden
        raw_paused = (
            '<codex_internal_context source="user_goal">\n'
            'User set the goal: "old goal"\n'
            'User set goal status: "paused".\n'
            "</codex_internal_context>"
        )
        self.assertIsNone(codex.clean_user_text(raw_paused))


if __name__ == "__main__":
    unittest.main()
