import ApplicationServices
import Cocoa
import Foundation

struct InjectorOutput: Encodable {
    let ok: Bool
    let code: String
    let message: String
    let bundleId: String?
    let appName: String?
    let focusStrategy: String?
    let focusedRole: String?
    let focusedLabel: String?
    let trusted: Bool?
    let pasteVerified: Bool?
    let windowTitle: String?

    init(
        ok: Bool,
        code: String,
        message: String,
        bundleId: String? = nil,
        appName: String? = nil,
        focusStrategy: String? = nil,
        focusedRole: String? = nil,
        focusedLabel: String? = nil,
        trusted: Bool? = nil,
        pasteVerified: Bool? = nil,
        windowTitle: String? = nil
    ) {
        self.ok = ok
        self.code = code
        self.message = message
        self.bundleId = bundleId
        self.appName = appName
        self.focusStrategy = focusStrategy
        self.focusedRole = focusedRole
        self.focusedLabel = focusedLabel
        self.trusted = trusted
        self.pasteVerified = pasteVerified
        self.windowTitle = windowTitle
    }
}

struct CandidateInfo: Encodable {
    let role: String
    let subrole: String
    let roleDescription: String
    let title: String
    let description: String
    let placeholder: String
    let frame: [Double]
    let editable: Bool
    let focused: Bool
    let score: Int
}

struct InspectOutput: Encodable {
    let ok: Bool
    let code: String
    let message: String
    let bundleId: String
    let appName: String?
    let windowFrame: [Double]?
    let focusedElement: CandidateInfo?
    let candidates: [CandidateInfo]
}

func emitJSON<T: Encodable>(_ value: T, exitCode: Int32 = 0) -> Never {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.withoutEscapingSlashes]
    if let data = try? encoder.encode(value), let str = String(data: data, encoding: .utf8) {
        print(str)
    } else {
        print("{\"ok\":false,\"code\":\"encode_error\",\"message\":\"Failed to encode JSON\"}")
    }
    exit(exitCode)
}

func axAttr(_ element: AXUIElement, _ attr: String) -> AnyObject? {
    var value: CFTypeRef?
    let err = AXUIElementCopyAttributeValue(element, attr as CFString, &value)
    guard err == .success else { return nil }
    return value
}

func axString(_ element: AXUIElement, _ attr: String) -> String {
    guard let val = axAttr(element, attr) else { return "" }
    if let s = val as? String { return s }
    if let ns = val as? NSString { return ns as String }
    if let url = val as? URL { return url.absoluteString }
    if let nsurl = val as? NSURL, let s = nsurl.absoluteString { return s }
    return ""
}

func axBool(_ element: AXUIElement, _ attr: String) -> Bool {
    guard let val = axAttr(element, attr) else { return false }
    if let b = val as? Bool { return b }
    if let n = val as? NSNumber { return n.boolValue }
    return false
}

func axIsSettable(_ element: AXUIElement, _ attr: String) -> Bool {
    var settable = DarwinBoolean(false)
    let err = AXUIElementIsAttributeSettable(element, attr as CFString, &settable)
    return err == .success && settable.boolValue
}

func axFrame(_ element: AXUIElement) -> CGRect? {
    guard let posVal = axAttr(element, kAXPositionAttribute),
          let sizeVal = axAttr(element, kAXSizeAttribute),
          CFGetTypeID(posVal) == AXValueGetTypeID(),
          CFGetTypeID(sizeVal) == AXValueGetTypeID()
    else {
        return nil
    }
    var point = CGPoint.zero
    var size = CGSize.zero
    let ok1 = AXValueGetValue(posVal as! AXValue, .cgPoint, &point)
    let ok2 = AXValueGetValue(sizeVal as! AXValue, .cgSize, &size)
    guard ok1 && ok2 else { return nil }
    return CGRect(origin: point, size: size)
}

func axChildren(_ element: AXUIElement) -> [AXUIElement] {
    if let arr = axAttr(element, kAXChildrenAttribute) as? [AXUIElement] {
        return arr
    }
    return []
}

func describeElement(_ el: AXUIElement, windowFrame: CGRect?) -> (CandidateInfo, Bool) {
    let role = axString(el, kAXRoleAttribute)
    let subrole = axString(el, kAXSubroleAttribute)
    let roleDesc = axString(el, kAXRoleDescriptionAttribute)
    let title = axString(el, kAXTitleAttribute)
    let desc = axString(el, kAXDescriptionAttribute)
    let placeholder = axString(el, "AXPlaceholderValue")
    let domClasses = (axAttr(el, "AXDOMClassList") as? [String])?.joined(separator: " ") ?? ""
    let enabled = axAttr(el, kAXEnabledAttribute) == nil ? true : axBool(el, kAXEnabledAttribute)
    let focused = axBool(el, kAXFocusedAttribute)
    let valueSettable = axIsSettable(el, kAXValueAttribute)
    let frame = axFrame(el) ?? .zero

    let combined = [title, desc, placeholder, roleDesc, domClasses].joined(separator: " ").lowercased()
    let isSearch = subrole == "AXSearchField"
        || combined.contains("search")
        || combined.contains("搜索")
        || combined.contains("filter")
        || combined.contains("筛选")
        || combined.contains("find")
        || combined.contains("查找")

    let isCodeEditor = combined.contains("monaco")
        || combined.contains("editor content")
        || combined.contains("cm-content")
        || combined.contains("ace_text-input")

    let isExplicitEditorGroup = role == kAXGroupRole as String && (
        roleDesc.lowercased().contains("text")
        || roleDesc.contains("文本")
        || roleDesc.contains("输入")
        || domClasses.lowercased().contains("prosemirror")
        || domClasses.lowercased().contains("lexical")
        || domClasses.lowercased().contains("tiptap")
        || domClasses.lowercased().contains("composer")
        || domClasses.lowercased().contains("contenteditable")
    )

    let isTextRole = role == kAXTextAreaRole as String
        || role == kAXTextFieldRole as String
        || role == kAXComboBoxRole as String
        || isExplicitEditorGroup

    let notFullWindow = windowFrame.map { wf in
        wf.height <= 0 || (frame.height <= wf.height * 0.55)
    } ?? true

    let editable = enabled && isTextRole && notFullWindow
    let visible = frame.width >= 40 && frame.height >= 16

    var score = 0
    if role == kAXTextAreaRole as String { score += 70 }
    else if isExplicitEditorGroup { score += 55 }
    else if role == kAXTextFieldRole as String { score += 25 }
    else if role == kAXComboBoxRole as String { score += 15 }

    if valueSettable { score += 20 }
    if roleDesc.contains("文本输入") || roleDesc.lowercased().contains("text entry") || roleDesc.lowercased().contains("text area") {
        score += 25
    }
    if domClasses.lowercased().contains("prosemirror")
        || domClasses.lowercased().contains("lexical")
        || domClasses.lowercased().contains("tiptap")
        || domClasses.lowercased().contains("composer")
        || domClasses.lowercased().contains("chat")
        || domClasses.lowercased().contains("prompt") {
        score += 45
    }

    let chatHints = [
        "ask", "message", "prompt", "chat", "codex", "antigravity",
        "follow", "reply", "send", "anything", "type a", "write a",
        "输入", "提问", "消息", "对话", "发送", "聊", "补充", "问"
    ]
    if chatHints.contains(where: { combined.contains($0) }) {
        score += 40
    }

    if let wf = windowFrame, wf.width > 0, wf.height > 0, visible {
        let relY = (frame.midY - wf.minY) / wf.height
        let relX = (frame.midX - wf.minX) / wf.width
        let relW = frame.width / wf.width
        // Chat composers live in the bottom portion of the window.
        if relY >= 0.55 { score += 45 }
        else if relY >= 0.40 { score += 15 }
        else if relY <= 0.20 { score -= 35 }

        // Prefer wide main-panel inputs over narrow left/right sidebar panels (e.g. Antigravity side chat).
        if relW >= 0.45 { score += 55 }
        else if relW >= 0.32 { score += 25 }
        if relX >= 0.25 && relX <= 0.68 { score += 15 }
        if relX >= 0.68 && relW < 0.36 { score -= 45 }
        if frame.height >= 28 { score += 10 }
    }

    if isSearch { score -= 120 }
    if isCodeEditor { score -= 80 }
    if !visible { score -= 100 }
    if !enabled { score -= 200 }

    let info = CandidateInfo(
        role: role,
        subrole: subrole,
        roleDescription: roleDesc,
        title: title,
        description: desc,
        placeholder: placeholder,
        frame: [Double(frame.origin.x), Double(frame.origin.y), Double(frame.size.width), Double(frame.size.height)],
        editable: editable,
        focused: focused,
        score: score
    )
    return (info, editable && visible && !isSearch)
}

func collectCandidates(root: AXUIElement, windowFrame: CGRect?, maxNodes: Int = 12000, maxDepth: Int = 40) -> [(AXUIElement, CandidateInfo)] {
    let skipRoles: Set<String> = [
        "AXStaticText", "AXImage", "AXMenuBar", "AXMenu", "AXScrollBar",
        "AXLink", "AXHeading", "AXCheckBox", "AXRadioButton", "AXRow"
    ]
    var result: [(AXUIElement, CandidateInfo)] = []
    // Reverse-order DFS: in chat apps the message list comes first and the composer is near the end.
    var stack: [(AXUIElement, Int)] = [(root, 0)]
    var visited = 0
    var extraAfterStrongHit = -1
    while let (node, depth) = stack.popLast(), visited < maxNodes {
        visited += 1
        if extraAfterStrongHit >= 0 {
            if extraAfterStrongHit == 0 { break }
            extraAfterStrongHit -= 1
        }
        let role = axString(node, kAXRoleAttribute)
        if skipRoles.contains(role) { continue }

        let (info, usable) = describeElement(node, windowFrame: windowFrame)
        if usable && info.score > 0 {
            result.append((node, info))
            let isWideMain = windowFrame.map { wf in wf.width > 0 && (info.frame[2] / Double(wf.width)) >= 0.42 } ?? false
            if info.role == kAXTextAreaRole as String && info.score >= 220 && isWideMain && extraAfterStrongHit < 0 {
                // Only early-stop once we've actually found a wide primary main-pane chat AXTextArea.
                extraAfterStrongHit = 300
            }
            if result.count >= 16 { break }
        }

        if depth < maxDepth {
            let children = axChildren(node)
            // Push forward so popLast() visits the LAST children first (bottom of DOM first).
            for child in children {
                stack.append((child, depth + 1))
            }
        }
    }
    return result.sorted {
        if $0.1.score != $1.1.score { return $0.1.score > $1.1.score }
        return $0.1.frame[2] > $1.1.frame[2]
    }
}

func enableAppAccessibility(_ appEl: AXUIElement) {
    AXUIElementSetAttributeValue(appEl, "AXManualAccessibility" as CFString, kCFBooleanTrue)
    AXUIElementSetAttributeValue(appEl, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue)
}

func primaryWindow(_ appEl: AXUIElement) -> AXUIElement? {
    if let w = axAttr(appEl, kAXFocusedWindowAttribute), CFGetTypeID(w) == AXUIElementGetTypeID() {
        return (w as! AXUIElement)
    }
    if let w = axAttr(appEl, kAXMainWindowAttribute), CFGetTypeID(w) == AXUIElementGetTypeID() {
        return (w as! AXUIElement)
    }
    if let wins = axAttr(appEl, kAXWindowsAttribute) as? [AXUIElement], let first = wins.first {
        return first
    }
    return nil
}

func allAppWindows(_ appEl: AXUIElement) -> [AXUIElement] {
    var wins: [AXUIElement] = []
    if let arr = axAttr(appEl, kAXWindowsAttribute) as? [AXUIElement] {
        wins.append(contentsOf: arr)
    }
    if wins.isEmpty, let w = primaryWindow(appEl) {
        wins.append(w)
    }
    return wins
}

func extractSessionTitleOnly(_ hint: String) -> String {
    let trimmed = hint.trimmingCharacters(in: .whitespacesAndNewlines)
    if let range = trimmed.range(of: "·") {
        let after = trimmed[range.upperBound...].trimmingCharacters(in: .whitespacesAndNewlines)
        if after.count >= 2 {
            return String(after)
        }
    }
    return trimmed
}

func stripTrailingEllipsis(_ text: String) -> String {
    var s = text.trimmingCharacters(in: .whitespacesAndNewlines)
    while s.hasSuffix("...") || s.hasSuffix("…") {
        if s.hasSuffix("...") {
            s = String(s.dropLast(3)).trimmingCharacters(in: .whitespacesAndNewlines)
        } else {
            s = String(s.dropLast(1)).trimmingCharacters(in: .whitespacesAndNewlines)
        }
    }
    return s
}

func windowMatchScore(windowTitle: String, hint: String) -> Int {
    let wt = windowTitle.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    let ht = hint.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    if wt.isEmpty || ht.isEmpty { return 0 }
    if wt == ht { return 200 }
    if wt.contains(ht) || ht.contains(wt) { return 140 }

    // Handle truncated desktop window/sidebar titles like "Little White Duck IP Trad..."
    // or "Little White Duck IP Trad... - 发发鸭-FaFaYa"
    let wtHead = wt.components(separatedBy: " - ").first ?? wt
    let wtClean = stripTrailingEllipsis(wtHead)
    let htClean = stripTrailingEllipsis(ht)
    if wtClean.count >= 6 && (htClean.hasPrefix(wtClean) || wtClean.hasPrefix(htClean)) {
        return 125
    }

    // Split hint on "·" / "|" / "—" / "/" to match segments against window title
    let segments = ht
        .components(separatedBy: CharacterSet(charactersIn: "·|—–/\n"))
        .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
        .filter { $0.count >= 2 }

    var best = 0
    for seg in segments {
        let segClean = stripTrailingEllipsis(seg)
        if wt.contains(segClean) {
            best = max(best, 85 + min(segClean.count, 30))
        }
        if wtClean.count >= 6 && (segClean.hasPrefix(wtClean) || wtClean.hasPrefix(segClean)) {
            best = max(best, 120)
        }
        // Also compare first 12 chars of segment (for truncated titles like "Install Android On Pixel ...")
        if segClean.count >= 8 {
            let prefix = String(segClean.prefix(12))
            if wt.contains(prefix) {
                best = max(best, 95)
            }
        }
    }
    // Check shared meaningful words (length >= 3)
    if best == 0 {
        let wtWords = Set(wt.components(separatedBy: CharacterSet.alphanumerics.inverted).filter { $0.count >= 3 })
        let htWords = Set(ht.components(separatedBy: CharacterSet.alphanumerics.inverted).filter { $0.count >= 3 })
        let overlap = wtWords.intersection(htWords)
        if overlap.count >= 2 {
            best = 55 + overlap.count * 12
        }
    }
    return best
}

func findMatchingWindow(_ appEl: AXUIElement, titleHint: String) -> (AXUIElement?, String, Int) {
    var bestWin: AXUIElement? = nil
    var bestTitle = ""
    var bestScore = 0
    for w in allAppWindows(appEl) {
        let t = axString(w, kAXTitleAttribute)
        let sc = windowMatchScore(windowTitle: t, hint: titleHint)
        if sc > bestScore {
            bestScore = sc
            bestWin = w
            bestTitle = t
        }
    }
    return (bestWin, bestTitle, bestScore)
}

