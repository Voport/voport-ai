/**
 * Fast (<200ms) zero-dependency regression guard for VoPort Android frontend.
 * Run: node android/test_frontend_logic.mjs
 */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const wwwDir = path.join(__dirname, "app", "src", "main", "assets", "www");
const manifestPath = path.join(__dirname, "app", "src", "main", "AndroidManifest.xml");
const appJsPath = path.join(wwwDir, "app.js");
const indexHtmlPath = path.join(wwwDir, "index.html");
const stylesCssPath = path.join(wwwDir, "styles.css");

const appJs = fs.readFileSync(appJsPath, "utf8");
const indexHtml = fs.readFileSync(indexHtmlPath, "utf8");
const stylesCss = ["styles.css", "styles-compose.css", "styles-skins.css"]
  .map((f) => fs.readFileSync(path.join(wwwDir, f), "utf8"))
  .join("\n");
const manifestXml = fs.readFileSync(manifestPath, "utf8");

test("app.js passes node --check syntax validation", () => {
  execFileSync(process.execPath, ["--check", appJsPath], { stdio: "pipe" });
});

test("AndroidManifest.xml versionName & versionCode stay in sync with index.html footer", () => {
  const mVer = manifestXml.match(/android:versionName="([^"]+)"/);
  const mCode = manifestXml.match(/android:versionCode="(\d+)"/);
  assert.ok(mVer && mCode, "Manifest must declare versionName and versionCode");
  const expectedFoot = `VoPort AI · v${mVer[1]} <span class="mono">(Build ${mCode[1]})</span>`;
  assert.ok(
    indexHtml.includes(expectedFoot),
    `index.html footer must contain "${expectedFoot}"`,
  );
});

test("No banned competitor names or outdated UX copy in user-facing UI", () => {
  const banned = [
    "像 Discord 一样",
    "CC switch",
    "Mac 桥接服务",
    "电脑伴侣服务",
    "恢复发往当前桌面窗口",
    "开源共享网络",
  ];
  for (const phrase of banned) {
    assert.ok(!indexHtml.includes(phrase), `index.html must not contain "${phrase}"`);
    assert.ok(!appJs.includes(phrase), `app.js must not contain "${phrase}"`);
  }
});

test("switchSettingsCat does not stack duplicate addEventListener registrations", () => {
  const start = appJs.indexOf("function switchSettingsCat(");
  assert.ok(start > 0, "switchSettingsCat must exist");
  const body = appJs.slice(start, start + 1500);
  const end = body.indexOf("\n  }");
  const fnBody = end > 0 ? body.slice(0, end) : body;
  assert.ok(
    !fnBody.includes("addEventListener"),
    "switchSettingsCat must never register event listeners on every tab switch",
  );
});

