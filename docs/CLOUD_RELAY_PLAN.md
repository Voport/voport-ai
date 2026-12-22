# VoPort Cloud：免 Tailscale 全球远程通讯与官方云中继开发计划

> **文档状态**：规划中（Ready for Implementation）  
> **适用范围**：VoPort AI 桌面端（macOS / Windows / Linux）、移动端（Android / 未来 iOS）、开源中继协议与 VoPort Cloud 官方云服务  
> **许可边界**：遵循本项目 [COMMERCIAL_LICENSE.md](../COMMERCIAL_LICENSE.md) 的 **GNU AGPL-3.0 + 商业双许可** 策略

---

## 1. 背景与核心目标

### 1.1 现状痛点
目前 VoPort AI 的跨网远程访问依赖 **Tailscale**。对于熟悉组网的开发者来说，这是一套零成本、极客友好的方案；但面向全球更广泛的普通用户与非网络背景的 AI 使用者，存在三道明显门槛：
1. **安装与配置门槛高**：需要在电脑和手机分别安装第三方 App、注册账号、登录组网并手动配置地址，违背“陌生用户第一（Stranger-User First）”体验原则。
2. **Android VPN 冲突（高频致命痛点）**：Android 同一时间仅允许开启一个 VPN 服务。大量 AI 工具用户手机上常驻代理软件，开启 Tailscale 会直接顶掉现有代理。
3. **跨区域网络不稳定**：部分地区（尤其是中国大陆）对 Tailscale 登录鉴权与官方 DERP 节点连通性不稳定，导致弱网下掉线或高延迟。

### 1.2 产品定位与商业模式
采用开源软件成熟的 **Open Core + Official Cloud（开源免费 + 官方托管订阅）** 模式：
- **开源免费层（面向全球开发者 / 极客）**：保留并持续维护 **局域网直连**、**Tailscale / 自定义地址直连**，并开源基础版中继客户端与自托管协议，确保永久免费可用。
- **官方云服务（VoPort Cloud，面向普通用户与省心开发者）**：提供**扫码即连、全球加速、零 VPN 冲突、端到端加密（E2EE）**的官方中继与增值云能力，采用订阅制（可含免费体验额度）实现可持续商业化。

---

## 2. 三层连接策略与产品分层

### 2.1 对用户透明的三层自动路由
客户端不再强迫用户在“局域网 / Tailscale / 云中继”之间手动来回切换，而是支持按优先级自动探测与切换：

1. **Layer 1：局域网直连（LAN Direct）** — 同 Wi-Fi 下优先直连，零延迟、不消耗云中继流量。
2. **Layer 2：VoPort Cloud 官方中继（WSS Relay）** — 切到 4G/5G 或外出不在同网段时，自动无缝切换至官方全球加速中继。
3. **Layer 3：自定义直连（Tailscale / 自建域名 / 自托管中继）** — 极客与企业用户可完全绕过官方云，填入任意自定义地址或自建中继端点。

### 2.2 开源免费版 vs VoPort Cloud 订阅版功能矩阵

| 能力项 | 开源免费版（Free / Self-Hosted） | VoPort Cloud（Pro 订阅制） |
| :--- | :--- | :--- |
| 局域网直连（LAN） | 永久免费、无限制 | 永久免费、无限制 |
| Tailscale / 自定义地址直连 | 永久免费、无限制 | 永久免费、无限制 |
| 官方全球多区域中继（扫码即连） | 每月基础体验额度（可选）或不含 | **不限次、全球多节点智能调度、低延迟** |
| 端到端加密（E2EE） | 开源协议原生支持 | **全链路 E2EE，服务器仅盲转发密文** |
| 零 Android VPN 冲突（纯 WSS） | 支持（自建中继时） | **开箱即用，与手机代理完全兼容** |
| 多台电脑统一管理与一键切换 | 手动切换配置 | **账号下自动同步设备列表与在线状态** |
| 离线指令队列（休眠发任务，唤醒执行） | 无 | **二期上线（云端密文暂存）** |
| 远程系统推送通知（FCM / APNs） | 无 | **二期上线（任务完成 / 需人工审批时弹窗）** |

---

## 3. 整体系统架构

采用 **“轻量无状态控制面 + 多区域边缘中继数据面（Relay POPs）”** 架构，避免单点瓶颈，天然支持全球水平扩展。

