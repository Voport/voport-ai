# VoPort AI — 产品需求文档（PRD v2.0）

<!-- impeccable:product-schema 2 -->

> **文档状态**：当前主干基准（对应 Android `v1.3.86` / Host `v1.3.x` 及后续演进规划）  
> **维护原则**：严格遵循 [AGENTS.md](AGENTS.md) 第 0 节 **PRD 先行原则（PRD-First）** —— 任何产品功能、交互、Agent 能力或架构边界变更，必须先更新本文档，再修改代码。  
> **配套文档**：[DESIGN.md](DESIGN.md)（视觉与设计系统）｜[AGENTS.md](AGENTS.md)（跨平台工程规范）｜[docs/CLOUD_RELAY_PLAN.md](docs/CLOUD_RELAY_PLAN.md)（全球云中继规划）｜[docs/E2E_TEST_CASES.md](docs/E2E_TEST_CASES.md)（端到端测试用例）｜[COMMERCIAL_LICENSE.md](COMMERCIAL_LICENSE.md)（AGPL-3.0 + 商业双许可）

---

## 1. 产品定位、目标用户与商业模式

### 1.1 产品定位
**VoPort AI** 是一套 **本地优先（Local-First）、多设备、多 Agent 协同** 的桌面 AI 编程伴侣系统：
- 让用户在手机上**随时掌控多台电脑上运行的 AI 编程 Agent**（实时查看各 Agent 剩余额度、任务进度、完整回复、远程审批/多题弹窗选择，并通过离线高精度语音或文字直接向指定会话/项目下发指令）；
- 兼顾桌面底座场景（**沉浸全屏模式**，把手机变成实时 AI 遥测副屏）与外出远程场景（Tailscale / 规划中的 **VoPort Cloud 端到端加密云中继**）。

### 1.2 目标用户
1. **核心开发者与 AI 重度使用者**：日常在 macOS / Windows / Linux 电脑上并行运行多个 AI 编程 Agent（Codex、Antigravity、WorkBuddy、Claude 等），希望在手机端一眼掌握额度与任务状态，并用语音/快捷交互远程驱动任务。
2. **普通非网络背景的 AI 用户（面向 VoPort Cloud 扩展）**：希望免配置 VPN/Tailscale、零 Android VPN 冲突，扫码即可随时随地远程操控电脑上的 AI 助手。

### 1.3 平台与技术栈
- **Android 移动端（`android/`）**：原生 APK（`com.voport.app`，minSdk 26 / targetSdk 34，免 Gradle 轻量化构建脚本 `android/build.sh`），Java `MainActivity` + `AudioRecord` + `Camera2/ZXing` 扫码 + `WindowInsets` + UDP 发现 + 本地离线 `WebView`（零外部 CDN 运行时依赖，所有字体/图标/样式均打入 APK）。
- **iOS 移动端（`ios/`）**：原生 Swift 壳工程（`com.voport.app`，iOS 15.0+，`WKWebView` + `WKScriptMessageHandler` 完整对齐 `window.AiPassportNative` 桥接协议），复用同一套离线 Web 前端（`ios/sync_www.sh` 自动同步 `www/` 与 `locales/voport_i18n.json`），集成 `AVFoundation` 二维码扫码与 16kHz PCM 语音录音、`URLSession` 局域网/Tailscale HTTP 代理、`UNUserNotificationCenter` 本地通知与角标、UDP 局域网发现、触感反馈与防息屏，支持 Xcode 免费 Apple ID 真机直装（方案 B）与 TestFlight / App Store Archive 分发（方案 C）。
- **跨平台桌面端与桥接服务（`host/` + `packaging/`）**：Python HTTP/UDP 桥接（`host/mobile_server.py`）+ 单实例托盘应用（`host/tray_app.py`，打包为 macOS `.dmg` / Windows `.exe`）+ 本地离线语音引擎（SenseVoiceSmall int8 via `sherpa-onnx` + Silero VAD，可选 `whisper.cpp`）+ 桌面自动化注入器（macOS Swift AX `host/macos_injector.swift` / Windows Win32+UIA `host/win_injector.py`）。
- **可选硬件终端（`firmware/` + `host/bridge.py`）**：ESP32-C3 无线小卡片（TCP `:8765` / UDP `:8766`），保持独立兼容运行。
- **未来规划端**：Linux 桌面注入与安装包（规划中）、VoPort Cloud 全球中继服务（规划中）。

