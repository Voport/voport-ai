# VoPort AI — 「战绩可查（Battle Record）」产品与算法设计文档

> **文档定位**：本文件专门沉淀「战绩可查（Battle Record）」模块的产品边界、数据真源、跨设备聚合规则、Token→金额换算公式、订阅回本算法、余额续航预测模型以及接口契约。后续任何算法调优、定价表修订或图表迭代，均须先更新本文档再改代码。

---

## 1. 模块目标与入口

- **产品定位**：面向开发者的本地优先 **AI 算力账单与个人编程战报**（对标 WakaTime / GitHub 贡献热力阵，强调成就感、回本感知与余额续航预警，零云端上传）。
- **UI 入口**：位于手机端 **Tab 1「额度（Quotas）」** 顶部同步状态栏右侧的 **「战绩可查」** 快捷入口按钮（不额外增加底部主 Tab），点击后以**独立全页视图**（`#battleRecordDrawer`，100% 铺满视口而非半高抽屉）展示完整战绩，强调**图示与大数字直观情绪价值**（不堆砌冗长文字解释），支持全 4 套皮肤（Taste / AgentPager / Impeccable / Classic）的浅色与深色模式及 6 语种。

---

## 2. 数据真源、历史回溯与公允性边界

### 2.1 数据来源（Source of Truth）
- **不仅限于手机发出的消息**：桌面端直接读取各 Agent 自己的本地历史会话日志与状态数据库（如 Codex `~/.codex/sessions/**/*.jsonl`、Antigravity `~/.gemini/antigravity/brain/**`、Claude Code / Claude Desktop、DeepSeek Harness `~/.dsh/` 等），因此在电脑桌面直接敲键盘对话的记录也会 100% 计入战绩。
- **零后台轮询 + 15 分钟按需缓存冷却**：为了避免在用户日常办公/跑任务时占用 Mac / Windows CPU 资源，桌面端**不启用任何后台定时扫描循环**；仅当用户主动打开「战绩可查」页面且距离上次聚合超过 **15 分钟（`900s`）**（或手动点右上角刷新按钮）时，才触发一次增量回溯并写入 `~/.voport/voport.db`；余额快照则零额外开销搭便车在日常额度刷新时顺手落盘。
- **跨电脑换机、数据源状态与离线缓存**：
  - 手机端打开「战绩可查」时会自动探测所有已配对电脑并并发拉取 `/api/battle-record`，把成功拉取的按天聚合快照持久化保存在本地缓存；
  - 页面顶部展示**跨设备数据源状态条**（实时标注每台已配对电脑的同步状态：`已同步`、`桌面端版本过旧需升级`、`离线使用缓存` 或 `离线`），避免任何一台电脑未并入时静默吞错；
  - 当某台旧电脑离线或关机时，手机端自动合并其最近缓存快照，战绩不会突然腰斩；
  - 若旧电脑从未安装/配对过 VoPort，则新电脑只能从新电脑本地存在的日志开始统计（零云端架构的天然边界）。
- **余额快照按变更落盘**：`record_balance_snapshots` 在内存中比对当日余额值，未变化时跳过 SQLite 磁盘写入，避免无意义的磁盘 I/O。

### 2.2 公允性、按会话增量差分与防重复
- **按会话水位增量差分记账（`session_usage_ledger`）**：各 Agent（如 Codex、Antigravity、Claude Code、Hermes）的本地日志通常记录的是**整个会话从创建至今的累计 Token 总量**。若按会话最后活跃日期整笔入账，同一个跨天长会话会在多个日期被重复累加。VoPort 通过 `session_usage_ledger` 持久化每个 `session_key` 的历史高水位（`turns / input / cached / output / total / est_value_usd`），每次同步仅将**正向增量（delta）**叠加到当日 `daily_usage_stats`，保证全生命周期总量严格守恒、零跨天重复计算。
- **版本自愈迁移（`battle_meta.schema_version = 2`）**：任意用户从旧版升级时，若检测到本地 SQLite 尚为旧版全量覆写 schema，自动清空旧版膨胀的 `daily_usage_stats`（完整保留 `daily_balance_snapshots` 余额历史）并基于本地会话日志一键无损重建。
- VoPort 为纯本地软件，不做中心化防篡改签名；`voport.db` 中的聚合表属于本地缓存，支持随时从本机原始 Agent 日志重建。

