# VoPort Dual Licensing, Open Core & Trademark Policy / 商业双许可、Open Core 边界与商标声明

VoPort（VoPort AI）采用 **GNU AGPL-3.0** 与 **商业授权（Commercial License）** 双许可模式（Dual Licensing），并遵循 **Open Core + Official Cloud** 产品演进策略。

---

## 1. 开源许可（GNU AGPL-3.0）

个人学习、研究、自用以及完全遵守 **GNU Affero General Public License v3.0（AGPL-3.0）** 的开源项目，可以免费使用、修改和分发 VoPort 的源代码与构建产物，完整条款请参见 [LICENSE](LICENSE)。

依据 AGPL-3.0 条款，在以下情形下，您必须同样以 **AGPL-3.0** 完整公开您的全部衍生/集成作品源代码，并保留原始版权声明与 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)：
- 修改 VoPort 源代码并对外分发（包括重新打包移动端、桌面端或服务端）；
- 将 VoPort 集成到其他软件产品中对外发布；
- 基于 VoPort（或其修改版本）通过网络向用户提供服务（包括托管中继服务或 SaaS）。

---

## 2. Open Core 开源边界与 VoPort Cloud

为兼顾全球开发者的完全自主可控与普通用户的开箱即用体验，VoPort 明确划分以下开源与商业云边界：

- **开源主仓库（GNU AGPL-3.0，永久开源免费）**：
  - 桌面伴侣与桥接服务（`host/`，含局域网直连、USB 直连、Tailscale/自定义地址直连、离线语音转写、Per-Agent 适配器与打包脚本）；
  - 移动端客户端（`android/`）与硬件终端固件（`firmware/`）；
  - 开放的中继与端到端加密（E2EE）协议规范（`protocol-schema/`）、客户端加密中继隧道实现，以及供开发者自托管的单节点基础开源中继服务端。
- **官方商业云服务与闭源扩展（VoPort Cloud，专有许可 / 订阅制）**：
  - 独立商业云仓（`voport-cloud`，不属本开源仓库授权范围）：包含全球多区域边缘节点调度控制面、用户账号与多设备云端同步、订阅计费与支付集成、离线指令暂存队列、系统级远程推送（FCM / APNs）以及企业运维监控后台。
  - 官方云服务始终坚持**零知识端到端加密（Zero-Knowledge E2EE）**，用户仍可随时免费使用局域网、Tailscale 或自建中继，完全不受锁定。

---

## 3. 商业授权（Commercial License）

如果您或您的企业希望在**不受 AGPL-3.0 开源传染条款约束**的前提下使用 VoPort，例如：
- 将 VoPort 集成到闭源商业软件、硬件设备或内部商业发行套件中；
- 对 VoPort 进行二次封装、品牌定制（白标 / OEM）或商业售卖；
- 以商业 SaaS / 托管中继服务形式对外提供服务且不希望公开全部业务代码；

则必须事先从 VoPort 著作权人处获取书面**商业授权（Commercial License）**。

---

## 4. 商标与品牌保护条款（Trademark & Brand Policy）

**GNU AGPL-3.0 仅授予源代码与软件分发许可，不授予任何商标、商号或官方品牌资产的使用权。**

- **保留权利**：`VoPort`、`VoPort AI` 名称、官方 Logo、应用图标及官方视觉识别资产均归 VoPort 项目著作权人所有，保留一切权利。
- **允许的合理使用**：您可以真实陈述您的项目“基于 VoPort（Based on VoPort）”或“兼容 VoPort 协议（Compatible with VoPort）”，用于学习、讨论、评测或社区分享。
- **禁止的混淆行为**：
  - 未经书面授权，不得将修改后的客户端、安装包或第三方托管中继服务以 `VoPort` / `VoPort AI` 官方名义发布，或沿用官方应用图标/包名误导用户以为其属于官方版本；
  - 社区 Fork 若进行二次编译或对外分发，须更换独立名称与图标，并在显著位置注明“非官方修改版（Unofficial Fork）”。

---

## 5. 如何获取商业授权 / Contact for Commercial Licensing

如需咨询商业授权、企业定制、OEM 合作或品牌使用许可，请通过 GitHub 仓库主页标注的官方联系方式或提交商务咨询 Issue 与 VoPort 项目维护者联系。

---

## English Summary

VoPort (VoPort AI) is dual-licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** and a **Commercial License**, following an **Open Core + Official Cloud** model:

1. **Open Source (AGPL-3.0):** Free to use, modify, and redistribute under [LICENSE](LICENSE). Any modified version, integrated product, or network/hosted service built on VoPort must release its full corresponding source code under AGPL-3.0 and retain [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
2. **Open Core Boundary:** The desktop host, mobile client, firmware, open E2EE/relay protocol specs, and basic self-hosted single-node relay belong to the AGPL-3.0 open-source repository. Multi-region cloud orchestration, user accounts, billing, push notifications, and managed cloud operations (`voport-cloud`) are proprietary official cloud services and are not licensed under AGPL-3.0.
3. **Commercial License:** Required if you wish to embed, rebrand (white-label / OEM), redistribute, or operate VoPort as part of a closed-source commercial product or service without AGPL-3.0 copyleft obligations.
4. **Trademarks:** AGPL-3.0 does not grant trademark rights. The `VoPort` / `VoPort AI` names, logos, and official app icons remain the exclusive property of the VoPort copyright holders. Modified forks or unofficial hosted services must rebrand and clearly state that they are unofficial to avoid user confusion.