### 1.4 开源与商业模式
- 采用 **GNU AGPL-3.0 + 商业双许可（Dual Licensing）** 与 **Open Core + Official Cloud** 模式：
  - **开源免费层**：局域网直连、USB 直连、Tailscale/自定义地址直连、桌面与移动客户端、离线语音、开源中继协议与单节点基础中继永久免费；
  - **官方云服务（VoPort Cloud，规划中）**：免 Tailscale 扫码即连、全球多区域低延迟中继、全链路 E2EE、零 Android VPN 冲突、多设备云端同步、离线指令队列与系统推送通知（订阅制）。

---

## 2. 核心产品原则

1. **陌生用户第一（Stranger-User First）**：禁止任何开发者本机硬编码；零配置扫码配对、多层二进制/应用动态发现、清晰友好的错误恢复引导。
2. **真实诚实的遥测（Honest Live Telemetry）**：绝不伪造进度条、环形刻度或假数字；展示精确时间戳、单轮耗时、断连状态与磁盘持久化快照。
3. **能读本地状态就不模拟点击**：优先直读各 Agent 的本地数据库、JSONL 会话日志与官方 CLI JSON 输出（零弹窗、零焦点抢占、跨平台一致）；必须通过辅助功能交互时采用原生 Action 并提供安全回退。
4. **多 Agent 严格隔离（Per-Agent Adapter）**：每个 Agent 的协议、模式、Skill 前缀、消息清洗与弹窗解析沉淀在独立适配器（`host/adapters/<agent>.py`），前端基于 `/api/health` 下发的 `capabilities` 动态渲染，杜绝跨 Agent 串台。
5. **全皮肤 × 深浅色 × 多语言一致**：所有 UI 必须同时通过 **4 套结构化皮肤** × **浅色/深色/跟随系统** × **6 种语言**（`zh-CN` / `zh-TW` / `en` / `ja` / `ko` / `es`）验证。

---

## 3. 核心功能规格（现状 + 规划）

状态图例：`[已上线]` 已实现并验证 ｜ `[部分完成]` 核心链路已通但存在已知缺口 ｜ `[规划中]` 尚未开发

### 3.1 连接、配对与多设备管理
- **零配置二维码扫码配对与反向踢下线** `[已上线]`：电脑端开放仅本机回环可访问的 `http://127.0.0.1:8768/pair`（附终端字符二维码），手机扫码导入主机名、OS、局域网 + Tailscale 多候选 IP 及持久化 Token（支持一键轮换/关闭）；电脑服务端管理页实时展示「已关联手机」列表（机型名、IP、活跃状态），支持针对指定手机一键「取消关联 / 踢下线」（持久化写入本机黑名单，重启仍生效；被踢手机收到 `403 device_revoked` 立即断开并清除本地凭证，重新扫码即可恢复）。
- **多链路自动故障转移** `[已上线]`：支持 `USB 直连 (adb reverse)` → `Wi-Fi 局域网` → `Tailscale / 自定义地址` 并发探测与无缝切换，顶部实时展示链路徽标；息屏唤醒自动静默重连并保留已安装 Agent 列表。
- **局域网 UDP 自动发现 & 多主机管理** `[已上线]`：支持管理多台电脑（macOS / Windows 等），支持单设备视图与全设备聚合视图切换。
- **三层自动路由与 VoPort Cloud 官方中继** `[规划中]`：详见 [docs/CLOUD_RELAY_PLAN.md](docs/CLOUD_RELAY_PLAN.md)（Layer 1 局域网直连 → Layer 2 VoPort Cloud WSS+E2EE 全球中继 → Layer 3 Tailscale/自建中继），彻底解决 Android VPN 冲突与 Tailscale 门槛。

### 3.2 Tab 1：额度（Quota）
- **实时多引擎额度遥测** `[已上线]`：
  - **Codex**：套餐等级、周额度 / 5 小时窗口（动态显隐）、重置时间与倒计时、Credits 余额（无余额显示 `0` 而非 `--`）；
  - **Antigravity**：按模型组分轨展示 **Gemini** 与 **Claude/GPT** 实时额度、周/5h 窗口及重置时间；
  - **WorkBuddy**：直读本地 IPC/状态获取实时额度。
- **持久化快照与友好错误引导** `[已上线]`：额度快照落盘，重启服务毫秒级首屏返回并后台静默刷新；未同步或 CLI 异常时转译为用户友好的引导文案与错误码。
- **其他 Agent 额度扩展** `[规划中]`：补齐 CodeBuddy、Claude 等 Agent 的额度探测（在各自提供可靠本地/CLI 接口的前提下）。

