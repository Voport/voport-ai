<h1 align="center">VoPort AI</h1>

<p align="center">
  <strong>躺沙发写代码，把 AI Agent 留在书桌上。</strong><br/>
  面向 macOS、Windows、Android 与 iOS 的本地优先 AI 伴侣——实时额度监控、离线语音输入、远程交互审批与 4 款内置质感皮肤。
</p>

<p align="center">
  <a href="https://github.com/Voport/voport-ai/releases"><img src="https://img.shields.io/github/v/release/Voport/voport-ai?style=flat-square&color=0284c7" alt="Latest Release" /></a>
  <a href="https://github.com/Voport/voport-ai/actions"><img src="https://img.shields.io/github/actions/workflow/status/Voport/voport-ai/ci.yml?branch=main&style=flat-square&label=CI" alt="CI" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0%20%2B%20Commercial-blue.svg?style=flat-square" alt="License" /></a>
  <a href="#安装与下载"><img src="https://img.shields.io/badge/Platforms-macOS%20%7C%20Windows%20%7C%20Android%20%7C%20iOS-0f766e?style=flat-square" alt="Platforms" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong>
</p>

<p align="center">
  <img src="assets/images/hero-workflow.jpg" alt="VoPort AI — 桌面副屏、动口不动手、轻点即决策" width="100%" />
</p>

VoPort 将你的手机变成电脑上 AI 编程 Agent 的随身控制台与离线语音终端——**零云端中转、零音频上传、扫码即连，支持 USB / 局域网 / Tailscale 自动故障切换**。

---

## 4 款内置质感皮肤

一键切换控制台整体视觉风格——**Taste**（环形仪表盘）、**AgentPager**（90 年代复古像素终端与动态像素精灵）、**Impeccable**（暖纸杂志衬线）与 **Racing Telemetry**（赛场遥测仪），每款皮肤均完整适配**浅色 / 深色 / 跟随系统**模式。

<p align="center">
  <img src="assets/images/skins-showcase.svg" alt="VoPort AI 4 款内置皮肤：Taste、AgentPager 像素、Impeccable 暖纸、Racing Telemetry 竞速遥测" width="100%" />
</p>

---

## 系统架构

<p align="center">
  <img src="assets/images/architecture-flow.svg" alt="VoPort AI 本地优先零云端架构图" width="100%" />
</p>

---

## 核心特性

### 1. 实时额度遥测、统一余额账本与多 Agent 会话监控
- **实时额度与余额追踪**：
  - **Codex**：套餐等级、周额度与 5 小时双环窗口、重置倒计时、限额徽章与 Credit 余额。
  - **Antigravity**：**Gemini** 与 **Claude/GPT** 双模型组实时遥测（周额度与 5 小时窗口），并在模型报错时支持手机端一键 **↻ 重试**。
  - **统一 4 皮肤余额账本 & 本地 SQLite 中转中心**：实时展示 **DeepSeek**、**WorkBuddy / WorkBuddy AI**、**OpenRouter**、**硅基流动** 及任意 **One API / New API** 中转站余额（密钥仅存本机 `~/.voport/voport.db`），在 4 套皮肤下以紧凑账本自然呈现。
- **统一任务流与防挤坏阅读字号**：跨多台电脑实时查看运行中、等待中与已完成的任务，精准记录每轮耗时，支持丰富 GFM Markdown（表格、代码复制、Diff 高亮、引用条）、内联图片全屏预览，以及 4 档**防挤坏阅读字号**调节（设置页 + 展开全文右上角 `A- / A+` 实时微调，不挤压导航与仪表盘）。
- **远程交互选择与审批卡片**：直接在手机上阅读并回复多选交互问答（如 Antigravity `ask_question` 弹窗）及桌面端确认提示。

### 2. 零配置扫码配对与多链路自动切换
- **扫一次，随处连**：启动桌面端伴侣并扫描本地配对二维码（`http://127.0.0.1:8768/pair`，仅限本机回环访问），自动导入主机信息、局域网 + Tailscale 地址及持久化访问令牌。
- **多传输通道自动故障切换**：按优先级无缝切换 **USB 直连（`adb reverse`）** → **Wi-Fi 局域网** → **Tailscale / 自定义地址**，提供实时链路指示与亮屏静默重连。
- **令牌管理**：默认恒开启持久化访问令牌（`--auto-token`），支持在本地配对页一键轮换（永久禁止关闭令牌认证）。

