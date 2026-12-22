# VoPort AI — 工程设计与跨平台开发规范（AGENTS.md）

本规范适用于 VoPort AI 全栈（macOS / Windows / Linux 桌面客户端与桥接服务、Android App、打包脚本）。所有代码改动、Bug 修复与发版打包必须严格遵循以下原则。

---

## 0. PRD 先行原则（PRD-First，最高优先级）

- **先改 PRD，再改代码**：无论改动什么（新增功能、调整 UI/交互、增删或修改 Agent 能力、变更连接/协议/许可边界、修复影响用户可见行为的 Bug），**必须先在 [PRODUCT.md](PRODUCT.md) 中更新对应的功能说明、能力矩阵或状态标记，然后再修改业务代码**。
- **配套文档同步**：
  - 涉及视觉系统、皮肤或基础组件规范变更时，同步更新 [DESIGN.md](DESIGN.md)；
  - 涉及核心端到端用户路径变更时，同步更新 [docs/E2E_TEST_CASES.md](docs/E2E_TEST_CASES.md)。
- **禁止代码脱离文档演进**：不接受“先改代码、以后再补 PRD”的做法；任何未同步 `PRODUCT.md` 的功能改动视为未完成。

---

## 1. 核心产品思维：陌生用户第一（Stranger-User First）

- **禁止针对开发者本机环境硬编码**：绝不能假设用户有开发者同款的用户名、盘符（`C:` / `D:`）、目录结构、Shell `PATH`、Homebrew 或手动建好的软链接。
- **把每台测试机当成全新陌生用户**：普通用户只会从官网/商店安装官方客户端（如 macOS `/Applications/*.app`、Windows Microsoft Store MSIX、自定义安装盘等），不会在终端手动配置 CLI 或环境变量。
- **绝不直接“热修”测试机掩盖问题**：在全新测试机（macOS / Windows 等）发现问题后，必须回到产品源码或打包配置中根治，重新构建正式安装包（DMG / EXE / APK），再按全新用户流程重新安装验证。

---

## 2. 跨平台路径、程序发现与打包资产规范