### 3.3 Tab 2：动态（Activity）
- **多设备聚合任务流** `[已上线]`：顶部 KPI 实时统计「运行中 / 待响应 / 近期完成」，展示各 Agent 实时任务状态、当前轮次真实耗时（非建会话累计时长）与最新步骤摘要。
- **完整回复阅读器（Reader）** `[已上线]`：点击「展开全文 / 完整回复」按轮次浏览用户输入与 AI 完整回答，标注单轮耗时，自动清洗 Codex CommonMark 硬换行、`::directive{}` 标记与 XML 选项回复，支持一键复制全文；即使会话正在运行且仅展示「当前进度」块时，卡片依然保留「展开全文」入口，方便随时回看历史回复。
- **Antigravity 报错与真实运行态校验** `[已上线]`：当 `transcript.jsonl` 末尾停留在用户提问或工具调用但 Antigravity 本地 `conversation_summaries.db` 已切回 `CASCADE_RUN_STATUS_IDLE` 时，桥接自动核查 `conversations/<id>.db` 最新步骤（如 `step_type=17` API/地区/限流报错），实时标为「执行出错（`failed`）」并展示具体报错原因，避免假卡在「思考中」或超时后误判为「已完成」。
- **待响应会话直达选择卡入口** `[规划中]`：当动态流或沉浸模式中某会话处于 `waiting_answer` / `waiting_approval` 状态时，提供一键直达弹窗选择卡片的快捷按钮，并结合系统通知提醒。

### 3.4 Tab 3：输入（Voice / Compose）
- **左侧 Agent 切换栏与会话隔离** `[已上线]`：支持 18 个对齐 CC Switch 的 Agent 入口及「Agent 入口管理」（自动探测本机安装态）；切换 Agent 时自动清空已锁定会话并收起输入框，杜绝串台。
- **项目分组与会话列表** `[已上线]`：按项目目录分组并根据视口高度自适应展开，支持「仅桌面 / 全部」过滤；点击选中会话自动滚动至列表顶部可视区，不被输入框或软键盘遮挡。
- **已完成未读三级蓝点引导** `[已上线]`：当会话完成新一轮回复但尚未被点击查看时，采用克制的「柔和蓝点 + 标题加粗」三级引导链（最左侧 Agent 栏图标蓝点 → 项目分组头左侧圆点按 `待响应(琥珀) > 运行中(绿) > 有未读(蓝) > 已读(灰)` 优先级变蓝并微加粗项目名 → 会话卡片蓝点 + 标题加粗，同步覆盖动态页卡片与全部 4 套皮肤浅/深色模式）；只要在输入页点中该会话或在动态页点击卡片即刻标为已读（无需点开「展开全文」），新一轮回复完成后自动复亮。
- **离线语音转写与多行输入** `[已上线]`：
  - 支持最高 180 秒 16kHz 单声道 PCM 录音、按住说话防抖、上滑 >72px 取消、热词替换（`host/hotwords.json`）；
  - 本地离线 SenseVoiceSmall + Silero VAD 识别（零云端上传、临时音频即转即删）；支持轻量模式（`--no-asr`）跳过 230MB 模型下载；
  - 支持先回填草稿二次编辑、历史发送记录回填、以及可选的直发模式。
- **幽灵提示词（Ghost Prompt）** `[已上线]`：选中已完成会话时展示贴合上下文的下一步建议，空输入时右上角显示 `->|` 一键填入键，有输入时切换为清空键；无建议且空输入时自动隐藏按钮。
- **`+` 能力托盘与定向控制** `[已上线]`：
  - 按 Agent 能力矩阵动态展示 **原生模式**（如 Codex `/goal /plan /compact`、Antigravity 9 项模式、WorkBuddy `/compact`）、**Skill**（自动区分 `$` / `/` 前缀）、**MCP 服务**、**相册与附件上传**（缩略图芯片、删除同步取消勾选）；
  - 支持 **模型选择器**（过滤营销/升级横幅、高亮当前模型）、**停止生成**（同步清理内存排队队列）、**服务端托管排队与实时可见**：目标会话运行中发送的消息由电脑端 VoPort 设备服务端统一托管排队（不提前注入桌面端，手机熄屏/断网不影响电脑端自动按序续发），支持手机端与电脑服务端管理页实时查看待发队列、一键 `×` 100% 真取消、以及 `⚡ 直接发` 立即打断插队；
  - 支持 **`＋ 新会话` 定向项目新建**（弹窗选择「未归类对话」或真实项目目录，新建态隐藏幽灵提示词与历史键）。
- **定向项目新建首条消息实发回归** `[部分完成]`：逻辑已实现，需完成 `TC-NEW-03` 真机实发闭环验证。