```mermaid
flowchart LR
    subgraph Desktop["桌面端 (macOS / Windows / Linux)"]
        MS["host/mobile_server.py<br/>(本地 HTTP 桥接)"]
        RC["host/relay_client.py<br/>(WSS 隧道 + E2EE 加解密)"]
        MS <--> RC
    end

    subgraph Cloud["VoPort Cloud 全球中继网络"]
        CP["Control Plane (控制面)<br/>账号 / 订阅 / 设备在线路由 / 短期 Token"]
        subgraph POPs["无状态中继节点 (Relay POPs)"]
            POP_AP["亚太节点<br/>香港 / 新加坡 / 东京"]
            POP_US["北美节点<br/>美西"]
            POP_EU["欧洲节点<br/>法兰克福"]
        end
    end

    subgraph Mobile["移动端 (Android App)"]
        APP["VoPort App<br/>(LAN 优先 / Cloud 自动回退 / E2EE)"]
    end

    RC -- "1. 注册并汇报所在 POP" --> CP
    RC <-- "2. 持久 WSS 长连接 (密文)" --> POP_AP
    APP -- "3. 获取设备当前 POP 与 Token" --> CP
    APP <-- "4. 路由至同一 POP (WSS/HTTPS 密文)" --> POP_AP
    APP -. "同 Wi-Fi 时优先局域网直连" .-> MS
```

### 3.1 核心组件职责
1. **Control Plane（控制面）**：
   - 用户账号、订阅状态校验（对接支付网关 Webhook）、设备绑定列表。
   - 维护 `device_id -> current_pop_endpoint` 在线映射（带 TTL 心跳续期）。
   - 签发短有效期（如 5~15 分钟）的 `JWT / PASETO` 接入凭证给桌面端和手机端。
2. **Relay POPs（多区域数据面节点）**：
   - 纯内存转发，**无持久化业务数据、不接触明文**。
   - 桌面端启动时自动测速选择最近 POP 建立一条 WSS 长连接。
   - 手机端根据控制面下发的 POP 地址连接至同一节点；中继按 `device_id + session_id` 将密文帧双向转发。
3. **Desktop Relay Client（`host/relay_client.py`）**：
   - 与 `host/mobile_server.py` 解耦，作为本地回环代理运行：收到中继密文帧 -> 本地 E2EE 解密 -> 转发至本机 `127.0.0.1:<port>` -> 响应加密回传。
   - 严格遵循 `AGENTS.md` 规范：内置断线指数退避重连、连接锁防并发风暴、退出时干净回收资源。
4. **Mobile Multi-Transport Layer（Android 端）**：
   - 封装统一的连接适配层（`TransportAdapter`），上层业务与 4 套皮肤 UI 无需关心底层走的是 LAN、Tailscale 还是 Cloud Relay。

---

## 4. 协议与端到端加密（E2EE）设计

为了赢得全球开发者对云中继的绝对信任，**零知识中继（Zero-Knowledge Relay）** 是核心红线。

### 4.1 密钥配对流程（兼容现有 `host/pairing.py`）
1. 桌面端首次启用云连接时，在本地生成设备长期密钥对（`X25519` 或基于 256-bit 随机 `pairing_secret`），私钥仅保存在本机安全存储（macOS Keychain / Windows DPAPI / 权限受限配置文件），**永不上传云端**。
2. 桌面端生成配对二维码，包含：`device_id`、`relay_control_url`、桌面端公钥 `pub_desktop`（或一次性配对密钥）及指纹摘要。
3. 手机端扫码后，在本地生成手机端密钥对 `pub_mobile / priv_mobile`，完成密钥交换并通过 `HKDF-SHA256` 派生双向对称会话密钥 `K_c2d`（手机→电脑）和 `K_d2c`（电脑→手机）。
4. 后续每次重连可做前向安全（Forward Secrecy）的临时密钥协商（Ephemeral X25519），确保即便历史密文被截获也无法回溯解密。

### 4.2 密文帧封装（HTTP-over-WSS，阶段一）
阶段一为了最小化对现有 `host/mobile_server.py` 和 Android 端的改动，采用 **HTTP-over-WSS 透明隧道帧**：

```json
{
  "v": 1,
  "type": "req | res | ping | event",
  "req_id": "uuid-v4",
  "device_id": "dev_xxxx",
  "nonce": "base64(12-byte-nonce)",
  "ciphertext": "base64(AES-256-GCM / XChaCha20-Poly1305 encrypted payload)"
}
```
- **明文头部**：仅包含中继路由所需的最小字段（`v`、`type`、`req_id`、`device_id`）。
- **加密载荷（`ciphertext` 解密后）**：包含完整的 HTTP Method、Path（如 `/api/health`、`/api/send`、`/api/asr`）、Headers、Body（文本或二进制分片）及状态码。
- **大载荷分片**：语音 WAV/PCM 或图片上传按固定块（如 64KB）分片流式传输，避免单个 WebSocket 帧过大导致阻塞。

