# Security Policy / 安全与漏洞披露政策

VoPort AI 是一款直接与开发者本地桌面环境及 AI 编程 Agent 交互的伴侣工具，我们将**本地隐私、零知识传输与最小权限原则**视为最高安全红线。

---

## 1. 安全架构与隐私承诺（Security & Privacy Guarantees）

1. **本地优先与零云端语音（Local-First & Offline ASR）**
   - 离线语音识别（SenseVoiceSmall + Silero VAD / whisper.cpp）100% 在用户本机运行，音频数据不上传任何第三方或官方服务器，临时音频即转即删。
2. **本机配对隔离与访问令牌（Pairing & Auth）**
   - 配对页 `/pair` 与令牌管理接口（`/api/pair-info`、`/api/pair-rotate`、`/api/pair-disable`）严格限制仅允许本机回环地址（`127.0.0.1` / `::1`）访问，拒绝任何外部来源及带 `X-Forwarded-For` 的代理请求。
   - 桌面服务默认开启持久化访问令牌（`--auto-token`），支持随时一键轮换。
3. **零知识端到端加密云中继（VoPort Cloud E2EE，规划中）**
   - 未来官方云中继（VoPort Cloud）采用设备端配对密钥派生会话密钥（`X25519` + `HKDF-SHA256` + `AES-256-GCM` / `XChaCha20-Poly1305`），私钥仅存本机安全存储、永不上传云端；中继节点仅作内存盲转发，不接触、不记录、不持久化任何明文对话、语音或代码。

---

## 2. 支持维护的版本（Supported Versions）

仅对当前最新主干版本及最新正式 Release 提供安全修复：

| 版本 | 是否提供安全支持 |
| :--- | :---: |
| 最新正式 Release（`v1.3.x` 及以上） | ✅ 支持 |
| 历史旧版本 | ❌ 建议升级至最新版 |

---

## 3. 如何私密上报安全漏洞（Reporting a Vulnerability）

**请勿在公开 GitHub Issue、Pull Request 或社区讨论区直接披露尚未修复的安全漏洞。**

如发现任何安全隐患（例如：身份认证绕过、本地回环隔离失效、路径穿越、命令注入、E2EE 实现缺陷或敏感信息泄漏），请通过以下私密渠道联系维护者：

1. **首选方式**：在 GitHub 仓库主页点击 **Security → Advisories → Report a vulnerability** 提交私密安全报告（GitHub Private Vulnerability Reporting）。
2. **报告建议包含内容**：
   - 漏洞类型与影响范围（桌面端 macOS/Windows/Linux、Android App 或协议层）；
   - 复现步骤、最小概念验证（PoC）及受影响版本号；
   - 如已有修复思路或补丁建议，欢迎一并附上。

### 响应与披露节奏
- **初步确认**：我们力争在收到报告后 **72 小时内** 确认收到并开始评估；
- **修复与协调披露**：确认有效后，我们将优先开发补丁、发布新版本与安全公告，并在获得报告者同意后予以致谢。

---

## English Summary

VoPort AI prioritizes **local-first privacy, strict loopback isolation, and zero-knowledge end-to-end encryption (for future VoPort Cloud relay)**.

- **Please do NOT disclose unpatched security vulnerabilities in public GitHub Issues or PRs.**
- **Private Reporting:** Use **GitHub Security Advisories** ("Security → Advisories → Report a vulnerability") on the repository homepage.
- **Response Target:** We aim to acknowledge reports within **72 hours** and coordinate a responsible disclosure timeline once a fix is released.
- **Supported Versions:** Only the latest release branch (`v1.3.x+`) receives active security updates.