### 3.5 远程交互弹窗选择与审批（Interactive Prompt）
- **Antigravity 多题 `ask_question` 选择卡片** `[已上线]`：
  - 优先直读本地 `transcript.jsonl`（截断时自动回读 `transcript_full.jsonl`），毫秒级、跨平台获取完整单题/多题问卷（支持单选、多选、推荐项 `★` 标记、已答进度 `X/N`）；
  - 用户在手机勾选并提交后，macOS 端通过升级后的 Swift AX 辅助工具按选项文本匹配点击（自动点 `Next` / `Submit`），失败或非 macOS 环境安全降级格式化回传；回答完成后卡片自动清除。
- **命令执行 / 权限审批弹窗（Allow / Deny）** `[部分完成]`：
  - macOS 当前支持通过桌面 AX 扫描 Allow / Deny 按钮并远程点击；
  - **已知缺口**：切窗口/锁屏/Windows 环境下不可见；尚未为 **Codex**、**Claude Code**、**WorkBuddy** 实现本地日志/协议级的挂起提问与审批直读；Antigravity 非当前聚焦会话提交选择前尚未自动触发 `switch_session`。

### 3.6 沉浸全屏模式（Desk Mode）
- **横屏 / 竖屏全屏桌面副屏** `[已上线]`：
  - 支持「单设备仪表盘视图」与「全设备任务流视图」切换；
  - **横屏单设备黄金比例布局**：左右栏采用约 `36% : 64%`（`minmax(230px, 0.36fr) minmax(0, 0.64fr)`，`max-width: 960px`），左侧展示实时时钟、状态像素动画与 Codex/Antigravity 额度（全量 6 语言国际化），右侧展示宽敞的 KPI 计数与近期任务列表；
  - 顶部集成在线状态点、主机名、电量显示、音效开关、翻转与退出键，支持防息屏 WakeLock 与任务完成/待响应音效提示。

### 3.7 Tab 4：设置、视觉皮肤与国际化
- **4 套结构化皮肤 × 浅色 / 深色 / 跟随系统** `[已上线]`：
  1. **环形仪表胶囊（`taste`）**：270° 圆形 SVG 弧形刻度与悬浮胶囊底栏；
  2. **像素终端矩阵（`agentpager`）**：零圆角高对比像素字体终端风格；
  3. **暖纸杂志衬线（`impeccable`）**：去框化发丝线瑞士清单风格；
  4. **竞速遥测（`racing` / 经典精密仪器）**：线性刻度与紧凑遥测仪表风格。
- **6 语言国际化** `[已上线]`：支持简体中文、繁体中文、English、日本語、한국어、Español（统一字典 `locales/voport_i18n.json` 打包同步至 Android）。
- **通知与声音** `[已上线]`：支持任务完成/待响应音效包切换、静音开关、以及「桌面图标未读红点」外红点开关。

---

## 4. 多 Agent 能力矩阵与梯队现状

| 梯队 | Agent | 独立 Adapter | 实时额度 | 会话与轮次监控 | 桌面注入/新建 | 模型/停止/队列 | 交互弹窗/审批直读 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **T1** | **Codex** | ✅ | ✅ (周/5h/Credits) | ✅ | ✅ (macOS `codex://` Deep Link 直达 + 折叠自动展开 / Win 基础) | ✅ (仅 macOS) | ✅ `:::question_for_user` 本地直读 / 🟡 审批仅 AX |
| **T1** | **Antigravity** | ✅ | ✅ (Gemini + Claude/GPT) | ✅ | ✅ (macOS 完整 / Win 基础) | ✅ (仅 macOS) | ✅ `ask_question` 本地直读 / 🟡 审批仅 AX |
| **T2** | **WorkBuddy** | ✅ | ✅ (`wbipc_local`) | ✅ | ✅ | 🟡 (无真实队列反馈) | 🟡 (仅 macOS AX) |
| **T2** | **CodeBuddy** | ✅ | ⬜ | 🟡 | ✅ | 🟡 | ⬜ |
| **T2** | **Claude Desktop** | ✅ | ⬜ | 🟡 | ✅ | 🟡 | 🟡 (仅 macOS AX) |
| **T3** | **Claude Code** | ⬜ (待建) | ⬜ | 🟡 | ✅ (终端注入) | ⬜ | ⬜ (待做权限/提问直读) |
| **T3** | **Hermes / OpenCode** | ⬜ | ⬜ | 🟡 (基础扫描) | ✅ (终端注入) | ⬜ | ⬜ |
| **T3** | **其余 10 个 CC Switch Agent**（Gemini CLI、Grok Build、OpenClaw、Pi、MiniMax Code、Kimi Code、DeepSeek Harness、Oh My Pi、Copilot CLI、ZCode） | ⬜ | ⬜ | ⬜ | ✅ (通用窗口注入) | ⬜ | ⬜ |