---

## 3. 跨设备账号指纹与合并规则

用户可能在多台电脑登录**同一个账号**（如两台 Mac 登录同一个 Antigravity 账号，应合并累计），也可能在不同电脑登录**不同账号**（如工作电脑和家用电脑各登一个 Codex 账号，应分开展示）：

1. **账号指纹生成（脱敏）**：
   - 若能读取到账号邮箱（当前优先解析 Codex `auth.json` JWT 中的邮箱，后续按需扩展其他提供本地账号信息的 Agent），生成脱敏指纹：`{agent}:{masked_email}`（例如 `codex:w***@corp.com`），绝不在接口传输明文凭据；
   - 若无法识别账号邮箱，则回退为 `{agent}@{host_name}`（单设备独立显示）。
2. **手机端跨设备聚合**：
   - **同指纹合并**：多个设备返回相同 `account_key` 时，按天相加 `tokens / input_tokens / output_tokens / cached_tokens / turns / value_usd`，并在副标题标注 `N 台设备`；
   - **异指纹拆分**：同一 Agent 的不同 `account_key` 独立成行，各自计算金额、Token、轮次与趋势。

---

## 4. 核心算法

### 4.1 订阅制 Token → 等价官方 API 消费金额换算（纯美元 USD）

采用模型区分定价，精细区分普通输入、缓存命中输入与输出 Token（单价单位：`USD / 1M tokens`，直接以 USD 落盘 `est_value_usd`，不经汇率往返）：

$$\text{Cost}_{\text{USD}} = \frac{T_{\text{in}} \cdot P_{\text{in}} + T_{\text{cached}} \cdot P_{\text{cached}} + T_{\text{out}} \cdot P_{\text{out}}}{10^6}$$

- **无拆分兜底**：若某条日志仅有 `total_tokens` 而无 `input/output` 拆分，按编程对话经验权重 **`75% Input（其中 50% 视作缓存命中）+ 25% Output`** 估算，界面统一带 `≈` 符号。
- **内置参考牌价表（`host/battle_record.py` `MODEL_PRICING_USD_PER_M`）**：

| 模型族匹配关键词 | Input ($/1M) | Cached Input ($/1M) | Output ($/1M) |
| --- | ---: | ---: | ---: |
| `gpt-5` / `gpt-6` / `codex` / `o3` / `o1` | 1.25 | 0.125 | 10.00 |
| `o4-mini` / `gpt-4.1-mini` / `mini` | 0.40 | 0.10 | 1.60 |
| `claude-opus` / `opus` | 15.00 | 1.50 | 75.00 |
| `claude-sonnet` / `claude` / `sonnet` | 3.00 | 0.30 | 15.00 |
| `gemini-2.5-pro` / `gemini-3` / `gemini-4` / `gemini` | 1.25 | 0.31 | 10.00 |
| `gemini-flash` / `flash` | 0.15 | 0.0375 | 0.60 |
| `deepseek-reasoner` / `r1` | 0.55 | 0.14 | 2.19 |
| `deepseek` | 0.27 | 0.07 | 1.10 |
| 默认兜底（未知模型） | 1.25 | 0.125 | 8.00 |

### 4.2 综合算力价值与订阅回本倍数（ROI）

- **总算力价值（Total Compute Value）** = `所有订阅制账号折合 API 金额` + `所有按量 API 余额账号的真实消耗金额`；
- **实际参考支出（Estimated Actual Spend）** = `订阅制账号按窗口天数折算的参考月费`（默认参考 Plus/Pro 档 `$20 / 30天`）+ `API 真实消耗（统一折算为美元 USD）`；
- **订阅净省（Net Savings）** = $\max(0,\ \text{Total Compute Value} - \text{Actual Spend})$；
- **订阅回本倍数（ROI）** = $\frac{\text{Total Compute Value}}{\text{Actual Spend}}$（当存在订阅账号且倍数 $\ge 1.1\times$ 时高亮展示「订阅回本 `X.X×`」）。

### 4.3 按量 API 余额真实消耗 & 14 天加权平滑续航预估（Runway）