### 3. 内置 20 款 AI Agent 快捷适配、双输入模式与重启不丢队列
- 原生内置 20 款主流编程 Agent 及官方/像素双套图标：**Codex**、**Antigravity**、**Claude Code**、**Claude Desktop**、**Gemini CLI**、**Grok Bot**、**Muse**、**OpenCode**、**OpenClaw**、**Hermes**、**Pi**、**MiniMax Code**、**Kimi Code**、**DeepSeek Harness**、**Oh My Pi**、**Copilot CLI**、**WorkBuddy**、**WorkBuddy AI**、**CodeBuddy** 与 **ZCode**，App 与网页版均支持左侧图标长按拖拽排序。
- **双输入模式与断点续传队列**：支持 **全屏对话**（默认）与 **列表直输** 双模式、按会话独立隔离草稿、附件 SHA-256 秒传去重、服务端托管待发队列本地落盘持久化（重启不丢消息），以及模型切换、停止/插队控制、幽灵提示词与按项目新建会话。
- **跨平台桌面注入**：
  - **macOS**：原生辅助功能助手（`host/macos_injector.swift`），支持多窗口精准定位与剪贴板保护。
  - **Windows**：原生 Win32 + UIA 注入器（`host/win_injector.py`），自动区分终端（`Ctrl+Shift+V`）与 GUI（`Ctrl+V`）目标窗口。

### 4. 本地离线语音识别（零音频上传云端）
- **轻量模式（`--no-asr`）**：无需下载语音模型即可秒开（桌面端精简包仅 ~30–50 MB），适合纯额度监控与手机文字遥控。
- **完整离线语音模式**：基于 **SenseVoiceSmall int8（`sherpa-onnx`）+ Silero VAD**（可选 `whisper.cpp` 回退），100% 本地转写，临时音频转写后立即删除；支持最长 180 秒按住说话、上滑取消与自定义热词（`host/hotwords.json`）。

### 5. 沉浸桌面副屏模式、4 款皮肤与 6 国语言
- **沉浸全屏桌面模式**：横屏黄金比例仪表盘（左侧时钟 + 实时额度，右侧 KPI 与活跃任务）与竖屏任务墙，内置防息屏、电量遥测与多套音效包。
- **4 款结构化皮肤 × 浅色 / 深色 / 跟随系统**：
  1. **Taste** — 270° 环形 SVG 仪表与悬浮胶囊栏。
  2. **AgentPager** — 利落零圆角像素终端矩阵。
  3. **Impeccable** — 无边框暖纸杂志细线排版。
  4. **Racing Telemetry** — 精密线性条形遥测仪。
- **内置 6 种语言**：英文、简体中文、繁体中文、日语、韩语与西班牙语。

---

## 安装与下载

