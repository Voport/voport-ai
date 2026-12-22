# VoPort：多设备 AI Agent 额度监控与离线语音伴侣

**VoPort** 是一套本地优先、零云端中转的多电脑 AI Agent 额度监控与离线语音输入伴侣，支持 **macOS / Windows / Linux** 电脑端与 **Android** 手机端无缝协同：

1. **Android 原生伴侣 App（`android/`）**：实时查看多引擎 AI Agent 额度，支持**扫码一键配对**、**多台电脑管理与多 IP 自动故障转移（Wi-Fi 局域网 / Tailscale / USB 直连）**、完整对齐 CC Switch 的 18 个 Agent 入口、3 套可切换结构皮肤，以及离线高精度语音转写与多行文本输入。
2. **跨平台桌面伴侣（`host/` + `packaging/`）**：提供 macOS 菜单栏（`.dmg`）与 Windows 系统托盘（`.zip` / `.exe`）安装包，内置二维码配对页、按需下载的离线语音识别引擎，以及 macOS + Windows 全平台桌面聊天框自动注入。
3. **ESP32-C3 无线硬件小卡片（`firmware/` + `host/bridge.py`）**：可选的 2.4 GHz Wi-Fi 无线语音输入与墨水/小屏额度卡片。

---

## 核心特性

### 1. 二维码一键配对 & 多电脑多 IP 自动切换
- **零硬编码地址**：App 不预置任何个人 IP 或路径，开源开箱即用。
- **扫码配对（推荐）**：
  - 电脑端启动伴侣后，自动在终端打印二维码并开放本机专属配对页 `http://127.0.0.1:8768/pair`（严格限制仅本机回环地址访问，非本机或含 `X-Forwarded-For` 返回 `403`）。
  - 手机 App 进入「设置 → 电脑设备管理 → **扫码配对**」，扫描二维码即可一次性导入主机名、操作系统、局域网 + Tailscale 多个候选 IP（`hosts: string[]`）及访问令牌（`voport://pair?v=1&...`）。
  - 手机连接时自动并发探测多条链路，**优先直连局域网 Wi-Fi，350 ms 内不可达时自动故障转移到 Tailscale**，并在顶部实时显示链路徽标（`USB 直连` / `Wi-Fi 局域网` / `Tailscale`）。
- **令牌安全管理**：
  - 桌面伴侣首次运行默认启用 `--auto-token` 自动生成并持久化访问令牌（存储于 `~/.config/voport/pair_token.json`，可通过 `VOPORT_CONFIG_DIR` 覆盖）。
  - 可在 `http://127.0.0.1:8768/pair` 页面一键「开启/轮换访问令牌」（`POST /api/pair-rotate`）或「关闭令牌认证」（`POST /api/pair-disable`），无需重启服务。
  - 也支持在 App 中通过 **扫描局域网**（UDP `:8769`）或 **+ 添加电脑** 手动管理多台主机。

### 2. 多 Agent 入口（完整对齐 CC Switch 侧边栏 18 个 Agent）
- 内置 CC Switch 全部 18 个 Agent 及官方图标：**Codex**、**Antigravity**、**Claude Code**、**Claude Desktop**、**Gemini CLI**、**Grok Build**、**OpenCode**、**OpenClaw**、**Hermes**、**Pi**、**MiniMax Code**、**Kimi Code**、**DeepSeek Harness**、**Oh My Pi**、**Copilot CLI**、**WorkBuddy**、**CodeBuddy**、**ZCode**。
- **双平台桌面聊天框注入**：
  - **macOS**：`host/chat_injector.py` + `host/macos_injector.swift`（基于 Accessibility API）。
  - **Windows**：`host/win_injector.py`（基于 Win32 `EnumWindows` + Unicode 剪贴板备份/恢复 + 64 位安全 `SendInput`，自动区分终端窗口 `Ctrl+Shift+V` 与 GUI 应用 `Ctrl+V`，支持 `VOPORT_WIN_*` 环境变量覆盖）。
