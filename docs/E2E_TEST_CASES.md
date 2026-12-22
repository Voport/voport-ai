# VoPort AI 全版本实机端到端测试用例集（E2E Test Cases）

> **适用范围**：Android / iOS App 真机 × macOS / Windows 桌面伴侣桥接服务  
> **核心测试主机**：macOS / Windows 桌面端（重点覆盖 **Codex**、**Antigravity**、**WorkBuddy**）  
> **配套工程规范**：[AGENTS.md](../AGENTS.md)（陌生用户第一、Per-Agent Adapter 隔离、4 皮肤 × 浅色/深色一致性）

---

## 0. 测试前置检查

| 编号 | 检查项 | 预期结果 |
|---|---|---|
| PRE-01 | 主机桥接 `/api/health` 返回 `ok: true` | 返回 `version`、`lan_ips`、`agents`（含 `capabilities` 与 `installed` 状态） |
| PRE-02 | 测试手机已安装目标版本 APK | 设置页底部版本号与 Build 号与 `AndroidManifest.xml` 一致 |
| PRE-03 | 目标 Agent 桌面端已在主机运行 | Codex / Antigravity / WorkBuddy 可通过 `voport-injector --inspect-composer` 正常探测 |
| PRE-04 | 自动化单测前置通过 | `node --check app.js` 与后端全套 `unittest` 0 失败 |

---

## 1. 启动、连接与首页额度（Tab 1：额度）

| 用例 ID | 场景 | 操作步骤 | 预期结果 | 2026-12-20 实测（v1.3.67） |
|---|---|---|---|---|
| TC-HOME-01 | 冷启动品牌开场动画 | 彻底杀掉 App 进程后重新冷启动 | 播放晴空蔚蓝统一品牌开场动画（声波柱+飞机放大淡出），后台并行建连与拉取额度，不出现 10 秒白屏 | PASS |
| TC-HOME-02 | 首页实时额度展示 | 进入「额度」Tab，查看 Codex / Antigravity / WorkBuddy 卡片 | 正确展示周余量、5 小时余量、重置时间、Credits；不展示冗长模型清单；无余额显示 `0` 而非 `--` | PASS |
| TC-HOME-03 | 手动刷新与息屏恢复重连 | 手机息屏 30 秒后亮屏解锁，观察顶部连接胶囊；点右上角刷新按钮 | 亮屏后应自动静默重连，不长时间卡在「离线」且不丢失 `agentsCatalog` 安装态 | **PASS（v1.3.68 修复重连同步）** |
| TC-HOME-04 | 底部导航栏激活态 | 依次点击「额度 / 动态 / 输入 / 设置」 | 当前 Tab 高亮胶囊清晰切换，无阴影/样式遮挡 | PASS |

---

## 2. Agent 隔离与左侧切换栏（Tab 3：输入）

| 用例 ID | 场景 | 操作步骤 | 预期结果 | 2026-12-20 实测（v1.3.67） |
|---|---|---|---|---|
| TC-AGENT-01 | Agent 入口管理识别 | 点击左侧栏 `＋` 进入「Agent 入口管理」 | 本机已安装的 Codex / Antigravity / WorkBuddy / CodeBuddy / Hermes 均显示「已安装」 | **PASS（v1.3.68 复测通过）** |
| TC-AGENT-02 | 切换 Agent 自动清空锁定会话 | 在 Codex 选中某会话（输入框弹出）→ 点击左侧 Antigravity 图标 | 原 Codex 锁定状态自动解除，输入框收起，不会把输入框内容/锁定会话串台带到 Antigravity | PASS |
| TC-AGENT-03 | 项目分组视口自适应展开 | 分别进入 Codex / Antigravity / WorkBuddy 会话列表 | 列表按视口高度自动展开合适数量项目组，底部不留大面积空白；WorkBuddy 不出现假定时任务分组 | PASS |
| TC-AGENT-04 | 仅桌面 / 全部切换 | 切换「仅桌面」按钮 | 仅桌面模式过滤掉纯 CLI/内部会话，保留桌面端真实会话 | PASS |

---

## 3. 会话选中、幽灵提示词与输入框交互