func urlLooksLikeSessionRoute(_ url: String) -> Bool {
    let u = url.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    if u.isEmpty { return false }
    if u.contains("/threads/") || u.contains("/local/") || u.contains("/cowork/") || u.contains("/c/") || u.contains("/chat/") || u.contains("/conversation/") {
        return true
    }
    return u.range(of: #"[0-9a-f]{8}-[0-9a-f]{4}-"#, options: .regularExpression) != nil
}

func activeWebAreaURL(_ win: AXUIElement) -> String {
    var stack: [(AXUIElement, Int)] = [(win, 0)]
    var visited = 0
    var fallbackUrl = ""
    while let (node, depth) = stack.popLast(), visited < 2000 {
        visited += 1
        if axString(node, kAXRoleAttribute) == "AXWebArea" {
            let url = axString(node, kAXURLAttribute)
            if !url.isEmpty && !url.hasPrefix("data:") && !url.hasPrefix("chrome-error:") {
                let low = url.lowercased()
                // Prefer internal app/session webviews over embedded external browser tabs (e.g. GitHub preview)
                if urlLooksLikeSessionRoute(low) || low.hasPrefix("app://") || low.hasPrefix("http://127.0.0.1") || low.hasPrefix("http://localhost") {
                    return url
                }
                if fallbackUrl.isEmpty {
                    fallbackUrl = url
                }
            }
        }
        if depth < 16 {
            let children = axChildren(node)
            for c in children.reversed() {
                stack.append((c, depth + 1))
            }
        }
    }
    return fallbackUrl
}

func urlMatchesSessionId(_ url: String, sessionId: String) -> Bool {
    let u = url.lowercased()
    var sid = sessionId.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    if u.isEmpty || sid.isEmpty { return false }
    if let colonIdx = sid.firstIndex(of: ":") {
        sid = String(sid[sid.index(after: colonIdx)...])
    }
    var bare = sid
    for prefix in ["local_", "local-", "session-", "session_"] {
        if bare.hasPrefix(prefix) {
            bare = String(bare.dropFirst(prefix.count))
            break
        }
    }
    if bare.isEmpty { return false }
    if u.contains("/c/\(sid)") || u.contains("/\(sid)") || u.contains("/local_\(bare)") || u.contains("/session-\(bare)") {
        return true
    }
    // Universal match for UUID/long session IDs in path, query (?id= / ?sessionId=), or hash (#/...)
    if bare.count >= 12 && u.contains(bare) {
        return true
    }
    return false
}

func findSidebarGroup(_ win: AXUIElement) -> AXUIElement? {
    var stack: [(AXUIElement, Int)] = [(win, 0)]
    var visited = 0
    while let (node, depth) = stack.popLast(), visited < 2000 {
        visited += 1
        if axString(node, kAXRoleAttribute) == (kAXGroupRole as String) {
            let desc = axString(node, kAXDescriptionAttribute).lowercased()
            if desc == "sidebar" || desc.contains("sidebar") {
                return node
            }
        }
        if depth < 20 {
            let children = axChildren(node)
            for c in children.reversed() {
                stack.append((c, depth + 1))
            }
        }
    }
    return nil
}

func isStrictlyRightOfSidebar(_ el: AXUIElement, sidebarMaxX: CGFloat) -> Bool {
    guard let f = axFrame(el), f.width > 1, f.height > 1 else { return false }
    return f.minX > sidebarMaxX
}

func findSidebarSessionLink(_ win: AXUIElement, sessionId: String, titleHint: String) -> AXUIElement? {
    let root = findSidebarGroup(win) ?? win
    let wf = axFrame(win)
    let sidebarMaxX = wf.map { $0.minX + max(360.0, $0.width * 0.45) } ?? 520.0
    var stack: [(AXUIElement, Int)] = [(root, 0)]
    var visited = 0
    var fallbackLink: AXUIElement? = nil
    var fallbackScore = 0

    while let (node, depth) = stack.popLast(), visited < 6000 {
        visited += 1
        if depth > 0 && isStrictlyRightOfSidebar(node, sidebarMaxX: sidebarMaxX) {
            continue
        }
        let role = axString(node, kAXRoleAttribute)
        if role == "AXLink" || role == "AXButton" {
            if role == "AXLink" {
                let url = axString(node, kAXURLAttribute)
                if !sessionId.isEmpty && urlMatchesSessionId(url, sessionId: sessionId) {
                    return node
                }
            }
            if !titleHint.isEmpty {
                let desc = axString(node, kAXDescriptionAttribute)
                let title = axString(node, kAXTitleAttribute)
                if !title.isEmpty || !desc.isEmpty {
                    let isLeftSide: Bool = {
                        guard let wf = wf, wf.width > 0, let f = axFrame(node) else { return true }
                        return (f.minX - wf.minX) / wf.width < 0.45
                    }()
                    if isLeftSide {
                        let sc1 = !title.isEmpty ? windowMatchScore(windowTitle: title, hint: titleHint) : 0
                        let sc2 = !desc.isEmpty ? windowMatchScore(windowTitle: desc, hint: titleHint) : 0
                        let sc = max(sc1, sc2)
                        if sc > fallbackScore {
                            fallbackScore = sc
                            fallbackLink = node
                        }
                    }
                }
            }
        }
        if depth < 40 {
            let children = axChildren(node)
            for c in children.reversed() {
                stack.append((c, depth + 1))
            }
        }
    }
    return fallbackScore >= 80 ? fallbackLink : nil
}

// 只读取当前行内的标题，跳过归档等嵌套按钮，避免把操作文案当成会话名。
func codexRowHasTitle(_ row: AXUIElement, title: String) -> Bool {
    var stack = [row]
    var count = 0
    while let item = stack.popLast(), count < 60 {
        count += 1
        let role = axString(item, kAXRoleAttribute)
        if count > 1 && (role == "AXButton" || role == "AXLink") { continue }
        for attr in [kAXTitleAttribute, kAXDescriptionAttribute, kAXValueAttribute] {
            let value = axString(item, attr).split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
            if value == title { return true }
        }
        stack.append(contentsOf: axChildren(item))
    }
    return false
}

// 只核对 Codex 内部会话路径，防止预览网页或查询参数中的 UUID 被当作当前会话。
func codexRouteMatches(_ address: String, id: String) -> Bool {
    guard let url = URL(string: address), let scheme = url.scheme,
          ["app", "codex"].contains(scheme) else { return false }
    return url.lastPathComponent.lowercased() == id.lowercased()
}

// 优先验证当前页面 UUID。固定页面地址下，只接受已选中的会话行，不能用模糊标题推断。
func codexTargetStatus(_ win: AXUIElement, id: String, title: String) -> String {
    let url = activeWebAreaURL(win)
    if urlLooksLikeSessionRoute(url) {
        return codexRouteMatches(url, id: id) ? "verified_url" : "other_url"
    }
    let maxX = axFrame(win).map { $0.minX + max(360, $0.width * 0.45) } ?? 520
    var stack = [findSidebarGroup(win) ?? win]
    var visited = 0
    while let item = stack.popLast(), visited < 4000 {
        visited += 1
        if isStrictlyRightOfSidebar(item, sidebarMaxX: maxX) { continue }
        let role = axString(item, kAXRoleAttribute)
        if role == "AXButton" || role == "AXLink" {
            let current = axString(item, "AXARIACurrent").lowercased()
            if axBool(item, kAXSelectedAttribute) || axBool(item, "AXARIACurrent")
                || ["page", "true", "location"].contains(current) {
                let rowURL = axString(item, kAXURLAttribute)
                if urlLooksLikeSessionRoute(rowURL) {
                    return codexRouteMatches(rowURL, id: id) ? "verified_row" : "other_row"
                }
                if !title.isEmpty && codexRowHasTitle(item, title: title) { return "verified_title" }
            }
            continue
        }
        if role != "AXStaticText" { stack.append(contentsOf: axChildren(item).reversed()) }
    }
    return title.isEmpty ? "no_unique_title" : "no_matching_current_row"
}

// 仅向 Codex 请求打开指定 UUID，等前台窗口确认切换；不模拟点击或回退到其他会话。
func openCodexTarget(_ app: NSRunningApplication, appEl: AXUIElement, id: String, title: String)
    -> (window: AXUIElement?, strategy: String, windowTitle: String, errorCode: String?, errorMessage: String?) {
    guard UUID(uuidString: id) != nil, let link = URL(string: "codex://threads/\(id)") else {
        return (nil, "", "", "session_switch_unverified", "Codex 会话 ID 无效，已停止发送")
    }
    _ = activateApp(app)
    enableAppAccessibility(appEl)
    guard NSWorkspace.shared.open(link) else {
        return (nil, "", "", "session_switch_unverified", "无法打开 Codex 会话链接，已停止发送")
    }
    let deadline = Date().addingTimeInterval(5)
    var status = "no_window"
    repeat {
        usleep(200_000)
        guard app.isActive, let w = primaryWindow(appEl) else { continue }
        status = codexTargetStatus(w, id: id, title: title)
        if status.hasPrefix("verified_") {
            usleep(220_000)
            return (w, "deeplink_switch", axString(w, kAXTitleAttribute), nil, nil)
        }
    } while Date() < deadline
    NSLog("VoPort Codex %@ route=%@", String(id.prefix(8)), status)
    return (nil, "", "", "session_switch_unverified", "无法确认 Codex 当前会话（\(status)），已停止发送。请展开侧边栏并打开目标会话后重试")
}

func switchSidebarSession(
    app: NSRunningApplication,
    appEl: AXUIElement,
    sessionId: String,
    titleHint: String,
    deeplinkUrl: String = "",
    projectHint: String = ""
) -> (window: AXUIElement?, strategy: String, windowTitle: String, errorCode: String?, errorMessage: String?) {
    // Strip "<Project> · " prefix when matching a specific session so we never
    // mistakenly click the project folder header or false-match another session in the same project.
    let sessionTitleOnly = extractSessionTitleOnly(titleHint)

    // 1. Check if any already-open window is currently displaying this exact session URL or matching title
    for w in allAppWindows(appEl) {
        let url = activeWebAreaURL(w)
        if !sessionId.isEmpty && urlMatchesSessionId(url, sessionId: sessionId) {
            _ = activateApp(app)
            _ = AXUIElementSetAttributeValue(w, kAXMainAttribute as CFString, kCFBooleanTrue)
            AXUIElementPerformAction(w, kAXRaiseAction as CFString)
            usleep(60_000)
            return (w, "session_already_open", axString(w, kAXTitleAttribute), nil, nil)
        }
    }
    if !sessionTitleOnly.isEmpty {
        let (mWin, mTitle, mScore) = findMatchingWindow(appEl, titleHint: sessionTitleOnly)
        if mScore >= 80, let w = mWin {
            _ = activateApp(app)
            _ = AXUIElementSetAttributeValue(w, kAXMainAttribute as CFString, kCFBooleanTrue)
            AXUIElementPerformAction(w, kAXRaiseAction as CFString)
            usleep(60_000)
            return (w, "session_already_open", mTitle, nil, nil)
        }
    }

    // 2. Activate app and enable AX tree so the sidebar links are populated
    _ = activateApp(app)
    enableAppAccessibility(appEl)
    usleep(140_000)

    // 2a. Prefer native Deep Link jump (e.g. codex://threads/<UUID>) when provided:
    // works even when the project group is collapsed, sidebar is hidden, or thread is buried below "Show more".
    if !deeplinkUrl.isEmpty, let urlObj = URL(string: deeplinkUrl) {
        if NSWorkspace.shared.open(urlObj) {
            let dlDeadline = Date().addingTimeInterval(2.4)
            while Date() < dlDeadline {
                usleep(100_000)
                for w in allAppWindows(appEl) {
                    let curUrl = activeWebAreaURL(w)
                    let curTitle = axString(w, kAXTitleAttribute)
                    if (!sessionId.isEmpty && urlMatchesSessionId(curUrl, sessionId: sessionId))
                        || (!sessionTitleOnly.isEmpty && windowMatchScore(windowTitle: curTitle, hint: sessionTitleOnly) >= 80)
                    {
                        _ = AXUIElementSetAttributeValue(w, kAXMainAttribute as CFString, kCFBooleanTrue)
                        AXUIElementPerformAction(w, kAXRaiseAction as CFString)
                        usleep(220_000)
                        return (w, "deeplink_switch", curTitle, nil, nil)
                    }
                }
            }
        }
    }

    // Re-check active URL after AX enable (Electron sometimes exposes AXWebArea URL only after AXManualAccessibility)
    for w in allAppWindows(appEl) {
        let url = activeWebAreaURL(w)
        if !sessionId.isEmpty && urlMatchesSessionId(url, sessionId: sessionId) {
            _ = AXUIElementSetAttributeValue(w, kAXMainAttribute as CFString, kCFBooleanTrue)
            AXUIElementPerformAction(w, kAXRaiseAction as CFString)
            usleep(60_000)
            return (w, "session_already_open", axString(w, kAXTitleAttribute), nil, nil)
        }
    }

    guard let win = primaryWindow(appEl) else {
        return (nil, "", "", "window_not_found", "未找到打开的桌面窗口")
    }
    _ = AXUIElementSetAttributeValue(win, kAXMainAttribute as CFString, kCFBooleanTrue)
    AXUIElementPerformAction(win, kAXRaiseAction as CFString)
    usleep(80_000)

    var targetLink = findSidebarSessionLink(win, sessionId: sessionId, titleHint: sessionTitleOnly)
    if targetLink == nil && !projectHint.isEmpty {
        // Fallback: if the session's project folder is collapsed in the sidebar, expand it and re-scan
        if let projEl = findSidebarSessionLink(win, sessionId: "", titleHint: projectHint) {
            _ = AXUIElementPerformAction(projEl, "AXScrollToVisible" as CFString)
            usleep(60_000)
            let pErr = AXUIElementPerformAction(projEl, kAXPressAction as CFString)
            if pErr != .success, let f = axFrame(projEl), f.width >= 10, f.height >= 8 {
                syntheticClick(at: CGPoint(x: f.midX, y: f.midY))
            }
            usleep(260_000)
            targetLink = findSidebarSessionLink(win, sessionId: sessionId, titleHint: sessionTitleOnly)
            if targetLink == nil, let f = axFrame(projEl), f.width >= 10, f.height >= 8 {
                // Electron disclosure buttons sometimes ignore AXPress even when returning .success
                syntheticClick(at: CGPoint(x: f.midX, y: f.midY))
                usleep(280_000)
                targetLink = findSidebarSessionLink(win, sessionId: sessionId, titleHint: sessionTitleOnly)
            }
        }
    }
    if targetLink == nil {
        usleep(200_000)
        targetLink = findSidebarSessionLink(win, sessionId: sessionId, titleHint: sessionTitleOnly)
    }

    guard let link = targetLink else {
        return (
            nil,
            "",
            "",
            "session_not_found_in_sidebar",
            "未在桌面左侧边栏找到该会话（可能侧边栏已收起或所在项目分组未展开）"
        )
    }

    // Scroll sidebar link/button into view and press it
    let preUrl = activeWebAreaURL(win)
    let preTitle = axString(win, kAXTitleAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
    let genericFixedTitles: Set<String> = [
        "workbuddy", "workbuddy ai", "codebuddy", "claude", "codex",
        "antigravity", "chatgpt", "deepseek", "deepseek harness", "muse", "grok", ""
    ]
    let canVerifyByUrl = !sessionId.isEmpty && urlLooksLikeSessionRoute(preUrl)
    let canVerifyByTitle = !sessionTitleOnly.isEmpty && !genericFixedTitles.contains(preTitle.lowercased())
    let canVerifySwitch = canVerifyByUrl || canVerifyByTitle

    _ = AXUIElementPerformAction(link, "AXScrollToVisible" as CFString)
    usleep(90_000)
    let pressErr = AXUIElementPerformAction(link, kAXPressAction as CFString)

    // Skip post-click URL/title polling for apps whose window exposes neither a per-session URL
    // (e.g. Codex SPA "app://-/index.html") nor a per-session window title (e.g. "ChatGPT" / "WorkBuddy").
    // Always follow up with a real syntheticClick on the item's visible frame because Electron/React
    // sidebar buttons often return .success from AXPress without firing React's onClick handler.
    if !canVerifySwitch {
        if let f = axFrame(link), f.width >= 10, f.height >= 8 {
            syntheticClick(at: CGPoint(x: f.midX, y: f.midY))
        } else if pressErr != .success {
            return (nil, "", "", "sidebar_click_failed", "无法点击桌面左侧边栏中的目标会话")
        }
        usleep(360_000)
        return (win, "sidebar_switch", axString(win, kAXTitleAttribute), nil, nil)
    }

    // Wait and verify that the active AXWebArea URL or window title actually switched to the target session.
    // Even if AXPress returned .success, Electron/React sidebar buttons often ignore AXPress, so if
    // the switch isn't observed within 0.35s, fall back to a real syntheticClick on the item's frame.
    let deadline = Date().addingTimeInterval(2.2)
    var triedSyntheticClick = false
    var switched = false
    let startTime = Date()

    while Date() < deadline {
        usleep(90_000)
        let curUrl = activeWebAreaURL(win)
        let curTitle = axString(win, kAXTitleAttribute)
        if !sessionId.isEmpty && urlMatchesSessionId(curUrl, sessionId: sessionId) {
            switched = true
            break
        }
        if canVerifyByTitle && windowMatchScore(windowTitle: curTitle, hint: sessionTitleOnly) >= 80 {
            switched = true
            break
        }
        if !triedSyntheticClick && Date().timeIntervalSince(startTime) >= 0.35 {
            triedSyntheticClick = true
            _ = AXUIElementPerformAction(link, "AXScrollToVisible" as CFString)
            usleep(60_000)
            if let f = axFrame(link), f.width >= 10, f.height >= 8 {
                let pt = CGPoint(x: f.midX, y: f.midY)
                syntheticClick(at: pt)
            }
        }
    }

    guard switched else {
        return (
            nil,
            "",
            "",
            "session_switch_unverified",
            "尝试点击桌面左侧边栏切换会话后未能确认切换成功，已中止发送以免误发到其他会话"
        )
    }

    // Allow React/WebView composer in the newly opened conversation to finish mounting
    usleep(240_000)
    return (win, "sidebar_switch", axString(win, kAXTitleAttribute), nil, nil)
}

func focusedElement(_ appEl: AXUIElement) -> AXUIElement? {
    if let el = axAttr(appEl, kAXFocusedUIElementAttribute), CFGetTypeID(el) == AXUIElementGetTypeID() {
        return (el as! AXUIElement)
    }
    return nil
}

func syntheticClick(at point: CGPoint) {
    let savedLocation = CGEvent(source: nil)?.location
    let src = CGEventSource(stateID: .hidSystemState)
    if let move = CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left),
       let down = CGEvent(mouseEventSource: src, mouseType: .leftMouseDown, mouseCursorPosition: point, mouseButton: .left),
       let up = CGEvent(mouseEventSource: src, mouseType: .leftMouseUp, mouseCursorPosition: point, mouseButton: .left) {
        move.post(tap: .cghidEventTap)
        usleep(20_000)
        down.post(tap: .cghidEventTap)
        usleep(25_000)
        up.post(tap: .cghidEventTap)
        usleep(40_000)
        if let saved = savedLocation,
           let restore = CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: saved, mouseButton: .left) {
            restore.post(tap: .cghidEventTap)
        }
    }
}