- **自定义 Agent**：复制 [`host/agents.example.json`](host/agents.example.json) 为 `host/agents.json`，即可自定义任意 Agent 的 `bundle_id`（例如将 CLI Agent 指向 Ghostty / iTerm2 / Warp）或新增自定义 Agent。

### 3. 本地离线高精度语音识别（轻量模式 vs 完整语音模式）
- **轻量模式（`--no-asr` / `--lightweight`）**：无需下载 240 MB 语音模型，适合第二台电脑或仅需额度监控与手机文字远程输入的场景；桌面安装包首次启动若检测到模型未就绪，会自动以轻量模式秒开运行。
- **完整离线语音模式**：采用 **SenseVoiceSmall int8（sherpa-onnx）+ Silero VAD**，100% 本地离线运行、零云端上传、临时音频即转即删。
- 语音默认**先转写回填到手机多行输入框**，方便二次编辑后再发送；也可在设置中开启「语音后直接填入电脑」与「松开直接发送」。宽体按住说话胶囊键支持防抖与上滑取消（上滑超过 72 px）。

### 4. 三套结构化皮肤（浅色 / 深色 / 跟随系统）
- **Impeccable · 极简瑞士清单**：去框化发丝线列表与暖白/炭黑配色。
- **Taste · 环形仪表胶囊**：270° 圆形 SVG 弧形刻度与悬浮胶囊底栏。
- **经典 · 线性精密仪器**：卡片式精密线性进度条仪表盘。

---

## 安装与下载（GitHub Releases）

每次发布 `v*` 标签时，GitHub Actions（[`.github/workflows/release.yml`](.github/workflows/release.yml)）会自动并行构建并发布以下预编译安装包与 `SHA256SUMS.txt` 校验文件：

| 平台 | 安装包文件 | 说明 |
| --- | --- | --- |
| **macOS** | `VoPort-macOS.dmg` | 菜单栏常驻应用（`VoPort.app`，`LSUIElement=true`），约 30–50 MB（不含离线模型） |
| **Windows x64** | `VoPort-Windows-x64-Setup.exe` | 单文件安装程序（内置系统托盘程序 `VoPort.exe`，自动配置防火墙与快捷方式） |
| **Android** | `VoPort-Android.apk` | 原生 Android App（Android 8.0 / API 26+，内置 Camera2 + ZXing 扫码配对） |

### 桌面端快速上手（使用预编译安装包）
1. **macOS**：打开 `VoPort-macOS.dmg`，将 `VoPort.app` 拖入「应用程序」并启动。点击顶部菜单栏 VoPort 图标：
   - 点击 **「打开主界面 / 配对二维码」** 打开本机配对页，用手机扫码完成配对；
   - 点击 **「检查辅助功能权限」** 授予「系统设置 → 隐私与安全性 → 辅助功能」权限以启用自动输入；
   - 如需本地离线语音转写，点击 **「检查/下载离线语音模型」** 按需下载模型，下载完成后自动切换为完整语音模式。
2. **Windows**：双击运行 `VoPort-Windows-x64-Setup.exe` 安装并启动 `VoPort.exe`（常驻右下角系统托盘，安装时自动放行入站 **TCP 8768** 与 **UDP 8769**）：
   - 右键托盘图标点击 **「打开主界面 / 配对二维码」** 用手机扫码即可连接；
   - 右键点击 **「检查/下载离线语音模型」** 可按需下载离线语音模型。

---

## 源码运行与命令行用法

### 1. 准备 Python 环境
```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r packaging/requirements-desktop.txt
```

### 2. 一键检查/下载离线语音模型（可选）
`host/model_downloader.py` 仅依赖 Python 标准库，支持原子解压、完整性校验与多镜像源自动切换：
```bash
# 检查模型状态（默认目录为 models/，可用 VOPORT_MODELS_DIR 覆盖）
python host/model_downloader.py --check

# 自动下载 SenseVoiceSmall int8 + Silero VAD（约 230 MB）
python host/model_downloader.py --download --mirror auto   # 可选: auto | github | cn
```