### 4.3 长连接事件推送（阶段二优化）
阶段一跑通后，逐步将手机端对桌面端的高频 HTTP 轮询（会话状态、额度、流式回复）替换为中继上的 `type: "event"` 主动推送通道：
- 桌面端状态变更时主动向 WSS 推送增量事件；
- 手机端无需每秒轮询，显著降低手机耗电与中继服务器 QPS。

---

## 5. 技术栈选型、全球部署与成本测算

### 5.1 推荐技术栈
- **Relay 数据面（`voport-relay`）**：**Go**（或 Rust）。推荐 Go：单静态二进制、极低内存占用（单机 2C4G 可轻松承载上万 WSS 长连接）、编译部署极其简单、生态成熟（`nhooyr.io/websocket` 或 `gorilla/websocket`）。
- **Control Plane（`voport-cloud-api`）**：Go 或 TypeScript（Cloudflare Workers / Fly.io）+ PostgreSQL + Redis（在线路由表）。
- **桌面端隧道客户端（`host/relay_client.py`）**：直接内置在 Python 桌面端（基于 `websockets` / `cryptography`），避免打包 `frpc` 等第三方二进制触发 Windows Defender 杀软误报。
- **全球收款与订阅**：**Lemon Squeezy** 或 **Paddle**（MoR 模式，自动处理全球 VAT/消费税，支持信用卡/PayPal；国内用户可补充支付宝/微信渠道）。

### 5.2 起步部署与成本估算
- **起步节点配置（覆盖全球主流开发者）**：
  - 亚太（香港 / 新加坡轻量云，兼顾国内直连与东南亚，免备案）：~$10~20 / 月
  - 北美（美西，Fly.io / Vultr / Hetzner）：~$5~10 / 月
  - 欧洲（法兰克福，Hetzner / Fly.io）：~$5~10 / 月
  - 控制面与数据库（Supabase / Fly Postgres / Cloudflare）：~$0~25 / 月
  - **初期固定总成本**：约 **$25 ~ $65 / 月**。
- **单用户边际成本**：
  - VoPort AI 传输以文本 JSON、少量语音和截图为主，重度用户月均流量约 `100MB ~ 500MB`。
  - 按公有云带宽成本折算，**单用户月成本 < $0.05**。
- **定价参考**：
  - 个人 Pro 订阅：**$3.9 ~ $4.9 / 月**（年付约 $39 / 年），国内区可对应 ¥19 ~ ¥29 / 月。不到 20 个付费用户即可覆盖初期全球多节点基础成本。

---

## 6. 分阶段开发路线图（Milestones）

### Milestone 0：协议定稿与仓库拆分（预计 3~5 天）
- [ ] 在 `protocol-schema/` 下沉淀中继协议规范文档（握手、心跳、HTTP-over-WSS 帧、E2EE 加密规范与测试向量）。
- [ ] 明确仓库与开源边界：
  - 主仓库（AGPL-3.0）：`host/relay_client.py`、基础单节点开源 `relay-server`、Android 端多通道传输层。
  - 独立商业云仓（Private）：`voport-cloud`（多节点调度控制面、用户账号系统、订阅计费与支付 Webhook、管理后台与监控）。

### Milestone 1：单节点加密中继 MVP 跑通（预计 1~2 周）
- [ ] **Relay 服务端**：用 Go 实现最小可用单节点中继（支持 WSS 接入、Token 校验、`device_id` 路由转发、心跳与超时清理）。
- [ ] **桌面端改造**：
  - 新增 `host/relay_client.py`，支持连接到指定中继并将密文请求转发至本地 `host/mobile_server.py`。
  - 扩展 `host/pairing.py`，生成包含云端配对信息与 E2EE 公钥的二维码。
  - 扩展 `host/tray_app.py`，在托盘菜单/状态中展示云中继连接状态与开关（遵循 `AGENTS.md` 冻结打包与单实例规范）。
- [ ] **Android 端改造**：
  - 抽离网络传输层，实现 `LAN Direct` / `Custom (Tailscale)` / `Cloud Relay` 三种通道及自动切换逻辑。
  - 在**全部 4 套皮肤及浅色/深色模式**下适配连接状态指示器与云配对入口。