func triggerMenuPaste(_ appEl: AXUIElement) -> Bool {
    guard let mbObj = axAttr(appEl, kAXMenuBarAttribute),
          CFGetTypeID(mbObj) == AXUIElementGetTypeID()
    else { return false }
    let menuBar = mbObj as! AXUIElement
    for barItem in axChildren(menuBar) {
        for menu in axChildren(barItem) {
            for item in axChildren(menu) {
                let cmdChar = axString(item, kAXMenuItemCmdCharAttribute)
                let mods = (axAttr(item, kAXMenuItemCmdModifiersAttribute) as? NSNumber)?.intValue ?? -1
                if cmdChar.uppercased() == "V" && mods == 0 {
                    let enabled = axAttr(item, kAXEnabledAttribute) == nil ? true : axBool(item, kAXEnabledAttribute)
                    if enabled && AXUIElementPerformAction(item, kAXPressAction as CFString) == .success {
                        return true
                    }
                }
            }
        }
    }
    return false
}

func sendKey(keyCode: CGKeyCode, flags: CGEventFlags = []) {
    let src = CGEventSource(stateID: .privateState)
    if flags.contains(.maskCommand) {
        // Balanced modifier press & release on session tap so Command can never get stuck in HID state.
        let cmdDown = CGEvent(keyboardEventSource: src, virtualKey: 0x37, keyDown: true)
        let keyDown = CGEvent(keyboardEventSource: src, virtualKey: keyCode, keyDown: true)
        let keyUp = CGEvent(keyboardEventSource: src, virtualKey: keyCode, keyDown: false)
        let cmdUp = CGEvent(keyboardEventSource: src, virtualKey: 0x37, keyDown: false)
        cmdDown?.flags = .maskCommand
        keyDown?.flags = .maskCommand
        keyUp?.flags = .maskCommand
        cmdUp?.flags = []
        cmdDown?.post(tap: .cgSessionEventTap)
        usleep(15_000)
        keyDown?.post(tap: .cgSessionEventTap)
        usleep(25_000)
        keyUp?.post(tap: .cgSessionEventTap)
        usleep(15_000)
        cmdUp?.post(tap: .cgSessionEventTap)
        usleep(15_000)
        if let clear = CGEvent(source: src) {
            clear.type = .flagsChanged
            clear.flags = []
            clear.post(tap: .cgSessionEventTap)
        }
        return
    }
    guard let down = CGEvent(keyboardEventSource: src, virtualKey: keyCode, keyDown: true),
          let up = CGEvent(keyboardEventSource: src, virtualKey: keyCode, keyDown: false)
    else { return }
    down.flags = flags
    up.flags = []
    down.post(tap: .cgSessionEventTap)
    usleep(25_000)
    up.post(tap: .cgSessionEventTap)
}

struct PasteboardSnapshot {
    let items: [[NSPasteboard.PasteboardType: Data]]
}

func snapshotPasteboard(_ pb: NSPasteboard) -> PasteboardSnapshot {
    var saved: [[NSPasteboard.PasteboardType: Data]] = []
    for item in pb.pasteboardItems ?? [] {
        var dict: [NSPasteboard.PasteboardType: Data] = [:]
        for type in item.types {
            if let data = item.data(forType: type) {
                dict[type] = data
            }
        }
        if !dict.isEmpty {
            saved.append(dict)
        }
    }
    return PasteboardSnapshot(items: saved)
}

private let kTransientPasteboardType = NSPasteboard.PasteboardType("org.nspasteboard.TransientType")
private let kAutoGenPasteboardType = NSPasteboard.PasteboardType("org.nspasteboard.AutoGeneratedType")

func restorePasteboard(_ pb: NSPasteboard, snapshot: PasteboardSnapshot) {
    pb.clearContents()
    guard !snapshot.items.isEmpty else { return }
    var objects: [NSPasteboardItem] = []
    for dict in snapshot.items {
        let item = NSPasteboardItem()
        for (type, data) in dict {
            item.setData(data, forType: type)
        }
        item.setData(Data(), forType: kTransientPasteboardType)
        item.setData(Data(), forType: kAutoGenPasteboardType)
        objects.append(item)
    }
    pb.writeObjects(objects)
}

func writePlainTextToPasteboard(_ pb: NSPasteboard, text: String) -> Int {
    pb.clearContents()
    let item = NSPasteboardItem()
    item.setString(text, forType: .string)
    item.setData(Data(), forType: kTransientPasteboardType)
    item.setData(Data(), forType: kAutoGenPasteboardType)
    _ = pb.writeObjects([item])
    if pb.string(forType: .string) != text {
        pb.clearContents()
        _ = pb.setString(text, forType: .string)
    }
    return pb.changeCount
}

func waitForPasteCommit(targetEl: AXUIElement?, beforeVal: String?, timeoutMs: Int) -> Bool {
    guard let el = targetEl, let before = beforeVal else { return false }
    let steps = max(1, timeoutMs / 30)
    for _ in 0..<steps {
        usleep(30_000)
        let now = axString(el, kAXValueAttribute)
        if now != before {
            return true
        }
    }
    return false
}

func typeUnicodeString(_ str: String) {
    let src = CGEventSource(stateID: .privateState)
    for scalar in str.unicodeScalars {
        var utf16 = Array(String(scalar).utf16)
        if let down = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: true),
           let up = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: false) {
            down.flags = []
            up.flags = []
            down.keyboardSetUnicodeString(stringLength: utf16.count, unicodeString: &utf16)
            up.keyboardSetUnicodeString(stringLength: utf16.count, unicodeString: &utf16)
            down.post(tap: .cghidEventTap)
            usleep(12_000)
            up.post(tap: .cghidEventTap)
            usleep(16_000)
        }
    }
}

func injectSkillTokens(_ skills: [String]) {
    for raw in skills {
        let tok = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if tok.isEmpty { continue }
        typeUnicodeString(tok)
        // Wait for Electron / ProseMirror / Lexical skill popover to filter to exact match
        usleep(280_000)
        // kVK_Tab = 0x30 confirms highlighted skill/slash autocomplete without premature submit
        sendKey(keyCode: 0x30, flags: [])
        usleep(120_000)
        // Add separating space so following pasted text does not collide with the chip
        typeUnicodeString(" ")
        usleep(60_000)
    }
}

struct PromptOptionInfo: Encodable {
    let index: Int
    let label: String
    let selected: Bool
}

struct PromptActionInfo: Encodable {
    let id: String
    let label: String
}

struct PromptInspectOutput: Encodable {
    let ok: Bool
    let found: Bool
    let kind: String?
    let title: String?
    let isMultiSelect: Bool
    let options: [PromptOptionInfo]
    let actions: [PromptActionInfo]
    let appName: String?
    let message: String?
}

struct PromptRespondOutput: Encodable {
    let ok: Bool
    let code: String
    let message: String
    let strategy: String?
}

struct ComposerStateOutput: Encodable {
    let ok: Bool
    let code: String
    let message: String
    let appName: String?
    let windowTitle: String
    let currentModel: String
    let hasModelPicker: Bool
    let isBusy: Bool
    let canSteerNow: Bool
    let queuedMessages: [String]
    let ghostPrompt: String
}

struct ModelOptionInfo: Encodable {
    let name: String
    let selected: Bool
}

struct ModelListOutput: Encodable {
    let ok: Bool
    let code: String
    let message: String
    let appName: String?
    let currentModel: String
    let models: [ModelOptionInfo]
}

struct ModelSwitchOutput: Encodable {
    let ok: Bool
    let code: String
    let message: String
    let appName: String?
    let currentModel: String
    let switchedTo: String?
}

struct ComposerActionOutput: Encodable {
    let ok: Bool
    let code: String
    let message: String
    let strategy: String?
}

struct LiveComposerMatch {
    let composerEl: AXUIElement
    let composerFrame: CGRect
    let windowTitle: String
    let currentModel: String
    let modelButton: AXUIElement?
    let stopButton: AXUIElement?
    let steerButton: AXUIElement?
    let queuedMessages: [String]
    let ghostPrompt: String
}