### 3. 启动桌面托盘伴侣或无头服务端
```bash
# 方式 A：启动跨平台托盘/菜单栏伴侣（默认启用 --auto-token；未安装 pystray 时自动回退终端模式）
python host/tray_app.py --open-pair

# 仅需额度监控和手机打字（轻量模式，跳过语音模型加载）
python host/tray_app.py --lightweight

# 信任的家庭局域网下跳过令牌认证
python host/tray_app.py --no-auth

# 方式 B：直接运行 HTTP/UDP 伴侣服务端（终端会打印 http://127.0.0.1:8768/pair 与字符二维码）
python host/mobile_server.py --auto-token

# 轻量模式 + 静默终端二维码
python host/mobile_server.py --no-asr --quiet-qr

# 手动指定固定共享密钥
VOPORT_TOKEN="change-me-strong-token" python host/mobile_server.py
```

#### 主要服务端 CLI 参数（`host/mobile_server.py`）
| 参数 | 说明 |
| --- | --- |
| `--bind` / `--port` / `--discover-port` | 监听地址与端口（默认 `0.0.0.0`、HTTP `8768`、UDP 发现 `8769`） |
| `--auto-token` | 若未配置 `VOPORT_TOKEN` 或本地持久化令牌，首次运行自动生成并保存随机访问令牌 |
| `--token <SECRET>` | 显式指定共享访问令牌（对应请求头 `X-VoPort-Token`） |
| `--no-asr` / `--lightweight` | 轻量模式，不加载 SenseVoice / Silero VAD 模型，`/api/health` 返回 `lightweight_mode: true` |
| `--asr auto\|sensevoice\|whisper` | 指定离线语音识别后端（默认 `auto`） |
| `--hotwords <PATH>` | 自定义热词替换表路径（默认 `host/hotwords.json`） |
| `--quiet-qr` | 启动时不在终端打印 ASCII/Unicode 二维码 |

#### 本地配对与状态 API 端点
- `GET /pair`（**仅本机 `127.0.0.1` / `::1`**）：自包含离线配对页面（SVG 二维码、主机名/OS、局域网与 Tailscale IP、复制配对 URI、一键轮换/关闭令牌）
- `GET /api/pair-info`（**仅本机**）：返回 `{ok, uri, svg, name, os, port, hosts, token, auth_required}`
- `POST /api/pair-rotate` / `POST /api/pair-disable`（**仅本机**）：实时轮换/启用或关闭持久化令牌
- `GET /api/health`：返回服务在线状态、`model_ready`、`lightweight_mode` 等健康信息

---

## 本地构建安装包与 Android App

### 构建 macOS `.dmg`
```bash
INSTALL_DEPS=1 ./packaging/macos/build_macos.sh
# 输出：dist/macos/VoPort-macOS.dmg
```

### 构建 Windows `.zip`（及可选 Inno Setup `.exe`）
```powershell
powershell -ExecutionPolicy Bypass -File packaging/windows/build_windows.ps1 -InstallDeps
# 输出：dist\windows\VoPort-Setup-<ver>.exe（加 -CreateZip 可同步生成 VoPort-win64.zip）
```

### 构建 Android APK（免 Gradle）
项目自带轻量化原生打包脚本 [`android/build.sh`](android/build.sh)（需 JDK 17 + Android SDK `platforms;android-34` + `build-tools;34.0.0`，自动读取 `JAVA_HOME` / `ANDROID_HOME` 或 `toolchain/android/`）：
```bash
./android/build.sh
adb install -r android/build/voport.apk
```
- **USB 直连模式**：插上数据线并执行 `adb reverse tcp:8768 tcp:8768`，App 会自动优先走 `127.0.0.1:8768`。
- **Wi-Fi / Tailscale 无线模式**：在 App「设置 → 电脑设备管理 → 扫码配对」扫描电脑二维码即可无线连接并自动在局域网与 Tailscale 间切换。

---

## ESP32-C3 无线硬件卡片说明

