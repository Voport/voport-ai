# VoPort AI — iOS 原生客户端（方案 B 真机直装 & 方案 C TestFlight）

本目录是 VoPort AI 的原生 iOS 壳工程（Swift + `WKWebView`，iOS 15.0+），完整复用 `android/app/src/main/assets/www/` 与 `locales/voport_i18n.json`，并在 Swift 侧实现了与 Android 一致的 `window.AiPassportNative` 桥接：
- `URLSession` 局域网 / Tailscale HTTP 代理（绕过 WebView CORS）
- `AVFoundation` 原生二维码扫码配对
- `AVAudioRecorder` 16kHz 单声道 16-bit PCM 离线语音录音与上传
- 局域网 UDP `:8769` 自动发现电脑
- `UNUserNotificationCenter` 本地通知与桌面图标未读红点
- 相册预览 / 系统文件上传、触感反馈、电量监测、沉浸看板横竖屏与防息屏

---

## 前置准备

1. 在 Mac 上从 **Mac App Store** 安装 **Xcode**（安装完成后打开一次，同意协议并等待 iOS SDK 下载完成）。
2. 如更新过前端页面或语言包，运行同步脚本（Xcode 构建阶段也会自动执行）：
   ```bash
   bash ios/sync_www.sh
   ```

---

## 方案 B：免费 Apple ID 数据线直装到自己的 iPhone（立刻可用）

1. 用数据线将 iPhone 连接到 Mac，在 iPhone 上点 **「信任此电脑」**，并在 **设置 → 隐私与安全性 → 开发者模式** 中开启 **开发者模式**（需重启一次手机）。
2. 双击打开 `ios/VoPort.xcodeproj`。
3. 在左侧点击根节点 **VoPort** → Targets 选 **VoPort** → 切到 **Signing & Capabilities**：
   - 勾选 **Automatically manage signing**；
   - **Team** 下拉选你的免费 Apple ID（没有的话点 `Add an Account…` 登录）；
   - 如提示 `Bundle Identifier` 已被占用，将 `com.voport.app` 改为你自己的唯一 ID（例如 `com.yourname.voport`）。
4. 顶部运行目标选择你的真机 iPhone，按 **⌘R**（或点左上角 ▶）编译并自动安装到手机。
5. 首次打开若提示「未受信任的开发者」，前往 iPhone **设置 → 通用 → VPN 与设备管理**，点你的 Apple ID 并选择 **「信任」** 即可。

> 注：免费个人 Apple ID 签名的 App 有效期为 **7 天**，到期后重新连线按一次 **⌘R** 即可续签（数据不会丢失）。

---

## 方案 C：上传 TestFlight 内测（90 天有效，免数据线，后续直接提审 App Store）

1. 确保你已加入 **Apple Developer Program（\$99/年）**，并在 **App Store Connect** 新建一个 App（Bundle ID 与 Xcode 里保持一致）。
2. 在 Xcode **Signing & Capabilities** 中将 **Team** 切换为你的付费开发者 Team。
3. 顶部运行目标选择 **Any iOS Device (arm64)**。
4. 菜单栏点击 **Product → Archive**，等待归档完成弹出 Organizer 窗口。
5. 点击 **Distribute App → TestFlight & App Store → Upload**（`Info.plist` 已配置 `ITSAppUsesNonExemptEncryption = false`，免出口合规弹窗）。
6. 约 5–10 分钟处理完成后，在 iPhone 上安装 Apple 官方 **TestFlight** App，即可直接下载安装 VoPort AI（单次构建有效期 **90 天**，支持添加外部测试员，后续可直接提交 App Store 审核上架）。