### 2.1 路径兼容
- 必须兼容以下真实用户环境：
  - Windows 扩展长路径前缀（`\\?\`、`\\?\UNC\`）与反斜杠/正斜杠混用；
  - Windows 盘符大小写不敏感（`C:\` vs `c:\`）及非 `C:` 盘自定义安装（`D:\`、`E:\` 等）；
  - **跨盘符软链接 / NTFS Junction 挂载点**（如 `C:\Users\xxx\.codex -> D:\...`），读写目录前必须安全解析链接目标，防止 Python 在 Windows 下触发 `WinError 448`；
  - 中文目录名、带空格路径。

### 2.2 二进制与桌面应用动态发现
- **严禁仅依赖 `shutil.which()`**：macOS `.app` 从 Finder / LaunchServices 启动时 `PATH` 只有 `/usr/bin:/bin:/usr/sbin:/sbin`；Windows 桌面快捷方式启动时也经常缺少用户的 npm/nvm/MSIX 路径。
- **统一采用多层动态探测链**：
  1. 显式环境变量（如 `CODEX_BIN`、`AGY_BIN`、`CODEX_HOME`）；
  2. 当前 `PATH`（`shutil.which`）；
  3. 当前运行中进程的可执行文件路径 / 注册表（Windows `HKCU`/`HKLM` 卸载项或 App Paths）/ MSIX `Packages`；
  4. 各平台标准应用目录与内置 CLI（macOS `/Applications/*.app` & `~/Applications/*.app` 内部自带 CLI；Windows `%LOCALAPPDATA%\Programs`、`%LOCALAPPDATA%\OpenAI`、`%ProgramFiles%`、`%APPDATA%\npm`）；
  5. 常见工具链目录（`~/.local/bin`、`/opt/homebrew/bin`、`/usr/local/bin`、`~/.nvm/versions/node/*/bin`、`~/.cargo/bin`、`~/.bun/bin`）。

### 2.3 冻结打包（PyInstaller）规范
- **静态资源必须优先读 `sys._MEIPASS`**：图标、模板、内置助手在打包态位于 `sys._MEIPASS`，绝不能假设 `ROOT == 代码仓库根目录`。
- **禁止泄露内部参考文案**：不要把竞品名、内部开发代号或临时调试标记带入用户可见 UI。

---

## 3. 桌面自动化与多窗口容错规范

- **假设复杂桌面环境**：用户可能同时开着多显示器、侧边聊天面板、设置弹窗、通知中心、多 Space 或非英文系统语言。
- **主面板优先原则**：定位聊天输入框时，严禁被窄侧边栏或辅助面板截胡；必须结合窗口宽度占比与位置打分，优先主聊天区域。
- **能读本地状态就不模拟点击**：当目标 Agent 存在可靠的本地配置/缓存/SQLite 数据库时，优先直读本地数据（零弹窗、零焦点抢占、毫秒级响应）；必须用辅助功能交互时，优先系统原生 Action 并提供安全回退。
- **操作闭环**：用户触发「停止任务」等控制操作时，必须同步清理对应的服务端内存排队队列与缓存状态，避免前端残留脏状态。

---

## 4. 并发安全、进程生命周期与资源卫生

- **防并发风暴**：所有耗时操作（`swiftc` 自动编译、额度查询、AX 桌面检测）必须具备进程内锁或跨进程文件锁（`fcntl.flock`）与单飞缓存；二进制更新必须先写临时文件再原子 `os.replace()`。
- **托盘严格单实例**：桌面托盘进程必须无条件做跨进程文件锁（如 `~/.voport/tray.lock`），不依赖 HTTP 端口是否已就绪，杜绝重复托盘图标。
- **子进程卫生**：
  - 后台调用外部 CLI（如 `agy`、`codex`、`swiftc`）必须显式传入 `stdin=subprocess.DEVNULL` 并设置合理超时；
  - 初始化握手或读取失败时，必须在 `except`/`finally` 中主动 `terminate()`/`kill()` 子进程，严禁泄漏僵尸进程。
- **HTTP 服务抗压**：
  - 面向手机高频轮询的本地桥接服务默认使用 `HTTP/1.0` + `Connection: close` + Socket 超时 + 提升 `RLIMIT_NOFILE`（避免 macOS `launchd` 默认 256 FD 撞墙导致 `CLOSE_WAIT` 堆积与连接卡死）；
  - macOS `LaunchAgent` 必须设置 `ProcessType = Interactive`，防止后台降频导致 ONNX/ASR 模型加载长时间锁死 Python GIL；
  - 静默处理移动端切网/锁屏导致的 `ConnectionResetError` / `BrokenPipeError` 噪音堆栈，并对落盘日志文件强制设置体积上限（默认 5 MB 自动裁剪），严禁日志无限增长占用用户磁盘空间；
  - 关键只读数据（如额度快照）落盘持久化，重启桥接后毫秒级返回上次有效数据并在后台静默刷新。

---

## 5. 多 Agent 通讯隔离规范（Per-Agent Adapter）

- **禁止把单个 Agent 的专属解析/路由规则塞进公共大文件**：所有针对特定 Agent 的协议规则（原生斜杠模式、桌面/CLI 回退红线、排队宽限期、消息清洗与 XML/Markdown 反序列化规则等）必须沉淀在各自独立的适配器文件 `host/adapters/<agent>.py` 中（如 `codex.py`、`antigravity.py`、`workbuddy.py`、`claude.py`）。
- **公共层只调用统一抽象**：`host/mobile_server.py` 与 `host/session_monitor.py` 通过 `adapters.get_adapter(agent_id)` 读取能力矩阵与清洗钩子；手机端根据 `/api/health` 下发的 `capabilities` 动态渲染对应按钮，避免跨 Agent 串台与多分支合并冲突。

---

## 6. 全链路发布前自检清单

每次修改后、发布前必须逐项确认：
1. **PRD 同步核验**：确认本次改动对应的功能说明、Agent/跨平台能力矩阵与状态标记已先行更新至 [PRODUCT.md](PRODUCT.md)。
2. **Android UI 一致性**：任何前端展示改动必须检查 **全部 4 款皮肤**（环形仪表胶囊、像素终端矩阵、暖纸杂志衬线、竞速遥测）以及**浅色/深色模式**，不能只改当前使用的那一款皮肤；版本号与 Build 号同步递增。
3. **语法与单测**：前端 JS 执行 `node --check`，后端执行全套 `unittest` 全部通过。
4. **打包态实测**：涉及桌面端或跨平台改动时，必须在**打包后的 `.app` / `.exe`**（而非仅开发环境终端）验证图标、额度、会话列表与连接稳定性。
