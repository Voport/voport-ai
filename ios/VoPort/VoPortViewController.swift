import AVFoundation
import Photos
import UIKit
import UniformTypeIdentifiers
import UserNotifications
import WebKit

final class VoPortViewController: UIViewController, WKScriptMessageHandler, WKNavigationDelegate, UIDocumentPickerDelegate {
    private static let prefPrefix = "voport_pref_"
    private static let handlerName = "voportBridge"

    private var webView: WKWebView!
    private var statusBarIsDarkContent = false
    private var notifAuthorized = false

    // Audio recording (16kHz mono 16-bit PCM)
    private var audioRecorder: AVAudioRecorder?
    private var audioFileURL: URL?
    private var audioMeterTimer: Timer?
    private var audioStartTime: Date?

    // Document picker pending upload target
    private var pendingUploadBaseUrl = ""
    private var pendingUploadToken = ""

    // Keep-awake timer
    private var idleTimer: Timer?

    override var preferredStatusBarStyle: UIStatusBarStyle {
        return statusBarIsDarkContent ? .darkContent : .lightContent
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(red: 0.06, green: 0.09, blue: 0.07, alpha: 1.0)

        refreshNotificationAuthCache()
        setupWebView()
        setupObservers()
        loadLocalWebApp()
    }

    override func traitCollectionDidChange(_ previousTraitCollection: UITraitCollection?) {
        super.traitCollectionDidChange(previousTraitCollection)
        if previousTraitCollection?.userInterfaceStyle != traitCollection.userInterfaceStyle {
            let isDark = traitCollection.userInterfaceStyle == .dark
            evalJs("window.__vpState && (window.__vpState.isSystemDark = \(isDark ? "true" : "false")); window.onSystemThemeChanged && window.onSystemThemeChanged();")
        }
    }

    override func viewWillTransition(to size: CGSize, with coordinator: UIViewControllerTransitionCoordinator) {
        super.viewWillTransition(to: size, with: coordinator)
        let isLandscape = size.width > size.height
        coordinator.animate(alongsideTransition: nil) { [weak self] _ in
            self?.evalJs("window.onNativeOrientationChanged && window.onNativeOrientationChanged(\(isLandscape ? "true" : "false"));")
            self?.pushSafeAreaInsets()
        }
    }

    override func viewSafeAreaInsetsDidChange() {
        super.viewSafeAreaInsetsDidChange()
        pushSafeAreaInsets()
    }

    func openTab(_ tab: String) {
        evalJs("window.onNativeOpenTab && window.onNativeOpenTab(\(jsQuote(tab)));")
    }

    // MARK: - WebView Setup & JS Bridge Shim