- [ ] **验证标准**：
  - 手机关闭 Wi-Fi 仅用 4G/5G 且**开启任意代理软件（不开 Tailscale）**，扫码后 3 秒内连上家中电脑。
  - 完整跑通健康检查、会话列表读取、文本/语音发送、停止任务等核心链路。
  - 抓包验证中继端仅见密文，无任何业务明文泄漏。

### Milestone 2：VoPort Cloud 商业化控制面与全球多节点上线（预计 2~3 周）
- [ ] **控制面开发**：用户登录（GitHub / Google / Email）、设备绑定管理、多节点在线状态路由（POP 测速与就近接入）。
- [ ] **订阅与计费集成**：接入 Lemon Squeezy / Paddle（支持免费试用/基础额度、Pro 订阅、Webhook 自动生效与到期降级）。
- [ ] **全球节点部署**：上线新加坡/香港 + 美西 + 法兰克福 3 个 Relay POP 节点，配置自动 TLS 证书、Prometheus/Grafana 监控与断连告警。
- [ ] **打包态全平台验证**：在 macOS `.app`/DMG、Windows `.exe` 与 Android 正式 APK 上按“全新陌生用户”流程实测注册 -> 扫码 -> 远程操控全链路。

### Milestone 3：体验跃迁 —— 推送化与 Cloud 专属增值能力（预计 2~4 周）
- [ ] **轮询改推送**：桌面端与手机端通过中继 WSS 传输增量状态事件，替代公网高频 HTTP 轮询。
- [ ] **系统级远程推送（Push Notification）**：接入 FCM（及未来 APNs），当长耗时 Agent 任务完成或触发高风险操作审批时，向锁屏手机发送通知（通知正文不含敏感代码，仅发唤醒提示，点开后 E2EE 拉取详情）。
- [ ] **离线指令队列**：电脑离线/休眠时，手机发送的加密指令在中继暂存（带过期时间），电脑唤醒连网后自动解密执行。
- [ ] **多设备切换**：App 内支持一键切换控制同一账号下的多台在线电脑（如家中 Mac / 公司 Windows / 云端开发机）。

### Milestone 4：规模化演进（按需触发）
- [ ] 若未来引入大文件传输/桌面画面预览或带宽成本显著上升，在 `TransportAdapter` 中增加 **P2P NAT 打洞（WebRTC DataChannel / Iroh）** 作为 Layer 1.5，打洞成功直连、失败无缝回落官方中继。

---

## 7. 关键技术风险与应对措施

| 风险项 | 影响 | 应对措施 |
| :--- | :--- | :--- |
| **国内直连海外节点丢包/限速** | 国内小白用户连接卡顿或断连 | 亚太 POP 优先选香港/新加坡优化线路（如 CN2/BGP 轻量云），并在客户端内置多节点延迟探测与自动故障转移 |
| **公网高频轮询放大服务器压力** | 中继 QPS 虚高、手机耗电 | M1 阶段在桌面端/移动端适当拉长公网轮询间隔并做状态摘要；M3 彻底升级为 WSS 增量事件推送 |
| **Windows 杀毒软件误报** | 陌生用户下载安装包被拦截 | 坚持自研轻量 WSS 客户端（Python 内置），绝不打包开源 `frpc` / `chisel` 等高误报二进制；正式发布配置代码签名 |
| **桌面端休眠 / 网络切换导致假在线** | 手机发指令长时间超时 | WSS 实施 15s 级 Ping/Pong 保活 + 服务端 45s 僵尸连接强制踢除；桌面端监听网络变化主动重连 |
| **开源信任与隐私质疑** | 开发者担心云中继窃取代码 | 协议与 E2EE 实现全部开源可审计；中继端代码明确零日志、无持久化，并在文档与官网公开安全白皮书 |

---

## 8. 近期下一步行动（Ready to Start）

当决定正式启动开发时，建议按以下顺序开启第一个迭代（Milestone 0 & 1）：
1. 评审并敲定 `protocol-schema/relay-v1.md`（帧格式、E2EE 算法选型与配对二维码格式）。
2. 在本地搭建一个最小 Go `relay-server` demo，验证 `host/relay_client.py` 转发到本地 `host/mobile_server.py` 的端到端延时与并发稳定性。
3. 规划 Android 端 `TransportAdapter` 抽象与 4 套皮肤的连接状态 UI 交互稿。