如果你同时使用 ESP32-C3 AI Passport 硬件卡片：
- **首页**：短按 `UP / DOWN` 切换 Codex / Antigravity，短按 `OK` 进入语音页，长按 `UP` 刷新额度，长按 `DOWN` 进入 SoftAP 配网（热点 `AI-Passport-XXXX`，`http://192.168.4.1`）。
- **语音页**：按住 `DOWN` 说话（最长 3 分钟），短按 `OK` 发送，短按 `UP` 翻页，长按 `UP` 返回首页；无操作 10 秒自动息屏省电。
- **启动无线桥接**：运行 `./.venv/bin/python host/launch.py`（监听 TCP `:8765` 与 UDP `:8766`，同时自动拉起手机伴侣服务 `:8768`）。

---

## 目录结构

- `android/`：原生 Android 伴侣 App（`MainActivity.java`、`QrScanActivity.java`、`libs/zxing-core-3.5.3.jar`、`assets/www/` 界面与 3 套皮肤、`build.sh`）。
- `host/`：跨平台伴侣服务 `mobile_server.py`、二维码配对 `pairing.py`、桌面托盘启动器 `tray_app.py`、离线模型下载器 `model_downloader.py`、多平台窗口注入 `chat_injector.py` / `macos_injector.swift` / `win_injector.py`、离线 ASR `asr.py`、热词表 `hotwords.json`、Agent 配置示例 `agents.example.json`、ESP32 无线桥接 `bridge.py` 及单元测试。
- `packaging/`：轻量桌面打包配置 `pyinstaller.spec`、`requirements-desktop.txt`、`macos/build_macos.sh`、`windows/build_windows.ps1`。
- `.github/workflows/`：跨平台 CI（`ci.yml`）与多平台 Release 自动发版工作流（`release.yml`）。
- `firmware/`：ESP32-C3 无线终端固件源码。
- `LICENSE` / `COMMERCIAL_LICENSE.md` / `CLA.md` / `SECURITY.md` / `THIRD_PARTY_NOTICES.md`：GNU AGPL-3.0 开源许可证、商业双许可与 Open Core/商标声明、贡献者许可协议（CLA）、安全漏洞披露政策及完整第三方组件署名声明。
- `PRODUCT.md` / `DESIGN.md`：产品规格与 UI 设计系统说明。

---

## 开源许可、商业授权与贡献者协议

- **开源许可（AGPL-3.0）**：VoPort 本体采用 **[GNU AGPL-3.0](LICENSE)** 开源。个人学习、自用及遵循 AGPL-3.0 开源条款的项目可免费使用、修改与分发；任何基于 VoPort 修改、集成或对外提供服务的衍生作品，必须同样以 AGPL-3.0 公开全部对应源代码。
- **商业双许可、Open Core 与商标声明**：如需将 VoPort 集成至闭源商业产品、进行商业化二次分发/OEM 定制或对外提供商业服务而不受 AGPL-3.0 开源条款约束，请先获取商业授权；开源主仓库与官方 VoPort Cloud 的边界及品牌商标保护条款详见 **[COMMERCIAL_LICENSE.md](COMMERCIAL_LICENSE.md)**。
- **安全与漏洞披露**：安全架构说明与私密漏洞上报流程请见 **[SECURITY.md](SECURITY.md)**。
- **贡献者许可协议（CLA）**：向本仓库提交 Pull Request 或代码贡献即表示您同意 **[CLA.md](CLA.md)**（您保留自身代码著作权，并同意项目方在 AGPL-3.0 及商业双许可下分发贡献内容）。
- **第三方组件声明**：离线语音模型与运行时、Android 扫码库、图标集及字体的完整许可证与署名条款请见 **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**（涵盖 `sherpa-onnx` Apache-2.0、`Silero VAD` MIT、`SenseVoiceSmall` FunASR Model License、`whisper.cpp` MIT、`ZXing` Apache-2.0、`Lobe Icons` MIT、`Manrope` / `Onest` / `JetBrains Mono` SIL OFL 1.1）。