---

## 5. 跨平台桌面端能力矩阵

| 能力项 | macOS (`macos_injector.swift`) | Windows (`win_injector.py`) | Linux |
| :--- | :---: | :---: | :---: |
| 桌面托盘单实例 & 安装包 | ✅ (`.dmg` / `VoPort.app`) | ✅ (`.exe` / `.zip`) | ⬜ (仅源码 CLI，缺打包) |
| 二维码配对 & 本地离线 ASR | ✅ | ✅ | ✅ |
| 聊天框文字注入 & 剪贴板保护 | ✅ (AX + Paste) | ✅ (Win32 + SendInput) | ⬜ (待补 X11/Wayland) |
| 定向项目新建会话 | ✅ | 🟡 (UIA Best-Effort) | ⬜ |
| 本地直读 `ask_question` 弹窗展示 | ✅ | ✅ | ✅ |
| 桌面弹窗 AX/UIA 扫描与自动点击 | ✅ | ⬜ (`inspect_prompt` / `respond_prompt` 待实现 UIA) | ⬜ |
| 探测输入框 / 模型列表与切换 | ✅ | ⬜ (占位待实现 UIA) | ⬜ |
| 远程停止生成 / 队列插队 | ✅ | ⬜ (占位待实现 UIA) | ⬜ |

---

## 6. 已知缺口与分阶段路线图（Roadmap & Backlog）

### P0 — 近期核心体验补齐
- [ ] **Codex 本地交互弹窗直读**：在 `host/adapters/codex.py` 中解析 rollout JSONL 挂起的提问/审批，补齐与 Antigravity 同等级的跨平台弹窗展示与响应。
- [ ] **Antigravity 跨会话弹窗自动切换**：`/api/sessions/respond` 收到指定 `session_id` 时，若桌面端当前不在该会话，先安全切换再执行 AX 点击。
- [ ] **动态页 & 沉浸模式待响应直达入口**：`waiting_answer` / `waiting_approval` 任务卡片增加一键跳转并展开选择卡的入口。
- [ ] **Claude Code 专属 Adapter**：补齐 `host/adapters/claude.py` 对 Claude Code 的原生能力矩阵与权限/提问直读。
- [ ] **完成 `TC-NEW-03` 实发回归**：在真机上完成定向项目新建会话的首条消息实发防串台验证。

### P1 — 跨平台对等与文档/合规补齐
- [ ] **Windows UIA 控制能力补齐**：在 `host/win_injector.py` 中实现 `stop_generation`、`inspect_composer`、`list_models`/`switch_model`、`inspect_prompt`/`respond_prompt`。
- [ ] **文档同步**：更新 [DESIGN.md](DESIGN.md)（对齐 4 皮肤与 4 Tab 架构）与 [README.md](README.md)（对齐 4 皮肤描述）。
- [x] **开源边界与安全合规文件（Milestone 0）**：已在 [COMMERCIAL_LICENSE.md](COMMERCIAL_LICENSE.md) 中明确 Open Core 边界与商标条款，并新增 [SECURITY.md](SECURITY.md)。
- [ ] **云服务上线前法务条款（Milestone 2）**：正式发布 `TERMS_OF_SERVICE.md` 与 `PRIVACY_POLICY.md`（同步挂到官网和 App 登录/订阅页），并启用 GitHub CLA Bot。

### P2 — VoPort Cloud 全球中继与多端演进（主线）
- [ ] 按 [docs/CLOUD_RELAY_PLAN.md](docs/CLOUD_RELAY_PLAN.md) 推进：
  - **Milestone 0**：定稿 `protocol-schema/relay-v1.md`（HTTP-over-WSS + E2EE 规范）与仓库拆分；
  - **Milestone 1**：Go 单节点开源 `relay-server` + `host/relay_client.py` + Android `TransportAdapter` 三层自动路由 MVP；
  - **Milestone 2**：`voport-cloud` 控制面、全球多区域 POP（亚太/北美/欧洲）与订阅计费（Lemon Squeezy / Paddle）；
  - **Milestone 3**：WSS 增量事件推送（取代公网高频轮询）、FCM/APNs 锁屏通知、离线指令队列、多设备账号同步；
  - **Milestone 4**：按需引入 P2P NAT 打洞与 iOS 原生客户端。