预编译安装包与 `SHA256SUMS.txt` 校验文件均自动发布在 [GitHub Releases](https://github.com/Voport/voport-ai/releases)：

| 平台 | 安装包 | 说明 |
| --- | --- | --- |
| **macOS** | `VoPort-macOS.dmg` | 菜单栏伴侣应用（`VoPort.app`，`LSUIElement=true`），~30–50 MB 精简构建 |
| **Windows x64** | `VoPort-Windows-x64-Setup.exe` / `VoPort-Windows-x64.zip` | 用户级安装程序（无需管理员 UAC，安装至 `%LOCALAPPDATA%\Programs\VoPort`，支持静默覆盖升级）与免安装便携 ZIP |
| **Android** | `VoPort-Android.apk` | 原生 Android 应用（`com.voport.app`，Android 8.0 / API 26+，内置扫码器） |
| **iOS** | **免安装网页版（PWA）** (`http://<电脑IP>:8768/m/`) | **官方推荐，无需安装任何安装包！** 电脑端内置托管，Safari 打开后「添加到主屏幕」即可全屏当原生 App 使用（免 App Store / 免 Xcode 7 天重签） |

### 快速上手
1. **macOS**：打开 `VoPort-macOS.dmg`，将 `VoPort.app` 拖入 **Applications** 并启动，点击菜单栏图标中的 **打开配对二维码**（桌面端注入需在「系统设置 → 隐私与安全性 → 辅助功能」中授予权限）。
2. **Windows**：运行 `VoPort-Windows-x64-Setup.exe`（无需管理员权限，默认安装到 `%LOCALAPPDATA%\Programs\VoPort`；如需无人值守静默升级可运行 `VoPort-Windows-x64-Setup.exe /VERYSILENT /NORESTART`，或直接使用便携版 `VoPort-Windows-x64.zip`），右键托盘图标点击 **打开配对二维码**。
3. **Android**：打开 VoPort → **设置 → 电脑 → 扫描二维码** 即可完成配对。
4. **iOS（iPhone / iPad 免安装 Web PWA）**：**无需下载安装包、无需 Xcode 签名！** 在电脑配对页 `/pair` 将二维码切换至 **「iOS / 浏览器免安装」**，用 iPhone 系统相机扫码在 Safari 中打开并自动配对，再点击底部 **分享图标（`↑`）→「添加到主屏幕」**，即可像原生 App 一样独立图标全屏运行。

<p align="center">
  <img src="assets/images/ios-pwa-guide.svg" alt="iPhone 免安装添加到主屏幕 4 步图文教程" width="100%" />
</p>

5. *（可选）* 在桌面端托盘菜单中点击 **检查 / 下载离线语音模型**，按需下载 SenseVoiceSmall + Silero VAD（约 230 MB）。*（iPhone 网页版用户可直接使用 iOS 键盘右下角系统听写麦克风，离线转写同样极快。）*

---

## 从源码运行与构建

### 1. 桌面端伴侣服务（`host/`）
```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r packaging/requirements-desktop.txt

# 可选：下载离线语音识别模型（约 230 MB）
python host/model_downloader.py --download --mirror auto

# 启动托盘伴侣并自动生成配对令牌
python host/tray_app.py --open-pair

# 或以轻量无界面模式运行（不含语音模型）
python host/mobile_server.py --auto-token --no-asr
```

### 2. 构建安装包与移动端应用
- **macOS `.dmg`**：`INSTALL_DEPS=1 ./packaging/macos/build_macos.sh`
- **Windows `.exe`**：`powershell -ExecutionPolicy Bypass -File packaging/windows/build_windows.ps1 -InstallDeps`
- **Android `.apk`**（无需 Gradle，仅需 JDK 17 + Android SDK 34 / Build-Tools 34.0.0）：`./android/build.sh`
- **iOS**：运行 `./ios/sync_www.sh` 后在 Xcode 中打开 `ios/VoPort.xcodeproj`（详见 [`ios/README.md`](ios/README.md)）。

---

## 仓库结构

- `android/` — 原生 Android 客户端（`com.voport.app`）、Camera2/ZXing 扫码、离线前端包与 4 款皮肤、`build.sh`。
- `ios/` — 原生 iOS Swift 壳工程（`com.voport.app`），共享统一离线前端 UI。
- `host/` — 跨平台桌面端伴侣服务（`mobile_server.py`）、各 Agent 独立适配器（`host/adapters/`）、会话监控、二维码配对、托盘应用、离线 ASR、macOS/Windows 注入器与单元测试。
- `locales/` — 统一 6 语言词典（`voport_i18n.json`）。
- `packaging/` — PyInstaller 打包配置及 macOS/Windows 安装包构建脚本。
- `.github/workflows/` — 跨平台 CI（`ci.yml`）与多平台自动发版流水线（`release.yml`）。
- `LICENSE` / `COMMERCIAL_LICENSE.md` / `CLA.md` / `SECURITY.md` / `THIRD_PARTY_NOTICES.md` — 开源与商业许可、贡献者协议、安全策略及第三方开源声明。

---

## 许可协议、Open Core 与安全

- **开源协议（GNU AGPL-3.0）**：VoPort 采用 **[GNU AGPL-3.0](LICENSE)** 开源。个人使用及遵守 AGPL-3.0 的开源项目均可免费使用、修改与分发；任何基于 VoPort 的修改版、集成产品或网络服务均须按 AGPL-3.0 公开完整对应源代码。
- **商业双许可、Open Core 与商标规范**：如需闭源集成、OEM/白标分发或免除 AGPL-3.0 义务的商业 SaaS 授权，以及 Open Core 边界与 `VoPort` 商标使用规则，请参阅 **[COMMERCIAL_LICENSE.md](COMMERCIAL_LICENSE.md)**。
- **贡献者许可协议（CLA）**：提交 Pull Request 即表示同意 **[CLA.md](CLA.md)**。
- **安全漏洞上报**：请通过 GitHub Security Advisories 私下提交漏洞，详见 **[SECURITY.md](SECURITY.md)**。
- **第三方致谢**：`sherpa-onnx`、`Silero VAD`、`SenseVoiceSmall`、`whisper.cpp`、`ZXing`、`Lobe Icons`、字体及 Python 依赖的完整许可声明见 **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**。