func cleanModelLabel(_ raw: String) -> String {
    var s = raw
        .replacingOccurrences(of: "\u{00a0}", with: " ")
        .replacingOccurrences(of: "\n", with: " ")
        .trimmingCharacters(in: .whitespacesAndNewlines)
    if s.isEmpty { return "" }
    let prefixes = [
        "Select model, current:",
        "Select model:",
        "Current model:",
        "Model:",
        "选择模型，当前：",
        "选择模型:",
        "选择模型：",
        "当前模型:",
        "当前模型：",
        "模型:",
        "模型："
    ]
    for p in prefixes {
        if s.lowercased().hasPrefix(p.lowercased()) {
            s = String(s.dropFirst(p.count)).trimmingCharacters(in: .whitespacesAndNewlines)
            break
        }
    }
    if let range = s.range(of: ". Applies to", options: [.caseInsensitive]) {
        s = String(s[..<range.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
    }
    if let range = s.range(of: "。适用", options: [.caseInsensitive]) {
        s = String(s[..<range.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
    }
    while s.contains("  ") {
        s = s.replacingOccurrences(of: "  ", with: " ")
    }
    // Deduplicate repeated leading icon/alt prefix (e.g. "Step-5 Step-5 0.33x", "Kimi Kimi-K3 1.62x", "Xiaomi MiMo-V2.6-Pro Xiaomi MiMo-V2.6-Pro 0.13x")
    let parts = s.split(separator: " ").map(String.init)
    if parts.count >= 2 && (parts[1].lowercased() == parts[0].lowercased() || parts[1].lowercased().hasPrefix(parts[0].lowercased() + "-")) {
        s = parts.dropFirst().joined(separator: " ")
    } else if parts.count >= 4 && parts[0].lowercased() == parts[2].lowercased() && parts[1].lowercased() == parts[3].lowercased() {
        s = parts.dropFirst(2).joined(separator: " ")
    }
    if s.count > 64 {
        s = String(s.prefix(64)).trimmingCharacters(in: .whitespacesAndNewlines)
    }
    return s
}

func isLikelyModelLabel(_ raw: String) -> Bool {
    let low = raw.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
    if low.isEmpty || low.count > 180 { return false }
    let rejectTokens = [
        "permission", "权限", "profile", "个人资料", "usage", "用量",
        "more action", "更多操作", "add context", "添加文件", "attach",
        "voice", "语音", "dictate", "听写", "sidebar", "侧边栏", "new chat", "新聊天",
        "settings", "设置", "account", "账号", "qr", "扫码", "小程序"
    ]
    for rej in rejectTokens {
        if low.contains(rej) { return false }
    }
    if low.contains("select model") || low.contains("选择模型") || low.hasPrefix("model:") || low.hasPrefix("模型") {
        return true
    }
    let modelTokens = [
        "gpt", "claude", "gemini", "sonnet", "opus", "haiku",
        "deepseek", "qwen", "glm", "kimi", "minimax", "hunyuan", "hy4",
        "grok", "llama", "codex", "o1", "o3", "o4", "flash", "pro", "ultra", "nano", "sol", "neon",
        "space-bunny", "step-", "xiaomi", "mimo", "均衡", "快速", "极致"
    ]
    for tok in modelTokens {
        if low.contains(tok) { return true }
    }
    return false
}

func isStopGenerationLabel(_ raw: String) -> Bool {
    let low = raw.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
    if low.isEmpty || low.count > 48 { return false }
    if low == "stop" || low == "cancel" || low == "abort" || low == "interrupt" { return true }
    if low.hasPrefix("cancel (") || low.hasPrefix("cancel(") || low.hasPrefix("stop ") || low.hasPrefix("stop(") { return true }
    if low.contains("stop generating") || low.contains("stop response") || low.contains("cancel generation") { return true }
    let zh = ["停止", "停止生成", "停止回复", "停止回覆", "中断", "中斷", "终止", "終止", "取消生成", "打断", "打斷", "取消"]
    for z in zh {
        if low == z || low.hasPrefix(z) { return true }
    }
    let intl = ["キャンセル", "生成を停止", "취소", "중지", "detener", "cancelar"]
    for k in intl {
        if low == k || low.hasPrefix(k) { return true }
    }
    return false
}

func isSteerNowLabel(_ raw: String) -> Bool {
    let low = raw.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
    if low.isEmpty || low.count > 40 { return false }
    let keys = ["send now", "steer", "run now", "interrupt & send", "立即发送", "立即执行", "插队", "直接发送"]
    for k in keys {
        if low == k || low.contains(k) { return true }
    }
    return false
}

func inspectComposer(win: AXUIElement) -> LiveComposerMatch? {
    let wf = axFrame(win)
    let candidates = collectCandidates(root: win, windowFrame: wf)
    guard let best = candidates.first, let compFrame = axFrame(best.0) else {
        return nil
    }
    let compEl = best.0
    var root: AXUIElement = compEl
    for _ in 0..<6 {
        guard let parentObj = axAttr(root, kAXParentAttribute) else { break }
        let p = parentObj as! AXUIElement
        let pRole = axString(p, kAXRoleAttribute)
        if pRole == kAXWindowRole as String || pRole == kAXApplicationRole as String {
            break
        }
        root = p
    }

    var modelBtn: AXUIElement? = nil
    var modelName = ""
    var stopBtn: AXUIElement? = nil
    var steerBtn: AXUIElement? = nil
    var queued: [String] = []
    var seenQueued = Set<String>()
    let winTitle = axString(win, kAXTitleAttribute).trimmingCharacters(in: .whitespacesAndNewlines)

    func cleanGhostCandidate(_ raw: String) -> String {
        let s = raw
            .replacingOccurrences(of: "\u{feff}", with: "")
            .replacingOccurrences(of: "\u{00a0}", with: " ")
            .replacingOccurrences(of: "\r\n", with: " ")
            .replacingOccurrences(of: "\n", with: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if s.count < 2 || s.count > 220 { return "" }
        return s
    }

    let compValRaw = axString(compEl, kAXValueAttribute)
        .replacingOccurrences(of: "\u{feff}", with: "")
        .trimmingCharacters(in: .whitespacesAndNewlines)
    var ghostPrompt = cleanGhostCandidate(axString(compEl, kAXPlaceholderValueAttribute))

    var queue: [(AXUIElement, Int)] = [(root, 0)]
    var visited = 0
    while !queue.isEmpty && visited < 1600 {
        let (el, depth) = queue.removeFirst()
        visited += 1
        let role = axString(el, kAXRoleAttribute)
        let frame = axFrame(el) ?? .zero

        let nearComposer = frame.width > 4 && frame.height > 4
            && frame.minY >= compFrame.minY - 260
            && frame.maxY <= compFrame.maxY + 140

        if nearComposer {
            let t = axString(el, kAXTitleAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
            let d = axString(el, kAXDescriptionAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
            let v = (role == kAXPopUpButtonRole as String || role == kAXMenuButtonRole as String || role == kAXButtonRole as String || role == kAXStaticTextRole as String)
                ? axString(el, kAXValueAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
                : ""
            let combined = [t, d, v].filter { !$0.isEmpty }.first ?? ""

            if (role == kAXPopUpButtonRole as String || role == kAXMenuButtonRole as String || role == kAXButtonRole as String)
                && frame.width >= 44 && frame.height >= 16
                && abs(frame.midY - compFrame.midY) < 160
            {
                let checkLabel = !d.isEmpty ? d : (!t.isEmpty ? t : v)
                if modelBtn == nil && isLikelyModelLabel(checkLabel) {
                    modelBtn = el
                    modelName = cleanModelLabel(checkLabel)
                }
            }

            if role == kAXButtonRole as String && frame.width >= 16 && frame.height >= 16
                && abs(frame.midY - compFrame.midY) < 160
            {
                let h = axString(el, kAXHelpAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
                if stopBtn == nil && (isStopGenerationLabel(t) || isStopGenerationLabel(d) || isStopGenerationLabel(h)) {
                    stopBtn = el
                }
            }

            if role == kAXButtonRole as String && frame.width >= 16 && frame.height >= 14 {
                if steerBtn == nil && (isSteerNowLabel(t) || isSteerNowLabel(d)) {
                    steerBtn = el
                }
            }

            if role == kAXStaticTextRole as String && frame.maxY <= compFrame.minY + 8 && frame.minY >= compFrame.minY - 220 {
                let low = combined.lowercased()
                if (low.hasPrefix("queued") || low.hasPrefix("排队") || low.contains("queued message")) && combined.count <= 140 {
                    if !seenQueued.contains(combined) {
                        seenQueued.insert(combined)
                        queued.append(combined)
                    }
                }
            }

            // Detect live ghost prompt / placeholder overlay rendered inside the composer box.
            // Only capture when the composer itself is empty (or its AXValue equals the placeholder overlay).
            if ghostPrompt.isEmpty && role == kAXStaticTextRole as String
                && frame.width >= 40 && frame.height >= 12
                && frame.minX >= compFrame.minX - 12 && frame.maxX <= compFrame.maxX + 12
                && frame.midY >= compFrame.minY - 6 && frame.midY <= compFrame.maxY + 6
            {
                let cand = cleanGhostCandidate(v.isEmpty ? combined : v)
                if !cand.isEmpty && (compValRaw.isEmpty || compValRaw == cand) {
                    ghostPrompt = cand
                }
            }
        }

        if depth < 14 {
            for c in axChildren(el) {
                queue.append((c, depth + 1))
            }
        }
    }

    return LiveComposerMatch(
        composerEl: compEl,
        composerFrame: compFrame,
        windowTitle: winTitle,
        currentModel: modelName,
        modelButton: modelBtn,
        stopButton: stopBtn,
        steerButton: steerBtn,
        queuedMessages: queued,
        ghostPrompt: ghostPrompt
    )
}

func collectOpenModelMenuOptions(
    appEl: AXUIElement,
    win: AXUIElement,
    buttonFrame: CGRect?,
    currentModel: String
) -> [(el: AXUIElement, name: String, selected: Bool)] {
    var results: [(el: AXUIElement, name: String, selected: Bool)] = []
    var seen = Set<String>()

    let skipLabels: Set<String> = [
        "close", "关闭", "search", "搜索", "cancel", "取消",
        "more", "更多", "settings", "设置", "manage models", "管理模型",
        "add model", "添加模型", "custom", "自定义", "配置自定义模型",
        "选择模型", "select model", "强度", "速度", "speed", "reasoning effort",
        "推理强度", "思考强度", "返回", "前进", "back", "forward"
    ]

    func extractItemLabel(_ el: AXUIElement) -> String {
        let direct = elementLabel(el)
        if !direct.isEmpty && direct.count <= 90 {
            return direct
        }
        // Walk up to 2 levels down to pick the primary short static text label
        var q: [(AXUIElement, Int)] = [(el, 0)]
        var v = 0
        while !q.isEmpty && v < 24 {
            let (node, d) = q.removeFirst()
            v += 1
            let r = axString(node, kAXRoleAttribute)
            if r == kAXStaticTextRole as String {
                let lbl = elementLabel(node)
                if !lbl.isEmpty && lbl.count <= 64 {
                    return lbl
                }
            }
            if d < 3 {
                for c in axChildren(node) { q.append((c, d + 1)) }
            }
        }
        return ""
    }

    func scanSubtree(_ root: AXUIElement, trustedMenuRoot: Bool, maxVisit: Int) {
        var queue: [(AXUIElement, Int, Bool)] = [(root, 0, trustedMenuRoot)]
        var visited = 0
        while !queue.isEmpty && visited < maxVisit {
            let (el, depth, inPopup) = queue.removeFirst()
            visited += 1
            if depth > 40 { continue }
            let role = axString(el, kAXRoleAttribute)
            let subrole = axString(el, kAXSubroleAttribute)
            let isContainer = (
                role == "AXMenu" || role == "AXPopover" || role == "AXSheet"
                || role == "AXList" || role == "AXTable"
                || subrole == "AXApplicationDialog" || subrole == "AXDialog"
            )
            let nextInPopup = inPopup || isContainer
            let frame = axFrame(el) ?? .zero

            let isMenuItem = (
                role == "AXMenuItem"
                || role == "AXMenuItemRadioButton"
                || role == "AXMenuItemCheckBox"
            )
            let isPopupClickable = nextInPopup && (
                role == kAXButtonRole as String
                || role == kAXRadioButtonRole as String
                || role == kAXCheckBoxRole as String
                || role == "AXRow"
            )

            let minH: CGFloat = isMenuItem ? 1 : 16
            if (isMenuItem || isPopupClickable) && frame.width >= 44 && frame.height >= minH && frame.height <= 110 {
                var nearBtn = isMenuItem || trustedMenuRoot
                if !nearBtn, let bf = buttonFrame {
                    if abs(frame.midX - bf.midX) < 420 && abs(frame.midY - bf.midY) < 620 {
                        nearBtn = true
                    }
                }
                if nearBtn {
                    let rawLbl = extractItemLabel(el)
                    let cleaned = cleanModelLabel(rawLbl)
                    let low = cleaned.lowercased()
                    let isNoise = skipLabels.contains(low)
                        || low.hasPrefix("速度")
                        || low.hasPrefix("强度")
                        || low.hasPrefix("使用左右")
                        || low.hasPrefix("select model")
                        || low.hasPrefix("选择模型")
                        || low.contains("upgrade to")
                        || low.contains("higher limits")
                        || low.contains("google ai pro")
                        || low.contains("google ai ultra")
                        || low.contains("subscribe")
                        || low.contains("升级")
                    if !cleaned.isEmpty && cleaned.count <= 64 && !isNoise && !seen.contains(low) {
                        if isLikelyModelLabel(cleaned) || (trustedMenuRoot && isMenuItem) {
                            seen.insert(low)
                            let sel = elementIsSelected(el)
                                || (!currentModel.isEmpty && low == currentModel.lowercased())
                                || (!currentModel.isEmpty && (low.hasPrefix(currentModel.lowercased()) || currentModel.lowercased().hasPrefix(low)))
                            results.append((el, cleaned, sel))
                        }
                    }
                }
            }

            let kids = axChildren(el)
            // When scanning non-popup containers, prioritize tail children (where React/Radix portals mount)
            if !nextInPopup && kids.count > 1 {
                for c in kids.reversed() {
                    queue.append((c, depth + 1, nextInPopup))
                }
            } else if isContainer {
                // Immediately dive into discovered menu/popover/dialog containers before scanning rest of window
                for c in kids.reversed() {
                    queue.insert((c, depth + 1, nextInPopup), at: 0)
                }
            } else {
                for c in kids {
                    queue.append((c, depth + 1, nextInPopup))
                }
            }
        }
    }

    // Strategy 1 (fastest & most accurate): focused element inside the newly opened menu/popover
    if let foc = focusedElement(appEl) {
        var cur = foc
        var menuRoot: AXUIElement? = nil
        for _ in 0..<6 {
            let r = axString(cur, kAXRoleAttribute)
            if r == "AXMenu" || r == "AXPopover" || r == "AXList" || r == "AXSheet" {
                menuRoot = cur
                break
            }
            guard let pObj = axAttr(cur, kAXParentAttribute) else { break }
            let p = pObj as! AXUIElement
            let pr = axString(p, kAXRoleAttribute)
            if pr == kAXWindowRole as String || pr == "AXWebArea" || pr == kAXApplicationRole as String {
                break
            }
            cur = p
        }
        if let mr = menuRoot {
            scanSubtree(mr, trustedMenuRoot: true, maxVisit: 800)
        } else {
            scanSubtree(cur, trustedMenuRoot: false, maxVisit: 800)
        }
    }

    // Strategy 2: scan primary window first (catches React/Radix portals), then extra windows
    if results.count < 2 {
        var roots: [AXUIElement] = [win]
        if let allWins = axAttr(appEl, kAXWindowsAttribute) as? [AXUIElement] {
            for w in allWins {
                if !CFEqual(w, win) { roots.append(w) }
            }
        }
        for root in roots {
            scanSubtree(root, trustedMenuRoot: false, maxVisit: 3500)
            if results.count >= 2 { break }
        }
    }

    return results
}

func expandModelSubmenuIfPresent(appEl: AXUIElement) -> Bool {
    guard let foc = focusedElement(appEl) else { return false }
    var cur = foc
    for _ in 0..<5 {
        guard let pObj = axAttr(cur, kAXParentAttribute) else { break }
        let p = pObj as! AXUIElement
        let pr = axString(p, kAXRoleAttribute)
        if pr == kAXWindowRole as String || pr == "AXWebArea" || pr == kAXApplicationRole as String {
            break
        }
        cur = p
    }
    var q: [AXUIElement] = [cur]
    var visited = 0
    while !q.isEmpty && visited < 180 {
        let el = q.removeFirst()
        visited += 1
        let r = axString(el, kAXRoleAttribute)
        if r == "AXMenuItem" || r == "AXButton" {
            let lbl = (axString(el, kAXTitleAttribute) + " " + axString(el, kAXDescriptionAttribute))
                .trimmingCharacters(in: .whitespacesAndNewlines)
                .lowercased()
            if lbl == "选择模型" || lbl == "select model" || lbl.hasPrefix("选择模型 ") || lbl.hasPrefix("select model ") {
                if let f = axFrame(el), f.width > 10, f.height > 10 {
                    let pt = CGPoint(x: f.midX, y: f.midY)
                    if let src = CGEventSource(stateID: .hidSystemState) {
                        CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
                        usleep(70_000)
                    }
                    syntheticClick(at: pt)
                    usleep(280_000)
                    return true
                }
            }
        }
        for c in axChildren(el) { q.append(c) }
    }
    return false
}

struct NewSessionResult {
    let strategy: String
    let errorCode: String?
    let errorMessage: String?
}

// 只接受带完整项目名的新建操作，避免同名片段、无标签按钮或归档操作被误选。
func matchesCodexProjectChat(_ labels: [String], project: String) -> Bool {
    let allowed: Set<String> = [
        "在 \(project) 中开始新对话", "在 \(project) 中开始新聊天", "在 \(project) 中创建新聊天",
        "start new chat in \(project)", "new chat in \(project)", "new thread in \(project)"
    ]
    return labels.contains(where: allowed.contains) && !labels.contains { label in
        !allowed.contains(label) && ["归档", "删除", "archive", "delete"].contains(where: label.contains)
    }
}

// 执行前重新读取控件，只向已确认的新建按钮发送辅助功能操作，不点击屏幕坐标。
func pressCodexProjectChat(_ button: AXUIElement, project: String) -> NewSessionResult {
    let labels = [kAXTitleAttribute, kAXDescriptionAttribute, kAXHelpAttribute].map {
        axString(button, $0).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    }
    guard matchesCodexProjectChat(labels, project: project),
          AXUIElementPerformAction(button, kAXPressAction as CFString) == .success else {
        return NewSessionResult(strategy: "", errorCode: "project_new_session_not_found",
                                errorMessage: "无法确认或操作 Codex 项目「\(project)」的新建按钮，已停止发送")
    }
    usleep(420_000)
    return NewSessionResult(strategy: "ax_codex_project_new_session", errorCode: nil, errorMessage: nil)
}

func triggerNewSessionInWindow(
    win: AXUIElement,
    bundleId: String,
    projectHint: String,
    matchedWindowTitle: String = "",
    strictProject: Bool = false
) -> NewSessionResult {
    let cleanHint = projectHint.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    #if arch(x86_64)
    let exactCodexAction = bundleId == "com.openai.codex"
    #else
    let exactCodexAction = false
    #endif
    let winFrame = axFrame(win)
    let sidebarMaxX = winFrame.map { $0.minX + max(360.0, $0.width * 0.42) } ?? 480.0
    let searchRoot = findSidebarGroup(win) ?? win

    // 1. If a target project name was specified (e.g. "Office" or "设备维护"):
    //    Use sidebar-first DFS with spatial pruning so a huge open chat transcript in the
    //    right-hand pane (thousands of AX nodes) can never exhaust the visit budget before
    //    reaching the left sidebar's project buttons.
    if !cleanHint.isEmpty {
        var directBtn: AXUIElement? = nil
        var directScore = -1
        var dStack: [(AXUIElement, Int)] = [(searchRoot, 0)]
        var dVisited = 0
        while let (el, depth) = dStack.popLast(), dVisited < 6000 {
            dVisited += 1
            if depth > 42 { continue }
            if depth > 0 && isStrictlyRightOfSidebar(el, sidebarMaxX: sidebarMaxX) {
                continue
            }
            let role = axString(el, kAXRoleAttribute)
            if role == kAXButtonRole as String || role == "AXLink" {
                let allTexts = [
                    axString(el, kAXTitleAttribute),
                    axString(el, kAXDescriptionAttribute),
                    axString(el, kAXHelpAttribute),
                ].map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }.filter { !$0.isEmpty }
                if exactCodexAction {
                    if matchesCodexProjectChat(allTexts, project: cleanHint) {
                        directBtn = el
                        break
                    }
                }
                for txt in allTexts where !exactCodexAction {
                    let hasProj = txt.contains(cleanHint)
                    let isNewAction = txt.contains("开始新聊天") || txt.contains("创建新聊天") || txt.contains("新聊天")
                        || txt.contains("新建会话") || txt.contains("新线程")
                        || txt.contains("new chat") || txt.contains("new thread")
                        || txt.contains("new conversation")
                    if hasProj && isNewAction {
                        var sc = 100
                        if txt == "在 \(cleanHint) 中开始新聊天"
                            || txt == "在 \(cleanHint) 中创建新聊天"
                            || txt == "start new chat in \(cleanHint)"
                            || txt == "new chat in \(cleanHint)"
                            || txt == "new thread in \(cleanHint)"
                        {
                            sc = 120
                        }
                        if sc > directScore {
                            directScore = sc
                            directBtn = el
                            if sc >= 120 { break }
                        }
                    }
                }
                if directScore >= 120 { break }
            }
            for c in axChildren(el).reversed() { dStack.append((c, depth + 1)) }
        }

        if let btn = directBtn {
            if exactCodexAction {
                return pressCodexProjectChat(btn, project: cleanHint)
            }
            let initialFrame = axFrame(btn)
            if initialFrame == nil || (initialFrame!.height <= 4 || initialFrame!.width <= 4) {
                _ = AXUIElementPerformAction(btn, "AXScrollToVisible" as CFString)
                usleep(180_000)
            } else {
                _ = AXUIElementPerformAction(btn, "AXScrollToVisible" as CFString)
                usleep(100_000)
            }
            if let f = axFrame(btn), f.width > 4, f.height > 4 {
                if let src = CGEventSource(stateID: .hidSystemState) {
                    let pt = CGPoint(x: f.midX, y: f.midY)
                    CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
                    usleep(120_000)
                }
                // Prefer real synthetic click on the revealed project "+" button (Electron/React ignores AXPress on some hover buttons)
                syntheticClick(at: CGPoint(x: f.midX, y: f.midY))
                usleep(420_000)
                return NewSessionResult(strategy: "ax_project_direct_new_session", errorCode: nil, errorMessage: nil)
            } else if pressElementOrClick(btn) {
                usleep(420_000)
                return NewSessionResult(strategy: "ax_project_direct_new_session", errorCode: nil, errorMessage: nil)
            }
        }

        // 2. Fallback: locate the project row in the left sidebar (DFS + spatial pruning),
        //    hover it to reveal any hover-only "+" button.
        var projEl: AXUIElement? = nil
        var projFrame: CGRect? = nil
        var projScore = -1
        var pStack: [(AXUIElement, Int)] = [(searchRoot, 0)]
        var pVisited = 0
        while let (el, depth) = pStack.popLast(), pVisited < 5000 {
            pVisited += 1
            if depth > 36 { continue }
            if depth > 0 && isStrictlyRightOfSidebar(el, sidebarMaxX: sidebarMaxX) {
                continue
            }
            if let f = axFrame(el), f.width > 8, f.height > 8, f.midX <= sidebarMaxX {
                let texts = [
                    axString(el, kAXTitleAttribute),
                    axString(el, kAXDescriptionAttribute),
                    axString(el, kAXValueAttribute),
                ].map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }.filter { !$0.isEmpty }
                for txt in texts {
                    var sc = -1
                    if txt == cleanHint {
                        sc = 100
                    } else if txt.hasPrefix(cleanHint + " ") || txt.contains(cleanHint) {
                        sc = 75
                    }
                    if sc > projScore {
                        projScore = sc
                        projEl = el
                        projFrame = f
                        if sc >= 100 { break }
                    }
                }
                if projScore >= 100 { break }
            }
            for c in axChildren(el).reversed() { pStack.append((c, depth + 1)) }
        }

        if let pEl = projEl, let pf = projFrame {
            _ = AXUIElementPerformAction(pEl, "AXScrollToVisible" as CFString)
            usleep(100_000)
            let updatedFrame = axFrame(pEl) ?? pf
            if let src = CGEventSource(stateID: .hidSystemState) {
                let hoverPt = CGPoint(x: updatedFrame.midX, y: updatedFrame.midY)
                CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: hoverPt, mouseButton: .left)?.post(tap: .cghidEventTap)
                usleep(160_000)
            }
            let rowNewLabels: Set<String> = [
                "new thread", "new chat", "new conversation", "start new thread",
                "新线程", "新聊天", "新建会话", "新建对话", "新对话", "+"
            ]
            var rowBtn: AXUIElement? = nil
            var rowBtnScore = -1
            var rStack: [(AXUIElement, Int)] = [(searchRoot, 0)]
            var rVisited = 0
            while let (el, depth) = rStack.popLast(), rVisited < 5000 {
                rVisited += 1
                if depth > 36 { continue }
                if depth > 0 && isStrictlyRightOfSidebar(el, sidebarMaxX: sidebarMaxX) {
                    continue
                }
                let role = axString(el, kAXRoleAttribute)
                if role == kAXButtonRole as String || role == "AXLink" {
                    if let f = axFrame(el), f.width > 6, f.height > 6, f.width <= 120,
                       f.midX <= sidebarMaxX, abs(f.midY - updatedFrame.midY) <= 24.0
                    {
                        let t = axString(el, kAXTitleAttribute).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
                        let d = axString(el, kAXDescriptionAttribute).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
                        let help = axString(el, kAXHelpAttribute).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
                        let all = [t, d, help]
                        if exactCodexAction {
                            if matchesCodexProjectChat(all, project: cleanHint) {
                                return pressCodexProjectChat(el, project: cleanHint)
                            }
                            continue
                        }
                        var sc = -1
                        if all.contains(where: { rowNewLabels.contains($0) }) {
                            sc = 100
                        } else if all.contains(where: { $0.contains("开始新聊天") || $0.contains("创建新聊天") || $0.contains("new thread") || $0.contains("new chat") || $0.contains("新线程") || $0.contains("新建") }) {
                            sc = 90
                        } else if f.minX >= updatedFrame.maxX - 40 && f.width <= 36 && f.height <= 36 {
                            sc = 60
                        }
                        if sc > rowBtnScore {
                            rowBtnScore = sc
                            rowBtn = el
                            if sc >= 100 { break }
                        }
                    }
                }
                for c in axChildren(el).reversed() { rStack.append((c, depth + 1)) }
            }
            if let btn = rowBtn, let bf = axFrame(btn) {
                syntheticClick(at: CGPoint(x: bf.midX, y: bf.midY))
                usleep(400_000)
                return NewSessionResult(strategy: "ax_project_new_session", errorCode: nil, errorMessage: nil)
            }
        }

        // Safety guard: if the user explicitly requested a project, and this window itself
        // does NOT already belong to that project (e.g. Codex Desktop's single "ChatGPT"
        // window holding multiple projects), NEVER silently fall back to global Cmd+N which
        // would create the thread in the wrong default project!
        let windowAlreadyMatchesProject = !matchedWindowTitle.isEmpty
            && windowMatchScore(windowTitle: matchedWindowTitle, hint: cleanHint) >= 50
        if exactCodexAction || strictProject || !windowAlreadyMatchesProject {
            return NewSessionResult(
                strategy: "",
                errorCode: "project_new_session_not_found",
                errorMessage: "未在桌面端侧边栏找到项目「\(projectHint)」的新建会话按钮，已中止发送以免误发到其他项目（请确认左侧边栏已展开）"
            )
        }
    }

    let exactNewLabels: Set<String> = [
        "new conversation", "new chat", "new thread", "start new chat",
        "新聊天", "新建会话", "新建对话", "新对话", "发起新对话", "开启新对话"
    ]
    var bestBtn: AXUIElement? = nil
    var bestScore = -1
    var queue: [(AXUIElement, Int)] = [(win, 0)]
    var visited = 0
    while !queue.isEmpty && visited < 4000 {
        let (el, depth) = queue.removeFirst()
        visited += 1
        if depth > 26 { continue }
        let role = axString(el, kAXRoleAttribute)
        if role == kAXButtonRole as String || role == "AXLink" || role == "AXMenuItem" {
            let t = axString(el, kAXTitleAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
            let d = axString(el, kAXDescriptionAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
            let lowT = t.lowercased()
            let lowD = d.lowercased()
            var score = -1
            if exactNewLabels.contains(lowT) || exactNewLabels.contains(lowD) {
                score = 100
            } else if lowT.hasPrefix("new conversation") || lowD.hasPrefix("new conversation")
                || lowT.hasPrefix("new chat") || lowD.hasPrefix("new chat")
                || lowT.hasPrefix("新聊天") || lowD.hasPrefix("新聊天")
                || lowT.hasPrefix("新建对话") || lowD.hasPrefix("新建对话")
                || lowT.hasPrefix("新建会话") || lowD.hasPrefix("新建会话")
            {
                score = 80
            }
            if score > bestScore {
                if let f = axFrame(el), f.width > 0, f.height > 0 {
                    bestScore = score
                    bestBtn = el
                    if score >= 100 { break }
                }
            }
        }
        for c in axChildren(el) {
            queue.append((c, depth + 1))
        }
    }
    if let btn = bestBtn {
        if pressElementOrClick(btn) {
            usleep(280_000)
            return NewSessionResult(strategy: "ax_new_session", errorCode: nil, errorMessage: nil)
        }
    }
    // Fallback: Cmd+N (kVK_ANSI_N = 0x2D)
    sendKey(keyCode: 0x2D, flags: .maskCommand)
    usleep(280_000)
    return NewSessionResult(strategy: "cmd_n_new_session", errorCode: nil, errorMessage: nil)
}

func pressElementOrClick(_ el: AXUIElement) -> Bool {
    if AXUIElementPerformAction(el, kAXPressAction as CFString) == .success {
        return true
    }
    if let f = axFrame(el), f.width > 4, f.height > 4 {
        syntheticClick(at: CGPoint(x: f.midX, y: f.midY))
        return true
    }
    return false
}

struct LivePromptMatch {
    let kind: String
    let title: String
    let isMultiSelect: Bool
    let options: [(el: AXUIElement, info: PromptOptionInfo)]
    let actions: [(el: AXUIElement, info: PromptActionInfo)]
}

func elementLabel(_ el: AXUIElement) -> String {
    let t = axString(el, kAXTitleAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
    if !t.isEmpty { return t }
    let d = axString(el, kAXDescriptionAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
    if !d.isEmpty { return d }
    let v = axString(el, kAXValueAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
    if !v.isEmpty && v.count < 160 { return v }
    return ""
}

func elementIsSelected(_ el: AXUIElement) -> Bool {
    if let num = axAttr(el, kAXValueAttribute) as? NSNumber {
        return num.intValue != 0
    }
    if axBool(el, kAXSelectedAttribute) {
        return true
    }
    return false
}

func isApproveLabel(_ s: String) -> Bool {
    let low = s.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
    if low.isEmpty || low.count > 40 { return false }
    let exacts = ["allow", "approve", "accept", "proceed", "run", "confirm", "always allow", "allow once", "allow always", "yes", "continue", "允许", "批准", "同意", "确认", "继续", "执行", "始终允许", "本次允许"]
    return exacts.contains(low) || low.hasPrefix("allow ") || low.hasPrefix("approve ") || low.hasPrefix("允许")
}

func isDenyLabel(_ s: String) -> Bool {
    let low = s.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
    if low.isEmpty || low.count > 40 { return false }
    let exacts = ["deny", "reject", "decline", "cancel", "no", "skip", "dismiss", "拒绝", "取消", "跳过", "不允许"]
    return exacts.contains(low) || low.hasPrefix("deny ") || low.hasPrefix("reject ")
}

func isSubmitLabel(_ s: String) -> Bool {
    let low = s.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
    if low.isEmpty || low.count > 32 { return false }
    let exacts = ["submit", "proceed", "confirm", "done", "next", "send", "提交", "确认", "完成", "下一步"]
    return exacts.contains(low)
}

func inspectInteractivePrompt(win: AXUIElement) -> LivePromptMatch? {
    var radioGroups: [String: [(AXUIElement, String, Bool, CGRect)]] = [:]
    var checkGroups: [String: [(AXUIElement, String, Bool, CGRect)]] = [:]
    var buttons: [(AXUIElement, String, CGRect)] = []
    var headings: [(String, CGRect)] = []

    var queue: [(AXUIElement, Int, String)] = [(win, 0, "root")]
    var visited = 0
    let maxNodes = 9000

    while !queue.isEmpty && visited < maxNodes {
        let (el, depth, parentKey) = queue.removeFirst()
        visited += 1
        if depth > 36 { continue }

        let role = axString(el, kAXRoleAttribute)
        let frame = axFrame(el) ?? .zero

        if role == kAXRadioButtonRole as String {
            let lbl = elementLabel(el)
            if !lbl.isEmpty && frame.width > 12 && frame.height > 10 {
                let colKey = "col:\(Int(frame.minX / 60.0))"
                radioGroups[parentKey, default: []].append((el, lbl, elementIsSelected(el), frame))
                radioGroups[colKey, default: []].append((el, lbl, elementIsSelected(el), frame))
            }
        } else if role == kAXCheckBoxRole as String {
            let lbl = elementLabel(el)
            if !lbl.isEmpty && frame.width > 12 && frame.height > 10 {
                let colKey = "col:\(Int(frame.minX / 60.0))"
                checkGroups[parentKey, default: []].append((el, lbl, elementIsSelected(el), frame))
                checkGroups[colKey, default: []].append((el, lbl, elementIsSelected(el), frame))
            }
        } else if role == kAXButtonRole as String {
            let lbl = elementLabel(el)
            if !lbl.isEmpty && frame.width > 16 && frame.height > 14 {
                buttons.append((el, lbl, frame))
            }
        } else if role == kAXStaticTextRole as String || role == "AXHeading" {
            let lbl = elementLabel(el)
            if lbl.count >= 4 && lbl.count <= 220 && frame.height > 8 {
                headings.append((lbl, frame))
            }
        }

        let children = axChildren(el)
        if !children.isEmpty {
            let nextParent = "\(depth):\(visited)"
            for c in children {
                queue.append((c, depth + 1, nextParent))
            }
        }
    }

    // 1. Check for interactive radio/checkbox choice cards (2..8 options),
    //    strictly filtering out repeated message-action toggles (e.g. "朗读", "Copy", "Good response", "答得好")
    //    and IDE view/diff mode toggles (e.g. "Display the source diff" / "Display the rich diff").
    let ignoredLabels: Set<String> = [
        "good response", "bad response", "thumbs up", "thumbs down",
        "like", "dislike", "helpful", "not helpful",
        "答得好", "答得不好", "好评", "差评", "点赞", "点踩", "有帮助", "没有帮助",
        "read aloud", "stop reading", "listen", "speak",
        "朗读", "停止朗读", "复制", "copy", "share", "分享", "收藏", "bookmark", "pin", "置顶",
        "display the source diff", "display the rich diff", "source diff", "rich diff",
        "inline diff", "side by side", "split view", "unified view", "preview", "code", "raw", "rendered"
    ]
    func isIgnoredToggleLabel(_ raw: String) -> Bool {
        let norm = raw.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        if ignoredLabels.contains(norm) { return true }
        if norm.contains("source diff") || norm.contains("rich diff") || norm.contains("答得好") || norm.contains("答得不好") {
            return true
        }
        return false
    }
    func filterChoiceGroup(_ grp: [(AXUIElement, String, Bool, CGRect)]) -> [(AXUIElement, String, Bool, CGRect)]? {
        let cleaned = grp.filter { !isIgnoredToggleLabel($0.1) }
        guard cleaned.count >= 2 && cleaned.count <= 8 else { return nil }
        // Real choice options must have distinct labels (never 4x identical "朗读" buttons)
        let uniqueLabels = Set(cleaned.map { $0.1.lowercased().trimmingCharacters(in: .whitespacesAndNewlines) })
        guard uniqueLabels.count >= 2 && uniqueLabels.count == cleaned.count else { return nil }
        // Options in a real choice card are vertically stacked (not horizontal icon pairs on the same row)
        let ys = cleaned.map { $0.3.minY }
        let xs = cleaned.map { $0.3.minX }
        guard let minY = ys.min(), let maxY = ys.max(), let minX = xs.min(), let maxX = xs.max() else {
            return nil
        }
        if (maxY - minY) < 16 || (maxY - minY) > 460 {
            return nil
        }
        if (maxX - minX) > 48 {
            return nil
        }
        return cleaned
    }
    let validRadios = radioGroups.values.compactMap(filterChoiceGroup)
    let validChecks = checkGroups.values.compactMap(filterChoiceGroup)
    let bestRadio = validRadios.max(by: { $0.count < $1.count })
    let bestCheck = validChecks.max(by: { $0.count < $1.count })
    if let chosenGroup = bestRadio ?? bestCheck {
        let isMulti = (bestRadio == nil)
        let topY = chosenGroup.map { $0.3.minY }.min() ?? 0
        let bottomY = chosenGroup.map { $0.3.maxY }.max() ?? topY
        let leftX = chosenGroup.map { $0.3.minX }.min() ?? 0
        var liveActions: [(AXUIElement, PromptActionInfo)] = []
        for (btnEl, btnLbl, btnFrame) in buttons {
            // Action buttons (Submit / Confirm / Skip) live directly below the choice list within 240px
            let dy = btnFrame.minY - bottomY
            if dy >= -20 && dy <= 240 && abs(btnFrame.minX - leftX) < 420 {
                if isSubmitLabel(btnLbl) {
                    liveActions.append((btnEl, PromptActionInfo(id: "submit", label: btnLbl)))
                } else if isDenyLabel(btnLbl) {
                    liveActions.append((btnEl, PromptActionInfo(id: "deny", label: btnLbl)))
                }
            }
        }
        // Require at least one Submit / Skip / Deny action button nearby so random checkboxes are never mistaken for a choice prompt
        if !liveActions.isEmpty {
            let nearTitle = headings
                .filter { $0.1.minY <= topY && (topY - $0.1.minY) < 160 && abs($0.1.minX - leftX) < 260 }
                .sorted(by: { abs(topY - $0.1.minY) < abs(topY - $1.1.minY) })
                .first?.0 ?? "请选择一个选项"

            var liveOpts: [(AXUIElement, PromptOptionInfo)] = []
            for (idx, item) in chosenGroup.enumerated() {
                liveOpts.append((item.0, PromptOptionInfo(index: idx, label: item.1, selected: item.2)))
            }
            return LivePromptMatch(kind: "choice", title: nearTitle, isMultiSelect: isMulti, options: liveOpts, actions: liveActions)
        }
    }

    // 2. Check for tool / command approval dialogs (Allow + Deny pair)
    let approveBtn = buttons.first(where: { isApproveLabel($0.1) })
    let denyBtn = buttons.first(where: { isDenyLabel($0.1) })
    if let ap = approveBtn, let dn = denyBtn, abs(ap.2.minY - dn.2.minY) < 120 {
        let topY = min(ap.2.minY, dn.2.minY)
        let nearTitle = headings
            .filter { $0.1.minY <= topY && (topY - $0.1.minY) < 180 }
            .sorted(by: { abs(topY - $0.1.minY) < abs(topY - $1.1.minY) })
            .first?.0 ?? "等待你确认执行操作"
        return LivePromptMatch(
            kind: "approval",
            title: nearTitle,
            isMultiSelect: false,
            options: [],
            actions: [
                (ap.0, PromptActionInfo(id: "approve", label: ap.1)),
                (dn.0, PromptActionInfo(id: "deny", label: dn.1)),
            ]
        )
    }

    return nil
}

struct PromptAnswerItem: Decodable {
    let indices: [Int]?
    let labels: [String]?
    let custom: String?
}

func normalizeChoiceText(_ raw: String) -> String {
    var s = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    for prefix in ["(recommended)", "recommended:", "推荐:", "（推荐）", "(推荐)"] {
        if s.hasPrefix(prefix) {
            s = String(s.dropFirst(prefix.count)).trimmingCharacters(in: .whitespacesAndNewlines)
        }
    }
    if let range = s.range(of: #"^\d+[\.\)\s、]+"#, options: .regularExpression) {
        s.removeSubrange(range)
    }
    return s.trimmingCharacters(in: .whitespacesAndNewlines)
}

func pressOrClick(_ el: AXUIElement, frame: CGRect) {
    let err = AXUIElementPerformAction(el, kAXPressAction as CFString)
    if err != .success && frame.width > 4 && frame.height > 4 {
        syntheticClick(at: CGPoint(x: frame.midX, y: frame.midY))
    }
}

func clickOptionByLabel(win: AXUIElement, targetLabel: String) -> Bool {
    let normTarget = normalizeChoiceText(targetLabel)
    guard !normTarget.isEmpty else { return false }
    let shortTarget = String(normTarget.prefix(24))

    var queue: [(AXUIElement, Int)] = [(win, 0)]
    var visited = 0
    let maxNodes = 9000
    var bestMatch: (score: Int, el: AXUIElement, frame: CGRect)? = nil

    while !queue.isEmpty && visited < maxNodes {
        let (el, depth) = queue.removeFirst()
        visited += 1
        if depth > 40 { continue }

        let role = axString(el, kAXRoleAttribute)
        let frame = axFrame(el) ?? .zero
        let isClickableRole = (
            role == kAXRadioButtonRole as String ||
            role == kAXCheckBoxRole as String ||
            role == kAXButtonRole as String ||
            role == kAXStaticTextRole as String ||
            role == kAXGroupRole as String
        )
        if isClickableRole && frame.width > 12 && frame.height > 10 {
            let lbl = elementLabel(el)
            if !lbl.isEmpty && lbl.count <= 400 {
                let normLbl = normalizeChoiceText(lbl)
                var score = 0
                if normLbl == normTarget {
                    score = 100
                } else if normLbl.contains(normTarget) || normTarget.contains(normLbl) {
                    if normLbl.count >= 6 { score = 80 }
                } else if shortTarget.count >= 8 && normLbl.contains(shortTarget) {
                    score = 70
                }
                if score > 0 {
                    if role == kAXRadioButtonRole as String || role == kAXCheckBoxRole as String {
                        score += 20
                    } else if role == kAXButtonRole as String {
                        score += 15
                    } else if role == kAXStaticTextRole as String {
                        score += 5
                    }
                    if bestMatch == nil || score > bestMatch!.score {
                        bestMatch = (score, el, frame)
                    }
                }
            }
        }

        let children = axChildren(el)
        if !children.isEmpty {
            for c in children {
                queue.append((c, depth + 1))
            }
        }
    }

    guard let hit = bestMatch else { return false }
    if axString(hit.el, kAXRoleAttribute) == kAXStaticTextRole as String && hit.frame.width > 4 && hit.frame.height > 4 {
        syntheticClick(at: CGPoint(x: hit.frame.midX, y: hit.frame.midY))
    } else {
        pressOrClick(hit.el, frame: hit.frame)
    }
    return true
}

func clickPromptActionButton(win: AXUIElement, keywords: [String]) -> String? {
    var queue: [(AXUIElement, Int)] = [(win, 0)]
    var visited = 0
    let maxNodes = 9000
    var candidate: (AXUIElement, String, CGRect)? = nil

    while !queue.isEmpty && visited < maxNodes {
        let (el, depth) = queue.removeFirst()
        visited += 1
        if depth > 40 { continue }

        let role = axString(el, kAXRoleAttribute)
        if role == kAXButtonRole as String {
            let lbl = elementLabel(el)
            let low = lbl.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            let frame = axFrame(el) ?? .zero
            if !low.isEmpty && low.count <= 32 && frame.width > 16 && frame.height > 14 {
                if keywords.contains(where: { low == $0 || low.hasPrefix($0 + " ") }) {
                    candidate = (el, lbl, frame)
                }
            }
        }
        for c in axChildren(el) {
            queue.append((c, depth + 1))
        }
    }

    guard let hit = candidate else { return nil }
    pressOrClick(hit.0, frame: hit.2)
    return hit.1
}

func sendSubmitKey(shortcut: String) {
    // kVK_Return = 0x24
    switch shortcut {
    case "alt+enter":
        sendKey(keyCode: 0x24, flags: .maskAlternate)
    case "cmd+enter":
        sendKey(keyCode: 0x24, flags: .maskCommand)
    case "ctrl+enter":
        sendKey(keyCode: 0x24, flags: .maskControl)
    default:
        sendKey(keyCode: 0x24, flags: [])
    }
}

func typeUnicodeFast(_ text: String) {
    let src = CGEventSource(stateID: .privateState)
    let normalized = text.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
    let lines = normalized.components(separatedBy: "\n")
    for (lineIdx, line) in lines.enumerated() {
        if lineIdx > 0 {
            // Shift+Return inserts a newline in chat composers without submitting
            sendKey(keyCode: 0x24, flags: .maskShift)
            usleep(12_000)
        }
        let units = Array(line.utf16)
        var offset = 0
        let chunkMax = 16
        while offset < units.count {
            var end = min(offset + chunkMax, units.count)
            // Never split a UTF-16 surrogate pair across two events
            if end < units.count && (units[end - 1] & 0xFC00) == 0xD800 {
                end -= 1
                if end == offset { end = min(offset + 2, units.count) }
            }
            var chunk = Array(units[offset..<end])
            if let down = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: true),
               let up = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: false) {
                down.flags = []
                up.flags = []
                down.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: &chunk)
                up.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: &chunk)
                down.post(tap: .cghidEventTap)
                usleep(4_000)
                up.post(tap: .cghidEventTap)
                usleep(6_000)
            }
            offset = end
        }
    }
}

func pasteText(_ text: String, appEl: AXUIElement, targetEl: AXUIElement?, autoSend: Bool, submitShortcut: String = "") -> Bool {
    // Allow focus/activation transition to settle before injecting text.
    usleep(100_000)

    let beforeVal: String? = targetEl.map { axString($0, kAXValueAttribute) }

    // For normal messages (<= 600 UTF-16 units), inject directly via CGEvent Unicode
    // without touching the system clipboard at all — completely immune to RustDesk,
    // Universal Clipboard, or clipboard managers overwriting NSPasteboard mid-paste.
    if text.utf16.count <= 600 {
        typeUnicodeFast(text)
        let verified = waitForPasteCommit(targetEl: targetEl, beforeVal: beforeVal, timeoutMs: 240)
        if !verified {
            usleep(140_000)
        } else {
            usleep(80_000)
        }
        if autoSend {
            usleep(100_000)
            sendSubmitKey(shortcut: submitShortcut)
        }
        return verified
    }

    // Long text (> 600 UTF-16 units): use NSPasteboard + Cmd+V with post-paste content check
    let pb = NSPasteboard.general
    let snapshot = snapshotPasteboard(pb)

    var changeAfterSet = writePlainTextToPasteboard(pb, text: text)
    usleep(25_000)

    if pb.string(forType: .string) != text {
        changeAfterSet = writePlainTextToPasteboard(pb, text: text)
        usleep(15_000)
    }

    if !triggerMenuPaste(appEl) {
        // kVK_ANSI_V = 0x09
        sendKey(keyCode: 0x09, flags: .maskCommand)
    }

    let verified = waitForPasteCommit(targetEl: targetEl, beforeVal: beforeVal, timeoutMs: 360)

    if !verified {
        usleep(260_000)
    } else {
        usleep(160_000)
    }

    // Safety guard: if the editor exposes AXValue and it clearly does NOT contain our text
    // (e.g. external clipboard sync replaced the pasteboard), abort autoSend rather than
    // sending stale content to the wrong agent.
    var safeToSend = true
    if verified, let el = targetEl {
        let afterVal = axString(el, kAXValueAttribute).trimmingCharacters(in: .whitespacesAndNewlines)
        let probe = String(text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(12))
        if !afterVal.isEmpty && !probe.isEmpty && !afterVal.contains(probe) {
            safeToSend = false
        }
    }

    if autoSend && safeToSend {
        usleep(120_000)
        sendSubmitKey(shortcut: submitShortcut)
    }

    if pb.changeCount == changeAfterSet && pb.string(forType: .string) == text {
        restorePasteboard(pb, snapshot: snapshot)
    }
    return verified && safeToSend
}

func findRunningApp(bundleId: String) -> NSRunningApplication? {
    let apps = NSRunningApplication.runningApplications(withBundleIdentifier: bundleId)
    return apps.first(where: { !$0.isTerminated })
}

func activateApp(_ app: NSRunningApplication) -> Bool {
    if !app.isActive {
        if let bid = app.bundleIdentifier, !bid.isEmpty {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/usr/bin/open")
            p.arguments = ["-b", bid]
            try? p.run()
            p.waitUntilExit()
            usleep(180_000)
            return true
        }
        _ = app.activate(options: [.activateAllWindows])
        usleep(220_000)
    }
    return true
}

func parseArgs() -> [String: String] {
    var result: [String: String] = [:]
    var i = 1
    let args = CommandLine.arguments
    while i < args.count {
        let a = args[i]
        if a.hasPrefix("--") {
            if i + 1 < args.count && !args[i + 1].hasPrefix("--") {
                result[a] = args[i + 1]
                i += 2
            } else {
                result[a] = "true"
                i += 1
            }
        } else {
            i += 1
        }
    }
    return result
}

let args = parseArgs()

if args["--check-permission"] != nil {
    let prompt = args["--prompt"] == "true"
    let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: prompt] as CFDictionary
    let trusted = AXIsProcessTrustedWithOptions(opts)
    emitJSON(InjectorOutput(
        ok: true,
        code: trusted ? "trusted" : "permission_required",
        message: trusted ? "Accessibility permission granted" : "Accessibility permission required",
        bundleId: nil,
        appName: nil,
        focusStrategy: nil,
        focusedRole: nil,
        focusedLabel: nil,
        trusted: trusted
    ))
}

guard let bundleId = args["--bundle-id"], !bundleId.isEmpty else {
    emitJSON(InjectorOutput(
        ok: false,
        code: "invalid_args",
        message: "Missing --bundle-id",
        bundleId: nil,
        appName: nil,
        focusStrategy: nil,
        focusedRole: nil,
        focusedLabel: nil,
        trusted: AXIsProcessTrusted()
    ), exitCode: 2)
}

if args["--inspect"] != nil {
    guard AXIsProcessTrusted() else {
        emitJSON(InjectorOutput(
            ok: false,
            code: "permission_required",
            message: "Accessibility permission required",
            bundleId: bundleId,
            appName: nil,
            focusStrategy: nil,
            focusedRole: nil,
            focusedLabel: nil,
            trusted: false
        ), exitCode: 3)
    }
    guard let app = findRunningApp(bundleId: bundleId) else {
        emitJSON(InjectorOutput(
            ok: false,
            code: "app_not_running",
            message: "Target application is not running",
            bundleId: bundleId,
            appName: nil,
            focusStrategy: nil,
            focusedRole: nil,
            focusedLabel: nil,
            trusted: true
        ), exitCode: 4)
    }
    let appEl = AXUIElementCreateApplication(app.processIdentifier)
    enableAppAccessibility(appEl)
    usleep(120_000)
    let win = primaryWindow(appEl)
    let wf = win.flatMap { axFrame($0) }
    let focused = focusedElement(appEl).map { describeElement($0, windowFrame: wf).0 }
    let candidates = win.map { collectCandidates(root: $0, windowFrame: wf).prefix(12).map { $0.1 } } ?? []
    emitJSON(InspectOutput(
        ok: true,
        code: "ok",
        message: "Inspected \(candidates.count) candidates",
        bundleId: bundleId,
        appName: app.localizedName,
        windowFrame: wf.map { [Double($0.origin.x), Double($0.origin.y), Double($0.size.width), Double($0.size.height)] },
        focusedElement: focused,
        candidates: Array(candidates)
    ))
}

if args["--inspect-prompt"] != nil {
    guard AXIsProcessTrusted() else {
        emitJSON(PromptInspectOutput(
            ok: false, found: false, kind: nil, title: nil, isMultiSelect: false,
            options: [], actions: [], appName: nil, message: "Accessibility permission required"
        ), exitCode: 3)
    }
    guard let app = findRunningApp(bundleId: bundleId) else {
        emitJSON(PromptInspectOutput(
            ok: true, found: false, kind: nil, title: nil, isMultiSelect: false,
            options: [], actions: [], appName: nil, message: "Target app not running"
        ))
    }
    let appEl = AXUIElementCreateApplication(app.processIdentifier)
    enableAppAccessibility(appEl)
    usleep(80_000)
    guard let win = primaryWindow(appEl) else {
        emitJSON(PromptInspectOutput(
            ok: true, found: false, kind: nil, title: nil, isMultiSelect: false,
            options: [], actions: [], appName: app.localizedName, message: "No primary window"
        ))
    }
    if let match = inspectInteractivePrompt(win: win) {
        emitJSON(PromptInspectOutput(
            ok: true,
            found: true,
            kind: match.kind,
            title: match.title,
            isMultiSelect: match.isMultiSelect,
            options: match.options.map { $0.info },
            actions: match.actions.map { $0.info },
            appName: app.localizedName,
            message: "Found interactive prompt"
        ))
    } else {
        emitJSON(PromptInspectOutput(
            ok: true, found: false, kind: nil, title: nil, isMultiSelect: false,
            options: [], actions: [], appName: app.localizedName, message: "No interactive prompt visible"
        ))
    }
}

if args["--respond-prompt"] != nil {
    guard AXIsProcessTrusted() else {
        emitJSON(PromptRespondOutput(ok: false, code: "permission_required", message: "Accessibility permission required", strategy: nil), exitCode: 3)
    }
    guard let app = findRunningApp(bundleId: bundleId) else {
        emitJSON(PromptRespondOutput(ok: false, code: "app_not_running", message: "Target application is not running", strategy: nil), exitCode: 4)
    }
    _ = activateApp(app)
    let appEl = AXUIElementCreateApplication(app.processIdentifier)
    enableAppAccessibility(appEl)
    usleep(120_000)
    let respondAction = (args["--respond-action"] ?? "select").lowercased()
    let indicesRaw = (args["--option-indices"] ?? "").split(separator: ",").compactMap { Int($0.trimmingCharacters(in: .whitespaces)) }
    let labelHint = (args["--option-label"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    let answersJsonRaw = args["--answers-json"] ?? ""

    guard let win = primaryWindow(appEl) else {
        emitJSON(PromptRespondOutput(ok: false, code: "no_window", message: "未找到目标应用主窗口", strategy: nil), exitCode: 6)
    }

    // Multi-question / label-driven AX responder (supports Antigravity ask_question modals rendered as buttons or radios)
    if !answersJsonRaw.isEmpty,
       let data = answersJsonRaw.data(using: .utf8),
       let answers = try? JSONDecoder().decode([PromptAnswerItem].self, from: data),
       !answers.isEmpty {
        var clickedSummary: [String] = []
        for (qIdx, ans) in answers.enumerated() {
            let labels = ans.labels ?? []
            var hitInQuestion = false
            for lbl in labels {
                if clickOptionByLabel(win: win, targetLabel: lbl) {
                    clickedSummary.append(lbl)
                    hitInQuestion = true
                    usleep(120_000)
                }
            }
            if hitInQuestion && qIdx < answers.count - 1 {
                if clickPromptActionButton(win: win, keywords: ["next", "continue", "下一步", "继续"]) != nil {
                    usleep(220_000)
                }
            }
        }
        if !clickedSummary.isEmpty {
            usleep(150_000)
            _ = clickPromptActionButton(win: win, keywords: ["submit", "confirm", "done", "proceed", "send", "提交", "确认", "完成"])
            emitJSON(PromptRespondOutput(
                ok: true,
                code: "ok",
                message: "已在桌面端选择并提交（\(clickedSummary.count) 项）",
                strategy: "ax_answers_submit"
            ))
        }
    }

    guard let match = inspectInteractivePrompt(win: win) else {
        emitJSON(PromptRespondOutput(ok: false, code: "prompt_not_found", message: "未在桌面端检测到待确认弹窗", strategy: nil), exitCode: 6)
    }

    if respondAction == "approve" || respondAction == "deny" || respondAction == "submit" {
        if let act = match.actions.first(where: { $0.info.id == respondAction }) {
            let err = AXUIElementPerformAction(act.el, kAXPressAction as CFString)
            if err == .success {
                emitJSON(PromptRespondOutput(ok: true, code: "ok", message: "已点击「\(act.info.label)」", strategy: "ax_press:\(respondAction)"))
            }
            if let f = axFrame(act.el) {
                syntheticClick(at: CGPoint(x: f.midX, y: f.midY))
                emitJSON(PromptRespondOutput(ok: true, code: "ok", message: "已点击「\(act.info.label)」", strategy: "ax_click:\(respondAction)"))
            }
        }
        emitJSON(PromptRespondOutput(ok: false, code: "action_not_found", message: "未找到对应的操作按钮", strategy: nil), exitCode: 6)
    }

    var pressedLabels: [String] = []
    if !indicesRaw.isEmpty {
        for idx in indicesRaw {
            if let opt = match.options.first(where: { $0.info.index == idx }) {
                let err = AXUIElementPerformAction(opt.el, kAXPressAction as CFString)
                if err != .success, let f = axFrame(opt.el) {
                    syntheticClick(at: CGPoint(x: f.midX, y: f.midY))
                }
                pressedLabels.append(opt.info.label)
                usleep(90_000)
            }
        }
    } else if !labelHint.isEmpty {
        if let opt = match.options.first(where: { $0.info.label.localizedCaseInsensitiveContains(labelHint) }) {
            let err = AXUIElementPerformAction(opt.el, kAXPressAction as CFString)
            if err != .success, let f = axFrame(opt.el) {
                syntheticClick(at: CGPoint(x: f.midX, y: f.midY))
            }
            pressedLabels.append(opt.info.label)
            usleep(90_000)
        }
    }

    if pressedLabels.isEmpty {
        emitJSON(PromptRespondOutput(ok: false, code: "option_not_found", message: "未匹配到指定选项", strategy: nil), exitCode: 6)
    }

    if let submitAct = match.actions.first(where: { $0.info.id == "submit" }) {
        usleep(120_000)
        let err = AXUIElementPerformAction(submitAct.el, kAXPressAction as CFString)
        if err != .success, let f = axFrame(submitAct.el) {
            syntheticClick(at: CGPoint(x: f.midX, y: f.midY))
        }
    }

    emitJSON(PromptRespondOutput(ok: true, code: "ok", message: "已选择并提交：\(pressedLabels.joined(separator: "、"))", strategy: "ax_choice_submit"))
}

if args["--inspect-composer"] != nil {
    guard AXIsProcessTrusted() else {
        emitJSON(ComposerStateOutput(
            ok: false, code: "permission_required", message: "Accessibility permission required",
            appName: nil, windowTitle: "", currentModel: "", hasModelPicker: false, isBusy: false, canSteerNow: false, queuedMessages: [], ghostPrompt: ""
        ), exitCode: 3)
    }
    guard let app = findRunningApp(bundleId: bundleId) else {
        emitJSON(ComposerStateOutput(
            ok: true, code: "app_not_running", message: "Target app not running",
            appName: nil, windowTitle: "", currentModel: "", hasModelPicker: false, isBusy: false, canSteerNow: false, queuedMessages: [], ghostPrompt: ""
        ))
    }
    let appEl = AXUIElementCreateApplication(app.processIdentifier)
    enableAppAccessibility(appEl)
    usleep(60_000)
    guard let win = primaryWindow(appEl) else {
        emitJSON(ComposerStateOutput(
            ok: true, code: "no_window", message: "No primary window",
            appName: app.localizedName, windowTitle: "", currentModel: "", hasModelPicker: false, isBusy: false, canSteerNow: false, queuedMessages: [], ghostPrompt: ""
        ))
    }
    if let match = inspectComposer(win: win) {
        emitJSON(ComposerStateOutput(
            ok: true,
            code: "ok",
            message: "Inspected composer",
            appName: app.localizedName,
            windowTitle: match.windowTitle,
            currentModel: match.currentModel,
            hasModelPicker: match.modelButton != nil,
            isBusy: match.stopButton != nil,
            canSteerNow: match.steerButton != nil,
            queuedMessages: match.queuedMessages,
            ghostPrompt: match.ghostPrompt
        ))
    } else {
        emitJSON(ComposerStateOutput(
            ok: true, code: "no_composer", message: "No composer detected",
            appName: app.localizedName, windowTitle: axString(win, kAXTitleAttribute).trimmingCharacters(in: .whitespacesAndNewlines), currentModel: "", hasModelPicker: false, isBusy: false, canSteerNow: false, queuedMessages: [], ghostPrompt: ""
        ))
    }
}

if args["--list-models"] != nil {
    guard AXIsProcessTrusted() else {
        emitJSON(ModelListOutput(
            ok: false, code: "permission_required", message: "Accessibility permission required",
            appName: nil, currentModel: "", models: []
        ), exitCode: 3)
    }
    guard let app = findRunningApp(bundleId: bundleId) else {
        emitJSON(ModelListOutput(
            ok: false, code: "app_not_running", message: "Target application is not running",
            appName: nil, currentModel: "", models: []
        ), exitCode: 4)
    }
    _ = activateApp(app)
    let appEl = AXUIElementCreateApplication(app.processIdentifier)
    enableAppAccessibility(appEl)
    usleep(120_000)
    guard let win = primaryWindow(appEl) else {
        emitJSON(ModelListOutput(
            ok: false, code: "model_picker_not_found", message: "当前桌面会话未检测到模型切换入口",
            appName: app.localizedName, currentModel: "", models: []
        ), exitCode: 6)
    }
    _ = AXUIElementSetAttributeValue(win, kAXMainAttribute as CFString, kCFBooleanTrue)
    AXUIElementPerformAction(win, kAXRaiseAction as CFString)
    usleep(100_000)
    guard let match = inspectComposer(win: win), let mBtn = match.modelButton else {
        emitJSON(ModelListOutput(
            ok: false, code: "model_picker_not_found", message: "当前桌面会话未检测到模型切换入口",
            appName: app.localizedName, currentModel: "", models: []
        ), exitCode: 6)
    }
    let btnFrame = axFrame(mBtn)
    let btnRole = axString(mBtn, kAXRoleAttribute)
    if btnRole == kAXPopUpButtonRole as String, let bf = btnFrame {
        // Radix/React AXPopUpButton (e.g. WorkBuddy) opens reliably on a real mouse click once the window is active
        let pt = CGPoint(x: bf.midX, y: bf.midY)
        if let src = CGEventSource(stateID: .hidSystemState) {
            CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(40_000)
            CGEvent(mouseEventSource: src, mouseType: .leftMouseDown, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(40_000)
            CGEvent(mouseEventSource: src, mouseType: .leftMouseUp, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
        }
        usleep(300_000)
    } else {
        _ = pressElementOrClick(mBtn)
        usleep(240_000)
    }
    var expandedSub = expandModelSubmenuIfPresent(appEl: appEl)
    var opts = collectOpenModelMenuOptions(appEl: appEl, win: win, buttonFrame: btnFrame, currentModel: match.currentModel)
    if opts.count < 2 {
        // Fallback 1: AXShowMenu / AXPress
        if AXUIElementPerformAction(mBtn, kAXShowMenuAction as CFString) != .success {
            _ = pressElementOrClick(mBtn)
        }
        usleep(280_000)
        if !expandedSub { expandedSub = expandModelSubmenuIfPresent(appEl: appEl) }
        opts = collectOpenModelMenuOptions(appEl: appEl, win: win, buttonFrame: btnFrame, currentModel: match.currentModel)
    }
    if opts.count < 2, let bf = btnFrame {
        // Fallback 2: real mouse click
        let pt = CGPoint(x: bf.midX, y: bf.midY)
        if let src = CGEventSource(stateID: .hidSystemState) {
            CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(40_000)
            CGEvent(mouseEventSource: src, mouseType: .leftMouseDown, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(40_000)
            CGEvent(mouseEventSource: src, mouseType: .leftMouseUp, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
        }
        usleep(320_000)
        if !expandedSub { expandedSub = expandModelSubmenuIfPresent(appEl: appEl) }
        opts = collectOpenModelMenuOptions(appEl: appEl, win: win, buttonFrame: btnFrame, currentModel: match.currentModel)
    }
    // Close menu with Escape (keyCode 0x35)
    sendKey(keyCode: 0x35, flags: [])
    if expandedSub {
        usleep(60_000)
        sendKey(keyCode: 0x35, flags: [])
    }
    usleep(60_000)
    var list = opts.map { ModelOptionInfo(name: $0.name, selected: $0.selected) }
    if list.isEmpty && !match.currentModel.isEmpty {
        list.append(ModelOptionInfo(name: match.currentModel, selected: true))
    }
    emitJSON(ModelListOutput(
        ok: true,
        code: "ok",
        message: "Found \(list.count) models",
        appName: app.localizedName,
        currentModel: match.currentModel,
        models: list
    ))
}

if args["--switch-model"] != nil {
    let targetModel = (args["--model-name"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    if targetModel.isEmpty {
        emitJSON(ModelSwitchOutput(
            ok: false, code: "empty_model", message: "未指定目标模型名称",
            appName: nil, currentModel: "", switchedTo: nil
        ), exitCode: 2)
    }
    guard AXIsProcessTrusted() else {
        emitJSON(ModelSwitchOutput(
            ok: false, code: "permission_required", message: "Accessibility permission required",
            appName: nil, currentModel: "", switchedTo: nil
        ), exitCode: 3)
    }
    guard let app = findRunningApp(bundleId: bundleId) else {
        emitJSON(ModelSwitchOutput(
            ok: false, code: "app_not_running", message: "Target application is not running",
            appName: nil, currentModel: "", switchedTo: nil
        ), exitCode: 4)
    }
    _ = activateApp(app)
    let appEl = AXUIElementCreateApplication(app.processIdentifier)
    enableAppAccessibility(appEl)
    usleep(120_000)
    guard let win = primaryWindow(appEl) else {
        emitJSON(ModelSwitchOutput(
            ok: false, code: "model_picker_not_found", message: "当前桌面会话未检测到模型切换入口",
            appName: app.localizedName, currentModel: "", switchedTo: nil
        ), exitCode: 6)
    }
    _ = AXUIElementSetAttributeValue(win, kAXMainAttribute as CFString, kCFBooleanTrue)
    AXUIElementPerformAction(win, kAXRaiseAction as CFString)
    usleep(100_000)
    guard let match = inspectComposer(win: win), let mBtn = match.modelButton else {
        emitJSON(ModelSwitchOutput(
            ok: false, code: "model_picker_not_found", message: "当前桌面会话未检测到模型切换入口",
            appName: app.localizedName, currentModel: "", switchedTo: nil
        ), exitCode: 6)
    }
    let btnFrame = axFrame(mBtn)
    let btnRole = axString(mBtn, kAXRoleAttribute)
    if btnRole == kAXPopUpButtonRole as String, let bf = btnFrame {
        let pt = CGPoint(x: bf.midX, y: bf.midY)
        if let src = CGEventSource(stateID: .hidSystemState) {
            CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(40_000)
            CGEvent(mouseEventSource: src, mouseType: .leftMouseDown, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(40_000)
            CGEvent(mouseEventSource: src, mouseType: .leftMouseUp, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
        }
        usleep(300_000)
    } else {
        _ = pressElementOrClick(mBtn)
        usleep(240_000)
    }
    var expandedSub = expandModelSubmenuIfPresent(appEl: appEl)
    var opts = collectOpenModelMenuOptions(appEl: appEl, win: win, buttonFrame: btnFrame, currentModel: match.currentModel)
    if opts.count < 2 {
        if AXUIElementPerformAction(mBtn, kAXShowMenuAction as CFString) != .success {
            _ = pressElementOrClick(mBtn)
        }
        usleep(280_000)
        if !expandedSub { expandedSub = expandModelSubmenuIfPresent(appEl: appEl) }
        opts = collectOpenModelMenuOptions(appEl: appEl, win: win, buttonFrame: btnFrame, currentModel: match.currentModel)
    }
    if opts.count < 2, let bf = btnFrame {
        let pt = CGPoint(x: bf.midX, y: bf.midY)
        if let src = CGEventSource(stateID: .hidSystemState) {
            CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(40_000)
            CGEvent(mouseEventSource: src, mouseType: .leftMouseDown, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
            usleep(40_000)
            CGEvent(mouseEventSource: src, mouseType: .leftMouseUp, mouseCursorPosition: pt, mouseButton: .left)?.post(tap: .cghidEventTap)
        }
        usleep(320_000)
        if !expandedSub { expandedSub = expandModelSubmenuIfPresent(appEl: appEl) }
        opts = collectOpenModelMenuOptions(appEl: appEl, win: win, buttonFrame: btnFrame, currentModel: match.currentModel)
    }
    let targetLow = targetModel.lowercased()
    let picked = opts.first(where: { $0.name.lowercased() == targetLow })
        ?? opts.first(where: { $0.name.lowercased().contains(targetLow) || targetLow.contains($0.name.lowercased()) })
    guard let chosen = picked else {
        sendKey(keyCode: 0x35, flags: [])
        if expandedSub { usleep(60_000); sendKey(keyCode: 0x35, flags: []) }
        emitJSON(ModelSwitchOutput(
            ok: false, code: "model_not_found", message: "未在模型菜单中找到「\(targetModel)」",
            appName: app.localizedName, currentModel: match.currentModel, switchedTo: nil
        ), exitCode: 6)
    }
    _ = pressElementOrClick(chosen.el)
    usleep(180_000)
    var refreshed = inspectComposer(win: win)?.currentModel ?? chosen.name
    if !refreshed.isEmpty && refreshed.lowercased() == match.currentModel.lowercased() && chosen.name.lowercased() != match.currentModel.lowercased() {
        // Fallback: if AXPress didn't trigger Radix item click, click its frame directly
        if let cf = axFrame(chosen.el), cf.width > 4, cf.height > 4 {
            syntheticClick(at: CGPoint(x: cf.midX, y: cf.midY))
            usleep(180_000)
            refreshed = inspectComposer(win: win)?.currentModel ?? chosen.name
        }
    }
    emitJSON(ModelSwitchOutput(
        ok: true,
        code: "ok",
        message: "已切换模型为「\(refreshed.isEmpty ? chosen.name : refreshed)」",
        appName: app.localizedName,
        currentModel: refreshed.isEmpty ? chosen.name : refreshed,
        switchedTo: chosen.name
    ))
}

if args["--stop-generation"] != nil {
    guard AXIsProcessTrusted() else {
        emitJSON(ComposerActionOutput(ok: false, code: "permission_required", message: "Accessibility permission required", strategy: nil), exitCode: 3)
    }
    guard let app = findRunningApp(bundleId: bundleId) else {
        emitJSON(ComposerActionOutput(ok: false, code: "app_not_running", message: "Target application is not running", strategy: nil), exitCode: 4)
    }
    _ = activateApp(app)
    let appEl = AXUIElementCreateApplication(app.processIdentifier)
    enableAppAccessibility(appEl)
    usleep(120_000)

    let targetTitleHint = (args["--session-title"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    let targetSid = (args["--session-id"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    var candidateWin: AXUIElement? = nil
    if !targetTitleHint.isEmpty || !targetSid.isEmpty {
        let sw = switchSidebarSession(
            app: app,
            appEl: appEl,
            sessionId: targetSid,
            titleHint: targetTitleHint
        )
        candidateWin = sw.window
    }
    let win = candidateWin ?? primaryWindow(appEl)
    if let win = win {
        if let match = inspectComposer(win: win), let stopBtn = match.stopButton {
            if pressElementOrClick(stopBtn) {
                usleep(140_000)
                emitJSON(ComposerActionOutput(ok: true, code: "ok", message: "已停止当前桌面任务", strategy: "ax_stop_button"))
            }
        }
        // Fallback scan: search bottom-half buttons in the window in case composer frame wasn't matched while streaming
        let wf = axFrame(win)
        var q: [(AXUIElement, Int)] = [(win, 0)]
        var visited = 0
        var bestStop: (el: AXUIElement, y: CGFloat)? = nil
        while !q.isEmpty && visited < 6000 {
            let (el, depth) = q.removeFirst()
            visited += 1
            if depth > 35 { continue }
            if axString(el, kAXRoleAttribute) == (kAXButtonRole as String) {
                let frame = axFrame(el) ?? .zero
                let inBottom = wf.map { $0.height <= 0 || frame.midY >= $0.minY + $0.height * 0.50 } ?? true
                if inBottom && frame.width >= 16 && frame.height >= 16 {
                    let t = axString(el, kAXTitleAttribute)
                    let d = axString(el, kAXDescriptionAttribute)
                    let h = axString(el, kAXHelpAttribute)
                    if isStopGenerationLabel(t) || isStopGenerationLabel(d) || isStopGenerationLabel(h) {
                        if bestStop == nil || frame.midY > bestStop!.y {
                            bestStop = (el, frame.midY)
                        }
                    }
                }
            }
            if depth < 35 {
                for c in axChildren(el) { q.append((c, depth + 1)) }
            }
        }
        if let hit = bestStop, pressElementOrClick(hit.el) {
            usleep(140_000)
            emitJSON(ComposerActionOutput(ok: true, code: "ok", message: "已停止当前桌面任务", strategy: "ax_stop_scan"))
        }
    }
    // Fallback: send Escape (0x35)
    sendKey(keyCode: 0x35, flags: [])
    usleep(80_000)
    emitJSON(ComposerActionOutput(ok: true, code: "ok", message: "已发送中断指令", strategy: "key_escape"))
}

if args["--steer-queued"] != nil {
    guard AXIsProcessTrusted() else {
        emitJSON(ComposerActionOutput(ok: false, code: "permission_required", message: "Accessibility permission required", strategy: nil), exitCode: 3)
    }
    guard let app = findRunningApp(bundleId: bundleId) else {
        emitJSON(ComposerActionOutput(ok: false, code: "app_not_running", message: "Target application is not running", strategy: nil), exitCode: 4)
    }
    _ = activateApp(app)
    let appEl = AXUIElementCreateApplication(app.processIdentifier)
    enableAppAccessibility(appEl)
    usleep(100_000)
    if let win = primaryWindow(appEl), let match = inspectComposer(win: win) {
        if let steerBtn = match.steerButton, pressElementOrClick(steerBtn) {
            usleep(120_000)
            emitJSON(ComposerActionOutput(ok: true, code: "ok", message: "已触发立即插队发送", strategy: "ax_steer_button"))
        }
        if let stopBtn = match.stopButton, pressElementOrClick(stopBtn) {
            usleep(220_000)
            emitJSON(ComposerActionOutput(ok: true, code: "stopped_for_resend", message: "已中断当前任务，准备重新发送", strategy: "ax_stop_for_resend"))
        }
    }
    emitJSON(ComposerActionOutput(ok: false, code: "no_steer_control", message: "未检测到桌面端排队控制按钮", strategy: nil), exitCode: 6)
}

if args["--click-retry"] != nil {
    guard AXIsProcessTrusted() else {
        emitJSON(ComposerActionOutput(ok: false, code: "permission_required", message: "Accessibility permission required", strategy: nil), exitCode: 3)
    }
    guard let app = findRunningApp(bundleId: bundleId) else {
        emitJSON(ComposerActionOutput(ok: false, code: "app_not_running", message: "Target application is not running", strategy: nil), exitCode: 4)
    }
    _ = activateApp(app)
    let appEl = AXUIElementCreateApplication(app.processIdentifier)
    enableAppAccessibility(appEl)
    usleep(120_000)

    let targetTitleHint = (args["--session-title"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    let targetSid = (args["--session-id"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    var candidateWin: AXUIElement? = nil
    if !targetTitleHint.isEmpty || !targetSid.isEmpty {
        let sw = switchSidebarSession(
            app: app,
            appEl: appEl,
            sessionId: targetSid,
            titleHint: targetTitleHint
        )
        candidateWin = sw.window
    }
    if candidateWin == nil {
        candidateWin = primaryWindow(appEl)
    }
    guard let win = candidateWin else {
        emitJSON(ComposerActionOutput(ok: false, code: "window_not_found", message: "未找到桌面端窗口", strategy: nil), exitCode: 5)
    }

    let retryKeywords: Set<String> = [
        "retry", "try again", "regenerate", "retry request",
        "重试", "重新尝试", "再试一次", "重新生成"
    ]
    let wf = axFrame(win)
    var queue: [(AXUIElement, Int)] = [(win, 0)]
    var visited = 0
    var bestRetry: (el: AXUIElement, frame: CGRect, label: String)? = nil

    while !queue.isEmpty && visited < 9500 {
        let (el, depth) = queue.removeFirst()
        visited += 1
        if depth > 40 { continue }

        let role = axString(el, kAXRoleAttribute)
        if role == kAXButtonRole as String {
            let lbl = elementLabel(el)
            let norm = lbl.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            let frame = axFrame(el) ?? .zero
            if !norm.isEmpty && norm.count <= 28 && frame.width >= 24 && frame.height >= 16 {
                let inMainArea = wf.map { $0.width <= 0 || (frame.midX - $0.minX) / $0.width >= 0.18 } ?? true
                let isRetry = retryKeywords.contains(norm) || norm.hasPrefix("retry ") || norm.hasPrefix("重试")
                if inMainArea && isRetry {
                    if bestRetry == nil || frame.midY > bestRetry!.frame.midY {
                        bestRetry = (el, frame, lbl)
                    }
                }
            }
        }
        for c in axChildren(el) {
            queue.append((c, depth + 1))
        }
    }

    if let hit = bestRetry {
        let pressed = AXUIElementPerformAction(hit.el, kAXPressAction as CFString) == .success
        if !pressed {
            syntheticClick(at: CGPoint(x: hit.frame.midX, y: hit.frame.midY))
        }
        usleep(140_000)
        emitJSON(ComposerActionOutput(ok: true, code: "ok", message: "已点击桌面端「\(hit.label)」重试", strategy: "ax_retry_button"))
    }
    emitJSON(ComposerActionOutput(ok: false, code: "retry_button_not_found", message: "未在当前桌面会话检测到「重试 / Retry」按钮", strategy: nil), exitCode: 6)
}

// Default action: inject text, submit-only, or switch-only in target app's chat box
let submitOnly = args["--submit-only"] != nil
let switchOnly = args["--switch-only"] != nil
let skillsArg = (args["--skills"] ?? "")
    .split(separator: ",")
    .map { String($0).trimmingCharacters(in: .whitespacesAndNewlines) }
    .filter { !$0.isEmpty }
let text: String
if submitOnly || switchOnly {
    text = ""
} else if args["--stdin"] != nil {
    let data = FileHandle.standardInput.readDataToEndOfFile()
    text = String(data: data, encoding: .utf8) ?? ""
} else {
    text = args["--text"] ?? ""
}

if !submitOnly && !switchOnly && text.isEmpty && skillsArg.isEmpty {
    emitJSON(InjectorOutput(
        ok: false,
        code: "empty_text",
        message: "Empty text to inject",
        bundleId: bundleId,
        appName: nil,
        focusStrategy: nil,
        focusedRole: nil,
        focusedLabel: nil,
        trusted: AXIsProcessTrusted()
    ), exitCode: 2)
}

let autoSend = args["--auto-send"] == "true"
let submitShortcutArg = (args["--submit-shortcut"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
let interruptFirst = args["--interrupt-first"] != nil
let newSessionFlag = args["--new-session"] != nil
let strictProjectNewSession = args["--strict-project-new-session"] != nil
let requireIdle = args["--require-idle"] != nil
let promptPerm = args["--prompt"] == "true"
let sessionIdArg = (args["--session-id"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
let deeplinkArg = (args["--deeplink"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
let projectHintArg = (args["--project"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
let windowTitleHint = (args["--window-title"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
let requireWindowMatch = args["--require-window-match"] == "true"

guard let app = findRunningApp(bundleId: bundleId) else {
    emitJSON(InjectorOutput(
        ok: false,
        code: "app_not_running",
        message: "Target application is not running",
        bundleId: bundleId,
        appName: nil,
        focusStrategy: nil,
        focusedRole: nil,
        focusedLabel: nil,
        trusted: AXIsProcessTrusted()
    ), exitCode: 4)
}

let appName = app.localizedName ?? bundleId
let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: promptPerm] as CFDictionary
guard AXIsProcessTrustedWithOptions(opts) else {
    if !requireWindowMatch {
        _ = activateApp(app)
    }
    emitJSON(InjectorOutput(
        ok: false,
        code: "permission_required",
        message: "Accessibility permission required to type into \(appName)",
        bundleId: bundleId,
        appName: appName,
        focusStrategy: nil,
        focusedRole: nil,
        focusedLabel: nil,
        trusted: false
    ), exitCode: 3)
}

let appEl = AXUIElementCreateApplication(app.processIdentifier)
var win: AXUIElement? = nil
var matchedWindowTitle: String = ""
var switchPrefix: String = ""
var forceRefocusComposer = false

if !sessionIdArg.isEmpty {
    let sw = bundleId == "com.openai.codex"
        ? openCodexTarget(app, appEl: appEl, id: sessionIdArg, title: windowTitleHint)
        : switchSidebarSession(
        app: app,
        appEl: appEl,
        sessionId: sessionIdArg,
        titleHint: windowTitleHint,
        deeplinkUrl: deeplinkArg,
        projectHint: projectHintArg
    )
    if let errCode = sw.errorCode {
        emitJSON(InjectorOutput(
            ok: false,
            code: errCode,
            message: sw.errorMessage ?? "Failed to switch to session \(sessionIdArg)",
            bundleId: bundleId,
            appName: appName,
            focusStrategy: nil,
            focusedRole: nil,
            focusedLabel: nil,
            trusted: true,
            windowTitle: nil
        ), exitCode: 5)
    }
    win = sw.window
    matchedWindowTitle = sw.windowTitle
    switchPrefix = sw.strategy
    if sw.strategy == "sidebar_switch" || sw.strategy == "deeplink_switch" {
        forceRefocusComposer = true
    }
} else {
    var matchedWindow: AXUIElement? = nil
    if !windowTitleHint.isEmpty {
        let (mWin, mTitle, mScore) = findMatchingWindow(appEl, titleHint: windowTitleHint)
        if mScore >= 50, let w = mWin {
            matchedWindow = w
            matchedWindowTitle = mTitle
        } else if requireWindowMatch {
            emitJSON(InjectorOutput(
                ok: false,
                code: "window_not_matched",
                message: "No open \(appName) window matches '\(windowTitleHint)'",
                bundleId: bundleId,
                appName: appName,
                focusStrategy: nil,
                focusedRole: nil,
                focusedLabel: nil,
                trusted: true,
                windowTitle: nil
            ), exitCode: 5)
        }
    }

    _ = activateApp(app)
    enableAppAccessibility(appEl)
    usleep(120_000)

    if let mw = matchedWindow {
        win = mw
    } else if !windowTitleHint.isEmpty {
        let (mWin, mTitle, mScore) = findMatchingWindow(appEl, titleHint: windowTitleHint)
        if mScore >= 50, let w = mWin {
            win = w
            matchedWindowTitle = mTitle
        } else {
            win = primaryWindow(appEl)
        }
    } else {
        win = primaryWindow(appEl)
    }

    if let w = win {
        if matchedWindowTitle.isEmpty {
            matchedWindowTitle = axString(w, kAXTitleAttribute)
        }
        _ = AXUIElementSetAttributeValue(w, kAXMainAttribute as CFString, kCFBooleanTrue)
        AXUIElementPerformAction(w, kAXRaiseAction as CFString)
        usleep(60_000)
    }
}
let wf = win.flatMap { axFrame($0) }

if newSessionFlag, let w = win {
    let newRes = triggerNewSessionInWindow(
        win: w,
        bundleId: bundleId,
        projectHint: windowTitleHint,
        matchedWindowTitle: matchedWindowTitle,
        strictProject: strictProjectNewSession
    )
    if let errCode = newRes.errorCode {
        emitJSON(InjectorOutput(
            ok: false,
            code: errCode,
            message: newRes.errorMessage ?? "Failed to start new session in project '\(windowTitleHint)'",
            bundleId: bundleId,
            appName: appName,
            focusStrategy: nil,
            focusedRole: nil,
            focusedLabel: nil,
            trusted: true,
            windowTitle: matchedWindowTitle.isEmpty ? nil : matchedWindowTitle
        ), exitCode: 5)
    }
    let newStrat = newRes.strategy
    switchPrefix = switchPrefix.isEmpty ? newStrat : "\(switchPrefix):\(newStrat)"
    forceRefocusComposer = true
}

if requireIdle && !interruptFirst, let w = win {
    if let match = inspectComposer(win: w), match.stopButton != nil {
        emitJSON(InjectorOutput(
            ok: false,
            code: "target_session_busy",
            message: "\(appName) 当前仍在生成回复，已中止注入以保留在服务端排队",
            bundleId: bundleId,
            appName: appName,
            focusStrategy: switchPrefix.isEmpty ? nil : switchPrefix,
            focusedRole: nil,
            focusedLabel: nil,
            trusted: true,
            windowTitle: matchedWindowTitle.isEmpty ? nil : matchedWindowTitle
        ), exitCode: 5)
    }
}

if interruptFirst, let w = win {
    var stopBtn: AXUIElement? = inspectComposer(win: w)?.stopButton
    if stopBtn == nil {
        let wFrame = axFrame(w)
        var q: [(AXUIElement, Int)] = [(w, 0)]
        var visited = 0
        var bestStop: (el: AXUIElement, y: CGFloat)? = nil
        while !q.isEmpty && visited < 6000 {
            let (el, depth) = q.removeFirst()
            visited += 1
            if depth > 35 { continue }
            if axString(el, kAXRoleAttribute) == (kAXButtonRole as String) {
                let frame = axFrame(el) ?? .zero
                let inBottom = wFrame.map { $0.height <= 0 || frame.midY >= $0.minY + $0.height * 0.50 } ?? true
                if inBottom && frame.width >= 16 && frame.height >= 16 {
                    let t = axString(el, kAXTitleAttribute)
                    let d = axString(el, kAXDescriptionAttribute)
                    let h = axString(el, kAXHelpAttribute)
                    if isStopGenerationLabel(t) || isStopGenerationLabel(d) || isStopGenerationLabel(h) {
                        if bestStop == nil || frame.midY > bestStop!.y {
                            bestStop = (el, frame.midY)
                        }
                    }
                }
            }
            for child in axChildren(el) { q.append((child, depth + 1)) }
        }
        stopBtn = bestStop?.el
    }
    if let sb = stopBtn {
        _ = pressElementOrClick(sb)
        var stopped = false
        for attempt in 0..<12 {
            usleep(150_000)
            let curStop = inspectComposer(win: w)?.stopButton
            if curStop == nil {
                stopped = true
                break
            }
            if attempt == 2, let f = axFrame(curStop!), f.width > 4, f.height > 4 {
                // Backup real mouse click in case Electron ignored AXPress
                syntheticClick(at: CGPoint(x: f.midX, y: f.midY))
            }
        }
        usleep(160_000)
        forceRefocusComposer = true
        let tag = stopped ? "interrupt_stopped" : "interrupt_clicked"
        switchPrefix = switchPrefix.isEmpty ? tag : "\(switchPrefix):\(tag)"
    }
}

var strategy = "active_focus"
var chosenRole = ""
var chosenLabel = ""
var resolvedTargetEl: AXUIElement? = nil

// 1. Check whether the currently focused element is already a strong chat-box candidate.
var alreadyFocusedChatBox = false
if !forceRefocusComposer, let cur = focusedElement(appEl) {
    let (info, usable) = describeElement(cur, windowFrame: wf)
    if usable && info.role == kAXTextAreaRole as String && info.score >= 160 {
        alreadyFocusedChatBox = true
        resolvedTargetEl = cur
        strategy = "already_focused"
        chosenRole = info.role
        chosenLabel = info.placeholder.isEmpty ? info.description : info.placeholder
    }
}

// 2. Otherwise search the active window's accessibility tree for the bottom chat composer.
if !alreadyFocusedChatBox, let w = win {
    var candidates = collectCandidates(root: w, windowFrame: wf)
    if candidates.isEmpty {
        // Electron/Chromium sometimes populates the AX tree asynchronously after AXManualAccessibility.
        usleep(220_000)
        candidates = collectCandidates(root: w, windowFrame: wf)
    }
    if let best = candidates.first {
        let (targetEl, bestInfo) = best
        resolvedTargetEl = targetEl
        chosenRole = bestInfo.role
        chosenLabel = bestInfo.placeholder.isEmpty ? bestInfo.description : bestInfo.placeholder

        _ = AXUIElementSetAttributeValue(targetEl, kAXFocusedAttribute as CFString, kCFBooleanTrue)
        usleep(70_000)

        var focusedOk = false
        if let cur = focusedElement(appEl) {
            let (curInfo, curUsable) = describeElement(cur, windowFrame: wf)
            if curUsable && curInfo.role == kAXTextAreaRole as String && curInfo.score >= 150 {
                focusedOk = true
                resolvedTargetEl = cur
                strategy = "ax_focus"
            }
        }
        if !focusedOk, let f = axFrame(targetEl), f.width >= 20, f.height >= 12 {
            // Click near the inner right-center of the chat box to focus ProseMirror/Lexical editors
            // without accidentally clicking left-side attachment icons.
            let clickX = f.origin.x + min(max(f.width * 0.55, 24), f.width - 16)
            let clickY = f.origin.y + min(max(f.height * 0.45, 10), f.height - 8)
            syntheticClick(at: CGPoint(x: clickX, y: clickY))
            usleep(80_000)
            strategy = "ax_click"
        }
    }
}

// 聚焦输入框期间用户可能切换会话，写入前必须再次核对前台窗口和目标。
if bundleId == "com.openai.codex" && !sessionIdArg.isEmpty {
    guard app.isActive, let current = primaryWindow(appEl), let target = win, CFEqual(current, target),
          codexTargetStatus(current, id: sessionIdArg, title: windowTitleHint).hasPrefix("verified_"),
          let focused = focusedElement(appEl), let editor = resolvedTargetEl, CFEqual(focused, editor),
          describeElement(focused, windowFrame: wf).1 else {
        NSLog("VoPort Codex %@ route=focus_or_target_changed", String(sessionIdArg.prefix(8)))
        emitJSON(InjectorOutput(ok: false, code: "session_switch_unverified",
            message: "Codex 当前会话或输入框焦点未确认，已停止发送", bundleId: bundleId), exitCode: 5)
    }
}

if switchOnly {
    let finalStrategy = switchPrefix.isEmpty ? strategy : "\(switchPrefix):\(strategy)"
    emitJSON(InjectorOutput(
        ok: true,
        code: "ok",
        message: "Switched and focused composer in \(appName)",
        bundleId: bundleId,
        appName: appName,
        focusStrategy: finalStrategy,
        focusedRole: chosenRole,
        focusedLabel: chosenLabel,
        trusted: true,
        windowTitle: matchedWindowTitle.isEmpty ? nil : matchedWindowTitle
    ))
}

if submitOnly {
    usleep(50_000)
    // kVK_Return = 0x24
    sendKey(keyCode: 0x24, flags: [])
    emitJSON(InjectorOutput(
        ok: true,
        code: "ok",
        message: "Submitted message in \(appName)",
        bundleId: bundleId,
        appName: appName,
        focusStrategy: strategy,
        focusedRole: chosenRole,
        focusedLabel: chosenLabel,
        trusted: true
    ))
}

if !skillsArg.isEmpty {
    injectSkillTokens(skillsArg)
}

let effectiveSubmitShortcut = submitShortcutArg
if effectiveSubmitShortcut == "alt+enter" {
    switchPrefix = switchPrefix.isEmpty ? "steer_alt_enter" : "\(switchPrefix):steer_alt_enter"
} else if effectiveSubmitShortcut == "enter" {
    switchPrefix = switchPrefix.isEmpty ? "steer_enter" : "\(switchPrefix):steer_enter"
}

var pasteVerified = true
if !text.isEmpty {
    pasteVerified = pasteText(text, appEl: appEl, targetEl: resolvedTargetEl ?? focusedElement(appEl), autoSend: autoSend, submitShortcut: effectiveSubmitShortcut)
} else if autoSend {
    usleep(140_000)
    sendSubmitKey(shortcut: effectiveSubmitShortcut)
}

let finalStrategy = switchPrefix.isEmpty ? strategy : "\(switchPrefix):\(strategy)"

emitJSON(InjectorOutput(
    ok: true,
    code: "ok",
    message: "Inserted text into \(appName)",
    bundleId: bundleId,
    appName: appName,
    focusStrategy: finalStrategy,
    focusedRole: chosenRole,
    focusedLabel: chosenLabel,
    trusted: true,
    pasteVerified: pasteVerified,
    windowTitle: matchedWindowTitle.isEmpty ? nil : matchedWindowTitle
))