针对 DeepSeek、OpenRouter、硅基流动、One API / New API 中转站以及 WorkBuddy / WorkBuddy AI 积分账户：

1. **每日余额快照（`daily_balance_snapshots`）**：
   - 每次额度刷新时，在 SQLite 记录当天该余额源的 `(first_balance, last_balance, min_balance, max_balance)`；
   - 相邻两天的净消耗为：
     $$d_t = \max(0,\ B_{t-1} - B_t)$$
   - **自动剔除充值日**：当 $B_t > B_{t-1}$（余额变大，说明用户充值或获赠），记当日净消耗为 `0`（不参与日均分母拉偏，也不产生负数消耗）。
2. **14 天加权平滑日均消耗 $\bar{c}$**：
   - 取最近 14 天内有效观测日集合 $D_{14}$：
     - 近 7 天均值 $\bar{c}_7$ 权重 `0.65`，前 7 天均值 $\bar{c}_{8..14}$ 权重 `0.35`（若仅一方有数据则取有数据的一方）；
     - 若单日样本数 $\ge 5$，对超过中位数 $3\times$ 的单日异常尖峰做上限截断（Winsorize），防止偶发死循环把续航预估拉崩。
3. **预计可用天数（Runway Days）**：
   $$\text{runway\_days} = \left\lfloor \frac{B_{\text{current}}}{\bar{c}} \right\rfloor$$
   - **状态边界**：
     - 观测天数 `< 2`：`status = "sampling"`（账号列表静默隐藏胶囊避免“后台持续计算”错觉；仅在点入该账号详情 KPI 格温和显示「待满 2 天 / Needs 2d」）；
     - $\bar{c} \le 0$：`status = "idle"`（显示「近期无消耗」）；
     - `runway_days > 90`：`status = "over_90"`（显示 `> 90 天`）；
     - `runway_days <= 5`：`status = "warn"`（琥珀色温和提醒）；
     - 其余：`status = "ok"`（显示 `预计可用 N 天`）。

---

## 5. SQLite 数据表（`~/.voport/voport.db`）

```sql
CREATE TABLE IF NOT EXISTS daily_usage_stats (
    date_str      TEXT NOT NULL,
    account_key   TEXT NOT NULL,
    agent_id      TEXT NOT NULL,
    account_label TEXT NOT NULL DEFAULT '',
    model_hint    TEXT NOT NULL DEFAULT '',
    turns         INTEGER NOT NULL DEFAULT 0,
    input_tokens  INTEGER NOT NULL DEFAULT 0,
    cached_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens  INTEGER NOT NULL DEFAULT 0,
    est_value_cny REAL NOT NULL DEFAULT 0,
    updated_at    REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (date_str, account_key)
);

CREATE TABLE IF NOT EXISTS daily_balance_snapshots (
    date_str        TEXT NOT NULL,
    account_key     TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    display_name    TEXT NOT NULL DEFAULT '',
    currency        TEXT NOT NULL DEFAULT '',
    currency_symbol TEXT NOT NULL DEFAULT '',
    balance         REAL NOT NULL DEFAULT 0,
    updated_at      REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (date_str, account_key)
);
```

---

## 6. HTTP 接口契约

- **`GET /api/battle-record?days=180&force=0`**（需标准 Token 鉴权）：
  - 返回字段：
    - `ok`: `true`
    - `host_name`: 本机主机名
    - `currency`: `"USD"`（全站统一美元计价）
    - `fx_usd_cny`: 人民币 API 折算美元参考汇率
    - `days`: 请求窗口天数（默认 `180`）
    - `daily`: 长度为 `days` 的按日数组 `[{ date, tokens, turns, value_usd, by_account: { [account_key]: { tokens, turns, value_usd } } }]`
    - `accounts`: 账号汇总数组 `[{ account_key, agent_id, name, sub, kind ("sub"|"api"), sub_fee_30d, value_30d, value_7d, tokens_30d, tokens_7d, turns_30d, turns_7d, streak, balance, currency, currency_symbol, daily_burn, runway_days, runway_status }]`
    - `agents`: 按 Agent 聚合的 Top 6 雷达数据 `[{ agent_id, name, value_30d, value_7d, tokens_30d, tokens_7d, turns_30d, turns_7d }]`
    - `generated_at`: Unix 时间戳