| 用例 ID | 场景 | 操作步骤 | 预期结果 | 2026-12-20 实测（v1.3.67） |
|---|---|---|---|---|
| TC-COMP-01 | 未选会话隐藏输入框 | 刚进入某个 Agent（未点选会话也未点新建） | 底部输入框保持收起，会话列表占满可用空间 | PASS |
| TC-COMP-02 | 选中会话自动滚顶 | 点击任一会话卡片 | 输入框平滑弹出，被选中的会话卡片自动滚动至列表顶部可视区，不被输入框或软键盘遮挡 | PASS |
| TC-COMP-03 | 幽灵提示词显示与一键填入 | 选中已完成会话（Codex / Antigravity / WorkBuddy），观察幽灵提示词与右上角按钮 | 显示贴合最后一条回复上下文的幽灵提示词，右上角显示 `->|` Tab 填入键；点击后填入输入框并切换为垃圾桶清空键 | PASS |
| TC-COMP-04 | 清空输入恢复幽灵提示词 | 在有文字时点击垃圾桶清空键 | 清空输入内容；若有幽灵提示词切回 `->|` 键；若无幽灵提示词且输入为空（如运行中会话），按钮直接隐藏不显示废纸篓 | PASS |
| TC-COMP-05 | 历史发送记录 | 点击输入框右上角历史时钟按钮 | 弹出最近发送历史列表，支持一键回填 | PASS |
| TC-COMP-06 | 运行中会话计时器 | 观察正在运行的 Codex / Antigravity 会话卡片计时 | 显示当前这一轮任务的真实耗时（如 `03:50`），不显示多天前建会话时的累计小时数 | **PASS（v1.3.68 修复尾窗回退）** |

---

## 4. Per-Agent 模式、技能、MCP、模型与附件托盘

| 用例 ID | 场景 | 操作步骤 | 预期结果 | 2026-12-20 实测（v1.3.67） |
|---|---|---|---|---|
| TC-TRAY-01 | Codex 专属能力矩阵 | 在 Codex 打开 `+` 托盘，依次切换「模式 / Skill / MCP」 | 模式仅显示 `/goal`、`/plan`、`/compact`；Skill 使用 `$` 前缀；MCP 正常列出 Codex MCP 服务 | PASS |
| TC-TRAY-02 | Antigravity 专属能力矩阵 | 在 Antigravity 打开 `+` 托盘，依次切换「模式 / Skill / MCP」 | 模式显示 9 项原生斜杠模式（`/goal`、`/plan`、`/boost`、`/grill-me`、`/teamwork`、`/browser` 等）；Skill 使用 `/` 前缀 | PASS |
| TC-TRAY-03 | WorkBuddy 专属能力矩阵 | 在 WorkBuddy 打开 `+` 托盘，查看「模式」 | 模式仅显示 `/compact`，不误展示其他 Agent 专属模式 | PASS |
| TC-TRAY-04 | 模型选择器与当前高亮打勾 | 分别在 Codex / Antigravity / WorkBuddy 点击模型胶囊，重复打开两次 | 每次均列出真实模型、高亮并勾选当前模型；不包含升级广告/营销横幅等杂项 | **PASS（v1.3.68 过滤升级广告）** |
| TC-TRAY-05 | 相册权限引导与附件上传/删除 | 打开 `+` 托盘「相册」Tab，查看提示文案；上传图片后点击芯片右上角 `×` 删除 | 文案不含竞品名/内部代号；上传成功并生成缩略图芯片；删除后相册勾选状态同步取消 | **PASS（v1.3.68 清理竞品文案）** |

---

## 5. 新建会话（`＋ 新会话`）

| 用例 ID | 场景 | 操作步骤 | 预期结果 | 2026-12-20 实测（v1.3.67） |
|---|---|---|---|---|
| TC-NEW-01 | 新建会话项目弹窗 | 点击 Codex / Antigravity / WorkBuddy 的 `＋ 新会话` | 弹出「未归类对话」与全部真实项目目录列表 | PASS |
| TC-NEW-02 | 新建会话输入框形态 | 在弹窗中选择某项目（如 `Office` / `AI-Passport`） | 输入框弹出并显示 `✦ 新建 · <项目名>` 标识；**隐藏**幽灵提示词键与历史输入键，左上角不挤压变形 | PASS |
| TC-NEW-03 | 定向项目新建实发 | 在新建状态下发送首条消息 | 消息精准落在目标项目的新聊天中，不串台到桌面当前打开的旧会话 | 待用户许可后做实发回归 |

---

## 6. 动态流、完整回复与沉浸全屏（Tab 2：动态）