    private func setupWebView() {
        let userContent = WKUserContentController()
        userContent.add(self, name: Self.handlerName)

        let bridgeScript = WKUserScript(
            source: buildBridgeInitScript(),
            injectionTime: .atDocumentStart,
            forMainFrameOnly: true
        )
        userContent.addUserScript(bridgeScript)

        let cfg = WKWebViewConfiguration()
        cfg.userContentController = userContent
        cfg.allowsInlineMediaPlayback = true
        cfg.preferences.setValue(true, forKey: "allowFileAccessFromFileURLs")

        let wv = WKWebView(frame: view.bounds, configuration: cfg)
        wv.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        wv.navigationDelegate = self
        wv.isOpaque = false
        wv.backgroundColor = .clear
        wv.scrollView.backgroundColor = .clear
        wv.scrollView.contentInsetAdjustmentBehavior = .never
        wv.scrollView.bounces = false
        if #available(iOS 16.4, *) {
            wv.isInspectable = true
        }
        view.addSubview(wv)
        self.webView = wv
    }

    private func loadLocalWebApp() {
        guard let wwwDir = Bundle.main.url(forResource: "www", withExtension: nil) else {
            let errHtml = "<html><body style='background:#111;color:#eee;font-family:-apple-system;padding:40px'><h2>VoPort www bundle missing</h2><p>Run <code>bash ios/sync_www.sh</code> before building in Xcode.</p></body></html>"
            webView.loadHTMLString(errHtml, baseURL: nil)
            return
        }
        let indexURL = wwwDir.appendingPathComponent("index.html")
        webView.loadFileURL(indexURL, allowingReadAccessTo: wwwDir)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.cancel)
            return
        }
        if url.isFileURL, let wwwDir = Bundle.main.url(forResource: "www", withExtension: nil) {
            let target = url.standardizedFileURL.path
            let base = wwwDir.standardizedFileURL.path
            if target == base || target.hasPrefix(base + "/") {
                decisionHandler(.allow)
                return
            }
            decisionHandler(.cancel)
            return
        }
        if let scheme = url.scheme?.lowercased(), (scheme == "http" || scheme == "https"), navigationAction.navigationType == .linkActivated {
            UIApplication.shared.open(url)
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        pushSafeAreaInsets()
        pushBatteryState()
    }

    private func buildBridgeInitScript() -> String {
        let prefsJson = serializeAllPrefs()
        let isDark = traitCollection.userInterfaceStyle == .dark ? "true" : "false"
        let localeStr = Locale.preferredLanguages.first ?? Locale.current.identifier
        let mediaGranted = currentMediaAuthorized() ? "true" : "false"
        let notifGranted = notifAuthorized ? "true" : "false"
        let batteryJson = currentBatteryJson()

        return """
        (function() {
          const prefs = \(prefsJson);
          window.__vpState = {
            isSystemDark: \(isDark),
            systemLocale: \(jsQuote(localeStr)),
            hasMediaPermission: \(mediaGranted),
            hasNotificationPermission: \(notifGranted),
            batteryJson: \(jsQuote(batteryJson)),
            appIconChoice: "cerulean"
          };
          function post(cmd, payload) {
            try {
              window.webkit.messageHandlers.\(Self.handlerName).postMessage({ cmd: cmd, payload: payload || {} });
            } catch (e) {}
          }
          const bridge = {
            isSystemDark: function() { return !!window.__vpState.isSystemDark; },
            getSystemLocale: function() { return String(window.__vpState.systemLocale || "en"); },
            setSystemBars: function(isDark) { post("setSystemBars", { isDark: !!isDark }); },
            setSystemBarsWithBg: function(isDark, bgHex) { post("setSystemBarsWithBg", { isDark: !!isDark, bgHex: String(bgHex || "") }); },
            getPref: function(key, fallback) {
              var k = String(key || "");
              return Object.prototype.hasOwnProperty.call(prefs, k) ? String(prefs[k]) : (fallback === undefined ? "" : String(fallback));
            },
            setPref: function(key, value) {
              var k = String(key || "");
              var v = value === undefined || value === null ? "" : String(value);
              prefs[k] = v;
              post("setPref", { key: k, value: v });
            },
            haptic: function(kind) { post("haptic", { kind: String(kind || "click") }); },
            httpRequest: function(id, method, url, bodyJson, timeoutMs) {
              post("httpRequest", { id: String(id), method: String(method || "GET"), url: String(url || ""), bodyJson: String(bodyJson || ""), timeoutMs: Number(timeoutMs || 8000), token: "" });
            },
            httpRequestWithToken: function(id, method, url, bodyJson, timeoutMs, token) {
              post("httpRequest", { id: String(id), method: String(method || "GET"), url: String(url || ""), bodyJson: String(bodyJson || ""), timeoutMs: Number(timeoutMs || 8000), token: String(token || "") });
            },
            startQrScan: function() { post("startQrScan"); },
            discoverLan: function(port, timeoutMs) { post("discoverLan", { port: Number(port || 8769), timeoutMs: Number(timeoutMs || 1500) }); },
            startAudioCapture: function() { post("startAudioCapture"); return true; },
            cancelAudioCapture: function() { post("cancelAudioCapture"); },
            stopAudioAndUpload: function(url) { post("stopAudioAndUpload", { url: String(url || ""), token: "" }); },
            stopAudioAndUploadWithToken: function(url, token) { post("stopAudioAndUpload", { url: String(url || ""), token: String(token || "") }); },
            setDeskMode: function(enabled, orientationMode) { post("setDeskMode", { enabled: !!enabled, orientationMode: String(orientationMode || "auto") }); },
            setScreenTimeoutPolicy: function(mode, minutes) { post("setScreenTimeoutPolicy", { mode: String(mode || "system"), minutes: Number(minutes || 5) }); },
            playSoundCue: function(pack, cue) { post("playSoundCue", { pack: String(pack || ""), cue: String(cue || "") }); },
            hasMediaPermission: function() { return !!window.__vpState.hasMediaPermission; },
            requestMediaPermission: function() { post("requestMediaPermission"); },
            hasNotificationPermission: function() { return !!window.__vpState.hasNotificationPermission; },
            requestNotificationPermission: function() { post("requestNotificationPermission"); },
            openNotificationSettings: function() { post("openNotificationSettings"); },
            setUnreadBadgeCount: function(count) { post("setUnreadBadgeCount", { count: Number(count || 0) }); },
            showTaskNotification: function(kind, title, body, sessionId) {
              post("showTaskNotification", { kind: String(kind || ""), title: String(title || ""), body: String(body || ""), sessionId: String(sessionId || "") });
            },
            listRecentPhotos: function(limit) { post("listRecentPhotos", { limit: Number(limit || 24) }); },
            uploadContentUri: function(reqId, baseUrl, token, uriStr, fileName, thumb) {
              post("uploadContentUri", { reqId: String(reqId), baseUrl: String(baseUrl || ""), token: String(token || ""), uriStr: String(uriStr || ""), fileName: String(fileName || ""), thumb: String(thumb || "") });
            },
            pickSystemFile: function(baseUrl, token) { post("pickSystemFile", { baseUrl: String(baseUrl || ""), token: String(token || "") }); },
            getAppIconChoice: function() { return String(window.__vpState.appIconChoice || "cerulean"); },
            setAppIconChoice: function(choice) { window.__vpState.appIconChoice = String(choice || "cerulean"); return true; },
            getBatteryInfo: function() { return String(window.__vpState.batteryJson || '{"level":-1,"charging":false}'); },
            openExternalUrl: function(url) { post("openExternalUrl", { url: String(url || "") }); },
            copyToClipboard: function(text) { post("copyToClipboard", { text: String(text || "") }); }
          };
          window.NativeBridge = bridge;
          window.AiPassportNative = bridge;
        })();
        """
    }

    // MARK: - Observers (Keyboard, Battery, Safe Area)

    private func setupObservers() {
        NotificationCenter.default.addObserver(self, selector: #selector(onBatteryChanged), name: UIDevice.batteryLevelDidChangeNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(onBatteryChanged), name: UIDevice.batteryStateDidChangeNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(onKeyboardChange(_:)), name: UIResponder.keyboardWillChangeFrameNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(onKeyboardHide), name: UIResponder.keyboardWillHideNotification, object: nil)
    }

    @objc private func onBatteryChanged() {
        pushBatteryState()
    }

    private func pushBatteryState() {
        let json = currentBatteryJson()
        evalJs("window.__vpState && (window.__vpState.batteryJson = \(jsQuote(json)));")
    }

    private func currentBatteryJson() -> String {
        let raw = UIDevice.current.batteryLevel
        let pct = raw >= 0 ? Int(round(raw * 100)) : -1
        let st = UIDevice.current.batteryState
        let charging = (st == .charging || st == .full)
        return "{\"level\":\(pct),\"charging\":\(charging ? "true" : "false")}"
    }

    private var currentImeBottom: Int = 0

    @objc private func onKeyboardChange(_ note: Notification) {
        guard let rect = note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect else { return }
        let overlap = max(0, view.bounds.height - rect.origin.y)
        currentImeBottom = Int(round(overlap))
        pushSafeAreaInsets()
    }

    @objc private func onKeyboardHide() {
        currentImeBottom = 0
        pushSafeAreaInsets()
    }

    private func pushSafeAreaInsets() {
        let top = Int(round(view.safeAreaInsets.top))
        let bottom = Int(round(view.safeAreaInsets.bottom))
        evalJs("window.onNativeInsets && window.onNativeInsets(\(top),\(bottom),\(currentImeBottom));")
    }

    // MARK: - Message Dispatcher

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == Self.handlerName,
              message.frameInfo.isMainFrame,
              message.frameInfo.request.url?.isFileURL == true,
              let dict = message.body as? [String: Any],
              let cmd = dict["cmd"] as? String
        else { return }
        let payload = dict["payload"] as? [String: Any] ?? [:]

        switch cmd {
        case "setPref":
            if let k = payload["key"] as? String, let v = payload["value"] as? String {
                UserDefaults.standard.set(v, forKey: Self.prefPrefix + k)
            }
        case "setSystemBars", "setSystemBarsWithBg":
            let isDark = (payload["isDark"] as? Bool) ?? false
            statusBarIsDarkContent = !isDark
            if let hex = payload["bgHex"] as? String, let color = UIColor(hexString: hex) {
                view.backgroundColor = color
            }
            setNeedsStatusBarAppearanceUpdate()
        case "haptic":
            triggerHaptic(payload["kind"] as? String ?? "click")
        case "httpRequest":
            handleHttpRequest(payload)
        case "startQrScan":
            presentQrScanner()
        case "discoverLan":
            let port = (payload["port"] as? Int) ?? 8769
            let timeoutMs = (payload["timeoutMs"] as? Int) ?? 1500
            discoverLan(port: port, timeoutMs: timeoutMs)
        case "startAudioCapture":
            startAudioCapture()
        case "cancelAudioCapture":
            cancelAudioCapture()
        case "stopAudioAndUpload":
            let url = payload["url"] as? String ?? ""
            let token = payload["token"] as? String ?? ""
            stopAudioAndUpload(urlStr: url, token: token)
        case "setDeskMode":
            let enabled = (payload["enabled"] as? Bool) ?? false
            let orient = (payload["orientationMode"] as? String) ?? "auto"
            applyDeskMode(enabled: enabled, orientationMode: orient)
        case "setScreenTimeoutPolicy":
            let mode = (payload["mode"] as? String) ?? "system"
            let mins = (payload["minutes"] as? Int) ?? 5
            applyScreenTimeoutPolicy(mode: mode, minutes: mins)
        case "requestMediaPermission":
            requestMediaPermission()
        case "requestNotificationPermission":
            requestNotificationPermission()
        case "openNotificationSettings":
            if let url = URL(string: UIApplication.openSettingsURLString) {
                UIApplication.shared.open(url)
            }
        case "setUnreadBadgeCount":
            let count = max(0, (payload["count"] as? Int) ?? 0)
            DispatchQueue.main.async {
                UIApplication.shared.applicationIconBadgeNumber = count
            }
        case "showTaskNotification":
            showLocalNotification(
                title: payload["title"] as? String ?? "VoPort AI",
                body: payload["body"] as? String ?? "",
                sessionId: payload["sessionId"] as? String ?? UUID().uuidString
            )
        case "listRecentPhotos":
            let limit = (payload["limit"] as? Int) ?? 24
            listRecentPhotos(limit: limit)
        case "uploadContentUri":
            uploadPhotoAsset(payload)
        case "pickSystemFile":
            pendingUploadBaseUrl = payload["baseUrl"] as? String ?? ""
            pendingUploadToken = payload["token"] as? String ?? ""
            presentDocumentPicker()
        case "openExternalUrl":
            if let raw = (payload["url"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines),
               let url = URL(string: raw),
               let scheme = url.scheme?.lowercased(),
               (scheme == "http" || scheme == "https") {
                DispatchQueue.main.async {
                    UIApplication.shared.open(url)
                }
            }
        case "copyToClipboard":
            if let text = payload["text"] as? String {
                DispatchQueue.main.async {
                    UIPasteboard.general.string = text
                }
            }
        default:
            break
        }
    }

    // MARK: - HTTP Proxy

    private func handleHttpRequest(_ p: [String: Any]) {
        let id = p["id"] as? String ?? ""
        let method = p["method"] as? String ?? "GET"
        let urlStr = p["url"] as? String ?? ""
        let bodyJson = p["bodyJson"] as? String ?? ""
        let timeoutMs = max(1000, min(60000, (p["timeoutMs"] as? Int) ?? 8000))
        let token = p["token"] as? String ?? ""

        guard let url = URL(string: urlStr) else {
            evalJs("window.onNativeHttpResult && window.onNativeHttpResult(\(jsQuote(id)),false,0,\"\",\"Invalid URL\");")
            return
        }

        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: Double(timeoutMs) / 1000.0)
        req.httpMethod = method
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if !token.isEmpty {
            req.setValue(token, forHTTPHeaderField: "X-VoPort-Token")
        }
        let cidKey = Self.prefPrefix + "voport_client_id"
        let cid: String
        if let existing = UserDefaults.standard.string(forKey: cidKey), !existing.isEmpty {
            cid = existing
        } else {
            cid = "ios_" + UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16)
            UserDefaults.standard.set(cid, forKey: cidKey)
        }
        req.setValue(cid, forHTTPHeaderField: "X-VoPort-Client-Id")
        if let encodedName = UIDevice.current.name.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) {
            req.setValue(encodedName, forHTTPHeaderField: "X-VoPort-Client-Name")
        }
        if !bodyJson.isEmpty {
            req.httpBody = bodyJson.data(using: .utf8)
            req.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
        }

        URLSession.shared.dataTask(with: req) { [weak self] data, resp, err in
            guard let self = self else { return }
            if let err = err {
                self.evalJs("window.onNativeHttpResult && window.onNativeHttpResult(\(self.jsQuote(id)),false,0,\"\",\(self.jsQuote(err.localizedDescription)));")
                return
            }
            let status = (resp as? HTTPURLResponse)?.statusCode ?? 0
            let ok = (200..<300).contains(status)
            let body = data.flatMap { String(data: $0, encoding: .utf8) } ?? ""
            self.evalJs("window.onNativeHttpResult && window.onNativeHttpResult(\(self.jsQuote(id)),\(ok ? "true" : "false"),\(status),\(self.jsQuote(body)),\"\");")
        }.resume()
    }

    // MARK: - QR Scanner

    private func presentQrScanner() {
        AVCaptureDevice.requestAccess(for: .video) { [weak self] granted in
            DispatchQueue.main.async {
                guard let self = self else { return }
                guard granted else {
                    self.evalJs("window.onNativeQrError && window.onNativeQrError(\"Camera permission denied\");")
                    return
                }
                let scanner = QRScannerViewController()
                scanner.modalPresentationStyle = .fullScreen
                scanner.onResult = { [weak self] raw in
                    guard let self = self else { return }
                    if let data = try? JSONSerialization.data(withJSONObject: ["raw": raw]),
                       let json = String(data: data, encoding: .utf8) {
                        self.evalJs("window.onNativeQrResult && window.onNativeQrResult(\(self.jsQuote(json)));")
                    }
                }
                scanner.onError = { [weak self] msg in
                    guard let self = self else { return }
                    self.evalJs("window.onNativeQrError && window.onNativeQrError(\(self.jsQuote(msg)));")
                }
                self.present(scanner, animated: true)
            }
        }
    }

    // MARK: - LAN UDP Discovery

    private func discoverLan(port: Int, timeoutMs: Int) {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            var results: [[String: Any]] = []
            var seen = Set<String>()

            let fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP)
            if fd >= 0 {
                defer { close(fd) }
                var broadcast: Int32 = 1
                setsockopt(fd, SOL_SOCKET, SO_BROADCAST, &broadcast, socklen_t(MemoryLayout<Int32>.size))

                var tv = timeval(tv_sec: 0, tv_usec: 250_000)
                setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))

                var addr = sockaddr_in()
                addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
                addr.sin_family = sa_family_t(AF_INET)
                addr.sin_port = in_port_t(UInt16(port).bigEndian)
                addr.sin_addr = in_addr(s_addr: INADDR_BROADCAST)

                let probe = "VOPORT_DISCOVER_V1"
                probe.withCString { ptr in
                    withUnsafePointer(to: &addr) { aPtr in
                        aPtr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                            _ = sendto(fd, ptr, strlen(ptr), 0, sa, socklen_t(MemoryLayout<sockaddr_in>.size))
                        }
                    }
                }

                let deadline = Date().addingTimeInterval(Double(max(500, min(4000, timeoutMs))) / 1000.0)
                var buf = [UInt8](repeating: 0, count: 2048)
                while Date() < deadline {
                    var src = sockaddr_in()
                    var srcLen = socklen_t(MemoryLayout<sockaddr_in>.size)
                    let n = withUnsafeMutablePointer(to: &src) { sPtr in
                        sPtr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                            recvfrom(fd, &buf, buf.count, 0, sa, &srcLen)
                        }
                    }
                    if n <= 0 { continue }
                    let data = Data(buf[0..<n])
                    if var obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] {
                        var ipBuf = [CChar](repeating: 0, count: Int(INET_ADDRSTRLEN))
                        var inAddr = src.sin_addr
                        inet_ntop(AF_INET, &inAddr, &ipBuf, socklen_t(INET_ADDRSTRLEN))
                        let ip = String(cString: ipBuf)
                        let httpPort = (obj["http_port"] as? Int) ?? 8768
                        let key = "\(ip):\(httpPort)"
                        if !seen.contains(key) {
                            seen.insert(key)
                            obj["host"] = key
                            results.append(obj)
                        }
                    }
                }
            }

            let json = (try? JSONSerialization.data(withJSONObject: results)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
            self?.evalJs("window.onNativeDiscoverResult && window.onNativeDiscoverResult(\(self?.jsQuote(json) ?? "\"[]\""));")
        }
    }

    // MARK: - 16kHz Mono PCM Voice Capture

    private func startAudioCapture() {
        let session = AVAudioSession.sharedInstance()
        session.requestRecordPermission { [weak self] granted in
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.evalJs("window.onAudioPermissionResult && window.onAudioPermissionResult(\(granted ? "true" : "false"));")
                guard granted else { return }
                do {
                    try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetooth])
                    try session.setActive(true)
                    let url = FileManager.default.temporaryDirectory.appendingPathComponent("voport_rec_\(UUID().uuidString).wav")
                    let settings: [String: Any] = [
                        AVFormatIDKey: Int(kAudioFormatLinearPCM),
                        AVSampleRateKey: 16000.0,
                        AVNumberOfChannelsKey: 1,
                        AVLinearPCMBitDepthKey: 16,
                        AVLinearPCMIsBigEndianKey: false,
                        AVLinearPCMIsFloatKey: false,
                    ]
                    let rec = try AVAudioRecorder(url: url, settings: settings)
                    rec.isMeteringEnabled = true
                    rec.record(forDuration: 180.0)
                    self.audioRecorder = rec
                    self.audioFileURL = url
                    self.audioStartTime = Date()
                    self.audioMeterTimer?.invalidate()
                    self.audioMeterTimer = Timer.scheduledTimer(withTimeInterval: 0.08, repeats: true) { [weak self] _ in
                        guard let self = self, let r = self.audioRecorder, r.isRecording else { return }
                        r.updateMeters()
                        let power = r.averagePower(forChannel: 0) // -160..0 dB
                        let norm = max(0.0, min(1.0, Double((power + 50.0) / 50.0)))
                        let elapsed = Int(Date().timeIntervalSince(self.audioStartTime ?? Date()) * 1000)
                        self.evalJs("window.onAudioLevel && window.onAudioLevel(\(String(format: "%.3f", norm)),\(elapsed));")
                    }
                } catch {
                    self.evalJs("window.onAudioUploadComplete && window.onAudioUploadComplete(false,0,\"\",\(self.jsQuote(error.localizedDescription)));")
                }
            }
        }
    }

    private func cancelAudioCapture() {
        audioMeterTimer?.invalidate()
        audioMeterTimer = nil
        audioRecorder?.stop()
        audioRecorder = nil
        if let u = audioFileURL {
            try? FileManager.default.removeItem(at: u)
        }
        audioFileURL = nil
    }

    private func stopAudioAndUpload(urlStr: String, token: String) {
        audioMeterTimer?.invalidate()
        audioMeterTimer = nil
        audioRecorder?.stop()
        audioRecorder = nil
        guard let fileURL = audioFileURL else {
            evalJs("window.onAudioUploadComplete && window.onAudioUploadComplete(false,0,\"\",\"No recording data\");")
            return
        }
        audioFileURL = nil

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            defer { try? FileManager.default.removeItem(at: fileURL) }
            guard let self = self else { return }
            guard let rawWav = try? Data(contentsOf: fileURL), rawWav.count > 44, let url = URL(string: urlStr) else {
                self.evalJs("window.onAudioUploadComplete && window.onAudioUploadComplete(false,0,\"\",\"Audio too short\");")
                return
            }
            // Strip 44-byte WAV header -> raw 16kHz 16-bit mono PCM expected by host/mobile_server.py
            let pcm = rawWav.subdata(in: 44..<rawWav.count)
            var req = URLRequest(url: url, timeoutInterval: 45.0)
            req.httpMethod = "POST"
            req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
            if !token.isEmpty {
                req.setValue(token, forHTTPHeaderField: "X-VoPort-Token")
            }
            req.httpBody = pcm
            URLSession.shared.dataTask(with: req) { data, resp, err in
                if let err = err {
                    self.evalJs("window.onAudioUploadComplete && window.onAudioUploadComplete(false,0,\"\",\(self.jsQuote(err.localizedDescription)));")
                    return
                }
                let status = (resp as? HTTPURLResponse)?.statusCode ?? 0
                let ok = (200..<300).contains(status)
                let body = data.flatMap { String(data: $0, encoding: .utf8) } ?? ""
                self.evalJs("window.onAudioUploadComplete && window.onAudioUploadComplete(\(ok ? "true" : "false"),\(status),\(self.jsQuote(body)),\"\");")
            }.resume()
        }
    }

    // MARK: - Desk Mode & Screen Keep-Awake

    private func applyDeskMode(enabled: Bool, orientationMode: String) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            UIApplication.shared.isIdleTimerDisabled = enabled
            if let appDel = UIApplication.shared.delegate as? AppDelegate {
                if !enabled {
                    appDel.orientationLock = .portrait
                } else if orientationMode == "landscape" {
                    appDel.orientationLock = .landscape
                } else if orientationMode == "portrait" {
                    appDel.orientationLock = .portrait
                } else {
                    appDel.orientationLock = .allButUpsideDown
                }
            }
            if #available(iOS 16.0, *) {
                self.setNeedsUpdateOfSupportedInterfaceOrientations()
            }
        }
    }

    private func applyScreenTimeoutPolicy(mode: String, minutes: Int) {
        DispatchQueue.main.async { [weak self] in
            self?.idleTimer?.invalidate()
            self?.idleTimer = nil
            if mode == "never" {
                UIApplication.shared.isIdleTimerDisabled = true
            } else if mode == "custom" {
                UIApplication.shared.isIdleTimerDisabled = true
                self?.idleTimer = Timer.scheduledTimer(withTimeInterval: Double(max(1, minutes) * 60), repeats: false) { _ in
                    UIApplication.shared.isIdleTimerDisabled = false
                }
            } else {
                UIApplication.shared.isIdleTimerDisabled = false
            }
        }
    }

    // MARK: - Haptics

    private func triggerHaptic(_ kind: String) {
        DispatchQueue.main.async {
            switch kind {
            case "success":
                UINotificationFeedbackGenerator().notificationOccurred(.success)
            case "error", "warn":
                UINotificationFeedbackGenerator().notificationOccurred(.warning)
            case "heavy":
                UIImpactFeedbackGenerator(style: .heavy).impactOccurred()
            default:
                UIImpactFeedbackGenerator(style: .light).impactOccurred()
            }
        }
    }

    // MARK: - Notifications

    private func refreshNotificationAuthCache() {
        UNUserNotificationCenter.current().getNotificationSettings { [weak self] settings in
            let ok = settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional
            self?.notifAuthorized = ok
            self?.evalJs("window.__vpState && (window.__vpState.hasNotificationPermission = \(ok ? "true" : "false"));")
        }
    }

    private func requestNotificationPermission() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { [weak self] granted, _ in
            self?.notifAuthorized = granted
            self?.evalJs("window.__vpState && (window.__vpState.hasNotificationPermission = \(granted ? "true" : "false")); window.onNotificationPermissionResult && window.onNotificationPermissionResult(\(granted ? "true" : "false"));")
        }
    }

    private func showLocalNotification(title: String, body: String, sessionId: String) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        let req = UNNotificationRequest(identifier: "voport_\(sessionId)", content: content, trigger: nil)
        UNUserNotificationCenter.current().add(req, withCompletionHandler: nil)
    }

    // MARK: - Photos & File Picker

    private func currentMediaAuthorized() -> Bool {
        let st: PHAuthorizationStatus
        if #available(iOS 14, *) {
            st = PHPhotoLibrary.authorizationStatus(for: .readWrite)
        } else {
            st = PHPhotoLibrary.authorizationStatus()
        }
        return st == .authorized || st == .limited
    }

    private func requestMediaPermission() {
        let done: (PHAuthorizationStatus) -> Void = { [weak self] st in
            let ok = st == .authorized || st == .limited
            self?.evalJs("window.__vpState && (window.__vpState.hasMediaPermission = \(ok ? "true" : "false")); window.onMediaPermissionResult && window.onMediaPermissionResult(\(ok ? "true" : "false"));")
        }
        if #available(iOS 14, *) {
            PHPhotoLibrary.requestAuthorization(for: .readWrite, handler: done)
        } else {
            PHPhotoLibrary.requestAuthorization(done)
        }
    }

    private func listRecentPhotos(limit: Int) {
        guard currentMediaAuthorized() else {
            evalJs("window.onNativeRecentPhotos && window.onNativeRecentPhotos(\"[]\", false);")
            return
        }
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let opts = PHFetchOptions()
            opts.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: false)]
            opts.fetchLimit = max(1, min(48, limit))
            let assets = PHAsset.fetchAssets(with: .image, options: opts)
            let mgr = PHImageManager.default()
            let reqOpts = PHImageRequestOptions()
            reqOpts.isSynchronous = true
            reqOpts.deliveryMode = .fastFormat
            reqOpts.resizeMode = .fast

            var arr: [[String: Any]] = []
            assets.enumerateObjects { asset, _, _ in
                mgr.requestImage(for: asset, targetSize: CGSize(width: 180, height: 180), contentMode: .aspectFill, options: reqOpts) { img, _ in
                    guard let img = img, let jpg = img.jpegData(compressionQuality: 0.65) else { return }
                    arr.append([
                        "uri": asset.localIdentifier,
                        "name": "IMG_\(asset.localIdentifier.prefix(8)).jpg",
                        "thumb": "data:image/jpeg;base64," + jpg.base64EncodedString(),
                    ])
                }
            }
            let json = (try? JSONSerialization.data(withJSONObject: arr)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
            self?.evalJs("window.onNativeRecentPhotos && window.onNativeRecentPhotos(\(self?.jsQuote(json) ?? "\"[]\""), true);")
        }
    }

    private func uploadPhotoAsset(_ p: [String: Any]) {
        let reqId = p["reqId"] as? String ?? "photo"
        let baseUrl = p["baseUrl"] as? String ?? ""
        let token = p["token"] as? String ?? ""
        let localId = p["uriStr"] as? String ?? ""
        let fileName = p["fileName"] as? String ?? "photo.jpg"
        let thumb = p["thumb"] as? String ?? ""

        let res = PHAsset.fetchAssets(withLocalIdentifiers: [localId], options: nil)
        guard let asset = res.firstObject else {
            evalJs("window.onNativeAttachmentUploaded && window.onNativeAttachmentUploaded(\(jsQuote(reqId)),false,0,\"\",\"Photo not found\",\(jsQuote(thumb)));")
            return
        }
        let opts = PHImageRequestOptions()
        opts.isNetworkAccessAllowed = true
        opts.deliveryMode = .highQualityFormat
        PHImageManager.default().requestImageDataAndOrientation(for: asset, options: opts) { [weak self] data, _, _, _ in
            guard let self = self, let data = data else {
                self?.evalJs("window.onNativeAttachmentUploaded && window.onNativeAttachmentUploaded(\(self?.jsQuote(reqId) ?? "\"\""),false,0,\"\",\"Failed to read image\",\(self?.jsQuote(thumb) ?? "\"\""));")
                return
            }
            self.uploadAttachmentData(reqId: reqId, baseUrl: baseUrl, token: token, data: data, fileName: fileName, mime: "image/jpeg", thumb: thumb)
        }
    }

    private func presentDocumentPicker() {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            let picker = UIDocumentPickerViewController(forOpeningContentTypes: [.item], asCopy: true)
            picker.delegate = self
            self.present(picker, animated: true)
        }
    }

    func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
        guard let url = urls.first, let data = try? Data(contentsOf: url) else { return }
        uploadAttachmentData(
            reqId: "pick",
            baseUrl: pendingUploadBaseUrl,
            token: pendingUploadToken,
            data: data,
            fileName: url.lastPathComponent,
            mime: "application/octet-stream",
            thumb: ""
        )
    }

    private func uploadAttachmentData(reqId: String, baseUrl: String, token: String, data: Data, fileName: String, mime: String, thumb: String) {
        let endpoint = baseUrl.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/api/attachments/upload"
        guard let url = URL(string: endpoint) else { return }
        let bodyObj: [String: Any] = [
            "filename": fileName,
            "mime": mime,
            "content_base64": data.base64EncodedString(),
        ]
        guard let body = try? JSONSerialization.data(withJSONObject: bodyObj) else { return }

        var req = URLRequest(url: url, timeoutInterval: 30.0)
        req.httpMethod = "POST"
        req.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
        if !token.isEmpty {
            req.setValue(token, forHTTPHeaderField: "X-VoPort-Token")
        }
        let cidKey = Self.prefPrefix + "voport_client_id"
        let cid: String
        if let existing = UserDefaults.standard.string(forKey: cidKey), !existing.isEmpty {
            cid = existing
        } else {
            cid = "ios_" + UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16)
            UserDefaults.standard.set(cid, forKey: cidKey)
        }
        req.setValue(cid, forHTTPHeaderField: "X-VoPort-Client-Id")
        if let encodedName = UIDevice.current.name.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) {
            req.setValue(encodedName, forHTTPHeaderField: "X-VoPort-Client-Name")
        }
        req.httpBody = body

        URLSession.shared.dataTask(with: req) { [weak self] respData, resp, err in
            guard let self = self else { return }
            if let err = err {
                self.evalJs("window.onNativeAttachmentUploaded && window.onNativeAttachmentUploaded(\(self.jsQuote(reqId)),false,0,\"\",\(self.jsQuote(err.localizedDescription)),\(self.jsQuote(thumb)));")
                return
            }
            let status = (resp as? HTTPURLResponse)?.statusCode ?? 0
            let ok = (200..<300).contains(status)
            let text = respData.flatMap { String(data: $0, encoding: .utf8) } ?? ""
            self.evalJs("window.onNativeAttachmentUploaded && window.onNativeAttachmentUploaded(\(self.jsQuote(reqId)),\(ok ? "true" : "false"),\(status),\(self.jsQuote(text)),\"\",\(self.jsQuote(thumb)));")
        }.resume()
    }

    // MARK: - Helpers

    private func serializeAllPrefs() -> String {
        var map: [String: String] = [:]
        for (k, v) in UserDefaults.standard.dictionaryRepresentation() {
            if k.hasPrefix(Self.prefPrefix), let s = v as? String {
                map[String(k.dropFirst(Self.prefPrefix.count))] = s
            }
        }
        guard let data = try? JSONSerialization.data(withJSONObject: map),
              let json = String(data: data, encoding: .utf8)
        else { return "{}" }
        return json
    }

    private func evalJs(_ script: String) {
        DispatchQueue.main.async { [weak self] in
            self?.webView?.evaluateJavaScript(script, completionHandler: nil)
        }
    }

    private func jsQuote(_ str: String) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: [str]),
              let arr = String(data: data, encoding: .utf8),
              arr.count >= 2
        else { return "\"\"" }
        return String(arr.dropFirst().dropLast())
    }
}

private extension UIColor {
    convenience init?(hexString: String) {
        let s = hexString.trimmingCharacters(in: CharacterSet(charactersIn: "# "))
        guard s.count == 6, let val = UInt32(s, radix: 16) else { return nil }
        self.init(
            red: CGFloat((val >> 16) & 0xFF) / 255.0,
            green: CGFloat((val >> 8) & 0xFF) / 255.0,
            blue: CGFloat(val & 0xFF) / 255.0,
            alpha: 1.0
        )
    }
}