test("All 4 Home skin renderers demote no-quota Codex/Antigravity to compact shortcuts cleanly", () => {
  assert.match(appJs, /function hasCodexLiveQuota\(/, "hasCodexLiveQuota helper must exist");
  assert.match(appJs, /function hasAgLiveQuota\(/, "hasAgLiveQuota helper must exist");
  const fns = [
    "function renderSwissLayout(",
    "function renderTasteLayout(",
    "function renderClassicLayout(",
    "function renderAgentPagerLayout(",
  ];
  for (const sig of fns) {
    const idx = appJs.indexOf(sig);
    assert.ok(idx > 0, `${sig} must exist`);
    const nextFn = appJs.indexOf("\n  function ", idx + sig.length);
    const slice = appJs.slice(idx, nextFn > idx ? nextFn : idx + 12000);
    assert.ok(
      slice.includes("hasCodexLiveQuota(data)") && slice.includes("hasAgLiveQuota(data)"),
      `${sig} must gate Hero Cards on live quota availability`,
    );
  }
});

test("Home sparse-Agent watermark navigates to settings devices sub-tab", () => {
  const idx = appJs.indexOf("[data-open-agent-manager]");
  assert.ok(idx > 0, "watermark click handler must exist");
  const slice = appJs.slice(idx, idx + 400);
  assert.ok(slice.includes('switchSettingsCat("devices"'), "watermark must switch to devices sub-tab");
});

test("Compose box hides empty clear button and closes tray + resets album checks after send", () => {
  assert.ok(
    appJs.includes("clearBtn.hidden = (!showGhost && len === 0);"),
    "Empty input without ghost prompt must hide clear button",
  );
  const sendOkIdx = appJs.indexOf("state.selectedAttachments = [];\n          state.directSendMode = false;");
  assert.ok(sendOkIdx > 0, "send success block must exist");
  const block = appJs.slice(sendOkIdx, sendOkIdx + 420);
  assert.ok(block.includes("closeSkillPicker()"), "send success must collapse compose tray");
  assert.ok(block.includes("renderComposeTray()"), "send success must refresh album checkmarks");
  assert.ok(block.includes("updateComposeMeta()"), "send success must refresh compose meta");
});

test("Reconnect paths preserve installed agent roster and debounce offline status", () => {
  const rosterCalls = (appJs.match(/applyDeviceAgentRoster\(/g) || []).length;
  assert.ok(
    rosterCalls >= 4,
    `Expected applyDeviceAgentRoster in connect + apiJson + pool + visibilitychange (found ${rosterCalls})`,
  );
  assert.ok(appJs.includes("state.activeMissCount >= 2"), "Pool offline check must debounce transient misses");
  assert.ok(appJs.includes('document.addEventListener("visibilitychange"'), "Wake-up visibilitychange hook must exist");
  assert.ok(appJs.includes("since_etag="), "/api/sessions polling must send since_etag");
});

test("Impeccable dark mode preserves invert-on-dark filter on monochrome Agent icons", () => {
  assert.ok(
    stylesCss.includes(':root[data-skin="impeccable"] .rail-agent-btn.active .rail-avatar img.invert-on-dark'),
    "Active rail icon in impeccable skin must preserve invert-on-dark",
  );
  assert.ok(
    stylesCss.includes("filter: invert(var(--logo-invert))"),
    "Monochrome icons must keep invert(var(--logo-invert))",
  );
});

test("All 4 Home skins dynamically show/hide 5h windows via splitQuotaWindows", () => {
  const calls = (appJs.match(/splitQuotaWindows\(/g) || []).length;
  assert.ok(calls >= 8, `Expected splitQuotaWindows across all 4 skins for Codex & Antigravity (found ${calls})`);
});

test("Antigravity quota empty state translates raw OS/Python errors into friendly guidance + error codes", () => {
  assert.ok(appJs.includes("E-AGY-CLI"), "Must map missing agy CLI to E-AGY-CLI");
  assert.ok(appJs.includes("E-AGY-AUTH"), "Must map unauthenticated agy CLI to E-AGY-AUTH");
  assert.ok(appJs.includes("E-AGY-TIMEOUT"), "Must map timeout to E-AGY-TIMEOUT");
  assert.ok(appJs.includes('low.includes("errno 2")'), "Must sanitize legacy server [Errno 2] messages");
});

test("Unified 6-language pack is valid, complete, and byte-synced with Android assets", () => {
  const rootPackPath = path.join(__dirname, "..", "locales", "voport_i18n.json");
  const androidPackPath = path.join(wwwDir, "i18n", "voport_i18n.json");
  const rootRaw = fs.readFileSync(rootPackPath, "utf8");
  const androidRaw = fs.readFileSync(androidPackPath, "utf8");
  assert.equal(androidRaw, rootRaw, "Android i18n pack must match locales/voport_i18n.json");

  const pack = JSON.parse(rootRaw);
  assert.equal(pack.default_locale, "en", "Default fallback locale must be English (en)");
  const expectedLocales = ["en", "zh-CN", "zh-TW", "ja", "ko", "es"];
  assert.deepEqual(pack.supported_locales, expectedLocales);

  const keys = Object.keys(pack.messages || {});
  assert.ok(keys.length >= 40, `Expected >=40 i18n keys (found ${keys.length})`);
  for (const k of keys) {
    for (const loc of expectedLocales) {
      const val = pack.messages[k][loc];
      assert.ok(
        typeof val === "string" && val.trim().length > 0,
        `Missing translation for key "${k}" in locale "${loc}"`,
      );
    }
  }
  execFileSync(process.execPath, ["--check", path.join(wwwDir, "i18n.js")], { stdio: "pipe" });
});

test("3-level blue unread indicator covers Agent rail, Project header, Session cards & tap-to-read", () => {
  const styles = fs.readFileSync(path.join(wwwDir, "styles.css"), "utf8");
  const composeStyles = fs.readFileSync(path.join(wwwDir, "styles-compose.css"), "utf8");
  assert.match(styles, /--unread-blue:/, "styles.css must define --unread-blue token");
  assert.match(styles, /\.rail-live-dot\[data-state="unread"\]/, "Agent rail must support blue unread dot");
  assert.match(composeStyles, /\.proj-group-dot\[data-tone="unread"\]/, "Project header dot must support blue unread tone");
  assert.match(appJs, /hasUnread\s*\?\s*"unread"\s*:\s*""/, "renderAgentSwitcher must surface unread state");
  assert.match(appJs, /g\.unreadCnt\s*>\s*0\s*\?\s*"unread"\s*:\s*"idle"/, "renderAgentSessionsPanel must surface project-level unread dot");
  assert.match(appJs, /markSessionRead\(rawSid\)/, "Tapping an Activity session card must immediately mark it read");
  // Regression (v1.3.89): blue dot must be a flex sibling BEFORE title span, never inside ellipsis-clipped title
  assert.doesNotMatch(appJs, /class="(?:mini-)?sess-title">[^<]*sess-unread-dot/, "sess-unread-dot must not live inside ellipsis-clipped title span");
  // Regression (v1.3.87): frontend must filter already-dispatched queued items matching active user_prompt
  assert.match(appJs, /filterDispatchedQueueItems\(exact,\s*sess\)/, "getQueuedMessagesForSession must prune dispatched items");
  // Regression (v1.3.91): running session card showing only current_step must still render expand_full link
  assert.match(appJs, /const fullOnLive = !fullOnAi && showLiveStep;/, "running liveStep block must expose expand_full when aiSummary is empty");
  assert.match(appJs, /data-kind="\$\{isFailed \? "err" : "step"\}"[^>]*>[^<]*<\/span>\$\{fullOnLive \? fullLinkHtml : ""\}/, "liveStep/error header must render fullLinkHtml");
  assert.match(appJs, /if \(lc === "failed"\) return t\("act\.status\.failed"\);/, "sessionStatusText must render failed status");
  assert.match(appJs, /function checkForAppUpdate\(/, "app.js must expose GitHub Release update checker");
  assert.match(appJs, /downloadAndInstallApk\(/, "app.js must wire Android in-app APK updater");
  assert.match(appJs, /function resolveReplyMediaSrc\(/, "Reader must resolve local and remote image URLs via /api/reply-media");
  assert.match(appJs, /data-ext-url=/, "Reader must render clickable external links instead of stripping URLs");
  assert.match(appJs, /function openImageLightbox\(/, "Reader must support full-screen image lightbox preview");
  assert.match(appJs, /function stripProjectPrefixFromTitle\(/, "Grouped session cards must strip redundant project name prefix");
  assert.match(appJs, /function bootstrapWebModeDevice\(/, "Web/PWA mode must auto-pair from #token= hash and scrub URL");
  assert.match(appJs, /"X-VoPort-Client-Id": getWebClientId\(\)/, "Web/PWA fetch must send X-VoPort-Client-Id for server-side revoke");
  assert.match(appJs, /\/api\/attachments\/upload-raw\?filename=/, "Web/iOS Safari file input must upload via /api/attachments/upload-raw");
  const idxHtml = fs.readFileSync(path.join(wwwDir, "index.html"), "utf8");
  assert.match(idxHtml, /maximum-scale=1,\s*user-scalable=no/, "Viewport meta must prevent iOS Safari form focus auto-zoom");
});

test("Full Reply Reader renders GFM tables, code copy/diff, lists, callouts, and inline formats", () => {
  const styles = fs.readFileSync(path.join(wwwDir, "styles.css"), "utf8");
  assert.match(styles, /\.md-table-wrap\s*\{[\s\S]*overflow-x:\s*auto/, "GFM tables must be horizontally scrollable");
  assert.match(styles, /\.md-code-head\s*\{/, "Code blocks must have a header bar");
  assert.match(styles, /\.md-diff-add\s*\{/, "Diff code blocks must highlight additions");
  assert.match(styles, /\.md-task-box\.is-checked\s*\{/, "Task checkboxes must have checked styling");

  // Extract and execute the actual Markdown renderer functions in an isolated VM
  const extractFn = (name) => {
    const start = appJs.indexOf(`function ${name}(`);
    assert.ok(start >= 0, `Missing ${name}`);
    let depth = 0;
    let inBrace = false;
    for (let i = start; i < appJs.length; i++) {
      if (appJs[i] === "{") { depth++; inBrace = true; }
      else if (appJs[i] === "}") {
        depth--;
        if (inBrace && depth === 0) return appJs.slice(start, i + 1);
      }
    }
    throw new Error(`Unclosed ${name}`);
  };

  const sandbox = {
    t: (k) => k,
    escapeHtml: (s) => String(s || "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;"),
    resolveReplyMediaSrc: (u) => u,
  };
  const code = [
    extractFn("formatInlineMd"),
    extractFn("splitMdTableRow"),
    extractFn("parseMdTableAligns"),
    extractFn("renderCodeBlockHtml"),
    extractFn("renderSimpleMarkdown"),
  ].join("\n") + "\nthis.renderSimpleMarkdown = renderSimpleMarkdown;";
  vm.runInNewContext(code, sandbox);

  const md = [
    "#### 四级标题",
    "",
    "---",
    "",
    "| 项目 | 状态 | 进度 |",
    "| :--- | :---: | ---: |",
    "| **表格** | `OK` | 100% |",
    "| ~~旧方案~~ | *斜体* | [报告](</Users/ava/report.md>) |",
    "",
    "1. 第一步",
    "2. 第二步",
    "",
    "- [x] 已完成任务",
    "- [ ] 待办任务",
    "  - 缩进子项",
    "",
    "> [!WARNING]",
    "> 注意事项第一行",
    "> 注意事项第二行",
    "",
    "```diff",
    "@@ -1,2 +1,2 @@",
    "-old line",
    "+new line",
    "```",
  ].join("\n");

  const out = sandbox.renderSimpleMarkdown(md);
  assert.match(out, /<div class="md-h md-h4">四级标题<\/div>/);
  assert.match(out, /<hr class="md-hr" \/>/);
  assert.match(out, /<div class="md-table-wrap"><table class="md-table"><thead><tr><th style="text-align:left">项目<\/th><th style="text-align:center">状态<\/th><th style="text-align:right">进度<\/th><\/tr><\/thead>/);
  assert.match(out, /<del class="md-del">旧方案<\/del>/);
  assert.match(out, /<em>斜体<\/em>/);
  assert.match(out, /data-copy-path="\/Users\/ava\/report\.md"/);
  assert.match(out, /<ol class="md-ol"><li>第一步<\/li><li>第二步<\/li><\/ol>/);
  assert.match(out, /md-task-box is-checked/);
  assert.match(out, /class="md-li-sub"/);
  assert.match(out, /md-callout-warning[\s\S]*注意事项第一行<br>注意事项第二行/);
  assert.match(out, /data-copy-code="1"/);
  assert.match(out, /md-diff-add[\s\S]*\+new line/);
  assert.match(out, /md-diff-del[\s\S]*-old line/);

  // Regression: angle-bracket images/links with query strings containing & must render cleanly
  const angleAmpOut = sandbox.renderSimpleMarkdown(
    "![chart](<https://example.com/a.png?w=1&h=2>) 和 [docs](<https://example.com/?a=1&b=2>)"
  );
  assert.match(angleAmpOut, /<img class="md-img" src="https:\/\/example\.com\/a\.png\?w=1&amp;h=2" alt="chart"/);
  assert.match(angleAmpOut, /<a class="md-link" href="https:\/\/example\.com\/\?a=1&amp;b=2" data-ext-url="https:\/\/example\.com\/\?a=1&amp;b=2">docs<\/a>/);
  // Regression (L2): escapeHtml must escape single quotes too
  assert.equal(sandbox.escapeHtml("a'b\"c<d>&e"), "a&#39;b&quot;c&lt;d&gt;&amp;e");
  // Regression: bare URL wrapped in bold/strikethrough or followed by CJK punctuation must not swallow delimiters
  const bareUrlOut = sandbox.renderSimpleMarkdown(
    "打开 **http://192.168.49.64**，点开第 5 个标签页（https://example.com/~user）和 ~~https://old.example~~"
  );
  assert.match(bareUrlOut, /<strong><a class="md-link" href="http:\/\/192\.168\.49\.64" data-ext-url="http:\/\/192\.168\.49\.64">http:\/\/192\.168\.49\.64<\/a><\/strong>，点开第 5/);
  assert.match(bareUrlOut, /（<a class="md-link" href="https:\/\/example\.com\/~user" data-ext-url="https:\/\/example\.com\/~user">https:\/\/example\.com\/~user<\/a>）/);
  assert.match(bareUrlOut, /<del class="md-del"><a class="md-link" href="https:\/\/old\.example" data-ext-url="https:\/\/old\.example">https:\/\/old\.example<\/a><\/del>/);
  assert.match(styles, /\.md-file-link \.md-code-inline[\s\S]{0,120}background:\s*transparent/, "Code inside file links must not render double pill boxes");
  // Regression: HTML <img>/<a> with &amp; query strings, emphasis inside links, titled links, tab-indented lists, no duplicate .md-code-inline in styles-compose.css
  const richEdgeOut = sandbox.renderSimpleMarkdown(
    '<img src="https://example.com/a.png?w=1&h=2" /> <a href="https://example.com/?a=1&b=2">docs</a> [**bold**](https://example.com) [titled](https://example.com "hi")\n- parent\n\t- child'
  );
  assert.match(richEdgeOut, /<img class="md-img" src="https:\/\/example\.com\/a\.png\?w=1&amp;h=2"/);
  assert.match(richEdgeOut, /<a class="md-link" href="https:\/\/example\.com\/\?a=1&amp;b=2" data-ext-url="https:\/\/example\.com\/\?a=1&amp;b=2">docs<\/a>/);
  assert.match(richEdgeOut, /<a class="md-link" href="https:\/\/example\.com" data-ext-url="https:\/\/example\.com"><strong>bold<\/strong><\/a>/);
  assert.match(richEdgeOut, /<a class="md-link" href="https:\/\/example\.com" data-ext-url="https:\/\/example\.com">titled<\/a>/);
  assert.match(richEdgeOut, /class="md-li-sub">child<\/li>/);
  const composeStyles = fs.readFileSync(path.join(wwwDir, "styles-compose.css"), "utf8");
  assert.doesNotMatch(composeStyles, /\.md-code-inline\s*\{/, "styles-compose.css must not duplicate .md-code-inline override");
  assert.match(styles, /\.md-file-link \.md-code-inline[\s\S]{0,140}border:\s*none/, "Code inside links must clear border from .md-code-inline");

  // Regression: inline triple backticks (e.g. ` ``` ` or `` ``` ``) must NOT open a fenced code block
  const inlineTicksMd = [
    "1. 第一项：同时保留围栏代码块（` ``` `）和双反引号（`` ``` ``）内的示例。",
    "2. **第二项**：继续正常渲染列表与 [链接](https://example.com)。",
    "",
    "````markdown",
    "```js",
    "console.log(1);",
    "```",
    "````",
  ].join("\n");
  const inlineOut = sandbox.renderSimpleMarkdown(inlineTicksMd);
  assert.match(inlineOut, /<code class="md-code-inline">```<\/code>/, "Inline triple backticks must render as inline code");
  assert.match(inlineOut, /<strong>第二项<\/strong>/, "Subsequent list items must not be swallowed into a code block");
  assert.match(inlineOut, /href="https:\/\/example\.com"/, "Subsequent links must still render normally");
  assert.match(inlineOut, /<span class="md-code-lang">markdown<\/span>/, "4-backtick outer fence must wrap inner 3-backtick fence");
  assert.match(inlineOut, /console\.log\(1\);/, "Nested code inside 4-backtick fence must remain intact");
});

test("Codex dual-window (5h+7d) renders symmetric dials & WorkBuddy/WorkBuddy AI promote to Hero Cards", () => {
  assert.match(appJs, /function creditQuotaInfo\(/, "Unified creditQuotaInfo must support workbuddy and workbuddy-ai");
  assert.match(appJs, /function getHeroCreditAgents\(/, "Hero credit agents helper must exist");
  assert.match(appJs, /dial-cx-dual/, "Taste layout must render dual-ring Codex card when both 5h and weekly exist");
  assert.match(appJs, /isCodexRateLimited\(/, "Codex card must detect rate-limit reached state");
  assert.match(appJs, /!heroCreditIds\.has\(a\.id\)/, "Extra small-box grid must exclude agents already rendered as Hero Cards");
  assert.match(appJs, /creditCards/, "Taste layout must render WorkBuddy/WorkBuddy AI Hero Cards");
  assert.match(appJs, /creditBlocks/, "Swiss layout must render WorkBuddy/WorkBuddy AI Hero Cards");
  assert.match(appJs, /creditModules/, "Classic layout must render WorkBuddy/WorkBuddy AI Hero Cards");
  assert.match(appJs, /creditApBlocks/, "AgentPager layout must render WorkBuddy/WorkBuddy AI Hero Cards");
  assert.match(appJs, /data\.custom_quotas/, "Hero credit cards must include custom_quotas from SQLite QuotaStore");
  assert.match(appJs, /_dragReorderBound/, "Agent switcher rail must support long-press vertical drag-to-reorder");
  assert.match(stylesCss, /\.rail-agent-btn\.is-dragging/, "Dragging rail agent icon must have visual elevation style");
});

test("Upload progress, SHA-256 dedup, per-session drafts, and Dual Input Mode (Discord immersive chat)", () => {
  assert.match(appJs, /function uploadFileWithProgressAndDedup\(/, "Attachment upload must support progress + SHA-256 dedup");
  assert.match(appJs, /\/api\/attachments\/check\?sha256=/, "Client must pre-check SHA-256 hash before uploading");
  assert.match(appJs, /xhr\.upload\.onprogress/, "Upload must track real XHR progress");
  assert.match(appJs, /function saveActiveSessionDraft\(/, "Per-session draft isolation must exist");
  assert.match(appJs, /function restoreActiveSessionDraft\(/, "Switching sessions must restore target draft");
  assert.match(appJs, /sess-draft-tag/, "Session list must surface [草稿] badge");
  assert.match(appJs, /data-input-mode/, "Settings must expose compact/immersive input mode toggle");
  assert.match(appJs, /is-immersive-chat/, "Reader drawer must support Discord-style full-screen immersive chat");
  assert.match(appJs, /immersiveIdleActions/, "Immersive composer must swap History+Mic to Send when typing");
  // Verify pure-JS SHA-256 fallback produces exact NIST test vector for "abc"
  const start = appJs.indexOf("function sha256FallbackHex(");
  let depth = 0, inBrace = false, end = -1;
  for (let i = start; i < appJs.length; i++) {
    if (appJs[i] === "{") { depth++; inBrace = true; }
    else if (appJs[i] === "}") { depth--; if (inBrace && depth === 0) { end = i + 1; break; } }
  }
  const sb = {};
  vm.runInNewContext(appJs.slice(start, end) + "\nthis.sha = sha256FallbackHex;", sb);
  const digest = sb.sha(new TextEncoder().encode("abc"));
  assert.equal(digest, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
});

test("Wallet/credit balances render unified compact ledger without fake progress bars or arbitrary low thresholds across all 4 skins", () => {
  assert.match(appJs, /class="swiss-block swiss-wallet-ledger"/, "Impeccable skin must render unified frameless editorial ledger");
  assert.match(appJs, /class="dial-ag-card taste-wallet-ledger"/, "Taste skin must render unified rounded balance ledger");
  assert.match(appJs, /class="agent-module classic-wallet-ledger"/, "Racing skin must render unified pit-wall reserve ledger");
  assert.match(appJs, /class="ap-module ap-wallet-ledger"/, "AgentPager skin must render unified monospace balance ledger");
  assert.doesNotMatch(appJs, /class="wallet-pod"|class="odo-well"|class="ap-led-counter"/, "Old bloated nested wallet boxes must be removed");
  assert.match(appJs, /const balanceLevel = q\.credits <= 0 \? "crit" : "ok";/, "Positive credit/currency balances must stay neutral without arbitrary low-balance warnings");
  assert.match(stylesCss, /\.swiss-wallet-num/, "Impeccable wallet ledger styles must exist");
  assert.match(stylesCss, /\.taste-wallet-row/, "Taste wallet ledger styles must exist");
  assert.match(stylesCss, /\.cls-wallet-row/, "Racing reserve ledger styles must exist");
  assert.match(stylesCss, /\.ap-wallet-row/, "AgentPager wallet ledger styles must exist");
});

test("Every ICON_MAP entry has both regular and AgentPager pixel icon assets plus onerror fallback", () => {
  const iconMapBlock = appJs.match(/const ICON_MAP = \{([\s\S]*?)\n  \};/);
  assert.ok(iconMapBlock, "ICON_MAP must exist in app.js");
  const entryRe = /(?:"([^"]+)"|([a-zA-Z0-9_-]+))\s*:\s*\{\s*src:\s*"([^"]+)"(?:,\s*srcDark:\s*"([^"]+)")?/g;
  let count = 0;
  for (const m of iconMapBlock[1].matchAll(entryRe)) {
    const key = m[1] || m[2];
    const src = m[3];
    const srcDark = m[4];
    count += 1;
    assert.ok(fs.existsSync(path.join(wwwDir, src)), `Missing regular icon for ${key}: ${src}`);
    assert.ok(fs.existsSync(path.join(wwwDir, `assets/icons/pixel/${key}.svg`)), `Missing pixel icon for ${key}: assets/icons/pixel/${key}.svg`);
    if (srcDark) {
      assert.ok(fs.existsSync(path.join(wwwDir, srcDark)), `Missing dark regular icon for ${key}: ${srcDark}`);
      assert.ok(fs.existsSync(path.join(wwwDir, `assets/icons/pixel/${key}-dark.svg`)), `Missing dark pixel icon for ${key}: assets/icons/pixel/${key}-dark.svg`);
    }
  }
  assert.ok(count >= 20, `Expected at least 20 icons in ICON_MAP, found ${count}`);
  assert.match(appJs, /onerror="this\.onerror=null;this\.src=/, "Pixel icons must include onerror fallback to regular icon");
});

test("Safe reading font scale and Antigravity Retry button are wired across UI and styles", () => {
  assert.match(indexHtml, /data-read-scale="1\.15"/, "Settings must expose 4-stop reading font scale selector");
  assert.match(indexHtml, /id="readerFontDecBtn"/, "Full Reply Reader header must expose A- button");
  assert.match(indexHtml, /id="readerFontIncBtn"/, "Full Reply Reader header must expose A+ button");
  assert.match(indexHtml, /id="replyReaderRetryBtn"/, "Full Reply Reader footer must expose Antigravity Retry button");
  assert.match(indexHtml, /id="immersiveRetryBtn"/, "Full-Screen Chat must expose inline Retry bar button");
  assert.match(indexHtml, /id="immersiveStopBtn"/, "Full-Screen Chat must expose Stop generation button");
  assert.doesNotMatch(indexHtml, /id="readerCopyAllMenuBtn"/, "Top-right more menu must not have ambiguous Copy Latest Reply button");
  assert.match(appJs, /data-copy-turn-idx=/, "Each assistant reply must expose its own per-turn copy button");
  assert.match(appJs, /function formatReplyTimestamp\(/, "Turns must format and render reply timestamps");
  assert.match(indexHtml, /id="readerScrollBottomBtn"/, "Full-Screen Chat must provide floating scroll-to-bottom button");
  assert.match(appJs, /immersive-chat-lock/, "Full-Screen Chat must lock root overscroll on iOS Web/PWA");
  const snackZ = Number((stylesCss.match(/\n\.snackbar\s*\{[^}]*?z-index:\s*(\d+)/) || [])[1] || 0);
  const sheetZ = Number((stylesCss.match(/\n\.sheet-modal\s*\{[^}]*?z-index:\s*(\d+)/) || [])[1] || 0);
  assert.ok(snackZ > sheetZ, `.snackbar z-index (${snackZ}) must be above .sheet-modal (${sheetZ}) so toasts show in Full-Screen Chat`);
  assert.match(stylesCss, /--read-scale:\s*1;/, "Root must define --read-scale CSS custom property");
  assert.match(stylesCss, /calc\(0\.88rem \* var\(--read-scale, 1\)\)/, "Reader body must scale via --read-scale");
  assert.match(appJs, /\/api\/sessions\/retry/, "App must call /api/sessions/retry for failed Antigravity sessions");
  assert.doesNotMatch(appJs, /apiJson\(["']\/api\/sessions\/retry["'][\s\S]{0,160}JSON\.stringify\(/, "retryDesktopSession must not double-stringify body passed to apiJson");
  assert.match(appJs, /data-retry-sess=/, "Failed Antigravity session cards must render Retry button");
});

test("Settings uses Scheme B scoped directory (per-computer all-in-one + global preferences) and responsive split layout", () => {
  assert.match(indexHtml, /id="settingsSplitShell"/, "Settings must wrap directory and detail in settingsSplitShell");
  assert.match(indexHtml, /id="settingsBackBtn"/, "Settings detail view must provide Back button");
  for (const panel of ["devices", "display", "input", "alerts", "general", "about"]) {
    assert.match(
      indexHtml,
      new RegExp(`data-settings-panel="${panel}"`),
      `Settings must include panel "${panel}"`,
    );
  }
  assert.match(appJs, /data-config-dev=/, "Each paired computer row must expose Configure › button");
  assert.match(appJs, /function openSettingsDetail\(/, "openSettingsDetail must exist");
  assert.match(appJs, /function closeSettingsDetail\(/, "closeSettingsDetail must exist");
  assert.match(appJs, /function updateSettingsSummaries\(/, "updateSettingsSummaries must exist");
  assert.match(stylesCss, /@media \(min-width: 720px\)\s*\{\s*\.settings-split-shell/, "Wide screens >= 720px must switch to split layout");
  assert.doesNotMatch(appJs, /\bgetDeviceBaseUrl\b/, "checkForAppUpdate must not call undefined getDeviceBaseUrl");
  assert.match(indexHtml, /id="settingsUpdateDot"/, "About row must include update red dot");
  assert.match(indexHtml, /id="btnStarGithub"/, "About page must include GitHub Star button");
  assert.match(indexHtml, /id="confirmDeleteDeviceModal"/, "Deleting a computer must require confirmation modal");
  assert.match(appJs, /t\("set\.dev_config_btn"\)/, "Computer row CTA must use localized set.dev_config_btn key");
});

test("All data-i18n and t() keys exist in locales/voport_i18n.json and version pill stays synced", () => {
  const dict = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "locales", "voport_i18n.json"), "utf8"));
  const keys = new Set(Object.keys(dict.messages || {}));
  const missingHtml = [...indexHtml.matchAll(/data-i18n(?:-placeholder)?="([^"]+)"/g)]
    .map((m) => m[1])
    .filter((k) => !keys.has(k));
  const missingJs = [...appJs.matchAll(/\bt\("([a-zA-Z0-9_.-]+)"/g)]
    .map((m) => m[1])
    .filter((k) => !keys.has(k));
  assert.deepEqual([...new Set(missingHtml)], [], "Every data-i18n key in index.html must exist in voport_i18n.json");
  assert.deepEqual([...new Set(missingJs)], [], "Every t() key in app.js must exist in voport_i18n.json");
  const verMatch = manifestXml.match(/android:versionName="([^"]+)"/);
  assert.ok(verMatch, "versionName must exist");
  assert.match(
    indexHtml,
    new RegExp(`id="appUpdateVerPill">v${verMatch[1].replace(/\./g, "\\.")}<`),
    "appUpdateVerPill must match AndroidManifest versionName",
  );
});

test("Full-Screen Chat overflow menu supports local Rename Session & Mark as Unread", () => {
  assert.match(indexHtml, /id="readerRenameSessBtn"/, "Reader overflow menu must include Rename Session button");
  assert.match(indexHtml, /id="readerMarkUnreadBtn"/, "Reader overflow menu must include Mark as Unread button");
  assert.match(indexHtml, /id="renameSessionModal"/, "Rename Session modal must exist");
  assert.match(appJs, /function getSessionDisplayTitle\(/, "Session display title helper must apply local aliases");
  assert.match(appJs, /function markSessionUnreadManual\(/, "Manual mark-as-unread helper must exist");
  assert.match(appJs, /prefSet\("session_aliases"/, "Session aliases must persist locally");
  assert.match(appJs, /prefSet\("unread_session_ids"/, "Unread session IDs must persist locally");
});

test("Full-Screen Chat supports live auto-refresh, thinking bubble, new-reply pill, bg banner & back unread badge", () => {
  assert.match(indexHtml, /id="readerBackBadge"/, "Back button must include unread badge element");
  assert.match(indexHtml, /id="readerBgBanner"/, "Full-Screen Chat must include background session notification banner");
  assert.match(indexHtml, /id="readerNewReplyLabel"/, "Scroll-to-bottom button must include new reply label");
  assert.match(appJs, /function syncOpenReaderWithSessions\(/, "Open reader must auto-sync with session polling updates");
  assert.match(appJs, /function buildReaderLiveStatusHtml\(/, "Running session must render live thinking/executing status bubble");
  assert.match(appJs, /function showReaderBgBanner\(/, "Background session completion must show in-app banner");
  assert.match(appJs, /function syncReaderBackBadge\(/, "Back button unread badge must sync with unread count");
  assert.match(appJs, /syncOpenReaderWithSessions\(bundle\.sessions/, "fetchSessions must invoke syncOpenReaderWithSessions");
  assert.match(stylesCss, /\.reader-bg-banner\b/, "CSS must style the background session banner");
  assert.match(stylesCss, /\.reader-live-status\b/, "CSS must style the live thinking indicator");
  assert.match(stylesCss, /\.reader-back-badge\b/, "CSS must style the back button unread badge");
  assert.match(appJs, /function getActiveSendTarget\(/, "Full-Screen Chat must resolve send target from readerSessionMeta");
  assert.match(appJs, /const target = getActiveSendTarget\(\);/, "Both text & voice send must use getActiveSendTarget()");
});

test("Web/iOS mode supports photo-QR pairing via jsQR and paste-pairing-link auto-parse", () => {
  assert.match(indexHtml, /id="webQrFileInput"[^>]*accept="image\/\*"/, "Web photo QR input must exist");
  assert.doesNotMatch(indexHtml, /id="webQrFileInput"[^>]*capture=/, "webQrFileInput must NOT set capture= so iOS shows both Camera and Photo Library");
  assert.match(indexHtml, /id="pastePairLinkBtn"/, "Add computer form must include Paste Pairing Link button");
  assert.match(appJs, /function _computeOtsuThreshold\(/, "QR binarization must use Otsu thresholding (not global mean) for dark-mode monitor photos");
  assert.match(appJs, /function decodeQrFromImageFile\(/, "Web QR image decoder must exist");
  assert.match(appJs, /if \(!imgSource\)[\s\S]{0,120}createObjectURL\(file\)/, "QR decoder must fall back from createImageBitmap to <img> on iOS Safari / PWA");
  assert.match(appJs, /ctx\.fillStyle = "#ffffff";\s*ctx\.fillRect\(0, 0, dw, dh\);/, "QR canvas must fill white background before drawImage");
  assert.match(appJs, /function tryFillAddDeviceFromPairingLink\(/, "Paste pairing link auto-parser must exist");
  assert.match(appJs, /hashParams\.get\("hosts"\)/, "Universal HTTP pairing URL parser must support #hosts= multi-NIC failover");
  assert.match(appJs, /vendor\/jsQR\.js/, "Offline jsQR decoder must be loaded lazily");
  assert.match(appJs, /for \(let pass = 0; pass < 8 && s\.includes\("\\u0000MDTOK"\); pass\+\+\)/, "formatInlineMd must restore nested MDTOK placeholders iteratively (e.g. [`commit`](url))");
  assert.ok(
    fs.existsSync(path.join(__dirname, "app", "src", "main", "assets", "www", "vendor", "jsQR.js")),
    "Offline vendor/jsQR.js must exist in www assets",
  );
});

test("Unread blue dot keeps session titles flex:1 so title is never pushed to center", () => {
  assert.match(
    stylesCss,
    /\.sess-title\s*\{[^}]*flex:\s*1;[^}]*min-width:\s*0;/s,
    ".sess-title must have flex: 1 and min-width: 0 so unread dot sits snug next to title",
  );
  assert.match(
    stylesCss,
    /\.mini-sess-title\s*\{[^}]*flex:\s*1;[^}]*min-width:\s*0;/s,
    ".mini-sess-title must have flex: 1 and min-width: 0 so unread dot sits snug next to title",
  );
});

test("Full-Screen Chat history & voice backfill syncs into immersiveDraftInput with draft-only toast", () => {
  assert.match(appJs, /function setActiveComposeText\(/, "Unified compose backfill helper must exist");
  assert.match(appJs, /if \(immTa\) immTa\.value = nextVal;/, "Backfill must sync into immersiveDraftInput");
  assert.match(appJs, /showSnack\(t\("history\.filled_draft"\)\)/, "History backfill must use localized draft-only toast");
  assert.match(appJs, /showSnack\(t\("voice\.filled_draft"\)\)/, "Voice backfill must use localized draft-only toast");
});

test("Stop generation passes session_title & uses getActiveSendTarget across all agents", () => {
  assert.match(appJs, /state\.pendingStopSessTitle\s*=/, "Stop confirm modal must retain target session title");
  assert.match(
    appJs,
    /body:\s*\{\s*agent:\s*aid,\s*session_id:\s*sid,\s*session_title:\s*stitle\s*\}/,
    "/api/composer/stop must forward session_id and session_title so desktop switches to target session first",
  );
});

test("iOS Web/PWA sound engine synthesizes PCM WAV via HTMLAudioElement with playback audioSession", () => {
  assert.match(appJs, /navigator\.audioSession\.type\s*=\s*"playback"/, "iOS 17+ audioSession must be set to playback");
  assert.match(appJs, /function renderSoundCueWavDataUri\(/, "PCM WAV synthesizer must exist for iOS HTMLAudioElement");
  assert.match(appJs, /function playHtmlAudioWav\(/, "HTMLAudioElement player must exist as primary Web/iOS sound path");
  assert.match(appJs, /if \(audio\.src !== uri\)/, "Must guard currentTime reset when assigning new src on iOS WebKit");
});

test("Retired Codex multi-account extra list & LAN blind-scan dead code stay removed", () => {
  assert.doesNotMatch(appJs, /function renderCodexExtraAccountsHtml\(/, "Retired renderCodexExtraAccountsHtml must stay removed");
  assert.doesNotMatch(appJs, /function renderDiscoveredHosts\(/, "Retired LAN blind-scan renderDiscoveredHosts must stay removed");
  assert.doesNotMatch(appJs, /\$\("discoverBtn"\)|\$\("toggleAddDeviceBtn"\)|\$\("refreshBtn"\)/, "Dead DOM refs must stay removed");
});

test("Battle Record (战绩可查) entry, drawer, multi-device cache & 180-day API are wired", () => {
  assert.match(indexHtml, /id="openBattleRecordBtn"/, "Quotas tab must render Battle Record entry button");
  assert.match(indexHtml, /id="battleRecordDrawer"/, "Battle Record fullscreen drawer must exist");
  assert.match(appJs, /\/api\/battle-record\?days=180/, "Frontend must query /api/battle-record?days=180");
  assert.match(appJs, /battle_record_cache/, "Frontend must persist cross-device Battle Record cache for offline hosts");
  assert.match(appJs, /function mergeBattleRecords\(/, "Cross-device account merger must exist");
  assert.match(appJs, /br-acct-badge has-icon/, "Battle Record cross-device list must render real Agent icons");
});

test("Settings tab is full-screen (hides topbar) with simplified QR/link pairing and no LAN blind-add", () => {
  assert.match(stylesCss, /:root\[data-tab="settings"\]\s+\.top-bar[\s\S]{0,60}display:\s*none;/, "Settings tab must hide topbar");
  assert.match(stylesCss, /:root\[data-tab="activity"\]\s+\.top-bar\s*\{\s*display:\s*none;/, "Activity tab must also hide topbar");
  assert.match(stylesCss, /:root\[data-tab="settings"\]\s+\.main-content[\s\S]{0,80}--inset-top/, "Settings & Activity tabs must preserve top safe-area inset");
  assert.match(indexHtml, /id="activityDevFilterBtn"/, "Activity tab must use lightweight funnel device filter button");
  assert.match(indexHtml, /id="activityDevSheet"/, "Activity tab must use custom device Bottom Sheet instead of native select");
  assert.doesNotMatch(indexHtml, /id="activityDeviceSelect"/, "Native select dropdown must be removed from Activity tab");
  assert.match(appJs, /act\.enter_chat/, "Activity expanded card must consolidate actions into single Enter Chat button");
  assert.match(appJs, /state\.inputMode === "immersive" && jSid[\s\S]{0,160}openReplyReader\([^)]*\{\s*immersive:\s*true\s*\}/, "Activity Enter Chat in immersive mode must open full-screen chat with immersive:true");
  assert.match(appJs, /img\.closest\("\.reply-turn-bubble, \.reply-turn"\)/, "Image lightbox gallery must be scoped to the current reply turn only");
  assert.match(indexHtml, /class="settings-page-title"/, "Settings Level 1 must render clean page title");
  assert.doesNotMatch(indexHtml, /id="discoverBtn"/, "Insecure LAN blind-scan button must be removed");
  assert.doesNotMatch(indexHtml, /id="discoveredBox"/, "Insecure LAN blind-add list must be removed");
  assert.doesNotMatch(indexHtml, /id="toggleAddDeviceBtn"/, "Redundant manual toggle button must be merged into pastePairLinkBtn");
  assert.match(indexHtml, /data-i18n="pair\.paste_or_manual_btn"/, "Merged Paste Link / Manual button must exist");
  assert.match(appJs, /data-drag-dev=/, "Multi-computer list must support drag-to-reorder handle");
  assert.match(appJs, /settings\.token_required_toast/, "Manual device add must enforce required access token");
  assert.match(appJs, /function notifyDeviceAuthExpired\(/, "401 token mismatch must trigger friendly re-pair prompt");
  assert.match(appJs, /res\.status === 401/, "apiJson & probeSingleHost must distinguish 401 token mismatch from offline");
  assert.match(appJs, /applyDeviceAppearance\(dev\);[\s\S]{0,400}renderQuotas\(null\);/, "Offline device switch must immediately switch appearance and clear previous device quotas/sessions");
  assert.match(appJs, /function stepLightbox\(/, "Image lightbox must support multi-image gallery navigation");
  assert.match(appJs, /img-lightbox-counter/, "Image lightbox must render current/total slide counter");
  assert.match(appJs, /img-lightbox-track/, "Image lightbox must use a continuous horizontal carousel track for smooth swiping");
  assert.match(appJs, /translate3d\(/, "Image lightbox carousel and zoom must use GPU-accelerated translate3d");
  assert.match(appJs, /Date\.now\(\) - \(zs\._lastTouchTs \|\| 0\) < 600/, "Image lightbox must suppress browser-synthesized dblclick after touch double-tap to prevent snap-back");
  assert.match(stylesCss, /\.img-lightbox[\s\S]{0,400}touch-action:\s*none;/, "Image lightbox must set touch-action: none for pinch zoom and horizontal swipe");
  assert.match(stylesCss, /\.img-lightbox-slide[\s\S]{0,220}flex:\s*0 0 100%/, "Image lightbox slides must span full stage width for seamless paging");
  assert.match(indexHtml, /id="immersivePromptSlot"/, "Full-Screen Chat must provide a slot for interactive choice cards");
  assert.match(appJs, /immersiveQueueBar"\)\.addEventListener\("click"[\s\S]{0,900}data-dismiss-queue/, "Full-Screen Chat queue bar must match data-dismiss-queue attribute");
  assert.match(appJs, /immersiveQueueBar"\)\.addEventListener\("click"[\s\S]{0,300}data-steer-id/, "Full-Screen Chat queue bar must match data-steer-id attribute");
  assert.match(appJs, /if \(!shouldShowCompose && !state\.readerImmersive && state\.composeTrayOpen\)/, "updateComposeMeta must not auto-close the + tray during 3s polls while Full-Screen Chat is open");
  assert.match(appJs, /function hydrateMermaidBlocks\(/, "Full-Screen Chat must hydrate Mermaid code blocks offline");
  assert.match(appJs, /securityLevel:\s*"strict"/, "Mermaid renderer must enforce strict securityLevel against XSS");
  assert.match(appJs, /function openMermaidLightbox\(/, "Mermaid diagrams must support full-screen pinch-zoom & drag viewer");
  assert.ok(fs.existsSync(path.join(wwwDir, "vendor", "mermaid.min.js")), "Offline vendor/mermaid.min.js must be bundled");
});

test("Smoke regressions: Android Back z-order, active device delete, optimistic chat bubble, pair_code paste, safe-area", () => {
  // 1. Android Back gesture must close topmost overlays BEFORE closing full-screen chat drawer
  const backStart = appJs.indexOf("window.onAndroidBack = () => {");
  assert.ok(backStart > 0, "window.onAndroidBack must be defined");
  const backBody = appJs.slice(backStart, backStart + 2200);
  const idxImgLb = backBody.indexOf("replyImgLightbox");
  const idxMmdLb = backBody.indexOf("mermaidZoomOverlay");
  const idxMoreMenu = backBody.indexOf("readerMoreMenu");
  const idxReader = backBody.indexOf("replyReaderDrawer");
  assert.ok(idxImgLb > 0 && idxImgLb < idxReader, "Android Back must close #replyImgLightbox before #replyReaderDrawer");
  assert.ok(idxMmdLb > 0 && idxMmdLb < idxReader, "Android Back must close #mermaidZoomOverlay before #replyReaderDrawer");
  assert.ok(idxMoreMenu > 0 && idxMoreMenu < idxReader, "Android Back must close #readerMoreMenu before #replyReaderDrawer");

  // 2. Deleting the active device must clear stale banner/creds and immediately switch/connect
  const delStart = appJs.indexOf("function confirmDeleteDevice()");
  assert.ok(delStart > 0, "confirmDeleteDevice must exist");
  const delBody = appJs.slice(delStart, delStart + 1200);
  assert.match(delBody, /hideBanner\(\)/, "confirmDeleteDevice must hide stale error/revoked banner");
  assert.match(delBody, /state\.activeToken\s*=\s*""/, "confirmDeleteDevice must clear stale activeToken");
  assert.match(delBody, /connectAndSync\(false\)/, "confirmDeleteDevice must immediately reconnect to next active device");

  // 3. Full-screen chat must render instant 0ms optimistic user bubble & reconcile with host logs
  assert.match(appJs, /function addReaderOptimisticUserTurn\(/, "Full-screen chat must define addReaderOptimisticUserTurn");
  assert.match(appJs, /function mergeOptimisticUserTurns\(/, "Full-screen chat must reconcile/dedupe optimistic turns");
  assert.match(appJs, /addReaderOptimisticUserTurn\(state\.readerSessionMeta\.id,\s*optText,\s*optImages\)/, "submitChat must immediately render optimistic user bubble (with images) in immersive mode");

  // 4. Paste-link & Web hashchange must support one-time pair_code exchange without stale-token boot race
  assert.match(appJs, /if \(parsed\.pairCode\)\s*\{[\s\S]{0,160}handleQrPairing\(s\)/, "Paste pairing link must auto-exchange one-time pair_code");
  assert.match(appJs, /window\.addEventListener\("hashchange"/, "Web mode must handle hashchange for QR re-pairing into open tab");
  assert.match(appJs, /if \(!webBootstrapPromise\)\s*\{\s*connectAndSync\(false\);/, "boot() must not race stale token before Web pair-exchange completes");

  // 5. Battle Record & Lightbox top safe-area must respect Android status bar inset
  const stylesComposeCss = fs.readFileSync(path.join(wwwDir, "styles-compose.css"), "utf8");
  assert.match(stylesComposeCss, /\.battle-sheet-card[\s\S]{0,400}--inset-top/, "Battle Record sheet must respect --inset-top safe area");
  assert.match(stylesCss, /\.img-lightbox-close[\s\S]{0,300}--inset-top/, "Image lightbox close button must respect --inset-top safe area");

  // 6. i18n plan labels, Retina SVG Mermaid zoom & header-based auth media hydration
  assert.match(appJs, /function localizePlanLabel\(/, "Wallet plan labels (Trial/Pay-as-you-go) must be localized via localizePlanLabel");
  assert.match(appJs, /st\.baseW \* st\.fitScale \* st\.scale[\s\S]{0,120}svg\.style\.width\s*=\s*`\$\{w\}px`/, "Mermaid zoom must resize real SVG layout dimensions for crisp Retina rendering");
  assert.match(appJs, /function hydrateAuthReplyImages\(/, "Reply media must hydrate images via authenticated fetch header");
  assert.match(appJs, /X-VoPort-Client-Version/, "Web/App requests must report X-VoPort-Client-Version");

  // 7. Android MainActivity WebView hardening & consistent client identity headers
  const mainActivity = fs.readFileSync(
    path.resolve(wwwDir, "..", "..", "java", "com", "voport", "app", "MainActivity.java"),
    "utf8"
  );
  assert.match(mainActivity, /shouldOverrideUrlLoading/, "Android WebView must guard external navigation via shouldOverrideUrlLoading");
  assert.match(mainActivity, /getClientVersionLabel\(\)/, "Android MainActivity must report client version label");
  assert.match(mainActivity, /replace\("\+", "%20"\)/, "Android URLEncoder client headers must encode spaces as %20 instead of '+'");

  // 8. iOS Home Screen PWA must never stay stuck loading on null quotas or replayed expired #pair_code
  assert.match(appJs, /function renderQuotas\(data\)\s*\{[\s\S]{0,120}if \(!data \|\| typeof data !== "object"\)/, "renderQuotas(null) must guard against null data without throwing");
  assert.match(appJs, /if \(!dev && !hashToken && !hashPairCode\)\s*\{\s*return null;/, "iOS PWA with empty localStorage must not fabricate a tokenless placeholder device");
  assert.match(appJs, /if \(createdPlaceholder && !targetWebDev\.token\)[\s\S]{0,360}dismissBootOverlay\(true\)/, "iOS PWA replaying an expired bookmark #pair_code must dismiss boot overlay and fall back cleanly");
  assert.match(appJs, /function renderQuotas\(data\)[\s\S]{0,2200}data-offline-scan="1"[\s\S]{0,1200}launchQrScanner\(\)/, "Whenever active device cannot connect, Home must show Scan QR reconnect button");
  assert.doesNotMatch(appJs, /function openManualDeviceAdd\(\)[\s\S]{0,300}hostInput\.focus\(\)/, "openManualDeviceAdd must not auto-focus input and hide bottom tab bar via IME");

  // 9. iOS standalone PWA must pair black-translucent status bar + 100lvh physical height + overflow:hidden + theme-color repaint
  assert.match(indexHtml, /name="apple-mobile-web-app-status-bar-style"\s+content="black-translucent"/, "iOS PWA must use black-translucent status bar for seamless splash/header");
  assert.doesNotMatch(stylesCss, /display-mode:\s*standalone[\s\S]{0,260}overflow:\s*visible/, "iOS standalone PWA must keep html/body overflow hidden to prevent lingering document scrollbar");
  assert.match(stylesCss, /display-mode:\s*standalone[\s\S]{0,260}overscroll-behavior:\s*none/, "iOS standalone PWA must disable document overscroll bounce");
  assert.match(stylesCss, /display-mode:\s*standalone[\s\S]{0,420}height:\s*100lvh/, "iOS standalone PWA with black-translucent must use 100lvh to prevent bottom black bar gap");
  assert.match(appJs, /function syncThemeColorMeta\(\)[\s\S]{0,520}replaceChild/, "syncThemeColorMeta must replace <meta name=theme-color> node to force iOS Safari status-bar repaint");
  assert.match(appJs, /function _performDismissBootOverlay\(\)[\s\S]{0,360}syncThemeColorMeta\(\)/, "Dismissing splash overlay must repaint theme-color so iOS status bar never stays stuck blue");

  // 10. Compose image thumbnails must be 64x64px, tap-to-preview via lightbox, with separate x remove button
  assert.match(stylesComposeCss, /\.att-thumb-chip\s*\{[\s\S]{0,120}width:\s*64px;[\s\S]{0,40}height:\s*64px;/, "Compose image thumbnail must be enlarged to 64x64px");
  assert.match(appJs, /function previewSelectedAttachment\(/, "Compose image thumbnail must support tap-to-preview via openImageLightbox");
  assert.match(appJs, /data-preview-att="\$\{idx\}"[\s\S]{0,220}<button[^>]+class="att-thumb-x"[^>]+data-rm-att="\$\{idx\}"/, "Thumbnail tap must preview while corner x button removes");

  // 11. Zero-device onboarding must ONLY display on the .active tab panel & Web CTA scans QR directly
  assert.match(stylesCss, /\.view-panel\.active\.is-zero-device\s*\{/, "Zero-device onboarding rule must be scoped to .view-panel.active");
  assert.doesNotMatch(stylesCss, /(?:^|\n)\.view-panel\.is-zero-device\s*\{\s*display:\s*flex;/, "Unscoped .view-panel.is-zero-device must not override display:none on inactive tabs");
  assert.match(appJs, /function renderOnboardingCardHtml\([\s\S]{0,450}const primaryAction = "scan";[\s\S]{0,80}const primaryLabel = t\("onboard\.scan_cta"\);/, "Web zero-device onboarding CTA must directly invoke QR scan");

  // 12. Android IME breathing cushion above keyboard (Pixel 7 edge-to-edge)
  assert.match(stylesCss, /:root\[data-ime="open"\] \.app-shell\s*\{\s*bottom:\s*calc\(var\(--ime-bottom\) \+ 12px\);/, "Compact input shell must keep breathing cushion above Android IME");
  assert.match(stylesCss, /:root\[data-ime="open"\] #replyReaderDrawer\.is-immersive-chat \.dc-composer-wrap\s*\{\s*padding-bottom:\s*calc\(18px \+ var\(--ime-bottom, 0px\)\);/, "Immersive chat composer must keep breathing cushion above Android IME");

  // 13. iOS Web/PWA full-screen chat must track visualViewport.offsetTop & contain textarea scroll
  assert.match(appJs, /function syncImmersiveViewport\(\)[\s\S]{0,900}const vvTop = Math\.max\(0, Math\.round\(vv\.offsetTop \|\| 0\)\);[\s\S]{0,1000}drawer\.style\.top = `\$\{vvTop\}px`;/, "syncImmersiveViewport must track visualViewport.offsetTop when keyboard is open so textarea scroll never detaches drawer");
  assert.match(stylesCss, /\.dc-textarea\s*\{[\s\S]{0,420}overscroll-behavior:\s*contain;/, "Immersive chat textarea must contain overscroll to prevent iOS visual viewport panning");

  // 14. Scheme C Multi-Device Home Overview: top-right scan icon, pull-to-refresh, By Device / By Agent toggle & 4-skin CSS
  assert.match(indexHtml, /id="scanTopBtn"/, "Home top bar must expose minimal top-right QR scan button");
  assert.match(indexHtml, /id="homePtrIndicator"/, "Home must include pull-to-refresh indicator");
  assert.match(indexHtml, /id="homeViewSwitch"/, "Home sync strip must include By Device / By Agent toggle");
  assert.match(appJs, /function renderHomeAllDevicesOverview\(\)/, "app.js must define multi-device Home overview renderer");
  assert.match(appJs, /function renderSparseDeviceCardHtml\(/, "Sparse single-account devices must render compact horizontal card");
  assert.match(appJs, /function renderHomeByAgentHtml\(/, "By-Agent cross-device comparison renderer must be defined");
  assert.match(appJs, /const subLine = walletSublineText\(info\);[\s\S]{0,800}info\.displayVal/, "By-Agent balance ledger must render real displayVal and walletSublineText");
  assert.match(appJs, /function bindHomePullToRefresh\(\)/, "Home pull-to-refresh gesture must be wired");
  assert.match(stylesCss, /:root\[data-skin="agentpager"\] \.hm-sparse-card/, "AgentPager skin must style multi-device Home components");
  assert.match(stylesCss, /:root\[data-skin="impeccable"\] \.hm-sparse-card/, "Impeccable skin must style multi-device Home components");
  assert.match(stylesCss, /:root\[data-skin="classic"\] \.hm-sparse-card/, "Classic skin must style multi-device Home components");
  assert.match(appJs, /if \(!data \|\| typeof data !== "object"\)[\s\S]{0,420}isHomeAllDevicesMode\(\)[\s\S]{0,300}renderHomeAllDevicesOverview\(\)/, "Partial offline in All-Devices mode must preserve remaining online hosts");
  assert.match(indexHtml, /data-native-only="1"/, "Android-native-only Settings items must be marked data-native-only for Web grey-out");
  assert.match(appJs, /is-web-unsupported[\s\S]{0,220}set\.web_unsupported/, "Web mode must mute native-only Settings items and show localized toast on tap");

  // 15. Round-6 security regressions: H1 reply-media origin check, H2 iOS NativeBridge, H3 PS base64, M9/M10 WebView hardening
  assert.match(appJs, /function isTrustedReplyMediaUrl\([\s\S]{0,420}parsed\.origin === expectedOrigin && parsed\.pathname === "\/api\/reply-media"/, "H1: hydrateAuthReplyImages must only attach X-VoPort-Token to exact same-origin /api/reply-media");
  const iosVc = fs.readFileSync(path.resolve(wwwDir, "..", "..", "..", "..", "..", "..", "ios", "VoPort", "VoPortViewController.swift"), "utf8");
  assert.match(iosVc, /window\.NativeBridge = bridge;/, "H2: iOS bridge must expose window.NativeBridge");
  assert.match(iosVc, /\/api\/attachments\/upload/, "H2: iOS attachment upload must target /api/attachments/upload");
  assert.match(iosVc, /"content_base64":\s*data\.base64EncodedString\(\)/, "H2: iOS attachment upload body must use content_base64");
  assert.doesNotMatch(iosVc, /"data_b64"/, "H2: iOS attachment upload must not use obsolete data_b64 field");
  assert.match(iosVc, /decidePolicyFor navigationAction/, "M10: iOS WKWebView must enforce navigation policy");
  assert.doesNotMatch(iosVc, /allowUniversalAccessFromFileURLs/, "M10: iOS WKWebView must not enable allowUniversalAccessFromFileURLs");
  assert.match(mainActivity, /setAllowFileAccess\(false\)/, "M9: Android WebView must disable allowFileAccess");
  assert.match(mainActivity, /setAllowFileAccessFromFileURLs\(false\)/, "M9: Android WebView must disable allowFileAccessFromFileURLs");
  assert.match(mainActivity, /setAllowUniversalAccessFromFileURLs\(false\)/, "M9: Android WebView must disable allowUniversalAccessFromFileURLs");
  assert.match(appJs, /if \(res\.status === 401 \|\| res\.status === 403\) dev\._authFailed = true;/, "probeSingleHost must mark _authFailed on 403 device_revoked as well as 401");
  assert.match(appJs, /auth\.token_set/, "HTTP devices must show token-paired label instead of misleading encrypted label");
  assert.match(appJs, /d\.error_code === "cross_origin_blocked"[\s\S]{0,120}pair\.cross_origin_hint/, "S3: Cross-host Web pairing 403 must show cross-origin hint instead of expired QR message");

  // 16. Read-only referenced document preview drawer (/api/reply-doc) & Android Back z-order
  assert.match(indexHtml, /id="replyDocDrawer"/, "Read-only document preview drawer must exist in index.html");
  assert.match(appJs, /async function openReplyDocPreview\(/, "openReplyDocPreview must be defined");
  assert.match(appJs, /window\.onAndroidBack = \(\) => \{[\s\S]{0,600}replyDocDrawer/, "Android Back must close replyDocDrawer before replyReaderDrawer");

  // 17. v1.5.3 hotfix regressions: never deadlock JavaBridge with CountDownLatch; load Android i18n JSON via NativeBridge
  const i18nJs = fs.readFileSync(path.join(wwwDir, "i18n.js"), "utf8");
  assert.doesNotMatch(mainActivity, /new\s+java\.util\.concurrent\.CountDownLatch|latch\.await\(/, "Android NativeBridge must never block JavaBridge with CountDownLatch waiting on UI thread");
  assert.match(mainActivity, /private volatile String currentMainFrameUrl/, "Android MainActivity must track main-frame URL in a volatile field");
  assert.match(mainActivity, /public String getI18nPackJson\(\)[\s\S]{0,260}www\/i18n\/voport_i18n\.json/, "Android NativeBridge must expose getI18nPackJson() for bundled assets under setAllowFileAccessFromFileURLs(false)");
  assert.match(i18nJs, /window\.NativeBridge[\s\S]{0,160}nb\.getI18nPackJson/, "i18n.js must load bundled translations via window.NativeBridge.getI18nPackJson before XHR fallback");

  // 18. Claude Desktop T1 parity: capability-driven Retry & native goal/compact modes
  assert.match(appJs, /function supportsDesktopRetry\(/, "supportsDesktopRetry helper must drive Retry button via adapter capabilities");
  assert.match(appJs, /capabilities\.supports_retry/, "supportsDesktopRetry must read capabilities.supports_retry");
  assert.match(appJs, /id: "goal"[\s\S]{0,140}"claude-desktop"/, "goal mode must include claude-desktop");
  assert.match(appJs, /id: "compact"[\s\S]{0,160}"claude-desktop", "claude"/, "compact mode must include claude-desktop and claude");
});