| 用例 ID | 场景 | 操作步骤 | 预期结果 | 2026-12-20 实测（v1.3.67） |
|---|---|---|---|---|
| TC-ACT-01 | 动态列表与状态计数 | 进入「动态」Tab | 顶部运行中/待响应/近期完成计数准确；卡片无易误触的停止行；底部为带图标的 4 字短按钮（`完整回复` / `前往输入`） | PASS |
| TC-ACT-02 | 完整回复阅读器与耗时 | 在运行中（「当前进度」块）或已完成会话卡片上点击 `展开全文` / `完整回复` | 运行中与已完成会话卡片均稳定展示 `展开全文` 入口；按轮次展示用户输入与 AI 回复，标注单轮 `用时 Xs`；Codex 换行无多余 `\`、选项回复无原始 XML 代码；无上一轮旧回复错挂到新问题下 | `v1.3.91` · `test_frontend_logic.mjs` |
| TC-ACT-03 | 沉浸全屏模式（横屏/竖屏） | 点击「沉浸全屏」按钮 | 顶部展示主机、时间与各 Agent 额度；右上角电池电量紧邻 `×` 关闭键且与翻转键保持防误触间距；点 `×` 正常退出 | PASS |

---

## 7. 皮肤与深浅色一致性回归（发布前必检）

| 用例 ID | 场景 | 检查矩阵 | 预期结果 |
|---|---|---|---|
| TC-SKIN-01 | 4 套皮肤 × 浅色/深色 | 环形仪表胶囊 / 像素终端矩阵 / 暖纸杂志衬线 / 竞速遥测 × 浅色/深色 | 左上角 Logo 半透明黑白协调（像素矩阵浅色无突兀黑底）；输入框、幽灵提示词、底部 Tab 高亮、沉浸模式均无错位或文字不可读 |
| TC-SET-01 | 桌面图标未读红点开关 | 设置 → 声音与通知 | 仅保留「桌面图标未读红点」外红点开关（无冗余内部红点开关），切换即时生效 |

---

## 8. 2026-12-21 新增回归用例（国际化、队列、弹框、路由与未读蓝点）

| 用例 ID | 场景 | 操作步骤 | 预期结果 | 对应版本 / 自动化覆盖 |
|---|---|---|---|---|
| TC-I18N-01 | 6 语言全页即时切换 | 设置 → 外观与图标 → 依次切换 `English` / `Español` / `日本語` / `跟随系统` | 4 个主频道、设置全部 4 个子标签（含副标题/皮肤/音效/Agent 列表/设备链路）、输入页会话列表、沉浸看板星期（`Mon`/`Lun` 等）与二级弹窗即时切换，无残留中文且顶部已连主机名不被覆盖为 `Connecting` | `v1.3.84` · `test_frontend_logic.mjs` + `host/test_i18n.py` |
| TC-QUEUE-01 | 服务端托管排队、真取消与自动续发 | 在运行中的会话连续排队 `#1`、`#2`；在电脑端 `/pair`「待发任务队列」确认可见 2 条；点 `#1` 的 `×` 取消；等上一轮结束（即使手机熄屏）观察桌面端 | `#1` 不会提前发到桌面且取消后彻底不发；上一轮结束后电脑服务端自动按序续发 `#2`，待发队列归零 | `Plan A` · `test_mobile_server.py` |
| TC-QUEUE-02 | 跨 Agent「直接发」隔离与防重复 | 分别在 Antigravity 和 WorkBuddy 运行中排队后点击「直接发」 | 优先点桌面原生 Steer 按钮；回退时 WorkBuddy/CodeBuddy 仅点停止不重复粘贴，Antigravity 自动打断并重发（不出现 `User cancelled agent execution.` 后丢消息） | `c92c043` · `test_mobile_server.py` + `test_adapters.py` |
| TC-QUEUE-03 | 动态页聚合队列宽限期隔离 | Antigravity / Codex 与 WorkBuddy 任务各自结束后 30 秒检查动态页 | Antigravity/Codex 超过 15 秒宽限期自动清理，WorkBuddy 保持 120 秒宽限期，不串台 | `df2d47b` · `test_mobile_server.py` |
| TC-PROMPT-01 | Antigravity `ask_question` 弹框直读与回传 | 触发单选/多选题弹窗，在手机输入页锁定该会话（带 `antigravity:` 前缀） | `/api/prompt` 正常返回题目与选项（无 `NameError`），手机弹出选择卡，勾选提交后桌面端成功回传 | `c92c043` · `test_mobile_server.py` + `test_adapters.py` |
| TC-ROUTE-01 | Codex 侧边栏切换防误发 + Deep Link 直达 | 在 Codex 桌面端折叠某项目或停留在顶部会话，手机选中底下/被折叠项目中的另一会话发送消息 | 优先走 `codex://threads/<UUID>` Deep Link 直达并核验窗口 URL/标题已切换；无 Deep Link 的 Agent 自动展开折叠项目分组后再切换；无法确认切换成功时中止发送绝不误发到顶部旧会话 | `9dbb93b` / `0c3f6db` · `test_adapters.py` |
| TC-MON-01 | Codex 大体积日志（含超长 Base64 截图行）状态监控 | Codex 执行生图/浏览器截图写入 >96 KB 单行 JSONL 后刷新状态 | 自适应扩大尾部读取窗口（96 KB → 512 KB → 2 MB → 6 MB），仍准确显示 `思考中 / 运行中`，不误判为 `空闲 · 刚刚 · 已完成` | `03746a5` · `test_session_monitor.py` |
| TC-UNREAD-01 | 三级柔和蓝点未读引导与点即已读 | 后台跑完一个非当前聚焦会话后，观察左栏 Agent 图标、项目分组头、会话卡片（含超长截断标题）与动态页 | 左栏 Agent 图标 → 项目头圆点 → 会话标题左侧独立蓝点三级同步亮起（长标题 `...` 不裁切蓝点，4 套皮肤×深浅色协调）；点中该会话即刻消掉蓝点，无需点开「展开全文」 | `v1.3.89` · `test_frontend_logic.mjs` |
| TC-LOG-01 | 服务端断网噪音静默与 5 MB 日志硬上限 | 模拟手机切网/锁屏断开连接，以及日志文件增长超 5 MB | `ConnectionResetError` / `BrokenPipeError` 不刷屏 Traceback（真实异常照常打印）；日志文件超 5 MB 自动滚动裁剪保留最新 2.5 MB，不占满用户磁盘 | `c3e81f5` · `test_mobile_server.py` |
| TC-CLEAN-01 | Codex / Antigravity 模式与 Skill 注入内容全量清洗 | 在 Codex / Antigravity 使用目标模式（`/goal`）、计划模式（`$plan:plan`）或其他 Skill 发消息后，查看列表预览与完整回复的「你发送」气泡 | 自动剔除 Codex 内部拼入的 `<codex_internal_context source="goal">`、`<skill>`、`<INSTRUCTIONS>`、`<environment_context>`、`<external_codex_apps_open_page>`、`<response-annotations>` 及 Antigravity 的 `<ADDITIONAL_METADATA>`/`<mode_instructions>`/`<workflow_instructions>` 冗长系统块，并将 `[$skill](.../SKILL.md)` 简化为 `$skill` | `host/adapters/codex.py` + `antigravity.py` · `test_adapters.py` |
| TC-PROMPT-02 | Codex `:::question_for_user` 待响应状态与本地弹框直读 | Codex 发出带 `:::question_for_user{recommend=1}` 的选择题后，在手机查看 Codex 会话状态与输入页 | 会话状态显示为琥珀色「待响应（`waiting_answer`）」而非「已完成」，进入会话立即弹出原生选项卡片（含推荐星标 `★`），完整回复中不残留 `:::` | `host/adapters/codex.py` + `host/session_monitor.py` · `test_adapters.py` |
| TC-REVOKE-01 | 服务端反向踢下线指定手机与重新扫码恢复 | 用两台手机连接同一电脑，在电脑 `/pair`「已关联手机」中对其中一台点「踢下线」，重启服务端后再用被踢手机重扫二维码 | 被踢手机立刻收到 `403 device_revoked` 并清除本地令牌、提示重新扫码，另一台手机不受影响；重启服务端黑名单仍生效；重扫新二维码后 `/api/pair-ack` 自动恢复连接 | `v1.3.50` / `v1.3.90` · `test_mobile_server.py` |
| TC-AG-ERR-01 | Antigravity API 报错实时识别 | Antigravity 会话发送消息后触发 API 报错（`transcript.jsonl` 停在 `USER_INPUT`，`conversation_summaries.db` 为 `CASCADE_RUN_STATUS_IDLE`，`conversations/<id>.db` 末尾为 `step_type=17`） | 桥接立即将状态标为 `failed`（手机端红标「执行出错」+ 展示报错原因 + 保留「展开全文」），不再长时间假显示「思考中」或超时误翻为「已完成」 | `v1.3.92` · `test_session_monitor.py` |

