(() => {
  "use strict";

  const USB_HOST = "127.0.0.1:8768";
  const MAX_RECORD_SECONDS = 180;
  const SLIDE_CANCEL_THRESHOLD_PX = 62;
  const SLIDE_LOCK_THRESHOLD_PX = 54;
  const native = window.NativeBridge || null;

  const FALLBACK_AGENTS = [
    { id: "codex", name: "Codex", vendor: "OpenAI", icon: "openai", has_quota: true, installed: true, default_enabled: true },
    { id: "antigravity", name: "Antigravity", vendor: "Google", icon: "antigravity", has_quota: true, installed: true, default_enabled: true },
    { id: "claude", name: "Claude Code", vendor: "Anthropic", icon: "claude", has_quota: false, installed: false, default_enabled: false },
    { id: "claude-desktop", name: "Claude Desktop", vendor: "Anthropic", icon: "claude-desktop", has_quota: false, installed: false, default_enabled: false },
    { id: "gemini", name: "Gemini CLI", vendor: "Google", icon: "gemini", has_quota: false, installed: false, default_enabled: false },
    { id: "grokbuild", name: "Grok Bot", vendor: "xAI", icon: "grok", has_quota: false, installed: false, default_enabled: false },
    { id: "muse", name: "Muse", vendor: "Meta", icon: "muse", has_quota: false, installed: false, default_enabled: false },
    { id: "opencode", name: "OpenCode", vendor: "OpenCode", icon: "opencode", has_quota: false, installed: false, default_enabled: false },
    { id: "openclaw", name: "OpenClaw", vendor: "OpenClaw", icon: "openclaw", has_quota: false, installed: false, default_enabled: false },
    { id: "hermes", name: "Hermes", vendor: "Nous Research", icon: "hermes", has_quota: false, installed: false, default_enabled: false },
    { id: "pi", name: "Pi", vendor: "Pi", icon: "pi", has_quota: false, installed: false, default_enabled: false },
    { id: "mcode", name: "MiniMax Code", vendor: "MiniMax", icon: "minimax", has_quota: false, installed: false, default_enabled: false },
    { id: "kimi", name: "Kimi Code", vendor: "Moonshot", icon: "kimi", has_quota: false, installed: false, default_enabled: false },
    { id: "dsh", name: "DeepSeek Harness", vendor: "DeepSeek", icon: "deepseek", has_quota: true, installed: false, default_enabled: false },
    { id: "omp", name: "Oh My Pi", vendor: "Oh My Pi", icon: "omp", has_quota: false, installed: false, default_enabled: false },
    { id: "copilot", name: "Copilot CLI", vendor: "GitHub", icon: "copilot", has_quota: false, installed: false, default_enabled: false },
    { id: "workbuddy", name: "WorkBuddy", vendor: "Tencent", icon: "workbuddy", has_quota: true, installed: false, default_enabled: false },
    { id: "workbuddy-ai", name: "WorkBuddy AI", vendor: "WorkBuddy (Intl)", icon: "workbuddy", has_quota: true, installed: false, default_enabled: false },
    { id: "codebuddy", name: "CodeBuddy", vendor: "Tencent", icon: "codebuddy", has_quota: false, installed: false, default_enabled: false },
    { id: "zcode", name: "ZCode", vendor: "Z.ai", icon: "zcode", has_quota: false, installed: false, default_enabled: false },
  ];

  const ICON_MAP = {
    openai: { src: "assets/icons/openai.svg", invert: true },
    antigravity: { src: "assets/icons/antigravity.png", invert: false },
    claude: { src: "assets/icons/claude.svg", invert: false },
    "claude-desktop": { src: "assets/icons/claude-desktop.svg", invert: false },
    gemini: { src: "assets/icons/gemini.svg", invert: false },
    grok: { src: "assets/icons/grok.svg", invert: true },
    muse: { src: "assets/icons/muse.svg", invert: false },
    cursor: { src: "assets/icons/cursor.svg", invert: true },
    copilot: { src: "assets/icons/github-copilot.svg", invert: true },
    opencode: { src: "assets/icons/opencode.svg", invert: true },
    hermes: { src: "assets/icons/hermes.png", invert: false },
    openclaw: { src: "assets/icons/openclaw.svg", invert: false },
    kimi: { src: "assets/icons/kimi.svg", srcDark: "assets/icons/kimi-dark.svg", invert: false },
    pi: { src: "assets/icons/pi.svg", invert: false },
    minimax: { src: "assets/icons/minimax.svg", invert: false },
    deepseek: { src: "assets/icons/deepseek.svg", invert: false },
    omp: { src: "assets/icons/omp.svg", invert: false },
    workbuddy: { src: "assets/icons/workbuddy.svg", invert: false },
    codebuddy: { src: "assets/icons/codebuddy.svg", invert: false },
    zcode: { src: "assets/icons/zcode.svg", invert: true },
    terminal: { src: "assets/icons/ui-terminal.svg", invert: true },
  };

  const state = {
    tab: "quotas",
    agent: "codex",
    autoSend: false,
    recording: false,
    recCancelling: false,
    recLocked: false,
    recLockPreview: false,
    recStartX: 0,
    recStartY: 0,
    recTouchId: null,
    busy: false,
    skinChoice: "taste",
    themeChoice: "system",
    globalSkinChoice: "taste",
    globalThemeChoice: "system",
    refreshSec: 300,

    // Multi-computer device list & live connection pool for 0ms instant switching
    devices: [],
    activeDeviceId: "",
    usbLiveDevice: null,
    hostPool: new Map(),
    poolTimer: null,
    renamingDeviceId: null,
    newDeviceOs: "macOS",
    discoveredHosts: [],
    homeScope: prefGet("home_scope_v1", "all") === "single" ? "single" : "all",
    homeGroupBy: prefGet("home_group_by_v1", "device") === "agent" ? "agent" : "device",

    // Active connection
    activeBaseUrl: "",
    activeToken: "",
    activeTransport: "offline",
    activeHostLabel: "",
    deviceSwitchSeq: 0,
    health: null,
    quotas: null,
    sessionsData: null,
    sessionsEtag: "",
    activeMissCount: 0,
    sessionsByDevice: new Map(),
    activityFilter: "all",
    activityDeviceFilter: "all",
    desktopSessionsOnly: true,
    groupSessionsByProject: true,
    expandedProjectGroups: new Set(),
    expandedProjectAll: new Set(),
    userCollapsedProjectGroups: new Set(),
    autoExpandedAgents: new Set(),
    selectedSessionByAgent: {},
    selectedSessionByDevice: {},
    newSessionDraftByAgent: {},
    expandedSessionIds: new Set(),
    sessionsTimer: null,
    deskMode: false,
    deskView: "tasks",
    deskOrientation: "auto",
    deskMaxItems: "auto",
    replyDefaultTurns: 3,
    screenTimeoutMode: "system",
    screenTimeoutMinutes: 5,
    deskClockTimer: null,
    deskHudTimer: null,
    webWakeLock: null,
    soundEnabled: true,
    soundPack: "arcade",
    hapticEnabled: true,
    ghostPromptEnabled: true,
    settingsCat: "devices",
    currentGhostPrompt: "",
    soundTrackerInit: false,
    prevLifecycles: {},
    notifyMode: "finish",
    notifTrackerInit: false,
    prevNotifLifecycles: {},
    externalBadgeEnabled: prefGet("external_badge_enabled", prefGet("unread_badge_enabled", "1")) !== "0",
    unreadSessionIds: (() => {
      try {
        const arr = JSON.parse(prefGet("unread_sessions_v1", "[]") || "[]");
        return new Set(Array.isArray(arr) ? arr.filter(Boolean) : []);
      } catch (_) {
        return new Set();
      }
    })(),
    coreStateMap: new Map(),
    pixelRafId: 0,

    // Multi-agent roster (per-device, auto-matched to each host's installed agents)
    agentsCatalog: FALLBACK_AGENTS.slice(),
    enabledAgents: ["codex", "antigravity"],
    enabledAgentsByDevice: {},
    selectedAgentByDevice: {},
    skillsByDeviceAgent: new Map(),
    selectedSkills: [],
    selectedModes: [],
    selectedMcps: [],
    selectedAttachments: [],
    composeTrayOpen: false,
    toolboxTab: "media",
    recentPhotos: [],
    recentPhotosLoaded: false,
    mediaPermGranted: false,
    uploadingPhotoIds: new Set(),
    composerState: null,
    composerFetching: false,
    // Queue maps for every agent (from /api/composer/state?agent=all).
    // Without this the activity view could only show queues for state.agent.
    composerQueuesByAgent: {},
    composerAllFetching: false,
    directSendMode: false,
    pendingStopSessId: "",
    pendingStopAgentId: "",
    inputMode: prefGet("input_mode_v1", "immersive") === "compact" ? "compact" : "immersive",
    readerImmersive: false,
    sessionDrafts: (() => {
      try {
        const parsed = JSON.parse(prefGet("session_drafts_v1", "{}") || "{}");
        return (parsed && typeof parsed === "object") ? parsed : {};
      } catch (_) {
        return {};
      }
    })(),
    modelPickerOpen: false,
    modelsCache: new Map(),
    pendingUploadMap: new Map(),
    activePrompt: null,
    promptSelectedIndices: new Set(),
    promptAnswers: {},
    promptResponding: false,
    readerFullReplyText: "",
    readerSessionMeta: null,
    readerLoadedTurns: 3,
    readerHasMore: false,
    readerLoadingMore: false,
    readerTargetBaseUrl: "",
    readerTargetToken: "",

    drafts: {},
    history: {},
    historyLimit: 50,
    lastAsrInfo: "",
    refreshTimer: null,
    snackTimer: null,
    pendingHttp: new Map(),
    httpSeq: 0,
    lastBackAt: 0,
  };

  const $ = (id) => document.getElementById(id);
  const t = (key, vars) => (window.VoPortI18n ? window.VoPortI18n.t(key, vars) : key);

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function iconHtml(iconKey, alt) {
    const key = ICON_MAP[iconKey] ? iconKey : "terminal";
    const info = ICON_MAP[key];
    const safeAlt = escapeHtml(alt || "");
    const isPixel = state.skinChoice === "agentpager";
    if (isPixel) {
      if (info.srcDark) {
        return `<img class="only-light px-art-icon" src="assets/icons/pixel/${key}.svg" onerror="this.onerror=null;this.src='${info.src}'" alt="${safeAlt}"><img class="only-dark px-art-icon" src="assets/icons/pixel/${key}-dark.svg" onerror="this.onerror=null;this.src='${info.srcDark}'" alt="${safeAlt}">`;
      }
      const cls = info.invert ? "invert-on-dark px-art-icon" : "px-art-icon";
      return `<img class="${cls}" src="assets/icons/pixel/${key}.svg" onerror="this.onerror=null;this.src='${info.src}'" alt="${safeAlt}">`;
    }
    if (info.srcDark) {
      return `<img class="only-light" src="${info.src}" alt="${safeAlt}"><img class="only-dark" src="${info.srcDark}" alt="${safeAlt}">`;
    }
    return `<img class="${info.invert ? "invert-on-dark" : ""}" src="${info.src}" alt="${safeAlt}">`;
  }

  function haptic(kind) {
    if (!state.hapticEnabled) return;
    if (native && typeof native.haptic === "function") {
      try { native.haptic(kind || "click"); } catch (_) {}
    }
  }

  function preserveMainScroll(fn) {
    const sc = $("mainScroll");
    const prevTop = sc ? sc.scrollTop : 0;
    const prevTab = state.tab;
    try {
      return fn();
    } finally {
      if (sc && prevTop > 0 && state.tab === prevTab) {
        sc.scrollTop = prevTop;
        requestAnimationFrame(() => {
          if (state.tab === prevTab && Math.abs(sc.scrollTop - prevTop) > 2) {
            sc.scrollTop = prevTop;
          }
        });
      }
    }
  }

  function showSnack(msg, durationMs) {
    const el = $("snackbar");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(state.snackTimer);
    state.snackTimer = setTimeout(() => el.classList.remove("show"), durationMs || 2600);
  }

  function prefGet(key, fallback) {
    if (native && typeof native.getPref === "function") {
      const v = native.getPref(key, fallback);
      return v === null || v === undefined ? fallback : v;
    }
    try {
      const v = localStorage.getItem("aip_" + key);
      return v === null ? fallback : v;
    } catch (_) {
      return fallback;
    }
  }

  function prefSet(key, val) {
    if (native && typeof native.setPref === "function") {
      try { native.setPref(key, String(val)); } catch (_) {}
    }
    try { localStorage.setItem("aip_" + key, String(val)); } catch (_) {}
  }

  /* ==================== DEVICE STORAGE (MULTI-HOST BACKWARD COMPATIBLE) ==================== */
  function normalizeHostPort(raw, defaultPort) {
    const clean = String(raw || "").trim().replace(/^https?:\/\//i, "").split("/")[0].replace(/\/+$/, "");
    if (!clean) return "";
    const fallbackPort = Number(defaultPort) > 0 && Number(defaultPort) <= 65535 ? Number(defaultPort) : 8768;
    return clean.includes(":") ? clean : clean + ":" + fallbackPort;
  }

  function extractHostname(hostOrUrl) {
    const clean = String(hostOrUrl || "").trim().replace(/^https?:\/\//i, "").split("/")[0];
    return clean.split(":")[0].toLowerCase();
  }

  function isLoopbackHost(hostOrUrl) {
    const h = extractHostname(hostOrUrl);
    return h === "127.0.0.1" || h === "localhost";
  }

  function isTailscaleHost(hostOrUrl) {
    const h = extractHostname(hostOrUrl);
    if (h.endsWith(".ts.net")) return true;
    const m = /^100\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(h);
    if (!m) return false;
    const second = Number(m[1]);
    return second >= 64 && second <= 127;
  }

  function isPrivateLanHost(hostOrUrl) {
    const h = extractHostname(hostOrUrl);
    if (h.endsWith(".local")) return true;
    if (/^192\.168\.\d{1,3}\.\d{1,3}$/.test(h)) return true;
    if (/^10\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(h)) return true;
    const m = /^172\.(\d{1,3})\.\d{1,3}\.\d{1,3}$/.exec(h);
    if (m) {
      const second = Number(m[1]);
      return second >= 16 && second <= 31;
    }
    return false;
  }

  function hostPriority(hostPort) {
    if (isLoopbackHost(hostPort)) return 0;
    if (isPrivateLanHost(hostPort)) return 1;
    if (isTailscaleHost(hostPort)) return 2;
    return 3;
  }

  function dedupeHosts(list, defaultPort) {
    const out = [];
    const seen = new Set();
    (list || []).forEach((item) => {
      const hp = normalizeHostPort(item, defaultPort);
      if (hp && !seen.has(hp)) {
        seen.add(hp);
        out.push(hp);
      }
    });
    return out;
  }

  function sortHostsByPreference(hosts) {
    return hosts
      .map((h, idx) => ({ h, idx, prio: hostPriority(h) }))
      .sort((a, b) => (a.prio - b.prio) || (a.idx - b.idx))
      .map((x) => x.h);
  }

  function getDeviceHosts(dev) {
    if (!dev) return [];
    const merged = [];
    if (Array.isArray(dev.hosts)) merged.push(...dev.hosts);
    if (dev.host) merged.push(dev.host);
    return sortHostsByPreference(dedupeHosts(merged));
  }

  const GENERIC_DEVICE_NAMES = new Set(["已配对电脑", "自定义电脑", "USB 直连电脑", ""]);

  function cleanDefaultHostname(raw) {
    const s = String(raw || "").trim();
    if (!s) return "";
    return s
      .replace(/\.ts\.net(\s+lan)?$/i, "")
      .replace(/\.local$/i, "")
      .replace(/\.lan$/i, "")
      .trim() || s;
  }

  function getDeviceDisplayName(dev) {
    if (!dev) return "电脑";
    if (dev.customName && dev.customName.trim()) return dev.customName.trim();
    if (dev.defaultName && dev.defaultName.trim()) return dev.defaultName.trim();
    if (dev.name && dev.name.trim()) return dev.name.trim();
    return extractHostname(dev.host || "") || "电脑";
  }

  function getDeviceDefaultSub(dev) {
    if (!dev) return "";
    const custom = (dev.customName || "").trim();
    const def = (dev.defaultName || "").trim();
    if (custom && def && custom.toLowerCase() !== def.toLowerCase()) return def;
    return "";
  }

  function normalizeDevice(dev) {
    const hosts = getDeviceHosts(dev);
    const primary = hosts[0] || normalizeHostPort(dev.host) || "";
    const rawName = String(dev.name || "").trim();
    let defaultName = cleanDefaultHostname(dev.defaultName || "");
    let customName = String(dev.customName || "").trim();

    if (!defaultName && rawName && !GENERIC_DEVICE_NAMES.has(rawName)) {
      defaultName = cleanDefaultHostname(rawName);
    }
    if (!customName && rawName && defaultName && rawName !== defaultName && !GENERIC_DEVICE_NAMES.has(rawName)) {
      customName = rawName;
    }

    const display = customName || defaultName || (dev.builtin ? "USB 直连电脑" : (rawName || extractHostname(primary) || "电脑"));
    return {
      ...dev,
      name: display,
      defaultName,
      customName,
      host: primary,
      hosts: hosts.length ? hosts : (primary ? [primary] : []),
      os: dev.os || "Desktop",
      token: dev.token || "",
      skin: dev.skin || "",
      theme: dev.theme || "",
    };
  }

  function shortSkinName(skin) {
    const key = ({ agentpager: "skin.short.agentpager", impeccable: "skin.short.impeccable", taste: "skin.short.taste", classic: "skin.short.classic" })[skin];
    return key ? t(key) : "";
  }

  function syncThemeColorMeta() {
    try {
      const bg = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim();
      if (!bg) return;
      const old = document.querySelector('meta[name="theme-color"]');
      const fresh = document.createElement("meta");
      fresh.name = "theme-color";
      fresh.content = bg;
      if (old && old.parentNode) {
        old.parentNode.replaceChild(fresh, old);
      } else if (document.head) {
        document.head.appendChild(fresh);
      }
    } catch (_) {}
  }

  function applyDeviceAppearance(dev) {
    const target = dev || getActiveDevice();
    state.skinChoice = (target && target.skin) || state.globalSkinChoice || "taste";
    state.themeChoice = (target && target.theme) || state.globalThemeChoice || "system";
    applyTheme();
    syncThemeColorMeta();
    const label = target ? getDeviceDisplayName(target) : "";
    if ($("skinCardSub")) {
      $("skinCardSub").textContent = label
        ? t("skin.host_bound_hint", { dev: label })
        : t("set.skins_sub");
    }
    if ($("themeFieldLabel")) {
      $("themeFieldLabel").textContent = label ? t("skin.theme_host_label", { dev: label }) : t("set.theme");
    }
  }

  function deviceHasHost(dev, hostPort) {
    const target = normalizeHostPort(hostPort);
    if (!target || !dev) return false;
    return getDeviceHosts(dev).includes(target);
  }

  function loadDevices() {
    let list = [];
    try {
      const raw = JSON.parse(prefGet("devices_v1", "[]"));
      if (Array.isArray(raw)) {
        list = raw
          .filter((d) => d && d.id && d.id !== "usb_local" && !d.builtin && (d.host || (Array.isArray(d.hosts) && d.hosts.length > 0)))
          .map(normalizeDevice)
          .filter((d) => d.host);
      }
    } catch (_) {}

    // Migrate legacy last_lan_host / custom_host seamlessly if user already paired a computer
    const legacyCustom = normalizeHostPort(prefGet("custom_host", ""));
    const legacyLan = normalizeHostPort(prefGet("last_lan_host", ""));
    if (legacyCustom && !isLoopbackHost(legacyCustom) && !list.some((d) => deviceHasHost(d, legacyCustom))) {
      list.push(normalizeDevice({ id: "dev_custom", name: "自定义电脑", host: legacyCustom, hosts: [legacyCustom], os: "macOS", token: "" }));
    }
    if (legacyLan && !isLoopbackHost(legacyLan) && !list.some((d) => deviceHasHost(d, legacyLan))) {
      list.push(normalizeDevice({ id: "dev_lan_prev", name: "已配对电脑", host: legacyLan, hosts: [legacyLan], os: "macOS", token: "" }));
    }
    state.devices = list;
    const savedActive = prefGet("active_device_id", "");
    state.activeDeviceId = list.some((d) => d.id === savedActive)
      ? savedActive
      : (list[0] ? list[0].id : "");
    saveDevices();
  }

  function saveDevices() {
    prefSet("devices_v1", JSON.stringify(state.devices));
    prefSet("active_device_id", state.activeDeviceId);
  }

  function getVisibleDevices() {
    return state.usbLiveDevice ? [state.usbLiveDevice, ...state.devices] : state.devices;
  }

  function getActiveDevice() {
    const all = getVisibleDevices();
    return all.find((d) => d.id === state.activeDeviceId) || all[0] || null;
  }

  /* ==================== AGENT ROSTER STORAGE (PER-DEVICE) ==================== */
  function loadEnabledAgents() {
    state.enabledAgentsByDevice = {};
    state.selectedAgentByDevice = {};
    try {
      const rawMap = JSON.parse(prefGet("enabled_agents_by_dev_v1", "{}"));
      if (rawMap && typeof rawMap === "object" && !Array.isArray(rawMap)) {
        state.enabledAgentsByDevice = rawMap;
      }
    } catch (_) {}
    try {
      const rawSel = JSON.parse(prefGet("selected_agent_by_dev_v1", "{}"));
      if (rawSel && typeof rawSel === "object" && !Array.isArray(rawSel)) {
        state.selectedAgentByDevice = rawSel;
      }
    } catch (_) {}
    const devId = state.activeDeviceId;
    if (devId && Array.isArray(state.enabledAgentsByDevice[devId]) && state.enabledAgentsByDevice[devId].length > 0) {
      state.enabledAgents = state.enabledAgentsByDevice[devId].slice();
      return;
    }
    state.enabledAgents = ["codex", "antigravity"];
  }

  function saveEnabledAgents() {
    const devId = state.activeDeviceId;
    if (devId) {
      state.enabledAgentsByDevice[devId] = state.enabledAgents.slice();
      prefSet("enabled_agents_by_dev_v1", JSON.stringify(state.enabledAgentsByDevice));
    }
  }

  function saveSelectedAgent(agentId) {
    const changed = state.agent !== agentId;
    state.agent = agentId;
    prefSet("selected_agent", agentId);
    const devId = state.activeDeviceId;
    if (devId) {
      state.selectedAgentByDevice[devId] = agentId;
      prefSet("selected_agent_by_dev_v1", JSON.stringify(state.selectedAgentByDevice));
    }
    if (changed) {
      saveActiveSessionDraft();
      // Never carry over or auto-reopen a previously locked session when switching Agents;
      // always land on the clean session list so the user explicitly picks the target session.
      state.selectedSessionByAgent = {};
      state.newSessionDraftByAgent = {};
      if ($("manualText")) $("manualText").value = "";
      if ($("immersiveDraftInput")) $("immersiveDraftInput").value = "";
      state.selectedSkills = [];
      state.selectedModes = [];
      state.selectedMcps = [];
      state.selectedAttachments = [];
      state.activePrompt = null;
      state.composerState = null;
      state.promptSelectedIndices.clear();
      state.promptAnswers = {};
      updateComposeMeta();
      renderSelectedSkillsBar();
      renderInteractivePromptCard();
      renderComposerState();
      fetchSkillsForActiveAgent(false);
      if (state.tab === "voice") { fetchInteractivePrompt(); fetchComposerState(true); }
    }
  }

  function applyDeviceAgentRoster(devId, catalog) {
    const list = Array.isArray(catalog) && catalog.length > 0 ? catalog : FALLBACK_AGENTS.slice();
    state.agentsCatalog = list;
    const validIds = new Set(list.map((a) => a.id));
    const installedIds = list.filter((a) => !!a.installed).map((a) => a.id);

    const saved = devId && Array.isArray(state.enabledAgentsByDevice[devId])
      ? state.enabledAgentsByDevice[devId].filter((id) => validIds.has(id))
      : null;

    if (saved && saved.length > 0) {
      state.enabledAgents = saved.slice();
    } else if (installedIds.length > 0) {
      state.enabledAgents = installedIds.slice();
    } else {
      state.enabledAgents = ["codex", "antigravity"].filter((id) => validIds.has(id));
      if (!state.enabledAgents.length && list.length) state.enabledAgents = [list[0].id];
    }

    const prevSelected = (devId && state.selectedAgentByDevice[devId]) || state.agent;
    if (state.enabledAgents.includes(prevSelected)) {
      state.agent = prevSelected;
    } else {
      state.agent = state.enabledAgents[0] || "codex";
    }
    prefSet("selected_agent", state.agent);
    if (devId) {
      state.selectedAgentByDevice[devId] = state.agent;
      prefSet("selected_agent_by_dev_v1", JSON.stringify(state.selectedAgentByDevice));
    }
  }

  function resetActiveDeviceRuntime(devId) {
    state.deviceSwitchSeq += 1;
    state.sessionsEtag = "";
    state.activeMissCount = 0;
    state.sessionsData = (devId && state.sessionsByDevice.get(devId)) || null;
    if (devId) {
      if (!state.selectedSessionByDevice[devId]) state.selectedSessionByDevice[devId] = {};
      state.selectedSessionByAgent = state.selectedSessionByDevice[devId];
    } else {
      state.selectedSessionByAgent = {};
    }
    state.expandedSessionIds.clear();
    state.activityFilter = "all";
    state.soundTrackerInit = false;
    state.prevLifecycles = {};
    state.selectedSkills = [];
    state.selectedModes = [];
    state.selectedMcps = [];
    state.selectedAttachments = [];
    state.activePrompt = null;
    state.promptSelectedIndices.clear();
    state.promptAnswers = {};
    state.drafts = {};
    state.history = {};
  }

  function getAgentMeta(id) {
    return state.agentsCatalog.find((a) => a.id === id) || FALLBACK_AGENTS.find((a) => a.id === id) || { id, name: id, icon: "terminal", vendor: "" };
  }

  function getEnabledAgentObjects() {
    const out = state.enabledAgents.map(getAgentMeta);
    return out.length ? out : [getAgentMeta("codex"), getAgentMeta("antigravity")];
  }

  /* ==================== THEME, SKIN & INSETS ==================== */
  function resolveDarkMode() {
    if (state.themeChoice === "dark") return true;
    if (state.themeChoice === "light") return false;
    if (native && typeof native.isSystemDark === "function") {
      try { return !!native.isSystemDark(); } catch (_) {}
    }
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  }

  function applyTheme() {
    return preserveMainScroll(() => {
      const isDark = state.skinChoice === "agentpager"
        ? state.themeChoice !== "light"
        : resolveDarkMode();
      document.documentElement.setAttribute("data-theme", isDark ? "dark" : "light");
      document.documentElement.setAttribute("data-skin", state.skinChoice);
      if (native && typeof native.setSystemBars === "function") {
        try {
          const bgHex = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim() || (isDark ? "#0C1014" : "#F3F4F0");
          if (typeof native.setSystemBarsWithBg === "function") native.setSystemBarsWithBg(isDark, bgHex);
          else native.setSystemBars(isDark);
        } catch (_) {}
      }
      document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.themeChoice === state.themeChoice);
      });
      document.querySelectorAll("[data-skin-choice]").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.skinChoice === state.skinChoice);
      });
      if (state.quotas) renderQuotas(state.quotas);
      renderAgentSwitcher();
      renderAgentToggleList();
      updateComposeMeta();
      if (state.deskMode) renderDeskMode();
      syncPixelCoreCanvases();
    });
  }

  window.onSystemThemeChanged = () => applyTheme();
  window.onNativeOrientationChanged = () => {
    if (state.deskMode) setTimeout(() => renderDeskMode(), 60);
  };
  window.addEventListener("resize", () => {
    if (state.deskMode) renderDeskMode();
  });
  window.onNativeInsets = (topPx, navBottomPx, imeBottomPx) => {
    const top = Math.max(0, Math.round(Number(topPx || 0)));
    const navB = Math.max(0, Math.round(Number(navBottomPx || 0)));
    const imeB = Math.max(0, Math.round(Number(imeBottomPx || 0)));
    document.documentElement.style.setProperty("--inset-top", top + "px");
    document.documentElement.style.setProperty("--inset-bottom", navB + "px");
    document.documentElement.style.setProperty("--ime-bottom", imeB + "px");
    const wasOpen = document.documentElement.getAttribute("data-ime") === "open";
    const isOpen = imeB > 60;
    document.documentElement.setAttribute("data-ime", isOpen ? "open" : "closed");
    if (isOpen && !wasOpen) scrollFocusedInputIntoView();
    if (typeof syncImmersiveViewport === "function") syncImmersiveViewport();
  };

  function scrollSelectedSessionToTop(smooth) {
    const listEl = $("agentSessionList");
    if (!listEl) return;
    const selCard = listEl.querySelector(".mini-sess-row.is-selected");
    if (!selCard) return;
    const listRect = listEl.getBoundingClientRect();
    const cardRect = selCard.getBoundingClientRect();
    const targetTop = Math.max(0, listEl.scrollTop + (cardRect.top - listRect.top) - 4);
    try {
      listEl.scrollTo({ top: targetTop, behavior: smooth ? "smooth" : "auto" });
    } catch (_) {
      listEl.scrollTop = targetTop;
    }
  }

  function scrollFocusedInputIntoView() {
    const active = document.activeElement;
    if (!active || (active.tagName !== "TEXTAREA" && active.tagName !== "INPUT")) return;
    const inCompose = !!active.closest(".compose-box");
    const target = active.closest(".compose-box") || active.closest(".add-device-form") || active;
    setTimeout(() => {
      try { target.scrollIntoView({ behavior: "smooth", block: "end" }); } catch (_) {}
      if (inCompose) scrollSelectedSessionToTop(true);
    }, 80);
    if (inCompose) {
      setTimeout(() => scrollSelectedSessionToTop(true), 260);
    }
  }

  function resizeComposeTextarea() {
    const el = $("manualText");
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.max(68, Math.min(180, el.scrollHeight)) + "px";
    updateComposeMeta();
  }

  function getSelectedSession(agentId) {
    const aid = agentId || state.agent;
    return (state.selectedSessionByAgent && state.selectedSessionByAgent[aid]) || null;
  }

  function getNewSessionDraft(agentId) {
    return state.newSessionDraftByAgent[agentId || state.agent] || null;
  }

  function setNewSessionDraft(agentId, draftOrNull) {
    const aid = agentId || state.agent;
    if (!draftOrNull) {
      delete state.newSessionDraftByAgent[aid];
    } else {
      delete state.selectedSessionByAgent[aid];
      state.newSessionDraftByAgent[aid] = {
        project: String(draftOrNull.project || "").trim(),
        cwd: String(draftOrNull.cwd || "").trim(),
      };
    }
    state.directSendMode = false;
    updateComposeMeta();
    renderAgentSessionsPanel();
    renderComposerState();
  }

  function openNewSessionProjectPicker() {
    const drawer = $("newSessProjectDrawer");
    const listEl = $("newSessProjectList");
    const subEl = $("newSessProjectSub");
    if (!drawer || !listEl) return;
    const ag = getAgentMeta(state.agent);
    if ($("newSessProjectHeading")) $("newSessProjectHeading").textContent = t("new_sess.heading", { agent: ag.name });
    if (subEl) subEl.textContent = t("new_sess.sub");

    const all = (state.sessionsData && Array.isArray(state.sessionsData.sessions))
      ? state.sessionsData.sessions
      : [];
    const projMap = new Map();
    all.filter((s) => s.agent === state.agent).forEach((s) => {
      const proj = String(s.project || "").trim();
      if (!proj || proj === "未归类对话") return;
      const prev = projMap.get(proj);
      const ep = Number(s.updated_at_epoch || 0);
      if (!prev) {
        projMap.set(proj, { proj, cwd: String(s.cwd || "").trim(), count: 1, latest: ep });
      } else {
        prev.count += 1;
        if (!prev.cwd && s.cwd) prev.cwd = String(s.cwd || "").trim();
        if (ep > prev.latest) prev.latest = ep;
      }
    });
    const extraProjs = (state.sessionsData && state.sessionsData.agent_projects && Array.isArray(state.sessionsData.agent_projects[state.agent]))
      ? state.sessionsData.agent_projects[state.agent]
      : [];
    extraProjs.forEach((p) => {
      const proj = String((p && p.name) || "").trim();
      if (!proj || proj === "未归类对话" || projMap.has(proj)) return;
      projMap.set(proj, {
        proj,
        cwd: String((p && p.cwd) || "").trim(),
        count: 0,
        latest: Number((p && p.updated_at_epoch) || 0),
      });
    });
    const projects = Array.from(projMap.values()).sort((a, b) => (b.latest - a.latest) || a.proj.localeCompare(b.proj));

    const rows = [
      `<button type="button" class="model-option-btn" data-pick-new-proj="未归类对话" data-pick-new-cwd="">
        <span class="new-proj-opt-main">
          <span>${escapeHtml(t("new_sess.general_title"))}</span>
          <span class="new-proj-opt-sub">${escapeHtml(t("new_sess.general_sub", { agent: ag.name }))}</span>
        </span>
        <span class="model-option-check" aria-hidden="true">＋</span>
      </button>`,
      ...projects.map((p) => `
        <button type="button" class="model-option-btn" data-pick-new-proj="${escapeHtml(p.proj)}" data-pick-new-cwd="${escapeHtml(p.cwd)}">
          <span class="new-proj-opt-main">
            <span>${escapeHtml(p.proj)}</span>
            <span class="new-proj-opt-sub mono">${escapeHtml(p.cwd || t("new_sess.history_count", { n: p.count }))}</span>
          </span>
          <span class="model-option-check" aria-hidden="true">＋</span>
        </button>
      `),
    ];
    listEl.innerHTML = rows.join("");
    drawer.hidden = false;
  }

  function closeNewSessionProjectPicker() {
    const drawer = $("newSessProjectDrawer");
    if (drawer) drawer.hidden = true;
  }

  function getSessionDraftKey(devId, agentId, sessId) {
    return `${devId || state.activeDeviceId || "local"}::${agentId || state.agent}::${sessId || "__new__"}`;
  }

  function hasSessionDraft(sessId, agentId, devId) {
    if (!sessId) return false;
    const key = getSessionDraftKey(devId, agentId, sessId);
    const d = state.sessionDrafts && state.sessionDrafts[key];
    if (!d) return false;
    return Boolean(
      (d.text && String(d.text).trim())
      || (Array.isArray(d.attachments) && d.attachments.length > 0)
      || (Array.isArray(d.skills) && d.skills.length > 0)
      || (Array.isArray(d.modes) && d.modes.length > 0)
    );
  }

  function persistSessionDrafts() {
    try {
      const entries = Object.entries(state.sessionDrafts || {});
      if (entries.length > 60) {
        entries.sort((a, b) => Number((b[1] && b[1].updatedAt) || 0) - Number((a[1] && a[1].updatedAt) || 0));
        state.sessionDrafts = Object.fromEntries(entries.slice(0, 60));
      }
      prefSet("session_drafts_v1", JSON.stringify(state.sessionDrafts));
    } catch (_) {}
  }

  function saveActiveSessionDraft() {
    const sel = getSelectedSession(state.agent);
    const key = getSessionDraftKey(state.activeDeviceId, state.agent, sel ? sel.id : "__new__");
    const txt = ($("manualText") ? $("manualText").value : "") || "";
    const readyAtts = (state.selectedAttachments || [])
      .filter((a) => a && a.path && !a.uploading)
      .map((a) => ({
        id: a.id,
        name: a.name,
        path: a.path,
        thumb: (a.thumb && !String(a.thumb).startsWith("blob:")) ? a.thumb : "",
      }));
    const hasAny = Boolean(
      txt.trim()
      || readyAtts.length
      || state.selectedSkills.length
      || state.selectedModes.length
      || state.selectedMcps.length
    );
    if (!hasAny) {
      if (state.sessionDrafts && state.sessionDrafts[key]) {
        delete state.sessionDrafts[key];
        persistSessionDrafts();
      }
      return;
    }
    state.sessionDrafts[key] = {
      text: txt,
      attachments: readyAtts,
      skills: state.selectedSkills.slice(),
      modes: state.selectedModes.slice(),
      mcps: state.selectedMcps.slice(),
      updatedAt: Date.now(),
    };
    persistSessionDrafts();
  }

  function restoreActiveSessionDraft() {
    const sel = getSelectedSession(state.agent);
    const key = getSessionDraftKey(state.activeDeviceId, state.agent, sel ? sel.id : "__new__");
    const d = (state.sessionDrafts && state.sessionDrafts[key]) || null;
    const txt = (d && typeof d.text === "string") ? d.text : "";
    if ($("manualText")) $("manualText").value = txt;
    if ($("immersiveDraftInput")) $("immersiveDraftInput").value = txt;
    state.selectedAttachments = (d && Array.isArray(d.attachments)) ? d.attachments.map((a) => ({ ...a })) : [];
    state.selectedSkills = (d && Array.isArray(d.skills)) ? d.skills.slice() : [];
    state.selectedModes = (d && Array.isArray(d.modes)) ? d.modes.slice() : [];
    state.selectedMcps = (d && Array.isArray(d.mcps)) ? d.mcps.slice() : [];
    renderSelectedSkillsBar();
    resizeComposeTextarea();
    if (typeof syncImmersiveComposerUi === "function") syncImmersiveComposerUi();
  }

  function clearActiveSessionDraft() {
    const sel = getSelectedSession(state.agent);
    const key = getSessionDraftKey(state.activeDeviceId, state.agent, sel ? sel.id : "__new__");
    if (state.sessionDrafts && state.sessionDrafts[key]) {
      delete state.sessionDrafts[key];
      persistSessionDrafts();
    }
  }

  function setSelectedSession(agentId, sessOrNull) {
    const aid = agentId || state.agent;
    const prevSel = getSelectedSession(aid);
    const prevId = prevSel ? prevSel.id : "";
    const nextId = sessOrNull ? sessOrNull.id : "";
    if (prevId !== nextId) {
      saveActiveSessionDraft();
    }
    if (!sessOrNull) {
      delete state.selectedSessionByAgent[aid];
    } else {
      delete state.newSessionDraftByAgent[aid];
      state.selectedSessionByAgent[aid] = {
        id: sessOrNull.id,
        title: sessOrNull.title || sessOrNull.project || "已选会话",
      };
      markSessionRead(sessOrNull.id);
    }
    state.directSendMode = false;
    if (prevId !== nextId) {
      restoreActiveSessionDraft();
    }
    updateComposeMeta();
    renderAgentSessionsPanel();
    renderComposerState();
    fetchComposerState(true);
    if (sessOrNull) {
      setTimeout(() => scrollSelectedSessionToTop(true), 70);
    }
  }

  function updateDesktopFilterUi() {
    const btn = $("desktopOnlyBtn");
    if (!btn) return;
    const on = !!state.desktopSessionsOnly;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.textContent = on ? t("common.desktop_only") : t("common.all");
  }

  function resolveActiveGhostPrompt() {
    if (!state.ghostPromptEnabled) return "";
    const all = (state.sessionsData && Array.isArray(state.sessionsData.sessions))
      ? state.sessionsData.sessions
      : [];
    const byAgent = all.filter((s) => s.agent === state.agent);
    if (!byAgent.length) return "";
    const sel = getSelectedSession(state.agent);
    // 1. Prioritize live desktop composer ghost prompt when it matches the active agent/session
    const cs = state.composerState;
    if (cs && cs.agent === state.agent && cs.ghost_prompt && String(cs.ghost_prompt).trim()) {
      if (!sel || !cs.session_id || cs.session_id === sel.id) {
        return String(cs.ghost_prompt).trim();
      }
    }
    let target = sel ? byAgent.find((s) => s.id === sel.id) : null;
    if (!target) {
      const pool = state.desktopSessionsOnly ? byAgent.filter((s) => s.is_desktop !== false) : byAgent;
      target = pool[0] || byAgent[0];
    }
    if (!target) return "";
    if (typeof target.ghost_prompt === "string") {
      return target.ghost_prompt.trim();
    }
    // Lightweight client fallback only if an older host bridge did not provide ghost_prompt
    const lc = target.lifecycle || "idle";
    if (lc === "waiting_approval") return t("compose.ghost_approve");
    if (lc === "waiting_answer") return t("compose.ghost_answer");
    if (lc === "interrupted" || lc === "failed") return t("compose.ghost_resume");
    return "";
  }

  function acceptGhostPrompt() {
    const ghost = (state.currentGhostPrompt || "").trim();
    const ta = $("manualText");
    if (!ghost || !ta) return false;
    ta.value = ghost;
    resizeComposeTextarea();
    ta.focus();
    try {
      const end = ta.value.length;
      ta.setSelectionRange(end, end);
    } catch (_) {}
    haptic("click");
    return true;
  }

  function updateComposeMeta() {
    const el = $("manualText");
    const ag = getAgentMeta(state.agent);
    const len = el ? el.value.length : 0;
    const hostName = state.activeHostLabel || getDeviceDisplayName(getActiveDevice());
    const sel = getSelectedSession(state.agent);
    const newDraft = getNewSessionDraft(state.agent);
    const shouldShowCompose = state.inputMode === "immersive"
      ? !!(newDraft || state.recording)
      : !!(sel || newDraft || state.recording);
    const box = $("composeBox");
    if (box) {
      box.dataset.agent = state.agent;
      box.hidden = !shouldShowCompose;
    }
    if (!shouldShowCompose && !state.readerImmersive && state.composeTrayOpen) {
      closeSkillPicker();
    }

    const ghost = newDraft ? "" : resolveActiveGhostPrompt();
    state.currentGhostPrompt = ghost;
    const showGhost = !newDraft && !!ghost && len === 0 && !state.recording;

    const ghostLayer = $("composeGhostLayer");
    const ghostTextEl = $("composeGhostText");
    if (ghostTextEl) ghostTextEl.textContent = showGhost ? ghost : "";
    if (ghostLayer) ghostLayer.hidden = !showGhost;

    if (el) {
      el.placeholder = showGhost
        ? ""
        : (newDraft
          ? (newDraft.project && newDraft.project !== "未归类对话"
            ? t("compose.placeholder_new_proj", { proj: newDraft.project })
            : t("compose.placeholder_new_agent", { agent: ag.name }))
          : (sel
            ? t("compose.placeholder_selected", { title: sel.title })
            : t("compose.placeholder_default", { agent: ag.name, host: hostName })));
    }
    const clearBtn = $("clearInputBtn");
    if (clearBtn) {
      clearBtn.hidden = (!showGhost && len === 0);
      clearBtn.dataset.hasText = len > 0 ? "true" : "false";
      clearBtn.dataset.mode = showGhost ? "ghost" : "clear";
      clearBtn.setAttribute("aria-label", showGhost ? "一键填入幽灵提示词" : "清空输入");
      clearBtn.title = showGhost ? "填入幽灵提示词" : "清空输入";
    }
    const histBtn = $("historyBtn");
    if (histBtn) {
      histBtn.hidden = !!newDraft;
    }
    const newProjBadge = $("composeNewProjBadge");
    if (newProjBadge) {
      if (newDraft) {
        const projTxt = (newDraft.project && newDraft.project !== "未归类对话")
          ? t("compose.new_badge_proj", { proj: newDraft.project })
          : t("compose.new_badge_default");
        newProjBadge.textContent = projTxt;
        newProjBadge.title = projTxt;
        newProjBadge.hidden = false;
      } else {
        newProjBadge.hidden = true;
      }
    }
    renderSelectedSkillsBar();
  }

  /* ==================== LOCAL SKILL QUICK-PICKER & CHIPS ==================== */
  function skillCacheKey(devId, agentId) {
    return `${devId || "none"}:${agentId || "codex"}`;
  }

  function defaultSkillTriggerForAgent(agentId) {
    return agentId === "codex" ? "$" : "/";
  }

  const AGENT_MODES_CATALOG = [
    { id: "goal", icon: "🎯", nameKey: "mode.goal.name", cmd: "/goal", descKey: "mode.goal.desc", agents: ["antigravity", "codex", "claude-desktop", "claude", "opencode"] },
    { id: "plan", icon: "📋", nameKey: "mode.plan.name", cmd: "/plan", descKey: "mode.plan.desc", agents: ["antigravity", "codex", "opencode"] },
    { id: "boost", icon: "🚀", nameKey: "mode.boost.name", cmd: "/boost", descKey: "mode.boost.desc", agents: ["antigravity"] },
    { id: "grill-me", icon: "🔥", nameKey: "mode.grill.name", cmd: "/grill-me", descKey: "mode.grill.desc", agents: ["antigravity"] },
    { id: "teamwork", icon: "🤝", nameKey: "mode.teamwork.name", cmd: "/teamwork", descKey: "mode.teamwork.desc", agents: ["antigravity"] },
    { id: "browser", icon: "🌐", nameKey: "mode.browser.name", cmd: "/browser", descKey: "mode.browser.desc", agents: ["antigravity"] },
    { id: "schedule", icon: "⏰", nameKey: "mode.schedule.name", cmd: "/schedule", descKey: "mode.schedule.desc", agents: ["antigravity"] },
    { id: "compact", icon: "🗜️", nameKey: "mode.compact.name", cmd: "/compact", descKey: "mode.compact.desc", agents: ["antigravity", "codex", "workbuddy", "workbuddy-ai", "claude-desktop", "claude", "opencode"] },
    { id: "learn", icon: "🧠", nameKey: "mode.learn.name", cmd: "/learn", descKey: "mode.learn.desc", agents: ["antigravity"] },
  ];

  function localizeMode(m) {
    return m ? { ...m, name: t(m.nameKey), desc: t(m.descKey) } : null;
  }

  function getModesForAgent(agentId) {
    const aid = String(agentId || state.agent || "codex").toLowerCase();
    const meta = getAgentMeta(aid);
    const serverModes = meta && meta.capabilities && Array.isArray(meta.capabilities.native_modes)
      ? meta.capabilities.native_modes
      : null;
    if (serverModes) {
      return AGENT_MODES_CATALOG.filter((m) => serverModes.includes(m.id)).map(localizeMode);
    }
    return AGENT_MODES_CATALOG.filter((m) => !m.agents || m.agents.includes(aid)).map(localizeMode);
  }

  function getModeById(id) {
    return localizeMode(AGENT_MODES_CATALOG.find((m) => m.id === id) || null);
  }

  function renderSelectedSkillsBar() {
    const btn = $("skillPickerBtn");
    const badge = $("composePlusBadge");
    const bar = $("selectedSkillsBar");
    const totalCount = state.selectedModes.length + state.selectedSkills.length + state.selectedMcps.length + state.selectedAttachments.length;
    if (btn) {
      btn.dataset.active = totalCount > 0 ? "true" : "false";
    }
    if (badge) {
      badge.hidden = totalCount <= 0;
      badge.textContent = String(totalCount);
    }
    if (!bar) return;
    if (!totalCount) {
      bar.hidden = true;
      bar.innerHTML = "";
      const immBar0 = $("immersiveSelectedBar");
      if (immBar0) {
        immBar0.hidden = true;
        immBar0.innerHTML = "";
      }
      if (typeof syncImmersiveComposerUi === "function") syncImmersiveComposerUi();
      return;
    }
    bar.hidden = false;
    const chips = [
      ...state.selectedModes.map((mid) => {
        const m = getModeById(mid);
        const label = m ? `${m.icon} ${m.name}` : mid;
        return `
          <button type="button" class="selected-skill-chip" data-chip-kind="mode" data-rm-mode="${escapeHtml(mid)}" aria-label="移除模式 ${escapeHtml(label)}">
            <span>${escapeHtml(label)}</span>
            <span class="chip-x" aria-hidden="true">×</span>
          </button>
        `;
      }),
      ...state.selectedSkills.map((tok) => `
        <button type="button" class="selected-skill-chip mono" data-chip-kind="skill" data-rm-skill="${escapeHtml(tok)}" aria-label="移除 ${escapeHtml(tok)}">
          <span>${escapeHtml(tok)}</span>
          <span class="chip-x" aria-hidden="true">×</span>
        </button>
      `),
      ...state.selectedMcps.map((name) => `
        <button type="button" class="selected-skill-chip mono" data-chip-kind="mcp" data-rm-mcp="${escapeHtml(name)}" aria-label="移除 MCP ${escapeHtml(name)}">
          <span>MCP:${escapeHtml(name)}</span>
          <span class="chip-x" aria-hidden="true">×</span>
        </button>
      `),
      ...state.selectedAttachments.map((att, idx) => {
        const pct = Math.max(0, Math.min(100, Math.round(Number(att.progress || 0))));
        const statusOverlay = att.uploading
          ? `<span class="att-progress-overlay" data-att-prog="${escapeHtml(att.id || String(idx))}"><span class="att-progress-pct">${pct}%</span><span class="att-progress-bar"><span class="att-progress-fill" style="width:${pct}%"></span></span></span>`
          : (att.error
            ? `<span class="att-err-badge" title="${escapeHtml(att.error)}">!</span>`
            : `<span class="att-done-badge" title="${att.dedup ? "已秒传复用" : "已上传"}">✓</span>`);
        return att.thumb ? `
        <div class="att-thumb-chip" data-preview-att="${idx}" role="button" tabindex="0" aria-label="预览图片 ${escapeHtml(att.name)}" title="${escapeHtml(att.name)}">
          <img src="${att.thumb}" alt="${escapeHtml(att.name)}">
          ${statusOverlay}
          <button type="button" class="att-thumb-x" data-rm-att="${idx}" aria-label="移除图片 ${escapeHtml(att.name)}">×</button>
        </div>
      ` : `
        <button type="button" class="selected-skill-chip" data-chip-kind="att" data-rm-att="${idx}" aria-label="移除附件 ${escapeHtml(att.name)}">
          <span>${att.uploading ? `⏳ ${pct}%` : (att.error ? "⚠️" : "📎")} ${escapeHtml(att.name)}</span>
          <span class="chip-x" aria-hidden="true">×</span>
        </button>
      `;
      }),
    ];
    bar.innerHTML = chips.join("");
    const immBar = $("immersiveSelectedBar");
    if (immBar) {
      immBar.hidden = !chips.length;
      immBar.innerHTML = chips.join("");
    }
    if (typeof syncImmersiveComposerUi === "function") syncImmersiveComposerUi();
  }

  function previewSelectedAttachment(idx) {
    const imgAtts = [];
    let startIdx = 0;
    state.selectedAttachments.forEach((a, i) => {
      if (a && a.thumb) {
        if (i === idx) startIdx = imgAtts.length;
        imgAtts.push({ src: a.previewUrl || a.thumb, alt: a.name || "" });
      }
    });
    if (!imgAtts.length) return;
    const cur = imgAtts[startIdx] || imgAtts[0];
    openImageLightbox(cur.src, cur.alt, imgAtts, startIdx);
  }

  function sha256FallbackHex(bytes) {
    const K = [
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];
    let H0 = 0x6a09e667, H1 = 0xbb67ae85, H2 = 0x3c6ef372, H3 = 0xa54ff53a;
    let H4 = 0x510e527f, H5 = 0x9b05688c, H6 = 0x1f83d9ab, H7 = 0x5be0cd19;
    const len = bytes.length;
    const bitLenHi = Math.floor((len * 8) / 0x100000000);
    const bitLenLo = (len * 8) >>> 0;
    const totalLen = ((len + 9 + 63) & ~63);
    const msg = new Uint8Array(totalLen);
    msg.set(bytes);
    msg[len] = 0x80;
    const dv = new DataView(msg.buffer);
    dv.setUint32(totalLen - 8, bitLenHi, false);
    dv.setUint32(totalLen - 4, bitLenLo, false);
    const W = new Uint32Array(64);
    const rotr = (x, n) => (x >>> n) | (x << (32 - n));
    for (let off = 0; off < totalLen; off += 64) {
      for (let i = 0; i < 16; i++) W[i] = dv.getUint32(off + i * 4, false);
      for (let i = 16; i < 64; i++) {
        const s0 = rotr(W[i - 15], 7) ^ rotr(W[i - 15], 18) ^ (W[i - 15] >>> 3);
        const s1 = rotr(W[i - 2], 17) ^ rotr(W[i - 2], 19) ^ (W[i - 2] >>> 10);
        W[i] = (W[i - 16] + s0 + W[i - 7] + s1) >>> 0;
      }
      let a = H0, b = H1, c = H2, d = H3, e = H4, f = H5, g = H6, h = H7;
      for (let i = 0; i < 64; i++) {
        const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
        const ch = (e & f) ^ (~e & g);
        const t1 = (h + S1 + ch + K[i] + W[i]) >>> 0;
        const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
        const maj = (a & b) ^ (a & c) ^ (b & c);
        const t2 = (S0 + maj) >>> 0;
        h = g; g = f; f = e; e = (d + t1) >>> 0;
        d = c; c = b; b = a; a = (t1 + t2) >>> 0;
      }
      H0 = (H0 + a) >>> 0; H1 = (H1 + b) >>> 0; H2 = (H2 + c) >>> 0; H3 = (H3 + d) >>> 0;
      H4 = (H4 + e) >>> 0; H5 = (H5 + f) >>> 0; H6 = (H6 + g) >>> 0; H7 = (H7 + h) >>> 0;
    }
    return [H0, H1, H2, H3, H4, H5, H6, H7].map((x) => x.toString(16).padStart(8, "0")).join("");
  }

  async function computeFileSha256Hex(file) {
    try {
      const buf = typeof file.arrayBuffer === "function"
        ? await file.arrayBuffer()
        : await new Promise((resolve, reject) => {
            const fr = new FileReader();
            fr.onload = () => resolve(fr.result);
            fr.onerror = () => reject(fr.error);
            fr.readAsArrayBuffer(file);
          });
      if (typeof crypto !== "undefined" && crypto.subtle && typeof crypto.subtle.digest === "function") {
        const hashBuf = await crypto.subtle.digest("SHA-256", buf);
        return Array.from(new Uint8Array(hashBuf)).map((b) => b.toString(16).padStart(2, "0")).join("");
      }
      return sha256FallbackHex(new Uint8Array(buf));
    } catch (_) {
      return "";
    }
  }

  function updateAttachmentProgressDom(attId, pct) {
    document.querySelectorAll(`[data-att-prog="${attId}"]`).forEach((ov) => {
      const pEl = ov.querySelector(".att-progress-pct");
      const fEl = ov.querySelector(".att-progress-fill");
      if (pEl) pEl.textContent = `${pct}%`;
      if (fEl) fEl.style.width = `${pct}%`;
    });
  }

  async function uploadSingleAttachmentItem(file, att) {
    const fname = att.name;
    try {
      const sha256 = await computeFileSha256Hex(file);
      if (sha256) {
        att.progress = 12;
        updateAttachmentProgressDom(att.id, 12);
        try {
          const chk = await apiJson(`/api/attachments/check?sha256=${encodeURIComponent(sha256)}`);
          if (chk && chk.ok && chk.exists && chk.path) {
            att.path = chk.path;
            att.name = chk.filename || fname;
            att.uploading = false;
            att.progress = 100;
            att.dedup = true;
            renderSelectedSkillsBar();
            saveActiveSessionDraft();
            haptic("success");
            showSnack(`已秒传复用本机原图：${att.name}`);
            return;
          }
        } catch (_) {}
      }

      const res = await new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", `${state.activeBaseUrl}/api/attachments/upload-raw?filename=${encodeURIComponent(fname)}`, true);
        xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
        xhr.setRequestHeader("X-VoPort-Client-Id", getWebClientId());
        xhr.setRequestHeader("X-VoPort-Client-Name", encodeURIComponent(getWebClientName()));
        xhr.setRequestHeader("X-VoPort-Client-Version", encodeURIComponent(getWebClientVersion()));
        if (state.activeToken) xhr.setRequestHeader("X-VoPort-Token", state.activeToken);
        xhr.upload.onprogress = (ev) => {
          if (ev.lengthComputable && ev.total > 0) {
            const p = Math.max(12, Math.min(99, Math.round((ev.loaded / ev.total) * 100)));
            att.progress = p;
            updateAttachmentProgressDom(att.id, p);
          }
        };
        xhr.onload = () => {
          let parsed = {};
          try { parsed = JSON.parse(xhr.responseText || "{}"); } catch (_) {}
          if (xhr.status >= 200 && xhr.status < 300 && parsed && parsed.ok && parsed.path) {
            resolve(parsed);
          } else {
            reject(new Error((parsed && parsed.error) || `HTTP ${xhr.status}`));
          }
        };
        xhr.onerror = () => reject(new Error("网络中断"));
        xhr.ontimeout = () => reject(new Error("上传超时"));
        xhr.timeout = 60000;
        xhr.send(file);
      });

      att.path = res.path;
      att.name = res.filename || fname;
      att.uploading = false;
      att.progress = 100;
      att.dedup = !!res.deduplicated;
      renderSelectedSkillsBar();
      if (state.composeTrayOpen) renderComposeTray();
      saveActiveSessionDraft();
      haptic("success");
      showSnack(att.dedup ? `已复用本机原图：${att.name}` : `上传完成：${att.name}`);
    } catch (err) {
      att.uploading = false;
      att.error = (err && err.message) ? err.message : String(err);
      renderSelectedSkillsBar();
      showSnack(`上传失败：${att.error}`);
    }
  }

  async function uploadFilesWithProgressAndDedup(files) {
    const queue = [];
    for (const file of files) {
      const fname = (file && file.name) ? file.name : `photo_${Date.now()}.jpg`;
      const isImg = /^image\//i.test(file.type || "") || /\.(png|jpe?g|webp|gif|heic|bmp)$/i.test(fname);
      const thumb = isImg && typeof URL !== "undefined" && URL.createObjectURL ? URL.createObjectURL(file) : "";
      const att = {
        id: "web_att_" + Date.now() + "_" + Math.random().toString(16).slice(2, 8),
        name: fname,
        path: "",
        thumb,
        uploading: true,
        progress: 0,
        error: "",
        dedup: false,
      };
      state.selectedAttachments.push(att);
      queue.push({ file, att });
    }
    // Show ALL selected thumbnails immediately before uploading one by one
    renderSelectedSkillsBar();
    for (const item of queue) {
      await uploadSingleAttachmentItem(item.file, item.att);
    }
  }

  async function uploadFileWithProgressAndDedup(file) {
    return uploadFilesWithProgressAndDedup([file]);
  }

  async function fetchSkillsForActiveAgent(force) {
    if (!state.activeBaseUrl) return;
    const key = skillCacheKey(state.activeDeviceId, state.agent);
    if (!force && state.skillsByDeviceAgent.has(key)) {
      renderSelectedSkillsBar();
      return;
    }
    const reqSeq = state.deviceSwitchSeq;
    const reqDevId = state.activeDeviceId;
    const reqAgent = state.agent;
    try {
      const res = await apiJson("/api/skills?agent=" + encodeURIComponent(reqAgent), { timeoutMs: 8000 });
      if (reqSeq !== state.deviceSwitchSeq || reqDevId !== state.activeDeviceId || reqAgent !== state.agent) return;
      if (res && res.ok) {
        state.skillsByDeviceAgent.set(key, {
          trigger: res.trigger || defaultSkillTriggerForAgent(reqAgent),
          skills: Array.isArray(res.skills) ? res.skills : [],
          mcps: Array.isArray(res.mcps) ? res.mcps : [],
        });
        renderSelectedSkillsBar();
        if (state.composeTrayOpen) renderComposeTray();
      }
    } catch (_) {}
  }

  function loadRecentPhotosNative() {
    if (!native || typeof native.listRecentPhotos !== "function") {
      state.recentPhotosLoaded = true;
      state.mediaPermGranted = false;
      renderComposeTray();
      return;
    }
    try {
      state.mediaPermGranted = typeof native.hasMediaPermission === "function" ? !!native.hasMediaPermission() : true;
      if (state.mediaPermGranted) {
        native.listRecentPhotos(24);
      } else {
        state.recentPhotosLoaded = true;
        renderComposeTray();
      }
    } catch (_) {
      state.recentPhotosLoaded = true;
      renderComposeTray();
    }
  }

  window.onMediaPermissionResult = (granted) => {
    state.mediaPermGranted = !!granted;
    if (granted) {
      state.recentPhotosLoaded = false;
      renderComposeTray();
      if (native && typeof native.listRecentPhotos === "function") {
        try { native.listRecentPhotos(24); } catch (_) {}
      }
    } else {
      showSnack("未授予相册权限，仍可点「系统文件」选取图片");
      renderComposeTray();
    }
  };

  window.onNativeRecentPhotos = (jsonStr, granted) => {
    state.mediaPermGranted = !!granted;
    state.recentPhotosLoaded = true;
    try {
      const arr = JSON.parse(jsonStr || "[]");
      state.recentPhotos = Array.isArray(arr) ? arr : [];
    } catch (_) {
      state.recentPhotos = [];
    }
    if (state.composeTrayOpen) renderComposeTray();
  };

  window.onNativeFilePicked = (reqId, fname, thumb) => {
    state.pendingUploadMap.set(reqId, { name: fname || "attachment", thumb: thumb || "" });
    showSnack(`正在上传「${fname || "文件"}」到电脑…`);
  };

  window.onNativeAttachmentUploaded = (reqId, ok, status, body, error, thumb) => {
    const meta = state.pendingUploadMap.get(reqId) || {};
    state.pendingUploadMap.delete(reqId);
    if (meta.photoId) state.uploadingPhotoIds.delete(meta.photoId);
    if (!ok) {
      showSnack("附件上传失败：" + (error || ("HTTP " + status)));
      if (state.composeTrayOpen) renderComposeTray();
      return;
    }
    try {
      const res = JSON.parse(body || "{}");
      if (res && res.ok && res.path) {
        state.selectedAttachments.push({
          id: meta.photoId || reqId,
          name: res.filename || meta.name || "attachment",
          path: res.path,
          thumb: thumb || meta.thumb || "",
        });
        renderSelectedSkillsBar();
        if (state.composeTrayOpen) renderComposeTray();
        haptic("success");
        showSnack(`已添加附件：${res.filename || meta.name || "图片"}`);
      } else {
        showSnack((res && res.error) || "附件上传失败");
      }
    } catch (_) {
      showSnack("解析上传结果失败");
    }
  };

  function uploadNativePhotoTile(photo) {
    if (!photo) return;
    const existingIdx = state.selectedAttachments.findIndex((a) => a.id === photo.id);
    if (existingIdx >= 0) {
      state.selectedAttachments.splice(existingIdx, 1);
      renderSelectedSkillsBar();
      renderComposeTray();
      haptic("click");
      return;
    }
    if (!state.activeBaseUrl) {
      showSnack("当前电脑未连接，无法上传图片");
      return;
    }
    if (state.uploadingPhotoIds.has(photo.id)) return;
    if (!native || typeof native.uploadContentUri !== "function") {
      showSnack("请在 Android 客户端中使用相册直传");
      return;
    }
    const reqId = "photo_" + photo.id + "_" + Date.now();
    state.uploadingPhotoIds.add(photo.id);
    state.pendingUploadMap.set(reqId, { photoId: photo.id, name: photo.name, thumb: photo.thumb });
    renderComposeTray();
    try {
      native.uploadContentUri(reqId, state.activeBaseUrl, state.activeToken || "", photo.uri, photo.name || "photo.jpg", photo.thumb || "");
    } catch (err) {
      state.uploadingPhotoIds.delete(photo.id);
      state.pendingUploadMap.delete(reqId);
      showSnack("上传图片失败：" + err);
      renderComposeTray();
    }
  }

  function renderComposeTray() {
    const bodyEl = $("composeTrayBody");
    const searchWrap = $("composeTraySearchWrap");
    const cached = state.skillsByDeviceAgent.get(skillCacheKey(state.activeDeviceId, state.agent));
    const skillsArr = (cached && cached.skills) || [];
    const mcpsArr = (cached && cached.mcps) || [];

    if ($("traySkillsLabel")) $("traySkillsLabel").textContent = skillsArr.length ? `Skill (${skillsArr.length})` : "Skill";
    if ($("trayMcpsLabel")) $("trayMcpsLabel").textContent = mcpsArr.length ? `MCP (${mcpsArr.length})` : "MCP";

    document.querySelectorAll("[data-tray-tab]").forEach((btn) => {
      const active = btn.dataset.trayTab === state.toolboxTab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    if (searchWrap) {
      searchWrap.hidden = state.toolboxTab === "media" || state.toolboxTab === "modes";
    }
    if (!bodyEl) return;

    if (state.toolboxTab === "modes") {
      const availModes = getModesForAgent(state.agent);
      if (!availModes.length) {
        bodyEl.innerHTML = `<div class="tray-empty-hint">${escapeHtml(t("tray.no_modes"))}</div>`;
        return;
      }
      bodyEl.innerHTML = `<div class="tray-mode-grid">${availModes.map((m) => {
        const selected = state.selectedModes.includes(m.id);
        return `
          <button type="button" class="tray-mode-card ${selected ? "selected" : ""}" data-pick-mode="${escapeHtml(m.id)}">
            <span class="tray-mode-top">
              <span class="tray-mode-name">${m.icon} ${escapeHtml(m.name)}</span>
              <span class="tray-mode-cmd mono">${selected ? "✓" : escapeHtml(m.cmd)}</span>
            </span>
            <span class="tray-mode-desc">${escapeHtml(m.desc)}</span>
          </button>
        `;
      }).join("")}</div>`;
      return;
    }

    if (state.toolboxTab === "media") {
      if (!state.mediaPermGranted && state.recentPhotosLoaded) {
        const isWebOnly = !native || typeof native.requestMediaPermission !== "function";
        bodyEl.innerHTML = `
          <div class="tray-perm-box">
            <div class="tray-perm-desc">${escapeHtml(isWebOnly ? "点击下方按钮从手机相册或文件选取图片上传" : t("tray.album_perm_desc"))}</div>
            <div class="tray-perm-actions">
              ${isWebOnly ? "" : `<button type="button" class="btn-mini" data-tray-act="req_media_perm">${escapeHtml(t("tray.grant_photos"))}</button>`}
              <button type="button" class="btn-mini ${isWebOnly ? "" : "btn-mini-tonal"}" data-tray-act="pick_sys_file">${escapeHtml(t("tray.pick_file"))}</button>
            </div>
          </div>
        `;
        return;
      }
      if (!state.recentPhotosLoaded) {
        bodyEl.innerHTML = `<div class="vp-loading-block is-compact"><voport-loader size="40"></voport-loader><span>${escapeHtml(t("tray.loading_photos"))}</span></div>`;
        return;
      }
      const fileTile = `
        <button type="button" class="tray-photo-tile tray-file-tile" data-tray-act="pick_sys_file">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"></path>
          </svg>
          <span>${escapeHtml(t("tray.more_files"))}</span>
        </button>
      `;
      const photoTiles = state.recentPhotos.map((p) => {
        const picked = state.selectedAttachments.some((a) => a.id === p.id);
        const busy = state.uploadingPhotoIds.has(p.id);
        return `
          <button type="button" class="tray-photo-tile ${picked ? "is-picked" : ""}" data-tray-photo="${escapeHtml(p.id)}">
            <img src="${p.thumb}" alt="${escapeHtml(p.name)}" loading="lazy">
            ${picked ? `<span class="tray-photo-check" aria-hidden="true">✓</span>` : ""}
            ${busy ? `<span class="tray-photo-busy">${escapeHtml(t("tray.uploading"))}</span>` : ""}
          </button>
        `;
      }).join("");
      bodyEl.innerHTML = `<div class="tray-photo-grid">${fileTile}${photoTiles}</div>`;
      return;
    }

    const ag = getAgentMeta(state.agent);
    const hostLabel = state.activeHostLabel || getDeviceDisplayName(getActiveDevice());
    if (!cached) {
      bodyEl.innerHTML = `<div class="vp-loading-block is-compact"><voport-loader size="44"></voport-loader><span>正在读取 ${escapeHtml(hostLabel)} 的本机 Skill 与 MCP…</span></div>`;
      return;
    }
    const query = ($("skillSearchInput") ? $("skillSearchInput").value : "").trim().toLowerCase();

    if (state.toolboxTab === "mcps") {
      const items = mcpsArr.filter((m) => {
        if (!query) return true;
        return (m.name || "").toLowerCase().includes(query) || (m.description || "").toLowerCase().includes(query);
      });
      if (!items.length) {
        bodyEl.innerHTML = `<p class="draft-empty">${escapeHtml(query ? t("tray.no_mcp_match") : t("tray.no_mcp", { host: hostLabel, agent: ag.name }))}</p>`;
        return;
      }
      bodyEl.innerHTML = `<div class="skill-picker-list">${items.map((m) => {
        const selected = state.selectedMcps.includes(m.name);
        return `
          <button type="button" class="skill-picker-item ${selected ? "selected" : ""}" data-pick-mcp="${escapeHtml(m.name)}">
            <span class="skill-picker-main">
              <span class="skill-picker-token mono">${escapeHtml(m.name)}</span>
              <span class="skill-picker-desc">${escapeHtml(m.description || t("tray.mcp_configured"))}</span>
            </span>
            <span class="skill-picker-check" aria-hidden="true">${selected ? "✓" : "+"}</span>
          </button>
        `;
      }).join("")}</div>`;
      return;
    }

    const items = skillsArr.filter((s) => {
      if (!query) return true;
      return (s.token || "").toLowerCase().includes(query)
        || (s.name || "").toLowerCase().includes(query)
        || (s.description || "").toLowerCase().includes(query);
    });
    if (!items.length) {
      bodyEl.innerHTML = `<p class="draft-empty">${escapeHtml(query ? t("tray.no_skill_match") : t("tray.no_skill", { host: hostLabel, agent: ag.name }))}</p>`;
      return;
    }
    bodyEl.innerHTML = `<div class="skill-picker-list">${items.map((s) => {
      const tok = s.token || ((s.trigger || "$") + s.name);
      const selected = state.selectedSkills.includes(tok);
      return `
        <button type="button" class="skill-picker-item ${selected ? "selected" : ""}" data-pick-skill="${escapeHtml(tok)}">
          <span class="skill-picker-main">
            <span class="skill-picker-token mono">${escapeHtml(tok)}</span>
            <span class="skill-picker-desc">${escapeHtml(s.description || "")}</span>
          </span>
          <span class="skill-picker-check" aria-hidden="true">${selected ? "✓" : "+"}</span>
        </button>
      `;
    }).join("")}</div>`;
  }

  function openSkillPicker() {
    state.composeTrayOpen = true;
    document.documentElement.setAttribute("data-tray", "open");
    if ($("composeTray")) $("composeTray").hidden = false;
    if ($("skillPickerBtn")) $("skillPickerBtn").dataset.open = "true";
    if ($("manualText")) $("manualText").blur();
    renderComposeTray();
    fetchSkillsForActiveAgent(false);
    if (state.toolboxTab === "media") loadRecentPhotosNative();
  }

  function closeSkillPicker() {
    state.composeTrayOpen = false;
    document.documentElement.setAttribute("data-tray", "closed");
    if ($("composeTray")) $("composeTray").hidden = true;
    if ($("skillPickerBtn")) $("skillPickerBtn").dataset.open = "false";
  }

  function toggleComposeTray() {
    if (state.composeTrayOpen) closeSkillPicker();
    else openSkillPicker();
  }

  /* ==================== ON-DEMAND FULL REPLY MARKDOWN READER ==================== */
  let _activeDocPath = "";

  function isPreviewableDocPath(rawPath) {
    const clean = String(rawPath || "").split("#")[0].trim();
    return /\.(md|markdown|txt|log|json|csv|ya?ml|toml)$/i.test(clean);
  }

  function closeReplyDocPreview() {
    const drawer = $("replyDocDrawer");
    if (drawer) drawer.hidden = true;
    _activeDocPath = "";
  }

  function copyPathWithSnack(p) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(p);
      }
    } catch (_) {}
    showSnack(t("doc.copied_path", { name: p.split(/[\\/]/).pop() || p }));
  }

  async function openReplyDocPreview(rawPath) {
    const cleanPath = String(rawPath || "").trim();
    const drawer = $("replyDocDrawer");
    const heading = $("replyDocHeading");
    const sub = $("replyDocSub");
    const notice = $("replyDocNotice");
    const body = $("replyDocBody");
    const baseUrl = state.readerTargetBaseUrl || state.activeBaseUrl || "";
    const tok = state.readerTargetToken || state.activeToken || "";
    if (!drawer || !body || !baseUrl || !isPreviewableDocPath(cleanPath)) {
      copyPathWithSnack(cleanPath);
      return;
    }
    _activeDocPath = cleanPath;
    if (heading) heading.textContent = cleanPath.split("#")[0].split(/[\\/]/).pop() || t("doc.preview_title");
    if (sub) sub.textContent = cleanPath;
    if (notice) { notice.hidden = true; notice.textContent = ""; }
    body.innerHTML = `<div class="reply-loading-state"><voport-loader size="36"></voport-loader><span>${escapeHtml(t("doc.loading"))}</span></div>`;
    drawer.hidden = false;
    try {
      const reqUrl = `${baseUrl}/api/reply-doc?path=${encodeURIComponent(cleanPath)}`;
      const res = await nativeRequest("GET", reqUrl, "", 12000, tok);
      if (_activeDocPath !== cleanPath) return;
      let data = null;
      try { data = res && res.body ? JSON.parse(res.body) : null; } catch (_) {}
      if (!res || !res.ok || !data || !data.ok) {
        const code = data && data.error_code;
        if (code === "doc_forbidden") {
          copyPathWithSnack(cleanPath);
          body.innerHTML = `<div class="draft-empty">${escapeHtml(t("doc.forbidden"))}</div>`;
        } else if (code === "doc_not_found") {
          body.innerHTML = `<div class="draft-empty">${escapeHtml(t("doc.not_found"))}</div>`;
        } else {
          body.innerHTML = `<div class="draft-empty">${escapeHtml((data && data.error) || t("doc.error"))}</div>`;
        }
        return;
      }
      if (heading) heading.textContent = data.name || t("doc.preview_title");
      if (sub) sub.textContent = data.path || cleanPath;
      if (notice) {
        if (data.truncated) {
          notice.textContent = t("doc.truncated");
          notice.hidden = false;
        } else {
          notice.hidden = true;
        }
      }
      const ext = String(data.ext || "").toLowerCase();
      if (ext === ".md" || ext === ".markdown") {
        body.innerHTML = renderSimpleMarkdown(String(data.content || ""));
        if (typeof renderMermaidInContainer === "function") renderMermaidInContainer(body);
        hydrateAuthReplyImages(body);
      } else {
        body.innerHTML = `<pre class="reply-doc-pre">${escapeHtml(String(data.content || ""))}</pre>`;
      }
    } catch (_) {
      if (_activeDocPath === cleanPath) {
        body.innerHTML = `<div class="draft-empty">${escapeHtml(t("doc.error"))}</div>`;
      }
    }
  }

  function bindReplyDocControls() {
    if ($("closeReplyDocBtn")) $("closeReplyDocBtn").addEventListener("click", () => { haptic("click"); closeReplyDocPreview(); });
    if ($("replyDocBackdrop")) $("replyDocBackdrop").addEventListener("click", closeReplyDocPreview);
    if ($("replyDocCopyBtn")) $("replyDocCopyBtn").addEventListener("click", () => {
      haptic("click");
      if (_activeDocPath) copyPathWithSnack(_activeDocPath);
    });
  }

  function formatCompactModelLabel(rawModel, agentId) {
    const s = String(rawModel || "").trim();
    if (!s) return "";
    const aid = String(agentId || state.agent || "").trim().toLowerCase();
    if (aid && s.toLowerCase().startsWith(aid + "/")) {
      return s.slice(aid.length + 1);
    }
    return s;
  }

  function resolveReplyMediaSrc(rawSrc, opts = {}) {
    let s = String(rawSrc || "").trim().replace(/^['"]|['"]$/g, "");
    if (!s) return "";
    // Unescape &amp; from HTML-escaped markdown/img src
    s = s.replace(/&amp;/g, "&");
    const low = s.toLowerCase();
    if (low.startsWith("https://") || low.startsWith("http://") || low.startsWith("data:image/")) {
      return s;
    }
    if (opts && opts.allowLocalPreview && (low.startsWith("blob:") || low.startsWith("content://"))) {
      return s;
    }
    if (low.startsWith("file://")) {
      let p = s.slice(7);
      if (/^\/[A-Za-z]:\//.test(p)) p = p.slice(1);
      s = p;
    }
    const isLocalPath = s.startsWith("/") || /^[A-Za-z]:[\\/]/.test(s) || s.startsWith("~/");
    if (isLocalPath && state.readerTargetBaseUrl) {
      return `${state.readerTargetBaseUrl}/api/reply-media?path=${encodeURIComponent(s)}`;
    }
    return "";
  }

  const _authMediaBlobCache = new Map();
  let _mermaidLoadPromise = null;
  let _mermaidInitTheme = "";
  let _mermaidSeq = 0;
  const _mermaidSvgCache = new Map();

  function isAppDarkThemeActive() {
    const mode = document.documentElement.getAttribute("data-theme") || state.theme || "auto";
    if (mode === "dark") return true;
    if (mode === "light") return false;
    return !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
  }

  function ensureMermaidLoaded() {
    if (window.mermaid && typeof window.mermaid.render === "function") {
      return Promise.resolve(window.mermaid);
    }
    if (_mermaidLoadPromise) return _mermaidLoadPromise;
    _mermaidLoadPromise = new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = "vendor/mermaid.min.js";
      s.async = true;
      s.onload = () => {
        if (window.mermaid && typeof window.mermaid.render === "function") resolve(window.mermaid);
        else reject(new Error("mermaid unavailable"));
      };
      s.onerror = () => {
        _mermaidLoadPromise = null;
        reject(new Error("failed to load mermaid.min.js"));
      };
      document.head.appendChild(s);
    });
    return _mermaidLoadPromise;
  }

  function openMermaidLightbox(svgHtml) {
    if (!svgHtml) return;
    let overlay = $("mermaidZoomOverlay");
    if (!overlay) {
      overlay = document.createElement("div");
      overlay.id = "mermaidZoomOverlay";
      overlay.className = "mermaid-zoom-overlay";
      overlay.innerHTML = `
        <div class="mermaid-zoom-bar">
          <div class="mermaid-zoom-controls">
            <button type="button" class="mermaid-zoom-btn" data-mz="out" aria-label="Zoom Out">−</button>
            <span class="mermaid-zoom-pct mono" id="mermaidZoomPct">100%</span>
            <button type="button" class="mermaid-zoom-btn" data-mz="in" aria-label="Zoom In">+</button>
            <button type="button" class="mermaid-zoom-btn mermaid-zoom-reset" data-mz="reset"></button>
          </div>
          <button type="button" class="mermaid-zoom-close" data-mz="close" aria-label="Close">✕</button>
        </div>
        <div class="mermaid-zoom-viewport" id="mermaidZoomViewport">
          <div class="mermaid-zoom-canvas" id="mermaidZoomCanvas"></div>
        </div>
        <div class="mermaid-zoom-hint" id="mermaidZoomHint"></div>
      `;
      document.body.appendChild(overlay);

      const vp = $("mermaidZoomViewport");
      const canvas = $("mermaidZoomCanvas");
      const st = { scale: 1, fitScale: 1, baseW: 800, baseH: 600, tx: 0, ty: 0, dragging: false, sx: 0, sy: 0, stx: 0, sty: 0, pinching: false, pDist: 0, pScale: 1, lastTap: 0 };
      overlay._mzState = st;

      const applyTransform = () => {
        st.scale = Math.max(0.4, Math.min(6.0, st.scale));
        const svg = canvas ? canvas.querySelector("svg") : null;
        if (svg) {
          // Resize actual SVG width/height (not CSS scale()) so iOS Safari & Android
          // re-rasterize vectors and text at full Retina sharpness at every zoom level.
          const w = Math.max(120, Math.round(st.baseW * st.fitScale * st.scale));
          const h = Math.max(80, Math.round(st.baseH * st.fitScale * st.scale));
          svg.style.width = `${w}px`;
          svg.style.height = `${h}px`;
          svg.style.maxWidth = "none";
          svg.style.maxHeight = "none";
        }
        if (canvas) canvas.style.transform = `translate(${Math.round(st.tx)}px, ${Math.round(st.ty)}px)`;
        const pctEl = $("mermaidZoomPct");
        if (pctEl) pctEl.textContent = `${Math.round(st.scale * 100)}%`;
      };
      overlay._mzApply = applyTransform;

      const resetView = () => {
        const svg = canvas ? canvas.querySelector("svg") : null;
        let vbW = 800;
        let vbH = 600;
        if (svg) {
          const vb = (svg.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
          if (vb.length === 4 && vb[2] > 0 && vb[3] > 0) {
            vbW = vb[2];
            vbH = vb[3];
          } else {
            const r = svg.getBoundingClientRect();
            if (r.width > 0 && r.height > 0) { vbW = r.width; vbH = r.height; }
          }
        }
        const vpW = (vp && vp.clientWidth) ? Math.max(240, vp.clientWidth - 24) : 340;
        const vpH = (vp && vp.clientHeight) ? Math.max(240, vp.clientHeight - 24) : 520;
        st.baseW = vbW;
        st.baseH = vbH;
        st.fitScale = Math.min(vpW / vbW, vpH / vbH, 1.0);
        st.scale = 1;
        st.tx = 0;
        st.ty = 0;
        applyTransform();
      };
      overlay._mzReset = resetView;

      overlay.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-mz]");
        if (!btn) return;
        const act = btn.getAttribute("data-mz");
        if (act === "close") { overlay.hidden = true; return; }
        if (act === "in") { st.scale *= 1.3; applyTransform(); }
        else if (act === "out") { st.scale /= 1.3; applyTransform(); }
        else if (act === "reset") { resetView(); }
      });

      if (vp) {
        const touchDist = (t1, t2) => Math.hypot(t2.clientX - t1.clientX, t2.clientY - t1.clientY);
        vp.addEventListener("touchstart", (e) => {
          if (e.touches.length === 2) {
            st.pinching = true;
            st.dragging = false;
            st.pDist = touchDist(e.touches[0], e.touches[1]) || 1;
            st.pScale = st.scale;
          } else if (e.touches.length === 1) {
            const now = Date.now();
            if (now - st.lastTap < 280) {
              st.scale = st.scale > 1.35 ? 1 : 2.2;
              if (st.scale === 1) { st.tx = 0; st.ty = 0; }
              applyTransform();
              st.lastTap = 0;
              return;
            }
            st.lastTap = now;
            st.dragging = true;
            st.pinching = false;
            st.sx = e.touches[0].clientX;
            st.sy = e.touches[0].clientY;
            st.stx = st.tx;
            st.sty = st.ty;
          }
        }, { passive: true });
        vp.addEventListener("touchmove", (e) => {
          if (st.pinching && e.touches.length === 2) {
            e.preventDefault();
            const d = touchDist(e.touches[0], e.touches[1]);
            if (d > 0) {
              st.scale = st.pScale * (d / st.pDist);
              applyTransform();
            }
          } else if (st.dragging && e.touches.length === 1) {
            e.preventDefault();
            st.tx = st.stx + (e.touches[0].clientX - st.sx);
            st.ty = st.sty + (e.touches[0].clientY - st.sy);
            applyTransform();
          }
        }, { passive: false });
        vp.addEventListener("touchend", () => { st.dragging = false; st.pinching = false; });

        // Mouse drag & wheel zoom support for Web / desktop
        vp.addEventListener("mousedown", (e) => {
          st.dragging = true;
          st.sx = e.clientX;
          st.sy = e.clientY;
          st.stx = st.tx;
          st.sty = st.ty;
        });
        window.addEventListener("mousemove", (e) => {
          if (!st.dragging || overlay.hidden) return;
          st.tx = st.stx + (e.clientX - st.sx);
          st.ty = st.sty + (e.clientY - st.sy);
          applyTransform();
        });
        window.addEventListener("mouseup", () => { st.dragging = false; });
        vp.addEventListener("wheel", (e) => {
          e.preventDefault();
          st.scale *= e.deltaY < 0 ? 1.15 : 0.87;
          applyTransform();
        }, { passive: false });
      }
    }
    const resetBtn = overlay.querySelector('[data-mz="reset"]');
    if (resetBtn) resetBtn.textContent = t("mermaid.reset");
    const hintEl = $("mermaidZoomHint");
    if (hintEl) hintEl.textContent = t("mermaid.hint");
    const canvas = $("mermaidZoomCanvas");
    if (canvas) canvas.innerHTML = svgHtml;
    overlay.hidden = false;
    if (typeof overlay._mzReset === "function") overlay._mzReset();
  }

  function hydrateMermaidBlocks(container) {
    if (!container) return;
    const cards = Array.from(container.querySelectorAll("[data-mermaid-card]"));
    if (!cards.length) return;
    const theme = isAppDarkThemeActive() ? "dark" : "default";

    cards.forEach((card) => {
      if (card.dataset.mermaidBound === "1") return;
      card.dataset.mermaidBound = "1";
      const stage = card.querySelector("[data-mermaid-stage]");
      const pre = card.querySelector("pre.md-pre");
      const toggleBtn = card.querySelector("[data-mermaid-toggle]");
      const zoomBtn = card.querySelector("[data-mermaid-zoom]");

      if (toggleBtn && stage && pre) {
        toggleBtn.addEventListener("click", () => {
          const showingSource = !pre.hidden;
          pre.hidden = showingSource;
          stage.hidden = !showingSource;
          toggleBtn.textContent = showingSource ? t("mermaid.source") : t("mermaid.diagram");
        });
      }
      const openZoom = () => {
        if (!stage) return;
        const svg = stage.querySelector("svg");
        if (svg) openMermaidLightbox(svg.outerHTML);
      };
      if (zoomBtn) zoomBtn.addEventListener("click", openZoom);
      if (stage) stage.addEventListener("click", openZoom);
    });

    ensureMermaidLoaded().then(async (m) => {
      if (_mermaidInitTheme !== theme) {
        m.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          theme,
          flowchart: { useMaxWidth: false, htmlLabels: true },
        });
        _mermaidInitTheme = theme;
      }
      for (const card of cards) {
        const stage = card.querySelector("[data-mermaid-stage]");
        const pre = card.querySelector("pre.md-pre");
        const codeEl = pre ? pre.querySelector("code") : null;
        if (!stage || !codeEl) continue;
        const src = (codeEl.textContent || "").trim();
        if (!src) continue;
        const cacheKey = `${theme}:${src}`;
        if (_mermaidSvgCache.has(cacheKey)) {
          stage.innerHTML = _mermaidSvgCache.get(cacheKey);
          continue;
        }
        try {
          const uid = "vp_mmd_" + (++_mermaidSeq);
          const rendered = await m.render(uid, src);
          const svg = (rendered && rendered.svg) ? rendered.svg : "";
          if (svg) {
            if (_mermaidSvgCache.size > 40) {
              const fk = _mermaidSvgCache.keys().next().value;
              _mermaidSvgCache.delete(fk);
            }
            _mermaidSvgCache.set(cacheKey, svg);
            stage.innerHTML = svg;
          }
        } catch (_) {
          // Fallback cleanly to source view if Mermaid syntax is incomplete/invalid
          if (pre) pre.hidden = false;
          stage.hidden = true;
          const tBtn = card.querySelector("[data-mermaid-toggle]");
          if (tBtn) tBtn.textContent = t("mermaid.diagram");
        }
      }
    }).catch(() => {
      cards.forEach((card) => {
        const stage = card.querySelector("[data-mermaid-stage]");
        const pre = card.querySelector("pre.md-pre");
        if (pre) pre.hidden = false;
        if (stage) stage.hidden = true;
      });
    });
  }

  function isTrustedReplyMediaUrl(rawUrl) {
    if (!rawUrl || typeof rawUrl !== "string" || rawUrl.startsWith("blob:")) return false;
    const expectedBase = state.readerTargetBaseUrl || state.activeBaseUrl || (window.location && window.location.origin) || "";
    if (!expectedBase) return false;
    try {
      const expectedOrigin = new URL(expectedBase).origin;
      const parsed = new URL(rawUrl, expectedOrigin);
      return parsed.origin === expectedOrigin && parsed.pathname === "/api/reply-media";
    } catch (_) {
      return false;
    }
  }

  function hydrateAuthReplyImages(container) {
    if (!container) return;
    const tok = state.readerTargetToken || state.activeToken || "";
    container.querySelectorAll("img[data-preview-img]").forEach((img) => {
      const orig = img.getAttribute("data-preview-img") || img.getAttribute("src") || "";
      if (!isTrustedReplyMediaUrl(orig)) return;
      if (_authMediaBlobCache.has(orig)) {
        const cached = _authMediaBlobCache.get(orig);
        img.src = cached;
        img.setAttribute("data-preview-img", cached);
        return;
      }
      if (!tok || typeof fetch !== "function") return;
      fetch(orig, {
        headers: {
          "X-VoPort-Token": tok,
          "X-VoPort-Client-Id": getWebClientId(),
          "X-VoPort-Client-Name": encodeURIComponent(getWebClientName()),
          "X-VoPort-Client-Version": encodeURIComponent(getWebClientVersion()),
        },
      })
        .then((r) => (r.ok ? r.blob() : null))
        .then((blob) => {
          if (!blob) return;
          const bUrl = URL.createObjectURL(blob);
          if (_authMediaBlobCache.size > 60) {
            const firstKey = _authMediaBlobCache.keys().next().value;
            try { URL.revokeObjectURL(_authMediaBlobCache.get(firstKey)); } catch (_) {}
            _authMediaBlobCache.delete(firstKey);
          }
          _authMediaBlobCache.set(orig, bUrl);
          img.src = bUrl;
          img.setAttribute("data-preview-img", bUrl);
        })
        .catch(() => {});
    });
  }

  const lightboxState = { items: [], index: 0 };

  function ensureLightboxSlideLoaded(overlay, idx) {
    if (!overlay || idx < 0 || idx >= lightboxState.items.length) return;
    const item = lightboxState.items[idx];
    if (!item || !item.src) return;
    const track = overlay.querySelector(".img-lightbox-track");
    const slide = track && track.children[idx];
    const imgEl = slide && slide.querySelector(".img-lightbox-img");
    if (!imgEl) return;
    if (imgEl.getAttribute("src") !== item.src) {
      imgEl.src = item.src;
    }
    if (imgEl.alt !== (item.alt || "")) {
      imgEl.alt = item.alt || "";
    }
  }

  function rebuildLightboxTrack(overlay) {
    const track = overlay && overlay.querySelector(".img-lightbox-track");
    if (!track) return;
    track.innerHTML = "";
    lightboxState.items.forEach((item, idx) => {
      const slide = document.createElement("div");
      slide.className = "img-lightbox-slide";
      slide.dataset.slideIdx = String(idx);
      const img = document.createElement("img");
      img.className = "img-lightbox-img";
      img.alt = (item && item.alt) || "";
      img.draggable = false;
      img.decoding = "async";
      slide.appendChild(img);
      track.appendChild(slide);
    });
  }

  function getLightboxStageWidth(overlay) {
    const stageEl = overlay && overlay.querySelector(".img-lightbox-stage");
    const w = stageEl && stageEl.clientWidth;
    return w && w > 0 ? w : (window.innerWidth || 1);
  }

  function setLightboxTrackOffset(overlay, px, animate) {
    const track = overlay && overlay.querySelector(".img-lightbox-track");
    if (!track) return;
    track.style.transition = animate ? "transform 280ms cubic-bezier(0.22, 1, 0.36, 1)" : "none";
    track.style.transform = `translate3d(${px}px, 0, 0)`;
  }

  function renderLightboxSlide(overlay, opts) {
    if (!overlay || !lightboxState.items.length) return;
    const animate = !!(opts && opts.animate);
    const total = lightboxState.items.length;
    lightboxState.index = Math.max(0, Math.min(total - 1, lightboxState.index));
    const idx = lightboxState.index;
    const cur = lightboxState.items[idx];
    // Load active slide and immediate neighbors so swipes reveal already-rendered frames seamlessly
    ensureLightboxSlideLoaded(overlay, idx);
    ensureLightboxSlideLoaded(overlay, idx - 1);
    ensureLightboxSlideLoaded(overlay, idx + 1);
    const stageW = getLightboxStageWidth(overlay);
    setLightboxTrackOffset(overlay, -idx * stageW, animate);
    if (typeof overlay._lbResetZoom === "function") overlay._lbResetZoom(animate);
    const capEl = overlay.querySelector(".img-lightbox-cap");
    const counterEl = overlay.querySelector(".img-lightbox-counter");
    const prevBtn = overlay.querySelector(".img-lightbox-nav.is-prev");
    const nextBtn = overlay.querySelector(".img-lightbox-nav.is-next");
    if (capEl) {
      capEl.textContent = cur.alt || "";
      capEl.hidden = !cur.alt;
    }
    if (counterEl) {
      counterEl.textContent = `${idx + 1} / ${total}`;
      counterEl.hidden = total <= 1;
    }
    if (prevBtn) prevBtn.hidden = total <= 1 || idx <= 0;
    if (nextBtn) nextBtn.hidden = total <= 1 || idx >= total - 1;
  }

  function stepLightbox(overlay, delta, animate = true) {
    const next = lightboxState.index + delta;
    if (next < 0 || next >= lightboxState.items.length) return false;
    lightboxState.index = next;
    haptic("click");
    renderLightboxSlide(overlay, { animate });
    return true;
  }

  function openImageLightbox(src, alt, gallery, startIndex) {
    if (!src) return;
    const items = Array.isArray(gallery) && gallery.length
      ? gallery.filter((it) => it && it.src)
      : [{ src, alt: alt || "" }];
    lightboxState.items = items;
    lightboxState.index = (typeof startIndex === "number" && startIndex >= 0 && startIndex < items.length) ? startIndex : 0;

    let overlay = document.getElementById("replyImgLightbox");
    if (!overlay) {
      overlay = document.createElement("div");
      overlay.id = "replyImgLightbox";
      overlay.className = "img-lightbox";
      overlay.innerHTML = `
        <div class="img-lightbox-counter mono" hidden></div>
        <button type="button" class="img-lightbox-close" aria-label="Close">×</button>
        <button type="button" class="img-lightbox-nav is-prev" aria-label="Previous" hidden>‹</button>
        <div class="img-lightbox-stage">
          <div class="img-lightbox-track"></div>
        </div>
        <button type="button" class="img-lightbox-nav is-next" aria-label="Next" hidden>›</button>
        <div class="img-lightbox-cap"></div>
      `;

      const stageEl = overlay.querySelector(".img-lightbox-stage");
      const activeImg = () => {
        const track = overlay.querySelector(".img-lightbox-track");
        const slide = track && track.children[lightboxState.index];
        return slide ? slide.querySelector(".img-lightbox-img") : null;
      };
      const zs = overlay._lbZoom = {
        scale: 1,
        tx: 0,
        ty: 0,
        pinching: false,
        pDist: 1,
        pScale: 1,
        dragging: false,
        sx: 0,
        sy: 0,
        stx: 0,
        sty: 0,
        lastTapTs: 0,
        lastTapX: 0,
        lastTapY: 0,
        _lastTouchTs: 0,
        _closeTimer: null,
      };

      const closeLightbox = () => {
        clearTimeout(zs._closeTimer);
        overlay.classList.remove("is-open");
      };

      const clampPan = (el) => {
        if (!el || zs.scale <= 1.001) {
          zs.tx = 0;
          zs.ty = 0;
          return;
        }
        const sr = (stageEl && stageEl.getBoundingClientRect && stageEl.getBoundingClientRect()) || { width: window.innerWidth, height: window.innerHeight };
        const baseW = el.clientWidth || sr.width;
        const baseH = el.clientHeight || sr.height;
        const maxX = Math.max(0, (baseW * zs.scale - sr.width) / 2);
        const maxY = Math.max(0, (baseH * zs.scale - sr.height) / 2);
        zs.tx = Math.max(-maxX, Math.min(maxX, zs.tx));
        zs.ty = Math.max(-maxY, Math.min(maxY, zs.ty));
      };

      const applyZoom = (animate, targetEl) => {
        zs.scale = Math.max(1, Math.min(6, zs.scale));
        const el = targetEl || activeImg();
        if (zs.scale <= 1.001) {
          zs.scale = 1;
          zs.tx = 0;
          zs.ty = 0;
        } else {
          clampPan(el);
        }
        if (el) {
          el.style.transition = animate ? "transform 220ms cubic-bezier(0.22, 1, 0.36, 1)" : "none";
          el.style.transform = `translate3d(${Math.round(zs.tx)}px, ${Math.round(zs.ty)}px, 0) scale(${zs.scale})`;
        }
      };

      overlay._lbResetZoom = (animate = true) => {
        zs.scale = 1;
        zs.tx = 0;
        zs.ty = 0;
        zs.pinching = false;
        zs.dragging = false;
        const imgs = overlay.querySelectorAll(".img-lightbox-img");
        imgs.forEach((el) => {
          el.style.transition = animate ? "transform 200ms cubic-bezier(0.22, 1, 0.36, 1)" : "none";
          el.style.transform = "translate3d(0, 0, 0) scale(1)";
        });
      };

      const stageRect = () => (stageEl && stageEl.getBoundingClientRect && stageEl.getBoundingClientRect()) || { left: 0, top: 0, width: window.innerWidth, height: window.innerHeight };
      // Zoom while keeping the content point under (clientX, clientY) anchored.
      const zoomAtPoint = (clientX, clientY, nextScale, animate) => {
        const s1 = Math.max(1, Math.min(6, nextScale));
        const r = stageRect();
        const nx = clientX - (r.left + r.width / 2);
        const ny = clientY - (r.top + r.height / 2);
        const k = s1 / (zs.scale || 1);
        zs.tx = nx - (nx - zs.tx) * k;
        zs.ty = ny - (ny - zs.ty) * k;
        zs.scale = s1;
        applyZoom(animate);
      };

      overlay.addEventListener("click", (e) => {
        if (e.target.classList.contains("img-lightbox-close")) {
          closeLightbox();
          return;
        }
        if (zs.scale > 1.001) return;
        const isBackdrop = e.target === overlay
          || e.target.classList.contains("img-lightbox-stage")
          || e.target.classList.contains("img-lightbox-slide");
        if (isBackdrop) {
          // Delay backdrop close briefly so a double-tap landing slightly off the image zooms instead of closing.
          clearTimeout(zs._closeTimer);
          zs._closeTimer = setTimeout(() => {
            if (overlay.classList.contains("is-open") && zs.scale <= 1.001) {
              overlay.classList.remove("is-open");
            }
          }, 340);
        }
      });

      const prevBtn = overlay.querySelector(".img-lightbox-nav.is-prev");
      const nextBtn = overlay.querySelector(".img-lightbox-nav.is-next");
      if (prevBtn) prevBtn.addEventListener("click", (e) => { e.stopPropagation(); clearTimeout(zs._closeTimer); stepLightbox(overlay, -1, true); });
      if (nextBtn) nextBtn.addEventListener("click", (e) => { e.stopPropagation(); clearTimeout(zs._closeTimer); stepLightbox(overlay, 1, true); });

      // Unified touch gestures: silky continuous horizontal gallery swipe (at fit scale),
      // 2-finger pinch zoom (1-6x), double-tap zoom (1 -> 2.2 -> 3.96 -> 1), and pan while zoomed.
      let touchStartX = 0;
      let touchStartY = 0;
      let touchDx = 0;
      let touchDy = 0;
      let lastMoveX = 0;
      let lastMoveTs = 0;
      let swipeVx = 0;
      let swiping = false;
      let hadMultiTouch = false;
      let movedDuringTouch = false;
      const touchDist = (t1, t2) => Math.hypot(t2.clientX - t1.clientX, t2.clientY - t1.clientY);

      const finishSwipe = (cancelled) => {
        const stageW = getLightboxStageWidth(overlay);
        const curIdx = lightboxState.index;
        const total = lightboxState.items.length;
        const distThreshold = Math.max(56, stageW * 0.22);
        const fastFlick = !cancelled && Math.abs(swipeVx) >= 0.32 && Math.abs(touchDx) >= 24;
        let nextIdx = curIdx;
        if (!cancelled && total > 1 && (Math.abs(touchDx) >= distThreshold || fastFlick)) {
          const dir = (fastFlick ? swipeVx : touchDx) < 0 ? 1 : -1;
          const candidate = curIdx + dir;
          if (candidate >= 0 && candidate < total) nextIdx = candidate;
        }
        if (nextIdx !== curIdx) {
          stepLightbox(overlay, nextIdx - curIdx, true);
        } else {
          setLightboxTrackOffset(overlay, -curIdx * stageW, true);
        }
      };

      overlay.addEventListener("touchstart", (e) => {
        if (!e.touches) return;
        zs._lastTouchTs = Date.now();
        clearTimeout(zs._closeTimer);
        if (e.touches.length >= 2) {
          hadMultiTouch = true;
          zs.pinching = true;
          zs.dragging = false;
          if (swiping) {
            swiping = false;
            setLightboxTrackOffset(overlay, -lightboxState.index * getLightboxStageWidth(overlay), true);
          }
          zs.pDist = touchDist(e.touches[0], e.touches[1]) || 1;
          zs.pScale = zs.scale;
          return;
        }
        if (e.touches.length !== 1) return;
        const t = e.touches[0];
        hadMultiTouch = false;
        movedDuringTouch = false;
        touchStartX = t.clientX;
        touchStartY = t.clientY;
        touchDx = 0;
        touchDy = 0;
        lastMoveX = t.clientX;
        lastMoveTs = Date.now();
        swipeVx = 0;
        swiping = false;
        if (zs.scale > 1.001) {
          zs.dragging = true;
          zs.sx = t.clientX;
          zs.sy = t.clientY;
          zs.stx = zs.tx;
          zs.sty = zs.ty;
        }
      }, { passive: true });

      overlay.addEventListener("touchmove", (e) => {
        if (!e.touches) return;
        if (zs.pinching && e.touches.length >= 2) {
          e.preventDefault();
          const d = touchDist(e.touches[0], e.touches[1]);
          if (d > 0) {
            const cx = (e.touches[0].clientX + e.touches[1].clientX) / 2;
            const cy = (e.touches[0].clientY + e.touches[1].clientY) / 2;
            zoomAtPoint(cx, cy, zs.pScale * (d / zs.pDist), false);
          }
          return;
        }
        if (e.touches.length !== 1) return;
        const t = e.touches[0];
        const dx = t.clientX - touchStartX;
        const dy = t.clientY - touchStartY;
        if (Math.abs(dx) > 8 || Math.abs(dy) > 8) movedDuringTouch = true;
        if (zs.dragging && zs.scale > 1.001) {
          e.preventDefault();
          zs.tx = zs.stx + (t.clientX - zs.sx);
          zs.ty = zs.sty + (t.clientY - zs.sy);
          applyZoom(false);
          return;
        }
        if (zs.scale > 1.001 || lightboxState.items.length <= 1) return;
        if (!swiping && Math.abs(dx) > 6 && Math.abs(dx) > Math.abs(dy) * 1.1) {
          swiping = true;
        }
        if (swiping) {
          e.preventDefault();
          const now = Date.now();
          const dt = now - lastMoveTs;
          if (dt > 0) {
            const instVx = (t.clientX - lastMoveX) / dt;
            swipeVx = swipeVx * 0.35 + instVx * 0.65;
            lastMoveX = t.clientX;
            lastMoveTs = now;
          }
          touchDx = dx;
          touchDy = dy;
          const idx = lightboxState.index;
          const total = lightboxState.items.length;
          const atEdge = (dx > 0 && idx === 0) || (dx < 0 && idx === total - 1);
          const visualDx = atEdge ? dx * 0.28 : dx;
          const stageW = getLightboxStageWidth(overlay);
          setLightboxTrackOffset(overlay, -idx * stageW + visualDx, false);
        }
      }, { passive: false });

      overlay.addEventListener("touchend", (e) => {
        zs._lastTouchTs = Date.now();
        if (zs.pinching) {
          if (e.touches && e.touches.length === 1) {
            zs.pinching = false;
            const t = e.touches[0];
            zs.dragging = zs.scale > 1.001;
            zs.sx = t.clientX;
            zs.sy = t.clientY;
            zs.stx = zs.tx;
            zs.sty = zs.ty;
            return;
          }
          zs.pinching = false;
          zs.dragging = false;
          applyZoom(true);
          return;
        }
        if (swiping) {
          swiping = false;
          zs.dragging = false;
          finishSwipe(false);
          return;
        }
        zs.dragging = false;
        // Double-tap detection only on clean, non-dragged single taps (avoids accidental zoom during rapid swiping)
        if (!hadMultiTouch && !movedDuringTouch && e.changedTouches && e.changedTouches.length === 1) {
          const t = e.changedTouches[0];
          const target = e.target;
          if (target && (target.closest(".img-lightbox-close") || target.closest(".img-lightbox-nav"))) return;
          const now = Date.now();
          const dist = Math.hypot(t.clientX - zs.lastTapX, t.clientY - zs.lastTapY);
          if (zs.lastTapTs && (now - zs.lastTapTs) < 320 && dist < 36) {
            clearTimeout(zs._closeTimer);
            zs.lastTapTs = 0;
            if (zs.scale > 3.5) {
              overlay._lbResetZoom(true);
            } else if (zs.scale > 1.001) {
              zoomAtPoint(t.clientX, t.clientY, zs.scale * 1.8, true);
            } else {
              zoomAtPoint(t.clientX, t.clientY, 2.2, true);
            }
          } else {
            zs.lastTapTs = now;
            zs.lastTapX = t.clientX;
            zs.lastTapY = t.clientY;
          }
        }
      });

      overlay.addEventListener("touchcancel", () => {
        if (zs.pinching) {
          zs.pinching = false;
          applyZoom(true);
        }
        if (swiping) {
          swiping = false;
          finishSwipe(true);
        }
        zs.dragging = false;
      });

      if (stageEl) {
        stageEl.addEventListener("wheel", (e) => {
          e.preventDefault();
          zoomAtPoint(e.clientX, e.clientY, zs.scale * (e.deltaY < 0 ? 1.15 : 0.87), true);
        }, { passive: false });
        stageEl.addEventListener("dblclick", (e) => {
          e.preventDefault();
          // Touch double-tap is handled above in touchend; ignore browser-synthesized dblclick
          // right after touch so zooming in never instantly snaps back to fit scale.
          if (Date.now() - (zs._lastTouchTs || 0) < 600) return;
          clearTimeout(zs._closeTimer);
          if (zs.scale > 1.001) overlay._lbResetZoom(true);
          else zoomAtPoint(e.clientX, e.clientY, 2.2, true);
        });
      }

      window.addEventListener("resize", () => {
        if (!overlay.classList.contains("is-open")) return;
        setLightboxTrackOffset(overlay, -lightboxState.index * getLightboxStageWidth(overlay), false);
      });

      document.addEventListener("keydown", (e) => {
        if (!overlay.classList.contains("is-open")) return;
        if (e.key === "Escape") closeLightbox();
        else if (e.key === "ArrowLeft") stepLightbox(overlay, -1, true);
        else if (e.key === "ArrowRight") stepLightbox(overlay, 1, true);
      });
      document.body.appendChild(overlay);
    }
    rebuildLightboxTrack(overlay);
    overlay.classList.add("is-open");
    renderLightboxSlide(overlay, { animate: false });
  }

  function formatInlineMd(escaped) {
    const tokens = [];
    const stash = (html) => {
      const idx = tokens.length;
      tokens.push(html);
      return `\u0000MDTOK${idx}\u0000`;
    };

    let s = escaped;
    // 1. Protect inline code first using CommonMark exact-length backtick spans
    //    (handles `` ``` ``, ` ``` `, and single-backtick spans without backtracking)
    if (s.includes("`")) {
      let out = "";
      let pos = 0;
      while (pos < s.length) {
        const tickStart = s.indexOf("`", pos);
        if (tickStart < 0) {
          out += s.slice(pos);
          break;
        }
        out += s.slice(pos, tickStart);
        let tickEnd = tickStart;
        while (tickEnd < s.length && s.charAt(tickEnd) === "`") tickEnd++;
        const tickLen = tickEnd - tickStart;
        // Find matching closing run of exact length `tickLen` on the same line
        let search = tickEnd;
        let closeStart = -1;
        while (search < s.length) {
          const nl = s.indexOf("\n", search);
          const nextTick = s.indexOf("`", search);
          if (nextTick < 0 || (nl >= 0 && nl < nextTick)) break;
          let runEnd = nextTick;
          while (runEnd < s.length && s.charAt(runEnd) === "`") runEnd++;
          if (runEnd - nextTick === tickLen) {
            closeStart = nextTick;
            break;
          }
          search = runEnd;
        }
        if (closeStart > tickEnd) {
          let code = s.slice(tickEnd, closeStart);
          if (code.length >= 2 && code.startsWith(" ") && code.endsWith(" ") && code.trim().length > 0) {
            code = code.slice(1, -1);
          }
          out += stash(`<code class="md-code-inline">${code}</code>`);
          pos = closeStart + tickLen;
        } else {
          out += s.slice(tickStart, tickEnd);
          pos = tickEnd;
        }
      }
      s = out;
    }

    const applyMdEmphasis = (str) => String(str || "")
      .replace(/~~([^~\n]+)~~/g, '<del class="md-del">$1</del>')
      .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*([^*\s][^*\n]*?[^*\s]|[^*\s])\*(?!\*)/g, "$1<em>$2</em>");

    const renderMdLink = (label, rawUrl) => {
      const cleanUrl = String(rawUrl || "").replace(/&amp;/g, "&").trim();
      const labelHtml = applyMdEmphasis(label);
      if (/^https?:\/\//i.test(cleanUrl)) {
        const safeUrl = escapeHtml(cleanUrl);
        return stash(`<a class="md-link" href="${safeUrl}" data-ext-url="${safeUrl}">${labelHtml}</a>`);
      }
      const cleanPath = cleanUrl.replace(/^file:\/\//i, "");
      const safePath = escapeHtml(cleanPath);
      return stash(`<span class="md-file-link" role="button" tabindex="0" data-copy-path="${safePath}" title="${safePath}">${labelHtml}</span>`);
    };

    // 2. Markdown images: ![alt](src), ![alt](<src with spaces or &>), optional "title"
    s = s.replace(/!\[([^\]]*)\]\(\s*(?:&lt;(.+?)&gt;|([^)\s]+))(?:\s+(?:&quot;|&#39;).*?(?:&quot;|&#39;))?\s*\)/g, (full, alt, angleUrl, plainUrl) => {
      const rawUrl = (angleUrl || plainUrl || "").replace(/&amp;/g, "&").trim();
      const resolved = resolveReplyMediaSrc(rawUrl);
      if (!resolved) return full;
      const safeSrc = escapeHtml(resolved);
      return stash(
        `<span class="md-img-wrap"><img class="md-img" src="${safeSrc}" alt="${alt}" loading="lazy" data-preview-img="${safeSrc}" /></span>`
      );
    });

    // 3. HTML <img ... src="..."> (supports query strings containing &amp;)
    s = s.replace(/&lt;img\b(?:(?!&gt;).)*?\bsrc=(?:&quot;|&#39;)((?:(?!&quot;|&#39;|&gt;).)+)(?:&quot;|&#39;)(?:(?!&gt;).)*?\/?&gt;/gi, (full, rawUrl) => {
      const resolved = resolveReplyMediaSrc(rawUrl.replace(/&amp;/g, "&").trim());
      if (!resolved) return full;
      const safeSrc = escapeHtml(resolved);
      return stash(
        `<span class="md-img-wrap"><img class="md-img" src="${safeSrc}" alt="" loading="lazy" data-preview-img="${safeSrc}" /></span>`
      );
    });

    // 4. HTML <a href="...">label</a> (supports query strings containing &amp;)
    s = s.replace(
      /&lt;a\b(?:(?!&gt;).)*?\bhref=(?:&quot;|&#39;)(https?:\/\/(?:(?!&quot;|&#39;|&gt;|\s).)+)(?:&quot;|&#39;)(?:(?!&gt;).)*?&gt;([\s\S]*?)&lt;\/a&gt;/gi,
      (_m, url, label) => {
        const cleanUrl = url.replace(/&amp;/g, "&");
        const safeUrl = escapeHtml(cleanUrl);
        return stash(`<a class="md-link" href="${safeUrl}" data-ext-url="${safeUrl}">${label ? applyMdEmphasis(label) : safeUrl}</a>`);
      }
    );

    // 5a. Markdown angle-bracket links: [label](<https://... | file:///... | /abs/path>)
    s = s.replace(/\[([^\]]+)\]\(\s*&lt;(.+?)&gt;\s*\)/g, (_m, label, rawUrl) => renderMdLink(label, rawUrl));

    // 5b. Markdown links: [label](https://... | file:///... | /abs/path), optional "title"
    s = s.replace(/\[([^\]]+)\]\(\s*(https?:\/\/[^\s)]+|file:\/\/\/[^\s)]+|\/[^\s)]+)(?:\s+(?:&quot;|&#39;).*?(?:&quot;|&#39;))?\s*\)/g, (_m, label, url) => renderMdLink(label, url));

    // 6. Bare http(s):// URLs (stop before markdown delimiters & CJK punctuation so **https://host**，正文 never gets swallowed)
    s = s.replace(/(https?:\/\/[^\s<>"')\]\u0000*`。，；：！？、（）【】《》「」『』“”‘’]+)/g, (url) => {
      const trimmed = url.replace(/[.,;:!?。，；：！？、*~`]+$/, "");
      const trail = url.slice(trimmed.length);
      const cleanUrl = trimmed.replace(/&amp;/g, "&");
      const safeUrl = escapeHtml(cleanUrl);
      return stash(`<a class="md-link" href="${safeUrl}" data-ext-url="${safeUrl}">${trimmed}</a>`) + trail;
    });

    // 7. Strikethrough, Bold, Italic
    s = applyMdEmphasis(s);

    // 8. Restore protected tokens iteratively (handles nested tokens such as [`commit`](https://...))
    for (let pass = 0; pass < 8 && s.includes("\u0000MDTOK"); pass++) {
      const next = s.replace(/\u0000MDTOK(\d+)\u0000/g, (_m, i) => tokens[Number(i)] ?? "");
      if (next === s) break;
      s = next;
    }
    return s;
  }

  function splitMdTableRow(line) {
    let s = String(line || "").trim();
    if (s.charAt(0) === "|") s = s.slice(1);
    if (s.length && s.charAt(s.length - 1) === "|" && s.charAt(s.length - 2) !== "\\") {
      s = s.slice(0, -1);
    }
    const cells = [];
    let cur = "";
    let inCode = false;
    for (let i = 0; i < s.length; i++) {
      const ch = s.charAt(i);
      if (ch === "\\" && i + 1 < s.length && s.charAt(i + 1) === "|") {
        cur += "|";
        i++;
        continue;
      }
      if (ch === "`") {
        inCode = !inCode;
        cur += ch;
        continue;
      }
      if (ch === "|" && !inCode) {
        cells.push(cur.trim());
        cur = "";
        continue;
      }
      cur += ch;
    }
    cells.push(cur.trim());
    return cells;
  }

  function parseMdTableAligns(sepLine) {
    const trimmed = String(sepLine || "").trim();
    if (!trimmed.includes("|") || !/^\|?[\s:\-|]+\|?$/.test(trimmed)) return null;
    const rawCells = splitMdTableRow(trimmed);
    if (!rawCells.length) return null;
    const aligns = [];
    for (let i = 0; i < rawCells.length; i++) {
      const c = rawCells[i].trim();
      if (!/^:?-{3,}:?$/.test(c)) return null;
      const left = c.charAt(0) === ":";
      const right = c.charAt(c.length - 1) === ":";
      aligns.push(left && right ? "center" : (right ? "right" : "left"));
    }
    return aligns;
  }

  function renderCodeBlockHtml(rawBlock, explicitLang) {
    let code = String(rawBlock || "");
    let lang = typeof explicitLang === "string" ? explicitLang.trim() : "";
    if (explicitLang === undefined) {
      const firstNl = code.indexOf("\n");
      if (firstNl >= 0 && firstNl < 28) {
        const cand = code.slice(0, firstNl).trim();
        if (/^[a-zA-Z0-9_+#.-]+$/.test(cand)) {
          lang = cand;
          code = code.slice(firstNl + 1);
        }
      }
    }
    const cleanCode = code.replace(/\n$/, "");
    const langLow = lang.toLowerCase();
    let codeInnerHtml = "";
    if (langLow === "diff" || langLow === "patch") {
      codeInnerHtml = cleanCode.split("\n").map((ln) => {
        const esc = escapeHtml(ln);
        if (ln.indexOf("@@") === 0) return `<span class="md-diff-line md-diff-hunk">${esc}</span>`;
        if (ln.charAt(0) === "+" && ln.indexOf("+++") !== 0) return `<span class="md-diff-line md-diff-add">${esc}</span>`;
        if (ln.charAt(0) === "-" && ln.indexOf("---") !== 0) return `<span class="md-diff-line md-diff-del">${esc}</span>`;
        return `<span class="md-diff-line">${esc}</span>`;
      }).join("\n");
    } else {
      codeInnerHtml = escapeHtml(cleanCode);
    }
    const langLabel = escapeHtml(lang || "code");
    if (langLow === "mermaid" && cleanCode.trim()) {
      return `<div class="md-code-wrap md-mermaid-card" data-mermaid-card="1"><div class="md-code-head"><span class="md-code-lang">Mermaid</span><div class="md-mermaid-acts"><button type="button" class="md-code-copy" data-mermaid-zoom="1">${escapeHtml(t("mermaid.zoom"))}</button><button type="button" class="md-code-copy" data-mermaid-toggle="1">${escapeHtml(t("mermaid.source"))}</button><button type="button" class="md-code-copy" data-copy-code="1">${escapeHtml(t("common.copy"))}</button></div></div><div class="md-mermaid-stage" data-mermaid-stage="1"><div class="md-mermaid-loading">${escapeHtml(t("mermaid.rendering"))}</div></div><pre class="md-pre" hidden><code>${codeInnerHtml}</code></pre></div>`;
    }
    return `<div class="md-code-wrap"><div class="md-code-head"><span class="md-code-lang">${langLabel}</span><button type="button" class="md-code-copy" data-copy-code="1">${escapeHtml(t("common.copy"))}</button></div><pre class="md-pre"><code>${codeInnerHtml}</code></pre></div>`;
  }

  function renderSimpleMarkdown(rawText) {
    const src = String(rawText || "").replace(/\r\n/g, "\n").trim();
    if (!src) return `<p class="draft-empty">${escapeHtml(t("reader.no_reply"))}</p>`;
    // Parse CommonMark line-start fenced code blocks (3+ backticks) so inline ``` never opens a block
    const segments = [];
    const allLines = src.split("\n");
    let textBuf = [];
    let codeBuf = [];
    let fenceLen = 0;
    let fenceLang = "";
    for (let idx = 0; idx < allLines.length; idx++) {
      const ln = allLines[idx];
      if (!fenceLen) {
        const openMatch = /^[ \t]*(`{3,})([^`]*)$/.exec(ln);
        if (openMatch) {
          if (textBuf.length) {
            segments.push({ type: "text", content: textBuf.join("\n") });
            textBuf = [];
          }
          fenceLen = openMatch[1].length;
          fenceLang = (openMatch[2] || "").trim();
          codeBuf = [];
          continue;
        }
        textBuf.push(ln);
      } else {
        const closeMatch = /^[ \t]*(`{3,})[ \t]*$/.exec(ln);
        if (closeMatch && closeMatch[1].length >= fenceLen) {
          segments.push({ type: "code", lang: fenceLang, content: codeBuf.join("\n") });
          fenceLen = 0;
          fenceLang = "";
          codeBuf = [];
          continue;
        }
        codeBuf.push(ln);
      }
    }
    if (fenceLen) {
      segments.push({ type: "code", lang: fenceLang, content: codeBuf.join("\n") });
    } else if (textBuf.length) {
      segments.push({ type: "text", content: textBuf.join("\n") });
    }

    const html = [];
    for (let i = 0; i < segments.length; i++) {
      if (segments[i].type === "code") {
        html.push(renderCodeBlockHtml(segments[i].content, segments[i].lang));
        continue;
      }
      const lines = segments[i].content.split("\n");
      let listTag = "";
      let paraBuf = [];
      let quoteBuf = [];
      const flushPara = () => {
        if (!paraBuf.length) return;
        html.push(`<p class="md-p">${formatInlineMd(escapeHtml(paraBuf.join("\n"))).replace(/\n/g, "<br>")}</p>`);
        paraBuf = [];
      };
      const closeList = () => {
        if (listTag) { html.push(`</${listTag}>`); listTag = ""; }
      };
      const flushQuote = () => {
        if (!quoteBuf.length) return;
        const first = quoteBuf[0];
        const calloutMatch = /^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$/i.exec(first);
        if (calloutMatch) {
          const kind = calloutMatch[1].toLowerCase();
          const restFirst = calloutMatch[2].trim();
          const bodyLines = (restFirst ? [restFirst] : []).concat(quoteBuf.slice(1));
          const labelMap = { note: "NOTE", tip: "TIP", important: "IMPORTANT", warning: "WARNING", caution: "CAUTION" };
          const bodyHtml = bodyLines.length
            ? `<div class="md-callout-body">${formatInlineMd(escapeHtml(bodyLines.join("\n"))).replace(/\n/g, "<br>")}</div>`
            : "";
          html.push(`<blockquote class="md-quote md-callout md-callout-${kind}"><div class="md-callout-title">${labelMap[kind] || kind.toUpperCase()}</div>${bodyHtml}</blockquote>`);
        } else {
          html.push(`<blockquote class="md-quote">${formatInlineMd(escapeHtml(quoteBuf.join("\n"))).replace(/\n/g, "<br>")}</blockquote>`);
        }
        quoteBuf = [];
      };

      for (let li = 0; li < lines.length; li++) {
        const rawLine = lines[li];
        const st = rawLine.trim();
        if (!st) {
          flushPara();
          closeList();
          flushQuote();
          continue;
        }
        if (/^>\s?/.test(st)) {
          flushPara();
          closeList();
          quoteBuf.push(st.replace(/^>\s?/, ""));
          continue;
        }
        flushQuote();

        // Horizontal rule: ---, ***, ___
        if (/^([-*_])(?:\s*\1){2,}\s*$/.test(st)) {
          flushPara();
          closeList();
          html.push('<hr class="md-hr" />');
          continue;
        }

        // Headings h1 - h6
        const hMatch = /^(#{1,6})\s+(.*)$/.exec(st);
        if (hMatch) {
          flushPara();
          closeList();
          const lvl = hMatch[1].length;
          html.push(`<div class="md-h md-h${lvl}">${formatInlineMd(escapeHtml(hMatch[2]))}</div>`);
          continue;
        }

        // GFM Table: header row + separator row (| --- | :---: |) + body rows
        if (st.includes("|") && li + 1 < lines.length) {
          const aligns = parseMdTableAligns(lines[li + 1]);
          if (aligns) {
            flushPara();
            closeList();
            const headers = splitMdTableRow(rawLine);
            const colCount = Math.max(headers.length, aligns.length);
            let thHtml = "<tr>";
            for (let c = 0; c < colCount; c++) {
              const al = aligns[c] || "left";
              thHtml += `<th style="text-align:${al}">${formatInlineMd(escapeHtml(headers[c] || ""))}</th>`;
            }
            thHtml += "</tr>";
            li += 2;
            const bodyRows = [];
            while (li < lines.length) {
              const rowStr = lines[li].trim();
              if (!rowStr || !rowStr.includes("|") || /^#{1,6}\s/.test(rowStr) || /^>\s?/.test(rowStr)) {
                li--;
                break;
              }
              const cells = splitMdTableRow(lines[li]);
              let trHtml = "<tr>";
              for (let c = 0; c < colCount; c++) {
                const al = aligns[c] || "left";
                trHtml += `<td style="text-align:${al}">${formatInlineMd(escapeHtml(cells[c] || ""))}</td>`;
              }
              trHtml += "</tr>";
              bodyRows.push(trHtml);
              li++;
            }
            html.push(`<div class="md-table-wrap"><table class="md-table"><thead>${thHtml}</thead><tbody>${bodyRows.join("")}</tbody></table></div>`);
            continue;
          }
        }

        // Ordered & unordered lists (with optional 2+ space nesting & task checkboxes)
        const ulMatch = /^(\s*)([-*•])\s+(.*)$/.exec(rawLine);
        const olMatch = /^(\s*)(\d+)\.\s+(.*)$/.exec(rawLine);
        if (ulMatch || olMatch) {
          flushPara();
          const wantTag = olMatch ? "ol" : "ul";
          const indent = (ulMatch ? ulMatch[1] : olMatch[1]).replace(/\t/g, "  ").length;
          const itemText = ulMatch ? ulMatch[3] : olMatch[3];
          if (listTag && listTag !== wantTag) closeList();
          if (!listTag) {
            const startAttr = (olMatch && Number(olMatch[2]) > 1) ? ` start="${Number(olMatch[2])}"` : "";
            html.push(`<${wantTag} class="md-${wantTag}"${startAttr}>`);
            listTag = wantTag;
          }
          const subCls = indent >= 2 ? " md-li-sub" : "";
          const taskMatch = ulMatch ? /^\[(x|X| )\]\s+(.*)$/.exec(itemText) : null;
          if (taskMatch) {
            const checked = taskMatch[1].toLowerCase() === "x";
            html.push(`<li class="md-task-item${subCls}"><span class="md-task-box${checked ? " is-checked" : ""}" aria-hidden="true">${checked ? "✓" : ""}</span><span>${formatInlineMd(escapeHtml(taskMatch[2]))}</span></li>`);
          } else {
            html.push(`<li${subCls ? ` class="${subCls.trim()}"` : ""}>${formatInlineMd(escapeHtml(itemText))}</li>`);
          }
          continue;
        }

        closeList();
        paraBuf.push(rawLine);
      }
      flushPara();
      closeList();
      flushQuote();
    }
    return html.join("");
  }

  function cleanUserReplyText(text) {
    let raw = String(text || "");
    if (raw.includes("<send_user_message_question_reply>")) {
      raw = raw.replace(
        /<send_user_message_question_reply>\s*([\s\S]*?)\s*<\/send_user_message_question_reply>/g,
        (full, inner) => {
          try {
            let items = JSON.parse(String(inner || "").trim());
            if (items && !Array.isArray(items)) items = [items];
            if (Array.isArray(items) && items.length) {
              const lines = [];
              items.forEach((it) => {
                if (!it || typeof it !== "object") return;
                const ansVal = it.answer !== undefined ? it.answer : it.answers;
                const ansStr = Array.isArray(ansVal)
                  ? ansVal.map((x) => String(x || "").trim()).filter(Boolean).join("、")
                  : String(ansVal || "").trim();
                const q = String(it.question || "").trim();
                if (items.length === 1 && ansStr) {
                  lines.push(`已选择：${ansStr}`);
                } else if (ansStr) {
                  lines.push(q ? `${q} → ${ansStr}` : `已选择：${ansStr}`);
                }
              });
              if (lines.length) return lines.join("\n");
            }
          } catch (_) {}
          return full;
        }
      );
    }
    if (!raw.includes("\\")) return raw.trim();
    const parts = raw.split(/(```[\s\S]*?```)/g);
    for (let i = 0; i < parts.length; i += 2) {
      parts[i] = parts[i]
        .replace(/[ \t]*\\[ \t]*(\r?\n)/g, "$1")
        .replace(/(?:^|\n)[ \t]*\\[ \t]*$/, "");
    }
    return parts.join("").trim();
  }

  function formatReplyDuration(sec) {
    const n = Number(sec || 0);
    if (!Number.isFinite(n) || n <= 0) return "";
    const total = Math.round(n);
    if (total < 60) return `${total}s`;
    const mins = Math.floor(total / 60);
    const remS = total % 60;
    if (mins < 60) return remS > 0 ? `${mins}m ${remS}s` : `${mins}m`;
    const hrs = Math.floor(mins / 60);
    const remM = mins % 60;
    return remM > 0 ? `${hrs}h ${remM}m` : `${hrs}h`;
  }

  function formatReplyTimestamp(ts) {
    const n = Number(ts);
    if (!Number.isFinite(n) || n <= 0) return "";
    const d = new Date(n < 1e12 ? n * 1000 : n);
    if (Number.isNaN(d.getTime())) return "";
    const now = new Date();
    const pad = (x) => String(x).padStart(2, "0");
    const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
    const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
    return sameDay ? hm : `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hm}`;
  }

  function copyTurnText(text, btnEl) {
    const txt = String(text || "").trim();
    if (!txt) { showSnack(t("reader.copy_empty")); return; }
    const done = () => {
      haptic("success");
      showSnack(t("reader.copied"));
      if (btnEl) {
        const origHtml = btnEl.dataset.origHtml || btnEl.innerHTML;
        btnEl.dataset.origHtml = origHtml;
        btnEl.classList.add("is-copied");
        btnEl.innerHTML = `<span aria-hidden="true">✓</span><span>${escapeHtml(t("common.copied"))}</span>`;
        setTimeout(() => {
          btnEl.classList.remove("is-copied");
          btnEl.innerHTML = origHtml;
        }, 1500);
      }
    };
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(txt).then(done).catch(() => {
        fallbackCopyText(txt);
        done();
      });
    } else {
      fallbackCopyText(txt);
      done();
    }
  }

  function renderReplyReaderContent(turns, preserveScroll) {
    const body = $("replyReaderBody");
    if (!body) return;
    const prevHeight = preserveScroll ? body.scrollHeight : 0;
    const prevTop = preserveScroll ? body.scrollTop : 0;

    let topBarHtml = "";
    if (state.readerLoadingMore) {
      topBarHtml = `<div class="reply-top-loader" data-state="loading"><voport-loader size="18" compact></voport-loader><span>正在加载更早 3 轮对话…</span></div>`;
    } else if (state.readerHasMore) {
      topBarHtml = `<button type="button" class="reply-top-loader" data-state="more" data-load-more-turns="1">${escapeHtml(t("reader.load_more"))}</button>`;
    } else {
      topBarHtml = `<div class="reply-top-loader" data-state="done">${escapeHtml(t("reader.all_loaded"))}</div>`;
    }

    const copyIconSvg = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>`;

    const turnsHtml = turns.map((turn, idx) => {
      const isUser = turn.role === "user";
      const durStr = !isUser ? formatReplyDuration(turn.duration_sec) : "";
      const timeStr = formatReplyTimestamp(turn.ts);
      const headHtml = isUser
        ? `<div class="reply-turn-head"><span class="reply-turn-role">${escapeHtml(t("modal.reply_you_sent"))}</span>${timeStr ? `<span class="reply-turn-time mono">${escapeHtml(timeStr)}</span>` : ""}</div>`
        : `<div class="reply-turn-head"><span class="reply-turn-role">${escapeHtml(t("modal.reply_ai_full"))}</span>${durStr ? `<span class="reply-turn-dur mono">${escapeHtml(durStr)}</span>` : ""}</div>`;
      const rawText = isUser ? cleanUserReplyText(turn.text) : String(turn.text || "");
      const bodyHtml = isUser
        ? (rawText ? formatInlineMd(escapeHtml(rawText)).replace(/\n/g, "<br>") : "")
        : (rawText ? renderSimpleMarkdown(rawText) : "");
      const imgs = Array.isArray(turn.images) ? turn.images : [];
      const extraImgsHtml = imgs.length
        ? `<div class="reply-img-grid">${imgs.map((it) => {
            const resolved = resolveReplyMediaSrc(it && it.src, { allowLocalPreview: !!turn.optimistic });
            if (!resolved || bodyHtml.includes(escapeHtml(resolved))) return "";
            const safeSrc = escapeHtml(resolved);
            const safeAlt = escapeHtml((it && it.alt) || "");
            return `<img class="md-img" src="${safeSrc}" alt="${safeAlt}" loading="lazy" data-preview-img="${safeSrc}" />`;
          }).filter(Boolean).join("")}</div>`
        : "";
      const footHtml = !isUser
        ? `<div class="reply-turn-foot">
             <span class="reply-turn-time mono">${escapeHtml(timeStr)}</span>
             ${rawText ? `<button type="button" class="reply-turn-copy-btn" data-copy-turn-idx="${idx}" aria-label="${escapeHtml(t("common.copy"))}">${copyIconSvg}<span>${escapeHtml(t("common.copy"))}</span></button>` : ""}
           </div>`
        : "";
      return `
        <div class="reply-turn ${isUser ? "is-user" : "is-assistant"}">
          ${headHtml}
          <div class="reply-turn-bubble">${bodyHtml}${extraImgsHtml}</div>
          ${footHtml}
        </div>
      `;
    }).join("");

    body.innerHTML = topBarHtml + turnsHtml + buildReaderLiveStatusHtml();
    body.querySelectorAll("[data-copy-turn-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.copyTurnIdx);
        const turn = turns[idx];
        if (!turn) return;
        copyTurnText(turn.text, btn);
      });
    });
    const loadBtn = body.querySelector("[data-load-more-turns]");
    if (loadBtn) {
      loadBtn.addEventListener("click", () => {
        haptic("click");
        loadMoreReplyTurns();
      });
    }
    body.querySelectorAll("[data-ext-url]").forEach((link) => {
      link.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        haptic("click");
        const url = link.getAttribute("data-ext-url") || "";
        if (!url) return;
        if (native && typeof native.openExternalUrl === "function") {
          native.openExternalUrl(url);
        } else {
          window.open(url, "_blank", "noopener");
        }
      });
    });
    body.querySelectorAll("[data-copy-path]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        haptic("click");
        const p = el.getAttribute("data-copy-path") || "";
        if (!p) return;
        if (isPreviewableDocPath(p) && (state.readerTargetBaseUrl || state.activeBaseUrl)) {
          openReplyDocPreview(p);
        } else {
          copyPathWithSnack(p);
        }
      });
    });
    body.querySelectorAll("[data-copy-code]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        haptic("click");
        const wrap = btn.closest(".md-code-wrap");
        const codeEl = wrap ? wrap.querySelector("code") : null;
        const text = codeEl ? (codeEl.textContent || "") : "";
        if (!text) return;
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text);
          }
        } catch (_) {}
        const prev = btn.textContent;
        btn.textContent = t("common.copied");
        btn.classList.add("is-copied");
        showSnack(t("reader.code_copied"));
        setTimeout(() => {
          btn.textContent = prev || t("common.copy");
          btn.classList.remove("is-copied");
        }, 1600);
      });
    });
    hydrateAuthReplyImages(body);
    hydrateMermaidBlocks(body);
    body.querySelectorAll("[data-preview-img]").forEach((img) => {
      img.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        haptic("click");
        const scope = img.closest(".reply-turn-bubble, .reply-turn") || img.parentElement || body;
        const turnImgs = Array.from(scope.querySelectorAll("[data-preview-img]"));
        const turnGallery = turnImgs.map((el) => ({
          src: el.getAttribute("data-preview-img") || el.src,
          alt: el.alt || "",
        })).filter((it) => it.src);
        const startIdx = Math.max(0, turnImgs.indexOf(img));
        const curSrc = img.getAttribute("data-preview-img") || img.src;
        openImageLightbox(curSrc, img.alt || "", turnGallery, startIdx);
      });
    });

    if (preserveScroll) {
      const delta = body.scrollHeight - prevHeight;
      body.scrollTop = Math.max(0, prevTop + delta);
    } else {
      body.scrollTop = body.scrollHeight;
      setReaderNewReplyHint(false);
    }
    syncReaderScrollBottomBtn();
  }

  function getActiveReaderSession(sessionsOverride) {
    const meta = state.readerSessionMeta;
    if (!meta || !meta.id) return null;
    const pool = Array.isArray(sessionsOverride)
      ? sessionsOverride
      : ((state.sessionsData && Array.isArray(state.sessionsData.sessions)) ? state.sessionsData.sessions : []);
    return pool.find((s) => s && s.id === meta.id && (!meta.deviceId || !s._deviceId || s._deviceId === meta.deviceId)) || null;
  }

  function localizeStepText(raw) {
    const s = String(raw || "").trim();
    if (!s) return "";
    const lang = (window.VoPortI18n && typeof window.VoPortI18n.getLang === "function")
      ? window.VoPortI18n.getLang()
      : "zh-CN";
    if (lang.startsWith("zh")) return s;
    const mCall = s.match(/^调用\s+(.+)$/);
    if (mCall) {
      const tool = mCall[1];
      if (lang === "ja") return `${tool} を実行中`;
      if (lang === "ko") return `${tool} 실행 중`;
      if (lang === "es") return `Ejecutando ${tool}`;
      return `Calling ${tool}`;
    }
    const mWait = s.match(/^待你选择[：:]\s*(.*)$/);
    if (mWait) return mWait[1] ? `Action needed: ${mWait[1]}` : "Action needed";
    if (s === "待你选择") return "Action needed";
    if (s === "正在思考" || s === "思考中") return t("reader.live_thinking");
    return s;
  }

  function buildReaderLiveStatusHtml(sessOverride) {
    const sess = sessOverride || getActiveReaderSession();
    if (!sess) return "";
    const lc = String(sess.lifecycle || sess.state || "").toLowerCase();
    if (lc !== "running") return "";
    const step = localizeStepText(sess.latest_step);
    return `
      <div class="reader-live-status" id="readerLiveStatus">
        <span class="reader-live-dot" aria-hidden="true"></span>
        <div class="reader-live-body">
          <span class="reader-live-title">${escapeHtml(t("reader.live_thinking"))}</span>
          ${step ? `<span class="reader-live-step">${escapeHtml(step)}</span>` : ""}
        </div>
      </div>
    `;
  }

  function updateReaderLiveStatusOnly(sessOverride) {
    const body = $("replyReaderBody");
    if (!body) return;
    const existing = body.querySelector("#readerLiveStatus");
    const html = buildReaderLiveStatusHtml(sessOverride);
    const wasNearBottom = (body.scrollHeight - body.scrollTop - body.clientHeight) <= 140;
    if (!html) {
      if (existing) existing.remove();
      return;
    }
    if (existing) {
      existing.outerHTML = html;
    } else if (!body.querySelector(".reply-loading-state")) {
      body.insertAdjacentHTML("beforeend", html);
      if (wasNearBottom) body.scrollTop = body.scrollHeight;
    }
  }

  function setReaderNewReplyHint(active) {
    state.readerHasNewReply = !!active;
    const btn = $("readerScrollBottomBtn");
    const lbl = $("readerNewReplyLabel");
    if (!btn) return;
    btn.classList.toggle("has-new-reply", !!active);
    if (lbl) lbl.hidden = !active;
    if (active) {
      btn.hidden = false;
    }
  }

  function syncReaderBackBadge() {
    const badge = $("readerBackBadge");
    if (!badge) return;
    const drawer = $("replyReaderDrawer");
    const openId = (drawer && !drawer.hidden && state.readerSessionMeta) ? String(state.readerSessionMeta.id || "") : "";
    let count = 0;
    if (state.unreadSessionIds && state.unreadSessionIds.size) {
      state.unreadSessionIds.forEach((id) => {
        if (!openId || String(id) !== openId) count += 1;
      });
    }
    badge.hidden = count <= 0;
    if (count > 0) {
      badge.textContent = count > 99 ? "99+" : String(count);
    }
  }

  let _readerBgBannerTimer = null;
  function hideReaderBgBanner() {
    if (_readerBgBannerTimer) {
      clearTimeout(_readerBgBannerTimer);
      _readerBgBannerTimer = null;
    }
    state.readerBgBannerSession = null;
    const el = $("readerBgBanner");
    if (el) el.hidden = true;
  }

  function showReaderBgBanner(sess, cue) {
    const drawer = $("replyReaderDrawer");
    const el = $("readerBgBanner");
    if (!drawer || drawer.hidden || !el || !sess || !sess.id) return;
    const ag = getAgentMeta(sess.agent || state.agent);
    const lc = String(sess.lifecycle || sess.state || "").toLowerCase();
    let statusKey = "reader.bg_done";
    let tone = "done";
    if (cue === "input_required" || lc === "waiting_approval" || lc === "waiting_answer") {
      statusKey = "reader.bg_wait";
      tone = "wait";
    } else if (lc === "failed") {
      statusKey = "reader.bg_fail";
      tone = "fail";
    } else if (cue === "task_interrupted" || lc === "interrupted") {
      statusKey = "reader.bg_stop";
      tone = "fail";
    }
    const title = getSessionDisplayTitle(sess.id, sess.title || "") || t("common.unnamed_session");
    const iconEl = $("readerBgBannerIcon");
    const titleEl = $("readerBgBannerTitle");
    const subEl = $("readerBgBannerSub");
    if (iconEl) iconEl.innerHTML = iconHtml(ag.icon, ag.name);
    if (titleEl) titleEl.textContent = title;
    if (subEl) subEl.textContent = `${ag.name} · ${t(statusKey)}`;
    el.dataset.tone = tone;
    state.readerBgBannerSession = sess;
    el.hidden = false;
    if (_readerBgBannerTimer) clearTimeout(_readerBgBannerTimer);
    _readerBgBannerTimer = setTimeout(() => {
      hideReaderBgBanner();
    }, 4500);
  }

  function computeTurnsFingerprint(turns) {
    if (!Array.isArray(turns) || !turns.length) return "0";
    const last = turns[turns.length - 1] || {};
    const txt = String(last.text || "");
    return `${turns.length}|${last.role || ""}|${txt.length}|${txt.slice(-48)}|${last.ts || ""}`;
  }

  function computeReaderSessionSig(sess) {
    if (!sess) return "";
    const lc = String(sess.lifecycle || sess.state || "").toLowerCase();
    const upd = Number(sess.updated_at_epoch || 0);
    const prev = String(sess.reply_preview || "");
    return `${lc}|${upd}|${prev.length}|${prev.slice(-32)}`;
  }

  function normalizeOptimisticText(s) {
    return String(s || "").replace(/\s+/g, " ").trim();
  }

  function mergeOptimisticUserTurns(sessionId, realTurns) {
    const base = Array.isArray(realTurns) ? realTurns : [];
    if (!sessionId || !state.readerOptimisticTurns || !state.readerOptimisticTurns.size) return base;
    const pending = state.readerOptimisticTurns.get(sessionId);
    if (!Array.isArray(pending) || !pending.length) return base;
    const now = Date.now();
    const recentUserNorms = base
      .slice(-8)
      .filter((t) => t && t.role === "user")
      .map((t) => normalizeOptimisticText(t.text));
    const kept = pending.filter((opt) => {
      if (!opt || !opt.text) return false;
      if ((now - Number(opt.sentAt || 0)) > 60000) return false;
      const optNorm = normalizeOptimisticText(opt.text);
      if (!optNorm) return false;
      const matched = recentUserNorms.some(
        (u) => u && (u === optNorm || u.includes(optNorm) || optNorm.includes(u))
      );
      return !matched;
    });
    if (kept.length) {
      state.readerOptimisticTurns.set(sessionId, kept);
      return base.concat(kept);
    }
    state.readerOptimisticTurns.delete(sessionId);
    return base;
  }

  function addReaderOptimisticUserTurn(sessionId, text, images) {
    const clean = String(text || "").trim();
    const imgList = Array.isArray(images) ? images.filter((im) => im && im.src) : [];
    if (!sessionId || (!clean && !imgList.length)) return;
    if (!state.readerOptimisticTurns) state.readerOptimisticTurns = new Map();
    const list = state.readerOptimisticTurns.get(sessionId) || [];
    const entry = {
      role: "user",
      text: clean,
      ts: Math.floor(Date.now() / 1000),
      optimistic: true,
      sentAt: Date.now(),
    };
    if (imgList.length) entry.images = imgList;
    list.push(entry);
    state.readerOptimisticTurns.set(sessionId, list.slice(-5));
    const drawer = $("replyReaderDrawer");
    if (
      state.readerImmersive
      && drawer
      && !drawer.hidden
      && state.readerSessionMeta
      && state.readerSessionMeta.id === sessionId
    ) {
      const base = (state.readerLastTurns || []).filter((t) => !t || !t.optimistic);
      state.readerLastTurns = mergeOptimisticUserTurns(sessionId, base);
      renderReplyReaderContent(state.readerLastTurns, false);
    }
  }

  function supportsDesktopRetry(agentId) {
    const aid = String(agentId || state.agent || "").toLowerCase();
    const meta = getAgentMeta(aid);
    if (meta && meta.capabilities && typeof meta.capabilities.supports_retry === "boolean") {
      return meta.capabilities.supports_retry;
    }
    return aid === "antigravity" || aid === "claude-desktop";
  }

  function syncOpenReaderWithSessions(sessions) {
    const drawer = $("replyReaderDrawer");
    const meta = state.readerSessionMeta;
    if (!drawer || drawer.hidden || !meta || !meta.id) return;
    const matched = getActiveReaderSession(sessions);
    if (!matched) return;
    const lc = String(matched.lifecycle || matched.state || "").toLowerCase();
    const retryFootBtn = $("replyReaderRetryBtn");
    if (retryFootBtn) {
      retryFootBtn.hidden = !(supportsDesktopRetry(meta.agent) && lc === "failed");
    }
    updateReaderLiveStatusOnly(matched);
    if (state.readerImmersive) {
      syncImmersiveComposerUi();
      renderImmersiveQueueBar();
    }
    const sig = computeReaderSessionSig(matched);
    const hasPendingOpt = !!(
      state.readerOptimisticTurns
      && (state.readerOptimisticTurns.get(meta.id) || []).length > 0
    );
    if ((state.readerLastSessionSig && sig !== state.readerLastSessionSig) || hasPendingOpt) {
      state.readerLastSessionSig = sig;
      if (lc === "succeeded") markSessionRead(meta.id);
      fetchReplyTurns(state.readerLoadedTurns || 3, false, { silent: true });
      if (state.readerImmersive) fetchInteractivePrompt();
    } else if (!state.readerLastSessionSig) {
      state.readerLastSessionSig = sig;
    }
  }

  async function fetchReplyTurns(turnsCount, preserveScroll, opts) {
    const meta = state.readerSessionMeta;
    const body = $("replyReaderBody");
    if (!meta || !body) return;
    const silent = !!(opts && opts.silent);
    if (silent && state.readerRefreshing) return;
    const reqSessionId = meta.id;
    const sub = $("replyReaderSub");

    if (!state.readerTargetBaseUrl) {
      if (!silent) body.innerHTML = `<p class="draft-empty">目标电脑当前未连接</p>`;
      return;
    }
    if (silent) state.readerRefreshing = true;
    try {
      const rawRes = await nativeRequest(
        "GET",
        `${state.readerTargetBaseUrl}/api/sessions/reply?id=${encodeURIComponent(meta.id)}&turns=${turnsCount}`,
        "",
        15000,
        state.readerTargetToken
      );
      if (!state.readerSessionMeta || state.readerSessionMeta.id !== reqSessionId) return;
      if (!rawRes.ok) throw new Error(rawRes.error || ("HTTP " + rawRes.status));
      const res = JSON.parse(rawRes.body || "{}");
      if (!res || !res.ok) {
        if (!silent) {
          if (!preserveScroll) {
            body.innerHTML = `<p class="draft-empty">${escapeHtml((res && res.error) || "读取完整回复失败")}</p>`;
          } else {
            showSnack((res && res.error) || "加载更早记录失败");
          }
        }
        return;
      }
      const turns = Array.isArray(res.turns) ? res.turns : [];
      const prevLoaded = state.readerLoadedTurns || 0;
      const prevCount = (state.readerLastTurns || []).length;
      const prevFp = computeTurnsFingerprint(state.readerLastTurns);
      const rawNextTurns = turns.length ? turns : (res.full_reply ? [{ role: "assistant", text: res.full_reply }] : []);
      const nextTurnsList = mergeOptimisticUserTurns(reqSessionId, rawNextTurns);
      const nextFp = computeTurnsFingerprint(nextTurnsList);
      state.readerFullReplyText = res.full_reply || (turns.length ? turns[turns.length - 1].text : "");
      state.readerLoadedTurns = turnsCount;
      state.readerHasMore = !!res.has_more;
      // Guard against an endless "load earlier" loop when the log has been fully read
      // but the backend still reports has_more (e.g. window cap reached).
      if (preserveScroll && turnsCount > prevLoaded && turns.length && turns.length <= prevCount) {
        state.readerHasMore = false;
      }
      state.readerLoadingMore = false;
      state.readerLastTurns = nextTurnsList;

      if (sub) {
        if (state.readerImmersive) {
          const subParts = [meta.project, meta.devLabel].filter(Boolean);
          sub.textContent = subParts.join(" · ") || getAgentMeta(meta.agent).name;
        } else {
          sub.textContent = t("reader.loaded_sub", { prefix: meta.devLabel ? meta.devLabel + " · " : "", agent: getAgentMeta(meta.agent).name, n: turnsCount });
        }
      }
      if (!state.readerLastTurns.length) {
        if (!silent) body.innerHTML = `<p class="draft-empty">${escapeHtml(t("reader.empty"))}</p>`;
        return;
      }
      if (silent) {
        if (nextFp === prevFp) {
          updateReaderLiveStatusOnly();
          return;
        }
        const distFromBottom = body.scrollHeight - body.scrollTop - body.clientHeight;
        const wasNearBottom = distFromBottom <= 140;
        renderReplyReaderContent(state.readerLastTurns, !wasNearBottom);
        if (!wasNearBottom) {
          setReaderNewReplyHint(true);
        }
        return;
      }
      renderReplyReaderContent(state.readerLastTurns, preserveScroll);
    } catch (err) {
      state.readerLoadingMore = false;
      if (!silent) {
        if (!preserveScroll) {
          body.innerHTML = `<p class="draft-empty">读取失败：${escapeHtml(err.message || String(err))}</p>`;
        } else {
          showSnack("加载更早对话失败：" + (err.message || String(err)));
          if (state.readerLastTurns && state.readerLastTurns.length) {
            renderReplyReaderContent(state.readerLastTurns, true);
          }
        }
      }
    } finally {
      if (silent) state.readerRefreshing = false;
    }
  }

  async function loadMoreReplyTurns() {
    if (state.readerLoadingMore || !state.readerHasMore || !state.readerSessionMeta) return;
    state.readerLoadingMore = true;
    if (state.readerLastTurns && state.readerLastTurns.length) {
      renderReplyReaderContent(state.readerLastTurns, true);
    }
    const nextTurns = Math.min(100, (state.readerLoadedTurns || 3) + 3);
    await fetchReplyTurns(nextTurns, true);
  }

  const READ_SCALES = [0.92, 1, 1.15, 1.3];
  function normalizeReadScale(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return 1;
    let best = 1;
    let bestDist = Infinity;
    for (const s of READ_SCALES) {
      const d = Math.abs(s - n);
      if (d < bestDist) { bestDist = d; best = s; }
    }
    return best;
  }
  function applyReadScale(val, persist) {
    const scale = normalizeReadScale(val);
    state.readScale = scale;
    document.documentElement.style.setProperty("--read-scale", String(scale));
    if (persist) prefSet("read_scale", String(scale));
    document.querySelectorAll("[data-read-scale]").forEach((btn) => {
      btn.classList.toggle("active", Math.abs(Number(btn.dataset.readScale) - scale) < 0.01);
    });
    const idx = READ_SCALES.indexOf(scale);
    const decBtn = $("readerFontDecBtn");
    const incBtn = $("readerFontIncBtn");
    if (decBtn) decBtn.disabled = idx <= 0;
    if (incBtn) incBtn.disabled = idx >= READ_SCALES.length - 1;
  }

  async function retryDesktopSession(agentId, sessionId, sessionTitle, triggerBtn) {
    const aid = agentId || state.agent || "antigravity";
    if (triggerBtn) triggerBtn.disabled = true;
    try {
      const res = await apiJson("/api/sessions/retry", {
        method: "POST",
        body: {
          agent: aid,
          session_id: sessionId || "",
          session_title: sessionTitle || "",
        },
        timeoutMs: 14000,
      });
      if (res && res.ok) {
        showSnack(res.message || t("sessions.retry_ok"));
        setTimeout(() => { fetchSessions(true).catch(() => {}); }, 800);
        return true;
      }
      showSnack(t("sessions.retry_fail", { err: (res && (res.error || res.message)) || "unknown" }), 3000);
      return false;
    } catch (err) {
      showSnack(t("sessions.retry_fail", { err: (err && err.message) || String(err) }), 3000);
      return false;
    } finally {
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  function syncReaderScrollBottomBtn() {
    const body = $("replyReaderBody");
    const btn = $("readerScrollBottomBtn");
    if (!body || !btn) return;
    const distFromBottom = body.scrollHeight - body.scrollTop - body.clientHeight;
    if (distFromBottom <= 140) {
      setReaderNewReplyHint(false);
      btn.hidden = true;
    } else {
      btn.hidden = false;
    }
  }

  function syncImmersiveViewport() {
    const drawer = $("replyReaderDrawer");
    if (!drawer || drawer.hidden || !state.readerImmersive) return;
    document.documentElement.classList.add("immersive-chat-lock");
    const vv = window.visualViewport;
    if (!vv) return;
    const wasKbOpen = drawer.classList.contains("kb-open");
    const vvTop = Math.max(0, Math.round(vv.offsetTop || 0));
    const vvHeight = Math.max(240, Math.round(vv.height));
    const kbOpen = (window.innerHeight - vv.height) > 90;
    drawer.classList.toggle("kb-open", kbOpen);
    drawer.classList.toggle("vv-shrunk", kbOpen);
    if (!kbOpen) {
      // Lock drawer to top=0 so iOS Safari rubber-band scroll never exposes parent header
      drawer.style.minHeight = "";
      drawer.style.top = "0px";
      drawer.style.bottom = "0px";
      drawer.style.height = "";
      try { if (window.scrollY !== 0) window.scrollTo(0, 0); } catch (_) {}
      return;
    }
    // Track visualViewport.offsetTop on iOS Safari/PWA so scrolling inside a long
    // multi-line textarea never detaches the drawer above the status bar or exposes
    // the underlying .app-shell session list between the composer and keyboard.
    drawer.style.minHeight = "0px";
    drawer.style.top = `${vvTop}px`;
    drawer.style.height = `${vvHeight}px`;
    drawer.style.bottom = "auto";
    if (!wasKbOpen) {
      const body = $("replyReaderBody");
      if (body) body.scrollTop = body.scrollHeight;
    }
  }

  function resetImmersiveViewport() {
    document.documentElement.classList.remove("immersive-chat-lock");
    const drawer = $("replyReaderDrawer");
    if (!drawer) return;
    drawer.classList.remove("kb-open");
    drawer.classList.remove("vv-shrunk");
    drawer.style.minHeight = "";
    drawer.style.top = "";
    drawer.style.height = "";
    drawer.style.bottom = "";
  }

  function mountComposeTrayTo(inImmersive) {
    const tray = $("composeTray");
    const slot = $("immersiveTraySlot");
    const box = $("composeBox");
    if (tray) {
      if (inImmersive && slot) {
        if (tray.parentNode !== slot) slot.appendChild(tray);
      } else if (box) {
        const inputWrap = box.querySelector(".compose-input-wrap");
        if (inputWrap && tray.nextSibling !== inputWrap) {
          box.insertBefore(tray, inputWrap);
        } else if (tray.parentNode !== box) {
          box.appendChild(tray);
        }
      }
    }
    const promptCard = $("interactivePromptCard");
    const promptSlot = $("immersivePromptSlot");
    if (promptCard) {
      if (inImmersive && promptSlot) {
        if (promptCard.parentNode !== promptSlot) promptSlot.appendChild(promptCard);
      } else if (box && box.parentNode && promptCard.nextSibling !== box) {
        box.parentNode.insertBefore(promptCard, box);
      }
    }
  }

  function getActiveImmersiveSession() {
    if (!state.readerImmersive || !state.readerSessionMeta || !state.readerSessionMeta.id) return null;
    const meta = state.readerSessionMeta;
    const allSess = (state.sessionsData && Array.isArray(state.sessionsData.sessions)) ? state.sessionsData.sessions : [];
    return allSess.find((s) => s && s.id === meta.id) || meta;
  }

  function syncImmersiveComposerUi() {
    const ta = $("immersiveDraftInput");
    const idleActs = $("immersiveIdleActions");
    const sendBtn = $("immersiveSendBtn");
    const stopBtn = $("immersiveStopBtn");
    const retryBar = $("immersiveRetryBar");
    const modelBtn = $("readerModelBtn");
    const modelLbl = $("readerModelLabel");
    const micBtn = $("immersiveMicBtn");
    const plusBtn = $("immersivePlusBtn");
    if (ta) {
      if (!ta.value) {
        ta.style.height = "36px";
      } else {
        ta.style.height = "auto";
        ta.style.height = Math.max(36, Math.min(120, ta.scrollHeight)) + "px";
      }
    }
    const txt = (ta ? ta.value : ($("manualText") ? $("manualText").value : "")).trim();
    const hasPayload = Boolean(
      txt
      || state.selectedAttachments.length
      || state.selectedSkills.length
      || state.selectedModes.length
      || state.selectedMcps.length
    );
    const curSess = getActiveImmersiveSession();
    const lc = curSess ? String(curSess.lifecycle || "") : "";
    const agId = curSess ? String(curSess.agent || state.agent || "") : "";
    const isRunning = lc === "running";
    const isAgFailed = supportsDesktopRetry(agId) && lc === "failed";

    if (idleActs) idleActs.hidden = hasPayload;
    if (sendBtn) {
      sendBtn.hidden = !hasPayload;
      const uploading = state.selectedAttachments.some((a) => a && a.uploading);
      sendBtn.disabled = state.busy || uploading;
    }
    if (stopBtn) {
      stopBtn.hidden = !isRunning;
    }
    if (retryBar) {
      retryBar.hidden = !isAgFailed;
    }
    if (micBtn) {
      micBtn.classList.toggle("is-recording", !!state.recording);
    }
    if (plusBtn) {
      plusBtn.dataset.open = String(!!state.composeTrayOpen);
    }
    if (modelBtn && modelLbl && state.readerImmersive) {
      const curModel = (state.composerState && state.composerState.current_model) || "";
      const readerAgent = (state.readerSessionMeta && state.readerSessionMeta.agent) || state.agent;
      modelBtn.hidden = false;
      modelLbl.textContent = formatCompactModelLabel(curModel, readerAgent) || t("common.switch_model");
      modelBtn.title = curModel ? t("model.title_current", { model: curModel }) : t("model.title_switch");
    }
  }

  function renderImmersiveQueueBar() {
    syncImmersiveComposerUi();
    const bar = $("immersiveQueueBar");
    if (!bar) return;
    if (!state.readerImmersive || !state.readerSessionMeta || !state.readerSessionMeta.id) {
      bar.hidden = true;
      bar.innerHTML = "";
      return;
    }
    const meta = state.readerSessionMeta;
    const allSess = (state.sessionsData && Array.isArray(state.sessionsData.sessions)) ? state.sessionsData.sessions : [];
    const sess = allSess.find((s) => s && s.id === meta.id) || {
      id: meta.id,
      agent: meta.agent || state.agent,
      title: meta.title || "",
      lifecycle: "running",
    };
    const queued = getQueuedMessagesForSession(sess);
    if (!queued.length) {
      bar.hidden = true;
      bar.innerHTML = "";
      return;
    }
    bar.hidden = false;
    bar.innerHTML = queueBoxHtml(sess, queued);
  }

  function applyInputModeUi() {
    document.querySelectorAll("[data-input-mode]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.inputMode === state.inputMode);
    });
  }

  function loadSessionAliases() {
    try {
      const raw = prefGet("session_aliases", "{}");
      const obj = JSON.parse(raw || "{}");
      return (obj && typeof obj === "object" && !Array.isArray(obj)) ? obj : {};
    } catch (_) {
      return {};
    }
  }

  function saveSessionAlias(sessionId, newTitle) {
    const sid = String(sessionId || "").trim();
    if (!sid) return;
    if (!state.sessionAliases || typeof state.sessionAliases !== "object") {
      state.sessionAliases = loadSessionAliases();
    }
    const clean = String(newTitle || "").trim();
    if (clean) {
      state.sessionAliases[sid] = clean;
    } else {
      delete state.sessionAliases[sid];
    }
    try {
      prefSet("session_aliases", JSON.stringify(state.sessionAliases));
    } catch (_) {}
  }

  function getSessionDisplayTitle(sessionId, rawTitle, groupProj) {
    const sid = String(sessionId || "").trim();
    const alias = sid && state.sessionAliases && state.sessionAliases[sid];
    if (alias && String(alias).trim()) {
      return String(alias).trim();
    }
    const base = String(rawTitle || "");
    return groupProj ? stripProjectPrefixFromTitle(base, groupProj) : base;
  }

  function persistUnreadSessionIds() {
    try {
      const arr = Array.from(state.unreadSessionIds || []).slice(-120);
      prefSet("unread_session_ids", JSON.stringify(arr));
    } catch (_) {}
  }

  function markSessionUnreadManual(sessionId, agentId) {
    const sid = String(sessionId || "").trim();
    if (!sid) return;
    if (!state.unreadSessionIds) state.unreadSessionIds = new Set();
    const aid = agentId || state.agent;
    const sel = getSelectedSession(aid);
    if (sel && String(sel.id) === sid) {
      setSelectedSession(aid, null);
    }
    state.unreadSessionIds.add(sid);
    persistUnreadSessionIds();
    syncUnreadBadge();
    renderAgentSwitcher();
    renderActivityView();
    renderAgentSessionsPanel();
  }

  function openRenameSessionModal() {
    const meta = state.readerSessionMeta;
    const modal = $("renameSessionModal");
    const input = $("renameSessionInput");
    const origEl = $("renameSessModalOrig");
    if (!meta || !meta.id || !modal || !input) return;
    const rawTitle = meta.title || t("common.unnamed_session");
    const curAlias = (state.sessionAliases && state.sessionAliases[meta.id]) || "";
    if (origEl) origEl.textContent = t("reader.rename_orig", { title: rawTitle });
    input.value = curAlias || rawTitle;
    modal.hidden = false;
    setTimeout(() => { input.focus(); input.select(); }, 50);
  }

  function closeRenameSessionModal() {
    const modal = $("renameSessionModal");
    if (modal) modal.hidden = true;
  }

  async function openReplyReader(sessionId, title, agentId, deviceId, opts) {
    markSessionRead(sessionId);
    const drawer = $("replyReaderDrawer");
    const heading = $("replyReaderHeading");
    const sub = $("replyReaderSub");
    const body = $("replyReaderBody");
    if (!drawer || !body) return;
    const isImmersive = Boolean(opts && opts.immersive);
    state.readerImmersive = isImmersive;
    if (state.composeTrayOpen) closeSkillPicker();
    mountComposeTrayTo(isImmersive);
    drawer.classList.toggle("is-immersive-chat", isImmersive);
    if ($("readerBackBtn")) $("readerBackBtn").hidden = !isImmersive;
    if ($("readerModelBtn")) $("readerModelBtn").hidden = !isImmersive;
    if ($("immersiveComposerWrap")) $("immersiveComposerWrap").hidden = !isImmersive;
    if ($("readerMoreMenu")) $("readerMoreMenu").hidden = true;
    const agIconEl = $("readerAgentIcon");
    if (agIconEl) {
      const agMeta = getAgentMeta(agentId || state.agent);
      agIconEl.hidden = !isImmersive;
      agIconEl.innerHTML = isImmersive ? iconHtml(agMeta.icon, agMeta.name) : "";
    }
    if (isImmersive && $("immersiveDraftInput")) {
      $("immersiveDraftInput").placeholder = t("chat.msg_placeholder");
      $("immersiveDraftInput").value = $("manualText") ? $("manualText").value : "";
      syncImmersiveComposerUi();
      renderImmersiveQueueBar();
      fetchInteractivePrompt();
      setTimeout(syncImmersiveViewport, 30);
    } else {
      resetImmersiveViewport();
    }
    const targetDevId = deviceId || state.activeDeviceId;
    const poolEntry = targetDevId ? state.hostPool.get(targetDevId) : null;
    const targetDev = getVisibleDevices().find((d) => d.id === targetDevId) || getActiveDevice();
    const targetBaseUrl = (targetDevId === state.activeDeviceId && state.activeBaseUrl)
      ? state.activeBaseUrl
      : ((poolEntry && poolEntry.online && poolEntry.baseUrl) ? poolEntry.baseUrl : state.activeBaseUrl);
    const targetToken = (targetDevId === state.activeDeviceId)
      ? state.activeToken
      : ((targetDev && targetDev.token) || "");
    const devLabel = targetDev ? getDeviceDisplayName(targetDev) : (state.activeHostLabel || "");
    const initTurns = Math.max(1, Number(state.replyDefaultTurns || 3));

    state.readerFullReplyText = "";
    state.readerLastTurns = [];
    state.readerLoadedTurns = initTurns;
    state.readerHasMore = false;
    state.readerLoadingMore = false;
    state.readerTargetBaseUrl = targetBaseUrl || "";
    state.readerTargetToken = targetToken || "";
    const allSessList = (state.sessionsData && Array.isArray(state.sessionsData.sessions)) ? state.sessionsData.sessions : [];
    const matchedSess = allSessList.find((s) => s && s.id === sessionId) || null;
    const projName = (matchedSess && matchedSess.project && matchedSess.project !== "未归类对话") ? matchedSess.project : "";
    const pureTitle = projName ? stripProjectPrefixFromTitle(title || "", projName) : (title || "完整回复");
    const effectiveAgent = agentId || state.agent;
    state.readerSessionMeta = {
      id: sessionId,
      title: pureTitle || "完整回复",
      project: projName,
      agent: effectiveAgent,
      deviceId: targetDevId,
      devLabel,
    };
    if (isImmersive && (!targetDevId || targetDevId === state.activeDeviceId)) {
      if (effectiveAgent && effectiveAgent !== state.agent) {
        saveSelectedAgent(effectiveAgent);
      }
      state.selectedSessionByAgent[effectiveAgent] = {
        id: sessionId,
        title: title || pureTitle || "",
        agent: effectiveAgent,
        project: projName || (matchedSess && matchedSess.project) || "",
      };
    }
    state.readerLastSessionSig = computeReaderSessionSig(matchedSess);
    state.readerRefreshing = false;
    setReaderNewReplyHint(false);
    hideReaderBgBanner();
    if (isImmersive) {
      syncImmersiveComposerUi();
      renderImmersiveQueueBar();
    }
    const retryFootBtn = $("replyReaderRetryBtn");
    if (retryFootBtn) {
      const isAgFailed = supportsDesktopRetry(agentId || state.agent)
        && matchedSess && String(matchedSess.lifecycle || matchedSess.state || "").toLowerCase() === "failed";
      retryFootBtn.hidden = !isAgFailed;
    }
    if (heading) heading.textContent = getSessionDisplayTitle(sessionId, pureTitle || "完整回复");
    if (sub) {
      if (isImmersive) {
        const subParts = [projName, devLabel].filter(Boolean);
        sub.textContent = subParts.join(" · ") || getAgentMeta(agentId || state.agent).name;
      } else {
        sub.textContent = t("reader.loading_sub", { prefix: devLabel ? devLabel + " · " : "", agent: getAgentMeta(agentId || state.agent).name, n: initTurns });
      }
    }
    body.innerHTML = `<div class="reply-loading-state"><voport-loader size="44"></voport-loader><span>${escapeHtml(t("reader.loading_body"))}</span></div>`;
    drawer.hidden = false;
    syncReaderBackBadge();

    await fetchReplyTurns(initTurns, false);
  }

  function closeReplyReader() {
    hideReaderBgBanner();
    setReaderNewReplyHint(false);
    state.readerLastSessionSig = "";
    state.readerRefreshing = false;
    if (state.composeTrayOpen) closeSkillPicker();
    mountComposeTrayTo(false);
    if (state.readerImmersive) {
      saveActiveSessionDraft();
      state.readerImmersive = false;
      if (state.inputMode === "immersive") {
        delete state.selectedSessionByAgent[state.agent];
        updateComposeMeta();
      }
    }
    renderImmersiveQueueBar();
    resetImmersiveViewport();
    const drawer = $("replyReaderDrawer");
    if (drawer) {
      drawer.classList.remove("is-immersive-chat");
      drawer.hidden = true;
    }
    renderAgentSessionsPanel();
  }

  function fallbackCopyText(txt) {
    try {
      const ta = document.createElement("textarea");
      ta.value = txt;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    } catch (_) {}
  }

  /* ==================== REMOTE INTERACTIVE CHOICE / APPROVAL CARD ==================== */
  function getPromptQuestions(p) {
    if (!p || !p.found) return [];
    if (Array.isArray(p.questions) && p.questions.length) {
      return p.questions;
    }
    const opts = Array.isArray(p.options) ? p.options : [];
    if (opts.length) {
      return [{
        index: 0,
        question: p.title || t("ip.default_title"),
        is_multi_select: !!p.is_multi_select,
        options: opts,
      }];
    }
    return [];
  }

  function formatPromptOptionParts(rawLabel) {
    const str = String(rawLabel || "").trim();
    const recRe = /^\(\s*Recommended\s*\)\s*/i;
    if (recRe.test(str)) {
      return { text: str.replace(recRe, "").trim() || str, recommended: true };
    }
    return { text: str, recommended: false };
  }

  async function fetchInteractivePrompt() {
    if (!state.activeBaseUrl || state.tab !== "voice") return;
    // The host's prompt inspector checks local structured transcripts first (e.g. Antigravity ask_question)
    // and falls back to Accessibility on the app's bundle id.
    const reqSeq = state.deviceSwitchSeq;
    const reqDevId = state.activeDeviceId;
    const reqAgent = state.agent;
    const sel = getSelectedSession(reqAgent);
    const sidParam = (sel && sel.id) ? ("&session_id=" + encodeURIComponent(sel.id)) : "";
    try {
      const res = await apiJson("/api/prompt?agent=" + encodeURIComponent(reqAgent) + sidParam, { timeoutMs: 6000 });
      if (reqSeq !== state.deviceSwitchSeq || reqDevId !== state.activeDeviceId || reqAgent !== state.agent) return;
      const next = (res && res.ok && res.found) ? res : null;
      const prevKey = state.activePrompt
        ? JSON.stringify([state.activePrompt.session_id, state.activePrompt.title, state.activePrompt.questions, state.activePrompt.options, state.activePrompt.actions])
        : "";
      const nextKey = next
        ? JSON.stringify([next.session_id, next.title, next.questions, next.options, next.actions])
        : "";
      if (prevKey !== nextKey) {
        state.activePrompt = next;
        state.promptSelectedIndices.clear();
        state.promptAnswers = {};
        renderInteractivePromptCard();
      }
    } catch (_) {}
  }

  function renderInteractivePromptCard() {
    const card = $("interactivePromptCard");
    if (!card) return;
    const p = state.activePrompt;
    if (!p || !p.found) {
      card.hidden = true;
      return;
    }
    card.hidden = false;
    const badge = $("ipBadge");
    const titleEl = $("ipTitle");
    const optsEl = $("ipOptions");
    const footEl = $("ipFooter");

    const questions = getPromptQuestions(p);
    const isMultiQ = questions.length > 1;
    const answeredCount = questions.reduce((acc, q, qi) => {
      const picked = state.promptAnswers[qi];
      return acc + (picked && picked.size > 0 ? 1 : 0);
    }, 0);

    if (badge) {
      if (p.kind === "approval") {
        badge.textContent = t("ip.badge_approval");
      } else if (isMultiQ) {
        badge.textContent = `${t("ip.badge_choice")} · ${answeredCount}/${questions.length}`;
      } else {
        badge.textContent = p.is_multi_select ? t("ip.badge_multi") : t("ip.badge_choice");
      }
    }

    if (titleEl) {
      if (isMultiQ) {
        titleEl.hidden = true;
        titleEl.textContent = "";
      } else {
        titleEl.hidden = false;
        titleEl.textContent = p.title || (questions[0] && questions[0].question) || t("ip.default_title");
      }
    }

    if (optsEl) {
      optsEl.classList.toggle("multi-q", isMultiQ);
      if (isMultiQ) {
        optsEl.innerHTML = questions.map((q, qi) => {
          const pickedSet = state.promptAnswers[qi] || new Set();
          const qOpts = Array.isArray(q.options) ? q.options : [];
          return `
            <div class="ip-q-block" data-ip-q="${qi}">
              <div class="ip-q-head">
                <span class="ip-q-num mono">Q${qi + 1}</span>
                <span class="ip-q-title">${escapeHtml(q.question || "")}</span>
                ${q.is_multi_select ? `<span class="ip-q-kind">${escapeHtml(t("ip.badge_multi"))}</span>` : ""}
              </div>
              <div class="ip-q-opts">
                ${qOpts.map((opt, oi) => {
                  const optIdx = (opt && opt.index !== undefined && opt.index !== null && Number.isFinite(Number(opt.index))) ? Number(opt.index) : oi;
                  const isSel = pickedSet.has(optIdx) || !!opt.selected;
                  const parts = formatPromptOptionParts(opt.label);
                  return `
                    <button type="button" class="ip-opt-btn ${isSel ? "selected" : ""}" data-ip-q="${qi}" data-ip-opt="${optIdx}" data-ip-label="${escapeHtml(opt.label)}">
                      <span class="ip-opt-idx mono">${isSel ? "✓" : (optIdx + 1)}</span>
                      <span class="ip-opt-text">${escapeHtml(parts.text)}${parts.recommended ? ` <span class="ip-rec-pill">★</span>` : ""}</span>
                    </button>
                  `;
                }).join("")}
              </div>
            </div>
          `;
        }).join("");
      } else if (questions.length === 1) {
        const q0 = questions[0];
        const qOpts = Array.isArray(q0.options) ? q0.options : [];
        optsEl.innerHTML = qOpts.map((opt, oi) => {
          const optIdx = (opt && opt.index !== undefined && opt.index !== null && Number.isFinite(Number(opt.index))) ? Number(opt.index) : oi;
          const isSel = state.promptSelectedIndices.has(optIdx) || !!opt.selected;
          const parts = formatPromptOptionParts(opt.label);
          return `
            <button type="button" class="ip-opt-btn ${isSel ? "selected" : ""}" data-ip-q="0" data-ip-opt="${optIdx}" data-ip-label="${escapeHtml(opt.label)}">
              <span class="ip-opt-idx mono">${isSel ? "✓" : (optIdx + 1)}</span>
              <span class="ip-opt-text">${escapeHtml(parts.text)}${parts.recommended ? ` <span class="ip-rec-pill">★</span>` : ""}</span>
            </button>
          `;
        }).join("");
      } else {
        optsEl.innerHTML = "";
      }
    }

    if (footEl) {
      if (p.kind === "approval") {
        footEl.innerHTML = `
          <button type="button" class="ip-action-btn primary" data-ip-act="approve">${escapeHtml(t("ip.approve"))}</button>
          <button type="button" class="ip-action-btn danger" data-ip-act="deny">${escapeHtml(t("ip.deny"))}</button>
        `;
      } else if (isMultiQ) {
        footEl.innerHTML = `
          <button type="button" class="ip-action-btn primary" data-ip-act="submit_all">${escapeHtml(t("ip.submit_multi"))} (${answeredCount}/${questions.length})</button>
          <button type="button" class="ip-action-btn" data-ip-act="custom_focus">${escapeHtml(t("ip.custom_reply"))}</button>
        `;
      } else if (p.is_multi_select) {
        footEl.innerHTML = `
          <button type="button" class="ip-action-btn primary" data-ip-act="submit_multi">${escapeHtml(t("ip.submit_multi"))}</button>
          <button type="button" class="ip-action-btn" data-ip-act="custom_focus">${escapeHtml(t("ip.custom_reply"))}</button>
        `;
      } else {
        footEl.innerHTML = `
          <button type="button" class="ip-action-btn" data-ip-act="custom_focus">${escapeHtml(t("ip.other_voice"))}</button>
        `;
      }
    }
  }

  async function respondInteractivePrompt(action, indices, label, answers) {
    if (state.promptResponding || !state.activeBaseUrl) return;
    state.promptResponding = true;
    haptic("heavy");
    const activeSid = (state.activePrompt && state.activePrompt.session_id) || "";
    const activeAgent = (state.activePrompt && state.activePrompt.agent) || state.agent;
    try {
      const payload = {
        agent: activeAgent,
        action: action || "select",
        option_indices: indices || [],
        option_label: label || "",
        session_id: activeSid,
      };
      if (Array.isArray(answers) && answers.length) {
        payload.answers = answers;
      }
      const res = await apiJson("/api/sessions/respond", {
        method: "POST",
        body: payload,
      });
      if (res && res.ok) {
        haptic("success");
        showSnack(res.message || t("ip.done_desktop"));
        state.activePrompt = null;
        state.promptSelectedIndices.clear();
        state.promptAnswers = {};
        renderInteractivePromptCard();
        setTimeout(() => { fetchSessions(true); fetchInteractivePrompt(); }, 700);
      } else {
        showSnack((res && res.error) || "远程操作失败");
      }
    } catch (err) {
      showSnack("远程操作失败：" + err.message);
    } finally {
      state.promptResponding = false;
    }
  }

  /* ==================== COMPOSER MODEL SWITCHER & QUEUE / DIRECT SEND ==================== */
  function isCurrentTargetBusy() {
    const cs = state.composerState && state.composerState.agent === state.agent ? state.composerState : null;
    const sel = getSelectedSession(state.agent);
    if (sel) {
      const all = (state.sessionsData && Array.isArray(state.sessionsData.sessions)) ? state.sessionsData.sessions : [];
      const live = all.find((s) => s.id === sel.id);
      if (live) {
        return String(live.lifecycle || live.state || "").toLowerCase() === "running";
      }
      return Boolean(cs && cs.session_id === sel.id && cs.is_busy);
    }
    return Boolean(cs && cs.is_busy);
  }

  function getQueueMapForAgent(agentId) {
    const aid = String(agentId || "");
    const all = state.composerQueuesByAgent || {};
    if (all[aid]) return all[aid];
    // Fall back to the single-agent composer state fetched for the voice tab.
    const cs = state.composerState;
    if (cs && cs.agent === aid) return cs.queues_by_session || {};
    return {};
  }

  function queueBoxHtml(sess, qItems) {
    if (!sess || !Array.isArray(qItems) || qItems.length === 0) return "";
    const aid = escapeHtml(String(sess.agent || ""));
    return `<div class="sess-queue-box" data-stop-toggle="1">${qItems.map((q, idx) => {
      const qid = escapeHtml(String(q.id || idx));
      const qtxt = String(q.text || "").trim();
      return `
        <div class="sess-queue-item" data-queue-id="${qid}">
          <span class="compose-queue-idx mono">${escapeHtml(t("compose.queue_idx", { n: idx + 1 }))}</span>
          <span class="compose-queue-text">${escapeHtml(qtxt || "排队消息")}</span>
          <button type="button" class="sess-steer-bolt" data-steer-id="${qid}" data-steer-text="${escapeHtml(qtxt)}" data-steer-sess="${escapeHtml(sess.id)}" data-steer-title="${escapeHtml(sess.title || "")}" data-steer-agent="${aid}" title="打断当前任务并直接发送">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon></svg>
            <span>${escapeHtml(t("compose.queue_send_now"))}</span>
          </button>
          <button type="button" class="compose-queue-del" data-dismiss-queue="${qid}" data-dismiss-sess="${escapeHtml(sess.id)}" data-dismiss-agent="${aid}" aria-label="移除排队提示">×</button>
        </div>
      `;
    }).join("")}</div>`;
  }

  function normalizeQueueMatchText(str) {
    return String(str || "")
      .trim()
      .replace(/\s+/g, " ")
      .replace(/(?:\.{2,}|…)+$/, "")
      .trim()
      .toLowerCase();
  }

  function queueTextMatchesPrompt(queuedText, activePrompt) {
    const q = normalizeQueueMatchText(queuedText);
    const p = normalizeQueueMatchText(activePrompt);
    if (!q || !p) return false;
    if (q === p) return true;
    const qBody = q.replace(/^\/[a-z0-9_-]+\s+/, "").trim();
    if (qBody && qBody === p) return true;
    if (Math.min(q.length, p.length) >= 8 && (p.startsWith(q) || q.startsWith(p))) return true;
    if (qBody && Math.min(qBody.length, p.length) >= 8 && (p.startsWith(qBody) || qBody.startsWith(p))) return true;
    return false;
  }

  function filterDispatchedQueueItems(items, sess) {
    if (!Array.isArray(items) || !items.length || !sess || !sess.user_prompt) return items || [];
    let matchedIdx = -1;
    for (let i = 0; i < items.length; i++) {
      const q = items[i];
      if (!queueTextMatchesPrompt(q && q.text, sess.user_prompt)) continue;
      if (q && q.matched_at_enqueue) {
        const sentEp = Number(q.sent_epoch || 0);
        const updEp = Number(sess.updated_at_epoch || 0);
        if (updEp <= sentEp + 1) continue;
      }
      matchedIdx = i;
    }
    return matchedIdx >= 0 ? items.slice(matchedIdx + 1) : items;
  }

  function getQueuedMessagesForSession(sess) {
    if (!sess) return [];
    const qmap = getQueueMapForAgent(sess.agent);
    const exact = Array.isArray(qmap[sess.id]) ? qmap[sess.id] : [];
    if (exact.length > 0) return filterDispatchedQueueItems(exact, sess);
    // If an unlocked queue ("") exists on desktop, attach it to the first running session of this agent
    const unlocked = Array.isArray(qmap[""]) ? qmap[""] : [];
    if (unlocked.length > 0 && String(sess.lifecycle || sess.state || "").toLowerCase() === "running") {
      const all = (state.sessionsData && Array.isArray(state.sessionsData.sessions)) ? state.sessionsData.sessions : [];
      const firstRun = all.find((s) => s.agent === sess.agent && String(s.lifecycle || s.state || "").toLowerCase() === "running");
      if (firstRun && firstRun.id === sess.id) return filterDispatchedQueueItems(unlocked, sess);
    }
    return [];
  }

  function renderComposerState() {
    const cs = state.composerState && state.composerState.agent === state.agent ? state.composerState : null;
    const modelBtn = $("composeModelBtn");
    const modelLbl = $("composeModelLabel");
    if (modelBtn && modelLbl) {
      const curModel = cs && cs.current_model ? String(cs.current_model).trim() : "";
      const hasPicker = Boolean(cs && (cs.has_model_picker || curModel));
      modelBtn.hidden = !hasPicker;
      if (hasPicker) {
        modelLbl.textContent = formatCompactModelLabel(curModel, state.agent) || t("common.switch_model");
        modelBtn.title = curModel ? t("model.title_current", { model: curModel }) : t("model.title_switch");
      }
    }

    const isBusy = Boolean(state.activeBaseUrl && isCurrentTargetBusy());
    if (!isBusy && state.directSendMode) state.directSendMode = false;

    const submitBtn = $("submitBtn");
    if (submitBtn) {
      const directOn = isBusy && state.directSendMode;
      submitBtn.dataset.direct = String(directOn);
      submitBtn.setAttribute("aria-label", directOn ? "打断当前任务并直接发送" : (isBusy ? "加入排队发送" : "直接发送"));
      submitBtn.title = directOn ? "打断当前任务并直接发送" : (isBusy ? "加入排队发送" : "直接发送");
    }
  }

  async function fetchComposerState(force = false) {
    if (!state.activeBaseUrl || state.composerFetching) return;
    // Keep the all-agent snapshot in sync on every composer refresh (send,
    // steer, tab switch), so queued pills appear immediately on the activity feed.
    fetchAllComposerQueues();
    const reqAgent = state.agent;
    const sel = getSelectedSession(reqAgent);
    state.composerFetching = true;
    try {
      let url = "/api/composer/state?agent=" + encodeURIComponent(reqAgent);
      if (sel && sel.id) url += "&session_id=" + encodeURIComponent(sel.id);
      if (force) url += "&force=1";
      const res = await apiJson(url, { timeoutMs: 6000 });
      if (reqAgent !== state.agent) return;
      if (res && res.ok) {
        const prevQ = JSON.stringify((state.composerState && state.composerState.queues_by_session) || {});
        const nextQ = JSON.stringify(res.queues_by_session || {});
        state.composerState = res;
        renderComposerState();
        updateComposeMeta();
        if (prevQ !== nextQ) renderAgentSessionsPanel();
      }
    } catch (_) {
      // silent polling
    } finally {
      state.composerFetching = false;
    }
  }

  async function fetchAllComposerQueues() {
    if (!state.activeBaseUrl || state.composerAllFetching) return;
    state.composerAllFetching = true;
    try {
      const res = await apiJson("/api/composer/state?agent=all", { timeoutMs: 6000 });
      if (res && res.ok && res.queues_by_agent) {
        const prev = JSON.stringify(state.composerQueuesByAgent || {});
        const next = JSON.stringify(res.queues_by_agent);
        state.composerQueuesByAgent = res.queues_by_agent;
        if (prev !== next) {
          renderActivityView();
          renderAgentSessionsPanel();
        }
      }
    } catch (_) {
      // silent polling
    } finally {
      state.composerAllFetching = false;
    }
  }

  function modelNamesMatch(optionName, currentModel) {
    const opt = String(optionName || "").trim().toLowerCase();
    const cur = String(currentModel || "").trim().toLowerCase();
    if (!opt || !cur) return false;
    return opt === cur || cur.startsWith(opt + " ") || opt.startsWith(cur + " ");
  }

  function renderModelPickerList(models, currentModel, loadingMsg) {
    const listEl = $("modelPickerList");
    const subEl = $("modelPickerSub");
    if (!listEl) return;
    if (loadingMsg) {
      if (subEl) subEl.textContent = loadingMsg;
      const isLoading = String(loadingMsg).startsWith("正在");
      listEl.innerHTML = isLoading
        ? `<div class="vp-loading-block"><voport-loader size="44"></voport-loader><span>${escapeHtml(loadingMsg)}</span></div>`
        : `<p class="draft-empty">${escapeHtml(loadingMsg)}</p>`;
      return;
    }
    const ag = getAgentMeta(state.agent);
    if (subEl) {
      subEl.textContent = currentModel
        ? t("model.current", { agent: ag.name, model: currentModel })
        : t("model.pick_hint", { agent: ag.name });
    }
    if (!models || !models.length) {
      listEl.innerHTML = `<p class="draft-empty">${escapeHtml(t("model.empty", { agent: ag.name }))}</p>`;
      return;
    }
    const curLower = String(currentModel || "").trim().toLowerCase();
    const hasExactMatch = Boolean(curLower && models.some((m) => String(m.name || "").trim().toLowerCase() === curLower));
    const hasPrefixMatch = !hasExactMatch && Boolean(curLower && models.some((m) => modelNamesMatch(m.name, currentModel)));
    listEl.innerHTML = models.map((m) => {
      const name = String(m.name || "").trim();
      const selected = hasExactMatch
        ? name.toLowerCase() === curLower
        : (hasPrefixMatch ? modelNamesMatch(name, currentModel) : Boolean(m.selected));
      return `
        <button type="button" class="model-option-btn ${selected ? "selected" : ""}" data-pick-model="${escapeHtml(name)}">
          <span>${escapeHtml(name)}</span>
          <span class="model-option-check" aria-hidden="true">${selected ? "✓" : ""}</span>
        </button>
      `;
    }).join("");
  }

  async function openModelPicker(refresh = false) {
    if (!state.activeBaseUrl) { showSnack(t("common.connect_pc_first")); return; }
    state.modelPickerOpen = true;
    const drawer = $("modelPickerDrawer");
    if (drawer) drawer.hidden = false;
    const ag = getAgentMeta(state.agent);
    if ($("modelPickerHeading")) $("modelPickerHeading").textContent = t("model.heading", { agent: ag.name });
    const cacheKey = `${state.activeDeviceId || state.activeBaseUrl}::${state.agent}`;
    const cached = state.modelsCache.get(cacheKey);
    if (!refresh && cached && cached.models && cached.models.length) {
      const cur = (state.composerState && state.composerState.current_model) || cached.current_model || "";
      renderModelPickerList(cached.models, cur, "");
    } else {
      renderModelPickerList([], "", t("model.loading", { agent: ag.name }));
    }
    try {
      const target = getActiveSendTarget();
      const targetSid = target && target.session && target.session.id ? String(target.session.id) : "";
      const sidParam = targetSid ? `&session_id=${encodeURIComponent(targetSid)}` : "";
      const res = await apiJson(
        `/api/composer/models?agent=${encodeURIComponent(state.agent)}&refresh=${refresh ? "1" : "0"}${sidParam}`,
        { timeoutMs: 14000 }
      );
      if (!state.modelPickerOpen) return;
      if (res && res.ok) {
        state.modelsCache.set(cacheKey, res);
        if (state.composerState && state.composerState.agent === state.agent && res.current_model) {
          state.composerState.current_model = res.current_model;
          renderComposerState();
        }
        renderModelPickerList(res.models || [], res.current_model || "", "");
      } else {
        renderModelPickerList([], "", (res && (res.error || res.message)) || t("model.load_failed"));
      }
    } catch (err) {
      if (state.modelPickerOpen) renderModelPickerList([], "", t("model.load_failed") + ": " + err.message);
    }
  }

  function closeModelPicker() {
    state.modelPickerOpen = false;
    const drawer = $("modelPickerDrawer");
    if (drawer) drawer.hidden = true;
  }

  async function switchComposerModel(modelName) {
    if (!modelName || !state.activeBaseUrl) return;
    haptic("heavy");
    closeModelPicker();
    showSnack(t("model.switching", { model: modelName }), 2200);
    try {
      const target = getActiveSendTarget();
      const payload = { agent: state.agent, model: modelName };
      if (target && target.session && target.session.id) {
        payload.session_id = String(target.session.id);
      }
      const res = await apiJson("/api/composer/model", {
        method: "POST",
        body: payload,
        timeoutMs: 15000,
      });
      if (res && res.ok) {
        haptic("success");
        const finalModel = res.current_model || res.switched_to || modelName;
        if (!state.composerState || state.composerState.agent !== state.agent) {
          state.composerState = { ok: true, agent: state.agent, current_model: finalModel, has_model_picker: true, is_busy: false, queued_messages: [] };
        } else {
          state.composerState.current_model = finalModel;
        }
        renderComposerState();
        showSnack(t("model.switched", { model: finalModel }));
        setTimeout(() => fetchComposerState(true), 600);
      } else {
        showSnack((res && (res.error || res.message)) || t("model.switch_failed"), 4000);
      }
    } catch (err) {
      showSnack(t("model.switch_failed") + ": " + err.message, 4000);
    }
  }

  function openStopConfirmModal(sessionId, sessionTitle, agentId) {
    state.pendingStopSessId = sessionId || "";
    state.pendingStopSessTitle = String(sessionTitle || "").trim();
    state.pendingStopAgentId = agentId || "";
    const modal = $("stopConfirmModal");
    const sessEl = $("stopConfirmSession");
    const sub = $("stopConfirmSubtitle");
    const titleText = state.pendingStopSessTitle;
    if (sessEl) {
      sessEl.textContent = titleText;
      sessEl.hidden = !titleText;
    }
    if (sub) {
      sub.textContent = t("stop.sub");
    }
    if (modal) modal.hidden = false;
  }

  function closeStopConfirmModal() {
    state.pendingStopSessId = "";
    state.pendingStopSessTitle = "";
    state.pendingStopAgentId = "";
    const modal = $("stopConfirmModal");
    if (modal) modal.hidden = true;
  }

  async function stopComposerGeneration(sessionId, agentId, sessionTitle) {
    if (!state.activeBaseUrl) return;
    haptic("heavy");
    const target = getActiveSendTarget();
    const aid = agentId || target.agent;
    const sel = target.session || getSelectedSession(aid);
    const sid = sessionId || (sel ? sel.id : "");
    const stitle = sessionTitle || (sel ? sel.title : "");
    try {
      const res = await apiJson("/api/composer/stop", {
        method: "POST",
        body: { agent: aid, session_id: sid, session_title: stitle },
        timeoutMs: 12000,
      });
      if (res && res.ok) {
        haptic("success");
        showSnack(res.message || "已停止当前桌面任务");
        setTimeout(() => { fetchComposerState(true); fetchSessions(true); }, 500);
      } else {
        showSnack((res && (res.error || res.message)) || "停止任务失败");
      }
    } catch (err) {
      showSnack("停止任务失败：" + err.message);
    }
  }

  async function steerQueuedMessage(queueId, text, sessionId, sessionTitle, agentId) {
    if (!state.activeBaseUrl) return;
    haptic("heavy");
    const aid = agentId || state.agent;
    const sel = getSelectedSession(aid);
    const sid = sessionId || (sel ? sel.id : "");
    const stitle = sessionTitle || (sel ? sel.title : "");
    showSnack(t("queue.sending_now"), 2200);
    try {
      const res = await apiJson("/api/composer/steer", {
        method: "POST",
        body: {
          agent: aid,
          queue_id: queueId || "",
          text: text || "",
          session_id: sid,
          session_title: stitle,
        },
        timeoutMs: 18000,
      });
      if (res && res.ok) {
        haptic("success");
        showSnack(res.message || t("queue.sent_now"));
        setTimeout(() => { fetchComposerState(true); fetchSessions(true); }, 600);
      } else {
        showSnack((res && (res.error || res.message)) || t("queue.send_now_failed", { msg: "" }), 4000);
      }
    } catch (err) {
      showSnack(t("queue.send_now_failed", { msg: err.message }), 4000);
    }
  }

  async function dismissQueuedMessage(queueId, sessionId, agentId) {
    if (!state.activeBaseUrl) return;
    const aid = agentId || state.agent;
    const sel = getSelectedSession(aid);
    const sid = sessionId !== undefined ? sessionId : (sel ? sel.id : "");
    const dropFrom = (qmap) => {
      Object.keys(qmap || {}).forEach((k) => {
        qmap[k] = (qmap[k] || []).filter((x) => String(x.id) !== String(queueId));
      });
    };
    if (state.composerState && state.composerState.queues_by_session) {
      dropFrom(state.composerState.queues_by_session);
    }
    if (state.composerQueuesByAgent && state.composerQueuesByAgent[aid]) {
      dropFrom(state.composerQueuesByAgent[aid]);
    }
    renderAgentSessionsPanel();
    renderActivityView();
    renderImmersiveQueueBar();
    try {
      await apiJson("/api/composer/queue-dismiss", {
        method: "POST",
        body: { agent: aid, queue_id: queueId || "", session_id: sid },
      });
      fetchAllComposerQueues();
    } catch (_) {}
  }

  /* ==================== NATIVE HTTP BRIDGE (WITH OPTIONAL TOKEN) ==================== */
  function getWebClientId() {
    const key = "voport_web_client_id";
    let cid = "";
    try { cid = localStorage.getItem(key) || ""; } catch (_) {}
    if (!cid) {
      const rand = Math.random().toString(16).slice(2) + Date.now().toString(16);
      cid = "web_" + rand.slice(0, 16);
      try { localStorage.setItem(key, cid); } catch (_) {}
    }
    return cid;
  }

  function getWebClientName() {
    const ua = String((navigator && navigator.userAgent) || "");
    if (/iPhone/i.test(ua)) return "iPhone Safari";
    if (/iPad/i.test(ua)) return "iPad Safari";
    if (/Android/i.test(ua)) return "Android Browser";
    if (/Macintosh/i.test(ua)) return "Mac Browser";
    if (/Windows/i.test(ua)) return "Windows Browser";
    return "Web Browser";
  }

  function getWebClientVersion() {
    let ver = "";
    try {
      const foot = document.querySelector(".app-version-foot");
      const m = foot && foot.textContent ? foot.textContent.match(/v(\d+\.\d+\.\d+)/i) : null;
      if (m) ver = "v" + m[1];
    } catch (_) {}
    if (!ver) ver = "v1.5.0";
    return native ? ver : ("Web " + ver);
  }

  function bootstrapWebModeDevice() {
    if (native || !window.location || !/^https?:$/i.test(window.location.protocol)) return;
    const hostPort = String(window.location.host || "").trim();
    if (!hostPort) return;
    let hashToken = "";
    let hashPairCode = "";
    let hashName = "";
    let hashOs = "";
    let hashHosts = [];
    const rawHash = String(window.location.hash || "").replace(/^#/, "");
    if (rawHash) {
      try {
        const params = new URLSearchParams(rawHash);
        hashToken = (params.get("token") || "").trim();
        hashPairCode = (params.get("pair_code") || "").trim();
        hashName = (params.get("name") || "").trim();
        hashOs = (params.get("os") || "").trim();
        const hostsRaw = (params.get("hosts") || "").trim();
        if (hostsRaw) {
          hashHosts = dedupeHosts(hostsRaw.split(",").map((s) => s.trim()).filter(Boolean), 8768)
            .filter((hp) => isPlausibleHostname(extractHostname(hp)));
        }
      } catch (_) {}
      if (hashToken || hashPairCode || hashName || hashHosts.length) {
        try {
          window.history.replaceState(null, "", window.location.pathname + window.location.search);
        } catch (_) {}
      }
    }
    const mergedInitHosts = sortHostsByPreference(dedupeHosts([hostPort, ...hashHosts], 8768));
    let dev = state.devices.find((d) => Array.isArray(d.hosts) && mergedInitHosts.some((hp) => d.hosts.includes(hp)));
    // In iOS Home Screen PWA (isolated empty localStorage) with no fresh pair_code/token,
    // never fabricate a tokenless placeholder device that loops on 401; let zero-device onboarding show.
    if (!dev && !hashToken && !hashPairCode) {
      return null;
    }
    let createdPlaceholder = false;
    if (!dev) {
      createdPlaceholder = true;
      dev = {
        id: "web_dev_" + hostPort.replace(/[^a-zA-Z0-9]/g, "_"),
        name: hashName || window.location.hostname || "VoPort Host",
        os: hashOs ? normalizeOsName(hashOs) : "",
        hosts: mergedInitHosts,
        token: hashToken || "",
        lastGoodHost: hostPort,
        lastActive: Date.now(),
      };
      state.devices.unshift(dev);
      state.activeDeviceId = dev.id;
      saveDevices();
    } else {
      let changed = false;
      const nextHosts = sortHostsByPreference(dedupeHosts([...mergedInitHosts, ...(dev.hosts || [])], 8768));
      if (JSON.stringify(nextHosts) !== JSON.stringify(dev.hosts || [])) {
        dev.hosts = nextHosts;
        dev.host = nextHosts[0];
        changed = true;
      }
      if (hashOs && !dev.os) {
        dev.os = normalizeOsName(hashOs);
        changed = true;
      }
      if (hashToken && dev.token !== hashToken) {
        dev.token = hashToken;
        changed = true;
      }
      if (hashName && !dev.name) {
        dev.name = hashName;
        changed = true;
      }
      if (state.activeDeviceId !== dev.id) {
        state.activeDeviceId = dev.id;
        changed = true;
      }
      if (changed) saveDevices();
    }
    if (hashPairCode) {
      const targetWebDev = dev;
      const prevToken = targetWebDev.token || "";
      const exBody = JSON.stringify({
        pair_code: hashPairCode,
        client_id: getWebClientId(),
        client_name: getWebClientName(),
        client_version: getWebClientVersion(),
      });
      return nativeRequest("POST", `${window.location.origin}/api/pair-exchange`, exBody, 4500, "")
        .then((r) => {
          let data = null;
          try { data = r && r.body ? JSON.parse(r.body) : null; } catch (_) {}
          if (r && r.ok && data && data.ok && data.device_token) {
            targetWebDev.token = data.device_token;
            if (data.name && !targetWebDev.name) targetWebDev.name = data.name;
            if (data.os && !targetWebDev.os) targetWebDev.os = normalizeOsName(data.os);
            saveDevices();
            return connectToDevice(targetWebDev, true, false);
          }
          // Pair code expired/already used (e.g. iOS Home Screen bookmark replaying old #pair_code):
          // If this PWA already holds a saved token, keep it and connect normally;
          // otherwise drop the empty placeholder and immediately show zero-device onboarding.
          if (prevToken) {
            targetWebDev.token = prevToken;
            saveDevices();
            return connectAndSync(false);
          }
          if (createdPlaceholder && !targetWebDev.token) {
            state.devices = state.devices.filter((d) => d.id !== targetWebDev.id);
            if (state.activeDeviceId === targetWebDev.id) {
              state.activeDeviceId = state.devices[0] ? state.devices[0].id : "";
            }
            saveDevices();
            renderDeviceList();
            renderHostDropdown();
          }
          dismissBootOverlay(true);
          showSnack(t("pair.code_expired"), 4500);
          return connectAndSync(false);
        })
        .catch(() => {
          dismissBootOverlay(true);
          return connectAndSync(false);
        });
    } else if (hashToken) {
      nativeRequest("POST", `${window.location.origin}/api/pair-ack`, "{}", 3000, hashToken).catch(() => {});
    }
    return null;
  }

  function nativeRequest(method, url, bodyJson, timeoutMs, token) {
    const tok = token !== undefined ? token : state.activeToken;
    if (native && typeof native.httpRequestWithToken === "function") {
      return new Promise((resolve, reject) => {
        const id = "req_" + (++state.httpSeq);
        state.pendingHttp.set(id, { resolve, reject });
        try { native.httpRequestWithToken(id, method, url, bodyJson || "", timeoutMs || 15000, tok || ""); }
        catch (err) { state.pendingHttp.delete(id); reject(err); }
      });
    }
    if (native && typeof native.httpRequest === "function") {
      return new Promise((resolve, reject) => {
        const id = "req_" + (++state.httpSeq);
        state.pendingHttp.set(id, { resolve, reject });
        try { native.httpRequest(id, method, url, bodyJson || "", timeoutMs || 15000); }
        catch (err) { state.pendingHttp.delete(id); reject(err); }
      });
    }
    const headers = {
      "X-VoPort-Client-Id": getWebClientId(),
      "X-VoPort-Client-Name": encodeURIComponent(getWebClientName()),
      "X-VoPort-Client-Version": encodeURIComponent(getWebClientVersion()),
    };
    if (bodyJson) headers["Content-Type"] = "application/json";
    if (tok) headers["X-VoPort-Token"] = tok;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs || 15000);
    return fetch(url, { method, headers, body: bodyJson || undefined, signal: ctrl.signal })
      .then(async (r) => { clearTimeout(timer); return { ok: r.ok, status: r.status, body: await r.text(), error: r.ok ? "" : "HTTP " + r.status }; })
      .catch((e) => { clearTimeout(timer); return { ok: false, status: 0, body: "", error: String(e) }; });
  }

  window.onNativeHttpResult = (id, ok, status, body, error) => {
    const entry = state.pendingHttp.get(id);
    if (!entry) return;
    state.pendingHttp.delete(id);
    entry.resolve({ ok: !!ok, status: Number(status || 0), body: body || "", error: error || "" });
  };

  function markActiveDeviceOffline(dev) {
    const target = dev || getActiveDevice();
    const label = target ? getDeviceDisplayName(target) : (state.activeHostLabel || "当前电脑");
    state.activeBaseUrl = "";
    state.activeTransport = "offline";
    state.health = null;
    state.activeHostLabel = label;
    setConnVisual("offline", `${label} · ${t("common.disconnected")}`);
    renderDeviceList();
    renderHostDropdown();
    updateTalkHud();
    updateSettingsMeta();
  }

  function notifyDeviceAuthExpired(dev) {
    const label = dev ? getDeviceDisplayName(dev) : (state.activeHostLabel || t("net.this_pc"));
    setConnVisual("offline", `${label} · ${t("auth.re_pair_short")}`);
    showBanner(`${label} · ${t("auth.re_pair_short")}`, t("auth.token_expired_banner"), true);
    showSnack(t("auth.token_expired_toast"), 4800);
  }

  async function apiJson(path, opts, _retried) {
    const activeDev = getActiveDevice();
    const activeLabel = activeDev ? getDeviceDisplayName(activeDev) : (state.activeHostLabel || "当前电脑");
    if (!state.activeBaseUrl) {
      throw new Error(`「${activeLabel}」当前未连接，请检查该电脑服务或在顶部切换电脑`);
    }
    const o = opts || {};
    const method = String(o.method || "GET").toUpperCase();
    const bodyPayload = typeof o.body === "string" ? o.body : (o.body ? JSON.stringify(o.body) : "");
    const res = await nativeRequest(method, state.activeBaseUrl + path, bodyPayload, o.timeoutMs || 25000, state.activeToken);
    if (!res.ok) {
      if (res.status === 401) {
        if (activeDev) activeDev._authFailed = true;
        markActiveDeviceOffline(activeDev);
        notifyDeviceAuthExpired(activeDev);
        throw new Error(t("auth.token_expired_toast"));
      }
      if (res.status === 403 && res.body) {
        try {
          const errObj = JSON.parse(res.body);
          if (errObj && errObj.error_code === "device_revoked") {
            if (activeDev) {
              activeDev.token = "";
              state.activeToken = "";
              saveDevices();
            }
            markActiveDeviceOffline(activeDev);
            const msg = errObj.error || "该电脑已取消与本手机的关联，请重新扫码配对";
            showBanner(activeLabel, msg, true);
            showSnack(msg, 4500);
            throw new Error(msg);
          }
        } catch (revErr) {
          if (revErr && revErr.message && String(revErr.message).includes("取消")) throw revErr;
        }
      }
      // Only retry idempotent GET on the SAME pinned device; never silently switch computers!
      if (res.status === 0 && !_retried && method === "GET" && activeDev) {
        const fresh = await probeDevice(activeDev);
        if (fresh) {
          recordPoolOnline(fresh);
          state.activeBaseUrl = fresh.baseUrl;
          state.activeTransport = fresh.transportLabel;
          state.health = fresh.health;
          if (fresh.health && Array.isArray(fresh.health.agents) && fresh.health.agents.length > 0) {
            applyDeviceAgentRoster(activeDev.id, fresh.health.agents);
            renderAgentToggleList();
            renderAgentSwitcher();
          }
          setConnVisual("online", getDeviceDisplayName(activeDev));
          return apiJson(path, opts, true);
        }
        recordPoolOffline(activeDev.id);
        markActiveDeviceOffline(activeDev);
      }
      let msg = res.error || ("HTTP " + res.status);
      try { const parsed = JSON.parse(res.body); if (parsed && parsed.error) msg = parsed.error; } catch (_) {}
      throw new Error(msg);
    }
    return JSON.parse(res.body);
  }

  /* ==================== MULTI-DEVICE CONNECTION, FAILOVER & DISCOVERY ==================== */
  function normalizeBase(hostPort) {
    const clean = normalizeHostPort(hostPort);
    return clean ? "http://" + clean : "";
  }

  function classifyTransport(url) {
    if (isLoopbackHost(url)) return t("net.usb_direct");
    if (isTailscaleHost(url)) return "Tailscale";
    return t("net.wifi_lan");
  }

  async function probeSingleHost(dev, hostPort) {
    const baseUrl = normalizeBase(hostPort);
    if (!baseUrl) return null;
    const res = await nativeRequest("GET", baseUrl + "/api/health", "", 2200, dev.token || "");
    if (!res.ok) {
      if (res.status === 401 || res.status === 403) dev._authFailed = true;
      return null;
    }
    try {
      const data = JSON.parse(res.body);
      if (data && data.ok && (data.service === "voport-mobile" || data.service === "ai-passport-mobile")) {
        dev._authFailed = false;
        return {
          device: dev,
          host: normalizeHostPort(hostPort),
          baseUrl,
          transportLabel: classifyTransport(baseUrl),
          priority: hostPriority(hostPort),
          health: data,
        };
      }
    } catch (_) {}
    return null;
  }

  function probeDevice(dev) {
    if (dev) dev._authFailed = false;
    const hosts = getDeviceHosts(dev);
    if (!hosts.length) return Promise.resolve(null);
    if (hosts.length === 1) return probeSingleHost(dev, hosts[0]);

    // Probe all candidate hosts concurrently: prefer LAN/USB immediately; if a
    // higher-latency fallback (e.g. Tailscale) succeeds first while LAN is still
    // in flight, allow a brief 350ms grace window for LAN before failing over.
    return new Promise((resolve) => {
      let settled = false;
      let remaining = hosts.length;
      let bestFallback = null;
      let graceTimer = null;

      const hasHigherPriority = (prio) => hosts.some((h) => hostPriority(h) < prio);
      const finish = (result) => {
        if (settled) return;
        settled = true;
        if (graceTimer) clearTimeout(graceTimer);
        resolve(result);
      };

      hosts.forEach((hp) => {
        probeSingleHost(dev, hp).then((res) => {
          remaining--;
          if (settled) return;
          if (res) {
            if (!bestFallback || res.priority < bestFallback.priority) {
              bestFallback = res;
            }
            if (res.priority <= 1 || !hasHigherPriority(res.priority)) {
              finish(res);
              return;
            }
            if (!graceTimer && remaining > 0) {
              graceTimer = setTimeout(() => finish(bestFallback), 350);
            }
          }
          if (remaining <= 0) {
            finish(bestFallback);
          }
        }).catch(() => {
          remaining--;
          if (!settled && remaining <= 0) {
            finish(bestFallback);
          }
        });
      });
    });
  }

  function nativeDiscoverLan() {
    if (!native || typeof native.discoverLan !== "function") return Promise.resolve([]);
    return new Promise((resolve) => {
      let done = false;
      const timer = setTimeout(() => { if (!done) { done = true; resolve([]); } }, 1800);
      window.onNativeDiscoverResult = (jsonStr) => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        try {
          const arr = JSON.parse(jsonStr || "[]");
          if (!Array.isArray(arr)) return resolve([]);
          // Normalize both string ("ip:port") and object ({host, hostname, os}) formats
          resolve(arr.map((item) => typeof item === "string"
            ? { host: item, hostname: item.split(":")[0], os: "Desktop" }
            : item
          ).filter((x) => x && x.host));
        } catch (_) { resolve([]); }
      };
      try { native.discoverLan(8769, 1200); } catch (_) { clearTimeout(timer); resolve([]); }
    });
  }

  function syncDeviceMetadataFromProbe(found) {
    if (!found || !found.device || !found.health) return;
    const dev = found.device;
    const realHostName = cleanDefaultHostname(found.health.hostname || "");
    if (realHostName) dev.defaultName = realHostName;
    dev.name = getDeviceDisplayName(dev);

    if (!dev.builtin) {
      if (found.health.os) dev.os = found.health.os;
      const connectedHost = found.host || found.baseUrl.replace(/^https?:\/\//i, "");
      const port = Number((connectedHost.split(":")[1]) || found.health.port || 8768);
      const extraHosts = [];
      if (Array.isArray(found.health.lan_ips)) {
        found.health.lan_ips.forEach((ip) => {
          if (ip && ip !== "127.0.0.1") extraHosts.push(normalizeHostPort(ip, port));
        });
      }
      if (Array.isArray(found.health.tailscale_ips)) {
        found.health.tailscale_ips.forEach((ip) => {
          if (ip) extraHosts.push(normalizeHostPort(ip, port));
        });
      }
      dev.hosts = sortHostsByPreference(dedupeHosts([connectedHost, ...getDeviceHosts(dev), ...extraHosts], port));
      dev.host = connectedHost;
    }
  }

  function recordPoolOnline(found) {
    if (!found || !found.device) return null;
    syncDeviceMetadataFromProbe(found);
    const prev = state.hostPool.get(found.device.id) || {};
    const entry = {
      online: true,
      device: found.device,
      host: found.host,
      baseUrl: found.baseUrl,
      transportLabel: found.transportLabel,
      health: found.health,
      quotas: prev.quotas || null,
      quotasFetchedAt: prev.quotasFetchedAt || 0,
      checkedAt: Date.now(),
    };
    state.hostPool.set(found.device.id, entry);
    return entry;
  }

  function recordPoolOffline(devId) {
    const prev = state.hostPool.get(devId) || {};
    state.hostPool.set(devId, {
      ...prev,
      online: false,
      checkedAt: Date.now(),
    });
  }

  async function prewarmDeviceQuotas(entry, force) {
    if (!entry || !entry.online || !entry.baseUrl || !entry.device) return;
    if (!force && entry.quotas && (Date.now() - entry.quotasFetchedAt) < 45000) return;
    const res = await nativeRequest("GET", entry.baseUrl + "/api/quotas" + (force ? "?force=1" : ""), "", 12000, entry.device.token || "");
    if (!res.ok) return;
    try {
      const q = JSON.parse(res.body);
      if (q && q.ok) {
        entry.quotas = q;
        entry.quotasFetchedAt = Date.now();
        if (state.tab === "quotas" && isHomeAllDevicesMode()) {
          renderHomeAllDevicesOverview();
        }
      }
    } catch (_) {}
  }

  async function refreshAllHostsPool(prewarmQuotas) {
    if (state.recording) return;
    const list = state.devices.slice();
    if (!list.length) return;
    await Promise.all(list.map(async (dev) => {
      const found = await probeDevice(dev);
      if (found) {
        const entry = recordPoolOnline(found);
        if (dev.id === state.activeDeviceId) {
          state.activeMissCount = 0;
          const wasOffline = !state.activeBaseUrl;
          state.activeBaseUrl = entry.baseUrl;
          state.activeTransport = entry.transportLabel;
          state.health = entry.health;
          state.activeHostLabel = getDeviceDisplayName(dev);
          if (entry.health && Array.isArray(entry.health.agents) && entry.health.agents.length > 0) {
            applyDeviceAgentRoster(dev.id, entry.health.agents);
            renderAgentToggleList();
            renderAgentSwitcher();
          }
          setConnVisual("online", state.activeHostLabel);
          if (wasOffline) {
            hideBanner();
            updateTalkHud();
            updateSettingsMeta();
            fetchSessions(false);
          }
        }
        if (prewarmQuotas && dev.id !== state.activeDeviceId) {
          prewarmDeviceQuotas(entry);
        }
      } else {
        recordPoolOffline(dev.id);
        if (dev.id === state.activeDeviceId && state.activeBaseUrl) {
          state.activeMissCount = (state.activeMissCount || 0) + 1;
          if (state.activeMissCount >= 2) {
            markActiveDeviceOffline(dev);
          }
        }
      }
    }));
    saveDevices();
    renderDeviceList();
    renderHostDropdown();
  }

  function scheduleHostPoolKeepAlive() {
    clearInterval(state.poolTimer);
    state.poolTimer = setInterval(() => {
      if (!state.recording && !state.busy) refreshAllHostsPool(true);
    }, 25000);
  }

  async function switchToDeviceInstant(dev) {
    if (!dev) return false;
    const cached = state.hostPool.get(dev.id);
    if (cached && cached.online && cached.baseUrl && cached.health) {
      // 0ms instant switch from live multi-host pool!
      await applyConnectedResult(
        {
          device: dev,
          host: cached.host,
          baseUrl: cached.baseUrl,
          transportLabel: cached.transportLabel,
          health: cached.health,
        },
        false,
        true
      );
      if (cached.quotas) {
        renderQuotas(cached.quotas);
      }
      // Refresh fresh quotas quietly in background without blocking the instant switch
      fetchQuotas(false);
      // Verify live link quietly in background
      probeDevice(dev).then((fresh) => {
        if (fresh) {
          recordPoolOnline(fresh);
          renderDeviceList();
          renderHostDropdown();
        } else {
          recordPoolOffline(dev.id);
          renderDeviceList();
          renderHostDropdown();
        }
      });
      return true;
    }

    // Not yet online in pool -> immediately isolate UI to target device so previous
    // computer's skin, quotas, and sessions NEVER linger under the new checkmark!
    const label = getDeviceDisplayName(dev);
    state.activeDeviceId = dev.id;
    state.activeHostLabel = label;
    state.quotas = null;
    resetActiveDeviceRuntime(dev.id);
    applyDeviceAppearance(dev);
    saveDevices();
    renderDeviceList();
    renderHostDropdown();
    renderQuotas(null);
    renderActivityView();
    renderAgentSessionsPanel();
    showSnack(`正在连接 ${label}…`);
    const ok = await connectToDevice(dev, true, false);
    if (ok) showSnack(`已切换到 ${getDeviceDisplayName(dev)}（${shortTransportLabel(state.activeTransport)}）`);
    else if (!dev._authFailed) showSnack(`${label} 当前离线，请确认该设备服务端已启动`);
    return ok;
  }

  async function connectToDevice(dev, forceRefresh, skipQuotaFetch) {
    setConnVisual("connecting", t("common.connecting"));
    const found = await probeDevice(dev);
    if (!found) {
      recordPoolOffline(dev.id);
      state.activeDeviceId = dev.id;
      state.activeBaseUrl = "";
      state.activeToken = dev.token || "";
      state.activeTransport = "offline";
      state.activeHostLabel = getDeviceDisplayName(dev);
      state.health = null;
      state.quotas = null;
      resetActiveDeviceRuntime(dev.id);
      applyDeviceAppearance(dev);
      if (dev._authFailed) {
        notifyDeviceAuthExpired(dev);
      } else {
        setConnVisual("offline", `${state.activeHostLabel || t("net.this_pc")} · ${t("common.disconnected")}`);
      }
      renderDeviceList();
      renderHostDropdown();
      renderQuotas(null);
      renderAgentToggleList();
      renderAgentSwitcher();
      renderActivityView();
      renderAgentSessionsPanel();
      updateTalkHud();
      updateSettingsMeta();
      return false;
    }
    await applyConnectedResult(found, forceRefresh, skipQuotaFetch);
    return true;
  }

  async function applyConnectedResult(found, forceRefresh, skipQuotaFetch) {
    recordPoolOnline(found);
    const devId = found.device.id;
    const isSwitchingDevice = devId !== state.activeDeviceId || found.baseUrl !== state.activeBaseUrl;
    state.activeDeviceId = devId;
    state.activeBaseUrl = found.baseUrl;
    state.activeToken = found.device.token || "";
    state.activeTransport = found.transportLabel;
    state.health = found.health;
    state.activeHostLabel = getDeviceDisplayName(found.device);

    if (isSwitchingDevice) {
      resetActiveDeviceRuntime(devId);
      const cachedPool = state.hostPool.get(devId);
      state.quotas = (cachedPool && cachedPool.quotas) || null;
    }

    if (found.health.lan_ips && found.health.lan_ips.length > 0 && !found.baseUrl.includes("127.0.0.1")) {
      prefSet("last_lan_host", found.baseUrl.replace("http://", ""));
    }
    saveDevices();

    applyDeviceAgentRoster(devId, found.health.agents);
    if (found.health.drafts) state.drafts = found.health.drafts;
    if (found.health.history) state.history = found.health.history;
    if (found.health.history_limit) state.historyLimit = Number(found.health.history_limit) || 50;

    hideBanner();
    setConnVisual("online", state.activeHostLabel || found.transportLabel);
    syncZeroDeviceOnboarding();
    applyDeviceAppearance(found.device);
    renderDeviceList();
    renderHostDropdown();
    renderAgentToggleList();
    renderAgentSwitcher();
    renderActivityView();
    renderAgentSessionsPanel();
    renderSelectedSkillsBar();
    renderInteractivePromptCard();
    renderComposerState();
    updateTalkHud();
    renderDrafts();
    updateSettingsMeta();
    fetchSessions(true);
    fetchSkillsForActiveAgent(false);
    if (state.tab === "voice") { fetchInteractivePrompt(); fetchComposerState(true); }
    if (!skipQuotaFetch) await fetchQuotas(!!forceRefresh);
  }

  function shortTransportLabel(label) {
    if (label === "Wi-Fi 局域网" || label === t("net.wifi_lan")) return "Wi-Fi";
    if (label === "USB 直连" || label === t("net.usb_direct")) return "USB";
    return label || t("common.online");
  }

  async function probeActiveUsb() {
    const usbObj = normalizeDevice({
      id: "usb_live",
      name: "USB 直连",
      defaultName: "",
      customName: "",
      host: USB_HOST,
      hosts: [USB_HOST],
      os: "Desktop",
      token: "",
      builtin: true,
    });
    const res = await probeSingleHost(usbObj, USB_HOST);
    if (res) {
      const hname = cleanDefaultHostname(res.health.hostname || "");
      usbObj.defaultName = hname || "USB 直连";
      usbObj.name = usbObj.defaultName;
      usbObj.os = res.health.os || "Desktop";
      state.usbLiveDevice = usbObj;
      return res;
    }
    state.usbLiveDevice = null;
    return null;
  }

  async function connectAndSync(forceRefresh, skipQuotaFetch) {
    setConnVisual("connecting", t("common.connecting"));
    // Probe ALL saved devices concurrently so every online computer is immediately ready in the live pool!
    const allResults = state.devices.length
      ? await Promise.all(state.devices.map(async (dev) => ({ dev, res: await probeDevice(dev) })))
      : [];

    const pinnedDev = state.activeDeviceId
      ? state.devices.find((d) => d.id === state.activeDeviceId) || null
      : null;

    let found = null;
    allResults.forEach(({ dev, res }) => {
      if (res) {
        recordPoolOnline(res);
        if (dev.id === state.activeDeviceId) found = res;
      } else {
        recordPoolOffline(dev.id);
      }
    });

    // Strict device stickiness: if the user already has a selected device and it is offline,
    // NEVER silently hijack/switch them to another online computer!
    if (pinnedDev && !found) {
      applyDeviceAppearance(pinnedDev);
      state.quotas = null;
      renderQuotas(null);
      markActiveDeviceOffline(pinnedDev);
      if (pinnedDev._authFailed) {
        notifyDeviceAuthExpired(pinnedDev);
      } else {
        showBanner(
          `「${getDeviceDisplayName(pinnedDev)}」当前未连接`,
          "请确认该设备服务端已启动，或点击右上角设备名手动切换其他电脑。",
          true
        );
      }
      return false;
    }

    if (!found && !pinnedDev) {
      const firstOnline = allResults.find((item) => item.res !== null);
      if (firstOnline) found = firstOnline.res;
    }

    // Silent USB check: only when no pinned saved device is selected
    if (!found && !pinnedDev) {
      found = await probeActiveUsb();
    }

    // Fallback: UDP LAN auto-discovery (only when no pinned saved device is selected)
    if (!found && !pinnedDev) {
      const discovered = await nativeDiscoverLan();
      for (const item of discovered) {
        const hp = normalizeHostPort(item.host);
        const cleanDiscName = cleanDefaultHostname(item.hostname || hp);
        const probeObj = normalizeDevice({
          id: "dev_" + hp.replace(/[^a-z0-9]/gi, "_"),
          name: cleanDiscName,
          defaultName: cleanDiscName,
          customName: "",
          host: hp,
          hosts: [hp],
          os: item.os || "Desktop",
          token: "",
        });
        found = await probeDevice(probeObj);
        if (found) {
          const existing = state.devices.find((d) => deviceHasHost(d, hp));
          if (existing) {
            found.device = existing;
          } else {
            state.devices.push(probeObj);
            found.device = probeObj;
          }
          break;
        }
      }
    }

    if (!found) {
      state.activeBaseUrl = "";
      state.activeTransport = "offline";
      state.health = null;
      if (!hasAnyPairedDevice()) {
        setConnVisual("idle", t("onboard.pill_unpaired"));
        hideBanner();
        syncZeroDeviceOnboarding();
      } else {
        setConnVisual("offline", `${state.activeHostLabel || t("net.this_pc")} · ${t("common.disconnected")}`);
        showBanner(t("net.offline_banner_title"), t("net.offline_banner_sub"), true);
        syncZeroDeviceOnboarding();
      }
      renderDeviceList();
      renderHostDropdown();
      updateSettingsMeta();
      return false;
    }

    await applyConnectedResult(found, forceRefresh, skipQuotaFetch);
    // Silently pre-warm standby online devices' quotas in background for 0ms switching
    allResults.forEach(({ dev, res }) => {
      if (res && dev.id !== found.device.id) {
        const entry = state.hostPool.get(dev.id);
        if (entry) prewarmDeviceQuotas(entry);
      }
    });
    return true;
  }

  /* ==================== QR PAIRING PARSER & HANDLER ==================== */
  function normalizeOsName(rawOs) {
    const s = String(rawOs || "").trim().toLowerCase();
    if (!s) return "Desktop";
    if (s.includes("mac") || s.includes("darwin") || s.includes("osx")) return "macOS";
    if (s.includes("win")) return "Windows";
    if (s.includes("linux")) return "Linux";
    return String(rawOs).trim();
  }

  function isPlausibleHostname(hostname) {
    if (!hostname || hostname.length > 253) return false;
    if (/^\d{1,3}(\.\d{1,3}){3}$/.test(hostname)) {
      return hostname.split(".").every((part) => Number(part) >= 0 && Number(part) <= 255);
    }
    return /^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$/i.test(hostname);
  }

  function parseQrPairingPayload(rawText) {
    const text = String(rawText || "").trim();
    if (!text) return null;

    if (/^(voport|aipassport):\/\//i.test(text)) {
      const qIdx = text.indexOf("?");
      const queryStr = qIdx >= 0 ? text.slice(qIdx + 1) : "";
      const params = new URLSearchParams(queryStr);
      const portRaw = parseInt(params.get("port") || "8768", 10);
      const port = (Number.isFinite(portRaw) && portRaw > 0 && portRaw <= 65535) ? portRaw : 8768;

      const rawHosts = [];
      const hostsParam = params.get("hosts") || "";
      if (hostsParam) {
        hostsParam.split(",").forEach((item) => {
          const trimmed = item.trim();
          if (trimmed) rawHosts.push(trimmed);
        });
      }
      const singleHost = params.get("host") || "";
      if (singleHost.trim()) rawHosts.push(singleHost.trim());

      const hosts = sortHostsByPreference(
        dedupeHosts(rawHosts, port).filter((hp) => isPlausibleHostname(extractHostname(hp)))
      );
      if (!hosts.length) return null;

      const rawName = (params.get("name") || "").trim();
      const name = rawName || extractHostname(hosts[0]);
      const os = normalizeOsName(params.get("os"));
      const token = params.get("token") || "";
      const pairCode = (params.get("pair_code") || "").trim();
      return { name, os, hosts, token, pairCode, isUri: true };
    }

    // Support Universal Web + App pairing URLs: http(s)://ip:port/m/#pair_code=...&name=...&os=...&hosts=...
    if (/^https?:\/\//i.test(text)) {
      try {
        const u = new URL(text);
        const hostname = u.hostname;
        const portNum = u.port ? parseInt(u.port, 10) : 8768;
        if (isPlausibleHostname(hostname) && Number.isFinite(portNum) && portNum > 0 && portNum <= 65535) {
          const hashStr = (u.hash || "").replace(/^#/, "");
          const hashParams = new URLSearchParams(hashStr);
          const queryParams = u.searchParams;
          const token = hashParams.get("token") || queryParams.get("token") || "";
          const pairCode = (hashParams.get("pair_code") || queryParams.get("pair_code") || "").trim();
          const rawName = (hashParams.get("name") || queryParams.get("name") || "").trim();
          const os = normalizeOsName(hashParams.get("os") || queryParams.get("os"));
          const hostPort = normalizeHostPort(`${hostname}:${portNum}`, 8768);
          const rawHosts = [hostPort];
          const hostsParam = (hashParams.get("hosts") || queryParams.get("hosts") || "").trim();
          if (hostsParam) {
            hostsParam.split(",").forEach((item) => {
              const trimmed = item.trim();
              if (trimmed) rawHosts.push(trimmed);
            });
          }
          const hosts = sortHostsByPreference(
            dedupeHosts(rawHosts, portNum).filter((hp) => isPlausibleHostname(extractHostname(hp)))
          );
          return {
            name: rawName || hostname,
            os,
            hosts: hosts.length ? hosts : [hostPort],
            token,
            pairCode,
            isUri: !!(token || pairCode || rawName || hostsParam || u.pathname.includes("/m")),
          };
        }
      } catch (_) {}
    }

    // Graceful fallback: raw http(s)://ip:port or plain ip:port / ip
    const stripped = text.replace(/^https?:\/\//i, "").split("/")[0].split("?")[0].trim();
    if (!stripped || /\s/.test(stripped)) return null;
    const hostPort = normalizeHostPort(stripped, 8768);
    const hostname = extractHostname(hostPort);
    const portPart = hostPort.includes(":") ? Number(hostPort.split(":")[1]) : 8768;
    if (!isPlausibleHostname(hostname) || !Number.isFinite(portPart) || portPart <= 0 || portPart > 65535) {
      return null;
    }
    return {
      name: hostname,
      os: "Desktop",
      hosts: [hostPort],
      token: "",
      isUri: false,
    };
  }

  function showPairResultModal(dev, connected) {
    const modal = $("pairSuccessModal");
    if (!modal) return;
    const badge = $("pairModalBadge");
    const title = $("pairModalTitle");
    const sub = $("pairModalSubtitle");
    const details = $("pairModalDetails");
    const displayName = getDeviceDisplayName(dev);
    const defaultSub = getDeviceDefaultSub(dev);
    const hosts = getDeviceHosts(dev);
    const activeAddr = connected && state.activeBaseUrl
      ? state.activeBaseUrl.replace(/^https?:\/\//i, "")
      : (hosts[0] || dev.host || "--");
    const extraCount = Math.max(0, hosts.length - 1);

    badge.dataset.ok = connected ? "true" : "false";
    title.textContent = connected ? t("pair.ok_title") : t("pair.saved_title");
    sub.textContent = connected
      ? t("pair.ok_sub")
      : t("pair.saved_sub");

    const rows = [
      [t("pair.row_name"), defaultSub ? `${displayName} (${defaultSub})` : displayName],
      [t("pair.row_os"), dev.os || "Desktop"],
      [t("pair.row_link"), connected ? `${state.activeTransport} · ${activeAddr}` : activeAddr],
    ];
    if (extraCount > 0) rows.push([t("pair.row_backup"), t("pair.row_backup_val", { n: extraCount })]);
    rows.push([t("pair.row_sec"), dev.token ? t("pair.sec_token") : t("pair.sec_lan")]);

    const troubleHtml = !connected ? `
      <div class="pair-trouble-box">
        <div class="pair-trouble-title">${escapeHtml(t("onboard.trouble_title", { host: activeAddr }))}</div>
        <ul class="pair-trouble-list">
          <li>${escapeHtml(t("onboard.trouble_tip1"))}</li>
          <li>${escapeHtml(t("onboard.trouble_tip2"))}</li>
          <li>${escapeHtml(t("onboard.trouble_tip3"))}</li>
        </ul>
      </div>
    ` : "";

    details.innerHTML = rows.map(([k, v]) => `
      <div class="modal-detail-row">
        <span class="modal-detail-k">${escapeHtml(k)}</span>
        <span class="modal-detail-v mono">${escapeHtml(v)}</span>
      </div>
    `).join("") + troubleHtml;

    closeHostDropdown();
    modal.hidden = false;
  }

  function closePairResultModal() {
    const modal = $("pairSuccessModal");
    if (modal) modal.hidden = true;
  }

  function openRenameModal(devId) {
    const dev = state.devices.find((d) => d.id === devId);
    if (!dev) return;
    state.renamingDeviceId = dev.id;
    const defName = dev.defaultName || extractHostname(dev.host) || dev.name;
    $("renameModalDefault").textContent = t("rename.default_host", { name: defName });
    $("renameDeviceInput").value = dev.customName || "";
    $("renameDeviceModal").hidden = false;
    setTimeout(() => { try { $("renameDeviceInput").focus(); } catch (_) {} }, 60);
  }

  function closeRenameModal() {
    state.renamingDeviceId = null;
    if ($("renameDeviceModal")) $("renameDeviceModal").hidden = true;
  }

  function applyRenameDevice(newCustomName) {
    const dev = state.devices.find((d) => d.id === state.renamingDeviceId);
    if (!dev) { closeRenameModal(); return; }
    const trimmed = String(newCustomName || "").trim();
    if (!trimmed || (dev.defaultName && trimmed === dev.defaultName)) {
      dev.customName = "";
    } else {
      dev.customName = trimmed;
    }
    dev.name = getDeviceDisplayName(dev);
    saveDevices();
    if (dev.id === state.activeDeviceId) {
      state.activeHostLabel = dev.name;
      if (state.activeBaseUrl) setConnVisual("online", state.activeHostLabel);
      applyDeviceAppearance(dev);
      updateTalkHud();
      if (state.quotas) {
        $("hostSummary").textContent = `${state.activeHostLabel} · ${state.activeTransport}`;
      }
    }
    renderDeviceList();
    renderHostDropdown();
    closeRenameModal();
    haptic("success");
    showSnack(dev.customName ? `已重命名为：${dev.customName}` : `已恢复默认名称：${dev.name}`);
  }

  function openHostDropdown() {
    renderHostDropdown();
    $("hostDropdown").hidden = false;
    $("dropdownBackdrop").hidden = false;
    $("connPill").setAttribute("aria-expanded", "true");
  }

  function closeHostDropdown() {
    if ($("hostDropdown")) $("hostDropdown").hidden = true;
    if ($("dropdownBackdrop")) $("dropdownBackdrop").hidden = true;
    if ($("connPill")) $("connPill").setAttribute("aria-expanded", "false");
  }

  function toggleHostDropdown() {
    const dd = $("hostDropdown");
    if (!dd) return;
    if (dd.hidden) openHostDropdown();
    else closeHostDropdown();
  }

  function isHomeAllDevicesMode() {
    return getVisibleDevices().length >= 2 && state.homeScope === "all";
  }

  function renderHostDropdown() {
    const listEl = $("hostDropdownList");
    if (!listEl) return;
    const visible = getVisibleDevices();
    if (!visible.length) {
      listEl.innerHTML = `<div class="host-dd-empty">${escapeHtml(t("dd.empty"))}</div>`;
      return;
    }
    const allActive = isHomeAllDevicesMode();
    const onlineCnt = visible.filter((dev) => {
      const pool = state.hostPool.get(dev.id);
      return (dev.id === state.activeDeviceId && !!state.activeBaseUrl) || !!(pool && pool.online);
    }).length;
    const allRowHtml = visible.length >= 2 ? `
      <button class="host-dd-item ${allActive ? "active" : ""}" type="button" role="menuitem" data-dd-scope="all">
        <span class="host-dd-main">
          <span class="host-dd-title">
            <span class="host-dd-name">${escapeHtml(t("home.all_devices_overview"))}</span>
          </span>
          <span class="host-dd-sub"><span class="status-mini-dot ${onlineCnt > 0 ? "online" : ""}" style="display:inline-block;vertical-align:middle;margin-right:5px;"></span>${escapeHtml(t("home.online_count", { online: onlineCnt, total: visible.length }))}</span>
        </span>
        <span class="host-dd-right">
          ${allActive ? `<span class="host-dd-check" aria-hidden="true">✓</span>` : ""}
        </span>
      </button>
      <div class="host-dd-sep" aria-hidden="true"></div>
    ` : "";
    const nextHtml = allRowHtml + visible.map((dev) => {
      const isCurrent = !allActive && dev.id === state.activeDeviceId;
      const pool = state.hostPool.get(dev.id);
      const isOnline = (dev.id === state.activeDeviceId && !!state.activeBaseUrl) || !!(pool && pool.online);
      const transport = dev.id === state.activeDeviceId && state.activeBaseUrl
        ? shortTransportLabel(state.activeTransport)
        : (pool && pool.online ? shortTransportLabel(pool.transportLabel) : "");
      const displayName = getDeviceDisplayName(dev);
      const defaultSub = getDeviceDefaultSub(dev);
      const metaLine = [
        dev.os || "Desktop",
        isOnline
          ? (transport ? `${transport} ${t("common.online")}` : t("common.online"))
          : (dev._authFailed ? t("auth.re_pair_short") : t("common.offline")),
        shortSkinName(dev.skin),
      ].filter(Boolean).join(" · ");
      return `
        <button class="host-dd-item ${isCurrent ? "active" : ""}" type="button" role="menuitem" data-dd-dev="${escapeHtml(dev.id)}">
          <span class="host-dd-main">
            <span class="host-dd-title">
              <span class="host-dd-name">${escapeHtml(displayName)}</span>
              ${defaultSub ? `<span class="device-default-sub">${escapeHtml(defaultSub)}</span>` : ""}
            </span>
            <span class="host-dd-sub"><span class="status-mini-dot ${isOnline ? "online" : ""}" style="display:inline-block;vertical-align:middle;margin-right:5px;"></span>${escapeHtml(metaLine)}</span>
          </span>
          <span class="host-dd-right">
            ${isCurrent ? `<span class="host-dd-check" aria-hidden="true">✓</span>` : ""}
          </span>
        </button>
      `;
    }).join("");
    if (listEl.dataset.lastHtml !== nextHtml) {
      listEl.dataset.lastHtml = nextHtml;
      listEl.innerHTML = nextHtml;
    }
  }

  async function handleQrPairing(rawText) {
    const parsed = parseQrPairingPayload(rawText);
    if (!parsed) {
      showSnack(t("pair.qr_invalid"));
      return;
    }

    const cleanParsedName = cleanDefaultHostname(parsed.name);
    const existing = state.devices.find(
      (d) => !d.builtin && parsed.hosts.some((hp) => deviceHasHost(d, hp))
    );

    let targetDev;
    if (existing) {
      const mergedHosts = sortHostsByPreference(dedupeHosts([...parsed.hosts, ...getDeviceHosts(existing)]));
      existing.hosts = mergedHosts;
      existing.host = mergedHosts[0];
      if (parsed.isUri && cleanParsedName) existing.defaultName = cleanParsedName;
      existing.name = getDeviceDisplayName(existing);
      if (parsed.os && parsed.os !== "Desktop") existing.os = parsed.os;
      if (parsed.isUri && parsed.token) existing.token = parsed.token;
      targetDev = existing;
    } else {
      targetDev = normalizeDevice({
        id: "dev_" + Date.now(),
        name: cleanParsedName,
        defaultName: cleanParsedName,
        customName: "",
        host: parsed.hosts[0],
        hosts: parsed.hosts,
        os: parsed.os,
        token: parsed.token || "",
      });
      state.devices.push(targetDev);
    }

    state.activeDeviceId = targetDev.id;
    saveDevices();
    if ($("addDeviceForm")) $("addDeviceForm").hidden = true;
    renderDeviceList();
    renderHostDropdown();
    showSnack(`正在连接：${getDeviceDisplayName(targetDev)}…`);

    // Exchange one-time pair_code for this device's independent token
    if (parsed.pairCode) {
      let exchanged = null;
      const exBody = JSON.stringify({
        pair_code: parsed.pairCode,
        client_id: getWebClientId(),
        client_name: getWebClientName(),
        client_version: getWebClientVersion(),
      });
      for (const hp of getDeviceHosts(targetDev)) {
        try {
          const r = await nativeRequest("POST", `http://${hp}/api/pair-exchange`, exBody, 3500, "");
          let d = null;
          try { d = r && r.body ? JSON.parse(r.body) : null; } catch (_) {}
          if (r && r.ok && d && d.ok && d.device_token) {
            exchanged = d;
            break;
          }
          if (d && d.error_code === "cross_origin_blocked") {
            showSnack(t("pair.cross_origin_hint"), 5200);
            showPairResultModal(targetDev, false);
            return;
          }
          if (d && d.error_code === "pair_code_invalid") {
            showSnack(t("pair.code_expired"), 4500);
            showPairResultModal(targetDev, false);
            return;
          }
        } catch (_) {}
      }
      if (exchanged && exchanged.device_token) {
        targetDev.token = exchanged.device_token;
        saveDevices();
      } else {
        showSnack(t("pair.code_expired"), 4500);
        showPairResultModal(targetDev, false);
        return;
      }
    } else {
      try {
        await Promise.allSettled(
          getDeviceHosts(targetDev).map((hp) =>
            nativeRequest("POST", `http://${hp}/api/pair-ack`, "{}", 2200, targetDev.token || "")
          )
        );
      } catch (_) {}
    }

    const ok = await connectToDevice(targetDev, true, false);
    if (ok) haptic("success");
    showPairResultModal(targetDev, ok);
  }

  window.onNativeQrResult = (jsonStr) => {
    let rawText = "";
    try {
      const obj = JSON.parse(jsonStr || "{}");
      rawText = typeof obj === "string" ? obj : (obj.text || "");
    } catch (_) {
      rawText = String(jsonStr || "");
    }
    handleQrPairing(rawText);
  };

  window.onNativeQrError = (msg) => {
    showSnack(msg || "无法启动相机扫码");
  };

  const BOOT_MIN_CYCLE_MS = 1780; // Climax frame: 5 bars at peak height + airplane launching up-right
  const BOOT_MAX_WAIT_MS = 4600;  // Soft cap so offline hosts never trap the user on splash
  const _bootStartedAt = performance.now();
  let _bootDataReady = false;
  let _bootOverlayDismissed = false;
  let _bootDismissTimer = null;

  function _performDismissBootOverlay() {
    if (_bootOverlayDismissed) return;
    _bootOverlayDismissed = true;
    if (_bootDismissTimer) { clearTimeout(_bootDismissTimer); _bootDismissTimer = null; }
    document.body.classList.remove("vp-boot-active");
    syncThemeColorMeta();
    const ov = $("vpBootOverlay");
    if (!ov) return;
    ov.classList.add("is-hidden");
    setTimeout(() => {
      ov.hidden = true;
      syncThemeColorMeta();
    }, 600);
  }

  function dismissBootOverlay(forceNow = false) {
    if (_bootOverlayDismissed) return;
    const elapsed = performance.now() - _bootStartedAt;
    if (forceNow) {
      _performDismissBootOverlay();
      return;
    }
    _bootDataReady = true;
    const remaining = Math.max(0, BOOT_MIN_CYCLE_MS - elapsed);
    if (remaining <= 16) {
      _performDismissBootOverlay();
    } else if (!_bootDismissTimer) {
      _bootDismissTimer = setTimeout(_performDismissBootOverlay, remaining);
    }
  }

  function syncHomeConnPill() {
    if (!$("connPill") || !$("connLabel")) return;
    if (state.tab === "quotas" && isHomeAllDevicesMode()) {
      const visible = getVisibleDevices();
      const onlineCnt = visible.filter((dev) => {
        const pool = state.hostPool.get(dev.id);
        return (dev.id === state.activeDeviceId && !!state.activeBaseUrl) || !!(pool && pool.online);
      }).length;
      const mode = onlineCnt === 0 ? "offline" : "online";
      $("connPill").dataset.state = mode;
      $("connLabel").textContent = `${t("home.all_devices")} (${visible.length})`;
      return;
    }
    if (state.activeBaseUrl && state.activeHostLabel) {
      $("connPill").dataset.state = "online";
      $("connLabel").textContent = state.activeHostLabel;
    }
  }

  function setConnVisual(mode, label) {
    if (state.tab === "quotas" && isHomeAllDevicesMode() && mode !== "idle") {
      syncHomeConnPill();
    } else {
      $("connPill").dataset.state = mode;
      $("connLabel").textContent = label;
    }
    if (!_bootOverlayDismissed && mode !== "connecting" && mode !== "online") {
      dismissBootOverlay(false);
    }
  }

  function showBanner(title, desc, isError) {
    const b = $("errorBanner");
    b.dataset.tone = isError ? "error" : "warn";
    $("bannerTitle").textContent = title;
    $("bannerDesc").textContent = desc;
    b.classList.add("show");
  }

  function hideBanner() { $("errorBanner").classList.remove("show"); }

  function formatAsrStatus(health) {
    if (!health) return "--";
    if (health.asr_ready) return health.asr_engine || t("asr.ready");
    if (health.lightweight_mode || health.model_ready === false) {
      return t("asr.not_downloaded");
    }
    if (health.asr_error) return "模型加载失败：" + health.asr_error;
    return t("asr.warming");
  }

  function updateSettingsMeta() {
    $("sheetTransport").textContent = state.activeBaseUrl
      ? state.activeTransport + " (" + state.activeBaseUrl.replace("http://", "") + ")"
      : "未连接";
    $("sheetHost").textContent = state.health
      ? `${state.health.hostname} (${state.health.os || "Desktop"})${state.health.version ? " · v" + state.health.version : ""}`
      : "--";
    $("sheetAsr").textContent = formatAsrStatus(state.health);
    $("sheetPerm").textContent = state.health ? (state.health.accessibility_granted ? t("common.authorized") : t("common.unauthorized")) : "--";
    updateSettingsSummaries();
  }

  function updateSettingsSummaries() {
    const langMap = { auto: t("lang.follow_system"), en: "English", "zh-CN": "简体中文", "zh-TW": "繁體中文", ja: "日本語", ko: "한국어", es: "Español" };
    const scaleVal = Number(state.readScale || 1);
    const scaleLabel = scaleVal <= 0.95 ? t("set.scale_sm") : scaleVal >= 1.25 ? t("set.scale_xl") : scaleVal >= 1.1 ? t("set.scale_lg") : t("set.scale_md");
    const langVal = (window.VoPortI18n && typeof window.VoPortI18n.getLocaleChoice === "function") ? window.VoPortI18n.getLocaleChoice() : "auto";
    if ($("sumSetDisplay")) {
      $("sumSetDisplay").textContent = `${langMap[langVal] || langVal} · ${scaleLabel}`;
    }
    if ($("sumSetInput")) {
      $("sumSetInput").textContent = state.inputMode === "compact" ? t("set.input_mode_compact") : t("set.input_mode_immersive");
    }
    if ($("sumSetAlerts")) {
      const notifyMap = { all: t("set.notify_all"), start: t("set.notify_start"), finish: t("set.notify_finish"), off: t("set.notify_off") };
      const packMap = { arcade: "8-Bit", zen: "Zen", cockpit: "HUD" };
      const nLbl = notifyMap[state.notifyMode || "finish"] || t("set.notify_finish");
      const sLbl = state.soundEnabled ? (packMap[state.soundPack || "arcade"] || "8-Bit") : t("set.sound_muted");
      $("sumSetAlerts").textContent = `${nLbl} · ${sLbl}`;
    }
    if ($("sumSetGeneral")) {
      const toMode = state.screenTimeoutMode || "system";
      const toLbl = toMode === "never"
        ? t("set.timeout_never")
        : toMode === "custom"
          ? t("set.timeout_min_short", { m: state.screenTimeoutMinutes || 5 })
          : t("set.timeout_system");
      const refSec = Number(state.refreshSec ?? 300);
      const refLbl = refSec === 300 ? t("set.refresh_5m") : refSec === 900 ? t("set.refresh_15m") : refSec > 0 ? `${refSec}s` : t("set.refresh_manual");
      $("sumSetGeneral").textContent = `${toLbl} · ${refLbl}`;
    }
  }

  /* ==================== DEVICE MANAGER & AGENT MANAGER RENDERERS ==================== */
  function renderDeviceList() {
    const container = $("deviceList");
    if (!container) return;
    return preserveMainScroll(() => {
    const visible = getVisibleDevices();
    if (!visible.length) {
      container.innerHTML = `<div class="device-empty-state">${t("settings.no_devices")}</div>`;
      syncZeroDeviceOnboarding();
      return;
    }
    container.innerHTML = visible.map((dev) => {
      const isCurrent = dev.id === state.activeDeviceId;
      const pool = state.hostPool.get(dev.id);
      const isOnline = (isCurrent && !!state.activeBaseUrl) || !!(pool && pool.online);
      const transport = isCurrent && state.activeBaseUrl
        ? shortTransportLabel(state.activeTransport)
        : (pool && pool.online ? shortTransportLabel(pool.transportLabel) : "");
      const statusMeta = [
        dev.os || "Desktop",
        isOnline ? `${transport} ${t("common.online")}` : t("common.offline"),
        shortSkinName(dev.skin),
        dev.token ? (String(dev.host || "").startsWith("https://") ? t("common.encrypted") : t("auth.token_set")) : "",
      ].filter(Boolean).join(" · ");

      const displayName = getDeviceDisplayName(dev);
      const defaultSub = getDeviceDefaultSub(dev);
      const dragHandle = visible.length > 1
        ? `<span class="device-drag-handle" data-drag-dev="${escapeHtml(dev.id)}" title="按住上下拖拽排序" aria-label="拖拽排序"><svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><circle cx="5.5" cy="3.5" r="1.2"/><circle cx="10.5" cy="3.5" r="1.2"/><circle cx="5.5" cy="8" r="1.2"/><circle cx="10.5" cy="8" r="1.2"/><circle cx="5.5" cy="12.5" r="1.2"/><circle cx="10.5" cy="12.5" r="1.2"/></svg></span>`
        : "";
      return `
        <div class="device-row ${isCurrent ? "active" : ""}" data-dev-row-id="${escapeHtml(dev.id)}">
          ${dragHandle}
          <button class="device-main" type="button" data-select-dev="${escapeHtml(dev.id)}">
            <span class="device-head-line">
              <span class="device-name-line">
                <span class="device-name">${escapeHtml(displayName)}</span>
                ${defaultSub ? `<span class="device-default-sub">${escapeHtml(defaultSub)}</span>` : ""}
              </span>
              ${isCurrent ? `<span class="device-active-tag">${isOnline ? t("common.active_host") : t("common.selected")}</span>` : ""}
            </span>
            <span class="device-host">
              <span class="status-mini-dot ${isOnline ? "online" : ""}" aria-hidden="true"></span>
              <span>${escapeHtml(statusMeta)}</span>
            </span>
          </button>
          <div class="device-actions">
            <button class="device-config-btn" type="button" data-config-dev="${escapeHtml(dev.id)}" aria-label="${escapeHtml(t("set.dev_config_btn"))}">${escapeHtml(t("set.dev_config_btn"))}</button>
          </div>
        </div>
      `;
    }).join("");

    container.querySelectorAll("[data-select-dev]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const dev = getVisibleDevices().find((d) => d.id === btn.dataset.selectDev);
        if (!dev) return;
        haptic("click");
        if (dev.id === state.activeDeviceId && state.activeBaseUrl) return;
        await switchToDeviceInstant(dev);
      });
    });

    container.querySelectorAll("[data-config-dev]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const dev = getVisibleDevices().find((d) => d.id === btn.dataset.configDev);
        if (!dev) return;
        haptic("click");
        if (dev.id !== state.activeDeviceId) {
          await switchToDeviceInstant(dev);
        }
        openSettingsDetail("devices", true);
      });
    });

    // Drag-to-reorder computers via the 6-dot handle (works on touch & mouse)
    container.querySelectorAll("[data-drag-dev]").forEach((handle) => {
      handle.addEventListener("pointerdown", (e) => {
        const row = handle.closest(".device-row");
        if (!row) return;
        e.preventDefault();
        haptic("click");
        try { handle.setPointerCapture(e.pointerId); } catch (_) {}
        const startY = e.clientY;
        let lastY = startY;
        let moved = false;
        row.classList.add("is-dragging");

        const onMove = (ev) => {
          const dy = ev.clientY - lastY;
          if (Math.abs(ev.clientY - startY) > 4) moved = true;
          row.style.transform = `translateY(${dy}px)`;
          const siblings = Array.from(container.querySelectorAll(".device-row")).filter((el) => el !== row);
          for (const sib of siblings) {
            const rect = sib.getBoundingClientRect();
            const mid = rect.top + rect.height / 2;
            const rowIdx = Array.from(container.children).indexOf(row);
            const sibIdx = Array.from(container.children).indexOf(sib);
            if (ev.clientY < mid && rowIdx > sibIdx) {
              container.insertBefore(row, sib);
              lastY = ev.clientY;
              row.style.transform = "";
              haptic("click");
              break;
            } else if (ev.clientY > mid && rowIdx < sibIdx) {
              container.insertBefore(row, sib.nextSibling);
              lastY = ev.clientY;
              row.style.transform = "";
              haptic("click");
              break;
            }
          }
        };

        const onEnd = () => {
          handle.removeEventListener("pointermove", onMove);
          handle.removeEventListener("pointerup", onEnd);
          handle.removeEventListener("pointercancel", onEnd);
          row.classList.remove("is-dragging");
          row.style.transform = "";
          if (!moved) return;
          const orderedIds = Array.from(container.querySelectorAll("[data-dev-row-id]")).map((el) => el.dataset.devRowId);
          const byId = new Map(state.devices.map((d) => [d.id, d]));
          const reordered = [];
          orderedIds.forEach((id) => {
            if (byId.has(id)) { reordered.push(byId.get(id)); byId.delete(id); }
          });
          byId.forEach((d) => reordered.push(d));
          state.devices = reordered;
          saveDevices();
          haptic("success");
          renderHostDropdown();
          renderActivityView();
        };

        handle.addEventListener("pointermove", onMove);
        handle.addEventListener("pointerup", onEnd);
        handle.addEventListener("pointercancel", onEnd);
      });
    });
    });
  }

  function openDeleteDeviceConfirm(devId) {
    const dev = state.devices.find((d) => d.id === devId);
    if (!dev || dev.builtin) return;
    state.deletingDeviceId = dev.id;
    const name = getDeviceDisplayName(dev);
    if ($("confirmDelDesc")) {
      $("confirmDelDesc").textContent = t("set.confirm_del_desc", { name });
    }
    if ($("confirmDeleteDeviceModal")) $("confirmDeleteDeviceModal").hidden = false;
  }

  function closeDeleteDeviceConfirm() {
    state.deletingDeviceId = null;
    if ($("confirmDeleteDeviceModal")) $("confirmDeleteDeviceModal").hidden = true;
  }

  function confirmDeleteDevice() {
    const id = state.deletingDeviceId;
    closeDeleteDeviceConfirm();
    if (!id) return;
    const wasActive = state.activeDeviceId === id;
    state.devices = state.devices.filter((d) => d.id !== id);
    state.hostPool.delete(id);
    if (wasActive) {
      state.activeDeviceId = state.devices[0] ? state.devices[0].id : "";
      state.activeBaseUrl = "";
      state.activeToken = "";
      state.activeTransport = "";
      state.activeHostLabel = "";
      hideBanner();
    }
    saveDevices();
    renderDeviceList();
    renderHostDropdown();
    closeSettingsDetail();
    showSnack(t("set.device_removed"));
    if (wasActive) {
      const nextDev = getActiveDevice();
      if (nextDev) {
        applyDeviceAppearance(nextDev);
        setConnVisual("connecting", getDeviceDisplayName(nextDev));
        connectAndSync(false);
      } else {
        setConnVisual("idle", t("onboard.pill_unpaired"));
        if (typeof renderOnboardingState === "function") renderOnboardingState();
      }
    }
  }

  function renderAgentToggleList() {
    const container = $("agentToggleList");
    if (!container) return;
    const badge = $("agentEnabledBadge");
    if (badge) {
      badge.textContent = t("roster.enabled_badge", { on: state.enabledAgents.length, total: state.agentsCatalog.length });
    }
    const subEl = $("agentRosterSub");
    if (subEl) {
      const devLabel = state.activeHostLabel || getDeviceDisplayName(getActiveDevice());
      subEl.textContent = devLabel
        ? t("roster.host_hint", { dev: devLabel })
        : t("roster.default_hint");
    }
    return preserveMainScroll(() => {
    const sorted = state.agentsCatalog.slice().sort((a, b) => Number(!!b.installed) - Number(!!a.installed));
    container.innerHTML = sorted.map((ag) => {
      const enabled = state.enabledAgents.includes(ag.id);
      const subText = ag.installed
        ? (ag.has_quota ? t("roster.installed_quota") : t("roster.installed"))
        : t("roster.not_installed", { vendor: ag.vendor || "" });
      return `
        <button type="button" class="agent-toggle-item ${enabled ? "enabled" : ""}" data-toggle-agent="${escapeHtml(ag.id)}">
          <span class="agent-toggle-left">
            ${iconHtml(ag.icon, ag.name)}
            <span class="agent-toggle-meta">
              <span class="agent-toggle-name">${escapeHtml(ag.name)}</span>
              <span class="agent-toggle-sub ${ag.installed ? "installed" : ""}">${escapeHtml(subText)}</span>
            </span>
          </span>
          <span class="agent-check-dot" aria-hidden="true">${enabled ? "✓" : ""}</span>
        </button>
      `;
    }).join("");

    container.querySelectorAll("[data-toggle-agent]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.toggleAgent;
        haptic("click");
        if (state.enabledAgents.includes(id)) {
          if (state.enabledAgents.length <= 1) {
            showSnack(t("roster.keep_one"));
            return;
          }
          state.enabledAgents = state.enabledAgents.filter((x) => x !== id);
          if (state.agent === id) {
            saveSelectedAgent(state.enabledAgents[0]);
          }
        } else {
          state.enabledAgents.push(id);
        }
        saveEnabledAgents();
        renderAgentToggleList();
        renderAgentSwitcher();
        updateTalkHud();
        renderAgentSessionsPanel();
        if (state.quotas) renderQuotas(state.quotas);
      });
    });
    });
  }

  function renderAgentSwitcher() {
    const sw = $("agentSwitcher");
    if (!sw) return;
    const list = getEnabledAgentObjects();
    if (!list.some((a) => a.id === state.agent)) {
      saveSelectedAgent(list[0].id);
    }
    const byAgent = (state.sessionsData && state.sessionsData.summary && state.sessionsData.summary.by_agent) || {};
    const allSessions = (state.sessionsData && Array.isArray(state.sessionsData.sessions)) ? state.sessionsData.sessions : [];
    sw.innerHTML = list.map((ag) => {
      const active = ag.id === state.agent;
      const stats = byAgent[ag.id] || {};
      const hasUnread = allSessions.some((s) => s.agent === ag.id && isSessionUnread(s));
      const liveState = stats.waiting > 0 ? "wait" : (stats.running > 0 ? "run" : (hasUnread ? "unread" : ""));
      return `
        <button class="rail-agent-btn ${active ? "active" : ""}" type="button" role="tab" aria-selected="${active}" aria-label="${escapeHtml(ag.name)}" title="${escapeHtml(ag.name)}" data-agent="${escapeHtml(ag.id)}">
          <span class="rail-indicator" aria-hidden="true"></span>
          <span class="rail-avatar">
            ${iconHtml(ag.icon, "")}
            ${liveState ? `<span class="rail-live-dot" data-state="${liveState}" aria-hidden="true"></span>` : ""}
          </span>
        </button>
      `;
    }).join("");

    sw.querySelectorAll("[data-agent]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        if (sw._suppressClickUntil && Date.now() < sw._suppressClickUntil) {
          e.preventDefault();
          e.stopPropagation();
          return;
        }
        haptic("click");
        saveSelectedAgent(btn.dataset.agent);
        renderAgentSwitcher();
        updateTalkHud();
        renderAgentSessionsPanel();
      });
    });

    if (!sw._dragReorderBound) {
      sw._dragReorderBound = true;
      let pressTimer = null;
      let dragging = false;
      let dragBtn = null;
      let startX = 0;
      let startY = 0;
      let movedDuringDrag = false;
      let activeTouchId = null;

      const clearPressTimer = () => {
        if (pressTimer) {
          clearTimeout(pressTimer);
          pressTimer = null;
        }
      };

      const finishDrag = () => {
        clearPressTimer();
        activeTouchId = null;
        if (!dragging) {
          dragBtn = null;
          return;
        }
        dragging = false;
        sw.classList.remove("is-reordering");
        if (dragBtn) dragBtn.classList.remove("is-dragging");
        dragBtn = null;
        sw._suppressClickUntil = Date.now() + 320;
        const newOrder = Array.from(sw.querySelectorAll("[data-agent]"))
          .map((el) => el.dataset.agent)
          .filter(Boolean);
        if (newOrder.length && movedDuringDrag) {
          const prev = state.enabledAgents.join(",");
          if (newOrder.join(",") !== prev) {
            state.enabledAgents = newOrder;
            saveEnabledAgents();
            renderAgentToggleList();
            if (state.quotas) renderQuotas(state.quotas);
            showSnack("已保存 Agent 排序");
          }
        }
        movedDuringDrag = false;
      };

      const onPressStart = (clientX, clientY, target, touchId) => {
        const btn = target && target.closest ? target.closest(".rail-agent-btn[data-agent]") : null;
        if (!btn || !sw.contains(btn)) return;
        clearPressTimer();
        dragBtn = btn;
        startX = clientX;
        startY = clientY;
        movedDuringDrag = false;
        activeTouchId = touchId ?? null;
        // Use 260ms so Web browsers (iOS Safari / Android Chrome) enter drag before native ~400ms callout menu
        pressTimer = setTimeout(() => {
          pressTimer = null;
          if (!dragBtn || !sw.contains(dragBtn)) return;
          dragging = true;
          dragBtn.classList.add("is-dragging");
          sw.classList.add("is-reordering");
          haptic("click");
          showSnack("上下拖动调整顺序，松手保存");
        }, 260);
      };

      const onPressMove = (clientX, clientY, ev) => {
        if (!dragBtn) return;
        if (!dragging) {
          if (Math.abs(clientY - startY) > 12 || Math.abs(clientX - startX) > 12) {
            clearPressTimer();
            dragBtn = null;
            activeTouchId = null;
          }
          return;
        }
        if (ev && ev.cancelable) ev.preventDefault();
        // Auto-scroll rail slightly when dragging near top/bottom edges
        const swRect = sw.getBoundingClientRect();
        if (clientY < swRect.top + 36) {
          sw.scrollTop = Math.max(0, sw.scrollTop - 10);
        } else if (clientY > swRect.bottom - 36) {
          sw.scrollTop += 10;
        }
        const siblings = Array.from(sw.querySelectorAll(".rail-agent-btn[data-agent]"));
        const idx = siblings.indexOf(dragBtn);
        if (idx < 0) return;
        if (idx > 0) {
          const prev = siblings[idx - 1];
          const pr = prev.getBoundingClientRect();
          if (clientY < pr.top + pr.height * 0.55) {
            sw.insertBefore(dragBtn, prev);
            movedDuringDrag = true;
            haptic("click");
            return;
          }
        }
        if (idx + 1 < siblings.length) {
          const next = siblings[idx + 1];
          const nr = next.getBoundingClientRect();
          if (clientY > nr.top + nr.height * 0.45) {
            sw.insertBefore(next, dragBtn);
            movedDuringDrag = true;
            haptic("click");
          }
        }
      };

      // Suppress mobile/desktop browser long-press context menu and native HTML5 image dragging on rail icons
      sw.addEventListener("contextmenu", (e) => {
        if (e.target && e.target.closest && e.target.closest(".rail-agent-btn[data-agent]")) {
          e.preventDefault();
        }
      });
      sw.addEventListener("dragstart", (e) => {
        if (e.target && e.target.closest && e.target.closest(".rail-agent-btn[data-agent]")) {
          e.preventDefault();
        }
      });

      const findActiveTouch = (touches) => {
        if (!touches || !touches.length) return null;
        if (activeTouchId !== null) {
          for (let i = 0; i < touches.length; i += 1) {
            if (touches[i].identifier === activeTouchId) return touches[i];
          }
        }
        return touches[0];
      };

      sw.addEventListener("touchstart", (e) => {
        if (e.touches && e.touches.length === 1) {
          const t0 = e.touches[0];
          onPressStart(t0.clientX, t0.clientY, e.target, t0.identifier);
        }
      }, { passive: true });
      // Bind touchmove/end/cancel on window so DOM insertBefore() never drops the active touch stream in Safari/Chrome
      window.addEventListener("touchmove", (e) => {
        if (!dragBtn) return;
        const t0 = findActiveTouch(e.touches);
        if (t0) onPressMove(t0.clientX, t0.clientY, e);
      }, { passive: false });
      window.addEventListener("touchend", () => {
        if (dragBtn || dragging) finishDrag();
      }, { passive: true });
      window.addEventListener("touchcancel", () => {
        if (dragBtn || dragging) finishDrag();
      }, { passive: true });

      sw.addEventListener("mousedown", (e) => {
        if (e.button !== 0) return;
        if (e.target && e.target.closest && e.target.closest(".rail-agent-btn[data-agent]")) {
          e.preventDefault();
        }
        onPressStart(e.clientX, e.clientY, e.target, null);
      });
      window.addEventListener("mousemove", (e) => {
        if (dragBtn) onPressMove(e.clientX, e.clientY, e);
      });
      window.addEventListener("mouseup", () => {
        if (dragBtn || dragging) finishDrag();
      });
    }
  }

  /* ==================== MULTI-LAYOUT QUOTA RENDERERS ==================== */
  function levelForPct(pct) {
    if (pct === null || pct === undefined || Number.isNaN(pct)) return "ok";
    if (pct <= 15) return "crit";
    if (pct <= 35) return "warn";
    return "ok";
  }

  function formatCountdown(resetEpoch) {
    if (!resetEpoch) return "";
    const diff = Math.floor(resetEpoch - Date.now() / 1000);
    if (diff <= 0) return t("time.resetting_soon");
    const d = Math.floor(diff / 86400);
    const h = Math.floor((diff % 86400) / 3600);
    const m = Math.floor((diff % 3600) / 60);
    if (d > 0) return t("time.cd_dh", { d, h });
    if (h > 0) return t("time.cd_hm", { h, m });
    return t("time.cd_m", { m: Math.max(1, m) });
  }

  function formatPctNum(val) {
    if (val === null || val === undefined || Number.isNaN(val)) return "--";
    const rounded = Math.round(val * 10) / 10;
    return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
  }

  function formatCredits(cx) {
    const cr = (cx && cx.credits) || {};
    if (cr.unlimited) return t("quota.unlimited");
    if (typeof cr.balance === "number" && !Number.isNaN(cr.balance)) {
      return cr.balance.toLocaleString("en-US", { maximumFractionDigits: 2 });
    }
    return (cx && cx.ok === false) ? "--" : "0";
  }

  function normalizeCreditQuotaObj(q) {
    if (!q || typeof q.credits !== "number" || !Number.isFinite(q.credits)) return null;
    const total = (typeof q.credits_total === "number" && Number.isFinite(q.credits_total) && q.credits_total > 0)
      ? q.credits_total
      : null;
    const currency = String(q.currency || "").toUpperCase();
    const symbol = String(q.currency_symbol || "");
    const isCurrency = Boolean(currency && symbol);
    const text = isCurrency
      ? q.credits.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : q.credits.toLocaleString("en-US", { maximumFractionDigits: 2 });
    const totalText = total ? total.toLocaleString("en-US", { maximumFractionDigits: 2 }) : "";
    const pct = (typeof q.remaining_pct === "number" && Number.isFinite(q.remaining_pct))
      ? Math.max(0, Math.min(100, q.remaining_pct))
      : (total ? Math.max(0, Math.min(100, Math.round((q.credits / total) * 1000) / 10)) : null);
    const displayVal = isCurrency ? `${symbol}${text}` : `${text} ${t("quota.credits_unit")}`;
    const shortNum = isCurrency ? `${symbol}${text}` : text;
    const unitBadge = isCurrency ? currency : t("quota.credits_unit");
    const chips = [];
    let balLine = isCurrency ? t("quota.wallet_balance", { cur: currency }) : t("quota.credits_unit");
    if (isCurrency) {
      const topup = typeof q.topped_up_balance === "number" ? q.topped_up_balance : null;
      const granted = typeof q.granted_balance === "number" ? q.granted_balance : null;
      if (topup !== null) chips.push(t("quota.wallet_topup", { val: `${symbol}${topup.toFixed(2)}` }));
      if (granted !== null && granted > 0) chips.push(t("quota.wallet_bonus", { val: `${symbol}${granted.toFixed(2)}` }));
      if (chips.length) balLine = chips.join(" · ");
    }
    const balanceLevel = q.credits <= 0 ? "crit" : "ok";
    const statusLabel = balanceLevel === "crit" ? t("quota.wallet_empty") : t("quota.wallet_ready");
    return {
      credits: q.credits,
      text,
      shortNum,
      total,
      totalText,
      currency,
      symbol,
      isCurrency,
      displayVal,
      unitBadge,
      chips,
      balLine,
      balanceLevel,
      statusLabel,
      unitLabel: isCurrency ? t("quota.wallet_balance", { cur: currency }) : t("quota.credits_unit"),
      plan: localizePlanLabel(q.plan),
      stale: !!q.stale,
      pct,
    };
  }

  function localizePlanLabel(raw) {
    const s = String(raw || "").trim();
    if (!s) return "";
    const replacements = [
      ["按量付费", t("plan.payg")],
      ["按量付費", t("plan.payg")],
      ["体验版", t("plan.trial")],
      ["體驗版", t("plan.trial")],
      ["免费版", t("plan.free")],
      ["免費版", t("plan.free")],
      ["专业版", t("plan.pro")],
      ["專業版", t("plan.pro")],
      ["个人版", t("plan.personal")],
      ["個人版", t("plan.personal")],
      ["标准版", t("plan.standard")],
      ["標準版", t("plan.standard")],
      ["团队版", t("plan.team")],
      ["團隊版", t("plan.team")],
      ["企业版", t("plan.enterprise")],
      ["企業版", t("plan.enterprise")],
      ["旗舰版", t("plan.ultimate")],
      ["旗艦版", t("plan.ultimate")],
    ];
    let out = s;
    for (const [src, dst] of replacements) {
      if (out.includes(src)) out = out.split(src).join(dst);
    }
    return out;
  }

  function walletSublineText(info) {
    const base = info.chips && info.chips.length ? info.chips.join(" · ") : info.balLine;
    const parts = [];
    if (info.stale) parts.push(t("quota.cached"));
    if (info.plan) parts.push(info.plan);
    if (base && base !== info.displayVal) parts.push(base);
    else if (!parts.length) parts.push(info.unitLabel);
    return parts.join(" · ");
  }

  function creditQuotaInfo(agentId, data) {
    return normalizeCreditQuotaObj((data && data[agentId]) || null);
  }

  function workBuddyCreditInfo(data) {
    return creditQuotaInfo("workbuddy", data);
  }

  function getHeroCreditAgents(data) {
    const builtIn = getEnabledAgentObjects()
      .filter((a) => a.id === "workbuddy" || a.id === "workbuddy-ai" || a.id === "dsh")
      .map((ag) => ({ ag, info: creditQuotaInfo(ag.id, data) }))
      .filter((x) => !!x.info);
    const customList = Array.isArray(data && data.custom_quotas) ? data.custom_quotas : [];
    const extras = customList
      .map((item) => {
        const info = normalizeCreditQuotaObj(item);
        if (!info) return null;
        const tpl = String(item.template || "custom").toLowerCase();
        const ag = {
          id: String(item.agent_id || state.agent || "codex"),
          name: String(item.name || item.template || "自定义余额"),
          icon: tpl === "deepseek" ? "deepseek" : "terminal",
          isCustomQuota: true,
        };
        return { ag, info };
      })
      .filter(Boolean);
    return builtIn.concat(extras);
  }

  function agentCreditLabel(ag, data) {
    if (!ag || (ag.id !== "workbuddy" && ag.id !== "workbuddy-ai" && ag.id !== "dsh")) return "";
    const c = creditQuotaInfo(ag.id, data);
    if (!c) return "";
    return `${c.displayVal}${c.plan ? " · " + c.plan : ""}${c.stale ? " · " + t("quota.cached") : ""}`;
  }

  function chatIconSvg() {
    return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>`;
  }

  function hasCodexLiveQuota(data) {
    const cx = data && data.codex;
    return !!(cx && Array.isArray(cx.windows) && cx.windows.length > 0);
  }

  function hasAgLiveQuota(data) {
    const ag = data && data.antigravity;
    return !!(ag && Array.isArray(ag.groups) && ag.groups.length > 0);
  }

  function renderExtraAgentsHtml(data) {
    const heroCreditIds = new Set(getHeroCreditAgents(data).map((x) => x.ag.id));
    const hasCxHero = hasCodexLiveQuota(data);
    const hasAgHero = hasAgLiveQuota(data);
    const extras = getEnabledAgentObjects().filter(
      (a) => !(a.id === "codex" && hasCxHero) && !(a.id === "antigravity" && hasAgHero) && !heroCreditIds.has(a.id)
    );
    if (!extras.length) return "";
    return `
      <div class="extra-agents-section">
        <span class="extra-agents-title">${escapeHtml(t("home.extra_agents_title"))}</span>
        <div class="extra-agents-grid">
          ${extras.map((ag) => {
            const stateHtml = ag.installed ? t("quota.local_ready") : t("quota.tap_to_input");
            return `
            <button class="extra-agent-btn" type="button" data-talk-agent="${escapeHtml(ag.id)}">
              <span class="extra-agent-left">
                ${iconHtml(ag.icon, ag.name)}
                <span class="agent-toggle-meta">
                  <span class="extra-agent-name">${escapeHtml(ag.name)}</span>
                  <span class="extra-agent-state ${ag.installed ? "ready" : ""}">${stateHtml}</span>
                </span>
              </span>
            </button>
          `;
          }).join("")}
        </div>
      </div>
    `;
  }

  function is5hQuotaWindow(w) {
    if (!w) return false;
    return w.id === "5h" || w.duration_mins === 300 || /5\s*小时|5h|5-hour/i.test(String(w.label || ""));
  }

  function isWeeklyQuotaWindow(w) {
    if (!w) return false;
    return w.id === "weekly" || w.duration_mins === 10080 || /周|week|7d/i.test(String(w.label || ""));
  }

  function splitQuotaWindows(windows) {
    const list = Array.isArray(windows) ? windows.filter(Boolean) : [];
    const wWk = list.find(isWeeklyQuotaWindow) || list.find((w) => !is5hQuotaWindow(w)) || list[0] || null;
    const w5hRaw = list.find((w) => w !== wWk && is5hQuotaWindow(w)) || null;
    const w5h = (w5hRaw && !w5hRaw.disabled && typeof w5hRaw.remaining_pct === "number") ? w5hRaw : null;
    const ordered = [wWk, w5h].filter(Boolean);
    return { weekly: wWk, h5: w5h, ordered };
  }

  function isCodexRateLimited(cx, cxParts) {
    if (!cx) return false;
    if (cx.ordinary_usage_allowed === false || cx.rate_limit_reached_type) return true;
    return (cxParts.ordered || []).some((w) => typeof w.remaining_pct === "number" && w.remaining_pct <= 0);
  }

  function formatAgQuotaEmptyInfo(agObj) {
    const code = String((agObj && agObj.error_code) || "").trim().toLowerCase();
    const raw = String((agObj && agObj.error) || "").trim();
    const low = raw.toLowerCase();

    if (
      code === "agy_cli_missing"
      || low.includes("errno 2")
      || low.includes("no such file")
      || low.includes("winerror 2")
      || low.includes("not found")
      || raw.includes("未检测到 agy")
    ) {
      return {
        code: "E-AGY-CLI",
        title: t("ag_err.cli_title"),
        hint: t("ag_err.cli_hint"),
      };
    }
    if (
      code === "agy_not_signed_in"
      || low.includes("sign in")
      || low.includes("login")
      || low.includes("unauthenticated")
      || raw.includes("尚未登录")
    ) {
      return {
        code: "E-AGY-AUTH",
        title: t("ag_err.auth_title"),
        hint: t("ag_err.auth_hint"),
      };
    }
    if (
      code === "agy_timeout"
      || low.includes("timeout")
      || low.includes("timed out")
      || raw.includes("超时")
    ) {
      return {
        code: "E-AGY-TIMEOUT",
        title: t("ag_err.timeout_title"),
        hint: t("ag_err.timeout_hint"),
      };
    }
    return {
      code: "E-AGY-SYNC",
      title: t("ag_err.sync_title"),
      hint: t("ag_err.sync_hint"),
    };
  }

  function renderAgQuotaEmptyHtml(agObj) {
    const info = formatAgQuotaEmptyInfo(agObj);
    return `
      <div class="ag-quota-empty">
        <div class="ag-quota-empty-head">
          <span class="ag-quota-empty-title">${escapeHtml(info.title)}</span>
          <span class="ag-quota-empty-code mono">${escapeHtml(info.code)}</span>
        </div>
        <span class="ag-quota-empty-hint">${escapeHtml(info.hint)}</span>
      </div>
    `;
  }

  function renderSwissLayout(data) {
    const showCx = state.enabledAgents.includes("codex") && hasCodexLiveQuota(data);
    const showAg = state.enabledAgents.includes("antigravity") && hasAgLiveQuota(data);
    const cx = data.codex || {};
    const cxParts = splitQuotaWindows(cx.windows);
    const groups = (data.antigravity && data.antigravity.groups) || [];

    const cxBlock = showCx ? `
      <section class="swiss-block">
        <div class="swiss-head">
          <div class="swiss-brand">
            <img class="invert-on-dark" src="assets/icons/openai.svg" alt="Codex">
            <h2>Codex</h2>
            <span class="swiss-meta-tag">${escapeHtml(String(cx.plan_type || "PRO").toUpperCase())}</span>
          </div>
          <button class="swiss-action-link" type="button" data-talk-agent="codex">${chatIconSvg()}<span>${escapeHtml(t("common.input_short"))}</span></button>
        </div>
        ${cxParts.ordered.map((w, idx) => {
          const cd = formatCountdown(w.reset_epoch);
          const rst = w.reset_label === "已满额" ? t("quota.full_ready") : `${w.reset_label}${cd ? " · " + cd : ""}`;
          return `
            <div class="swiss-row">
              <div class="swiss-row-top">
                <div><span class="swiss-row-label">${escapeHtml(w.label)}</span><span class="swiss-row-sub">${escapeHtml(t("quota.reset_in", { val: rst }))}</span></div>
                <span class="swiss-row-num ${idx === 0 ? "lg " : ""}mono">${formatPctNum(w.remaining_pct)}<small>%</small></span>
              </div>
              <div class="swiss-hairline-track"><div class="swiss-hairline-fill" data-role="codex" data-level="${levelForPct(w.remaining_pct)}" style="width:${w.remaining_pct}%"></div></div>
            </div>
          `;
        }).join("")}
        <div class="swiss-inline-note">
          <span>${escapeHtml(t("quota.extra_credits"))}</span>
          <span class="mono" style="color:var(--ink);font-weight:700">${escapeHtml(formatCredits(cx))}</span>
        </div>
      </section>
    ` : "";

    const agBlock = showAg ? `
      <section class="swiss-block">
        <div class="swiss-head">
          <div class="swiss-brand">
            <img src="assets/icons/antigravity.png" alt="Antigravity">
            <h2>Antigravity</h2>
            <span class="swiss-meta-tag">${groups.length ? t("quota.groups_n", { n: groups.length }) : t("quota.not_synced")}</span>
          </div>
          <button class="swiss-action-link" type="button" data-talk-agent="antigravity">${chatIconSvg()}<span>${escapeHtml(t("common.input_short"))}</span></button>
        </div>
        ${groups.length ? groups.map((g) => {
          const isGem = g.id === "gemini";
          const icon = isGem ? "assets/icons/gemini.svg" : "assets/icons/claude.svg";
          const role = isGem ? "gemini" : "claude";
          const gParts = splitQuotaWindows(g.windows);
          const rows = gParts.ordered.map((w) => {
            const isDisabled = Boolean(w.disabled);
            const pct = isDisabled ? null : w.remaining_pct;
            const cd = formatCountdown(w.reset_epoch);
            const sub = isDisabled ? t("quota.wait_weekly_reset") : (w.reset_label === "已满额" ? t("quota.full_ready") : t("quota.reset_in", { val: `${w.reset_label}${cd ? " · " + cd : ""}` }));
            const numHtml = isDisabled ? escapeHtml(t("quota.paused")) : (pct === null ? "--" : formatPctNum(pct) + "<small>%</small>");
            return `
              <div class="swiss-row">
                <div class="swiss-row-top">
                  <div><span class="swiss-row-label">${escapeHtml(w.label)}</span><span class="swiss-row-sub">${escapeHtml(sub)}</span></div>
                  <span class="swiss-row-num mono">${numHtml}</span>
                </div>
                <div class="swiss-hairline-track"><div class="swiss-hairline-fill" data-role="${role}" data-level="${isDisabled ? "muted" : levelForPct(pct)}" style="width:${pct || 0}%"></div></div>
              </div>
            `;
          }).join("");
          return `<div class="swiss-group"><div class="swiss-group-title"><span class="swiss-group-brand"><img src="${icon}" alt=""><span>${escapeHtml(g.name)}</span></span></div>${rows}</div>`;
        }).join("") : renderAgQuotaEmptyHtml(data.antigravity)}
      </section>
    ` : "";

    const swissCredits = getHeroCreditAgents(data);
    const creditBlocks = swissCredits.length ? `
      <section class="swiss-block swiss-wallet-ledger">
        <div class="swiss-ledger-head">
          <span class="swiss-ledger-title">${escapeHtml(t("quota.ledger_title"))}</span>
          <span class="swiss-ledger-note">${escapeHtml(t("quota.ledger_tap_hint"))}</span>
        </div>
        <div class="swiss-wallet-list">
          ${swissCredits.map(({ ag, info }) => {
            const subTxt = walletSublineText(info);
            const lowNote = info.balanceLevel !== "ok" ? ` · ${info.statusLabel}` : "";
            const unitHtml = info.isCurrency ? "" : `<span class="swiss-wallet-unit">${escapeHtml(info.unitBadge)}</span>`;
            return `
              <button class="swiss-wallet-row" type="button" data-talk-agent="${escapeHtml(ag.id)}">
                <span class="swiss-w-left">
                  ${iconHtml(ag.icon, ag.name)}
                  <span class="swiss-w-info">
                    <span class="swiss-w-name">${escapeHtml(ag.name)}</span>
                    <span class="swiss-w-sub">${escapeHtml(subTxt + lowNote)}</span>
                  </span>
                </span>
                <span class="swiss-w-right">
                  <span class="swiss-wallet-num" data-level="${info.balanceLevel}">${escapeHtml(info.shortNum)}${unitHtml}</span>
                  <span class="swiss-w-arrow" aria-hidden="true">→</span>
                </span>
              </button>
            `;
          }).join("")}
        </div>
      </section>
    ` : "";

    return `<div class="swiss-ledger">${cxBlock}${agBlock}${creditBlocks}</div>${renderExtraAgentsHtml(data)}`;
  }

  function dialSvg(pct, role, subLabel, sm, customText) {
    const r = 42, circ = 2 * Math.PI * r, arcLen = circ * 0.75;
    const safePct = pct === null || pct === undefined ? 0 : Math.max(0, Math.min(100, pct));
    const dashOffset = arcLen * (1 - safePct / 100);
    const centerHtml = customText
      ? `<span class="dial-pct mono" style="font-size:1.08rem">${escapeHtml(customText)}</span>`
      : `<span class="dial-pct mono">${pct === null ? "--" : formatPctNum(pct) + "<small>%</small>"}</span>`;
    return `
      <div class="dial-wrap ${sm ? "sm" : ""}">
        <svg class="dial-svg" viewBox="0 0 100 100" aria-hidden="true">
          <circle class="dial-track" cx="50" cy="50" r="${r}" stroke-dasharray="${arcLen.toFixed(1)} ${circ.toFixed(1)}"></circle>
          <circle class="dial-arc" data-role="${role}" data-level="${levelForPct(pct)}" cx="50" cy="50" r="${r}" stroke-dasharray="${arcLen.toFixed(1)} ${circ.toFixed(1)}" stroke-dashoffset="${dashOffset.toFixed(1)}"></circle>
        </svg>
        <div class="dial-center">
          ${centerHtml}
          <span class="dial-sub">${escapeHtml(subLabel)}</span>
        </div>
      </div>
    `;
  }

  function renderTasteLayout(data) {
    const showCx = state.enabledAgents.includes("codex") && hasCodexLiveQuota(data);
    const showAg = state.enabledAgents.includes("antigravity") && hasAgLiveQuota(data);
    const cx = data.codex || {};
    const cxParts = splitQuotaWindows(cx.windows);
    const cxWin = cxParts.weekly;
    const cx5h = cxParts.h5;
    const cxPct = cxWin ? cxWin.remaining_pct : null;
    const cxSubLabel = is5hQuotaWindow(cxWin) ? t("quota.5h_left") : t("quota.weekly_left");
    const cxCd = cxWin ? formatCountdown(cxWin.reset_epoch) : "";
    const cxReset = cxWin ? (cxWin.reset_label === "已满额" ? t("quota.full_ready") : `${cxWin.reset_label}${cxCd ? " · " + cxCd : ""}`) : "--";
    const cxLimited = isCodexRateLimited(cx, cxParts);
    const cxLimitTag = cxLimited ? `<span class="plan-tag crit">已达上限</span>` : "";
    const groups = (data.antigravity && data.antigravity.groups) || [];

    const cxCard = showCx ? (cxWin && cx5h ? (() => {
      const h5Cd = formatCountdown(cx5h.reset_epoch);
      const h5Rst = cx5h.reset_label === "已满额" ? t("quota.full_ready") : t("quota.reset_prefix", { val: `${cx5h.reset_label}${h5Cd ? " · " + h5Cd : ""}` });
      const wkRst = cxWin.reset_label === "已满额" ? t("quota.full_ready") : t("quota.reset_prefix", { val: `${cxWin.reset_label}${cxCd ? " · " + cxCd : ""}` });
      return `
        <article class="dial-ag-card dial-cx-dual">
          <div class="dial-ag-head">
            <div class="dial-brand"><img class="invert-on-dark" src="assets/icons/openai.svg" alt="Codex"><h2>Codex</h2><span class="plan-tag">${escapeHtml(String(cx.plan_type || "PRO").toUpperCase())}</span>${cxLimitTag}</div>
            <button class="dial-talk-circle" type="button" data-talk-agent="codex">${chatIconSvg()}<span>${escapeHtml(t("home.input_btn"))}</span></button>
          </div>
          <div class="dial-pair-grid">
            <div class="dial-pod">
              <div class="dial-pod-head"><span>${escapeHtml(cx5h.label || t("quota.5h_label"))}</span></div>
              ${dialSvg(cx5h.remaining_pct, "codex", t("quota.5h_left"), true)}
              <span class="dial-pod-reset">${escapeHtml(h5Rst)}</span>
            </div>
            <div class="dial-pod">
              <div class="dial-pod-head"><span>${escapeHtml(cxWin.label || "周额度")}</span></div>
              ${dialSvg(cxPct, "codex", t("quota.weekly_left"), true)}
              <span class="dial-pod-reset">${escapeHtml(wkRst)}</span>
            </div>
          </div>
          <div class="dial-cx-foot">
            <span class="dial-credit-pill mono">Credits ${escapeHtml(formatCredits(cx))}</span>
          </div>
        </article>
      `;
    })() : `
      <article class="dial-hero-card">
        ${dialSvg(cxPct, "codex", cxSubLabel, false)}
        <div class="dial-hero-info">
          <div class="dial-brand"><img class="invert-on-dark" src="assets/icons/openai.svg" alt="Codex"><h2>Codex</h2><span class="plan-tag">${escapeHtml(String(cx.plan_type || "PRO").toUpperCase())}</span>${cxLimitTag}</div>
          <span class="dial-meta-line">${escapeHtml(t("quota.reset_prefix", { val: cxReset }))}</span>
          <div class="dial-pill-row">
            <span class="dial-credit-pill mono">Credits ${escapeHtml(formatCredits(cx))}</span>
            <button class="dial-talk-circle" type="button" data-talk-agent="codex">${chatIconSvg()}<span>${escapeHtml(t("home.input_btn"))}</span></button>
          </div>
        </div>
      </article>
    `) : "";

    const tasteCredits = getHeroCreditAgents(data);
    const creditCards = tasteCredits.length ? `
      <article class="dial-ag-card taste-wallet-ledger">
        <div class="taste-ledger-head">
          <span class="taste-ledger-title">${escapeHtml(t("quota.ledger_title"))}</span>
          <span class="taste-ledger-count mono">${tasteCredits.length}</span>
        </div>
        <div class="taste-wallet-list">
          ${tasteCredits.map(({ ag, info }) => {
            const subTxt = walletSublineText(info);
            const unitHtml = info.isCurrency ? "" : `<span class="taste-w-unit">${escapeHtml(info.unitBadge)}</span>`;
            const lowPill = info.balanceLevel !== "ok"
              ? `<span class="taste-w-low-pill" data-level="${info.balanceLevel}">${escapeHtml(info.statusLabel)}</span>`
              : "";
            return `
              <button class="taste-wallet-row" type="button" data-talk-agent="${escapeHtml(ag.id)}">
                <span class="taste-w-left">
                  <span class="taste-w-ico">${iconHtml(ag.icon, ag.name)}</span>
                  <span class="taste-w-info">
                    <span class="taste-w-name">${escapeHtml(ag.name)}</span>
                    <span class="taste-w-sub">${escapeHtml(subTxt)}</span>
                  </span>
                </span>
                <span class="taste-w-right">
                  <span class="taste-w-amt-col">
                    <span class="taste-w-amt mono" data-level="${info.balanceLevel}">${escapeHtml(info.shortNum)}${unitHtml}</span>
                    ${lowPill}
                  </span>
                  <span class="taste-w-chev" aria-hidden="true">›</span>
                </span>
              </button>
            `;
          }).join("")}
        </div>
      </article>
    ` : "";

    const agCard = showAg ? `
      <article class="dial-ag-card">
        <div class="dial-ag-head">
          <div class="dial-brand"><img src="assets/icons/antigravity.png" alt="Antigravity"><h2>Antigravity</h2><span class="plan-tag ag">${groups.length ? escapeHtml(t("quota.model_groups", { n: groups.length })) : escapeHtml(t("quota.unsynced"))}</span></div>
          <button class="dial-talk-circle" type="button" data-talk-agent="antigravity">${chatIconSvg()}<span>${escapeHtml(t("home.input_btn"))}</span></button>
        </div>
        ${groups.length ? `<div class="dial-pair-grid">
          ${groups.map((g) => {
            const isGem = g.id === "gemini";
            const icon = isGem ? "assets/icons/gemini.svg" : "assets/icons/claude.svg";
            const role = isGem ? "gemini" : "claude";
            const gParts = splitQuotaWindows(g.windows);
            const wWk = gParts.weekly;
            const w5h = gParts.h5;
            const wkPct = wWk && !wWk.disabled ? wWk.remaining_pct : null;
            const wkSub = (wWk && String(wWk.label || "").includes("5 小时")) ? t("quota.5h_left") : t("quota.weekly_left");
            const h5Row = w5h
              ? `<div class="dial-pod-5h"><span>${escapeHtml(t("quota.5h_label"))}</span><span class="mono">${formatPctNum(w5h.remaining_pct)}%</span></div>`
              : "";
            const rstText = wWk && wWk.reset_label !== "已满额" ? t("quota.reset_prefix", { val: wWk.reset_label }) : t("quota.full_ready");
            return `<div class="dial-pod"><div class="dial-pod-head"><img src="${icon}" alt=""><span>${escapeHtml(isGem ? "Gemini" : "Claude / GPT")}</span></div>${dialSvg(wkPct, role, wkSub, true)}${h5Row}<span class="dial-pod-reset">${escapeHtml(rstText)}</span></div>`;
          }).join("")}
        </div>` : renderAgQuotaEmptyHtml(data.antigravity)}
      </article>
    ` : "";

    return `${cxCard}${agCard}${creditCards}${renderExtraAgentsHtml(data)}`;
  }

  function buildLinearGaugeRow(win, role, compact) {
    const isDisabled = Boolean(win.disabled);
    const pct = isDisabled ? null : win.remaining_pct;
    const lvl = isDisabled ? "muted" : levelForPct(pct);
    const fillW = pct === null ? 0 : Math.max(0, Math.min(100, pct));
    const cd = formatCountdown(win.reset_epoch);
    const resetText = isDisabled ? t("quota.wait_weekly_reset") : (win.reset_label === "已满额" ? t("quota.full_no_wait") : t("quota.reset_in", { val: `${win.reset_label}${cd ? " · " + cd : ""}` }));
    const valHtml = isDisabled ? escapeHtml(t("quota.paused")) : (pct === null ? "--" : formatPctNum(pct) + '<span class="pct-unit">%</span>');
    return `
      <div class="gauge-row">
        <div class="gauge-meta">
          <div class="gauge-label-col"><span class="gauge-label">${escapeHtml(win.label || "")}</span><span class="gauge-reset">${escapeHtml(resetText)}</span></div>
          <span class="gauge-value ${compact ? "compact" : ""} mono">${valHtml}</span>
        </div>
        <div class="gauge-track"><div class="gauge-fill" data-role="${role}" data-level="${lvl}" style="width:${fillW}%"></div><div class="gauge-ticks" aria-hidden="true"><span></span><span></span><span></span></div></div>
      </div>
    `;
  }

  function renderClassicLayout(data) {
    const showCx = state.enabledAgents.includes("codex") && hasCodexLiveQuota(data);
    const showAg = state.enabledAgents.includes("antigravity") && hasAgLiveQuota(data);
    const cx = data.codex || {};
    const cxParts = splitQuotaWindows(cx.windows);
    const groups = (data.antigravity && data.antigravity.groups) || [];
    const agHas5h = groups.some((g) => !!splitQuotaWindows(g.windows).h5);
    const cxHtml = showCx ? `
      <article class="agent-module">
        <div class="module-head">
          <div class="agent-identity">
            <div class="brand-icon-wrap"><img class="invert-on-dark" src="assets/icons/openai.svg" alt="Codex"></div>
            <div class="agent-titles"><div class="agent-name-row"><h2 class="agent-name">Codex</h2><span class="plan-tag">${escapeHtml(String(cx.plan_type || "PRO").toUpperCase())}</span></div><span class="agent-sub">Codex app-server 实时额度</span></div>
          </div>
          <button class="quick-talk-btn" type="button" data-talk-agent="codex">${chatIconSvg()}<span>${escapeHtml(t("common.input_short"))}</span></button>
        </div>
        <div class="gauge-section">
          <div class="gauge-stack">${cxParts.ordered.map((w) => buildLinearGaugeRow(w, "codex", false)).join("")}</div>
          <div class="detail-foot"><span>${escapeHtml(t("quota.extra_credits"))}</span><span class="credit-val mono">${escapeHtml(formatCredits(cx))}</span></div>
        </div>
      </article>
    ` : "";

    const agHtml = showAg ? `
      <article class="agent-module">
        <div class="module-head">
          <div class="agent-identity">
            <div class="brand-icon-wrap"><img src="assets/icons/antigravity.png" alt="Antigravity"></div>
            <div class="agent-titles"><div class="agent-name-row"><h2 class="agent-name">Antigravity</h2><span class="plan-tag ag">${groups.length ? `${groups.length} 模型组` : "未同步"}</span></div><span class="agent-sub">${agHas5h ? "周额度与 5 小时窗口双轨统计" : "实时额度统计"}</span></div>
          </div>
          <button class="quick-talk-btn" type="button" data-talk-agent="antigravity">${chatIconSvg()}<span>${escapeHtml(t("common.input_short"))}</span></button>
        </div>
        ${groups.length ? groups.map((g) => {
          const isGem = g.id === "gemini";
          const icon = isGem ? "assets/icons/gemini.svg" : "assets/icons/claude.svg";
          const role = isGem ? "gemini" : "claude";
          const gParts = splitQuotaWindows(g.windows);
          const valid = gParts.ordered.map((w) => w.remaining_pct).filter((v) => typeof v === "number");
          const lvl = levelForPct(valid.length ? Math.min(...valid) : 100);
          const health = lvl === "crit" ? t("quota.health_low") : lvl === "warn" ? t("quota.health_warn") : t("quota.health_ok");
          return `<div class="gauge-section"><div class="group-header"><div class="group-brand"><img class="group-logo" src="${icon}" alt=""><h3 class="group-name">${escapeHtml(g.name)}</h3></div><span class="group-health" data-level="${lvl}">${health}</span></div><div class="gauge-stack">${gParts.ordered.map((w) => buildLinearGaugeRow(w, role, true)).join("")}</div></div>`;
        }).join("") : renderAgQuotaEmptyHtml(data.antigravity)}
      </article>
    ` : "";

    const classicCredits = getHeroCreditAgents(data);
    const creditModules = classicCredits.length ? `
      <article class="agent-module classic-wallet-ledger">
        <div class="cls-ledger-head">
          <span class="cls-ledger-title">${escapeHtml(t("quota.ledger_cls_title"))}</span>
          <span class="plan-tag cls-ledger-badge mono">${classicCredits.length} ACTIVE</span>
        </div>
        <div class="cls-wallet-list">
          ${classicCredits.map(({ ag, info }) => {
            const subTxt = walletSublineText(info);
            const lowNote = info.balanceLevel !== "ok" ? ` · ${info.statusLabel}` : "";
            const unitHtml = info.isCurrency ? "" : `<span class="cls-w-unit">${escapeHtml(info.unitBadge)}</span>`;
            return `
              <button class="cls-wallet-row" type="button" data-talk-agent="${escapeHtml(ag.id)}">
                <span class="cls-w-left">
                  <i class="cls-wallet-pip" data-level="${info.balanceLevel}" aria-hidden="true"></i>
                  <span class="cls-w-ico">${iconHtml(ag.icon, ag.name)}</span>
                  <span class="cls-w-info">
                    <span class="cls-w-name">${escapeHtml(ag.name)}</span>
                    <span class="cls-w-sub">${escapeHtml(subTxt + lowNote)}</span>
                  </span>
                </span>
                <span class="cls-w-right">
                  <span class="cls-w-val mono" data-level="${info.balanceLevel}">${escapeHtml(info.shortNum)}${unitHtml}</span>
                  <span class="cls-w-go" aria-hidden="true">›</span>
                </span>
              </button>
            `;
          }).join("")}
        </div>
      </article>
    ` : "";

    return `${cxHtml}${agHtml}${creditModules}${renderExtraAgentsHtml(data)}`;
  }

  function pixelCoreHtml(tone) {
    return `<span class="ap-core" data-tone="${escapeHtml(tone || "cyan")}" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i></span>`;
  }

  function renderAgentPagerLayout(data) {
    const showCx = state.enabledAgents.includes("codex") && hasCodexLiveQuota(data);
    const showAg = state.enabledAgents.includes("antigravity") && hasAgLiveQuota(data);
    const cx = data.codex || {};
    const cxParts = splitQuotaWindows(cx.windows);
    const cxWin = cxParts.weekly;
    const cx5h = cxParts.h5;
    const cxPct = cxWin ? cxWin.remaining_pct : null;
    const cxLvl = levelForPct(cxPct);
    const cxTone = cxLvl === "crit" ? "red" : cxLvl === "warn" ? "orange" : "blue";
    const cxCd = cxWin ? formatCountdown(cxWin.reset_epoch) : "";
    const cxReset = cxWin
      ? (cxWin.reset_label === "已满额" ? t("quota.full_no_wait") : t("quota.reset_in", { val: `${cxWin.reset_label}${cxCd ? " · " + cxCd : ""}` }))
      : t("quota.ap_no_window");
    const cx5hBlock = cx5h ? (() => {
      const sPct = cx5h.remaining_pct;
      const sLvl = levelForPct(sPct);
      const sCd = formatCountdown(cx5h.reset_epoch);
      const sReset = cx5h.reset_label === "已满额" ? t("quota.full_ready") : t("quota.reset_in", { val: `${cx5h.reset_label}${sCd ? " · " + sCd : ""}` });
      return `
        <div class="ap-secondary-quota">
          <div class="ap-sec-top">
            <span class="ap-sec-label">${escapeHtml(t("quota.ap_5h_label"))}</span>
            <span class="ap-sec-pct" data-level="${sLvl}">${escapeHtml(t("quota.remaining_pct", { pct: formatPctNum(sPct) }))}</span>
          </div>
          <div class="ap-bar-track secondary"><div class="ap-bar-fill" data-level="${sLvl}" style="width:${Math.max(0, Math.min(100, sPct))}%"></div></div>
          <span class="ap-reset-line dimmed">${escapeHtml(sReset)}</span>
        </div>
      `;
    })() : "";
    const groups = (data.antigravity && data.antigravity.groups) || [];
    const agHas5h = groups.some((g) => !!splitQuotaWindows(g.windows).h5);
    const agMins = groups
      .flatMap((g) => splitQuotaWindows(g.windows).ordered.map((w) => w.remaining_pct))
      .filter((v) => typeof v === "number");
    const agLvl = levelForPct(agMins.length ? Math.min(...agMins) : 100);
    const agTone = agLvl === "crit" ? "red" : agLvl === "warn" ? "orange" : "green";

    const cxBlock = showCx ? `
      <article class="ap-module">
        <div class="ap-module-head">
          <div class="ap-identity">
            <span class="ap-agent-badge" data-tone="${cxTone}">${iconHtml("openai", "Codex")}</span>
            <div class="ap-titles">
              <div class="ap-name-row">
                <h2 class="ap-name">${escapeHtml(t("quota.ap_codex"))}</h2>
                <span class="ap-meta-tag" data-tone="blue">${escapeHtml(String(cx.plan_type || "PRO").toUpperCase())}</span>
              </div>
              <span class="ap-sub">${escapeHtml(t("quota.ap_plan_sub", { plan: String(cx.plan_type || "PRO").toUpperCase() }))}</span>
            </div>
          </div>
          <button class="ap-pixel-btn" type="button" data-talk-agent="codex">${chatIconSvg()}<span>${escapeHtml(t("common.input_short"))}</span></button>
        </div>
        <div class="ap-module-body">
          <div class="ap-primary-quota">
            <div class="ap-primary-top">
              <span class="ap-big-pct" data-level="${cxLvl}">${cxPct === null ? "--%" : formatPctNum(cxPct) + "%"}</span>
              <span class="ap-primary-unit">${escapeHtml((cxWin && cxWin.label) ? cxWin.label.toUpperCase() + " " + t("quota.ap_left") : t("quota.ap_left"))}</span>
            </div>
            <div class="ap-bar-track primary"><div class="ap-bar-fill" data-level="${cxLvl}" style="width:${cxPct === null ? 0 : Math.max(0, Math.min(100, cxPct))}%"></div></div>
            <span class="ap-reset-line">${escapeHtml(cxReset)}</span>
          </div>
          ${cx5hBlock}
          <div class="ap-detail-line">
            <span class="ap-detail-k" data-tone="cyan">CREDIT</span>
            <span class="ap-detail-v">${escapeHtml(formatCredits(cx))}</span>
          </div>
        </div>
      </article>
    ` : "";

    const agBlock = showAg ? `
      <article class="ap-module">
        <div class="ap-module-head">
          <div class="ap-identity">
            <span class="ap-agent-badge" data-tone="${agTone}">${iconHtml("antigravity", "Antigravity")}</span>
            <div class="ap-titles">
              <div class="ap-name-row">
                <h2 class="ap-name">${escapeHtml(t("quota.ap_ag"))}</h2>
                <span class="ap-meta-tag" data-tone="${groups.length ? "green" : "muted"}">${groups.length ? `${groups.length} GROUPS` : "OFFLINE"}</span>
              </div>
              <span class="ap-sub">${escapeHtml(agHas5h ? t("quota.ap_dual_track") : t("quota.ap_weekly_track"))}</span>
            </div>
          </div>
          <button class="ap-pixel-btn" type="button" data-talk-agent="antigravity">${chatIconSvg()}<span>${escapeHtml(t("common.input_short"))}</span></button>
        </div>
        ${groups.length ? groups.map((g) => {
          const isGem = g.id === "gemini";
          const icon = isGem ? "assets/icons/gemini.svg" : "assets/icons/claude.svg";
          const gParts = splitQuotaWindows(g.windows);
          const primaryW = gParts.weekly;
          const secondaryW = gParts.h5;
          const valid = gParts.ordered.map((w) => w.remaining_pct).filter((v) => typeof v === "number");
          const gLvl = levelForPct(valid.length ? Math.min(...valid) : 100);
          const gStateTxt = gLvl === "crit" ? t("quota.ap_state_low") : gLvl === "warn" ? t("quota.ap_state_warn") : t("quota.ap_state_ok");
          const pPct = primaryW && !primaryW.disabled ? primaryW.remaining_pct : null;
          const pLvl = levelForPct(pPct);
          const pCd = primaryW ? formatCountdown(primaryW.reset_epoch) : "";
          const pReset = !primaryW ? "--" : (primaryW.disabled ? "不可用" : (primaryW.reset_label === "已满额" ? "已满额" : `重置 ${primaryW.reset_label}${pCd ? " · " + pCd + "后" : ""}`));
          const sDisabled = Boolean(secondaryW && secondaryW.disabled);
          const sPct = secondaryW && !sDisabled ? secondaryW.remaining_pct : null;
          const sLvl = sDisabled ? "muted" : levelForPct(sPct);
          const sCd = secondaryW ? formatCountdown(secondaryW.reset_epoch) : "";
          const sReset = !secondaryW ? "" : (sDisabled ? "待周额度重置" : (secondaryW.reset_label === "已满额" ? "已满额" : `重置 ${secondaryW.reset_label}${sCd ? " · " + sCd + "后" : ""}`));
          return `
            <div class="ap-group-block">
              <div class="ap-group-head">
                <div class="ap-group-brand">
                  ${iconHtml(isGem ? "gemini" : "claude", g.name)}
                  <span>${escapeHtml(g.name)}</span>
                </div>
                <div class="ap-group-status" data-level="${gLvl}">
                  <span>${gStateTxt}</span>
                  <i class="ap-status-sq" aria-hidden="true"></i>
                </div>
              </div>
              ${primaryW ? `
                <div class="ap-primary-quota compact">
                  <div class="ap-primary-top">
                    <span class="ap-big-pct sm" data-level="${pLvl}">${pPct === null ? "--%" : formatPctNum(pPct) + "%"}</span>
                    <span class="ap-primary-unit">${escapeHtml((primaryW.label || "周额度").toUpperCase())} 剩余</span>
                  </div>
                  <div class="ap-bar-track primary"><div class="ap-bar-fill" data-level="${pLvl}" style="width:${pPct === null ? 0 : Math.max(0, Math.min(100, pPct))}%"></div></div>
                  <span class="ap-reset-line">${escapeHtml(pReset)}</span>
                </div>
              ` : ""}
              ${secondaryW ? `
                <div class="ap-secondary-quota">
                  <div class="ap-sec-top">
                    <span class="ap-sec-label">${escapeHtml((secondaryW.label || "5H").toUpperCase())} 额度</span>
                    <span class="ap-sec-pct" data-level="${sLvl}">${sDisabled ? "已暂停" : (sPct === null ? "--% 剩余" : formatPctNum(sPct) + "% 剩余")}</span>
                  </div>
                  <div class="ap-bar-track secondary"><div class="ap-bar-fill" data-level="${sLvl}" style="width:${sPct === null ? 0 : Math.max(0, Math.min(100, sPct))}%"></div></div>
                  <span class="ap-reset-line dimmed">${escapeHtml(sReset)}</span>
                </div>
              ` : ""}
            </div>
          `;
        }).join("") : renderAgQuotaEmptyHtml(data.antigravity)}
      </article>
    ` : "";

    const heroCreditList = getHeroCreditAgents(data);
    const heroCreditIds = new Set(heroCreditList.map((x) => x.ag.id));
    const creditApBlocks = heroCreditList.length ? `
      <article class="ap-module ap-wallet-ledger">
        <div class="ap-ledger-head">
          <span>${escapeHtml(t("quota.ledger_ap_title"))}</span>
          <span class="mono">${heroCreditList.length} ${heroCreditList.length === 1 ? "ACCT" : "ACCTS"}</span>
        </div>
        <div class="ap-wallet-list">
          ${heroCreditList.map(({ ag, info }) => {
            const cLvl = info.balanceLevel;
            const subTxt = walletSublineText(info);
            const lowMark = cLvl !== "ok" ? "!" : "";
            const unitHtml = info.isCurrency ? "" : `<span class="ap-w-unit">${escapeHtml(info.unitBadge)}</span>`;
            return `
              <button class="ap-wallet-row" type="button" data-talk-agent="${escapeHtml(ag.id)}">
                <span class="ap-w-left">
                  <span class="ap-w-ico">${iconHtml(ag.icon, ag.name)}</span>
                  <span class="ap-w-text">
                    <span class="ap-w-name">${escapeHtml(ag.name.toUpperCase())}</span>
                    <span class="ap-w-sub">${escapeHtml(cLvl !== "ok" ? `${info.statusLabel} · ${subTxt}` : subTxt)}</span>
                  </span>
                </span>
                <span class="ap-w-right">
                  <span class="ap-w-val" data-level="${cLvl}">${escapeHtml(info.shortNum)}${lowMark}${unitHtml}</span>
                  <span class="ap-w-go" aria-hidden="true">&gt;</span>
                </span>
              </button>
            `;
          }).join("")}
        </div>
      </article>
    ` : "";

    const extras = getEnabledAgentObjects().filter(
      (a) => a.id !== "codex" && a.id !== "antigravity" && !heroCreditIds.has(a.id)
    );
    const extrasHtml = extras.length ? `
      <div class="ap-extras-block">
        <div class="ap-extras-head">${escapeHtml(t("quota.extra_shortcut", { n: extras.length }))}</div>
        <div class="ap-extras-list">
          ${extras.map((ag) => `
            <button class="ap-task-row" type="button" data-talk-agent="${escapeHtml(ag.id)}">
              <span class="ap-task-left">
                ${iconHtml(ag.icon, ag.name)}
                <span class="ap-task-name">${escapeHtml(ag.name)}</span>
              </span>
              <span class="ap-task-meta">
                <span class="ap-meta-tag" data-tone="${ag.installed ? "green" : "muted"}">${ag.installed ? "READY" : "INPUT"}</span>
                <i class="ap-status-sq ${ag.installed ? "ok" : "dim"}" aria-hidden="true"></i>
              </span>
            </button>
          `).join("")}
        </div>
      </div>
    ` : "";

    return `<div class="ap-terminal">${cxBlock}${agBlock}${creditApBlocks}${extrasHtml}</div>`;
  }

  function getEnabledAgentIdsForDevice(devId, qData) {
    const saved = state.enabledAgentsByDevice && state.enabledAgentsByDevice[devId];
    if (Array.isArray(saved) && saved.length) return saved;
    const pool = state.hostPool.get(devId);
    if (pool && pool.health && Array.isArray(pool.health.agents) && pool.health.agents.length) {
      const installed = pool.health.agents.filter((a) => a && a.installed).map((a) => a.id);
      if (installed.length) return installed;
    }
    if (devId !== state.activeDeviceId && qData && typeof qData === "object") {
      // Never borrow another computer's enabled roster before this host's health arrives
      const inferred = [];
      if (hasCodexLiveQuota(qData)) inferred.push("codex");
      if (hasAgLiveQuota(qData)) inferred.push("antigravity");
      if (creditQuotaInfo("dsh", qData)) inferred.push("dsh");
      if (creditQuotaInfo("workbuddy", qData)) inferred.push("workbuddy");
      if (creditQuotaInfo("workbuddy-ai", qData)) inferred.push("workbuddy-ai");
      if (inferred.length) return inferred;
    }
    return state.enabledAgents || ["codex", "antigravity"];
  }

  function renderMiniRingHtml(pct, colorVar, label) {
    const n = Math.max(0, Math.min(100, Math.round(Number(pct || 0))));
    const r = 16.5;
    const c = 2 * Math.PI * r;
    const off = c * (1 - n / 100);
    return `
      <div class="hm-mini-ring-item">
        <div class="hm-mini-ring-wrap">
          <svg viewBox="0 0 38 38" aria-hidden="true">
            <circle class="hm-mini-track" cx="19" cy="19" r="${r}"></circle>
            <circle class="hm-mini-fill" cx="19" cy="19" r="${r}" stroke="${colorVar}" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}"></circle>
          </svg>
          <span class="hm-mini-val mono">${n}%</span>
        </div>
        <span class="hm-mini-lbl">${escapeHtml(label)}</span>
      </div>
    `;
  }

  function renderSparseDeviceCardHtml(dev, data, agentId) {
    const devName = getDeviceDisplayName(dev);
    const osTag = dev.os || "Desktop";
    let agentName = "Codex";
    let iconKey = "openai";
    let planTag = "";
    let subTxt = "";
    let ringsHtml = "";
    if (agentId === "codex" && data && data.codex) {
      const cx = data.codex;
      const parts = splitQuotaWindows(cx.windows);
      planTag = String(cx.plan_type || "PRO").toUpperCase();
      subTxt = formatCredits(cx) ? `Credits ${formatCredits(cx)}` : (cx.email_masked || "");
      ringsHtml = parts.ordered.slice(0, 2).map((w) =>
        renderMiniRingHtml(w.remaining_pct, "var(--accent-codex)", is5hQuotaWindow(w) ? "5h" : "7d")
      ).join("");
    } else if (agentId === "antigravity" && data && data.antigravity) {
      agentName = "Antigravity";
      iconKey = "antigravity";
      const groups = data.antigravity.groups || [];
      subTxt = t("quota.groups_n", { n: groups.length });
      ringsHtml = groups.slice(0, 2).map((g) => {
        const gParts = splitQuotaWindows(g.windows);
        const w = gParts.ordered[0];
        const isGem = g.id === "gemini";
        return renderMiniRingHtml(
          w && !w.disabled ? w.remaining_pct : 0,
          isGem ? "var(--accent-gemini)" : "var(--accent-claude)",
          isGem ? "Gem" : "Cld"
        );
      }).join("");
    }
    return `
      <button class="hm-sparse-card" type="button" data-talk-agent="${escapeHtml(agentId)}" data-talk-dev="${escapeHtml(dev.id)}">
        <div class="hm-sparse-left">
          <span class="hm-agent-ico">${iconHtml(iconKey, agentName)}</span>
          <div class="hm-sparse-info">
            <span class="hm-sparse-title">
              <span class="hm-dot online"></span>
              <span class="hm-sparse-dev">${escapeHtml(devName)}</span>
              <span class="hm-os-tag">${escapeHtml(osTag)}</span>
            </span>
            <span class="hm-sparse-sub">${escapeHtml([agentName, planTag, subTxt].filter(Boolean).join(" · "))}</span>
          </div>
        </div>
        <div class="hm-mini-rings">${ringsHtml}</div>
      </button>
    `;
  }

  function renderOfflineDeviceCardHtml(dev) {
    const devName = getDeviceDisplayName(dev);
    const osTag = dev.os || "Desktop";
    const sub = dev._authFailed ? t("auth.re_pair_short") : t("home.offline_syncing");
    return `
      <div class="hm-offline-card">
        <div class="hm-offline-left">
          <span class="hm-dot"></span>
          <div class="hm-offline-meta">
            <span class="hm-offline-title">${escapeHtml(devName)} · ${escapeHtml(osTag)}</span>
            <span class="hm-offline-sub">${escapeHtml(sub)}</span>
          </div>
        </div>
        <div class="hm-offline-actions">
          <button class="hm-mini-btn" type="button" data-hm-retry="${escapeHtml(dev.id)}">${escapeHtml(t("conn.retry"))}</button>
          <button class="hm-mini-btn primary" type="button" data-hm-scan="1">${escapeHtml(t("onboard.scan_cta"))}</button>
        </div>
      </div>
    `;
  }

  function renderSingleDeviceSkinHtml(data, devId) {
    const prevEnabled = state.enabledAgents;
    let html = "";
    try {
      state.enabledAgents = getEnabledAgentIdsForDevice(devId, data);
      if (state.skinChoice === "agentpager") html = renderAgentPagerLayout(data);
      else if (state.skinChoice === "taste") html = renderTasteLayout(data);
      else if (state.skinChoice === "impeccable") html = renderSwissLayout(data);
      else html = renderClassicLayout(data);
    } finally {
      state.enabledAgents = prevEnabled;
    }
    return html.replace(/data-talk-agent="/g, `data-talk-dev="${escapeHtml(devId)}" data-talk-agent="`);
  }

  function renderHomeByDeviceHtml(devices) {
    return devices.map((dev) => {
      const pool = state.hostPool.get(dev.id);
      const isOnline = (dev.id === state.activeDeviceId && !!state.activeBaseUrl) || !!(pool && pool.online);
      const qData = (dev.id === state.activeDeviceId && state.quotas) ? state.quotas : (pool && pool.quotas ? pool.quotas : null);
      if (!isOnline && !qData) {
        return `<section class="hm-dev-section">${renderOfflineDeviceCardHtml(dev)}</section>`;
      }
      if (!qData) {
        return `
          <section class="hm-dev-section">
            <div class="hm-dev-head">
              <div class="hm-dev-left">
                <span class="hm-dot online"></span>
                <span class="hm-dev-name">${escapeHtml(getDeviceDisplayName(dev))}</span>
                <span class="hm-os-tag">${escapeHtml(dev.os || "Desktop")}</span>
              </div>
              <span class="hm-dev-meta">${escapeHtml(t("home.ptr_syncing"))}</span>
            </div>
          </section>
        `;
      }
      const prevEnabled = state.enabledAgents;
      let hasCx = false;
      let hasAg = false;
      let creditCnt = 0;
      let extraCnt = 0;
      try {
        state.enabledAgents = getEnabledAgentIdsForDevice(dev.id, qData);
        hasCx = state.enabledAgents.includes("codex") && hasCodexLiveQuota(qData);
        hasAg = state.enabledAgents.includes("antigravity") && hasAgLiveQuota(qData);
        const credits = getHeroCreditAgents(qData);
        creditCnt = credits.length;
        const creditIds = new Set(credits.map((x) => x.ag.id));
        extraCnt = getEnabledAgentObjects().filter(
          (a) => !(a.id === "codex" && hasCx) && !(a.id === "antigravity" && hasAg) && !creditIds.has(a.id)
        ).length;
      } finally {
        state.enabledAgents = prevEnabled;
      }

      // Sparse single-account device collapses into a compact horizontal card!
      if ((hasCx ? 1 : 0) + (hasAg ? 1 : 0) === 1 && creditCnt === 0 && extraCnt === 0) {
        return `<section class="hm-dev-section">${renderSparseDeviceCardHtml(dev, qData, hasCx ? "codex" : "antigravity")}</section>`;
      }

      const totalAccounts = (hasCx ? 1 : 0) + (hasAg ? 1 : 0) + creditCnt + extraCnt;
      const bodyHtml = renderSingleDeviceSkinHtml(qData, dev.id);
      return `
        <section class="hm-dev-section">
          <div class="hm-dev-head">
            <div class="hm-dev-left">
              <span class="hm-dot ${isOnline ? "online" : ""}"></span>
              <span class="hm-dev-name">${escapeHtml(getDeviceDisplayName(dev))}</span>
              <span class="hm-os-tag">${escapeHtml(dev.os || "Desktop")}</span>
            </div>
            <span class="hm-dev-meta">${escapeHtml(t("home.accounts_count", { n: totalAccounts }))}</span>
          </div>
          <div class="hm-dev-body">${bodyHtml}</div>
        </section>
      `;
    }).join("");
  }

  function renderHomeByAgentHtml(devices) {
    const codexRows = [];
    const agRows = [];
    const balanceRows = [];
    const quickRows = [];
    const offlineDevs = [];

    for (const dev of devices) {
      const pool = state.hostPool.get(dev.id);
      const isOnline = (dev.id === state.activeDeviceId && !!state.activeBaseUrl) || !!(pool && pool.online);
      const qData = (dev.id === state.activeDeviceId && state.quotas) ? state.quotas : (pool && pool.quotas ? pool.quotas : null);
      if (!isOnline && !qData) {
        offlineDevs.push(dev);
        continue;
      }
      if (!qData) continue;

      const prevEnabled = state.enabledAgents;
      try {
        state.enabledAgents = getEnabledAgentIdsForDevice(dev.id, qData);
        const hasCx = state.enabledAgents.includes("codex") && hasCodexLiveQuota(qData);
        const hasAg = state.enabledAgents.includes("antigravity") && hasAgLiveQuota(qData);
        if (hasCx) codexRows.push({ dev, data: qData, cx: qData.codex });
        if (hasAg) agRows.push({ dev, data: qData, ag: qData.antigravity });
        const credits = getHeroCreditAgents(qData);
        const creditIds = new Set(credits.map((x) => x.ag.id));
        credits.forEach((c) => balanceRows.push({ dev, ag: c.ag, info: c.info }));
        getEnabledAgentObjects()
          .filter((a) => !(a.id === "codex" && hasCx) && !(a.id === "antigravity" && hasAg) && !creditIds.has(a.id))
          .forEach((ag) => quickRows.push({ dev, ag }));
      } finally {
        state.enabledAgents = prevEnabled;
      }
    }

    let html = "";

    // 1. Codex cross-device comparison card
    if (codexRows.length >= 2) {
      const maxPct = Math.max(...codexRows.map((r) => {
        const w = splitQuotaWindows(r.cx.windows).ordered[0];
        return w ? Number(w.remaining_pct || 0) : 0;
      }));
      html += `
        <div class="hm-agent-group">
          <div class="hm-agent-group-head">
            <div class="hm-ag-head-left">
              <span class="hm-agent-ico">${iconHtml("openai", "Codex")}</span>
              <div>
                <div class="hm-ag-title">Codex</div>
                <div class="hm-ag-sub">${escapeHtml(t("home.cross_device_compare"))}</div>
              </div>
            </div>
            <span class="hm-ag-count">${escapeHtml(t("home.devices_n", { n: codexRows.length }))}</span>
          </div>
          ${codexRows.map(({ dev, cx }) => {
            const parts = splitQuotaWindows(cx.windows);
            const firstPct = parts.ordered[0] ? Number(parts.ordered[0].remaining_pct || 0) : 0;
            const isBest = maxPct > 0 && firstPct === maxPct;
            const rings = parts.ordered.slice(0, 2).map((w) =>
              renderMiniRingHtml(w.remaining_pct, "var(--accent-codex)", is5hQuotaWindow(w) ? "5h" : "7d")
            ).join("");
            const planTag = String(cx.plan_type || "PRO").toUpperCase();
            const sub = [planTag, cx.email_masked || "", formatCredits(cx) ? `Credits ${formatCredits(cx)}` : ""].filter(Boolean).join(" · ");
            return `
              <button class="hm-peer-row" type="button" data-talk-agent="codex" data-talk-dev="${escapeHtml(dev.id)}">
                <div class="hm-peer-left">
                  <span class="hm-peer-host">
                    <span class="hm-dot online"></span>
                    <span>${escapeHtml(getDeviceDisplayName(dev))}</span>
                    ${isBest ? `<span class="hm-best-pill">${escapeHtml(t("home.most_available"))}</span>` : ""}
                  </span>
                  <span class="hm-peer-sub">${escapeHtml(sub)}</span>
                </div>
                <div class="hm-mini-rings">${rings}</div>
              </button>
            `;
          }).join("")}
        </div>
      `;
    } else if (codexRows.length === 1) {
      const { dev, data } = codexRows[0];
      html += `<div class="hm-dev-section">${renderSparseDeviceCardHtml(dev, data, "codex")}</div>`;
    }

    // 2. Antigravity cross-device comparison card
    if (agRows.length >= 2) {
      const agBestScore = Math.max(...agRows.map((r) => {
        const gs = r.ag.groups || [];
        const w = gs[0] ? splitQuotaWindows(gs[0].windows).ordered[0] : null;
        return w && !w.disabled ? Number(w.remaining_pct || 0) : 0;
      }));
      html += `
        <div class="hm-agent-group">
          <div class="hm-agent-group-head">
            <div class="hm-ag-head-left">
              <span class="hm-agent-ico">${iconHtml("antigravity", "Antigravity")}</span>
              <div>
                <div class="hm-ag-title">Antigravity</div>
                <div class="hm-ag-sub">${escapeHtml(t("home.cross_device_compare"))}</div>
              </div>
            </div>
            <span class="hm-ag-count">${escapeHtml(t("home.devices_n", { n: agRows.length }))}</span>
          </div>
          ${agRows.map(({ dev, ag }) => {
            const groups = ag.groups || [];
            const firstW = groups[0] ? splitQuotaWindows(groups[0].windows).ordered[0] : null;
            const firstPct = firstW && !firstW.disabled ? Number(firstW.remaining_pct || 0) : 0;
            const isBest = agBestScore > 0 && firstPct === agBestScore;
            const rings = groups.slice(0, 2).map((g) => {
              const w = splitQuotaWindows(g.windows).ordered[0];
              const isGem = g.id === "gemini";
              return renderMiniRingHtml(
                w && !w.disabled ? w.remaining_pct : 0,
                isGem ? "var(--accent-gemini)" : "var(--accent-claude)",
                isGem ? "Gem" : "Cld"
              );
            }).join("");
            return `
              <button class="hm-peer-row" type="button" data-talk-agent="antigravity" data-talk-dev="${escapeHtml(dev.id)}">
                <div class="hm-peer-left">
                  <span class="hm-peer-host">
                    <span class="hm-dot online"></span>
                    <span>${escapeHtml(getDeviceDisplayName(dev))}</span>
                    ${isBest ? `<span class="hm-best-pill">${escapeHtml(t("home.most_available"))}</span>` : ""}
                  </span>
                  <span class="hm-peer-sub">${escapeHtml(t("quota.groups_n", { n: groups.length }))}</span>
                </div>
                <div class="hm-mini-rings">${rings}</div>
              </button>
            `;
          }).join("")}
        </div>
      `;
    } else if (agRows.length === 1) {
      const { dev, data } = agRows[0];
      html += `<div class="hm-dev-section">${renderSparseDeviceCardHtml(dev, data, "antigravity")}</div>`;
    }

    // 3. Unified cross-device balance ledger (sorted by Agent name so same-Agent balances group together)
    if (balanceRows.length) {
      balanceRows.sort((a, b) => String(a.ag.name || "").localeCompare(String(b.ag.name || "")));
      html += `
        <div class="hm-ledger-card">
          ${balanceRows.map(({ dev, ag, info }) => {
            const subLine = walletSublineText(info);
            const isZero = info.balanceLevel === "crit" || Number(info.credits || 0) <= 0;
            return `
            <button class="hm-ledger-row" type="button" data-talk-agent="${escapeHtml(ag.id)}" data-talk-dev="${escapeHtml(dev.id)}">
              <div class="hm-ledger-left">
                <span class="hm-agent-ico sm">${iconHtml(ag.icon, ag.name)}</span>
                <div class="hm-ledger-meta">
                  <span class="hm-ledger-name">${escapeHtml(ag.name)} <span class="hm-dev-chip">${escapeHtml(getDeviceDisplayName(dev))}</span></span>
                  ${subLine ? `<span class="hm-ledger-sub">${escapeHtml(subLine)}</span>` : ""}
                </div>
              </div>
              <span class="hm-ledger-amt mono ${isZero ? "is-zero" : ""}">${escapeHtml(info.displayVal || "")}</span>
            </button>
          `;
          }).join("")}
        </div>
      `;
    }

    // 4. Shared quick-launch strip (sorted by Agent name)
    if (quickRows.length) {
      quickRows.sort((a, b) => String(a.ag.name || "").localeCompare(String(b.ag.name || "")));
      html += `
        <div class="hm-quick-strip">
          ${quickRows.map(({ dev, ag }) => `
            <button class="hm-quick-chip" type="button" data-talk-agent="${escapeHtml(ag.id)}" data-talk-dev="${escapeHtml(dev.id)}">
              <span class="hm-quick-ico">${iconHtml(ag.icon, ag.name)}</span>
              <span>${escapeHtml(ag.name)}</span>
              <span class="hm-quick-dev">· ${escapeHtml(getDeviceDisplayName(dev))}</span>
            </button>
          `).join("")}
        </div>
      `;
    }

    // 5. Offline devices at bottom
    if (offlineDevs.length) {
      html += offlineDevs.map((dev) => renderOfflineDeviceCardHtml(dev)).join("");
    }

    return html;
  }

  function bindHomeCanvasActions(canvas) {
    if (!canvas) return;
    canvas.querySelectorAll("[data-open-agent-manager]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        switchTab("settings");
        switchSettingsCat("devices", false);
        setTimeout(() => {
          const el = $("agentToggleList");
          if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
        }, 120);
      });
    });

    canvas.querySelectorAll("[data-talk-agent]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        haptic("click");
        const targetAgent = btn.dataset.talkAgent;
        const targetDevId = btn.dataset.talkDev || "";
        if (targetDevId && targetDevId !== state.activeDeviceId) {
          const targetDev = getVisibleDevices().find((d) => d.id === targetDevId);
          if (targetDev) {
            await switchToDeviceInstant(targetDev);
          }
        }
        state.agent = targetAgent;
        prefSet("selected_agent", state.agent);
        renderAgentSwitcher();
        switchTab("voice");
      });
    });

    canvas.querySelectorAll("[data-hm-retry]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        haptic("click");
        const dev = getVisibleDevices().find((d) => d.id === btn.dataset.hmRetry);
        if (!dev) return;
        const found = await probeDevice(dev);
        if (found) {
          const entry = recordPoolOnline(found);
          await prewarmDeviceQuotas(entry, true);
          showSnack(t("quota.refreshed"));
        } else {
          showSnack(t("common.disconnected"));
        }
        renderHomeAllDevicesOverview();
      });
    });

    canvas.querySelectorAll("[data-hm-scan]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        launchQrScanner();
      });
    });
  }

  function renderHomeAllDevicesOverview() {
    const visible = getVisibleDevices();
    const vs = $("homeViewSwitch");
    if (vs) {
      vs.hidden = false;
      vs.querySelectorAll("[data-home-group]").forEach((b) => {
        b.classList.toggle("active", b.dataset.homeGroup === state.homeGroupBy);
      });
    }
    syncHomeConnPill();
    const onlineCnt = visible.filter((dev) => {
      const pool = state.hostPool.get(dev.id);
      return (dev.id === state.activeDeviceId && !!state.activeBaseUrl) || !!(pool && pool.online);
    }).length;
    if ($("hostSummary")) {
      $("hostSummary").textContent = t("home.online_count", { online: onlineCnt, total: visible.length });
    }
    const latestSync = (state.quotas && state.quotas.fetched_at_label) || (() => {
      const d = new Date();
      return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
    })();
    if ($("lastSyncTime")) $("lastSyncTime").textContent = t("conn.synced_at", { time: latestSync });

    const canvas = $("quotaCanvas");
    if (!canvas) return;
    if (onlineCnt === 0 && !visible.some((d) => { const p = state.hostPool.get(d.id); return p && p.quotas; })) {
      // All paired devices offline with no cached quotas -> show clean reconnect/scan card
      renderQuotas(null);
      return;
    }
    const bodyHtml = state.homeGroupBy === "agent"
      ? renderHomeByAgentHtml(visible)
      : renderHomeByDeviceHtml(visible);
    canvas.innerHTML = `<div class="hm-multi-root">${bodyHtml}</div>`;
    bindHomeCanvasActions(canvas);
    updateTalkHud();
    if (state.deskMode) renderDeskMode();
  }

  async function refreshAllDevicesQuotas(force) {
    const visible = getVisibleDevices();
    if (!visible.length) return;
    await refreshAllHostsPool(false);
    await Promise.all(visible.map(async (dev) => {
      if (dev.id === state.activeDeviceId && state.activeBaseUrl) {
        await fetchQuotas(!!force);
      } else {
        const entry = state.hostPool.get(dev.id);
        if (entry && entry.online) {
          await prewarmDeviceQuotas(entry, !!force);
        }
      }
    }));
    if (isHomeAllDevicesMode()) {
      renderHomeAllDevicesOverview();
    }
  }

  function renderQuotas(data) {
    state.quotas = data;
    dismissBootOverlay(false);
    const vs = $("homeViewSwitch");
    if (!data || typeof data !== "object") {
      // In All-Devices mode, if ANY other paired device is online/cached, keep rendering the overview
      // instead of blanking the whole Home screen just because the active device went offline.
      if (isHomeAllDevicesMode()) {
        const hasAnyOther = getVisibleDevices().some((d) => {
          const p = state.hostPool.get(d.id);
          return p && (p.online || p.quotas);
        });
        if (hasAnyOther) {
          renderHomeAllDevicesOverview();
          return;
        }
      }
      if (vs) vs.hidden = true;
      syncHomeConnPill();
      if ($("hostSummary")) $("hostSummary").textContent = state.activeTransport || t("common.disconnected");
      if ($("lastSyncTime")) $("lastSyncTime").textContent = t("conn.synced_at", { time: "--:--:--" });
      const canvas = $("quotaCanvas");
      if (canvas) {
        const activeDev = getActiveDevice();
        const titleTxt = (activeDev && activeDev._authFailed)
          ? `${getDeviceDisplayName(activeDev)} · ${t("auth.re_pair_short")}`
          : t("net.offline_banner_title");
        canvas.innerHTML = `
          <div class="onboard-card" style="margin-top:8px;">
            <div class="onboard-hero-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <rect x="3" y="4" width="18" height="12" rx="2"></rect>
                <path d="M8 20h8M12 16v4"></path>
              </svg>
            </div>
            <h2 class="onboard-title">${escapeHtml(titleTxt)}</h2>
            <p class="onboard-sub">${escapeHtml(t("net.offline_banner_sub"))}</p>
            <button type="button" class="onboard-cta" data-offline-scan="1">${escapeHtml(t("onboard.scan_cta"))}</button>
            <div class="onboard-links" style="margin-top:10px;">
              <button type="button" class="onboard-link-btn" data-offline-retry="1">${escapeHtml(t("onboard.retry_btn"))}</button>
              <span class="onboard-link-dot" aria-hidden="true">·</span>
              <button type="button" class="onboard-link-btn" data-offline-manual="1">${escapeHtml(t("onboard.manual_link"))}</button>
            </div>
          </div>
        `;
        const scanBtn = canvas.querySelector("[data-offline-scan]");
        const retryBtn = canvas.querySelector("[data-offline-retry]");
        const manualBtn = canvas.querySelector("[data-offline-manual]");
        if (scanBtn) scanBtn.addEventListener("click", () => { haptic("click"); launchQrScanner(); });
        if (retryBtn) retryBtn.addEventListener("click", () => { haptic("click"); connectAndSync(true); });
        if (manualBtn) manualBtn.addEventListener("click", () => { haptic("click"); openManualDeviceAdd(); });
      }
      return;
    }
    if (isHomeAllDevicesMode()) {
      renderHomeAllDevicesOverview();
      return;
    }
    if (vs) vs.hidden = true;
    syncHomeConnPill();
    $("hostSummary").textContent = state.activeTransport || t("common.connected");
    $("lastSyncTime").textContent = t("conn.synced_at", { time: data.fetched_at_label || "--:--:--" });

    const canvas = $("quotaCanvas");
    if (state.skinChoice === "agentpager") canvas.innerHTML = renderAgentPagerLayout(data);
    else if (state.skinChoice === "taste") canvas.innerHTML = renderTasteLayout(data);
    else if (state.skinChoice === "impeccable") canvas.innerHTML = renderSwissLayout(data);
    else canvas.innerHTML = renderClassicLayout(data);

    // Pure visual breathing-room watermark when Home has few enabled Agents
    if ((state.enabledAgents || []).length <= 3) {
      const wm = document.createElement("div");
      wm.className = "home-sparse-watermark";
      wm.innerHTML = `
        <div class="home-watermark-art" aria-hidden="true">
          <svg viewBox="10 10 46 42" fill="none">
            <rect x="14.5" y="29" width="4.8" height="11.5" rx="2.4" stroke="currentColor" stroke-width="0.95" stroke-dasharray="2.1 1.9"></rect>
            <rect x="22" y="23" width="4.8" height="21" rx="2.4" stroke="currentColor" stroke-width="0.95" stroke-dasharray="2.1 1.9"></rect>
            <rect x="29.5" y="19" width="4.8" height="28" rx="2.4" stroke="currentColor" stroke-width="0.95" stroke-dasharray="2.1 1.9"></rect>
            <rect x="37" y="24.5" width="4.8" height="19.5" rx="2.4" stroke="currentColor" stroke-width="0.95" stroke-dasharray="2.1 1.9"></rect>
            <rect x="44.5" y="31.5" width="4.8" height="11" rx="2.4" stroke="currentColor" stroke-width="0.95" stroke-dasharray="2.1 1.9"></rect>
            <path d="M51 14L38.5 19.8L44.2 22.1L46.4 27.6L51 14Z" stroke="currentColor" stroke-width="0.95" stroke-linejoin="round" stroke-dasharray="2.1 1.9"></path>
          </svg>
        </div>
        <button type="button" class="home-watermark-link" data-open-agent-manager="1">${escapeHtml(t("home.manage_agents_link"))}</button>
      `;
      canvas.appendChild(wm);
    }

    bindHomeCanvasActions(canvas);

    updateTalkHud();
    if (state.deskMode) renderDeskMode();
  }

  async function fetchQuotas(force) {
    if (!state.activeBaseUrl) return;
    const reqSeq = state.deviceSwitchSeq;
    const reqDevId = state.activeDeviceId;
    const reqBaseUrl = state.activeBaseUrl;
    try {
      const data = await apiJson("/api/quotas" + (force ? "?force=1" : ""), { timeoutMs: 35000 });
      if (reqSeq !== state.deviceSwitchSeq || reqDevId !== state.activeDeviceId || reqBaseUrl !== state.activeBaseUrl) {
        return;
      }
      const activePool = state.hostPool.get(reqDevId);
      if (activePool) {
        activePool.quotas = data;
        activePool.quotasFetchedAt = Date.now();
      }
      renderQuotas(data);
      hideBanner();
      if (force) showSnack(t("quota.refreshed"));
    } catch (err) {
      if (reqSeq === state.deviceSwitchSeq && reqDevId === state.activeDeviceId) {
        showBanner("刷新额度失败", String(err.message || err), true);
      }
    }
  }

  /* ==================== LIVE AGENT SESSIONS MONITOR ==================== */
  function formatElapsedSec(sec) {
    const s = Math.max(0, Math.floor(Number(sec || 0)));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${h}:${pad(m)}:${pad(r)}` : `${pad(m)}:${pad(r)}`;
  }

  function formatRelativeAge(epochSec) {
    if (!epochSec) return "--";
    const diff = Math.max(0, Math.floor(Date.now() / 1000 - Number(epochSec)));
    if (diff < 15) return t("time.just_now");
    if (diff < 60) return t("time.sec_ago", { n: diff });
    const m = Math.floor(diff / 60);
    if (m < 60) return t("time.min_ago", { n: m });
    const h = Math.floor(m / 60);
    if (h < 24) return t("time.hour_ago", { n: h });
    return t("time.day_ago", { n: Math.floor(h / 24) });
  }

  function formatCompactTok(tok) {
    if (!tok || typeof tok !== "number") return "";
    if (tok >= 1000000) return (tok / 1000000).toFixed(1) + "M";
    if (tok >= 1000) return (tok / 1000).toFixed(1) + "k";
    return String(tok);
  }

  function sessionTone(sess) {
    const lc = sess.lifecycle || "idle";
    if (lc === "waiting_approval" || lc === "waiting_answer") return "amber";
    if (lc === "running") {
      const act = sess.activity || "thinking";
      if (act === "executing") return "orange";
      if (act === "editing") return "blue";
      return "cyan";
    }
    if (lc === "succeeded") return "green";
    if (lc === "interrupted" || lc === "failed") return "red";
    return "muted";
  }

  function sessionStatusText(sess) {
    const lc = sess.lifecycle || "idle";
    if (lc === "waiting_approval" || lc === "waiting_answer") return t("act.status.waiting");
    if (lc === "running") {
      return ({
        thinking: t("act.status.thinking"),
        executing: t("act.status.executing"),
        editing: t("act.status.editing"),
      })[sess.activity] || t("act.running");
    }
    if (lc === "succeeded") return t("act.status.done");
    if (lc === "interrupted") return t("act.status.interrupted");
    if (lc === "failed") return t("act.status.failed");
    return t("act.status.idle");
  }

  function sessionCardHtml(sess, compact, showHostTag) {
    const tone = sessionTone(sess);
    const active = sess.lifecycle === "running" || sess.lifecycle === "waiting_approval" || sess.lifecycle === "waiting_answer";
    const cardKey = sess._globalKey || sess.id;
    const expanded = state.expandedSessionIds.has(cardKey);
    const tokTotal = sess.token_usage && sess.token_usage.total ? formatCompactTok(sess.token_usage.total) : "";
    const timeBadge = active ? formatElapsedSec(sess.elapsed_sec) : formatRelativeAge(sess.updated_at_epoch);
    const tokLine = sess.token_usage
      ? `IN ${formatCompactTok(sess.token_usage.input || 0)} · CACHE ${formatCompactTok(sess.token_usage.cached || 0)} · OUT ${formatCompactTok(sess.token_usage.output || 0)}`
      : "";
    const hostBadge = (showHostTag && sess._deviceName)
      ? `<span class="sess-host-tag">${escapeHtml(sess._deviceName)}</span>`
      : "";
    const devIdAttr = escapeHtml(sess._deviceId || state.activeDeviceId || "");
    const agentAttr = escapeHtml(sess.agent || "");
    // Queues live on the host bridge that owns the session; don't attach a
    // local queue to a card coming from another paired device.
    const queueOwnerOk = !sess._deviceId || !state.activeDeviceId || sess._deviceId === state.activeDeviceId;
    const queueHtml = queueOwnerOk ? queueBoxHtml(sess, getQueuedMessagesForSession(sess)) : "";
    const unread = isSessionUnread(sess);
    return `
      <article class="session-row ${expanded ? "expanded" : ""} ${active ? "is-live" : ""} ${unread ? "is-unread" : ""}" data-sess-id="${escapeHtml(cardKey)}">
        <button class="session-row-btn" type="button" data-toggle-sess="${escapeHtml(cardKey)}" data-raw-sess-id="${escapeHtml(sess.id)}">
          <canvas class="px-core-canvas sm" data-core-key="act:${escapeHtml(cardKey)}" data-lc="${escapeHtml(sess.lifecycle || "idle")}" data-act="${escapeHtml(sess.activity || "thinking")}" aria-hidden="true"></canvas>
          <span class="sess-main">
            <span class="sess-top-line">
              ${unread ? `<span class="sess-unread-dot" aria-hidden="true"></span>` : ""}
              <span class="sess-title">${escapeHtml(getSessionDisplayTitle(sess.id, sess.title) || t("common.unnamed_session"))}</span>
              <span class="sess-status-chip" data-tone="${tone}">${escapeHtml(sessionStatusText(sess))}</span>
            </span>
            ${sess.user_prompt ? `<span class="sess-prompt">${escapeHtml(t("desk.you_prefix"))}${escapeHtml(sess.user_prompt)}</span>` : ""}
            <span class="sess-step" data-tone="${tone}">${escapeHtml(sess.latest_step || "")}</span>
            <span class="sess-meta-row mono">
              ${hostBadge}
              ${!compact ? `<span class="sess-agent-tag" data-agent="${escapeHtml(sess.agent)}">${escapeHtml(sess.agent_name || sess.agent)}</span>` : ""}
              ${sess.project ? `<span class="sess-proj-tag">${escapeHtml(sess.project === "未归类对话" ? t("common.ungrouped") : sess.project)}</span>` : ""}
              ${tokTotal ? `<span>${tokTotal} tok</span>` : ""}
              <span>${escapeHtml(timeBadge)}</span>
            </span>
          </span>
        </button>
        ${queueHtml}
        ${expanded ? `
          <div class="sess-details">
            ${sess.user_prompt ? `<div class="sess-detail-line"><span class="sess-dk">${escapeHtml(t("activity.dk_input"))}</span><span class="sess-dv">${escapeHtml(sess.user_prompt)}</span></div>` : ""}
            ${sess.reply_preview ? `<div class="sess-detail-line"><span class="sess-dk">${escapeHtml(t("activity.dk_reply"))}</span><span class="sess-dv">${escapeHtml(sess.reply_preview)}</span></div>` : ""}
            ${sess.model ? `<div class="sess-detail-line"><span class="sess-dk">${escapeHtml(t("activity.dk_model"))}</span><span class="sess-dv mono">${escapeHtml(sess.model)}</span></div>` : ""}
            ${tokLine ? `<div class="sess-detail-line"><span class="sess-dk">TOKEN</span><span class="sess-dv mono">${escapeHtml(tokLine)}</span></div>` : ""}
            ${!compact ? `
              <div class="sess-detail-actions">
                <button class="btn-mini" type="button" data-jump-agent="${escapeHtml(sess.agent)}" data-jump-session="${escapeHtml(sess.id)}" data-jump-title="${escapeHtml(sess.title || "")}" data-jump-dev="${devIdAttr}">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>
                  <span>${escapeHtml(t("act.enter_chat"))}</span>
                </button>
              </div>
            ` : ""}
          </div>
        ` : ""}
      </article>
    `;
  }

  function bindSessionCardInteractions(container) {
    if (!container) return;
    container.querySelectorAll("[data-toggle-sess]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        const sid = btn.dataset.toggleSess;
        const rawSid = btn.dataset.rawSessId || sid;
        markSessionRead(rawSid);
        if (state.expandedSessionIds.has(sid)) state.expandedSessionIds.delete(sid);
        else state.expandedSessionIds.add(sid);
        renderActivityView();
        renderAgentSessionsPanel();
      });
    });
    container.querySelectorAll("[data-read-full-sess]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        haptic("click");
        openReplyReader(
          btn.dataset.readFullSess,
          btn.dataset.readFullTitle || "",
          btn.dataset.readFullAgent || state.agent,
          btn.dataset.readFullDev || state.activeDeviceId
        );
      });
    });

    container.querySelectorAll("[data-jump-agent]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        haptic("click");
        const aid = btn.dataset.jumpAgent;
        const jSid = btn.dataset.jumpSession || "";
        const jTitle = btn.dataset.jumpTitle || "";
        const jDevId = btn.dataset.jumpDev || "";
        if (jDevId && jDevId !== state.activeDeviceId) {
          const targetDev = getVisibleDevices().find((d) => d.id === jDevId);
          if (targetDev) {
            await switchToDeviceInstant(targetDev);
          }
        }
        if (!state.enabledAgents.includes(aid)) {
          state.enabledAgents.push(aid);
          saveEnabledAgents();
        }
        saveSelectedAgent(aid);
        if (jSid) {
          setSelectedSession(aid, { id: jSid, title: jTitle || aid });
        }
        renderAgentSwitcher();
        if (state.inputMode === "immersive" && jSid) {
          switchTab("voice");
          openReplyReader(jSid, jTitle || aid, aid, jDevId || state.activeDeviceId, { immersive: true });
          return;
        }
        switchTab("voice");
      });
    });
  }

  function lifecycleSortRank(sess) {
    const lc = (sess && typeof sess === "object") ? sess.lifecycle : sess;
    if (lc === "waiting_approval" || lc === "waiting_answer") return 0;
    if (lc === "running") return 1;
    // All non-active sessions (succeeded, interrupted, idle) share the same rank
    // and sort purely by most recent updated_at_epoch — matching desktop clients.
    return 2;
  }

  function getAllDevicesSessionsBundle() {
    const visible = getVisibleDevices();
    const devMap = new Map(visible.map((d) => [d.id, d]));
    const sessions = [];
    const byAgent = {};
    const byDevice = {};
    let running = 0;
    let waiting = 0;
    let succeeded = 0;
    let latestLabel = "--:--:--";
    let latestEpoch = 0;
    let onlineHosts = 0;

    visible.forEach((dev) => {
      const pool = state.hostPool.get(dev.id);
      const isOnline = (dev.id === state.activeDeviceId && !!state.activeBaseUrl) || !!(pool && pool.online);
      if (isOnline) onlineHosts += 1;
      const devName = getDeviceDisplayName(dev);
      const data = state.sessionsByDevice.get(dev.id) || (dev.id === state.activeDeviceId ? state.sessionsData : null);
      if (!data) return;
      if (data.updated_at_epoch && data.updated_at_epoch >= latestEpoch) {
        latestEpoch = data.updated_at_epoch;
        latestLabel = data.updated_at_label || latestLabel;
      }
      const list = Array.isArray(data.sessions) ? data.sessions : [];
      byDevice[dev.id] = { id: dev.id, name: devName, online: isOnline, total: list.length, running: 0, waiting: 0 };
      list.forEach((s) => {
        const enriched = {
          ...s,
          _deviceId: dev.id,
          _deviceName: devName,
          _globalKey: `${dev.id}::${s.id}`,
        };
        sessions.push(enriched);
        const lc = s.lifecycle || "idle";
        const aid = s.agent || "unknown";
        if (!byAgent[aid]) byAgent[aid] = { total: 0, running: 0, waiting: 0 };
        byAgent[aid].total += 1;
        if (lc === "waiting_approval" || lc === "waiting_answer") {
          waiting += 1;
          byAgent[aid].waiting += 1;
          byDevice[dev.id].waiting += 1;
        } else if (lc === "running") {
          running += 1;
          byAgent[aid].running += 1;
          byDevice[dev.id].running += 1;
        } else if (lc === "succeeded") {
          succeeded += 1;
        }
      });
    });

    const nowEpochSort = Math.floor(Date.now() / 1000);
    sessions.sort((a, b) => {
      const rDiff = lifecycleSortRank(a, nowEpochSort) - lifecycleSortRank(b, nowEpochSort);
      if (rDiff !== 0) return rDiff;
      return Number(b.updated_at_epoch || 0) - Number(a.updated_at_epoch || 0);
    });

    return {
      hasData: sessions.length > 0 || Object.keys(byDevice).length > 0,
      deviceCount: visible.length,
      onlineHosts,
      updated_at_label: latestLabel,
      sessions,
      summary: {
        total: sessions.length,
        running,
        waiting,
        succeeded,
        by_agent: byAgent,
        by_device: byDevice,
      },
      devMap,
    };
  }

  function renderActivityView() {
    if (!hasAnyPairedDevice()) {
      const badge = $("navActivityBadge");
      if (badge) badge.hidden = true;
      syncZeroDeviceOnboarding();
      return;
    }
    const bundle = getAllDevicesSessionsBundle();
    const listEl = $("activitySessionList");
    const sum = bundle.summary;
    const activeTotal = (sum.running || 0) + (sum.waiting || 0);

    const badge = $("navActivityBadge");
    if (badge) {
      badge.hidden = activeTotal <= 0;
      badge.textContent = String(activeTotal);
      badge.dataset.tone = sum.waiting > 0 ? "wait" : "run";
    }

    if ($("kpiRunning")) $("kpiRunning").textContent = String(sum.running || 0);
    if ($("kpiWaiting")) $("kpiWaiting").textContent = String(sum.waiting || 0);
    if ($("kpiDone")) $("kpiDone").textContent = String(sum.finished ?? sum.succeeded ?? 0);
    if ($("activitySyncTime")) {
      $("activitySyncTime").textContent = bundle.hasData ? (bundle.updated_at_label || "") : "";
    }

    // Update clickable status filter pills (all / running / waiting / done)
    const statusFilter = state.activityStatusFilter || "all";
    document.querySelectorAll("[data-act-status]").forEach((btn) => {
      const on = btn.dataset.actStatus === statusFilter;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    });

    // Lightweight funnel device filter button + custom Bottom Sheet (only when 2+ devices exist)
    const devBtn = $("activityDevFilterBtn");
    const devLbl = $("activityDevFilterLabel");
    const visibleDevs = getVisibleDevices();
    const showHostBadges = visibleDevs.length > 1;
    if (devBtn) {
      if (visibleDevs.length > 1) {
        devBtn.hidden = false;
        if (state.activityDeviceFilter !== "all" && !visibleDevs.some((d) => d.id === state.activityDeviceFilter)) {
          state.activityDeviceFilter = "all";
        }
        const activeDevObj = state.activityDeviceFilter !== "all"
          ? visibleDevs.find((d) => d.id === state.activityDeviceFilter)
          : null;
        devBtn.classList.toggle("is-filtered", !!activeDevObj);
        if (devLbl) devLbl.textContent = activeDevObj ? getDeviceDisplayName(activeDevObj) : "";
      } else {
        devBtn.hidden = true;
        state.activityDeviceFilter = "all";
      }
    }

    const devScopedSessions = state.activityDeviceFilter === "all"
      ? bundle.sessions
      : bundle.sessions.filter((s) => s._deviceId === state.activityDeviceFilter);

    const filtered = devScopedSessions.filter((s) => {
      if (statusFilter === "running") return s.lifecycle === "running";
      if (statusFilter === "waiting") return s.lifecycle === "waiting_approval" || s.lifecycle === "waiting_answer";
      if (statusFilter === "done") return s.lifecycle !== "running" && s.lifecycle !== "waiting_approval" && s.lifecycle !== "waiting_answer";
      return true;
    });

    if (!listEl) return;
    if (!bundle.hasData) {
      listEl.innerHTML = `<p class="session-empty">${escapeHtml(t("activity.empty_offline"))}</p>`;
      return;
    }

    if (!filtered.length) {
      listEl.innerHTML = `<p class="session-empty">${escapeHtml(t("activity.empty_48h"))}</p>`;
      return;
    }
    listEl.innerHTML = filtered.map((s) => sessionCardHtml(s, false, showHostBadges)).join("");
    bindSessionCardInteractions(listEl);
    syncPixelCoreCanvases();
  }

  function openActivityDevSheet() {
    const sheet = $("activityDevSheet");
    const list = $("activityDevSheetList");
    if (!sheet || !list) return;
    const bundle = getAllDevicesSessionsBundle();
    const sum = bundle.summary || {};
    const byDev = sum.by_device || {};
    const visibleDevs = getVisibleDevices();
    list.innerHTML = [
      `<button type="button" class="act-dev-sheet-row ${state.activityDeviceFilter === "all" ? "active" : ""}" data-sheet-dev="all"><span>${escapeHtml(t("activity.all_devices_chip", { n: sum.total || 0 }))}</span><span class="act-dev-sheet-meta">${state.activityDeviceFilter === "all" ? "✓" : ""}</span></button>`,
      ...visibleDevs.map((dev) => {
        const st = byDev[dev.id] || { total: 0, running: 0, waiting: 0 };
        const name = getDeviceDisplayName(dev);
        const meta = st.waiting > 0
          ? t("activity.chip_wait", { n: st.waiting })
          : (st.running > 0 ? t("activity.chip_run", { n: st.running }) : `${st.total}`);
        const on = state.activityDeviceFilter === dev.id;
        return `<button type="button" class="act-dev-sheet-row ${on ? "active" : ""}" data-sheet-dev="${escapeHtml(dev.id)}"><span>${escapeHtml(name)}</span><span class="act-dev-sheet-meta">${escapeHtml(meta)}${on ? " · ✓" : ""}</span></button>`;
      }),
    ].join("");
    list.querySelectorAll("[data-sheet-dev]").forEach((row) => {
      row.addEventListener("click", () => {
        haptic("click");
        state.activityDeviceFilter = row.dataset.sheetDev || "all";
        sheet.hidden = true;
        renderActivityView();
      });
    });
    sheet.hidden = false;
  }

  function shortModelLabel(model) {
    const m = String(model || "").trim();
    if (!m) return "";
    return m.length > 22 ? m.slice(0, 21) + "…" : m;
  }

  function stripProjectPrefixFromTitle(title, projectName) {
    const raw = String(title || "").trim();
    const proj = String(projectName || "").trim();
    if (!raw || !proj) return raw;
    const rawLow = raw.toLowerCase();
    const projLow = proj.toLowerCase();
    if (!rawLow.startsWith(projLow)) return raw;
    const rest = raw.slice(proj.length).replace(/^\s*[·|—–\-/:]\s*/, "").trim();
    return rest || raw;
  }

  function miniSessionRowHtml(sess, opts) {
    const selectable = !!(opts && opts.selectable);
    const selected = state.inputMode === "immersive" ? false : !!(opts && opts.selected);
    const tone = sessionTone(sess);
    const active = sess.lifecycle === "running" || sess.lifecycle === "waiting_approval" || sess.lifecycle === "waiting_answer";
    const timeBadge = active ? formatElapsedSec(sess.elapsed_sec) : formatRelativeAge(sess.updated_at_epoch);
    const statusTxt = sessionStatusText(sess);
    const cls = [
      "mini-sess-row",
      active ? "is-live" : "",
      selectable ? "is-selectable" : "",
      selected ? "is-selected" : "",
    ].filter(Boolean).join(" ");
    const attrStr = selectable
      ? ` data-select-sess="${escapeHtml(sess.id)}" data-select-title="${escapeHtml(sess.title || "未命名会话")}" role="button" tabindex="0" aria-pressed="${selected ? "true" : "false"}"`
      : "";

    let detailHtml = `<div class="mini-sess-step">${escapeHtml(sess.latest_step || sess.user_prompt || "")}</div>`;
    if (selected) {
      const tokTotal = sess.token_usage && sess.token_usage.total ? `${formatCompactTok(sess.token_usage.total)} tok` : "";
      const modelShort = shortModelLabel(sess.model);
      const metaParts = [
        `<span class="mini-sess-meta-state" data-tone="${tone}">${escapeHtml(statusTxt)} · ${escapeHtml(timeBadge)}</span>`,
        modelShort ? `<span>${escapeHtml(modelShort)}</span>` : "",
        tokTotal ? `<span>${escapeHtml(tokTotal)}</span>` : "",
      ].filter(Boolean);

      const userPrompt = (sess.user_prompt || "").trim();
      const aiSummary = (sess.reply_tail || sess.reply_preview || "").trim();
      const aiLabel = sess.reply_is_tail ? t("sessions.ai_tail") : t("sessions.ai_latest");
      const isFailed = sess.lifecycle === "failed";
      const liveStep = (active || isFailed) ? (sess.latest_step || "").trim() : "";

      const fullAttrs = `data-read-full-sess="${escapeHtml(sess.id)}" data-read-full-title="${escapeHtml(sess.title || "")}" data-read-full-agent="${escapeHtml(sess.agent)}"`;
      const fullLinkHtml = `<span class="mini-sess-full-link"><span>${escapeHtml(t("input.expand_full"))}</span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"></path></svg></span>`;

      const showLiveStep = Boolean(liveStep && liveStep !== aiSummary);
      const fullOnAi = Boolean(aiSummary);
      const fullOnLive = !fullOnAi && showLiveStep;
      const fullOnUser = !fullOnAi && !showLiveStep && Boolean(userPrompt);

      const blocks = [];
      if (userPrompt) {
        blocks.push(`
          <div class="mini-sess-quote"${fullOnUser ? ` ${fullAttrs} role="button" tabindex="0"` : ""}>
            <div class="mini-sess-quote-head"><span class="mini-sess-qtag">${escapeHtml(t("sessions.you_sent"))}</span>${fullOnUser ? fullLinkHtml : ""}</div>
            <div class="mini-sess-qtext is-user">${escapeHtml(userPrompt)}</div>
          </div>
        `);
      }
      if (showLiveStep) {
        const stepTagLabel = isFailed ? t("sessions.error_detail") : t("sessions.current_step");
        blocks.push(`
          <div class="mini-sess-quote"${fullOnLive ? ` ${fullAttrs} role="button" tabindex="0"` : ""}>
            <div class="mini-sess-quote-head"><span class="mini-sess-qtag" data-kind="${isFailed ? "err" : "step"}">${escapeHtml(stepTagLabel)}</span>${fullOnLive ? fullLinkHtml : ""}</div>
            <div class="mini-sess-qtext">${escapeHtml(liveStep)}</div>
          </div>
        `);
      }
      if (aiSummary) {
        blocks.push(`
          <div class="mini-sess-quote is-ai" ${fullAttrs} role="button" tabindex="0">
            <div class="mini-sess-quote-head"><span class="mini-sess-qtag" data-kind="ai">${aiLabel}</span>${fullLinkHtml}</div>
            <div class="mini-sess-qtext is-ai">${escapeHtml(aiSummary)}</div>
          </div>
        `);
      }
      if (!blocks.length) {
        blocks.push(`
          <div class="mini-sess-quote" ${fullAttrs} role="button" tabindex="0">
            <div class="mini-sess-quote-head"><span class="mini-sess-qtag">${escapeHtml(t("sessions.summary_tag"))}</span>${fullLinkHtml}</div>
            <div class="mini-sess-qtext">${escapeHtml(sess.latest_step || t("sessions.no_summary"))}</div>
          </div>
        `);
      }

      detailHtml = `
        <div class="mini-sess-meta mono">${metaParts.join('<span class="mini-sess-meta-dot">·</span>')}</div>
        <div class="mini-sess-detail-box" data-stop-toggle="1">
          ${blocks.join("")}
        </div>
      `;
    }

    const isRunning = String(sess.lifecycle || sess.state || "").toLowerCase() === "running";
    const isAgFailed = sess.agent === "antigravity" && String(sess.lifecycle || sess.state || "").toLowerCase() === "failed";
    const ctrlRowHtml = isRunning
      ? `<div class="sess-ctrl-row" data-stop-toggle="1">
          <span class="sess-ctrl-hint"><span class="compose-busy-dot" aria-hidden="true"></span>${escapeHtml(t("sessions.running_queue_hint"))}</span>
          <button type="button" class="compose-stop-btn" data-stop-sess="${escapeHtml(sess.id)}" data-stop-title="${escapeHtml(sess.title || "")}" aria-label="停止当前任务" title="停止当前任务">
            <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2"></rect></svg>
          </button>
        </div>`
      : (isAgFailed
        ? `<div class="sess-retry-row" data-stop-toggle="1">
            <span class="sess-retry-hint">${escapeHtml(t("sessions.retry_hint"))}</span>
            <button type="button" class="sess-retry-btn" data-retry-sess="${escapeHtml(sess.id)}" data-retry-agent="${escapeHtml(sess.agent)}" data-retry-title="${escapeHtml(sess.title || "")}">↻ ${escapeHtml(t("sessions.retry_btn"))}</button>
          </div>`
        : "");
    const queueHtml = queueBoxHtml(sess, getQueuedMessagesForSession(sess));

    const unread = !selected && isSessionUnread(sess);
    const rowCls = unread ? `${cls} is-unread` : cls;
    const groupProj = (opts && opts.groupProject) ? String(opts.groupProject) : "";
    const displayTitle = getSessionDisplayTitle(sess.id, sess.title || "", groupProj);
    const hasDraft = hasSessionDraft(sess.id, sess.agent || state.agent);
    return `
      <div class="${rowCls}"${attrStr}>
        <canvas class="px-core-canvas xs" data-core-key="mini:${escapeHtml(sess.id)}" data-lc="${escapeHtml(sess.lifecycle || "idle")}" data-act="${escapeHtml(sess.activity || "thinking")}" aria-hidden="true"></canvas>
        <div class="mini-sess-body">
          <div class="mini-sess-top">
            ${unread ? `<span class="sess-unread-dot" aria-hidden="true"></span>` : ""}
            <span class="mini-sess-title">${hasDraft ? `<span class="sess-draft-tag">[草稿]</span>` : ""}${escapeHtml(displayTitle || t("common.unnamed_session"))}</span>
            ${selected ? `<span class="mini-sess-target-tag">${escapeHtml(t("sessions.selected_tag"))}</span>` : `<span class="mini-sess-right mono" data-tone="${tone}">${escapeHtml(statusTxt)} · ${escapeHtml(timeBadge)}</span>`}
          </div>
          ${detailHtml}
          ${ctrlRowHtml}
          ${queueHtml}
        </div>
      </div>
    `;
  }

  function renderAgentSessionsPanel() {
    const ag = getAgentMeta(state.agent);
    const heading = $("agentSessionHeading");
    const pill = $("agentSessionPill");
    const listEl = $("agentSessionList");
    if (heading) heading.textContent = t("sessions.heading", { agent: ag.name });
    updateDesktopFilterUi();
    if (!listEl) return;

    const data = state.sessionsData;
    if (!data) {
      const hostLabel = state.activeHostLabel || getDeviceDisplayName(getActiveDevice());
      if (pill) { pill.textContent = state.activeBaseUrl ? t("common.loading") : t("common.disconnected"); pill.dataset.state = "idle"; }
      listEl.innerHTML = state.activeBaseUrl
        ? `<div class="vp-loading-block is-compact"><voport-loader size="40"></voport-loader><span>${escapeHtml(t("sessions.loading_host", { host: hostLabel, agent: ag.name }))}</span></div>`
        : `<p class="draft-empty">${escapeHtml(t("sessions.host_offline", { host: hostLabel }))}</p>`;
      return;
    }
    const allAgentItems = (data.sessions || []).filter((s) => s.agent === ag.id);
    const desktopItems = allAgentItems.filter((s) => s.is_desktop !== false);
    const isDesktopAgent = ag.id === "codex" || ag.id === "antigravity" || ag.id === "claude-desktop" || ag.id === "workbuddy" || ag.id === "codebuddy";
    const items = (state.desktopSessionsOnly && (isDesktopAgent || desktopItems.length > 0))
      ? desktopItems
      : allAgentItems;

    // Refresh locked session title if still present in live data
    const sel = getSelectedSession(ag.id);
    if (sel) {
      const liveMatch = allAgentItems.find((s) => s.id === sel.id);
      if (liveMatch && liveMatch.title && liveMatch.title !== sel.title) {
        sel.title = liveMatch.title;
        updateComposeMeta();
      }
    }

    const running = items.filter((s) => s.lifecycle === "running").length;
    const waiting = items.filter((s) => s.lifecycle === "waiting_approval" || s.lifecycle === "waiting_answer").length;

    if (pill) {
      if (waiting > 0) { pill.textContent = t("sessions.waiting_n", { n: waiting }); pill.dataset.state = "wait"; }
      else if (running > 0) { pill.textContent = t("sessions.running_n", { n: running }); pill.dataset.state = "run"; }
      else if (items.length > 0) { pill.textContent = t("sessions.count", { n: items.length }); pill.dataset.state = "idle"; }
      else { pill.textContent = t("common.idle"); pill.dataset.state = "idle"; }
    }

    if (!items.length) {
      const hasCliOnly = state.desktopSessionsOnly && allAgentItems.length > 0;
      const emptyTitle = hasCliOnly
        ? escapeHtml(t("sessions.empty_desktop", { agent: ag.name }))
        : escapeHtml(t("sessions.empty_recent", { agent: ag.name }));
      const emptySub = hasCliOnly
        ? t("sessions.empty_desktop_hint", { n: allAgentItems.length })
        : t("sessions.empty_new_hint");
      listEl.innerHTML = `
        <div class="sess-empty-state">
          <div class="sess-empty-art" aria-hidden="true">
            <svg viewBox="10 10 46 42" fill="none">
              <rect x="14.5" y="29" width="4.8" height="11.5" rx="2.4" stroke="currentColor" stroke-width="0.95" stroke-dasharray="2.1 1.9"></rect>
              <rect x="22" y="23" width="4.8" height="21" rx="2.4" stroke="currentColor" stroke-width="0.95" stroke-dasharray="2.1 1.9"></rect>
              <rect x="29.5" y="19" width="4.8" height="28" rx="2.4" stroke="currentColor" stroke-width="0.95" stroke-dasharray="2.1 1.9"></rect>
              <rect x="37" y="24.5" width="4.8" height="19.5" rx="2.4" stroke="currentColor" stroke-width="0.95" stroke-dasharray="2.1 1.9"></rect>
              <rect x="44.5" y="31.5" width="4.8" height="11" rx="2.4" stroke="currentColor" stroke-width="0.95" stroke-dasharray="2.1 1.9"></rect>
              <path d="M51 14L38.5 19.8L44.2 22.1L46.4 27.6L51 14Z" stroke="currentColor" stroke-width="0.95" stroke-linejoin="round" stroke-dasharray="2.1 1.9"></path>
            </svg>
          </div>
          <div class="sess-empty-title">${emptyTitle}</div>
          <div class="sess-empty-sub">${emptySub}</div>
        </div>
      `;
      return;
    }
    if (state.groupSessionsByProject) {
      const groupMap = new Map();
      items.forEach((s) => {
        const proj = String(s.project || "").trim() || "未归类对话";
        if (!groupMap.has(proj)) groupMap.set(proj, []);
        groupMap.get(proj).push(s);
      });
      const extraProjs = (state.sessionsData && state.sessionsData.agent_projects && Array.isArray(state.sessionsData.agent_projects[ag.id]))
        ? state.sessionsData.agent_projects[ag.id]
        : [];
      const emptyProjMeta = new Map();
      extraProjs.forEach((p) => {
        const pname = String((p && p.name) || "").trim();
        if (!pname || pname === "未归类对话" || groupMap.has(pname)) return;
        groupMap.set(pname, []);
        emptyProjMeta.set(pname, {
          cwd: String((p && p.cwd) || "").trim(),
          ts: Number((p && p.updated_at_epoch) || 0),
        });
      });
      const groups = Array.from(groupMap.entries()).map(([proj, list]) => {
        const emptyMeta = emptyProjMeta.get(proj);
        const waitCnt = list.filter((s) => s.lifecycle === "waiting_approval" || s.lifecycle === "waiting_answer").length;
        const runCnt = list.filter((s) => s.lifecycle === "running").length;
        const unreadCnt = list.filter((s) => isSessionUnread(s)).length;
        const latestEpoch = list.length
          ? list.reduce((mx, s) => Math.max(mx, Number(s.updated_at_epoch || 0)), 0)
          : (emptyMeta ? emptyMeta.ts : 0);
        const hasSel = !!(sel && list.some((s) => s.id === sel.id));
        const isUngrouped = proj === "未归类对话";
        const cwd = list.length
          ? ((list.find((s) => s.cwd) || {}).cwd || "")
          : (emptyMeta ? emptyMeta.cwd : "");
        return { proj, list, waitCnt, runCnt, unreadCnt, latestEpoch, hasSel, isUngrouped, cwd, isEmptyProject: !!emptyMeta, key: `${ag.id}::${proj}` };
      });
      groups.sort((a, b) => {
        if ((b.waitCnt > 0) !== (a.waitCnt > 0)) return b.waitCnt > 0 ? 1 : -1;
        if ((b.runCnt > 0) !== (a.runCnt > 0)) return b.runCnt > 0 ? 1 : -1;
        if (a.isUngrouped !== b.isUngrouped) return a.isUngrouped ? 1 : -1;
        return (b.latestEpoch - a.latestEpoch) || a.proj.localeCompare(b.proj);
      });

      // Viewport-aware auto-expand: fill available session list height cleanly on first load per device+agent
      const availH = (listEl.clientHeight && listEl.clientHeight > 120)
        ? listEl.clientHeight
        : Math.max(420, Math.round((window.innerHeight || 780) - 230));
      const defaultPerGroup = groups.length === 1
        ? Math.max(3, Math.min(6, Math.floor((availH - 56) / 92)))
        : 3;
      const autoExpandKey = `${state.activeDeviceId || "none"}:${ag.id}`;
      if (groups.length > 1 && !state.autoExpandedAgents.has(autoExpandKey)) {
        state.autoExpandedAgents.add(autoExpandKey);
        let usedH = groups.length * 46;
        let opened = 0;
        for (const g of groups) {
          if (state.userCollapsedProjectGroups.has(g.key)) continue;
          if (opened === 0 || usedH < availH * 0.88) {
            state.expandedProjectGroups.add(g.key);
            usedH += Math.min(g.list.length, defaultPerGroup) * 96 + (g.list.length > defaultPerGroup ? 34 : 0);
            opened += 1;
          } else {
            break;
          }
        }
      }

      listEl.innerHTML = groups.map((g) => {
        if (g.isEmptyProject) {
          return `
          <div class="proj-group-block">
            <button type="button" class="proj-group-head" data-start-empty-proj="${escapeHtml(g.proj)}" data-start-empty-cwd="${escapeHtml(g.cwd)}" aria-label="${escapeHtml(g.proj)}">
              <span class="proj-group-left">
                <span class="proj-group-dot" data-tone="idle"></span>
                <span class="proj-group-name">${escapeHtml(g.proj)}</span>
              </span>
              <span class="proj-group-right">
                <span class="proj-group-count">${escapeHtml(t("sessions.count", { n: 0 }))}</span>
                <span class="proj-group-chev" aria-hidden="true">＋</span>
              </span>
            </button>
          </div>`;
        }
        const isOpen = (groups.length === 1 && !state.userCollapsedProjectGroups.has(g.key))
          || state.expandedProjectGroups.has(g.key)
          || g.hasSel;
        const selIdx = sel ? g.list.findIndex((s) => s.id === sel.id) : -1;
        const showAll = state.expandedProjectAll.has(g.key) || selIdx >= defaultPerGroup;
        const visibleList = showAll ? g.list : g.list.slice(0, defaultPerGroup);
        const remaining = g.list.length - visibleList.length;
        const dotTone = g.waitCnt > 0 ? "wait" : (g.runCnt > 0 ? "run" : (g.unreadCnt > 0 ? "unread" : "idle"));
        const countLabel = g.waitCnt > 0
          ? t("sessions.waiting_n", { n: g.waitCnt })
          : (g.runCnt > 0 ? t("sessions.running_n", { n: g.runCnt }) : t("sessions.count", { n: g.list.length }));
        let moreBtnHtml = "";
        if (g.list.length > defaultPerGroup) {
          moreBtnHtml = remaining > 0
            ? `<button type="button" class="proj-group-more" data-proj-more="${escapeHtml(g.key)}">${escapeHtml(t("sessions.show_more", { more: remaining, total: g.list.length }))} ▾</button>`
            : `<button type="button" class="proj-group-more is-expanded" data-proj-more="${escapeHtml(g.key)}">${escapeHtml(t("sessions.collapse", { n: defaultPerGroup }))} ▴</button>`;
        }
        const rowsHtml = isOpen
          ? `<div class="proj-group-items">${visibleList.map((s) => miniSessionRowHtml(s, { selectable: true, selected: !!(sel && sel.id === s.id), groupProject: g.isUngrouped ? "" : g.proj })).join("")}${moreBtnHtml}</div>`
          : "";
        return `
          <div class="proj-group-block${isOpen ? " is-open" : ""}">
            <button type="button" class="proj-group-head${isOpen ? " is-open" : ""}${g.runCnt > 0 ? " is-live" : ""}${g.unreadCnt > 0 && g.waitCnt === 0 && g.runCnt === 0 ? " is-unread" : ""}" data-toggle-proj="${escapeHtml(g.key)}" aria-expanded="${isOpen ? "true" : "false"}">
              <span class="proj-group-left">
                <span class="proj-group-dot" data-tone="${dotTone}"></span>
                <span class="proj-group-name">${escapeHtml(g.isUngrouped ? t("common.ungrouped") : g.proj)}</span>
              </span>
              <span class="proj-group-right">
                <span class="proj-group-count">${escapeHtml(countLabel)}</span>
                <span class="proj-group-chev">▾</span>
              </span>
            </button>
            ${rowsHtml}
          </div>`;
      }).join("");
      listEl.querySelectorAll("[data-start-empty-proj]").forEach((btn) => {
        btn.addEventListener("click", () => {
          haptic("click");
          const proj = btn.dataset.startEmptyProj || "未归类对话";
          const cwd = btn.dataset.startEmptyCwd || "";
          setNewSessionDraft(state.agent, { project: proj, cwd });
          const ta = $("manualText");
          if (ta) { ta.focus(); scrollFocusedInputIntoView(); }
        });
      });
      listEl.querySelectorAll("[data-toggle-proj]").forEach((btn) => {
        btn.addEventListener("click", () => {
          haptic("click");
          const key = btn.dataset.toggleProj;
          const prevScroll = listEl.scrollTop;
          const isCurrentlyOpen = btn.classList.contains("is-open");
          if (isCurrentlyOpen) {
            state.expandedProjectGroups.delete(key);
            state.expandedProjectAll.delete(key);
            state.userCollapsedProjectGroups.add(key);
          } else {
            state.expandedProjectGroups.add(key);
            state.userCollapsedProjectGroups.delete(key);
          }
          renderAgentSessionsPanel();
          try { listEl.scrollTop = prevScroll; } catch (_) {}
        });
      });
      listEl.querySelectorAll("[data-proj-more]").forEach((btn) => {
        btn.addEventListener("click", () => {
          haptic("click");
          const key = btn.dataset.projMore;
          const prevScroll = listEl.scrollTop;
          if (state.expandedProjectAll.has(key)) {
            state.expandedProjectAll.delete(key);
          } else {
            state.expandedProjectAll.add(key);
          }
          renderAgentSessionsPanel();
          try { listEl.scrollTop = prevScroll; } catch (_) {}
        });
      });
    } else {
      listEl.innerHTML = items
        .map((s) => miniSessionRowHtml(s, { selectable: true, selected: !!(sel && sel.id === s.id) }))
        .join("");
    }
    listEl.querySelectorAll("[data-read-full-sess]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        haptic("click");
        openReplyReader(btn.dataset.readFullSess, btn.dataset.readFullTitle || "", btn.dataset.readFullAgent || ag.id);
      });
    });
    listEl.querySelectorAll("[data-retry-sess]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        haptic("click");
        retryDesktopSession(btn.dataset.retryAgent || ag.id, btn.dataset.retrySess || "", btn.dataset.retryTitle || "", btn);
      });
    });
    listEl.querySelectorAll("[data-select-sess]").forEach((row) => {
      row.addEventListener("click", (e) => {
        if (e.target && e.target.closest("[data-stop-toggle='1']")) return;
        haptic("click");
        const sid = row.dataset.selectSess;
        const stitle = row.dataset.selectTitle || "";
        const cur = getSelectedSession(ag.id);
        if (state.inputMode === "immersive") {
          setSelectedSession(ag.id, { id: sid, title: stitle });
          openReplyReader(sid, stitle, ag.id, state.activeDeviceId, { immersive: true });
          return;
        }
        if (cur && cur.id === sid) {
          setSelectedSession(ag.id, null);
          showSnack(t("input.unselect_toast"));
        } else {
          setSelectedSession(ag.id, { id: sid, title: stitle });
          showSnack(t("input.select_toast", { title: stitle }));
          setTimeout(() => {
            const targetRow = listEl.querySelector(".mini-sess-row.is-selected");
            if (targetRow) {
              try { targetRow.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (_) {}
            }
          }, 40);
        }
      });
    });
    syncPixelCoreCanvases();
  }

  async function fetchOtherOnlineDevicesSessions(force) {
    const visible = getVisibleDevices();
    const others = visible.filter((dev) => {
      if (dev.id === state.activeDeviceId) return false;
      const pool = state.hostPool.get(dev.id);
      return !!(pool && pool.online && pool.baseUrl);
    });
    if (!others.length) return;
    const qs = force ? "?force=1" : "";
    await Promise.all(others.map(async (dev) => {
      const pool = state.hostPool.get(dev.id);
      if (!pool || !pool.online || !pool.baseUrl) return;
      try {
        const res = await nativeRequest("GET", pool.baseUrl + "/api/sessions" + qs, "", 7000, dev.token || "");
        if (!res.ok) return;
        const data = JSON.parse(res.body || "{}");
        if (data && data.ok) {
          state.sessionsByDevice.set(dev.id, data);
        }
      } catch (_) {}
    }));
  }

  async function fetchSessions(force) {
    const reqSeq = state.deviceSwitchSeq;
    const reqDevId = state.activeDeviceId;
    const reqBaseUrl = state.activeBaseUrl;
    const tasks = [];

    let activeChanged = false;
    if (reqBaseUrl) {
      tasks.push((async () => {
        try {
          const qsParts = [];
          if (force) qsParts.push("force=1");
          else if (state.sessionsEtag) qsParts.push("since_etag=" + encodeURIComponent(state.sessionsEtag));
          const url = "/api/sessions" + (qsParts.length ? "?" + qsParts.join("&") : "");
          const data = await apiJson(url, { timeoutMs: 8000 });
          if (reqSeq !== state.deviceSwitchSeq || reqDevId !== state.activeDeviceId || reqBaseUrl !== state.activeBaseUrl) {
            return;
          }
          if (data && data.ok) {
            if (data.unchanged) {
              if (state.sessionsData && data.fetched_at_label) {
                state.sessionsData.fetched_at_label = data.fetched_at_label;
                state.sessionsData.fetched_at_epoch = data.fetched_at_epoch || state.sessionsData.fetched_at_epoch;
              }
            } else {
              activeChanged = true;
              state.sessionsEtag = data.etag || "";
              state.sessionsData = data;
              if (reqDevId) state.sessionsByDevice.set(reqDevId, data);
            }
          }
        } catch (_) {}
      })());
    }

    // Aggregate all online paired devices for Activity & Desk Mode (and on manual refresh)
    const needOthers = !!(force || state.tab === "activity" || state.deskMode);
    if (needOthers) {
      tasks.push(fetchOtherOnlineDevicesSessions(force));
    }

    if (!tasks.length) return;
    await Promise.all(tasks);

    const bundle = getAllDevicesSessionsBundle();
    const hasRunning = (bundle.sessions || []).some((s) => s.lifecycle === "running");
    if (activeChanged || needOthers || force || hasRunning) {
      trackAndPlaySessionSounds(bundle.sessions || []);
      trackAndPushSessionNotifications(bundle.sessions || []);
      syncOpenReaderWithSessions(bundle.sessions || []);
      renderActivityView();
      renderAgentSessionsPanel();
      renderAgentSwitcher();
      updateComposeMeta();
      renderComposerState();
      if (state.deskMode) renderDeskMode();
    }
    if (state.tab === "voice") { fetchInteractivePrompt(); fetchComposerState(false); }
    // Refresh the all-agent queue snapshot alongside sessions so the activity
    // feed shows queued pills for WorkBuddy even when Antigravity is selected.
    fetchAllComposerQueues();
  }

  function scheduleSessionsPolling() {
    clearInterval(state.sessionsTimer);
    const intervalMs = state.deskMode ? 2500 : ((state.tab === "activity" || state.tab === "voice") ? 3500 : 12000);
    state.sessionsTimer = setInterval(() => {
      const hasAnyOnline = !!state.activeBaseUrl || Array.from(state.hostPool.values()).some((p) => p && p.online);
      if (!state.recording && hasAnyOnline) {
        fetchSessions(false);
        fetchAllComposerQueues();
      }
    }, intervalMs);
  }

  /* ==================== AGENTPAGER SOUND TRACKER & 3-PACK AUDIO ==================== */
  const SOUND_CUE_PRIORITY = {
    input_required: 400,
    task_complete: 300,
    task_interrupted: 200,
    task_acknowledge: 100,
  };

  function lifecycleToSoundCue(lc) {
    if (lc === "waiting_approval" || lc === "waiting_answer") return "input_required";
    if (lc === "succeeded") return "task_complete";
    if (lc === "interrupted" || lc === "failed") return "task_interrupted";
    if (lc === "running") return "task_acknowledge";
    return null;
  }

  let _sharedAudioCtx = null;
  let _sharedHtmlAudio = null;
  let _htmlAudioUnlocked = false;
  const _wavDataUriCache = new Map();
  // 20ms silent 16-bit mono 8kHz WAV for iOS Safari / Standalone PWA audio-session unlock
  const SILENT_WAV_DATA_URI = "data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA";

  function ensurePlaybackAudioSession() {
    try {
      if (typeof navigator !== "undefined" && navigator.audioSession && navigator.audioSession.type !== "playback") {
        navigator.audioSession.type = "playback";
      }
    } catch (_) {}
  }

  function getSharedHtmlAudio() {
    if (typeof Audio === "undefined") return null;
    if (!_sharedHtmlAudio) {
      try {
        const el = new Audio();
        el.preload = "auto";
        el.playsInline = true;
        if (typeof el.setAttribute === "function") {
          el.setAttribute("playsinline", "");
          el.setAttribute("webkit-playsinline", "");
        }
        _sharedHtmlAudio = el;
      } catch (_) {
        return null;
      }
    }
    return _sharedHtmlAudio;
  }

  function getSharedAudioCtx() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return null;
      if (!_sharedAudioCtx || _sharedAudioCtx.state === "closed") {
        _sharedAudioCtx = new Ctx();
      }
      return _sharedAudioCtx;
    } catch (_) {
      return null;
    }
  }

  function unlockWebAudioOnce() {
    ensurePlaybackAudioSession();
    const audio = getSharedHtmlAudio();
    if (audio && !_htmlAudioUnlocked && (audio.paused || audio.ended)) {
      try {
        audio.muted = false;
        audio.volume = 1.0;
        if (!audio.src) audio.src = SILENT_WAV_DATA_URI;
        const p = audio.play();
        if (p && typeof p.then === "function") {
          p.then(() => { _htmlAudioUnlocked = true; }).catch(() => {});
        } else {
          _htmlAudioUnlocked = true;
        }
      } catch (_) {}
    }
    const ctx = getSharedAudioCtx();
    if (ctx) {
      try {
        if (ctx.state === "suspended") {
          ctx.resume().catch(() => {});
        }
        const buf = ctx.createBuffer(1, 1, 22050);
        const src = ctx.createBufferSource();
        src.buffer = buf;
        src.connect(ctx.destination);
        src.start(0);
      } catch (_) {}
    }
  }

  ["touchstart", "pointerdown", "click"].forEach((ev) => {
    window.addEventListener(ev, unlockWebAudioOnce, { once: true, passive: true, capture: true });
  });

  function getSoundCueEvents(pack, cue) {
    const p = String(pack || "arcade").toLowerCase();
    const c = String(cue || "task_complete").toLowerCase();
    const events = [];
    const tone = (wave, f0, f1, st, dur, amp, atk, rel) => {
      events.push({ wave, f0, f1, st, dur, amp, atk, rel });
    };
    const bell = (f, st, dur, amp) => {
      tone("sine", f, f, st, dur, amp, 0.004, dur * 0.88);
      tone("sine", f * 2.0, f * 2.0, st, dur * 0.55, amp * 0.25, 0.003, dur * 0.5);
    };
    if (p === "zen") {
      if (c === "task_acknowledge") {
        bell(587.33, 0.0, 0.24, 0.34);
        bell(880.00, 0.08, 0.30, 0.36);
      } else if (c === "input_required") {
        bell(659.25, 0.0, 0.34, 0.34);
        bell(987.77, 0.16, 0.38, 0.34);
        bell(659.25, 0.36, 0.36, 0.28);
        bell(1318.51, 0.44, 0.30, 0.24);
      } else if (c === "task_interrupted") {
        bell(392.00, 0.0, 0.26, 0.36);
        bell(311.13, 0.15, 0.36, 0.36);
      } else {
        bell(523.25, 0.0, 0.65, 0.28);
        bell(659.25, 0.09, 0.68, 0.28);
        bell(783.99, 0.18, 0.72, 0.30);
        bell(1174.66, 0.28, 0.80, 0.26);
      }
    } else if (p === "cockpit") {
      if (c === "task_acknowledge") {
        tone("triangle", 720, 1080, 0.0, 0.08, 0.34, 0.004, 0.025);
        tone("triangle", 1440, 1440, 0.09, 0.09, 0.30, 0.004, 0.035);
      } else if (c === "input_required") {
        tone("triangle", 660, 880, 0.0, 0.11, 0.34, 0.004, 0.03);
        tone("triangle", 1174.66, 1174.66, 0.12, 0.11, 0.32, 0.004, 0.04);
        tone("triangle", 660, 880, 0.30, 0.11, 0.34, 0.004, 0.03);
        tone("triangle", 1318.51, 1318.51, 0.42, 0.14, 0.32, 0.004, 0.05);
      } else if (c === "task_interrupted") {
        tone("triangle", 460, 165, 0.0, 0.26, 0.38, 0.005, 0.08);
        tone("triangle", 155.56, 155.56, 0.24, 0.18, 0.32, 0.005, 0.07);
      } else {
        tone("triangle", 523.25, 523.25, 0.0, 0.11, 0.32, 0.005, 0.03);
        tone("triangle", 783.99, 783.99, 0.08, 0.12, 0.32, 0.005, 0.03);
        tone("triangle", 1046.50, 1567.98, 0.16, 0.16, 0.30, 0.005, 0.04);
        bell(1046.50, 0.20, 0.62, 0.26);
      }
    } else {
      // arcade (8-bit)
      if (c === "task_acknowledge") {
        tone("square", 987.76, 987.76, 0.0, 0.055, 0.24, 0.004, 0.008);
        tone("square", 1318.51, 1318.51, 0.06, 0.12, 0.26, 0.008, 0.018);
      } else if (c === "input_required") {
        tone("square", 523.25, 523.25, 0.0, 0.10, 0.24, 0.005, 0.02);
        tone("square", 698.46, 698.46, 0.10, 0.10, 0.26, 0.005, 0.02);
        tone("square", 698.46, 698.46, 0.28, 0.10, 0.24, 0.005, 0.02);
        tone("square", 880.00, 880.00, 0.38, 0.16, 0.25, 0.005, 0.03);
        tone("triangle", 174.61, 174.61, 0.0, 0.50, 0.09, 0.005, 0.10);
      } else if (c === "task_interrupted") {
        [261.63, 220.0, 174.61].forEach((f, idx) => {
          const st = idx * 0.13;
          tone("square", f, f, st, 0.12, 0.24, 0.005, 0.015);
          tone("square", f * 1.015, f * 1.015, st, 0.12, 0.14, 0.005, 0.015);
        });
        tone("triangle", 87.305, 87.305, 0.0, 0.40, 0.10, 0.005, 0.10);
      } else {
        tone("square", 659.25, 659.25, 0.0, 0.07, 0.24, 0.005, 0.02);
        tone("square", 783.99, 783.99, 0.08, 0.07, 0.24, 0.005, 0.02);
        tone("square", 1046.50, 1046.50, 0.16, 0.55, 0.26, 0.005, 0.25);
        tone("triangle", 523.25, 523.25, 0.16, 0.55, 0.14, 0.005, 0.20);
        tone("triangle", 1046.50, 1046.50, 0.50, 0.50, 0.08, 0.005, 0.20);
      }
    }
    return events;
  }

  function renderSoundCueWavDataUri(pack, cue) {
    const p = String(pack || "arcade").toLowerCase();
    const c = String(cue || "task_complete").toLowerCase();
    const cacheKey = `${p}:${c}`;
    if (_wavDataUriCache.has(cacheKey)) return _wavDataUriCache.get(cacheKey);
    const sr = 22050;
    const events = getSoundCueEvents(p, c);
    let maxEnd = 0.25;
    for (const ev of events) {
      if (ev.st + ev.dur > maxEnd) maxEnd = ev.st + ev.dur;
    }
    const totalSamples = Math.max(1, Math.ceil((maxEnd + 0.04) * sr));
    const mix = new Float32Array(totalSamples);
    const twoPi = Math.PI * 2;
    for (const ev of events) {
      const startIdx = Math.max(0, Math.floor(ev.st * sr));
      const len = Math.max(1, Math.floor(ev.dur * sr));
      const atkN = Math.max(1, Math.floor(Math.min(ev.atk || 0.005, ev.dur * 0.4) * sr));
      const relN = Math.max(1, Math.floor(Math.min(ev.rel || ev.dur * 0.45, ev.dur * 0.85) * sr));
      const relStart = Math.max(atkN, len - relN);
      const f0 = Math.max(20, ev.f0);
      const f1 = Math.max(20, ev.f1 || ev.f0);
      const ratio = f1 / f0;
      let phase = 0;
      for (let i = 0; i < len; i++) {
        const idx = startIdx + i;
        if (idx >= totalSamples) break;
        const frac = i / len;
        const freq = Math.abs(f1 - f0) > 0.5 ? f0 * Math.pow(ratio, frac) : f0;
        phase += (twoPi * freq) / sr;
        let s;
        if (ev.wave === "square") {
          s = Math.sin(phase) >= 0 ? 1.0 : -1.0;
        } else if (ev.wave === "triangle") {
          s = (2.0 / Math.PI) * Math.asin(Math.sin(phase));
        } else {
          s = Math.sin(phase);
        }
        let env = 1.0;
        if (i < atkN) {
          env = i / atkN;
        } else if (i > relStart) {
          const r = (i - relStart) / Math.max(1, len - relStart);
          env = Math.pow(Math.max(0, 1.0 - r), 2.2);
        }
        mix[idx] += s * ev.amp * env;
      }
    }
    const wavBytes = new Uint8Array(44 + totalSamples * 2);
    const view = new DataView(wavBytes.buffer);
    const writeStr = (off, str) => {
      for (let i = 0; i < str.length; i++) wavBytes[off + i] = str.charCodeAt(i);
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + totalSamples * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true); // PCM
    view.setUint16(22, 1, true); // mono
    view.setUint32(24, sr, true);
    view.setUint32(28, sr * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, totalSamples * 2, true);
    for (let i = 0; i < totalSamples; i++) {
      const clamped = Math.max(-0.98, Math.min(0.98, Math.tanh(mix[i] * 1.15)));
      view.setInt16(44 + i * 2, Math.round(clamped * 32767), true);
    }
    let bin = "";
    const chunk = 0x8000;
    for (let i = 0; i < wavBytes.length; i += chunk) {
      bin += String.fromCharCode.apply(null, wavBytes.subarray(i, i + chunk));
    }
    const uri = "data:audio/wav;base64," + btoa(bin);
    _wavDataUriCache.set(cacheKey, uri);
    return uri;
  }

  function scheduleWebTone(ctx, base, wave, freqStart, freqEnd, startSec, durSec, amp, atkSec, relSec) {
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    const t0 = base + startSec;
    const tEnd = t0 + durSec;
    osc.type = wave;
    osc.frequency.setValueAtTime(Math.max(20, freqStart), t0);
    if (freqEnd && Math.abs(freqEnd - freqStart) > 0.5) {
      osc.frequency.exponentialRampToValueAtTime(Math.max(20, freqEnd), tEnd);
    }
    const peak = Math.max(0.002, amp * 0.65);
    const atk = Math.min(atkSec || 0.006, durSec * 0.4);
    const rel = Math.min(relSec || durSec * 0.45, durSec * 0.85);
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.linearRampToValueAtTime(peak, t0 + atk);
    g.gain.setValueAtTime(peak, Math.max(t0 + atk, tEnd - rel));
    g.gain.exponentialRampToValueAtTime(0.0001, tEnd);
    osc.connect(g);
    g.connect(ctx.destination);
    osc.start(t0);
    osc.stop(tEnd + 0.02);
  }

  function playWebAudioSynth(pack, cue) {
    const ctx = getSharedAudioCtx();
    if (!ctx) return;
    ensurePlaybackAudioSession();
    const render = () => {
      const base = ctx.currentTime + 0.015;
      const events = getSoundCueEvents(pack, cue);
      for (const ev of events) {
        scheduleWebTone(ctx, base, ev.wave, ev.f0, ev.f1, ev.st, ev.dur, ev.amp, ev.atk, ev.rel);
      }
    };
    if (ctx.state === "suspended") {
      try { ctx.resume().catch(() => {}); } catch (_) {}
      render();
    } else {
      render();
    }
  }

  function playHtmlAudioWav(pack, cue) {
    ensurePlaybackAudioSession();
    const audio = getSharedHtmlAudio();
    if (!audio) return false;
    try {
      const uri = renderSoundCueWavDataUri(pack, cue);
      audio.pause();
      audio.muted = false;
      audio.volume = 1.0;
      if (audio.src !== uri) {
        audio.src = uri;
      } else {
        try { audio.currentTime = 0; } catch (_) {}
      }
      const promise = audio.play();
      if (promise && typeof promise.then === "function") {
        promise.then(() => {
          _htmlAudioUnlocked = true;
        }).catch(() => {
          try { playWebAudioSynth(pack, cue); } catch (_) {}
        });
      }
      return true;
    } catch (_) {
      return false;
    }
  }

  function playSoundCue(cue, packOverride) {
    const pack = packOverride || state.soundPack || "arcade";
    if (native && typeof native.playSoundCue === "function") {
      try { native.playSoundCue(pack, cue); return; } catch (_) {}
    }
    if (!playHtmlAudioWav(pack, cue)) {
      try { playWebAudioSynth(pack, cue); } catch (_) {}
    }
  }

  function trackAndPlaySessionSounds(sessions) {
    const current = {};
    sessions.forEach((s) => {
      const key = s._globalKey || s.id;
      if (!(key in current)) current[key] = s.lifecycle || "idle";
    });
    if (!state.soundTrackerInit) {
      state.soundTrackerInit = true;
      state.prevLifecycles = current;
      return;
    }
    let bestCue = null;
    let bestPrio = -1;
    let bestTime = -1;
    let bestSess = null;
    const seenThisPass = new Set();
    sessions.forEach((s) => {
      const key = s._globalKey || s.id;
      if (seenThisPass.has(key)) return;
      seenThisPass.add(key);
      const lc = s.lifecycle || "idle";
      const prev = state.prevLifecycles[key];
      if (prev === lc) return;
      // Only play "task_complete" when genuinely finishing an active session
      if (lc === "succeeded" && prev !== "running" && prev !== "waiting_approval" && prev !== "waiting_answer") {
        return;
      }
      const cue = lifecycleToSoundCue(lc);
      if (!cue) return;
      const prio = SOUND_CUE_PRIORITY[cue] || 0;
      const upd = Number(s.updated_at_epoch || 0);
      if (prio > bestPrio || (prio === bestPrio && upd > bestTime)) {
        bestCue = cue;
        bestPrio = prio;
        bestTime = upd;
        bestSess = s;
      }
    });
    state.prevLifecycles = { ...state.prevLifecycles, ...current };
    if (bestCue && state.soundEnabled) playSoundCue(bestCue);
    if (bestSess && bestCue && bestCue !== "task_acknowledge") {
      const drawer = $("replyReaderDrawer");
      const openId = state.readerSessionMeta ? String(state.readerSessionMeta.id || "") : "";
      if (drawer && !drawer.hidden && openId && String(bestSess.id) !== openId) {
        showReaderBgBanner(bestSess, bestCue);
      }
    }
  }

  /* ==================== TASK STATUS PUSH NOTIFICATIONS ==================== */
  // Two kinds map to two Android notification channels, so users can mute
  // "开始" independently from "结束" in the system notification settings.
  const NOTIFY_MODE_LABELS = { all: "都通知", start: "仅开始", finish: "仅结束", off: "都关闭" };
  const NOTIFY_ACTIVE_STATES = new Set(["running", "waiting_approval", "waiting_answer"]);

  function notifyAllowed(kind) {
    const mode = state.notifyMode || "finish";
    if (mode === "off") return false;
    if (mode === "all") return true;
    return mode === kind;
  }

  function notifyAgentName(sess) {
    const ag = (state.agentsCatalog || []).find((a) => a.id === sess.agent);
    return (ag && ag.name) || sess.agent || "Agent";
  }

  function notifySummary(sess) {
    const raw = String(sess.prompt || sess.title || sess.summary || sess.last_message || "")
      .replace(/\s+/g, " ").trim();
    if (!raw) return "点开查看会话详情";
    return raw.length > 100 ? raw.slice(0, 100) + "…" : raw;
  }

  function pushTaskNotification(kind, sess) {
    if (!notifyAllowed(kind)) return;
    if (!native || typeof native.showTaskNotification !== "function") return;
    const label = kind === "finish"
      ? (sess.lifecycle === "failed" ? "任务出错" : (sess.lifecycle === "interrupted" ? "任务中断" : "任务结束"))
      : "任务开始";
    const title = `${label} · ${notifyAgentName(sess)}`;
    const body = `${sess._deviceName ? sess._deviceName + " · " : ""}${notifySummary(sess)}`;
    try {
      native.showTaskNotification(kind, title, body, String(sess._globalKey || sess.id || "voport"));
    } catch (_) {}
  }

  /* ==================== UNREAD COMPLETED REPLIES & LAUNCHER BADGE ==================== */
  function syncUnreadBadge() {
    const ids = Array.from(state.unreadSessionIds || []);
    try {
      prefSet("unread_sessions_v1", JSON.stringify(ids.slice(-50)));
    } catch (_) {}
    const count = state.externalBadgeEnabled ? ids.length : 0;
    try {
      if (native && typeof native.setUnreadBadgeCount === "function") {
        native.setUnreadBadgeCount(count);
      }
    } catch (_) {}
    syncReaderBackBadge();
  }

  function isSessionUnread(sess) {
    if (!sess || !sess.id || !state.unreadSessionIds) return false;
    const lc = String(sess.lifecycle || sess.state || "").toLowerCase();
    if (lc === "running" || lc === "waiting_approval" || lc === "waiting_answer") return false;
    return state.unreadSessionIds.has(String(sess.id));
  }

  function markSessionUnread(sess) {
    if (!sess || !sess.id) return;
    const sid = String(sess.id);
    const readerOpen = $("replyReaderDrawer") && !$("replyReaderDrawer").hidden && state.readerSessionMeta && String(state.readerSessionMeta.id) === sid;
    const sel = getSelectedSession(sess.agent || state.agent);
    const currentlyFocused = state.tab === "voice" && sel && String(sel.id) === sid;
    if (readerOpen || currentlyFocused) return;
    state.unreadSessionIds.add(sid);
    persistUnreadSessionIds();
    syncUnreadBadge();
  }

  function markSessionRead(sessionId) {
    if (!sessionId || !state.unreadSessionIds) return;
    const sid = String(sessionId);
    if (!state.unreadSessionIds.has(sid)) return;
    state.unreadSessionIds.delete(sid);
    persistUnreadSessionIds();
    syncUnreadBadge();
    renderAgentSwitcher();
    renderActivityView();
    renderAgentSessionsPanel();
  }

  function trackAndPushSessionNotifications(sessions) {
    const current = {};
    sessions.forEach((s) => {
      const key = s._globalKey || s.id;
      if (!(key in current)) current[key] = s.lifecycle || "idle";
    });
    // First pass only establishes a baseline: no historical replay of old tasks.
    if (!state.notifTrackerInit) {
      state.notifTrackerInit = true;
      state.prevNotifLifecycles = current;
      return;
    }
    const pending = [];
    const seen = new Set();
    const nowEpoch = Date.now() / 1000;
    sessions.forEach((s) => {
      const key = s._globalKey || s.id;
      if (seen.has(key)) return;
      seen.add(key);
      const lc = s.lifecycle || "idle";
      const prev = state.prevNotifLifecycles[key];
      if (prev === undefined) {
        // A genuinely new running session (e.g. the user just sent a message)
        // counts as "开始"; stale sessions appearing after a reconnect do not.
        const upd = Number(s.updated_at_epoch || 0);
        if (lc === "running" && upd > 0 && nowEpoch - upd < 120) {
          pending.push({ kind: "start", sess: s });
        }
        return;
      }
      if (prev === lc) return;
      if (lc === "running") {
        pending.push({ kind: "start", sess: s });
      } else if ((lc === "succeeded" || lc === "interrupted" || lc === "failed") && NOTIFY_ACTIVE_STATES.has(prev)) {
        // Mirror the sound tracker: only notify when an active task really finished.
        pending.push({ kind: "finish", sess: s });
        markSessionUnread(s);
      }
    });
    state.prevNotifLifecycles = { ...state.prevNotifLifecycles, ...current };
    // Cap a single poll burst so a host reconnect never floods the shade.
    pending.filter((p) => notifyAllowed(p.kind)).slice(-3).forEach((p) => pushTaskNotification(p.kind, p.sess));
  }

  function notificationPermissionGranted() {
    try {
      return !!(native && typeof native.hasNotificationPermission === "function" && native.hasNotificationPermission());
    } catch (_) { return false; }
  }

  function updateNotifyUi() {
    const mode = state.notifyMode || "finish";
    document.querySelectorAll("[data-notify-choice]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.notifyChoice === mode);
    });
    const granted = notificationPermissionGranted();
    const label = $("notifyPermLabel");
    if (label) {
      label.textContent = !native
        ? t("settings.notify_browser")
        : (granted ? t("settings.notify_granted") : t("settings.notify_denied"));
    }
    const btn = $("notifyPermBtn");
    if (btn) btn.hidden = !native || granted;
    const extToggle = $("externalBadgeToggle");
    if (extToggle) {
      const on = !!state.externalBadgeEnabled;
      extToggle.setAttribute("aria-checked", on ? "true" : "false");
      extToggle.dataset.on = on ? "true" : "false";
    }
  }

  function requestNotificationPermissionIfNeeded() {
    if (!native) return;
    if (notificationPermissionGranted()) return;
    try {
      if (typeof native.requestNotificationPermission === "function") native.requestNotificationPermission();
    } catch (_) {}
  }

  function speakerSvg(enabled) {
    if (enabled) {
      return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"></polygon><path d="M15.54 8.46a5 5 0 0 1 0 7.07"></path><path d="M19.07 4.93a10 10 0 0 1 0 14.14"></path></svg>`;
    }
    return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"></polygon><line x1="23" y1="9" x2="17" y2="15"></line><line x1="17" y1="9" x2="23" y2="15"></line></svg>`;
  }

  function updateSoundUi() {
    const muted = !state.soundEnabled;
    if ($("soundEnabledToggle")) $("soundEnabledToggle").setAttribute("aria-checked", String(state.soundEnabled));
    [$("deskSoundBtn"), $("activitySoundBtn")].forEach((btn) => {
      if (!btn) return;
      btn.dataset.muted = String(muted);
      btn.innerHTML = speakerSvg(state.soundEnabled);
      btn.title = state.soundEnabled ? "静音（点击关闭提示音）" : "已静音（点击开启提示音）";
    });
    document.querySelectorAll("[data-sound-pack]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.soundPack === state.soundPack);
    });
  }

  function resolveAppIconChoice() {
    if (native && typeof native.getAppIconChoice === "function") {
      try {
        const active = native.getAppIconChoice();
        if (active === "cerulean" || active === "blackgold" || active === "pixel") {
          return active;
        }
      } catch (_) {}
    }
    return prefGet("app_icon", "cerulean");
  }

  function updateAppIconUi() {
    const current = state.appIcon || "cerulean";
    document.querySelectorAll("[data-app-icon]").forEach((btn) => {
      const isMatch = btn.dataset.appIcon === current;
      btn.classList.toggle("active", isMatch);
      btn.setAttribute("aria-checked", String(isMatch));
    });
  }

  function toggleSoundMute() {
    state.soundEnabled = !state.soundEnabled;
    prefSet("sound_enabled", state.soundEnabled ? "1" : "0");
    updateSoundUi();
    showSnack(state.soundEnabled ? t("sound.toast_on") : t("sound.toast_off"));
    if (state.soundEnabled) playSoundCue("task_acknowledge");
  }

  /* ==================== FAITHFUL PORT OF AGENTPAGER PIXEL MOTION ENGINE ==================== */
  const PX_SPIRAL = [4, 1, 2, 5, 8, 7, 6, 3, 0];
  const PX_PERIM = [0, 1, 2, 5, 8, 7, 6, 3];
  const PX_SUCCESS = [6, 7, 5, 2];
  const PX_THINK = [0, 2, 8, 6];

  function pxWave(v) { return (Math.sin(v) + 1) * 0.5; }
  function pxMod(v, d) { const r = v % d; return r >= 0 ? r : r + d; }
  function pxPulse(v, c, rad) {
    const dist = Math.abs(v - c);
    return dist >= rad ? 0 : (Math.cos(Math.PI * dist / rad) + 1) * 0.5;
  }
  function pxCyclicPulse(v, c, rad) {
    const d0 = Math.abs(v - c);
    const dist = Math.min(d0, 1 - d0);
    return dist >= rad ? 0 : (Math.cos(Math.PI * dist / rad) + 1) * 0.5;
  }
  function pxEaseOutCubic(v) { const x = Math.max(0, Math.min(1, v)); return 1 - Math.pow(1 - x, 3); }
  function pxEaseOutQuint(v) { const x = Math.max(0, Math.min(1, v)); return 1 - Math.pow(1 - x, 5); }
  function pxLerp(a, b, t) { return a + (b - a) * t; }

  function pxLifecycleColor(lc, act) {
    const isLight = document.documentElement.getAttribute("data-theme") === "light";
    if (lc === "waiting_approval") return isLight ? "#D97706" : "#FDBA4A";
    if (lc === "waiting_answer") return isLight ? "#CA8A04" : "#FACC15";
    if (lc === "succeeded") return isLight ? "#16A34A" : "#4ADE80";
    if (lc === "interrupted" || lc === "failed" || lc === "offline") return isLight ? "#64748B" : "#7F8A9A";
    if (lc === "idle") return isLight ? "#0D9488" : "#5EEAD4";
    if (lc === "running") {
      if (act === "executing") return isLight ? "#EA580C" : "#FB923C";
      if (act === "editing" || act === "testing") return isLight ? "#2563EB" : "#60A5FA";
      return isLight ? "#0D9488" : "#5EEAD4";
    }
    return isLight ? "#0D9488" : "#5EEAD4";
  }

  function pxCellMotion(lc, act, index, row, col, phase, t) {
    if (lc === "offline") {
      const cyc = pxMod(t, 3.6);
      const p = Math.max(pxPulse(cyc, 0.12, 0.10), pxPulse(cyc, 0.34, 0.10) * 0.42);
      const cross = Math.abs(Math.abs(row) - Math.abs(col)) < 0.01;
      return [cross ? 0.20 + 0.24 * p : 0.025, row === 0 ? col * 0.08 : 0, cross ? -0.035 * p : 0.04, cross ? 0.80 + 0.08 * p : 0.66];
    }
    if (lc === "idle") {
      const dist = Math.abs(row) + Math.abs(col);
      const br = pxWave(t * 1.12);
      const base = dist === 0 ? 0.58 : (dist === 1 ? 0.18 : 0.035);
      const amp = dist === 0 ? 0.32 : (dist === 1 ? 0.18 : 0.045);
      return [base + amp * br, col * 0.015 * br, row * 0.015 * br, 0.76 + (0.08 + 0.12 * br) / (dist + 1)];
    }
    if (lc === "starting") {
      const ord = Math.max(0, PX_SPIRAL.indexOf(index));
      const lp = Math.max(0, Math.min(1, (t - ord * 0.055) / 0.24));
      const ign = pxEaseOutQuint(lp);
      const spk = pxPulse(t, ord * 0.055 + 0.13, 0.13);
      const set = pxEaseOutCubic(Math.max(0, Math.min(1, (t - 0.66) / 0.30)));
      const core = Math.abs(row) + Math.abs(col) <= 1;
      return [
        pxLerp(0.08 + 0.58 * ign + 0.34 * spk, core ? 0.72 : 0.12, set),
        -col * 0.54 * (1 - ign),
        -row * 0.54 * (1 - ign),
        pxLerp(0.68 + 0.28 * ign + 0.08 * spk, core ? 0.96 : 0.74, set),
      ];
    }
    if (lc === "waiting_approval") {
      const cyc = pxMod(t, 1.55);
      const beat = Math.max(pxPulse(cyc, 0.13, 0.12), pxPulse(cyc, 0.39, 0.11) * 0.76);
      const cImp = Math.max(pxPulse(cyc, 0.19, 0.12), pxPulse(cyc, 0.45, 0.11) * 0.76);
      const isC = row === 0 && col === 0;
      return [isC ? 0.24 + 0.76 * cImp : 0.34 + 0.66 * beat, isC ? 0 : -col * 0.16 * beat, isC ? 0 : -row * 0.16 * beat, 0.88 + 0.16 * (isC ? cImp : beat)];
    }
    if (lc === "waiting_answer") {
      const cyc = pxMod(t, 1.75);
      const cOrd = Math.round(col + 1);
      const dot = pxPulse(cyc, 0.20 + cOrd * 0.27, 0.18);
      const mid = row === 0;
      return [mid ? 0.28 + 0.72 * dot : 0.025 + 0.12 * dot, 0, mid ? -0.10 * dot : -row * 0.14 * dot, mid ? 0.86 + 0.18 * dot : 0.68 + 0.12 * dot];
    }
    if (lc === "succeeded") {
      const bp = Math.min(1, t / 0.30);
      const exp = Math.sin(bp * Math.PI) * 0.58;
      const res = pxEaseOutQuint(Math.max(0, Math.min(1, (t - 0.16) / 0.48)));
      const pOrd = PX_SUCCESS.indexOf(index);
      const chk = pOrd >= 0;
      const drw = chk ? pxEaseOutQuint(Math.max(0, Math.min(1, (t - 0.32 - pOrd * 0.055) / 0.18))) : 0;
      const flr = chk ? pxPulse(t, 0.78 + pOrd * 0.035, 0.10) : 0;
      return [
        chk ? 0.20 + 0.74 * drw + 0.06 * flr : 0.82 * (1 - res) + 0.035,
        col * exp * (1 - res),
        row * exp * (1 - res),
        chk ? 0.82 + 0.16 * drw + 0.08 * flr : 0.70,
      ];
    }
    if (lc === "interrupted" || lc === "failed") {
      const prog = pxEaseOutQuint(Math.min(1, t / 0.42));
      const sev = (row === 0 && col === 0) || (row === 1 && col === -1);
      const flk = t < 0.34 ? 0.30 + 0.70 * pxWave(t * 34 + phase) : 0;
      const sInt = sev ? 0.025 : (row === 0 ? 0.22 : 0.42);
      const sX = row === 0 ? (col < 0 ? -0.18 : 0.18) : col * 0.035;
      const sY = row === 0 ? 0.12 : row * 0.02;
      const jit = Math.sin(t * 58 + phase) * 0.22 * (1 - prog);
      return [flk * (1 - prog) + sInt * prog, jit + sX * prog, sY * prog, (0.92 + 0.08 * pxWave(t * 9 + phase)) * (1 - prog) + (sev ? 0.68 : 0.86) * prog];
    }
    // RUNNING activity choreography
    if (act === "reading") {
      const pos = -1 + pxMod(t * 0.72, 1) * 2;
      const sc = Math.max(0, Math.min(1, 1 - Math.abs(row - pos) / 0.82));
      return [0.10 + 0.90 * sc, col * 0.035 * sc, -0.08 + 0.16 * sc, 0.84 + 0.18 * sc];
    }
    if (act === "searching") {
      const ord = PX_PERIM.indexOf(index);
      const tr = pxMod(t * 0.48, 1);
      const en = ord >= 0 ? pxCyclicPulse(tr, ord / PX_PERIM.length, 0.17) : 0.18 + 0.12 * pxWave(t * 2.2);
      return [0.08 + 0.92 * en, col * 0.08 * en, row * 0.08 * en, 0.80 + 0.22 * en];
    }
    if (act === "browsing") {
      const pos = 1.25 - pxMod(t * 0.62, 1) * 2.5;
      const band = Math.max(0, Math.min(1, 1 - Math.abs(row - pos) / 0.72));
      const lead = 1 - (col + 1) * 0.10;
      return [0.10 + 0.90 * band * lead, 0, -0.18 * band, 0.82 + 0.18 * band];
    }
    if (act === "editing") {
      const st = pxWave(t * 5.0 - row * 1.18);
      const cr = pxPulse(pxMod(t, 1.12), 0.14, 0.12);
      const isC = col === 0;
      const en = isC ? Math.max(cr, st * 0.56) : st;
      return [0.12 + 0.88 * en, isC ? 0 : -col * (0.08 + 0.10 * st), -row * 0.035 * st, 0.84 + 0.18 * en];
    }
    if (act === "executing") {
      const st = pxMod(t * 2.4 + (Math.floor(phase * 10) % 3) / 3, 1);
      const en = Math.sin(Math.PI * st);
      return [0.24 + 0.76 * en, col * 0.05, 0.48 - st * 0.96, 0.86 + 0.17 * en];
    }
    if (act === "testing") {
      const cyc = pxMod(t, 1.46);
      const diag = row + col + 2;
      const sw = Math.max(0, Math.min(1, cyc / 0.94)) * 4;
      const sc = Math.max(0, Math.min(1, 1 - Math.abs(diag - sw) / 0.82));
      const verd = pxPulse(cyc, 1.15, 0.15);
      const en = Math.max(sc, verd);
      return [0.08 + 0.92 * en, col * 0.08 * sc, row * 0.08 * sc, 0.82 + 0.20 * en];
    }
    if (act === "delegating") {
      const cyc = pxMod(t, 1.34);
      const dist = (Math.abs(row) + Math.abs(col)) / 2;
      const br = pxPulse(cyc, 0.14 + dist * 0.62, 0.19);
      const isC = dist === 0;
      return [(isC ? 0.48 : 0.10) + (isC ? 0.42 : 0.90) * br, col * 0.20 * br, row * 0.14 * br, 0.82 + 0.20 * br];
    }
    // THINKING default: 4-corner orbit + pulsing core
    const ord = PX_THINK.indexOf(index);
    const tr = pxMod(t * 0.34, 1);
    const cEn = ord >= 0 ? pxCyclicPulse(tr, ord / PX_THINK.length, 0.22) : 0;
    const isC = row === 0 && col === 0;
    const en = isC ? 0.46 + 0.18 * pxWave(t * 1.8) : cEn;
    return [isC || ord >= 0 ? 0.08 + 0.92 * en : 0.035, ord >= 0 ? -col * 0.08 * cEn : 0, ord >= 0 ? -row * 0.08 * cEn : 0, 0.78 + 0.24 * en];
  }

  function skinStatusPalette(skin, lc, act) {
    const isLight = document.documentElement.getAttribute("data-theme") === "light";
    if (skin === "agentpager") return pxLifecycleColor(lc, act);
    if (skin === "taste") {
      if (lc === "waiting_approval") return isLight ? "#C2590A" : "#F4CA64";
      if (lc === "waiting_answer") return isLight ? "#D97706" : "#F8D882";
      if (lc === "succeeded") return isLight ? "#1D7A46" : "#C6F19D";
      if (lc === "interrupted" || lc === "failed" || lc === "offline") return isLight ? "#BE123C" : "#FF7B89";
      if (lc === "idle") return isLight ? "#0D7A6F" : "#7EE8C7";
      if (act === "executing") return isLight ? "#C2590A" : "#F4CA64";
      if (act === "editing" || act === "testing") return isLight ? "#2456D6" : "#7DD3FC";
      return isLight ? "#0D7A6F" : "#7EE8C7";
    }
    if (skin === "impeccable") {
      if (lc === "waiting_approval" || lc === "waiting_answer") return isLight ? "#C84B31" : "#E06D53";
      if (lc === "succeeded") return isLight ? "#0F766E" : "#2DD4BF";
      if (lc === "interrupted" || lc === "failed" || lc === "offline") return isLight ? "#71717A" : "#A1A1AA";
      if (lc === "idle") return isLight ? "#52525B" : "#A1A1AA";
      if (act === "executing" || act === "editing") return isLight ? "#C84B31" : "#E06D53";
      return isLight ? "#0F766E" : "#2DD4BF";
    }
    // classic precision instrument
    if (lc === "waiting_approval" || lc === "waiting_answer") return isLight ? "#B45309" : "#FBBF24";
    if (lc === "succeeded") return isLight ? "#15803D" : "#34D399";
    if (lc === "interrupted" || lc === "failed" || lc === "offline") return isLight ? "#BE123C" : "#FB7185";
    if (lc === "idle") return isLight ? "#5C6773" : "#8391A0";
    if (act === "executing") return isLight ? "#B45309" : "#F59E0B";
    if (act === "editing" || act === "testing") return isLight ? "#0369A1" : "#38BDF8";
    return isLight ? "#0F766E" : "#2DD4BF";
  }

  /* Skin 2 (Taste): Circular Orbital Arcs & Closed Check Ring */
  function drawTasteIndicator(ctx, w, h, lc, act, elapsed, color, isDark) {
    const cx = w * 0.5;
    const cy = h * 0.5;
    const r = Math.min(w, h) * 0.36;
    const lw = Math.max(2.4, Math.min(w, h) * 0.085);
    const trackColor = isDark ? "rgba(255,255,255,0.12)" : "rgba(34,33,27,0.12)";

    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    if (lc === "succeeded") {
      const p = pxEaseOutQuint(Math.min(1, elapsed / 0.55));
      // Soft filled green tint inside completed circle
      ctx.save();
      ctx.globalAlpha = 0.14 * p;
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      // Complete closed green circle
      ctx.strokeStyle = color;
      ctx.lineWidth = lw;
      ctx.beginPath();
      ctx.arc(cx, cy, r, -Math.PI * 0.5, -Math.PI * 0.5 + Math.PI * 2 * Math.max(0.15, p));
      ctx.stroke();

      // Smooth rounded checkmark inside circle
      if (p > 0.35) {
        const cp = Math.min(1, (p - 0.35) / 0.65);
        ctx.strokeStyle = color;
        ctx.lineWidth = lw * 0.95;
        ctx.beginPath();
        const x1 = cx - r * 0.40, y1 = cy + r * 0.03;
        const x2 = cx - r * 0.10, y2 = cy + r * 0.34;
        const x3 = cx + r * 0.42, y3 = cy - r * 0.28;
        ctx.moveTo(x1, y1);
        if (cp <= 0.45) {
          const t1 = cp / 0.45;
          ctx.lineTo(pxLerp(x1, x2, t1), pxLerp(y1, y2, t1));
        } else {
          const t2 = (cp - 0.45) / 0.55;
          ctx.lineTo(x2, y2);
          ctx.lineTo(pxLerp(x2, x3, t2), pxLerp(y2, y3, t2));
        }
        ctx.stroke();
      }
      return elapsed < 0.85;
    }

    if (lc === "interrupted" || lc === "failed" || lc === "offline") {
      ctx.save();
      ctx.setLineDash([r * 0.45, r * 0.32]);
      ctx.strokeStyle = trackColor;
      ctx.lineWidth = lw * 0.85;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();

      const d = r * 0.34;
      ctx.strokeStyle = color;
      ctx.lineWidth = lw * 0.9;
      ctx.beginPath();
      ctx.moveTo(cx - d, cy - d);
      ctx.lineTo(cx + d, cy + d);
      ctx.moveTo(cx + d, cy - d);
      ctx.lineTo(cx - d, cy + d);
      ctx.stroke();
      return false;
    }

    if (lc === "idle") {
      const br = pxWave(elapsed * 1.3);
      ctx.strokeStyle = trackColor;
      ctx.lineWidth = lw * 0.85;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.stroke();

      ctx.save();
      ctx.globalAlpha = 0.55 + 0.35 * br;
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(cx, cy, r * (0.30 + 0.10 * br), 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
      return true;
    }

    if (lc === "waiting_approval") {
      const cyc = pxMod(elapsed, 1.55);
      const beat = Math.max(pxPulse(cyc, 0.14, 0.14), pxPulse(cyc, 0.42, 0.13) * 0.78);
      ctx.strokeStyle = trackColor;
      ctx.lineWidth = lw;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.stroke();

      ctx.save();
      ctx.globalAlpha = 0.55 + 0.45 * beat;
      ctx.strokeStyle = color;
      ctx.lineWidth = lw;
      ctx.beginPath();
      ctx.arc(cx, cy, r * (0.94 + 0.08 * beat), 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(cx, cy, r * (0.28 + 0.14 * beat), 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
      return true;
    }

    if (lc === "waiting_answer") {
      ctx.strokeStyle = color;
      ctx.globalAlpha = 0.35;
      ctx.lineWidth = lw * 0.85;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.stroke();
      ctx.globalAlpha = 1;

      const cyc = pxMod(elapsed, 1.6);
      for (let k = 0; k < 3; k++) {
        const p = pxPulse(cyc, 0.25 + k * 0.28, 0.22);
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.4 + 0.6 * p;
        ctx.beginPath();
        ctx.arc(cx + (k - 1) * r * 0.46, cy - p * r * 0.22, lw * (0.55 + 0.25 * p), 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      return true;
    }

    // RUNNING: Open incomplete rounded arc spinning smoothly with orbiting tip bead
    const speed = act === "executing" ? 3.8 : (act === "editing" ? 3.1 : 2.35);
    const startAng = elapsed * speed - Math.PI * 0.5;
    const sweep = Math.PI * (1.28 + 0.24 * Math.sin(elapsed * 2.0));

    ctx.strokeStyle = trackColor;
    ctx.lineWidth = lw;
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.stroke();

    ctx.strokeStyle = color;
    ctx.lineWidth = lw;
    ctx.beginPath();
    ctx.arc(cx, cy, r, startAng, startAng + sweep);
    ctx.stroke();

    // Subtle inner concentric pulse dot
    const tipX = cx + Math.cos(startAng + sweep) * r;
    const tipY = cy + Math.sin(startAng + sweep) * r;
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(tipX, tipY, lw * 0.62, 0, Math.PI * 2);
    ctx.fill();
    return true;
  }

  /* Skin 1 (Impeccable): Swiss Dieter Rams / Braun Hairline Geometric Dial */
  function drawSwissIndicator(ctx, w, h, lc, act, elapsed, color, isDark) {
    const cx = w * 0.5;
    const cy = h * 0.5;
    const r = Math.min(w, h) * 0.39;
    const hair = Math.max(1.15, Math.min(w, h) * 0.042);
    const muted = isDark ? "rgba(243,237,226,0.28)" : "rgba(35,31,26,0.22)";

    ctx.lineCap = "round";
    ctx.lineJoin = "miter";

    function traceDiamond(rad) {
      ctx.beginPath();
      ctx.moveTo(cx, cy - rad);
      ctx.lineTo(cx + rad, cy);
      ctx.lineTo(cx, cy + rad);
      ctx.lineTo(cx - rad, cy);
      ctx.closePath();
    }

    function drawEditorialStar(outerR, innerR, rotRad, alpha) {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(rotRad);
      ctx.globalAlpha = alpha;
      ctx.fillStyle = color;
      ctx.beginPath();
      for (let i = 0; i < 4; i++) {
        const a0 = (i * Math.PI) / 2;
        const a1 = a0 + Math.PI / 4;
        const x0 = Math.cos(a0) * outerR;
        const y0 = Math.sin(a0) * outerR;
        const x1 = Math.cos(a1) * innerR;
        const y1 = Math.sin(a1) * innerR;
        if (i === 0) ctx.moveTo(x0, y0);
        else ctx.lineTo(x0, y0);
        ctx.quadraticCurveTo(x1 * 0.72, y1 * 0.72, Math.cos(a0 + Math.PI / 2) * outerR, Math.sin(a0 + Math.PI / 2) * outerR);
      }
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    }

    if (lc === "succeeded") {
      // Fine diamond seal + delicate editorial checkmark
      const p = pxEaseOutQuint(Math.min(1, elapsed / 0.45));
      ctx.strokeStyle = color;
      ctx.lineWidth = hair;
      traceDiamond(r);
      ctx.stroke();

      ctx.lineWidth = hair * 1.25;
      ctx.beginPath();
      ctx.moveTo(cx - r * 0.34, cy + r * 0.02);
      ctx.lineTo(cx - r * 0.08, cy + r * 0.28);
      ctx.lineTo(cx + r * 0.36 * p + (cx - r * 0.08) * (1 - p), cy - r * 0.24 * p + (cy + r * 0.28) * (1 - p));
      ctx.stroke();
      return elapsed < 0.7;
    }

    if (lc === "interrupted" || lc === "failed" || lc === "offline") {
      // Hollow diamond + crisp diagonal slash
      ctx.strokeStyle = muted;
      ctx.lineWidth = hair;
      traceDiamond(r);
      ctx.stroke();

      ctx.strokeStyle = color;
      ctx.lineWidth = hair * 1.25;
      ctx.beginPath();
      ctx.moveTo(cx - r * 0.56, cy + r * 0.56);
      ctx.lineTo(cx + r * 0.56, cy - r * 0.56);
      ctx.stroke();
      return false;
    }

    if (lc === "idle") {
      // Poised hollow diamond + quiet ink dot
      ctx.strokeStyle = muted;
      ctx.lineWidth = hair;
      traceDiamond(r * 0.88);
      ctx.stroke();

      const br = pxWave(elapsed * 0.9);
      ctx.fillStyle = color;
      ctx.globalAlpha = 0.38 + 0.36 * br;
      ctx.beginPath();
      ctx.arc(cx, cy, hair * 1.35, 0, Math.PI * 2);
      ctx.fill();
      ctx.globalAlpha = 1;
      return true;
    }

    if (lc === "waiting_approval" || lc === "waiting_answer") {
      // Terracotta double-diamond seal pulsing with crisp exclamation mark
      const pulse = pxWave(elapsed * 3.8);
      ctx.strokeStyle = color;
      ctx.lineWidth = hair;
      ctx.globalAlpha = 0.32 + 0.48 * pulse;
      traceDiamond(r * (0.94 + 0.14 * pulse));
      ctx.stroke();

      ctx.globalAlpha = 1;
      ctx.lineWidth = hair * 1.15;
      traceDiamond(r * 0.72);
      ctx.stroke();

      ctx.lineWidth = hair * 1.25;
      ctx.beginPath();
      ctx.moveTo(cx, cy - r * 0.30);
      ctx.lineTo(cx, cy + r * 0.06);
      ctx.stroke();
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(cx, cy + r * 0.26, hair * 0.95, 0, Math.PI * 2);
      ctx.fill();
      return true;
    }

    // RUNNING: distinct editorial marks per activity (thinking / executing / editing)
    const breath = pxWave(elapsed * 2.2);
    if (act === "executing") {
      // Concentric expanding diamond wave (command execution)
      const wave = (elapsed * 0.9) % 1;
      ctx.strokeStyle = color;
      ctx.lineWidth = hair * 1.1;
      ctx.globalAlpha = 1 - wave * 0.75;
      traceDiamond(r * (0.45 + 0.62 * wave));
      ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.fillStyle = color;
      traceDiamond(r * 0.34);
      ctx.fill();
      return true;
    }
    if (act === "editing") {
      // Calligraphic writing lines sweeping inside a diamond frame
      ctx.strokeStyle = muted;
      ctx.lineWidth = hair * 0.9;
      traceDiamond(r);
      ctx.stroke();
      ctx.strokeStyle = color;
      ctx.lineWidth = hair * 1.15;
      for (let row = -1; row <= 1; row++) {
        const phase = pxWave(elapsed * 3.2 - row * 0.9);
        const halfW = r * (row === 0 ? 0.44 : 0.28) * (0.45 + 0.55 * phase);
        const y = cy + row * (r * 0.30);
        ctx.beginPath();
        ctx.moveTo(cx - halfW, y);
        ctx.lineTo(cx + halfW, y);
        ctx.stroke();
      }
      return true;
    }
    // THINKING: Gently breathing & rotating editorial 4-point star (✦) inside delicate diamond halo
    ctx.strokeStyle = muted;
    ctx.lineWidth = hair * 0.85;
    ctx.globalAlpha = 0.45 + 0.35 * breath;
    traceDiamond(r * (0.92 + 0.08 * breath));
    ctx.stroke();
    ctx.globalAlpha = 1;

    drawEditorialStar(r * (0.64 + 0.14 * breath), r * 0.22, elapsed * 0.85, 0.86 + 0.14 * breath);
    return true;
  }

  /* Skin 4 (Apex · Racing Telemetry): 6 distinct Pit-Wall RPM Telemetry Indicators */
  function drawClassicIndicator(ctx, w, h, lc, act, elapsed, color, isDark) {
    const pad = Math.min(w, h) * 0.14;
    const innerW = w - pad * 2;
    const innerH = h - pad * 2;
    const track = isDark ? "rgba(241,245,248,0.14)" : "rgba(15,23,42,0.11)";
    const cx = w * 0.5;
    const cy = h * 0.5;

    if (lc === "succeeded") {
      // High-contrast race-green framed badge + crisp bold checkmark
      const p = pxEaseOutQuint(Math.min(1, elapsed / 0.45));
      ctx.fillStyle = isDark ? "rgba(16,185,129,0.20)" : "rgba(0,168,120,0.14)";
      ctx.fillRect(pad, pad, innerW, innerH);
      ctx.strokeStyle = color;
      ctx.lineWidth = Math.max(1.5, w * 0.052);
      ctx.strokeRect(pad, pad, innerW, innerH);

      ctx.lineCap = "square";
      ctx.lineJoin = "miter";
      ctx.lineWidth = Math.max(1.9, w * 0.072);
      ctx.beginPath();
      ctx.moveTo(w * 0.28, h * 0.52);
      ctx.lineTo(w * 0.44, h * 0.68);
      ctx.lineTo(w * 0.44 + (w * 0.30) * p, h * 0.68 - (h * 0.34) * p);
      ctx.stroke();
      return elapsed < 0.7;
    }

    if (lc === "interrupted" || lc === "failed" || lc === "offline") {
      // Red-flag pit halt: locked low bars + sharp crimson diagonal slash
      const bars = 4;
      const gap = innerW * 0.11;
      const bw = (innerW - gap * (bars - 1)) / bars;
      for (let i = 0; i < bars; i++) {
        const x = pad + i * (bw + gap);
        ctx.fillStyle = track;
        ctx.fillRect(x, pad, bw, innerH);
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.45;
        ctx.fillRect(x, pad + innerH * 0.76, bw, innerH * 0.24);
      }
      ctx.globalAlpha = 1;
      ctx.strokeStyle = color;
      ctx.lineWidth = Math.max(1.8, w * 0.068);
      ctx.beginPath();
      ctx.moveTo(pad, pad + innerH);
      ctx.lineTo(pad + innerW, pad);
      ctx.stroke();
      return false;
    }

    if (lc === "waiting_approval" || lc === "waiting_answer") {
      // Pit-stop warning beacon: flashing amber/orange telemetry frame + bold !
      const pulse = pxWave(elapsed * 5.0);
      ctx.fillStyle = color;
      ctx.globalAlpha = 0.12 + 0.18 * pulse;
      ctx.fillRect(pad, pad, innerW, innerH);
      ctx.globalAlpha = 0.55 + 0.45 * pulse;
      ctx.strokeStyle = color;
      ctx.lineWidth = Math.max(1.6, w * 0.055);
      ctx.strokeRect(pad, pad, innerW, innerH);
      ctx.globalAlpha = 1;
      const barW = Math.max(2.0, innerW * 0.16);
      ctx.fillStyle = color;
      ctx.fillRect(cx - barW * 0.5, pad + innerH * 0.16, barW, innerH * 0.42);
      ctx.fillRect(cx - barW * 0.5, pad + innerH * 0.68, barW, innerH * 0.16);
      return true;
    }

    if (lc === "idle") {
      // Standby telemetry: 4 low steady ticks breathing subtly
      const bars = 4;
      const gap = innerW * 0.11;
      const bw = (innerW - gap * (bars - 1)) / bars;
      for (let i = 0; i < bars; i++) {
        const x = pad + i * (bw + gap);
        ctx.fillStyle = track;
        ctx.fillRect(x, pad, bw, innerH);
        const ratio = 0.18 + 0.12 * pxWave(elapsed * 1.2 + i * 0.6);
        const bh = innerH * ratio;
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.65;
        ctx.fillRect(x, pad + innerH - bh, bw, bh);
      }
      ctx.globalAlpha = 1;
      return true;
    }

    if (act === "executing") {
      // EXECUTING: Triple Apex racing speed chevrons (>>>) sweeping left-to-right
      const count = 3;
      const chevH = innerH * 0.74;
      const chevW = innerW * 0.28;
      const stepX = innerW * 0.30;
      const startX = pad + innerW * 0.06;
      const phase = (elapsed * 4.4) % count;
      const redline = isDark ? "#FF7A1A" : "#FF5C00";
      ctx.lineWidth = Math.max(1.8, w * 0.085);
      ctx.lineCap = "square";
      ctx.lineJoin = "miter";
      for (let i = 0; i < count; i++) {
        // Distance behind leading pulse wave (wraps smoothly)
        let d = phase - i;
        if (d < 0) d += count;
        const boost = d < 1.1 ? (1 - d / 1.1) : 0;
        const x = startX + i * stepX;
        ctx.strokeStyle = boost > 0.62 ? redline : color;
        ctx.globalAlpha = 0.24 + 0.76 * boost;
        ctx.beginPath();
        ctx.moveTo(x, cy - chevH * 0.5);
        ctx.lineTo(x + chevW, cy);
        ctx.lineTo(x, cy + chevH * 0.5);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
      return true;
    }

    if (act === "editing") {
      // EDITING: Center-origin symmetric dual-rail write waveform
      const bars = 5;
      const gap = innerW * 0.09;
      const bw = (innerW - gap * (bars - 1)) / bars;
      ctx.fillStyle = track;
      ctx.fillRect(pad, cy - 0.75, innerW, 1.5);
      ctx.fillStyle = color;
      for (let i = 0; i < bars; i++) {
        const x = pad + i * (bw + gap);
        const amp = 0.18 + 0.78 * pxWave(elapsed * 4.6 + i * 0.95);
        const bh = innerH * amp;
        ctx.fillRect(x, cy - bh * 0.5, bw, bh);
      }
      return true;
    }

    // THINKING: 4 calibrated telemetry bars + bright peak-hold caps
    const bars = 4;
    const gap = innerW * 0.11;
    const bw = (innerW - gap * (bars - 1)) / bars;
    const capH = Math.max(1.5, innerH * 0.10);
    for (let i = 0; i < bars; i++) {
      const x = pad + i * (bw + gap);
      ctx.fillStyle = track;
      ctx.fillRect(x, pad, bw, innerH);
      const ratio = 0.22 + 0.66 * pxWave(elapsed * 3.2 + i * 1.15);
      const bh = innerH * ratio;
      ctx.fillStyle = color;
      ctx.globalAlpha = 0.85;
      ctx.fillRect(x, pad + innerH - bh, bw, bh);
      // Floating peak-hold cap
      const peakRatio = Math.min(0.96, ratio + 0.14);
      const peakY = pad + innerH * (1 - peakRatio);
      ctx.globalAlpha = 1;
      ctx.fillRect(x, peakY, bw, capH);
    }
    return true;
  }

  function drawPixelCoreCanvas(canvas, nowMs) {
    const rect = canvas.getBoundingClientRect();
    const w = Math.round(rect.width);
    const h = Math.round(rect.height);
    if (w < 8 || h < 8) return false;
    const dpr = Math.min(window.devicePixelRatio || 1, 3);
    const bw = Math.round(w * dpr);
    const bh = Math.round(h * dpr);
    if (canvas.width !== bw || canvas.height !== bh) {
      canvas.width = bw;
      canvas.height = bh;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return false;

    const skin = canvas.dataset.forceSkin || state.skinChoice || "taste";
    const key = canvas.dataset.coreKey || "default";
    const lc = canvas.dataset.lc || "idle";
    const act = canvas.dataset.act || "thinking";
    let meta = state.coreStateMap.get(key);
    if (!meta || meta.lc !== lc || meta.act !== act) {
      const initialSettled = !meta && (lc === "succeeded" || lc === "interrupted" || lc === "failed");
      meta = { lc, act, startedAt: initialSettled ? nowMs - 1400 : nowMs };
      state.coreStateMap.set(key, meta);
    }
    const elapsed = Math.max(0, (nowMs - meta.startedAt) / 1000);
    const color = skinStatusPalette(skin, lc, act);
    const isDark = document.documentElement.getAttribute("data-theme") !== "light";

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    if (skin === "taste") return drawTasteIndicator(ctx, w, h, lc, act, elapsed, color, isDark);
    if (skin === "impeccable") return drawSwissIndicator(ctx, w, h, lc, act, elapsed, color, isDark);
    if (skin === "classic") return drawClassicIndicator(ctx, w, h, lc, act, elapsed, color, isDark);

    // Skin 4 (AgentPager): Authentic 3x3 Pixel LED Matrix
    const burst = (elapsed < 1.2 && (lc === "waiting_approval" || lc === "waiting_answer" || lc === "succeeded"))
      ? (1 + 0.4 * pxEaseOutCubic(1 - elapsed / 1.2))
      : 1;

    const side = Math.min(w, h) * 0.66;
    const step = side / 3;
    const baseCell = step * 0.60;
    const cx = w * 0.5;
    const cy = h * 0.5;

    for (let i = 0; i < 9; i++) {
      const row = Math.floor(i / 3) - 1;
      const col = (i % 3) - 1;
      const vals = pxCellMotion(lc, act, i, row, col, i * 0.73, elapsed);
      const intensity = Math.max(0, Math.min(1, vals[0]));
      const ox = Math.max(-1, Math.min(1, vals[1]));
      const oy = Math.max(-1, Math.min(1, vals[2]));
      const sc = Math.max(0.62, Math.min(1.28, vals[3]));

      const x = cx + (col + ox) * step;
      const y = cy + (row + oy) * step;
      const cell = baseCell * sc;

      if (isDark && intensity > 0.14) {
        const energy = Math.min(1.2, ((intensity - 0.06) / 0.94) * burst);
        const rad = cell * 1.9;
        const grad = ctx.createRadialGradient(x, y, cell * 0.2, x, y, rad);
        grad.addColorStop(0, color);
        grad.addColorStop(1, "rgba(0,0,0,0)");
        ctx.save();
        ctx.globalAlpha = Math.min(0.42, energy * 0.36);
        ctx.fillStyle = grad;
        ctx.fillRect(x - rad, y - rad, rad * 2, rad * 2);
        ctx.restore();
      }

      ctx.save();
      ctx.globalAlpha = Math.max(0.08, intensity);
      ctx.fillStyle = color;
      ctx.fillRect(x - cell * 0.5, y - cell * 0.5, cell, cell);
      ctx.restore();
    }
    return !(elapsed >= 1.35 && (lc === "succeeded" || lc === "interrupted" || lc === "failed"));
  }

  function syncPixelCoreCanvases() {
    if (state.pixelRafId) return;
    const step = (nowMs) => {
      state.pixelRafId = 0;
      const nodes = document.querySelectorAll("canvas.px-core-canvas");
      if (!nodes.length) return;
      let anyAnimating = false;
      nodes.forEach((c) => {
        if (c.offsetParent === null) return;
        if (drawPixelCoreCanvas(c, nowMs)) anyAnimating = true;
      });
      if (anyAnimating) {
        state.pixelRafId = requestAnimationFrame(step);
      }
    };
    state.pixelRafId = requestAnimationFrame(step);
  }

  /* ==================== IMMERSIVE FULLSCREEN DESK DISPLAY ==================== */
  function deskClockParts() {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const wk = t(`time.wd_${d.getDay()}`);
    return {
      hm: `${pad(d.getHours())}:${pad(d.getMinutes())}`,
      hms: `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`,
      dateStr: `${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${wk}`,
    };
  }

  function wakeDeskHud() {
    const ov = $("deskOverlay");
    if (!ov) return;
    ov.dataset.hudIdle = "false";
    clearTimeout(state.deskHudTimer);
    state.deskHudTimer = setTimeout(() => {
      if (state.deskMode && $("deskOverlay")) $("deskOverlay").dataset.hudIdle = "true";
    }, 4200);
  }

  function updateDeskViewToggleIcon() {
    const btn = $("deskViewToggleBtn");
    if (!btn) return;
    if (state.deskView === "dashboard") {
      // AgentPager 3-row task list pixel icon
      btn.innerHTML = `<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><rect x="0" y="1" width="3" height="3"></rect><rect x="5" y="1" width="11" height="3"></rect><rect x="0" y="6.5" width="3" height="3"></rect><rect x="5" y="6.5" width="11" height="3"></rect><rect x="0" y="12" width="3" height="3"></rect><rect x="5" y="12" width="11" height="3"></rect></svg>`;
    } else {
      // AgentPager 3-bar status dashboard pixel icon
      btn.innerHTML = `<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><rect x="1" y="9" width="3" height="6"></rect><rect x="6.5" y="5" width="3" height="10"></rect><rect x="12" y="1" width="3" height="14"></rect></svg>`;
    }
  }

  function buildDeskQuotaPillsHtml() {
    if (!state.quotas) return "";
    const pills = [];
    const cxWin = state.quotas.codex && state.quotas.codex.windows && state.quotas.codex.windows[0];
    if (cxWin && typeof cxWin.remaining_pct === "number") {
      const pct = Math.max(0, Math.min(100, cxWin.remaining_pct));
      pills.push(`
        <span class="desk-qpill">
          <span class="desk-qpill-tag" data-role="cx">CX</span>
          <span>${formatPctNum(pct)}%</span>
          <span class="desk-qpill-bar"><span class="desk-qpill-fill" data-level="${levelForPct(pct)}" style="width:${pct}%"></span></span>
        </span>
      `);
    }
    const wb = workBuddyCreditInfo(state.quotas);
    if (wb && typeof wb.pct === "number") {
      const pct = Math.max(0, Math.min(100, wb.pct));
      pills.push(`
        <span class="desk-qpill">
          <span class="desk-qpill-tag" data-role="wb">WB</span>
          <span>${escapeHtml(wb.text)}</span>
          <span class="desk-qpill-bar"><span class="desk-qpill-fill" data-level="${levelForPct(pct)}" style="width:${pct}%"></span></span>
        </span>
      `);
    }
    const agGroups = (state.quotas.antigravity && state.quotas.antigravity.groups) || [];
    const gem = agGroups.find((g) => g.id === "gemini") || agGroups[0];
    const agWin = gem && gem.windows && gem.windows[0];
    if (agWin && typeof agWin.remaining_pct === "number") {
      const pct = Math.max(0, Math.min(100, agWin.remaining_pct));
      pills.push(`
        <span class="desk-qpill">
          <span class="desk-qpill-tag" data-role="ag">AG</span>
          <span>${formatPctNum(pct)}%</span>
          <span class="desk-qpill-bar"><span class="desk-qpill-fill" data-level="${levelForPct(pct)}" style="width:${pct}%"></span></span>
        </span>
      `);
    }
    return pills.join("");
  }

  function renderDeskQuotaPills() {
    const el = $("deskQuotaPills");
    if (!el) return;
    el.innerHTML = state.deskView === "dashboard" ? "" : buildDeskQuotaPillsHtml();
  }

  function deskTaskRowHtml(sess, hasUrgent, showHostTag) {
    const tone = sessionTone(sess);
    const isActive = sess.lifecycle === "running" || sess.lifecycle === "waiting_approval" || sess.lifecycle === "waiting_answer";
    const dimmed = hasUrgent && !isActive;
    const tokTxt = sess.token_usage && sess.token_usage.total ? formatCompactTok(sess.token_usage.total) + " tok" : "";
    const nowSec = Math.floor(Date.now() / 1000);
    const liveElapsed = isActive && sess.started_at_epoch
      ? Math.max(0, nowSec - sess.started_at_epoch)
      : (sess.elapsed_sec || 0);
    const timeStr = isActive ? formatElapsedSec(liveElapsed) : formatRelativeAge(sess.updated_at_epoch);
    const agName = sess.agent_name || sess.agent || "";
    const proj = sess.project || "";
    const titleLow = String(sess.title || "").toLowerCase();
    const showProj = proj && proj.toLowerCase() !== agName.toLowerCase() && !titleLow.includes(proj.toLowerCase());
    const rowKey = sess._globalKey || sess.id;
    return `
      <div class="desk-task-row ${isActive ? "is-urgent" : ""} ${dimmed ? "dimmed" : ""}">
        <canvas class="px-core-canvas md" data-core-key="desk:${escapeHtml(rowKey)}" data-lc="${escapeHtml(sess.lifecycle || "idle")}" data-act="${escapeHtml(sess.activity || "thinking")}" aria-hidden="true"></canvas>
        <div class="desk-task-content">
          <div class="desk-task-main">
            <div class="desk-task-title">${escapeHtml(sess.title || t("common.unnamed_session"))}</div>
            ${sess.user_prompt ? `<div class="desk-task-prompt">${escapeHtml(t("desk.you_prefix"))}${escapeHtml(sess.user_prompt)}</div>` : ""}
            <div class="desk-task-step" data-tone="${tone}">${escapeHtml(sess.latest_step || sessionStatusText(sess))}</div>
          </div>
          <div class="desk-task-meta">
            <div class="desk-meta-tags">
              ${showHostTag && sess._deviceName ? `<span class="sess-host-tag">${escapeHtml(sess._deviceName)}</span>` : ""}
              <span class="sess-agent-tag" data-agent="${escapeHtml(sess.agent)}">${escapeHtml(agName)}</span>
              ${showProj ? `<span class="sess-proj-tag">${escapeHtml(proj)}</span>` : ""}
            </div>
            <div class="desk-meta-bottom mono">
              ${tokTxt ? `<span>${tokTxt}</span>` : ""}
              <span data-desk-elapsed="${escapeHtml(rowKey)}" data-live="${isActive ? "1" : "0"}" data-start="${sess.started_at_epoch || 0}">${escapeHtml(timeStr)}</span>
              <i class="desk-status-sq" data-tone="${tone}" aria-hidden="true"></i>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function renderDeskDashboardHtml(clk) {
    const q = state.quotas || {};
    const cx = q.codex || {};
    const cxWin = (cx.windows && cx.windows[0]) || null;
    const cxPct = cxWin && typeof cxWin.remaining_pct === "number" ? cxWin.remaining_pct : null;
    const cxLvl = levelForPct(cxPct);
    const agGroups = (q.antigravity && q.antigravity.groups) || [];
    const gem = agGroups.find((g) => g.id === "gemini") || agGroups[0] || null;
    const cld = agGroups.find((g) => g.id === "claude_gpt") || agGroups[1] || null;
    const gemW = gem && gem.windows && gem.windows[0];
    const cldW = cld && cld.windows && cld.windows[0];
    const sum = (state.sessionsData && state.sessionsData.summary) || { running: 0, waiting: 0, succeeded: 0, total: 0 };
    const topSessions = ((state.sessionsData && state.sessionsData.sessions) || []).slice(0, 3);
    const activeTotal = (sum.running || 0) + (sum.waiting || 0);
    const topLive = topSessions[0] || null;
    const dashLc = !state.activeBaseUrl
      ? "offline"
      : (sum.waiting > 0 ? "waiting_approval" : (sum.running > 0 ? "running" : "idle"));
    const dashAct = (topLive && topLive.lifecycle === "running" && topLive.activity) ? topLive.activity : "thinking";

    const cxWinLbl = (cxWin && String(cxWin.label || "").includes("5 小时"))
      ? t("quota.5h_left")
      : t("quota.weekly_left");
    const cxResetTxt = cxWin && cxWin.reset_label === "已满额"
      ? t("quota.full_ready")
      : t("quota.reset_in", { val: (cxWin && cxWin.reset_label) || "--" });

    const leftPane = `
      <div class="desk-dash-pane">
        <div class="desk-dash-head">
          <div>
            <div class="desk-dash-clock mono" data-desk-clock="hms">${clk.hms}</div>
            <div class="desk-date-line" style="margin-top:4px">${escapeHtml(clk.dateStr)} · ${escapeHtml(state.activeHostLabel || "Host")}</div>
          </div>
          <canvas class="px-core-canvas lg" data-core-key="desk:dash" data-lc="${dashLc}" data-act="${dashAct}" aria-hidden="true"></canvas>
        </div>
        ${state.skinChoice === "taste" ? `
          <div class="desk-dash-dials">
            <div class="desk-dash-dial-item">${dialSvg(cxPct, "codex", "Codex", true)}<span class="desk-dash-dial-lbl">${escapeHtml(t("desk.weekly_lbl"))}</span></div>
            <div class="desk-dash-dial-item">${dialSvg(gemW ? gemW.remaining_pct : null, "gemini", "Gemini", true)}<span class="desk-dash-dial-lbl">${escapeHtml(t("desk.ag_primary"))}</span></div>
            <div class="desk-dash-dial-item">${dialSvg(cldW ? cldW.remaining_pct : null, "claude", "Claude", true)}<span class="desk-dash-dial-lbl">${escapeHtml(t("desk.ag_secondary"))}</span></div>
          </div>
        ` : `
          <div class="desk-quota-hero">
            <div class="desk-quota-hero-top">
              <span class="desk-quota-big mono" data-level="${cxLvl}">${cxPct === null ? "--%" : formatPctNum(cxPct) + "%"}</span>
              <span class="desk-date-line">CODEX ${escapeHtml(cxWinLbl)}</span>
            </div>
            <div class="desk-quota-bar"><div class="desk-quota-bar-fill" data-role="codex" data-level="${cxLvl}" style="width:${cxPct === null ? 0 : Math.max(0, Math.min(100, cxPct))}%"></div></div>
            <span class="desk-date-line">${escapeHtml(cxResetTxt)} · Credits ${escapeHtml(formatCredits(cx))}</span>
          </div>
          ${gemW ? `
            <div class="desk-dash-subrow">
              <div class="desk-dash-subtop"><span>Antigravity · Gemini</span><span class="desk-dash-subval mono">${escapeHtml(t("quota.remaining_pct", { pct: formatPctNum(gemW.remaining_pct) }))}</span></div>
              <div class="desk-quota-bar sm"><div class="desk-quota-bar-fill" data-role="gemini" data-level="${levelForPct(gemW.remaining_pct)}" style="width:${Math.max(0, Math.min(100, gemW.remaining_pct || 0))}%"></div></div>
            </div>
          ` : ""}
          ${cldW ? `
            <div class="desk-dash-subrow">
              <div class="desk-dash-subtop"><span>Antigravity · Claude/GPT</span><span class="desk-dash-subval mono">${escapeHtml(t("quota.remaining_pct", { pct: formatPctNum(cldW.remaining_pct) }))}</span></div>
              <div class="desk-quota-bar sm"><div class="desk-quota-bar-fill" data-role="claude" data-level="${levelForPct(cldW.remaining_pct)}" style="width:${Math.max(0, Math.min(100, cldW.remaining_pct || 0))}%"></div></div>
            </div>
          ` : ""}
        `}
      </div>
    `;

    const rightPane = `
      <div class="desk-dash-pane">
        <div class="activity-kpi-strip">
          <div class="act-kpi" data-tone="run"><span class="act-kpi-num mono">${sum.running || 0}</span><span class="act-kpi-lbl">${escapeHtml(t("desk.kpi_running"))}</span></div>
          <div class="act-kpi" data-tone="wait"><span class="act-kpi-num mono">${sum.waiting || 0}</span><span class="act-kpi-lbl">${escapeHtml(t("desk.kpi_waiting"))}</span></div>
          <div class="act-kpi" data-tone="done"><span class="act-kpi-num mono">${sum.finished ?? sum.succeeded ?? 0}</span><span class="act-kpi-lbl">${escapeHtml(t("desk.kpi_done"))}</span></div>
        </div>
        <div class="mini-sess-list" style="max-height:none">
          ${topSessions.length ? topSessions.map(miniSessionRowHtml).join("") : `<p class="draft-empty" style="text-align:center">${escapeHtml(t("desk.all_idle"))}</p>`}
        </div>
      </div>
    `;

    return `<div class="desk-dash-grid">${leftPane}${rightPane}</div>`;
  }

  function applyDeskBatteryUi(level, charging) {
    const el = $("deskBattery");
    const pctEl = $("deskBatteryPct");
    if (!el || !pctEl) return;
    if (typeof level !== "number" || Number.isNaN(level) || level < 0) {
      el.hidden = true;
      return;
    }
    const clamped = Math.max(0, Math.min(100, Math.round(level)));
    el.hidden = false;
    el.dataset.state = charging ? "charging" : (clamped <= 20 ? "low" : (clamped <= 30 ? "warn" : "normal"));
    const fill = el.querySelector(".desk-batt-fill");
    if (fill) fill.style.width = `${clamped}%`;
    pctEl.textContent = `${clamped}%`;
  }

  let _lastBatteryCheckAt = 0;
  function updateDeskBattery(force) {
    const now = Date.now();
    if (!force && now - _lastBatteryCheckAt < 8000) return;
    _lastBatteryCheckAt = now;
    try {
      if (window.NativeBridge && typeof window.NativeBridge.getBatteryInfo === "function") {
        const raw = window.NativeBridge.getBatteryInfo();
        const info = JSON.parse(raw || "{}");
        applyDeskBatteryUi(info.level, Boolean(info.charging));
        return;
      }
    } catch (_) {}
    if (navigator.getBattery) {
      navigator.getBattery().then((b) => {
        applyDeskBatteryUi(Math.round((b.level || 0) * 100), Boolean(b.charging));
      }).catch(() => {});
    }
  }

  function renderDeskMode() {
    if (!state.deskMode) return;
    const ov = $("deskOverlay");
    const stage = $("deskStage");
    if (!ov || !stage) return;
    ov.dataset.view = state.deskView;
    updateDeskBattery(false);

    const bundle = getAllDevicesSessionsBundle();
    const clk = deskClockParts();
    const online = bundle.onlineHosts > 0 || !!state.activeBaseUrl;
    if ($("deskLinkDot")) $("deskLinkDot").dataset.state = online ? "online" : "offline";
    if ($("deskHostLabel")) {
      $("deskHostLabel").textContent = bundle.deviceCount > 1
        ? t("desk.all_devices_short", { online: bundle.onlineHosts, total: bundle.deviceCount })
        : (state.activeHostLabel || "VoPort AI");
    }
    if ($("deskClockInline")) $("deskClockInline").textContent = clk.hm;
    if ($("deskOfflineBar")) $("deskOfflineBar").hidden = online;
    updateDeskViewToggleIcon();
    renderDeskQuotaPills();

    if (state.deskView === "dashboard") {
      stage.innerHTML = renderDeskDashboardHtml(clk);
      syncPixelCoreCanvases();
      return;
    }

    const sessions = bundle.sessions || [];
    const sum = bundle.summary || { running: 0, waiting: 0, total: 0 };
    const showHostTag = bundle.deviceCount > 1;
    const hasUrgent = (sum.running || 0) > 0 || (sum.waiting || 0) > 0;
    const limitPref = state.deskMaxItems || "auto";
    let maxVisible;
    if (limitPref === "all") {
      maxVisible = sessions.length || 20;
      ov.dataset.deskScroll = "scroll";
    } else if (limitPref === "auto") {
      // Render candidate batch then trim by real DOM height so BOTH Portrait & Landscape pack to 100% full screen with zero scrollbar!
      maxVisible = Math.min(sessions.length, 16);
      ov.dataset.deskScroll = "fit";
    } else {
      const n = Math.max(1, parseInt(limitPref, 10) || 5);
      maxVisible = n;
      ov.dataset.deskScroll = "scroll";
    }
    const shown = sessions.slice(0, maxVisible);

    if (!shown.length) {
      stage.innerHTML = `
        <div class="desk-zen-idle">
          <canvas class="px-core-canvas xl" data-core-key="desk:zen" data-lc="${online ? "idle" : "offline"}" data-act="thinking" aria-hidden="true"></canvas>
          <div class="desk-zen-clock mono" data-desk-clock="hm">${clk.hm}</div>
          <div class="desk-zen-sub">${escapeHtml(t("desk.zen_idle", { date: clk.dateStr }))}</div>
        </div>
      `;
      syncPixelCoreCanvases();
      return;
    }

    const sumState = sum.waiting > 0 ? "wait" : (sum.running > 0 ? "run" : "idle");
    const sumLabel = sum.waiting > 0
      ? t("desk.bar_waiting", { n: sum.waiting })
      : (sum.running > 0 ? t("desk.bar_running", { n: sum.running }) : t("desk.bar_idle", { n: sum.total || 0 }));

    const portPills = buildDeskQuotaPillsHtml();
    stage.innerHTML = `
      <div class="desk-tasks-wrap">
        <div class="desk-clock-hero">
          <span class="desk-clock-big mono" data-desk-clock="hm">${clk.hm}</span>
          <div class="desk-clock-meta">
            <span class="desk-date-line">${escapeHtml(clk.dateStr)}</span>
            <span class="desk-live-summary" data-state="${sumState}">${escapeHtml(sumLabel)}</span>
          </div>
        </div>
        ${portPills ? `<div class="desk-port-quotas mono">${portPills}</div>` : ""}
        <div class="desk-task-list">
          ${shown.map((s) => deskTaskRowHtml(s, hasUrgent, showHostTag)).join("")}
        </div>
      </div>
    `;
    if (limitPref === "auto") {
      const wrapEl = stage.querySelector(".desk-tasks-wrap");
      const listEl = stage.querySelector(".desk-task-list");
      if (listEl && listEl.clientHeight > 40) {
        while (listEl.children.length > 1 && listEl.scrollHeight > listEl.clientHeight + 2) {
          listEl.removeChild(listEl.lastElementChild);
        }
      }
      if (wrapEl) wrapEl.classList.add("is-fitted");
    }
    syncPixelCoreCanvases();
  }

  function tickDeskClock() {
    if (!state.deskMode) return;
    const clk = deskClockParts();
    if ($("deskClockInline")) $("deskClockInline").textContent = clk.hm;
    document.querySelectorAll('[data-desk-clock="hm"]').forEach((el) => { el.textContent = clk.hm; });
    document.querySelectorAll('[data-desk-clock="hms"]').forEach((el) => { el.textContent = clk.hms; });
    const nowSec = Math.floor(Date.now() / 1000);
    document.querySelectorAll('[data-desk-elapsed][data-live="1"]').forEach((el) => {
      const start = Number(el.dataset.start || 0);
      if (start > 0) el.textContent = formatElapsedSec(Math.max(0, nowSec - start));
    });
  }

  async function requestWebWakeLock() {
    if (!state.deskMode) return;
    try {
      if (navigator.wakeLock && typeof navigator.wakeLock.request === "function") {
        if (!state.webWakeLock || state.webWakeLock.released) {
          state.webWakeLock = await navigator.wakeLock.request("screen");
        }
      }
    } catch (_) {}
  }

  function releaseWebWakeLock() {
    const wl = state.webWakeLock;
    state.webWakeLock = null;
    if (wl && typeof wl.release === "function") {
      try { wl.release(); } catch (_) {}
    }
  }

  function enterDeskMode() {
    state.deskMode = true;
    state.deskOrientation = "auto";
    document.body.classList.add("desk-mode-active");
    const ov = $("deskOverlay");
    if (ov) ov.hidden = false;
    updateDeskBattery(true);
    if (native && typeof native.setDeskMode === "function") {
      try { native.setDeskMode(true, state.deskOrientation); } catch (_) {}
    }
    requestWebWakeLock();
    renderDeskMode();
    wakeDeskHud();
    clearInterval(state.deskClockTimer);
    state.deskClockTimer = setInterval(tickDeskClock, 1000);
    scheduleSessionsPolling();
    fetchSessions(true);
  }

  function exitDeskMode() {
    state.deskMode = false;
    clearInterval(state.deskClockTimer);
    clearTimeout(state.deskHudTimer);
    releaseWebWakeLock();
    document.body.classList.remove("desk-mode-active");
    const ov = $("deskOverlay");
    if (ov) ov.hidden = true;
    if (native && typeof native.setDeskMode === "function") {
      try { native.setDeskMode(false, "portrait"); } catch (_) {}
    }
    applyTheme();
    try {
      const bg = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim();
      const tc = document.querySelector('meta[name="theme-color"]');
      if (bg && tc) tc.setAttribute("content", bg);
    } catch (_) {}
    scheduleSessionsPolling();
  }

  function toggleDeskOrientation() {
    const isLand = window.innerWidth > window.innerHeight;
    state.deskOrientation = isLand ? "portrait" : "landscape";
    if (native && typeof native.setDeskMode === "function") {
      try { native.setDeskMode(true, state.deskOrientation); } catch (_) {}
    }
    wakeDeskHud();
    setTimeout(() => { if (state.deskMode) renderDeskMode(); }, 180);
  }

  function openHistoryDrawer() {
    renderDrafts();
    const drawer = $("historyDrawer");
    if (drawer) drawer.hidden = false;
  }

  function closeHistoryDrawer() {
    const drawer = $("historyDrawer");
    if (drawer) drawer.hidden = true;
  }

  function scheduleAutoRefresh() {
    clearInterval(state.refreshTimer);
    if (state.refreshSec > 0) {
      state.refreshTimer = setInterval(() => {
        const visible = typeof document === "undefined" || document.visibilityState !== "hidden";
        const onQuotaSurface = state.tab === "quotas" || state.deskMode;
        if (visible && onQuotaSurface && !state.recording && !state.busy && state.activeBaseUrl) {
          fetchQuotas(false);
        }
      }, state.refreshSec * 1000);
    }
    document.querySelectorAll("[data-refresh-choice]").forEach((b) => {
      b.classList.toggle("active", Number(b.dataset.refreshChoice) === state.refreshSec);
    });
  }

  /* ==================== INPUT, INLINE VOICE & HISTORY ==================== */
  function updateTalkHud() {
    const ag = getAgentMeta(state.agent);
    $("submitBtn").dataset.agent = ag.id;
    updateComposeMeta();

    if (state.quotas && ag.id === "codex") {
      const w = (state.quotas.codex && state.quotas.codex.windows && state.quotas.codex.windows[0]) || null;
      $("talkHudQuota").textContent = w ? t("hud.weekly_quota", { pct: formatPctNum(w.remaining_pct), reset: w.reset_label }) : "CODEX --";
    } else if (state.quotas && ag.id === "antigravity") {
      const gs = (state.quotas.antigravity && state.quotas.antigravity.groups) || [];
      const gem = gs.find((g) => g.id === "gemini");
      const cld = gs.find((g) => g.id === "claude_gpt");
      const gp = gem && gem.windows && gem.windows[0] ? formatPctNum(gem.windows[0].remaining_pct) + "%" : "--";
      const cp = cld && cld.windows && cld.windows[0] ? formatPctNum(cld.windows[0].remaining_pct) + "%" : "--";
      $("talkHudQuota").textContent = `Gemini ${gp} · Claude/GPT ${cp}`;
    } else {
      $("talkHudQuota").textContent = ag.installed ? t("hud.vendor_installed", { vendor: ag.vendor || "Local" }) : t("hud.vendor_quick", { vendor: ag.vendor || "Desktop" });
    }

    const hudState = $("talkHudState");
    if (state.recording) { hudState.textContent = t("hud.recording"); hudState.dataset.state = "rec"; }
    else if (state.busy) { hudState.textContent = t("hud.processing"); hudState.dataset.state = "busy"; }
    else if (!state.activeBaseUrl) { hudState.textContent = t("common.offline"); hudState.dataset.state = "busy"; }
    else if (state.health && state.health.asr_ready) { hudState.textContent = t("hud.voice_ready"); hudState.dataset.state = "ready"; }
    else if (state.health && (state.health.lightweight_mode || state.health.model_ready === false)) { hudState.textContent = t("hud.text_mode"); hudState.dataset.state = "ready"; }
    else { hudState.textContent = t("hud.warming_up"); hudState.dataset.state = "busy"; }
    renderDrafts();
  }

  function setActiveComposeText(text, opts) {
    const append = !!(opts && opts.append);
    const shouldFocus = !!(opts && opts.focus);
    const drawer = $("replyReaderDrawer");
    const isImmersiveOpen = !!(state.readerImmersive && drawer && !drawer.hidden);
    const manualTa = $("manualText");
    const immTa = $("immersiveDraftInput");
    const activeTa = (isImmersiveOpen && immTa) ? immTa : manualTa;
    const baseVal = activeTa ? activeTa.value : (manualTa ? manualTa.value : "");
    let nextVal = String(text || "");
    if (append && baseVal) {
      const sep = !baseVal.endsWith("\n") && !baseVal.endsWith(" ") ? "\n" : "";
      nextVal = baseVal + sep + nextVal;
    }
    if (manualTa) manualTa.value = nextVal;
    if (immTa) immTa.value = nextVal;
    resizeComposeTextarea();
    if (isImmersiveOpen) syncImmersiveComposerUi();
    saveActiveSessionDraft();
    if (activeTa) {
      activeTa.scrollTop = activeTa.scrollHeight;
      if (shouldFocus) {
        try { activeTa.focus(); } catch (_) {}
      }
    }
  }

  function renderDrafts() {
    const ag = getAgentMeta(state.agent);
    const list = state.history[ag.id] || [];
    if ($("draftHeading")) $("draftHeading").textContent = t("history.heading", { agent: ag.name, n: list.length, limit: state.historyLimit });
    const container = $("draftList");
    if (container) {
      if (list.length === 0) {
        container.innerHTML = `<p class="draft-empty">${escapeHtml(t("history.empty", { agent: ag.name, limit: state.historyLimit }))}</p>`;
      } else {
        container.innerHTML = list.slice().reverse().map((item, rIdx) => {
          const idx = list.length - 1 - rIdx;
          const statusLabel = item.status === "sent" ? t("common.sent") : t("common.pending");
          const srcLabel = item.source === "voice" ? "语音" : "文字";
          return `
            <button class="draft-item" type="button" data-history-idx="${idx}">
              <span class="draft-item-text">${escapeHtml(item.text || "")}</span>
              <span class="draft-item-foot mono">
                <span>${escapeHtml(item.time_label || "--:--")} · ${srcLabel}</span>
                <span class="history-badge" data-status="${escapeHtml(item.status || "sent")}">${statusLabel}</span>
              </span>
            </button>
          `;
        }).join("");
        container.querySelectorAll("[data-history-idx]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const entry = list[Number(btn.dataset.historyIdx)];
            if (!entry) return;
            haptic("click");
            closeHistoryDrawer();
            setActiveComposeText(entry.text || "", { append: false, focus: true });
            showSnack(t("history.filled_draft"));
          });
        });
      }
    }
  }

  function updateMicUi() {
    $("composeBox").dataset.recording = String(state.recording);
    $("recInlineBar").setAttribute("aria-hidden", String(!state.recording));
    $("recInlineBar").dataset.cancel = String(state.recording && state.recCancelling && !state.recLocked);
    $("recInlineBar").dataset.locked = String(state.recording && state.recLocked);
    $("micBtn").dataset.recording = String(state.recording);
    $("micBtn").dataset.cancel = String(state.recording && state.recCancelling && !state.recLocked);
    $("micBtn").dataset.locked = String(state.recording && state.recLocked);
    $("micBtn").disabled = state.busy;
    $("submitBtn").disabled = state.busy || state.recording;
    if ($("autoSendToggle")) $("autoSendToggle").setAttribute("aria-checked", String(state.autoSend));

    const cuesEl = $("recGestureCues");
    const lockedActs = $("recLockedActions");
    if (cuesEl) cuesEl.hidden = !state.recording || state.recLocked;
    if (lockedActs) lockedActs.hidden = !state.recording || !state.recLocked;
    if ($("recTrashCue")) $("recTrashCue").dataset.active = String(state.recording && state.recCancelling && !state.recLocked);
    if ($("recTrashText")) $("recTrashText").textContent = (state.recording && state.recCancelling) ? t("mic.release_cancel") : t("mic.slide_cancel");
    if ($("recLockCue")) $("recLockCue").dataset.active = String(state.recording && state.recLockPreview && !state.recLocked);
    if ($("recLockText")) $("recLockText").textContent = (state.recording && state.recLockPreview) ? t("mic.slide_lock_more") : t("mic.slide_lock");

    const lbl = $("micBtnLabel");
    if (lbl) {
      if (!state.recording) lbl.textContent = t("input.hold_to_talk");
      else if (state.recLocked) lbl.textContent = t("mic.locked_tap");
      else if (state.recCancelling) lbl.textContent = t("mic.release_short");
      else lbl.textContent = t("mic.release_send");
    }
    if (!state.recording) {
      state.recCancelling = false;
      state.recLocked = false;
      state.recLockPreview = false;
      $("recClock").textContent = "00:00 / 03:00";
      $("recProgressFill").style.width = "0%";
      document.querySelectorAll("#levelBars span").forEach((bar) => { bar.style.height = "4px"; });
    }
    updateTalkHud();
  }

  function formatClock(ms) {
    const sec = Math.min(MAX_RECORD_SECONDS, Math.floor(ms / 1000));
    return String(Math.floor(sec / 60)).padStart(2, "0") + ":" + String(sec % 60).padStart(2, "0") + " / 03:00";
  }

  function startRecording() {
    if (state.recording || state.busy) return;
    if (!state.activeBaseUrl) { showSnack(t("common.connect_pc_first")); return; }
    if (state.health && !state.health.asr_ready && (state.health.lightweight_mode || state.health.model_ready === false)) {
      showSnack(t("voice.lightweight_hint"));
      return;
    }
    if (!native || typeof native.startAudioCapture !== "function") { showSnack(t("voice.use_native_mic")); return; }
    if (!native.startAudioCapture()) { showSnack(t("voice.allow_mic_retry")); return; }
    haptic("heavy");
    state.recording = true;
    state.recCancelling = false;
    state.recLocked = false;
    state.recLockPreview = false;
    updateMicUi();
  }

  function cancelRecording() {
    if (!state.recording) return;
    haptic("click");
    state.recording = false;
    state.recCancelling = false;
    state.recLocked = false;
    state.recLockPreview = false;
    state.recTouchId = null;
    updateMicUi();
    if (native && typeof native.cancelAudioCapture === "function") {
      try { native.cancelAudioCapture(); } catch (_) {}
    }
    showSnack("已取消本次录音");
  }

  function getActiveSendTarget() {
    const drawer = $("replyReaderDrawer");
    if (state.readerImmersive && drawer && !drawer.hidden && state.readerSessionMeta && state.readerSessionMeta.id) {
      const m = state.readerSessionMeta;
      const aid = m.agent || state.agent;
      const matched = getActiveReaderSession();
      return {
        agent: aid,
        session: {
          id: m.id,
          title: (matched && matched.title) || m.title || "",
          agent: aid,
        },
        newDraft: null,
        isImmersive: true,
      };
    }
    const aid = state.agent;
    return {
      agent: aid,
      session: getSelectedSession(aid),
      newDraft: getNewSessionDraft(aid),
      isImmersive: false,
    };
  }

  function stopRecordingAndUpload() {
    if (!state.recording) return;
    if (state.recCancelling && !state.recLocked) { cancelRecording(); return; }
    haptic("click");
    state.recording = false;
    state.recCancelling = false;
    state.recLocked = false;
    state.recLockPreview = false;
    state.recTouchId = null;
    state.busy = true;
    updateMicUi();
    const injectFlag = state.autoSend ? "1" : "0";
    const autoSendFlag = state.autoSend ? "1" : "0";
    const target = getActiveSendTarget();
    const sel = target.session;
    const newDraft = target.newDraft;
    let sessParams = "";
    if (state.autoSend && newDraft) {
      sessParams = `&new_session=1`;
      if (newDraft.project && newDraft.project !== "未归类对话") {
        sessParams += `&project_name=${encodeURIComponent(newDraft.project)}`;
      }
      if (newDraft.cwd) {
        sessParams += `&project_cwd=${encodeURIComponent(newDraft.cwd)}`;
      }
    } else if (sel && state.autoSend) {
      sessParams = `&session_id=${encodeURIComponent(sel.id)}&session_title=${encodeURIComponent(sel.title)}`;
    }
    const url = `${state.activeBaseUrl}/api/voice/transcribe?agent=${encodeURIComponent(target.agent)}&inject=${injectFlag}&auto_send=${autoSendFlag}${sessParams}`;
    try {
      if (typeof native.stopAudioAndUploadWithToken === "function") native.stopAudioAndUploadWithToken(url, state.activeToken || "");
      else native.stopAudioAndUpload(url);
    } catch (err) { state.busy = false; updateMicUi(); showSnack("音频上传失败：" + err); }
  }

  window.onAudioLevel = (rmsNorm, elapsedMs) => {
    if (!state.recording) return;
    $("recClock").textContent = formatClock(elapsedMs);
    $("recProgressFill").style.width = Math.min(100, (Number(elapsedMs || 0) / (MAX_RECORD_SECONDS * 1000)) * 100).toFixed(1) + "%";
    const bars = document.querySelectorAll("#levelBars span");
    const amp = Math.max(0.08, Math.min(1, Number(rmsNorm || 0)));
    const mid = (bars.length - 1) / 2;
    bars.forEach((bar, idx) => {
      const dist = 1 - Math.abs(idx - mid) / (mid + 1);
      const jitter = 0.72 + ((idx * 37 + Math.floor(elapsedMs / 80)) % 10) * 0.04;
      bar.style.height = Math.max(4, Math.min(18, Math.round(4 + amp * dist * jitter * 14))) + "px";
    });
  };

  window.onAudioUploadComplete = (ok, status, body, error) => {
    state.busy = false;
    updateMicUi();
    if (!ok) {
      if (Number(status || 0) === 0) connectAndSync(false, true);
      showSnack("语音上传失败，已尝试切换链路：" + (error || ("HTTP " + status)));
      return;
    }
    try {
      const res = JSON.parse(body || "{}");
      if (res.drafts) state.drafts = res.drafts;
      if (res.history) state.history = res.history;
      if (res.asr_ms) state.lastAsrInfo = `SenseVoice ${res.asr_ms}ms · 音频 ${(res.duration_ms / 1000).toFixed(1)}s`;
      renderDrafts();
      if (res.ok) {
        haptic("success");
        if (res.injected === false) {
          setActiveComposeText(res.text || "", { append: true, focus: true });
          showSnack(t("voice.filled_draft"));
        } else {
          if (res.new_session) {
            setNewSessionDraft(state.agent, null);
            showSnack(t("chat.sent_new_session", { target: res.app_name || state.agent }), 3000);
          } else if (res.queued) {
            showSnack("任务执行中，语音消息已加入该会话排队", 3200);
          } else {
            showSnack(`已直接发送至 ${res.app_name || state.agent}`);
          }
          fetchComposerState(true);
          setTimeout(() => { fetchSessions(true); fetchComposerState(true); }, 1000);
        }
      } else {
        if (res.text) { setActiveComposeText(res.text, { append: true, focus: false }); }
        showSnack(res.error || "语音识别失败");
      }
    } catch (_) { showSnack("解析转写结果失败"); }
  };

  window.onAudioPermissionResult = (granted) => { showSnack(granted ? "麦克风权限已开启" : "未授予麦克风权限"); };

  async function submitChat(interruptFirst = false) {
    if (state.busy || state.recording) return;
    if (!state.activeBaseUrl) {
      const dev = getActiveDevice();
      const label = dev ? getDeviceDisplayName(dev) : (state.activeHostLabel || "当前电脑");
      haptic("click");
      showSnack(`「${label}」当前未连接，无法发送（请在顶部切换电脑或检查服务）`, 3600);
      return;
    }
    if (state.selectedAttachments.some((a) => a && a.uploading)) {
      showSnack(t("chat.uploading_images"));
      return;
    }
    const input = $("manualText");
    let pendingText = input ? input.value.trim() : "";
    const pendingSkills = state.selectedSkills.slice();
    const pendingModes = state.selectedModes.slice();
    const pendingMcps = state.selectedMcps.slice();
    const pendingAtts = state.selectedAttachments.filter((a) => a && a.path && !a.uploading);

    const target = getActiveSendTarget();
    const sendAgent = target.agent;

    // Only emit native slash commands supported by the active Agent (never fake text prefixes)
    if (pendingModes.length > 0) {
      const allowedIds = new Set(getModesForAgent(sendAgent).map((m) => m.id));
      pendingModes.forEach((mid) => {
        const m = getModeById(mid);
        if (!m || !allowedIds.has(mid)) return;
        if (m.cmd && !pendingSkills.includes(m.cmd)) {
          pendingSkills.unshift(m.cmd);
        }
      });
    }

    haptic("heavy");
    state.busy = true;
    updateMicUi();
    try {
      if (pendingText || pendingSkills.length > 0 || pendingMcps.length > 0 || pendingAtts.length > 0) {
        const clientMsgId = "msg_" + Date.now() + "_" + Math.random().toString(36).slice(2, 8);
        const sel = target.session;
        const newDraft = target.newDraft;
        const explicitInterrupt = (interruptFirst === true);
        const body = {
          agent: sendAgent,
          text: pendingText,
          auto_send: true,
          client_msg_id: clientMsgId,
          interrupt_first: explicitInterrupt,
        };
        if (pendingSkills.length > 0) body.skills = pendingSkills;
        if (pendingMcps.length > 0) body.mcps = pendingMcps;
        if (pendingAtts.length > 0) body.attachments = pendingAtts;
        if (newDraft) {
          body.new_session = true;
          if (newDraft.project && newDraft.project !== "未归类对话") body.project_name = newDraft.project;
          if (newDraft.cwd) body.project_cwd = newDraft.cwd;
        } else if (sel) {
          body.session_id = sel.id;
          body.session_title = sel.title;
        }
        const res = await apiJson("/api/chat/inject", { method: "POST", body });
        if (res.drafts) state.drafts = res.drafts;
        if (res.history) state.history = res.history;
        renderDrafts();
        if (res.ok) {
          clearActiveSessionDraft();
          input.value = "";
          if ($("immersiveDraftInput")) $("immersiveDraftInput").value = "";
          state.selectedSkills = [];
          state.selectedModes = [];
          state.selectedMcps = [];
          state.selectedAttachments = [];
          state.directSendMode = false;
          if (newDraft) setNewSessionDraft(state.agent, null);
          if (state.composeTrayOpen) closeSkillPicker();
          renderComposeTray();
          renderSelectedSkillsBar();
          resizeComposeTextarea();
          updateComposeMeta();
          syncImmersiveComposerUi();
          haptic("success");
          const targetDesc = res.routed_label || res.app_name || getAgentMeta(state.agent).name;
          if (res.new_session) {
            showSnack(t("chat.sent_new_session", { target: targetDesc }), 3200);
          } else if (res.interrupted) {
            showSnack(t("chat.sent_interrupted", { target: targetDesc }), 3200);
          } else if (res.queued) {
            showSnack(t("chat.sent_queued"), 3600);
          } else {
            showSnack(sel ? t("chat.sent_targeted", { target: targetDesc }) : t("chat.sent_generic", { target: targetDesc }));
          }
          if (
            !res.queued
            && !res.new_session
            && state.readerImmersive
            && $("replyReaderDrawer")
            && !$("replyReaderDrawer").hidden
            && state.readerSessionMeta
            && (!sel || sel.id === state.readerSessionMeta.id)
          ) {
            const optText = pendingText
              || (pendingSkills.length ? pendingSkills.join(" ") : "");
            const optImages = pendingAtts
              .filter((a) => a && a.thumb)
              .map((a) => ({ src: a.previewUrl || a.thumb, alt: a.name || "" }));
            if (optText || optImages.length) {
              addReaderOptimisticUserTurn(state.readerSessionMeta.id, optText, optImages);
            }
          }
          renderComposerState();
          fetchComposerState(true);
          setTimeout(() => {
            fetchSessions(true);
            fetchComposerState(true);
            if (state.readerImmersive && !$("replyReaderDrawer").hidden) {
              fetchReplyTurns(state.readerLoadedTurns || 3, false, { silent: true });
            }
          }, 1100);
        } else {
          haptic("heavy");
          const agName = getAgentMeta(state.agent).name;
          const errCodeMap = {
            app_not_running: "chat.app_not_running",
            service_not_running: "chat.service_not_running",
            session_switch_unverified: "chat.session_switch_unverified",
            focus_failed: "chat.focus_failed",
            project_new_session_not_found: "chat.project_new_session_not_found",
          };
          const errMsg = errCodeMap[res.error_code]
            ? t(errCodeMap[res.error_code], { agent: agName })
            : (res.error || t("chat.send_failed"));
          showSnack(errMsg, 5000);
        }
        return;
      }
      const res = await apiJson("/api/chat/submit", { method: "POST", body: { agent: sendAgent } });
      if (res.drafts) state.drafts = res.drafts;
      if (res.history) state.history = res.history;
      renderDrafts();
      if (res.ok) { haptic("success"); showSnack(t("chat.triggered_send")); fetchComposerState(true); }
      else showSnack(res.error || t("chat.send_failed"));
    } catch (err) { showSnack(t("chat.send_failed") + ": " + err.message); }
    finally { state.busy = false; updateMicUi(); }
  }

  async function clearDrafts() {
    state.drafts[state.agent] = [];
    state.history[state.agent] = [];
    state.lastAsrInfo = "";
    renderDrafts();
    if (state.activeBaseUrl) {
      try {
        const res = await apiJson("/api/chat/clear", { method: "POST", body: { agent: state.agent } });
        if (res.history) state.history = res.history;
      } catch (_) {}
    }
    showSnack("已清空当前 Agent 历史记录");
  }

  /* ==================== 4-TAB NAVIGATION ==================== */
  function switchTab(tab) {
    state.tab = tab;
    document.documentElement.dataset.tab = tab;
    $("viewQuotas").classList.toggle("active", tab === "quotas");
    if ($("viewActivity")) $("viewActivity").classList.toggle("active", tab === "activity");
    $("viewVoice").classList.toggle("active", tab === "voice");
    $("viewSettings").classList.toggle("active", tab === "settings");
    ["quotas", "activity", "voice", "settings"].forEach((t) => {
      const btn = document.querySelector(`.bottom-nav [data-tab="${t}"]`);
      if (btn) {
        btn.classList.toggle("active", tab === t);
        btn.setAttribute("aria-current", tab === t ? "page" : "false");
      }
    });
    $("mainScroll").scrollTop = 0;
    syncHomeConnPill();
    if (tab === "quotas" && isHomeAllDevicesMode()) {
      renderHomeAllDevicesOverview();
    }
    if (tab === "activity") { renderActivityView(); fetchSessions(true); fetchAllComposerQueues(); }
    if (tab === "voice") { renderAgentSwitcher(); updateTalkHud(); renderAgentSessionsPanel(); renderSelectedSkillsBar(); renderInteractivePromptCard(); renderComposerState(); fetchSessions(false); fetchSkillsForActiveAgent(false); fetchInteractivePrompt(); fetchComposerState(true); }
    if (tab === "settings") {
      if (state.tab === "settings") closeSettingsDetail();
      renderDeviceList();
      renderAgentToggleList();
      updateSettingsMeta();
      syncPixelCoreCanvases();
    }
    scheduleSessionsPolling();
  }

  window.onNotificationPermissionResult = (granted) => {
    updateNotifyUi();
    if (granted) syncUnreadBadge();
    showSnack(granted ? "通知权限已开启" : "未开启通知权限，可在系统通知设置里手动开启");
  };

  window.onNativeOpenTab = (tab) => {
    if (["quotas", "activity", "voice", "settings"].includes(tab)) switchTab(tab);
  };

  window.onAndroidBack = () => {
    const imgLb = $("replyImgLightbox");
    if (imgLb && !imgLb.hidden) { imgLb.hidden = true; return true; }
    const mmdLb = $("mermaidZoomOverlay");
    if (mmdLb && !mmdLb.hidden) { mmdLb.hidden = true; return true; }
    const actDevSheet = $("activityDevSheet");
    if (actDevSheet && !actDevSheet.hidden) { actDevSheet.hidden = true; return true; }
    const moreMenu = $("readerMoreMenu");
    if (moreMenu && !moreMenu.hidden) { moreMenu.hidden = true; return true; }
    if ($("replyDocDrawer") && !$("replyDocDrawer").hidden) { closeReplyDocPreview(); return true; }
    if (state.deskMode) { exitDeskMode(); return true; }
    if ($("stopConfirmModal") && !$("stopConfirmModal").hidden) { closeStopConfirmModal(); return true; }
    if ($("renameSessionModal") && !$("renameSessionModal").hidden) { closeRenameSessionModal(); return true; }
    if ($("confirmDeleteDeviceModal") && !$("confirmDeleteDeviceModal").hidden) { closeDeleteDeviceConfirm(); return true; }
    if ($("renameDeviceModal") && !$("renameDeviceModal").hidden) { closeRenameModal(); return true; }
    if ($("desktopDownloadModal") && !$("desktopDownloadModal").hidden) { closeDesktopDownloadModal(); return true; }
    if ($("pairSuccessModal") && !$("pairSuccessModal").hidden) { closePairResultModal(); return true; }
    if ($("historyDrawer") && !$("historyDrawer").hidden) { closeHistoryDrawer(); return true; }
    if ($("modelPickerDrawer") && !$("modelPickerDrawer").hidden) { closeModelPicker(); return true; }
    if (state.composeTrayOpen) { closeSkillPicker(); return true; }
    if ($("battleRecordDrawer") && !$("battleRecordDrawer").hidden) { closeBattleRecord(); return true; }
    if ($("replyReaderDrawer") && !$("replyReaderDrawer").hidden) { closeReplyReader(); return true; }
    if (state.tab === "settings" && $("settingsSplitShell") && $("settingsSplitShell").classList.contains("is-detail-open")) {
      closeSettingsDetail();
      return true;
    }
    if ($("hostDropdown") && !$("hostDropdown").hidden) { closeHostDropdown(); return true; }
    if (state.tab !== "quotas") { switchTab("quotas"); return true; }
    const now = Date.now();
    if (now - state.lastBackAt < 1800) return false;
    state.lastBackAt = now;
    showSnack("再按一次返回退出 VoPort");
    return true;
  };

  function hasAnyPairedDevice() {
    return getVisibleDevices().length > 0 || !!state.activeBaseUrl;
  }

  function hasNativeQrScanner() {
    return !!(native && typeof native.startQrScan === "function");
  }

  function openManualDeviceAdd() {
    switchTab("settings");
    switchSettingsCat("devices", true);
    const form = $("addDeviceForm");
    if (form) {
      form.hidden = false;
      setTimeout(() => {
        try { form.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (_) {}
      }, 60);
    }
  }

  function openDesktopDownloadModal() {
    const modal = $("desktopDownloadModal");
    if (modal) modal.hidden = false;
  }

  function closeDesktopDownloadModal() {
    const modal = $("desktopDownloadModal");
    if (modal) modal.hidden = true;
  }

  function renderOnboardingCardHtml(tabKey) {
    const titleKey = tabKey === "activity"
      ? "onboard.title_activity"
      : (tabKey === "voice" ? "onboard.title_voice" : "onboard.title_quota");
    const subKey = tabKey === "activity"
      ? "onboard.sub_activity"
      : (tabKey === "voice" ? "onboard.sub_voice" : "onboard.sub_quota");
    const canScan = hasNativeQrScanner();
    const primaryAction = "scan";
    const primaryLabel = t("onboard.scan_cta");
    const isStandalonePwa = !canScan && !!(
      (window.navigator && window.navigator.standalone === true)
      || (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches)
    );
    const webHintHtml = canScan
      ? ""
      : `<div class="onboard-web-hint">${escapeHtml(t(isStandalonePwa ? "onboard.pwa_hint" : "onboard.web_hint"))}</div>`;
    return `
      <div class="onboard-card">
        <div class="onboard-hero-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <rect x="3" y="4" width="18" height="12" rx="2"></rect>
            <path d="M8 20h8M12 16v4"></path>
          </svg>
        </div>
        <h2 class="onboard-title">${escapeHtml(t(titleKey))}</h2>
        <p class="onboard-sub">${escapeHtml(t(subKey))}</p>
        <div class="onboard-steps">
          <div class="onboard-step">
            <span class="onboard-step-num">1</span>
            <div class="onboard-step-body">
              <strong>${escapeHtml(t("onboard.step1_title"))}</strong>
              <span>${escapeHtml(t("onboard.step1_sub"))}</span>
            </div>
          </div>
          <div class="onboard-step">
            <span class="onboard-step-num">2</span>
            <div class="onboard-step-body">
              <strong>${escapeHtml(t("onboard.step2_title"))}</strong>
              <span>${escapeHtml(t("onboard.step2_sub"))}</span>
            </div>
          </div>
          <div class="onboard-step">
            <span class="onboard-step-num">3</span>
            <div class="onboard-step-body">
              <strong>${escapeHtml(t("onboard.step3_title"))}</strong>
              <span>${escapeHtml(t("onboard.step3_sub"))}</span>
            </div>
          </div>
        </div>
        <button type="button" class="onboard-cta" data-onboard-action="${primaryAction}">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true">
            <path d="M4 7V4h3M20 7V4h-3M4 17v3h3M20 17v3h-3M7 12h10"></path>
          </svg>
          <span>${escapeHtml(primaryLabel)}</span>
        </button>
        ${webHintHtml}
        <div class="onboard-links">
          ${canScan ? `<button type="button" class="onboard-link" data-onboard-action="manual">${escapeHtml(t("onboard.manual_link"))}</button><span class="onboard-link-sep" aria-hidden="true">·</span>` : ""}
          <button type="button" class="onboard-link" data-onboard-action="desktop-dl">${escapeHtml(t("onboard.get_desktop_link"))}</button>
        </div>
      </div>
    `;
  }

  function syncZeroDeviceOnboarding() {
    const isZero = !hasAnyPairedDevice();
    const vQuotas = $("viewQuotas");
    const vActivity = $("viewActivity");
    const vVoice = $("viewVoice");
    const vVoiceHost = $("voiceOnboardHost");
    if (vQuotas) vQuotas.classList.toggle("is-zero-device", isZero);
    if (vActivity) vActivity.classList.toggle("is-zero-device", isZero);
    if (vVoice) vVoice.classList.toggle("is-zero-device", isZero);
    if (isZero) {
      const qCanvas = $("quotaCanvas");
      if (qCanvas) qCanvas.innerHTML = renderOnboardingCardHtml("quota");
      const aList = $("activitySessionList");
      if (aList) aList.innerHTML = renderOnboardingCardHtml("activity");
      if (vVoiceHost) {
        vVoiceHost.hidden = false;
        vVoiceHost.innerHTML = renderOnboardingCardHtml("voice");
      }
      if (!state.activeBaseUrl && $("connPill") && $("connPill").dataset.state !== "connecting") {
        setConnVisual("idle", t("onboard.pill_unpaired"));
        hideBanner();
      }
    } else if (vVoiceHost) {
      vVoiceHost.hidden = true;
      vVoiceHost.innerHTML = "";
    }
  }

  let _jsQrLoadPromise = null;
  function loadJsQrLib() {
    if (typeof window.jsQR === "function") return Promise.resolve(window.jsQR);
    if (_jsQrLoadPromise) return _jsQrLoadPromise;
    _jsQrLoadPromise = new Promise((resolve) => {
      const s = document.createElement("script");
      s.src = "vendor/jsQR.js";
      s.async = true;
      s.onload = () => resolve(typeof window.jsQR === "function" ? window.jsQR : null);
      s.onerror = () => { _jsQrLoadPromise = null; resolve(null); };
      document.head.appendChild(s);
    });
    return _jsQrLoadPromise;
  }

  function _computeOtsuThreshold(rgbaData, pixelCount) {
    const hist = new Uint32Array(256);
    for (let i = 0; i < rgbaData.length; i += 4) {
      const lum = Math.min(255, Math.max(0, Math.round(rgbaData[i] * 0.299 + rgbaData[i + 1] * 0.587 + rgbaData[i + 2] * 0.114)));
      hist[lum]++;
    }
    let sum = 0;
    for (let t = 0; t < 256; t++) sum += t * hist[t];
    let sumB = 0;
    let wB = 0;
    let maxVar = -1;
    let threshold = 128;
    for (let t = 0; t < 256; t++) {
      wB += hist[t];
      if (!wB) continue;
      const wF = pixelCount - wB;
      if (!wF) break;
      sumB += t * hist[t];
      const mB = sumB / wB;
      const mF = (sum - sumB) / wF;
      const between = wB * wF * (mB - mF) * (mB - mF);
      if (between > maxVar) {
        maxVar = between;
        threshold = t;
      }
    }
    return threshold;
  }

  async function decodeQrFromImageFile(file) {
    if (!file) return;
    showSnack(t("pair.qr_decoding"), 2500);
    let imgSource = null;
    let objUrl = "";
    try {
      // Try createImageBitmap first, then fall back to <img> for iOS Safari / standalone PWA camera JPEGs.
      if (typeof createImageBitmap === "function") {
        try {
          const bmp = await createImageBitmap(file);
          if (bmp && bmp.width && bmp.height) imgSource = bmp;
          else if (bmp && typeof bmp.close === "function") bmp.close();
        } catch (_) {}
      }
      if (!imgSource) {
        objUrl = URL.createObjectURL(file);
        imgSource = await new Promise((resolve, reject) => {
          const img = new Image();
          img.onload = () => resolve(img);
          img.onerror = reject;
          img.src = objUrl;
        });
      }
      // Pass 0: native browser BarcodeDetector if available
      if (typeof window.BarcodeDetector === "function") {
        try {
          const det = new window.BarcodeDetector({ formats: ["qr_code"] });
          const hits = await det.detect(imgSource);
          if (hits && hits.length && hits[0].rawValue) {
            await handleQrPairing(hits[0].rawValue);
            return;
          }
        } catch (_) {}
      }
      // Fallback (iOS Safari / PWA / Firefox): pure-JS jsQR multi-scale decode
      const jsQR = await loadJsQrLib();
      if (!jsQR) {
        haptic("heavy");
        showSnack(t("pair.qr_not_found"), 4200);
        return;
      }
      const iw = imgSource.width || imgSource.naturalWidth || 0;
      const ih = imgSource.height || imgSource.naturalHeight || 0;
      if (!iw || !ih) {
        showSnack(t("pair.qr_not_found"), 4200);
        return;
      }
      const cv = document.createElement("canvas");
      const ctx = cv.getContext("2d", { willReadFrequently: true });
      const passes = [
        { maxDim: 2200, crop: 1.0, binarize: false },
        { maxDim: 1600, crop: 1.0, binarize: false },
        { maxDim: 1100, crop: 0.65, binarize: false },
        { maxDim: 900, crop: 0.48, binarize: false },
        { maxDim: 1400, crop: 1.0, binarize: true },
        { maxDim: 1400, crop: 0.72, binarize: true },
        { maxDim: 720, crop: 1.0, binarize: false },
        { maxDim: 480, crop: 0.8, binarize: false },
      ];
      for (const pass of passes) {
        const sw = Math.max(1, Math.round(iw * pass.crop));
        const sh = Math.max(1, Math.round(ih * pass.crop));
        const sx = Math.floor((iw - sw) / 2);
        const sy = Math.floor((ih - sh) / 2);
        const scale = Math.min(1, pass.maxDim / Math.max(sw, sh));
        const dw = Math.max(1, Math.round(sw * scale));
        const dh = Math.max(1, Math.round(sh * scale));
        cv.width = dw;
        cv.height = dh;
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, dw, dh);
        ctx.drawImage(imgSource, sx, sy, sw, sh, 0, 0, dw, dh);
        const imgData = ctx.getImageData(0, 0, dw, dh);
        if (pass.binarize) {
          const d = imgData.data;
          const thr = _computeOtsuThreshold(d, dw * dh);
          for (let i = 0; i < d.length; i += 4) {
            const v = (d[i] * 0.299 + d[i + 1] * 0.587 + d[i + 2] * 0.114) > thr ? 255 : 0;
            d[i] = v; d[i + 1] = v; d[i + 2] = v; d[i + 3] = 255;
          }
        }
        const res = jsQR(imgData.data, dw, dh, { inversionAttempts: "attemptBoth" });
        if (res && res.data) {
          await handleQrPairing(res.data);
          return;
        }
      }
      haptic("heavy");
      showSnack(t("pair.qr_not_found"), 4200);
    } catch (_) {
      haptic("heavy");
      showSnack(t("pair.qr_not_found"), 4200);
    } finally {
      if (objUrl) { try { URL.revokeObjectURL(objUrl); } catch (_) {} }
      if (imgSource && typeof imgSource.close === "function") { try { imgSource.close(); } catch (_) {} }
    }
  }

  function tryFillAddDeviceFromPairingLink(rawText) {
    const s = String(rawText || "").trim();
    if (!/^(voport|aipassport):\/\//i.test(s) && !/^https?:\/\/.*(?:#|\/m\b|token=|pair_code=)/i.test(s)) {
      return false;
    }
    const parsed = parseQrPairingPayload(s);
    if (!parsed || !parsed.hosts || !parsed.hosts.length) return false;
    if (parsed.pairCode) {
      if ($("addDeviceForm")) $("addDeviceForm").hidden = true;
      haptic("success");
      handleQrPairing(s);
      return true;
    }
    if ($("devHostInput")) $("devHostInput").value = parsed.hosts.join(", ");
    if ($("devNameInput") && parsed.name) $("devNameInput").value = cleanDefaultHostname(parsed.name);
    if ($("devTokenInput") && parsed.token) $("devTokenInput").value = parsed.token;
    if (parsed.os && parsed.os !== "Desktop") {
      state.newDeviceOs = parsed.os;
      document.querySelectorAll("[data-dev-os]").forEach((b) => {
        b.classList.toggle("active", b.dataset.devOs === parsed.os);
      });
    }
    haptic("success");
    showSnack(t("pair.paste_link_ok"), 2800);
    return true;
  }

  function launchQrScanner() {
    if (native && typeof native.startQrScan === "function") {
      try { native.startQrScan(); return; }
      catch (err) { showSnack("启动扫码失败：" + err); return; }
    }
    const fileInput = $("webQrFileInput");
    if (fileInput) {
      fileInput.value = "";
      fileInput.click();
      return;
    }
    openManualDeviceAdd();
  }

  function openSettingsDetail(cat, resetScroll) {
    if ($("settingsSplitShell")) {
      $("settingsSplitShell").classList.add("is-detail-open");
    }
    switchSettingsCat(cat, resetScroll);
  }

  function closeSettingsDetail() {
    if ($("settingsSplitShell")) {
      $("settingsSplitShell").classList.remove("is-detail-open");
    }
    updateSettingsSummaries();
    renderDeviceList();
  }

  function switchSettingsCat(cat, resetScroll) {
    const aliasMap = { appearance: "display" };
    const mapped = aliasMap[cat] || cat;
    const valid = ["devices", "display", "input", "alerts", "general", "about"];
    const next = valid.includes(mapped) ? mapped : "devices";
    state.settingsCat = next;
    prefSet("settings_cat", next);
    document.querySelectorAll("[data-settings-cat]").forEach((btn) => {
      const active = btn.dataset.settingsCat === next;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll("[data-settings-panel]").forEach((panel) => {
      const active = panel.dataset.settingsPanel === next;
      panel.hidden = !active;
      panel.classList.toggle("active", active);
    });
    const curDev = getActiveDevice();
    const curDevName = curDev ? getDeviceDisplayName(curDev) : "";
    const metaMap = {
      devices: [curDevName, t("set.scope_device")],
      display: [t("set.cat_display"), t("set.scope_global")],
      input: [t("set.cat_input"), t("set.scope_global")],
      alerts: [t("set.cat_alerts"), t("set.scope_global")],
      general: [t("set.cat_general"), t("set.scope_global")],
      about: [t("set.cat_about"), "VoPort AI Mobile"],
    };
    const [dTitle, dScope] = metaMap[next] || metaMap.devices;
    if ($("settingsDetailTitle")) $("settingsDetailTitle").textContent = dTitle;
    if ($("settingsDetailScope")) $("settingsDetailScope").textContent = dScope;
    if ($("deviceDetailHeading")) $("deviceDetailHeading").textContent = t("set.device_conn_heading", { name: curDevName });
    if ($("deviceDetailActions")) $("deviceDetailActions").hidden = !curDev || !!curDev.builtin;
    if (resetScroll && state.tab === "settings" && $("mainScroll")) {
      $("mainScroll").scrollTop = 0;
    }
    if (next === "devices") {
      renderAgentToggleList();
      updateSettingsMeta();
      syncPixelCoreCanvases();
    }
    if (next === "alerts") {
      updateNotifyUi();
    }
    updateSettingsSummaries();
  }

  function updateInteractionPrefsUi() {
    if ($("hapticEnabledToggle")) {
      $("hapticEnabledToggle").setAttribute("aria-checked", String(!!state.hapticEnabled));
    }
    if ($("ghostPromptToggle")) {
      $("ghostPromptToggle").setAttribute("aria-checked", String(!!state.ghostPromptEnabled));
    }
    if ($("groupSessionsByProjectToggle")) {
      $("groupSessionsByProjectToggle").setAttribute("aria-checked", String(!!state.groupSessionsByProject));
    }
    document.querySelectorAll("[data-desk-limit]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.deskLimit === (state.deskMaxItems || "auto"));
    });
    document.querySelectorAll("[data-reply-turns]").forEach((btn) => {
      btn.classList.toggle("active", Number(btn.dataset.replyTurns) === Number(state.replyDefaultTurns || 3));
    });
    applyReadScale(state.readScale || 1, false);
    const stMode = state.screenTimeoutMode || "system";
    const stMins = Number(state.screenTimeoutMinutes || 5);
    document.querySelectorAll("[data-screen-timeout-mode]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.screenTimeoutMode === stMode);
    });
    const customRow = $("screenTimeoutCustomRow");
    if (customRow) customRow.hidden = stMode !== "custom";
    document.querySelectorAll("[data-screen-timeout-min]").forEach((btn) => {
      btn.classList.toggle("active", Number(btn.dataset.screenTimeoutMin) === stMins);
    });
  }

  function syncNativeScreenTimeoutPolicy() {
    if (native && typeof native.setScreenTimeoutPolicy === "function") {
      try {
        native.setScreenTimeoutPolicy(state.screenTimeoutMode || "system", Number(state.screenTimeoutMinutes || 5));
      } catch (_) {}
    }
  }

  /* ==================== BATTLE RECORD (战绩可查) ==================== */
  const battleState = {
    open: false,
    loading: false,
    range: "30d",
    metric: "value",
    selectedAccount: "",
    selectedRadarIdx: 0,
    selectedHmDate: "",
    selectedBarIdx: -1,
    merged: null,
    sources: [],
  };

  function battleFmtUsd(val) {
    const n = Number(val || 0);
    if (!Number.isFinite(n) || n <= 0) return "$0";
    if (n >= 100) return "$" + Math.round(n).toLocaleString();
    return "$" + n.toFixed(2);
  }

  function battleFmtTokens(n) {
    const v = Number(n || 0);
    if (!Number.isFinite(v) || v <= 0) return "0";
    if (v >= 1_000_000) return (v / 1_000_000).toFixed(v >= 10_000_000 ? 1 : 2) + "M";
    if (v >= 1_000) return (v / 1_000).toFixed(v >= 100_000 ? 0 : 1) + "K";
    return String(Math.round(v));
  }

  function battleFmtBal(val, cur, sym) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "--";
    if (sym) return sym + (n >= 100 ? n.toFixed(1) : n.toFixed(2));
    if (cur === "CNY" || cur === "RMB") return "¥" + n.toFixed(2);
    if (cur === "USD") return "$" + n.toFixed(2);
    return Math.round(n).toLocaleString() + (cur ? " " + cur : "");
  }

  function battleRunwayText(acct) {
    const st = String(acct.runway_status || "");
    if (st === "sampling") return { text: t("battle.runway_sampling"), cls: "muted" };
    if (st === "idle") return { text: t("battle.runway_idle"), cls: "muted" };
    if (st === "over_90") return { text: t("battle.runway_over90"), cls: "" };
    if (typeof acct.runway_days === "number" && Number.isFinite(acct.runway_days)) {
      return { text: t("battle.runway_days", { n: acct.runway_days }), cls: st === "warn" ? "warn" : "" };
    }
    return null;
  }

  function mergeBattleRecords(cacheObj) {
    const entries = Object.values(cacheObj || {}).filter((p) => p && typeof p === "object" && Array.isArray(p.daily));
    const hostSet = new Set();
    const dailyMap = new Map();
    const acctMap = new Map();
    const agentMap = new Map();

    for (const p of entries) {
      const hname = String(p.host_name || "Host");
      const fx = Number(p.fx_usd_cny || 7.25) || 7.25;
      const isUsd = String(p.currency || "").toUpperCase() === "USD";
      const toUsd = (v) => isUsd ? Number(v || 0) : (Number(v || 0) / fx);
      hostSet.add(hname);
      for (const d of p.daily || []) {
        const ds = String(d.date || "");
        if (!ds) continue;
        let cur = dailyMap.get(ds);
        if (!cur) {
          cur = { date: ds, tokens: 0, turns: 0, value_usd: 0, by_account: {} };
          dailyMap.set(ds, cur);
        }
        cur.tokens += Number(d.tokens || 0);
        cur.turns += Number(d.turns || 0);
        const dayUsd = d.value_usd != null ? Number(d.value_usd || 0) : toUsd(d.value_cny);
        cur.value_usd = Math.round((cur.value_usd + dayUsd) * 100) / 100;
        const ba = d.by_account || {};
        for (const [akey, av] of Object.entries(ba)) {
          const prev = cur.by_account[akey] || { tokens: 0, turns: 0, value_usd: 0 };
          const avUsd = av.value_usd != null ? Number(av.value_usd || 0) : toUsd(av.value_cny);
          cur.by_account[akey] = {
            tokens: prev.tokens + Number(av.tokens || 0),
            turns: prev.turns + Number(av.turns || 0),
            value_usd: Math.round((prev.value_usd + avUsd) * 100) / 100,
          };
        }
      }
      for (const a of p.accounts || []) {
        const akey = String(a.account_key || "");
        if (!akey) continue;
        const v30 = toUsd(a.value_30d);
        const v7 = toUsd(a.value_7d);
        const sf30 = a.kind === "sub" ? (isUsd ? Number(a.sub_fee_30d || 20) : 20) : 0;
        let cur = acctMap.get(akey);
        if (!cur) {
          cur = {
            ...a,
            sub_fee_30d: sf30,
            value_30d: Math.round(v30 * 100) / 100,
            value_7d: Math.round(v7 * 100) / 100,
            hosts: new Set([hname]),
          };
          acctMap.set(akey, cur);
        } else {
          cur.hosts.add(hname);
          cur.value_30d = Math.round((Number(cur.value_30d || 0) + v30) * 100) / 100;
          cur.value_7d = Math.round((Number(cur.value_7d || 0) + v7) * 100) / 100;
          cur.tokens_30d = Number(cur.tokens_30d || 0) + Number(a.tokens_30d || 0);
          cur.tokens_7d = Number(cur.tokens_7d || 0) + Number(a.tokens_7d || 0);
          cur.turns_30d = Number(cur.turns_30d || 0) + Number(a.turns_30d || 0);
          cur.turns_7d = Number(cur.turns_7d || 0) + Number(a.turns_7d || 0);
          cur.streak = Math.max(Number(cur.streak || 0), Number(a.streak || 0));
          if (cur.balance == null && a.balance != null) {
            cur.balance = a.balance;
            cur.currency = a.currency;
            cur.currency_symbol = a.currency_symbol;
            cur.daily_burn = a.daily_burn;
            cur.runway_days = a.runway_days;
            cur.runway_status = a.runway_status;
          }
        }
      }
      for (const ag of p.agents || []) {
        const aid = String(ag.agent_id || "");
        if (!aid) continue;
        const v30 = toUsd(ag.value_30d);
        const v7 = toUsd(ag.value_7d);
        let cur = agentMap.get(aid);
        if (!cur) {
          cur = {
            ...ag,
            value_30d: Math.round(v30 * 100) / 100,
            value_7d: Math.round(v7 * 100) / 100,
          };
          agentMap.set(aid, cur);
        } else {
          cur.value_30d = Math.round((Number(cur.value_30d || 0) + v30) * 100) / 100;
          cur.value_7d = Math.round((Number(cur.value_7d || 0) + v7) * 100) / 100;
          cur.tokens_30d = Number(cur.tokens_30d || 0) + Number(ag.tokens_30d || 0);
          cur.tokens_7d = Number(cur.tokens_7d || 0) + Number(ag.tokens_7d || 0);
          cur.turns_30d = Number(cur.turns_30d || 0) + Number(ag.turns_30d || 0);
          cur.turns_7d = Number(cur.turns_7d || 0) + Number(ag.turns_7d || 0);
        }
      }
    }

    const daily = Array.from(dailyMap.values()).sort((a, b) => a.date.localeCompare(b.date)).slice(-180);
    const accounts = Array.from(acctMap.values())
      .map((a) => ({ ...a, host_count: a.hosts ? a.hosts.size : 1 }))
      .sort((a, b) => (b.value_30d - a.value_30d) || (b.tokens_30d - a.tokens_30d) || (b.turns_30d - a.turns_30d));
    const agents = Array.from(agentMap.values())
      .sort((a, b) => (b.value_30d - a.value_30d) || (b.tokens_30d - a.tokens_30d) || (b.turns_30d - a.turns_30d))
      .slice(0, 6);

    return {
      hostCount: Math.max(1, hostSet.size),
      daily,
      accounts,
      agents,
    };
  }

  async function loadBattleRecord(force) {
    battleState.loading = true;
    const bodyEl = $("battleRecordBody");
    if (bodyEl && !battleState.merged) {
      bodyEl.innerHTML = `<div class="vp-loading-block"><voport-loader size="44"></voport-loader><span>${escapeHtml(t("battle.loading"))}</span></div>`;
    }
    let cache = {};
    try {
      cache = JSON.parse(prefGet("battle_record_cache", "{}") || "{}") || {};
    } catch (_) {
      cache = {};
    }
    const targets = [];
    const seenIds = new Set();
    // 1. Collect all paired devices, probing any unprobed device on demand so newly paired hosts are never skipped.
    const pairedList = Array.isArray(state.devices) ? state.devices.slice() : [];
    for (const dev of pairedList) {
      if (!dev || !dev.id || seenIds.has(dev.id)) continue;
      seenIds.add(dev.id);
      const poolEntry = state.hostPool.get(dev.id);
      let baseUrl = (poolEntry && poolEntry.online && poolEntry.baseUrl) ? poolEntry.baseUrl : "";
      if (!baseUrl) {
        try {
          const found = await probeDevice(dev);
          if (found && found.baseUrl) {
            recordPoolOnline(found);
            baseUrl = found.baseUrl;
          }
        } catch (_) {}
      }
      targets.push({
        id: dev.id,
        name: getDeviceDisplayName(dev),
        baseUrl,
        token: dev.token || (poolEntry && poolEntry.token) || "",
      });
    }
    const activeDev = getActiveDevice();
    if (state.activeBaseUrl && (!activeDev || !seenIds.has(activeDev.id))) {
      targets.push({
        id: activeDev ? activeDev.id : "active",
        name: activeDev ? getDeviceDisplayName(activeDev) : (state.activeHostLabel || "Host"),
        baseUrl: state.activeBaseUrl,
        token: state.activeToken || "",
      });
    }

    const qs = `/api/battle-record?days=180${force ? "&force=1" : ""}`;
    const sourceStatuses = [];
    await Promise.all(targets.map(async (tgt) => {
      if (!tgt.baseUrl) {
        sourceStatuses.push({
          id: tgt.id,
          name: tgt.name,
          status: cache[tgt.id] ? "cached" : "offline",
        });
        return;
      }
      try {
        const res = await nativeRequest("GET", tgt.baseUrl + qs, "", 18000, tgt.token);
        if (res && res.ok && res.body) {
          const data = JSON.parse(res.body);
          if (data && data.ok) {
            cache[tgt.id] = data;
            sourceStatuses.push({ id: tgt.id, name: data.host_name || tgt.name, status: "ok" });
            return;
          }
        }
        if (res && res.status === 404) {
          sourceStatuses.push({ id: tgt.id, name: tgt.name, status: "upgrade" });
          return;
        }
        sourceStatuses.push({ id: tgt.id, name: tgt.name, status: cache[tgt.id] ? "cached" : "offline" });
      } catch (_) {
        sourceStatuses.push({ id: tgt.id, name: tgt.name, status: cache[tgt.id] ? "cached" : "offline" });
      }
    }));
    try {
      prefSet("battle_record_cache", JSON.stringify(cache));
    } catch (_) {}

    battleState.sources = sourceStatuses;
    battleState.merged = mergeBattleRecords(cache);
    battleState.loading = false;
    renderBattleRecord();
  }

  function battleMetricVal(item, range, metric) {
    const suf = range === "7d" ? "_7d" : "_30d";
    if (metric === "tokens") return Number(item["tokens" + suf] || 0);
    if (metric === "turns") return Number(item["turns" + suf] || 0);
    return Number(item["value" + suf] || 0);
  }

  function battleDayMetricVal(dayObj, metric, acctKey) {
    const src = acctKey ? ((dayObj.by_account && dayObj.by_account[acctKey]) || { tokens: 0, turns: 0, value_usd: 0 }) : dayObj;
    if (metric === "tokens") return Number(src.tokens || 0);
    if (metric === "turns") return Number(src.turns || 0);
    return Number(src.value_usd != null ? src.value_usd : (src.value_cny || 0));
  }

  function battleFmtMetric(val, metric) {
    if (metric === "tokens") return battleFmtTokens(val);
    if (metric === "turns") return String(Math.round(Number(val || 0)));
    return battleFmtUsd(val);
  }

  function renderBattleRecord() {
    const bodyEl = $("battleRecordBody");
    if (!bodyEl) return;
    const data = battleState.merged;
    if (!data || (!data.accounts.length && !data.daily.some((d) => d.turns > 0 || d.tokens > 0))) {
      bodyEl.innerHTML = `<div class="br-empty">${escapeHtml(t("battle.empty"))}</div>`;
      return;
    }

    const range = battleState.range;
    const metric = battleState.metric;
    const daysN = range === "7d" ? 7 : 30;
    const selKey = battleState.selectedAccount;
    const selAcct = selKey ? data.accounts.find((a) => a.account_key === selKey) || null : null;

    // 1. Hero Compute Value & ROI Card
    const scopeList = selAcct ? [selAcct] : data.accounts;
    let totalVal = 0;
    let subVal = 0;
    let apiVal = 0;
    let subFee = 0;
    let totalTokens = 0;
    let totalTurns = 0;
    let maxStreak = 0;
    for (const a of scopeList) {
      const v = battleMetricVal(a, range, "value");
      totalVal += v;
      if (a.kind === "api") {
        apiVal += v;
      } else {
        subVal += v;
        subFee += Number(a.sub_fee_30d || 20) * (daysN / 30);
      }
      totalTokens += battleMetricVal(a, range, "tokens");
      totalTurns += battleMetricVal(a, range, "turns");
      if (Number(a.streak || 0) > maxStreak) maxStreak = Number(a.streak || 0);
    }
    const actualSpend = subFee + apiVal;
    const netSaved = Math.max(0, subVal - subFee);
    const roiX = subFee > 0 && subVal > 0 ? (subVal / subFee) : 0;
    const dailyAvgVal = totalVal / daysN;
    const costPct = totalVal > 0 ? Math.max(6, Math.min(94, Math.round((actualSpend / Math.max(totalVal, actualSpend)) * 100))) : 50;

    let personaTitle = t("battle.persona_starter");
    if (selAcct) {
      personaTitle = selAcct.name + (selAcct.sub ? " · " + selAcct.sub : "");
    } else if (data.agents.length >= 4) {
      personaTitle = t("battle.persona_balanced");
    } else if (data.agents.length >= 2) {
      personaTitle = t("battle.persona_dual");
    } else if (totalTurns >= 10) {
      personaTitle = t("battle.persona_deep");
    }

    const scopeTag = selAcct
      ? t("battle.scope_single", { devices: selAcct.host_count || 1 })
      : t("battle.scope_summary", { accounts: data.accounts.length, devices: data.hostCount });

    let heroHtml = "";
    if (selAcct && selAcct.kind === "api" && selAcct.balance != null) {
      const rw = battleRunwayText(selAcct);
      const showHeroRwPill = rw && selAcct.runway_status !== "sampling";
      const balStr = battleFmtBal(selAcct.balance, selAcct.currency, selAcct.currency_symbol);
      const burnStr = battleFmtBal(selAcct.daily_burn || 0, selAcct.currency, selAcct.currency_symbol);
      heroHtml = `
        <section class="br-card">
          <div class="br-persona-top">
            <span class="br-persona-title">${escapeHtml(personaTitle)}</span>
            <span class="br-persona-tag mono">${escapeHtml(scopeTag)}</span>
          </div>
          <div class="br-hero-row">
            <span class="br-hero-num mono br-tnum">${escapeHtml(balStr)}</span>
            ${showHeroRwPill ? `<span class="br-roi-pill mono br-tnum">${escapeHtml(rw.text)}</span>` : ""}
          </div>
          <div class="br-kpi-grid">
            <div class="br-kpi-cell">
              <span class="br-kpi-val mono br-tnum">${escapeHtml(balStr)}</span>
              <span class="br-kpi-lbl">${escapeHtml(t("battle.balance_label"))}</span>
            </div>
            <div class="br-kpi-cell">
              <span class="br-kpi-val mono br-tnum">${escapeHtml(burnStr)}</span>
              <span class="br-kpi-lbl">${escapeHtml(t("battle.daily_burn_label"))}</span>
            </div>
            <div class="br-kpi-cell">
              <span class="br-kpi-val mono br-tnum">${escapeHtml(rw ? rw.text : "--")}</span>
              <span class="br-kpi-lbl">${escapeHtml(t("battle.runway_label"))}</span>
            </div>
          </div>
        </section>`;
    } else {
      heroHtml = `
        <section class="br-card">
          <div class="br-persona-top">
            <span class="br-persona-title">${escapeHtml(personaTitle)}</span>
            <span class="br-persona-tag mono">${escapeHtml(scopeTag)}</span>
          </div>
          <div class="br-hero-row">
            <span class="br-hero-num mono br-tnum">≈ ${escapeHtml(battleFmtUsd(totalVal))}</span>
            ${roiX >= 1 ? `<span class="br-roi-pill mono br-tnum">${escapeHtml(t("battle.roi_badge", { x: roiX.toFixed(1) }))}</span>` : ""}
          </div>
          ${subVal > 0 ? `
          <div class="br-roi-bar-wrap">
            <div class="br-roi-track">
              <span class="br-roi-cost" style="width:${costPct}%"></span>
              <span class="br-roi-save"></span>
            </div>
            <div class="br-roi-meta">
              <span>${escapeHtml(t("battle.actual_spend"))} <strong class="mono br-tnum">${escapeHtml(battleFmtUsd(actualSpend))}</strong></span>
              <span>${escapeHtml(t("battle.net_saved"))} <strong class="mono br-tnum">≈ ${escapeHtml(battleFmtUsd(netSaved))}</strong></span>
            </div>
          </div>` : ""}
          <div class="br-kpi-grid">
            <div class="br-kpi-cell">
              <span class="br-kpi-val mono br-tnum">${escapeHtml(battleFmtUsd(dailyAvgVal))}</span>
              <span class="br-kpi-lbl">${escapeHtml(t("battle.daily_avg"))}</span>
            </div>
            <div class="br-kpi-cell">
              <span class="br-kpi-val mono br-tnum">${escapeHtml(battleFmtTokens(totalTokens))}</span>
              <span class="br-kpi-lbl">${escapeHtml(t("battle.total_tokens"))}</span>
            </div>
            <div class="br-kpi-cell">
              <span class="br-kpi-val mono br-tnum">${escapeHtml(t("battle.streak_days", { n: maxStreak }))}</span>
              <span class="br-kpi-lbl">${escapeHtml(t("battle.max_streak"))}</span>
            </div>
          </div>
        </section>`;
    }

    // 2. 6-Axis Hexagonal Radar SVG
    const radarAxes = data.agents.slice(0, 6);
    while (radarAxes.length < 6) {
      radarAxes.push({ agent_id: `slot_${radarAxes.length}`, name: "—", value_30d: 0, value_7d: 0, tokens_30d: 0, tokens_7d: 0, turns_30d: 0, turns_7d: 0 });
    }
    const rVals = radarAxes.map((ag) => battleMetricVal(ag, range, metric));
    const rMax = Math.max(1, ...rVals);
    const cx = 155;
    const cy = 110;
    const R = 76;
    const ringPolys = [0.33, 0.66, 1].map((scale) => {
      const pts = [];
      for (let i = 0; i < 6; i++) {
        const ang = (-Math.PI / 2) + (i * Math.PI / 3);
        pts.push(`${(cx + Math.cos(ang) * R * scale).toFixed(1)},${(cy + Math.sin(ang) * R * scale).toFixed(1)}`);
      }
      return `<polygon class="br-radar-grid" points="${pts.join(" ")}"></polygon>`;
    }).join("");
    const axisLines = [];
    const dataPts = [];
    const dotsHtml = [];
    const labelsHtml = [];
    const activeRadarIdx = Math.max(0, Math.min(5, battleState.selectedRadarIdx));
    for (let i = 0; i < 6; i++) {
      const ang = (-Math.PI / 2) + (i * Math.PI / 3);
      const ax = cx + Math.cos(ang) * R;
      const ay = cy + Math.sin(ang) * R;
      axisLines.push(`<line class="br-radar-axis" x1="${cx}" y1="${cy}" x2="${ax.toFixed(1)}" y2="${ay.toFixed(1)}"></line>`);
      const norm = rVals[i] > 0 ? Math.max(0.16, Math.sqrt(rVals[i] / rMax)) : 0.08;
      const px = cx + Math.cos(ang) * R * norm;
      const py = cy + Math.sin(ang) * R * norm;
      dataPts.push(`${px.toFixed(1)},${py.toFixed(1)}`);
      const isAct = i === activeRadarIdx;
      dotsHtml.push(`<circle class="br-radar-dot ${isAct ? "active" : ""}" cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="${isAct ? 5.2 : 3.8}" data-br-radar="${i}"></circle>`);
      const lx = cx + Math.cos(ang) * (R + 22);
      const ly = cy + Math.sin(ang) * (R + 18) + 4;
      const anchor = Math.abs(Math.cos(ang)) < 0.2 ? "middle" : (Math.cos(ang) > 0 ? "start" : "end");
      labelsHtml.push(`<text class="br-radar-lbl ${isAct ? "active" : ""}" x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="${anchor}" data-br-radar="${i}">${escapeHtml(radarAxes[i].name)}</text>`);
    }
    const selRadarAg = radarAxes[activeRadarIdx];
    const radarTipHtml = selRadarAg && selRadarAg.name !== "—"
      ? `<span>${escapeHtml(selRadarAg.name)}</span><strong class="mono br-tnum">${escapeHtml(battleFmtUsd(battleMetricVal(selRadarAg, range, "value")))} · ${escapeHtml(battleFmtTokens(battleMetricVal(selRadarAg, range, "tokens")))} · ${escapeHtml(String(battleMetricVal(selRadarAg, range, "turns")))}</strong>`
      : `<span>${escapeHtml(t("battle.radar_empty"))}</span>`;

    const radarHtml = `
      <section class="br-card">
        <div class="br-sec-head">
          <span class="br-sec-title">${escapeHtml(t("battle.radar_title"))}</span>
          <span class="br-sec-sub">${escapeHtml(t("battle.radar_sub"))}</span>
        </div>
        <div class="br-radar-wrap">
          <svg class="br-radar-svg" viewBox="0 0 310 220" aria-hidden="true">
            ${ringPolys}
            ${axisLines.join("")}
            <polygon class="br-radar-area" points="${dataPts.join(" ")}"></polygon>
            ${dotsHtml.join("")}
            ${labelsHtml.join("")}
          </svg>
          <div class="br-tip">${radarTipHtml}</div>
        </div>
      </section>`;

    // 3. 180-Day Rounded Activity Heatmap (26 × 7 = 182 slots, pad leading empty if < 182)
    const hmDays = data.daily.slice(-180);
    const hmVals = hmDays.map((d) => battleDayMetricVal(d, metric, selKey));
    const hmMax = Math.max(1, ...hmVals);
    const hmCells = hmDays.map((d, idx) => {
      const v = hmVals[idx];
      let lv = 0;
      if (v > 0) {
        const ratio = v / hmMax;
        lv = ratio >= 0.75 ? 4 : ratio >= 0.45 ? 3 : ratio >= 0.18 ? 2 : 1;
      }
      const isSel = battleState.selectedHmDate === d.date;
      return `<button type="button" class="br-hm-cell ${isSel ? "selected" : ""}" data-lv="${lv}" data-br-hm="${escapeHtml(d.date)}" aria-label="${escapeHtml(d.date)}"></button>`;
    }).join("");
    const selHmObj = battleState.selectedHmDate ? hmDays.find((d) => d.date === battleState.selectedHmDate) : null;
    const hmReadout = selHmObj
      ? `${selHmObj.date} · ${battleFmtMetric(battleDayMetricVal(selHmObj, metric, selKey), metric)}`
      : t("battle.heatmap_hint");

    const heatmapHtml = `
      <section class="br-card">
        <div class="br-sec-head">
          <span class="br-sec-title">${escapeHtml(t("battle.heatmap_title"))}</span>
          <span class="br-sec-sub">${escapeHtml(t("battle.heatmap_sub"))}</span>
        </div>
        <div class="br-hm-grid">${hmCells}</div>
        <div class="br-hm-foot">
          <span class="mono br-tnum">${escapeHtml(hmReadout)}</span>
          <span class="br-hm-legend">
            <span>${escapeHtml(t("battle.heatmap_less"))}</span>
            <i style="background:var(--br-h0)"></i>
            <i style="background:var(--br-h1)"></i>
            <i style="background:var(--br-h2)"></i>
            <i style="background:var(--br-h3)"></i>
            <i style="background:var(--br-h4)"></i>
            <span>${escapeHtml(t("battle.heatmap_more"))}</span>
          </span>
        </div>
      </section>`;

    // 4. 30-Day Continuous Monochrome Trend Bars
    const barDays = data.daily.slice(-30);
    const barVals = barDays.map((d) => battleDayMetricVal(d, metric, selKey));
    const barMax = Math.max(1, ...barVals);
    const selBarIdx = (battleState.selectedBarIdx >= 0 && battleState.selectedBarIdx < barDays.length)
      ? battleState.selectedBarIdx
      : (barDays.length - 1);
    const barsHtml = barDays.map((d, idx) => {
      const v = barVals[idx];
      const hPct = v > 0 ? Math.max(8, Math.round((v / barMax) * 100)) : 4;
      const isAct = idx === selBarIdx;
      return `<button type="button" class="br-bar-col ${isAct ? "active" : ""}" data-br-bar="${idx}" aria-label="${escapeHtml(d.date)}"><span class="br-bar-pill" style="height:${hPct}%"></span></button>`;
    }).join("");
    const selBarDay = barDays[selBarIdx];
    const barReadout = selBarDay
      ? `${selBarDay.date} · ${battleFmtMetric(barVals[selBarIdx], metric)}`
      : t("battle.trend_sub");
    const firstBarLbl = barDays[0] ? barDays[0].date.slice(5) : "";
    const midBarLbl = barDays[Math.floor(barDays.length / 2)] ? barDays[Math.floor(barDays.length / 2)].date.slice(5) : "";
    const lastBarLbl = barDays[barDays.length - 1] ? barDays[barDays.length - 1].date.slice(5) : "";

    const trendHtml = `
      <section class="br-card">
        <div class="br-sec-head">
          <span class="br-sec-title">${escapeHtml(t("battle.trend_title"))}</span>
          <span class="br-sec-sub mono br-tnum">${escapeHtml(barReadout)}</span>
        </div>
        <div class="br-bar-chart">${barsHtml}</div>
        <div class="br-bar-axis mono">
          <span>${escapeHtml(firstBarLbl)}</span>
          <span>${escapeHtml(midBarLbl)}</span>
          <span>${escapeHtml(lastBarLbl)}</span>
        </div>
      </section>`;

    // 5. Cross-Device Account Leaderboard
    const sortedAccts = data.accounts.slice().sort((a, b) => battleMetricVal(b, range, metric) - battleMetricVal(a, range, metric));
    const acctsRows = sortedAccts.map((a) => {
      const isAct = selKey === a.account_key;
      const kindLbl = a.kind === "api" ? t("battle.kind_api") : t("battle.kind_sub");
      const devTag = a.host_count > 1 ? " · " + t("battle.devices_tag", { n: a.host_count }) : "";
      const rw = (a.kind === "api" && a.runway_status !== "sampling") ? battleRunwayText(a) : null;
      const rwHtml = rw ? `<span class="br-runway-pill ${rw.cls} mono">${escapeHtml(rw.text)}</span>` : "";
      const mainVal = a.kind === "api" && a.balance != null && metric === "value"
        ? battleFmtBal(a.balance, a.currency, a.currency_symbol)
        : battleFmtMetric(battleMetricVal(a, range, metric), metric);
      const subValTxt = metric === "value"
        ? `${battleFmtTokens(battleMetricVal(a, range, "tokens"))} · ${battleMetricVal(a, range, "turns")}`
        : battleFmtUsd(battleMetricVal(a, range, "value"));
      const initials = String(a.name || "A").slice(0, 2).toUpperCase();
      const agId = String(a.agent_id || "").trim();
      const agMeta = agId ? getAgentMeta(agId) : null;
      const badgeInner = (agMeta && agMeta.icon && ICON_MAP[agMeta.icon])
        ? iconHtml(agMeta.icon, a.name || agMeta.name)
        : escapeHtml(initials);
      const badgeCls = (agMeta && agMeta.icon && ICON_MAP[agMeta.icon]) ? "br-acct-badge has-icon" : "br-acct-badge mono";
      return `
        <button type="button" class="br-acct-row ${isAct ? "active" : ""}" data-br-acct="${escapeHtml(a.account_key)}">
          <div class="br-acct-left">
            <span class="${badgeCls}">${badgeInner}</span>
            <div class="br-acct-info">
              <span class="br-acct-name">${escapeHtml(a.name)}${rwHtml}</span>
              <span class="br-acct-meta">${escapeHtml(kindLbl)} · ${escapeHtml(a.sub || "")}${escapeHtml(devTag)}</span>
            </div>
          </div>
          <div class="br-acct-right">
            <span class="br-acct-val mono br-tnum">${escapeHtml(mainVal)}</span>
            <span class="br-acct-sub mono br-tnum">${escapeHtml(subValTxt)}</span>
          </div>
        </button>`;
    }).join("");

    const accountsHtml = `
      <section class="br-card">
        <div class="br-sec-head">
          <span class="br-sec-title">${escapeHtml(t("battle.accounts_title"))}</span>
          ${selKey
            ? `<button type="button" class="br-clear-btn" data-br-clear="1">${escapeHtml(t("battle.show_all"))}</button>`
            : `<span class="br-sec-sub">${escapeHtml(t("battle.accounts_sub"))}</span>`}
        </div>
        <div class="br-acct-list">${acctsRows}</div>
      </section>`;

    const srcs = Array.isArray(battleState.sources) ? battleState.sources : [];
    const showSrcStrip = srcs.length > 1 || srcs.some((s) => s.status !== "ok");
    const srcStripHtml = showSrcStrip
      ? `<div class="br-src-strip">${srcs.map((s) => {
          const icon = s.status === "ok" ? "✓" : (s.status === "upgrade" ? "↑" : (s.status === "cached" ? "○" : "×"));
          const extra = s.status === "upgrade"
            ? ` · ${t("battle.src_upgrade")}`
            : (s.status === "cached" ? ` · ${t("battle.src_cached")}` : (s.status === "offline" ? ` · ${t("battle.src_offline")}` : ""));
          return `<span class="br-src-chip" data-st="${escapeHtml(s.status)}">${icon} ${escapeHtml(s.name + extra)}</span>`;
        }).join("")}</div>`
      : "";

    bodyEl.innerHTML = srcStripHtml + heroHtml + radarHtml + heatmapHtml + trendHtml + accountsHtml;
  }

  function openBattleRecord(force) {
    const modal = $("battleRecordDrawer");
    if (!modal) return;
    battleState.open = true;
    modal.hidden = false;
    loadBattleRecord(!!force);
  }

  function closeBattleRecord() {
    const modal = $("battleRecordDrawer");
    if (!modal) return;
    battleState.open = false;
    modal.hidden = true;
  }

  /* ==================== EVENTS & BOOT ==================== */
  function bindEvents() {
    document.querySelectorAll("[data-notify-choice]").forEach((btn) => {
      btn.addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          const mode = btn.dataset.notifyChoice || "finish";
          state.notifyMode = mode;
          prefSet("notify_mode", mode);
          updateNotifyUi();
          showSnack("任务通知：" + (NOTIFY_MODE_LABELS[mode] || mode));
          if (mode !== "off") requestNotificationPermissionIfNeeded();
        });
      });
    });
    if ($("notifyPermBtn")) {
      $("notifyPermBtn").addEventListener("click", () => {
        haptic("click");
        requestNotificationPermissionIfNeeded();
      });
    }
    if ($("notifyTestBtn")) {
      $("notifyTestBtn").addEventListener("click", () => {
        haptic("click");
        if (!native || typeof native.showTaskNotification !== "function") {
          showSnack("测试通知仅在 Android 客户端可用");
          return;
        }
        if (!notificationPermissionGranted()) {
          requestNotificationPermissionIfNeeded();
          showSnack("请先开启通知权限，再点一次测试通知");
          return;
        }
        try {
          native.showTaskNotification("finish", "VoPort 测试通知", "任务结束通知长这样，点开可直达动态页", "test-notification");
          showSnack("已发送一条测试通知（不受上方开关影响）");
        } catch (_) { showSnack("测试通知发送失败"); }
      });
    }
    if ($("notifySettingsBtn")) {
      $("notifySettingsBtn").addEventListener("click", () => {
        haptic("click");
        if (native && typeof native.openNotificationSettings === "function") {
          try { native.openNotificationSettings(); } catch (_) {}
        } else {
          showSnack(t("set.web_unsupported"));
        }
      });
    }
    if ($("externalBadgeToggle")) {
      $("externalBadgeToggle").addEventListener("click", () => {
        haptic("click");
        state.externalBadgeEnabled = !state.externalBadgeEnabled;
        prefSet("external_badge_enabled", state.externalBadgeEnabled ? "1" : "0");
        updateNotifyUi();
        syncUnreadBadge();
        showSnack(state.externalBadgeEnabled ? t("set.ext_badge_on") : t("set.ext_badge_off"));
      });
    }
    $("connPill").addEventListener("click", (e) => { e.stopPropagation(); haptic("click"); toggleHostDropdown(); });
    $("dropdownBackdrop").addEventListener("click", closeHostDropdown);
    if ($("hostDropdownList")) {
      $("hostDropdownList").addEventListener("click", async (e) => {
        const allBtn = e.target && e.target.closest ? e.target.closest("[data-dd-scope]") : null;
        if (allBtn) {
          closeHostDropdown();
          haptic("click");
          state.homeScope = "all";
          prefSet("home_scope_v1", "all");
          syncHomeConnPill();
          if (state.tab === "quotas") {
            renderHomeAllDevicesOverview();
            refreshAllDevicesQuotas(false);
          }
          return;
        }
        const btn = e.target && e.target.closest ? e.target.closest("[data-dd-dev]") : null;
        if (!btn) return;
        const dev = getVisibleDevices().find((d) => d.id === btn.dataset.ddDev);
        closeHostDropdown();
        if (!dev) return;
        haptic("click");
        state.homeScope = "single";
        prefSet("home_scope_v1", "single");
        if (dev.id === state.activeDeviceId && state.activeBaseUrl) {
          if (state.tab === "quotas" && state.quotas) renderQuotas(state.quotas);
          else syncHomeConnPill();
          return;
        }
        await switchToDeviceInstant(dev);
      });
    }
    $("ddScanQrBtn").addEventListener("click", () => { haptic("click"); closeHostDropdown(); launchQrScanner(); });
    $("ddManageBtn").addEventListener("click", () => { haptic("click"); closeHostDropdown(); switchTab("settings"); switchSettingsCat("devices", true); });
    document.querySelectorAll("[data-screen-timeout-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          const nextMode = btn.dataset.screenTimeoutMode || "system";
          state.screenTimeoutMode = nextMode;
          prefSet("screen_timeout_mode", nextMode);
          updateInteractionPrefsUi();
          syncNativeScreenTimeoutPolicy();
          const msg = nextMode === "never"
            ? t("set.timeout_never_toast")
            : (nextMode === "custom" ? t("set.timeout_custom_toast", { m: state.screenTimeoutMinutes }) : t("set.timeout_system_toast"));
          showSnack(msg);
        });
      });
    });
    document.querySelectorAll("[data-screen-timeout-min]").forEach((btn) => {
      btn.addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          const mins = Math.max(1, Number(btn.dataset.screenTimeoutMin) || 5);
          state.screenTimeoutMinutes = mins;
          state.screenTimeoutMode = "custom";
          prefSet("screen_timeout_min", String(mins));
          prefSet("screen_timeout_mode", "custom");
          updateInteractionPrefsUi();
          syncNativeScreenTimeoutPolicy();
          showSnack(t("set.timeout_custom_toast", { m: mins }));
        });
      });
    });
    document.querySelectorAll("[data-lang-choice]").forEach((btn) => {
      const curChoice = window.VoPortI18n ? window.VoPortI18n.getLocaleChoice() : "auto";
      btn.classList.toggle("active", btn.dataset.langChoice === curChoice);
      btn.addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          const nextLang = btn.dataset.langChoice || "auto";
          if (window.VoPortI18n) {
            window.VoPortI18n.setLocaleChoice(nextLang);
            document.querySelectorAll("[data-lang-choice]").forEach((b) => {
              b.classList.toggle("active", b.dataset.langChoice === nextLang);
            });
            if (state.activeBaseUrl) state.activeTransport = classifyTransport(state.activeBaseUrl);
            applyDeviceAppearance(getActiveDevice());
            if (state.quotas) renderQuotas(state.quotas);
            renderActivityView();
            renderAgentSessionsPanel();
            syncZeroDeviceOnboarding();
            renderAgentToggleList();
            renderDeviceList();
            updateTalkHud();
            updateNotifyUi();
            updateSettingsMeta();
            updateComposeMeta();
            updateDesktopFilterUi();
            renderDrafts();
            showSnack(t("set.language_switched", { name: window.VoPortI18n.getLocaleDisplayName(nextLang) }));
          }
        });
      });
    });
    if (window.VoPortI18n) window.VoPortI18n.applyDom(document);

    document.querySelectorAll("[data-settings-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        openSettingsDetail(btn.dataset.settingsCat, true);
      });
    });
    if ($("settingsBackBtn")) {
      $("settingsBackBtn").addEventListener("click", () => {
        haptic("click");
        closeSettingsDetail();
      });
    }
    if ($("deviceDetailRenameBtn")) {
      $("deviceDetailRenameBtn").addEventListener("click", () => {
        const dev = getActiveDevice();
        if (!dev) return;
        haptic("click");
        openRenameModal(dev.id);
      });
    }
    if ($("deviceDetailDeleteBtn")) {
      $("deviceDetailDeleteBtn").addEventListener("click", () => {
        const dev = getActiveDevice();
        if (!dev) return;
        haptic("click");
        openDeleteDeviceConfirm(dev.id);
      });
    }
    if ($("confirmDelCancelBtn")) {
      $("confirmDelCancelBtn").addEventListener("click", () => {
        haptic("click");
        closeDeleteDeviceConfirm();
      });
    }
    if ($("confirmDelOkBtn")) {
      $("confirmDelOkBtn").addEventListener("click", () => {
        haptic("click");
        confirmDeleteDevice();
      });
    }
    if ($("confirmDeleteDeviceModal")) {
      $("confirmDeleteDeviceModal").addEventListener("click", (e) => {
        if (e.target === $("confirmDeleteDeviceModal")) closeDeleteDeviceConfirm();
      });
    }
    if ($("hapticEnabledToggle")) {
      $("hapticEnabledToggle").addEventListener("click", () => {
        preserveMainScroll(() => {
          state.hapticEnabled = !state.hapticEnabled;
          prefSet("haptic_enabled", state.hapticEnabled ? "1" : "0");
          updateInteractionPrefsUi();
          if (state.hapticEnabled) haptic("click");
          showSnack(state.hapticEnabled ? "点击震动反馈：已开启" : "点击震动反馈：已关闭");
        });
      });
    }
    if ($("ghostPromptToggle")) {
      $("ghostPromptToggle").addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          state.ghostPromptEnabled = !state.ghostPromptEnabled;
          prefSet("ghost_prompt_enabled", state.ghostPromptEnabled ? "1" : "0");
          updateInteractionPrefsUi();
          updateComposeMeta();
          showSnack(state.ghostPromptEnabled ? "输入框幽灵提示词：已开启" : "输入框幽灵提示词：已关闭");
        });
      });
    }
    if ($("groupSessionsByProjectToggle")) {
      $("groupSessionsByProjectToggle").addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          state.groupSessionsByProject = !state.groupSessionsByProject;
          prefSet("group_sessions_by_project", state.groupSessionsByProject ? "1" : "0");
          updateInteractionPrefsUi();
          renderAgentSessionsPanel();
          showSnack(state.groupSessionsByProject ? "活跃会话已切换为按项目分组" : "活跃会话已恢复平铺列表");
        });
      });
    }
    $("pairSuccessOkBtn").addEventListener("click", () => { haptic("click"); closePairResultModal(); });
    if ($("desktopDownloadCloseBtn")) {
      $("desktopDownloadCloseBtn").addEventListener("click", () => { haptic("click"); closeDesktopDownloadModal(); });
    }
    if ($("desktopDownloadModal")) {
      $("desktopDownloadModal").addEventListener("click", (e) => {
        if (e.target === $("desktopDownloadModal")) { haptic("click"); closeDesktopDownloadModal(); }
      });
    }
    if ($("desktopDownloadCopyBtn")) {
      $("desktopDownloadCopyBtn").addEventListener("click", () => {
        haptic("click");
        const url = ($("desktopDownloadUrl") && $("desktopDownloadUrl").textContent.trim()) || "https://github.com/Voport/voport-ai/releases/latest";
        if (native && typeof native.copyToClipboard === "function") {
          try { native.copyToClipboard(url); } catch (_) {}
        } else if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(url).catch(() => {});
        }
        showSnack(t("onboard.dl_copied"), 3000);
      });
    }
    document.addEventListener("click", (e) => {
      const btn = e.target && e.target.closest ? e.target.closest("[data-onboard-action]") : null;
      if (!btn) return;
      haptic("click");
      const act = btn.dataset.onboardAction;
      if (act === "scan") launchQrScanner();
      else if (act === "manual") openManualDeviceAdd();
      else if (act === "desktop-dl") openDesktopDownloadModal();
    });
    $("renameCancelBtn").addEventListener("click", () => { haptic("click"); closeRenameModal(); });
    $("renameResetBtn").addEventListener("click", () => { haptic("click"); applyRenameDevice(""); });
    $("renameDeviceForm").addEventListener("submit", (e) => {
      e.preventDefault();
      applyRenameDevice($("renameDeviceInput").value);
    });
    if ($("railAddAgentBtn")) {
      $("railAddAgentBtn").addEventListener("click", () => {
        haptic("click");
        switchTab("settings");
        switchSettingsCat("devices", false);
        setTimeout(() => {
          const el = $("agentToggleList");
          if (el) try { el.scrollIntoView({ behavior: "smooth", block: "center" }); } catch (_) {}
        }, 80);
      });
    }
    if ($("scanTopBtn")) {
      $("scanTopBtn").setAttribute("aria-label", t("home.scan_aria"));
      $("scanTopBtn").addEventListener("click", () => {
        haptic("click");
        launchQrScanner();
      });
    }
    if ($("homeViewSwitch")) {
      $("homeViewSwitch").addEventListener("click", (e) => {
        const btn = e.target && e.target.closest ? e.target.closest("[data-home-group]") : null;
        if (!btn) return;
        const next = btn.dataset.homeGroup === "agent" ? "agent" : "device";
        if (state.homeGroupBy === next) return;
        haptic("click");
        state.homeGroupBy = next;
        prefSet("home_group_by_v1", next);
        renderHomeAllDevicesOverview();
      });
    }
    bindHomePullToRefresh();
    if (!native) {
      document.querySelectorAll('[data-native-only="1"]').forEach((el) => {
        el.classList.add("is-web-unsupported");
        el.addEventListener("click", (e) => {
          e.preventDefault();
          e.stopImmediatePropagation();
          showSnack(t("set.web_unsupported"));
        }, true);
      });
    }
    if ($("desktopOnlyBtn")) {
      $("desktopOnlyBtn").addEventListener("click", () => {
        haptic("click");
        state.desktopSessionsOnly = !state.desktopSessionsOnly;
        prefSet("desktop_sessions_only", state.desktopSessionsOnly ? "1" : "0");
        renderAgentSessionsPanel();
        showSnack(state.desktopSessionsOnly ? "已切换为仅显示桌面端会话" : "已显示桌面端 + CLI 全部会话");
      });
    }
    if ($("newSessionBtn")) {
      $("newSessionBtn").addEventListener("click", () => {
        haptic("click");
        openNewSessionProjectPicker();
      });
    }
    if ($("closeNewSessProjectBtn")) {
      $("closeNewSessProjectBtn").addEventListener("click", () => { haptic("click"); closeNewSessionProjectPicker(); });
    }
    if ($("newSessProjectBackdrop")) {
      $("newSessProjectBackdrop").addEventListener("click", () => { haptic("click"); closeNewSessionProjectPicker(); });
    }
    if ($("newSessProjectList")) {
      $("newSessProjectList").addEventListener("click", (e) => {
        const btn = e.target && e.target.closest ? e.target.closest("[data-pick-new-proj]") : null;
        if (!btn) return;
        haptic("click");
        const proj = btn.dataset.pickNewProj || "未归类对话";
        const cwd = btn.dataset.pickNewCwd || "";
        closeNewSessionProjectPicker();
        setNewSessionDraft(state.agent, { project: proj, cwd });
        const ta = $("manualText");
        if (ta) { ta.focus(); scrollFocusedInputIntoView(); }
        showSnack(t("new_sess.ready_toast", { project: proj }));
      });
    }
    if ($("closeComposeBtn")) {
      $("closeComposeBtn").addEventListener("click", () => {
        haptic("click");
        setNewSessionDraft(state.agent, null);
        setSelectedSession(state.agent, null);
      });
    }
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && !state.recording && !state.busy) {
        state.activeMissCount = 0;
        const dev = getActiveDevice();
        if (dev) {
          probeDevice(dev).then((fresh) => {
            if (!fresh || dev.id !== state.activeDeviceId) return;
            recordPoolOnline(fresh);
            state.activeBaseUrl = fresh.baseUrl;
            state.activeTransport = fresh.transportLabel;
            state.health = fresh.health;
            if (fresh.health && Array.isArray(fresh.health.agents) && fresh.health.agents.length > 0) {
              applyDeviceAgentRoster(dev.id, fresh.health.agents);
              renderAgentToggleList();
              renderAgentSwitcher();
            }
            setConnVisual("online", getDeviceDisplayName(dev));
            hideBanner();
            updateSettingsMeta();
            fetchSessions(false);
          }).catch(() => {});
        }
      }
    });

    if ($("historyBtn")) {
      $("historyBtn").addEventListener("click", () => { haptic("click"); openHistoryDrawer(); });
    }
    if ($("closeHistoryBtn")) {
      $("closeHistoryBtn").addEventListener("click", () => { haptic("click"); closeHistoryDrawer(); });
    }
    if ($("historyBackdrop")) {
      $("historyBackdrop").addEventListener("click", () => { closeHistoryDrawer(); });
    }
    if ($("replyReaderBody")) {
      $("replyReaderBody").addEventListener("scroll", () => {
        syncReaderScrollBottomBtn();
        const b = $("replyReaderBody");
        if (!b || state.readerLoadingMore || !state.readerHasMore) return;
        if (b.scrollTop <= 28) {
          loadMoreReplyTurns();
        }
      }, { passive: true });
    }
    if ($("readerScrollBottomBtn")) {
      $("readerScrollBottomBtn").addEventListener("click", () => {
        haptic("click");
        const b = $("replyReaderBody");
        if (!b) return;
        try {
          b.scrollTo({ top: b.scrollHeight, behavior: "smooth" });
        } catch (_) {
          b.scrollTop = b.scrollHeight;
        }
        setReaderNewReplyHint(false);
        $("readerScrollBottomBtn").hidden = true;
      });
    }
    if ($("readerBgBannerMain")) {
      $("readerBgBannerMain").addEventListener("click", async () => {
        const s = state.readerBgBannerSession;
        if (!s || !s.id) { hideReaderBgBanner(); return; }
        haptic("click");
        hideReaderBgBanner();
        const targetAgent = s.agent || state.agent;
        const targetDev = s._deviceId || state.activeDeviceId;
        if (state.readerImmersive) {
          saveActiveSessionDraft();
          if (targetDev && targetDev !== state.activeDeviceId) {
            const devObj = getVisibleDevices().find((d) => d.id === targetDev);
            if (devObj) {
              try { await switchToDeviceInstant(devObj); } catch (_) {}
            }
          }
          if (targetAgent && targetAgent !== state.agent) {
            saveSelectedAgent(targetAgent);
          }
          setSelectedSession(targetAgent, s);
          restoreActiveSessionDraft();
          updateComposeMeta();
          fetchComposerState(true);
        }
        openReplyReader(s.id, s.title || "", targetAgent, targetDev, { immersive: state.readerImmersive });
      });
    }
    if ($("readerBgBannerClose")) {
      $("readerBgBannerClose").addEventListener("click", (e) => {
        e.stopPropagation();
        haptic("click");
        hideReaderBgBanner();
      });
    }
    bindReplyDocControls();
    if ($("closeReplyReaderBtn")) {
      $("closeReplyReaderBtn").addEventListener("click", () => { haptic("click"); closeReplyReader(); });
    }
    if ($("replyReaderBackdrop")) {
      $("replyReaderBackdrop").addEventListener("click", () => { closeReplyReader(); });
    }
    if ($("readerFontDecBtn")) {
      $("readerFontDecBtn").addEventListener("click", () => {
        haptic("click");
        const curIdx = READ_SCALES.indexOf(normalizeReadScale(state.readScale || 1));
        if (curIdx > 0) applyReadScale(READ_SCALES[curIdx - 1], true);
      });
    }
    if ($("readerFontIncBtn")) {
      $("readerFontIncBtn").addEventListener("click", () => {
        haptic("click");
        const curIdx = READ_SCALES.indexOf(normalizeReadScale(state.readScale || 1));
        if (curIdx < READ_SCALES.length - 1) applyReadScale(READ_SCALES[curIdx + 1], true);
      });
    }
    if ($("replyReaderRetryBtn")) {
      $("replyReaderRetryBtn").addEventListener("click", async () => {
        haptic("click");
        const meta = state.readerSessionMeta;
        if (!meta) return;
        const ok = await retryDesktopSession(meta.agent || "antigravity", meta.id || "", meta.title || "", $("replyReaderRetryBtn"));
        if (ok) closeReplyReader();
      });
    }
    if ($("immersiveRetryBtn")) {
      $("immersiveRetryBtn").addEventListener("click", async () => {
        haptic("click");
        const sess = getActiveImmersiveSession() || state.readerSessionMeta || {};
        const ok = await retryDesktopSession(sess.agent || "antigravity", sess.id || "", sess.title || "", $("immersiveRetryBtn"));
        if (ok) {
          setTimeout(() => { fetchSessions(true).catch(() => {}); }, 1000);
        }
      });
    }
    if ($("immersiveStopBtn")) {
      $("immersiveStopBtn").addEventListener("click", () => {
        haptic("click");
        const sess = getActiveImmersiveSession() || state.readerSessionMeta || {};
        openStopConfirmModal(sess.id || "", sess.title || "", sess.agent || state.agent || "");
      });
    }
    if ($("replyReaderContinueBtn")) {
      $("replyReaderContinueBtn").addEventListener("click", async () => {
        haptic("click");
        const meta = state.readerSessionMeta;
        closeReplyReader();
        if (meta && meta.agent) {
          if (meta.deviceId && meta.deviceId !== state.activeDeviceId) {
            const targetDev = getVisibleDevices().find((d) => d.id === meta.deviceId);
            if (targetDev) await switchToDeviceInstant(targetDev);
          }
          if (!state.enabledAgents.includes(meta.agent)) {
            state.enabledAgents.push(meta.agent);
            saveEnabledAgents();
          }
          saveSelectedAgent(meta.agent);
          setSelectedSession(meta.agent, { id: meta.id, title: meta.title });
          switchTab("voice");
          setTimeout(() => {
            const ta = $("manualText");
            if (ta) { ta.focus(); scrollFocusedInputIntoView(); }
          }, 120);
        }
      });
    }
    if ($("skillPickerBtn")) {
      $("skillPickerBtn").addEventListener("click", () => { haptic("click"); toggleComposeTray(); });
    }
    if ($("skillSearchInput")) {
      $("skillSearchInput").addEventListener("input", () => { renderComposeTray(); });
    }
    document.querySelectorAll("[data-tray-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        state.toolboxTab = btn.dataset.trayTab || "media";
        if ($("skillSearchInput")) $("skillSearchInput").value = "";
        renderComposeTray();
        if (state.toolboxTab === "media" && !state.recentPhotosLoaded) loadRecentPhotosNative();
        else if (state.toolboxTab !== "media") fetchSkillsForActiveAgent(false);
      });
    });
    if ($("attachFileInput")) {
      $("attachFileInput").addEventListener("change", async (e) => {
        const input = e.target;
        const files = input && input.files ? Array.from(input.files) : [];
        if (!files.length) return;
        if (!state.activeBaseUrl) {
          showSnack("当前电脑未连接，无法上传附件");
          return;
        }
        await uploadFilesWithProgressAndDedup(files);
        try { input.value = ""; } catch (_) {}
      });
    }

    // Dual Input Mode setting toggle & Discord-style immersive composer bindings
    applyInputModeUi();
    document.querySelectorAll("[data-input-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.dataset.inputMode === "compact" ? "compact" : "immersive";
        state.inputMode = mode;
        prefSet("input_mode_v1", mode);
        applyInputModeUi();
        if (mode === "immersive") {
          delete state.selectedSessionByAgent[state.agent];
        }
        updateComposeMeta();
        renderAgentSessionsPanel();
        haptic("click");
        showSnack(mode === "immersive" ? "已切换为全屏对话模式" : "已切换为列表直输模式");
      });
    });
    if ($("manualText")) {
      let draftSaveTimer = null;
      $("manualText").addEventListener("input", () => {
        if ($("immersiveDraftInput") && $("immersiveDraftInput").value !== $("manualText").value) {
          $("immersiveDraftInput").value = $("manualText").value;
        }
        if (draftSaveTimer) clearTimeout(draftSaveTimer);
        draftSaveTimer = setTimeout(() => { saveActiveSessionDraft(); }, 250);
      });
    }
    if ($("readerBackBtn")) {
      $("readerBackBtn").addEventListener("click", () => { haptic("click"); closeReplyReader(); });
    }
    if ($("readerMoreBtn") && $("readerMoreMenu")) {
      $("readerMoreBtn").addEventListener("click", (e) => {
        e.stopPropagation();
        haptic("click");
        const menu = $("readerMoreMenu");
        const open = menu.hidden;
        menu.hidden = !open;
        $("readerMoreBtn").setAttribute("aria-expanded", String(open));
      });
      document.addEventListener("click", (e) => {
        const menu = $("readerMoreMenu");
        if (!menu || menu.hidden) return;
        if (!menu.contains(e.target) && e.target !== $("readerMoreBtn") && !$("readerMoreBtn").contains(e.target)) {
          menu.hidden = true;
          $("readerMoreBtn").setAttribute("aria-expanded", "false");
        }
      });
    }
    if ($("readerRenameSessBtn")) {
      $("readerRenameSessBtn").addEventListener("click", () => {
        haptic("click");
        if ($("readerMoreMenu")) $("readerMoreMenu").hidden = true;
        if ($("readerMoreBtn")) $("readerMoreBtn").setAttribute("aria-expanded", "false");
        openRenameSessionModal();
      });
    }
    if ($("readerMarkUnreadBtn")) {
      $("readerMarkUnreadBtn").addEventListener("click", () => {
        haptic("click");
        if ($("readerMoreMenu")) $("readerMoreMenu").hidden = true;
        if ($("readerMoreBtn")) $("readerMoreBtn").setAttribute("aria-expanded", "false");
        const meta = state.readerSessionMeta;
        if (!meta || !meta.id) return;
        closeReplyReader();
        markSessionUnreadManual(meta.id, meta.agent || state.agent);
        showSnack(t("reader.marked_unread"));
      });
    }
    if ($("renameSessionForm")) {
      $("renameSessionForm").addEventListener("submit", (e) => {
        e.preventDefault();
        haptic("click");
        const meta = state.readerSessionMeta;
        const input = $("renameSessionInput");
        if (!meta || !meta.id || !input) { closeRenameSessionModal(); return; }
        const val = input.value.trim();
        const isOrig = val === String(meta.title || "").trim();
        saveSessionAlias(meta.id, isOrig ? "" : val);
        const heading = $("replyReaderHeading");
        if (heading) heading.textContent = getSessionDisplayTitle(meta.id, meta.title || "完整回复");
        renderAgentSessionsPanel();
        renderActivityView();
        closeRenameSessionModal();
        if (!val || isOrig) {
          showSnack(t("reader.rename_reset_toast"));
        } else {
          showSnack(t("reader.renamed_toast", { name: val }));
        }
      });
    }
    if ($("renameSessResetBtn")) {
      $("renameSessResetBtn").addEventListener("click", () => {
        haptic("click");
        const meta = state.readerSessionMeta;
        if (meta && meta.id) {
          saveSessionAlias(meta.id, "");
          const heading = $("replyReaderHeading");
          if (heading) heading.textContent = getSessionDisplayTitle(meta.id, meta.title || "完整回复");
          renderAgentSessionsPanel();
          renderActivityView();
        }
        closeRenameSessionModal();
        showSnack(t("reader.rename_reset_toast"));
      });
    }
    if ($("renameSessCancelBtn")) {
      $("renameSessCancelBtn").addEventListener("click", () => { haptic("click"); closeRenameSessionModal(); });
    }
    if ($("renameSessionModal")) {
      $("renameSessionModal").addEventListener("click", (e) => {
        if (e.target === $("renameSessionModal")) closeRenameSessionModal();
      });
    }
    if ($("readerModelBtn")) {
      $("readerModelBtn").addEventListener("click", () => { haptic("click"); openModelPicker(false); });
    }
    if ($("immersiveDraftInput")) {
      let immSaveTimer = null;
      $("immersiveDraftInput").addEventListener("input", () => {
        const v = $("immersiveDraftInput").value;
        if ($("manualText")) $("manualText").value = v;
        syncImmersiveComposerUi();
        if (immSaveTimer) clearTimeout(immSaveTimer);
        immSaveTimer = setTimeout(() => { saveActiveSessionDraft(); }, 250);
      });
      $("immersiveDraftInput").addEventListener("focus", () => {
        if (state.composeTrayOpen) closeSkillPicker();
        setTimeout(syncImmersiveViewport, 60);
        setTimeout(syncImmersiveViewport, 280);
      });
      $("immersiveDraftInput").addEventListener("blur", () => {
        setTimeout(syncImmersiveViewport, 120);
      });
      $("immersiveDraftInput").addEventListener("scroll", () => {
        requestAnimationFrame(syncImmersiveViewport);
      }, { passive: true });
    }
    if (window.visualViewport) {
      window.visualViewport.addEventListener("resize", syncImmersiveViewport);
      window.visualViewport.addEventListener("scroll", syncImmersiveViewport);
    }
    if ($("immersiveQueueBar")) {
      $("immersiveQueueBar").addEventListener("click", (e) => {
        const steerBtn = e.target && e.target.closest ? e.target.closest("[data-steer-id]") : null;
        if (steerBtn) {
          e.preventDefault();
          e.stopPropagation();
          steerQueuedMessage(
            steerBtn.dataset.steerId || "",
            steerBtn.dataset.steerText || "",
            steerBtn.dataset.steerSess || "",
            steerBtn.dataset.steerTitle || "",
            steerBtn.dataset.steerAgent || state.agent
          );
          setTimeout(renderImmersiveQueueBar, 250);
          return;
        }
        const dismissBtn = e.target && e.target.closest ? e.target.closest("[data-dismiss-queue]") : null;
        if (dismissBtn) {
          e.preventDefault();
          e.stopPropagation();
          dismissQueuedMessage(
            dismissBtn.dataset.dismissQueue || "",
            dismissBtn.dataset.dismissSess || "",
            dismissBtn.dataset.dismissAgent || state.agent
          );
          setTimeout(renderImmersiveQueueBar, 120);
        }
      });
    }
    if ($("immersiveSelectedBar")) {
      $("immersiveSelectedBar").addEventListener("click", (e) => {
        const rmAtt = e.target && e.target.closest ? e.target.closest("[data-rm-att]") : null;
        if (rmAtt) {
          e.stopPropagation();
          const idx = Number(rmAtt.dataset.rmAtt);
          if (Number.isInteger(idx) && idx >= 0) {
            state.selectedAttachments.splice(idx, 1);
            renderSelectedSkillsBar();
            saveActiveSessionDraft();
          }
          return;
        }
        const prevAtt = e.target && e.target.closest ? e.target.closest("[data-preview-att]") : null;
        if (prevAtt) {
          const idx = Number(prevAtt.dataset.previewAtt);
          if (Number.isInteger(idx) && idx >= 0) {
            haptic("click");
            previewSelectedAttachment(idx);
          }
          return;
        }
        const rmSkill = e.target && e.target.closest ? e.target.closest("[data-rm-skill]") : null;
        if (rmSkill) {
          state.selectedSkills = state.selectedSkills.filter((x) => x !== rmSkill.dataset.rmSkill);
          renderSelectedSkillsBar();
          saveActiveSessionDraft();
          return;
        }
        const rmMode = e.target && e.target.closest ? e.target.closest("[data-rm-mode]") : null;
        if (rmMode) {
          state.selectedModes = state.selectedModes.filter((x) => x !== rmMode.dataset.rmMode);
          renderSelectedSkillsBar();
          saveActiveSessionDraft();
        }
      });
    }
    if ($("immersivePlusBtn")) {
      $("immersivePlusBtn").addEventListener("click", () => {
        haptic("click");
        if (state.composeTrayOpen) {
          closeSkillPicker();
        } else {
          if ($("immersiveDraftInput")) $("immersiveDraftInput").blur();
          mountComposeTrayTo(true);
          openSkillPicker();
        }
        syncImmersiveComposerUi();
      });
    }
    if ($("immersiveHistoryBtn")) {
      $("immersiveHistoryBtn").addEventListener("click", () => { haptic("click"); openHistoryDrawer(); });
    }
    if ($("immersiveMicBtn")) {
      const mBtn = $("immersiveMicBtn");
      mBtn.addEventListener("touchstart", (e) => { e.preventDefault(); startRecording(); }, { passive: false });
      mBtn.addEventListener("touchend", (e) => { e.preventDefault(); stopRecordingAndUpload(); }, { passive: false });
      mBtn.addEventListener("touchcancel", () => { cancelRecording(); });
      mBtn.addEventListener("click", () => {
        if (!native || typeof native.startAudioCapture !== "function") {
          showSnack("请在手机 App 中按住麦克风说话");
        }
      });
    }
    if ($("immersiveSendBtn")) {
      $("immersiveSendBtn").addEventListener("click", () => {
        const btn = $("submitBtn");
        if (btn) btn.click();
      });
    }
    if ($("composeTrayBody")) {
      $("composeTrayBody").addEventListener("click", (e) => {
        const actBtn = e.target && e.target.closest ? e.target.closest("[data-tray-act]") : null;
        if (actBtn) {
          haptic("click");
          const act = actBtn.dataset.trayAct;
          if (act === "req_media_perm") {
            if (native && typeof native.requestMediaPermission === "function") {
              try { native.requestMediaPermission(); } catch (_) {}
            }
          } else if (act === "pick_sys_file") {
            if (!state.activeBaseUrl) { showSnack("当前电脑未连接，无法上传附件"); return; }
            if (native && typeof native.pickSystemFile === "function") {
              try { native.pickSystemFile(state.activeBaseUrl, state.activeToken || ""); } catch (_) {}
            } else {
              const fi = $("attachFileInput");
              if (fi) { fi.value = ""; fi.click(); }
            }
          }
          return;
        }
        const photoBtn = e.target && e.target.closest ? e.target.closest("[data-tray-photo]") : null;
        if (photoBtn) {
          const pid = photoBtn.dataset.trayPhoto;
          const photo = state.recentPhotos.find((p) => p.id === pid);
          if (photo) uploadNativePhotoTile(photo);
          return;
        }
        const modeBtn = e.target && e.target.closest ? e.target.closest("[data-pick-mode]") : null;
        if (modeBtn) {
          const mid = modeBtn.dataset.pickMode;
          haptic("click");
          if (state.selectedModes.includes(mid)) {
            state.selectedModes = state.selectedModes.filter((x) => x !== mid);
          } else {
            state.selectedModes.push(mid);
          }
          renderSelectedSkillsBar();
          renderComposeTray();
          return;
        }
        const skillBtn = e.target && e.target.closest ? e.target.closest("[data-pick-skill]") : null;
        if (skillBtn) {
          const tok = skillBtn.dataset.pickSkill;
          haptic("click");
          if (state.selectedSkills.includes(tok)) {
            state.selectedSkills = state.selectedSkills.filter((x) => x !== tok);
          } else {
            state.selectedSkills.push(tok);
          }
          renderSelectedSkillsBar();
          renderComposeTray();
          return;
        }
        const mcpBtn = e.target && e.target.closest ? e.target.closest("[data-pick-mcp]") : null;
        if (mcpBtn) {
          const name = mcpBtn.dataset.pickMcp;
          haptic("click");
          if (state.selectedMcps.includes(name)) {
            state.selectedMcps = state.selectedMcps.filter((x) => x !== name);
          } else {
            state.selectedMcps.push(name);
          }
          renderSelectedSkillsBar();
          renderComposeTray();
        }
      });
    }
    if ($("selectedSkillsBar")) {
      $("selectedSkillsBar").addEventListener("click", (e) => {
        const rmAttFirst = e.target && e.target.closest ? e.target.closest("[data-rm-att]") : null;
        if (rmAttFirst) {
          e.stopPropagation();
          haptic("click");
          const idx = Number(rmAttFirst.dataset.rmAtt);
          if (Number.isInteger(idx) && idx >= 0) {
            state.selectedAttachments.splice(idx, 1);
            renderSelectedSkillsBar();
            saveActiveSessionDraft();
          }
          return;
        }
        const prevAtt = e.target && e.target.closest ? e.target.closest("[data-preview-att]") : null;
        if (prevAtt) {
          const idx = Number(prevAtt.dataset.previewAtt);
          if (Number.isInteger(idx) && idx >= 0) {
            haptic("click");
            previewSelectedAttachment(idx);
          }
          return;
        }
        const rmMode = e.target && e.target.closest ? e.target.closest("[data-rm-mode]") : null;
        if (rmMode) {
          haptic("click");
          const mid = rmMode.dataset.rmMode;
          state.selectedModes = state.selectedModes.filter((x) => x !== mid);
          renderSelectedSkillsBar();
          if (state.composeTrayOpen) renderComposeTray();
          return;
        }
        const rmSkill = e.target && e.target.closest ? e.target.closest("[data-rm-skill]") : null;
        if (rmSkill) {
          haptic("click");
          const tok = rmSkill.dataset.rmSkill;
          state.selectedSkills = state.selectedSkills.filter((x) => x !== tok);
          renderSelectedSkillsBar();
          return;
        }
        const rmMcp = e.target && e.target.closest ? e.target.closest("[data-rm-mcp]") : null;
        if (rmMcp) {
          haptic("click");
          const name = rmMcp.dataset.rmMcp;
          state.selectedMcps = state.selectedMcps.filter((x) => x !== name);
          renderSelectedSkillsBar();
          return;
        }
        const rmAtt = e.target && e.target.closest ? e.target.closest("[data-rm-att]") : null;
        if (rmAtt) {
          haptic("click");
          const idx = Number(rmAtt.dataset.rmAtt);
          if (Number.isFinite(idx) && idx >= 0) {
            state.selectedAttachments.splice(idx, 1);
            renderSelectedSkillsBar();
            if (state.composeTrayOpen) renderComposeTray();
          }
        }
      });
    }
    if ($("ipRefreshBtn")) {
      $("ipRefreshBtn").addEventListener("click", () => { haptic("click"); fetchInteractivePrompt(); });
    }
    if ($("composeModelBtn")) {
      $("composeModelBtn").addEventListener("click", () => { haptic("click"); openModelPicker(false); });
    }
    if ($("closeModelPickerBtn")) {
      $("closeModelPickerBtn").addEventListener("click", () => { haptic("click"); closeModelPicker(); });
    }
    if ($("modelPickerBackdrop")) {
      $("modelPickerBackdrop").addEventListener("click", () => { haptic("click"); closeModelPicker(); });
    }
    if ($("refreshModelsBtn")) {
      $("refreshModelsBtn").addEventListener("click", () => { haptic("click"); openModelPicker(true); });
    }
    if ($("openBattleRecordBtn")) {
      $("openBattleRecordBtn").addEventListener("click", () => { haptic("click"); openBattleRecord(false); });
    }
    if ($("closeBattleRecordBtn")) {
      $("closeBattleRecordBtn").addEventListener("click", () => { haptic("click"); closeBattleRecord(); });
    }
    if ($("battleRecordBackdrop")) {
      $("battleRecordBackdrop").addEventListener("click", () => { haptic("click"); closeBattleRecord(); });
    }
    if ($("refreshBattleRecordBtn")) {
      $("refreshBattleRecordBtn").addEventListener("click", () => { haptic("click"); loadBattleRecord(true); });
    }
    document.querySelectorAll("[data-battle-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        battleState.range = btn.dataset.battleRange === "7d" ? "7d" : "30d";
        document.querySelectorAll("[data-battle-range]").forEach((b) => b.classList.toggle("active", b === btn));
        renderBattleRecord();
      });
    });
    document.querySelectorAll("[data-battle-metric]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        const m = btn.dataset.battleMetric || "value";
        battleState.metric = (m === "tokens" || m === "turns") ? m : "value";
        document.querySelectorAll("[data-battle-metric]").forEach((b) => b.classList.toggle("active", b === btn));
        renderBattleRecord();
      });
    });
    if ($("battleRecordBody")) {
      $("battleRecordBody").addEventListener("click", (e) => {
        const tgt = e.target && e.target.closest ? e.target : null;
        if (!tgt) return;
        const radarEl = tgt.closest("[data-br-radar]");
        if (radarEl) {
          battleState.selectedRadarIdx = Number(radarEl.dataset.brRadar || 0);
          renderBattleRecord();
          return;
        }
        const hmEl = tgt.closest("[data-br-hm]");
        if (hmEl) {
          const ds = hmEl.dataset.brHm || "";
          battleState.selectedHmDate = battleState.selectedHmDate === ds ? "" : ds;
          renderBattleRecord();
          return;
        }
        const barEl = tgt.closest("[data-br-bar]");
        if (barEl) {
          battleState.selectedBarIdx = Number(barEl.dataset.brBar || 0);
          renderBattleRecord();
          return;
        }
        const clearEl = tgt.closest("[data-br-clear]");
        if (clearEl) {
          haptic("click");
          battleState.selectedAccount = "";
          renderBattleRecord();
          return;
        }
        const acctEl = tgt.closest("[data-br-acct]");
        if (acctEl) {
          haptic("click");
          const akey = acctEl.dataset.brAcct || "";
          battleState.selectedAccount = battleState.selectedAccount === akey ? "" : akey;
          renderBattleRecord();
        }
      });
    }
    if ($("modelPickerList")) {
      $("modelPickerList").addEventListener("click", (e) => {
        const btn = e.target && e.target.closest ? e.target.closest("[data-pick-model]") : null;
        if (!btn) return;
        switchComposerModel(btn.dataset.pickModel || "");
      });
    }
    if ($("stopCancelBtn")) {
      $("stopCancelBtn").addEventListener("click", () => { haptic("click"); closeStopConfirmModal(); });
    }
    if ($("stopConfirmBtn")) {
      $("stopConfirmBtn").addEventListener("click", () => {
        const sid = state.pendingStopSessId;
        const stitle = state.pendingStopSessTitle;
        const aid = state.pendingStopAgentId;
        closeStopConfirmModal();
        stopComposerGeneration(sid, aid, stitle);
      });
    }
    if ($("stopConfirmModal")) {
      $("stopConfirmModal").addEventListener("click", (e) => {
        if (e.target === $("stopConfirmModal")) { haptic("click"); closeStopConfirmModal(); }
      });
    }
    // Delegate queue controls on both session-card containers. Activity cards
    // carry the agent id in the dataset so actions target the right app even
    // when the voice tab is currently on a different agent.
    const bindQueueActions = (container) => {
      if (!container) return;
      container.addEventListener("click", (e) => {
        const stopBtn = e.target && e.target.closest ? e.target.closest("[data-stop-sess]") : null;
        if (stopBtn) {
          e.stopPropagation();
          haptic("click");
          openStopConfirmModal(
            stopBtn.dataset.stopSess || "",
            stopBtn.dataset.stopTitle || "",
            stopBtn.dataset.stopAgent || ""
          );
          return;
        }
        const steerBtn = e.target && e.target.closest ? e.target.closest("[data-steer-id]") : null;
        if (steerBtn) {
          e.stopPropagation();
          steerQueuedMessage(
            steerBtn.dataset.steerId || "",
            steerBtn.dataset.steerText || "",
            steerBtn.dataset.steerSess || "",
            steerBtn.dataset.steerTitle || "",
            steerBtn.dataset.steerAgent || ""
          );
          return;
        }
        const delBtn = e.target && e.target.closest ? e.target.closest("[data-dismiss-queue]") : null;
        if (delBtn) {
          e.stopPropagation();
          haptic("click");
          dismissQueuedMessage(
            delBtn.dataset.dismissQueue || "",
            delBtn.dataset.dismissSess || "",
            delBtn.dataset.dismissAgent || ""
          );
        }
      });
    };
    bindQueueActions($("agentSessionList"));
    bindQueueActions($("activitySessionList"));
    if ($("ipOptions")) {
      $("ipOptions").addEventListener("click", (e) => {
        const btn = e.target && e.target.closest ? e.target.closest("[data-ip-opt]") : null;
        if (!btn || !state.activePrompt) return;
        const qi = Number(btn.dataset.ipQ || 0);
        const idx = Number(btn.dataset.ipOpt);
        if (!Number.isFinite(idx)) return;
        const label = btn.dataset.ipLabel || "";
        const questions = getPromptQuestions(state.activePrompt);
        if (questions.length > 1) {
          haptic("click");
          const qObj = questions[qi] || {};
          if (!state.promptAnswers[qi]) state.promptAnswers[qi] = new Set();
          if (qObj.is_multi_select) {
            if (state.promptAnswers[qi].has(idx)) state.promptAnswers[qi].delete(idx);
            else state.promptAnswers[qi].add(idx);
          } else {
            state.promptAnswers[qi] = new Set([idx]);
          }
          renderInteractivePromptCard();
        } else if (state.activePrompt.is_multi_select) {
          haptic("click");
          if (state.promptSelectedIndices.has(idx)) state.promptSelectedIndices.delete(idx);
          else state.promptSelectedIndices.add(idx);
          renderInteractivePromptCard();
        } else {
          respondInteractivePrompt("select", [idx], label, [{ option_indices: [idx], option_labels: [label] }]);
        }
      });
    }
    if ($("ipFooter")) {
      $("ipFooter").addEventListener("click", (e) => {
        const btn = e.target && e.target.closest ? e.target.closest("[data-ip-act]") : null;
        if (!btn) return;
        const act = btn.dataset.ipAct;
        if (act === "approve" || act === "deny" || act === "once" || act === "always" || act === "reject") {
          respondInteractivePrompt(act, [], "");
        } else if (act === "submit_all") {
          const questions = getPromptQuestions(state.activePrompt);
          const answersPayload = [];
          let totalPicked = 0;
          questions.forEach((q, qi) => {
            const set = state.promptAnswers[qi];
            const idxs = set ? Array.from(set).filter((n) => Number.isFinite(n)).sort((a, b) => a - b) : [];
            const lbls = (q.options || [])
              .filter((o, oi) => {
                const oiVal = (o && o.index !== undefined && o.index !== null && Number.isFinite(Number(o.index))) ? Number(o.index) : oi;
                return idxs.includes(oiVal);
              })
              .map((o) => o.label);
            if (idxs.length) totalPicked += 1;
            answersPayload.push({
              question_index: qi,
              option_indices: idxs,
              option_labels: lbls,
            });
          });
          if (!totalPicked) { showSnack(t("ip.pick_one_first")); return; }
          respondInteractivePrompt("select", [], "", answersPayload);
        } else if (act === "submit_multi") {
          const picked = Array.from(state.promptSelectedIndices).filter((n) => Number.isFinite(n));
          if (!picked.length) { showSnack(t("ip.check_one_first")); return; }
          const optsList = (state.activePrompt && state.activePrompt.options) || [];
          const pickedLabels = optsList
            .filter((o, oi) => {
              const oiVal = (o && o.index !== undefined && o.index !== null && Number.isFinite(Number(o.index))) ? Number(o.index) : oi;
              return picked.includes(oiVal);
            })
            .map((o) => o.label);
          respondInteractivePrompt("select", picked, pickedLabels.join("、"), [{ option_indices: picked, option_labels: pickedLabels }]);
        } else if (act === "custom_focus") {
          haptic("click");
          const ta = (state.readerImmersive && $("replyReaderDrawer") && !$("replyReaderDrawer").hidden && $("immersiveDraftInput"))
            ? $("immersiveDraftInput")
            : $("manualText");
          if (ta) { ta.focus(); scrollFocusedInputIntoView(); }
        }
      });
    }
    if ($("deskSoundBtn")) {
      $("deskSoundBtn").addEventListener("click", (e) => { e.stopPropagation(); haptic("click"); toggleSoundMute(); wakeDeskHud(); });
    }
    if ($("activitySoundBtn")) {
      $("activitySoundBtn").addEventListener("click", () => { haptic("click"); toggleSoundMute(); });
    }
    if ($("soundEnabledToggle")) {
      $("soundEnabledToggle").addEventListener("click", () => { preserveMainScroll(() => { haptic("click"); toggleSoundMute(); }); });
    }
    document.querySelectorAll("[data-sound-pack]").forEach((btn) => {
      btn.addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          state.soundPack = btn.dataset.soundPack;
          prefSet("sound_pack", state.soundPack);
          updateSoundUi();
          playSoundCue("task_complete", state.soundPack);
          const names = { arcade: "AgentPager 原版 8-Bit", zen: "Zen Glass 禅意玻璃铃", cockpit: "Synth Cockpit 驾驶舱脉冲" };
          showSnack(`提示音已切至：${names[state.soundPack] || state.soundPack}`);
        });
      });
    });
    document.querySelectorAll("[data-preview-cue]").forEach((btn) => {
      btn.addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          playSoundCue(btn.dataset.previewCue, state.soundPack);
        });
      });
    });
    if ($("enterDeskBtn")) {
      $("enterDeskBtn").addEventListener("click", () => { haptic("click"); enterDeskMode(); });
    }
    if ($("deskExitBtn")) {
      $("deskExitBtn").addEventListener("click", (e) => { e.stopPropagation(); haptic("click"); exitDeskMode(); });
    }
    if ($("deskViewToggleBtn")) {
      $("deskViewToggleBtn").addEventListener("click", (e) => {
        e.stopPropagation();
        haptic("click");
        state.deskView = state.deskView === "tasks" ? "dashboard" : "tasks";
        renderDeskMode();
        wakeDeskHud();
      });
    }
    if ($("deskRotateBtn")) {
      $("deskRotateBtn").addEventListener("click", (e) => { e.stopPropagation(); haptic("click"); toggleDeskOrientation(); });
    }
    if ($("deskOverlay")) {
      $("deskOverlay").addEventListener("click", () => { if (state.deskMode) wakeDeskHud(); });
    }
    document.querySelectorAll("[data-act-status]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        const target = btn.dataset.actStatus || "all";
        state.activityStatusFilter = (state.activityStatusFilter === target) ? "all" : target;
        renderActivityView();
      });
    });
    if ($("activityDevFilterBtn")) {
      $("activityDevFilterBtn").addEventListener("click", () => {
        haptic("click");
        openActivityDevSheet();
      });
    }
    if ($("activityDevSheetClose")) {
      $("activityDevSheetClose").addEventListener("click", () => {
        if ($("activityDevSheet")) $("activityDevSheet").hidden = true;
      });
    }
    if ($("activityDevSheet")) {
      $("activityDevSheet").addEventListener("click", (e) => {
        if (e.target === $("activityDevSheet")) $("activityDevSheet").hidden = true;
      });
    }
    document.querySelectorAll("[data-act-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        state.activityFilter = btn.dataset.actFilter;
        renderActivityView();
      });
    });
    $("bannerRetry").addEventListener("click", () => { haptic("click"); connectAndSync(true); });

    document.querySelectorAll(".bottom-nav [data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => { haptic("click"); closeHostDropdown(); switchTab(btn.dataset.tab); });
    });

    if ($("recCancelBtn")) {
      $("recCancelBtn").addEventListener("click", () => { cancelRecording(); });
    }
    if ($("recFinishBtn")) {
      $("recFinishBtn").addEventListener("click", () => { stopRecordingAndUpload(); });
    }
    $("autoSendToggle").addEventListener("click", () => { haptic("click"); state.autoSend = !state.autoSend; prefSet("auto_send", state.autoSend ? "1" : "0"); updateMicUi(); });

    // QR scan pairing button
    if ($("scanQrBtn")) {
      $("scanQrBtn").addEventListener("click", () => {
        haptic("click");
        launchQrScanner();
      });
    }
    if ($("rescanAgentsBtn")) {
      $("rescanAgentsBtn").addEventListener("click", async () => {
        haptic("click");
        const btn = $("rescanAgentsBtn");
        if (!state.activeBaseUrl) {
          showSnack(t("set.rescan_agents_fail"), 2600);
          return;
        }
        if (btn) {
          btn.disabled = true;
          btn.textContent = t("set.rescanning_agents");
        }
        try {
          const res = await apiJson("/api/agents/rescan", { method: "POST", body: {} });
          if (res && res.ok && Array.isArray(res.agents)) {
            if (state.health) state.health.agents = res.agents;
            applyDeviceAgentRoster(state.activeDeviceId || "_default", res.agents);
            renderAgentToggleList();
            renderAgentSwitcher();
            showSnack(t("set.rescan_agents_ok", { n: res.installed_count ?? res.agents.filter((a) => a.installed).length }), 2800);
          } else {
            showSnack(t("set.rescan_agents_fail"), 2600);
          }
        } catch (_) {
          showSnack(t("set.rescan_agents_fail"), 2600);
        } finally {
          if (btn) {
            btn.disabled = false;
            btn.textContent = t("set.rescan_agents");
          }
        }
      });
    }

    $("cancelAddDeviceBtn").addEventListener("click", () => { $("addDeviceForm").hidden = true; });
    if ($("webQrFileInput")) {
      $("webQrFileInput").addEventListener("change", (e) => {
        const f = e.target && e.target.files && e.target.files[0];
        if (f) decodeQrFromImageFile(f);
      });
    }
    if ($("devHostInput")) {
      $("devHostInput").addEventListener("input", () => {
        tryFillAddDeviceFromPairingLink($("devHostInput").value);
      });
    }
    if ($("pastePairLinkBtn")) {
      $("pastePairLinkBtn").addEventListener("click", async () => {
        haptic("click");
        const form = $("addDeviceForm");
        if (form && !form.hidden) {
          form.hidden = true;
          return;
        }
        try {
          if (navigator.clipboard && typeof navigator.clipboard.readText === "function") {
            const clip = String(await navigator.clipboard.readText() || "").trim();
            if (clip && (/^(voport|aipassport):\/\//i.test(clip) || /^https?:\/\/.*(?:#|\/m\b|token=)/i.test(clip))) {
              await handleQrPairing(clip);
              return;
            }
          }
        } catch (_) {}
        if (form) {
          form.hidden = false;
          $("devNameInput").value = "";
          $("devHostInput").value = "";
          $("devTokenInput").value = "";
        }
        if ($("devHostInput")) $("devHostInput").focus();
      });
    }
    document.querySelectorAll("[data-dev-os]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.newDeviceOs = btn.dataset.devOs;
        document.querySelectorAll("[data-dev-os]").forEach((b) => b.classList.toggle("active", b === btn));
      });
    });
    $("addDeviceForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const rawHostsInput = $("devHostInput").value.trim();
      if (/^(voport|aipassport):\/\//i.test(rawHostsInput) || /^https?:\/\/.*(?:#|\/m\b|token=)/i.test(rawHostsInput)) {
        await handleQrPairing(rawHostsInput);
        return;
      }
      const hosts = sortHostsByPreference(dedupeHosts(rawHostsInput.split(/[\s,，]+/).filter(Boolean), 8768));
      if (!hosts.length) { showSnack("请填写主机 IP 与端口"); return; }
      const host = hosts[0];
      const typedName = $("devNameInput").value.trim();
      const token = $("devTokenInput").value.trim();
      if (!token) { showSnack(t("settings.token_required_toast"), 3600); if ($("devTokenInput")) $("devTokenInput").focus(); return; }
      const dev = normalizeDevice({
        id: "dev_" + Date.now(),
        name: typedName || extractHostname(host),
        defaultName: "",
        customName: typedName,
        host,
        hosts,
        os: state.newDeviceOs,
        token,
      });
      state.devices.push(dev);
      state.activeDeviceId = dev.id;
      saveDevices();
      $("addDeviceForm").hidden = true;
      renderDeviceList();
      renderHostDropdown();
      haptic("click");
      showSnack(`已添加 ${getDeviceDisplayName(dev)}，正在连接…`);
      const ok = await connectToDevice(dev, true, false);
      showPairResultModal(dev, ok);
    });

    // Discord-style push-to-talk: slide-left to trash (cancel), slide-up to lock hands-free
    const micBtn = $("micBtn");
    micBtn.addEventListener("touchstart", (e) => {
      e.preventDefault();
      if (state.recording && state.recLocked) {
        stopRecordingAndUpload();
        return;
      }
      if (state.recording || state.busy) return;
      if (!e.changedTouches || !e.changedTouches.length) return;
      const t = e.changedTouches[0];
      state.recTouchId = t.identifier;
      state.recStartX = t.clientX;
      state.recStartY = t.clientY;
      startRecording();
    }, { passive: false });

    window.addEventListener("touchmove", (e) => {
      if (!state.recording || state.recLocked || state.recTouchId === null) return;
      e.preventDefault();
      const t = Array.from(e.touches || []).find((item) => item.identifier === state.recTouchId);
      if (!t) return;
      const dx = t.clientX - state.recStartX;
      const dy = t.clientY - state.recStartY;
      // Slide UP to lock hands-free
      if (dy < -SLIDE_LOCK_THRESHOLD_PX && Math.abs(dy) > Math.abs(dx) * 1.15) {
        state.recLocked = true;
        state.recCancelling = false;
        state.recLockPreview = false;
        state.recTouchId = null;
        haptic("heavy");
        updateMicUi();
        showSnack("已锁定免提录音，松手可继续说话", 1800);
        return;
      }
      const lockPreview = dy < -24 && Math.abs(dy) > Math.abs(dx) * 1.15;
      const shouldCancel = dx < -SLIDE_CANCEL_THRESHOLD_PX && Math.abs(dx) > Math.abs(dy) * 1.1;
      if (shouldCancel !== state.recCancelling || lockPreview !== state.recLockPreview) {
        if (shouldCancel !== state.recCancelling) haptic("click");
        state.recCancelling = shouldCancel;
        state.recLockPreview = shouldCancel ? false : lockPreview;
        updateMicUi();
      }
    }, { passive: false });

    window.addEventListener("touchend", (e) => {
      if (!state.recording || state.recLocked || state.recTouchId === null) return;
      if (!Array.from(e.changedTouches || []).some((item) => item.identifier === state.recTouchId)) return;
      e.preventDefault();
      stopRecordingAndUpload();
    }, { passive: false });

    window.addEventListener("touchcancel", () => {
      if (state.recording && !state.recLocked) stopRecordingAndUpload();
    });

    micBtn.addEventListener("click", () => {
      if (state.recording && state.recLocked) {
        stopRecordingAndUpload();
      }
    });

    $("submitBtn").addEventListener("click", () => submitChat(false));
    $("clearInputBtn").addEventListener("click", () => {
      const btn = $("clearInputBtn");
      if (btn && btn.dataset.mode === "ghost" && state.currentGhostPrompt) {
        acceptGhostPrompt();
        return;
      }
      haptic("click");
      $("manualText").value = "";
      resizeComposeTextarea();
      $("manualText").focus();
    });
    // Swipe-right on empty textarea accepts ghost prompt smoothly
    (() => {
      const ta = $("manualText");
      if (!ta) return;
      let startX = 0;
      let startY = 0;
      let tracking = false;
      ta.addEventListener("touchstart", (e) => {
        if (!e.touches || e.touches.length !== 1 || ta.value !== "" || !state.currentGhostPrompt) {
          tracking = false;
          return;
        }
        startX = e.touches[0].clientX;
        startY = e.touches[0].clientY;
        tracking = true;
      }, { passive: true });
      ta.addEventListener("touchend", (e) => {
        if (!tracking || !e.changedTouches || !e.changedTouches.length) return;
        tracking = false;
        const dx = e.changedTouches[0].clientX - startX;
        const dy = Math.abs(e.changedTouches[0].clientY - startY);
        if (dx > 52 && dy < 36 && ta.value === "" && state.currentGhostPrompt) {
          acceptGhostPrompt();
        }
      }, { passive: true });
    })();
    $("manualText").addEventListener("input", () => { resizeComposeTextarea(); scrollFocusedInputIntoView(); });
    $("manualText").addEventListener("keydown", (e) => {
      const ta = $("manualText");
      if (
        (e.key === "Tab" || e.key === "ArrowRight")
        && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey
        && ta && ta.value === "" && state.currentGhostPrompt
      ) {
        e.preventDefault();
        acceptGhostPrompt();
      }
    });
    $("manualText").addEventListener("focus", () => {
      if (state.composeTrayOpen) closeSkillPicker();
      scrollFocusedInputIntoView();
    });
    ["devNameInput", "devHostInput", "devTokenInput"].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener("focus", scrollFocusedInputIntoView);
    });
    $("clearDraftBtn").addEventListener("click", clearDrafts);

    document.querySelectorAll("[data-skin-choice]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        const choice = btn.dataset.skinChoice;
        const activeDev = getActiveDevice();
        if (activeDev && !activeDev.builtin) {
          activeDev.skin = choice;
          saveDevices();
          renderDeviceList();
          renderHostDropdown();
        } else {
          state.globalSkinChoice = choice;
          prefSet("skin", choice);
        }
        state.skinChoice = choice;
        applyTheme();
    try {
      const bg = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim();
      const tc = document.querySelector('meta[name="theme-color"]');
      if (bg && tc) tc.setAttribute("content", bg);
    } catch (_) {}
        const names = {
          agentpager: "AgentPager · 像素终端矩阵",
          impeccable: "Impeccable · 极简瑞士清单",
          taste: "Taste · 环形仪表胶囊",
          classic: "Apex · 竞速遥测",
        };
        const prefix = activeDev && !activeDev.builtin ? `已为「${getDeviceDisplayName(activeDev)}」绑定：` : "已切换方案：";
        showSnack(prefix + (names[choice] || choice));
      });
    });

    document.querySelectorAll("[data-app-icon]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        const choice = btn.dataset.appIcon;
        if (choice === state.appIcon) {
          showSnack("当前已是该桌面图标");
          return;
        }
        let ok = true;
        if (native && typeof native.setAppIconChoice === "function") {
          try {
            ok = !!native.setAppIconChoice(choice);
          } catch (_) {
            ok = false;
          }
        }
        if (!ok) {
          showSnack("桌面图标切换失败，请重试");
          return;
        }
        state.appIcon = choice;
        prefSet("app_icon", choice);
        updateAppIconUi();
        const iconNames = { cerulean: "晴空蔚蓝", blackgold: "黑金典藏", pixel: "像素矩阵" };
        showSnack(`桌面图标已切换为「${iconNames[choice] || choice}」，返回桌面约 1~2 秒生效`);
      });
    });

    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        const choice = btn.dataset.themeChoice;
        const activeDev = getActiveDevice();
        if (activeDev && !activeDev.builtin) {
          activeDev.theme = choice;
          saveDevices();
        } else {
          state.globalThemeChoice = choice;
          prefSet("theme", choice);
        }
        state.themeChoice = choice;
        applyTheme();
    try {
      const bg = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim();
      const tc = document.querySelector('meta[name="theme-color"]');
      if (bg && tc) tc.setAttribute("content", bg);
    } catch (_) {}
        const tNames = { system: "跟随系统", light: "浅色", dark: "深色" };
        if (activeDev && !activeDev.builtin) {
          showSnack(`已为「${getDeviceDisplayName(activeDev)}」设为${tNames[choice] || choice}模式`);
        }
      });
    });

    document.querySelectorAll("[data-read-scale]").forEach((btn) => {
      btn.addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          applyReadScale(Number(btn.dataset.readScale) || 1, true);
          showSnack(`${t("set.read_scale_label")}：${btn.textContent.trim()}`);
        });
      });
    });

    document.querySelectorAll("[data-reply-turns]").forEach((btn) => {
      btn.addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          state.replyDefaultTurns = Math.max(1, Number(btn.dataset.replyTurns) || 3);
          prefSet("reply_default_turns", String(state.replyDefaultTurns));
          updateInteractionPrefsUi();
          showSnack(`完整回复默认加载：最近 ${state.replyDefaultTurns} 轮`);
        });
      });
    });

    document.querySelectorAll("[data-desk-limit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        preserveMainScroll(() => {
          haptic("click");
          state.deskMaxItems = btn.dataset.deskLimit || "auto";
          prefSet("desk_max_items", state.deskMaxItems);
          updateInteractionPrefsUi();
          if (state.deskMode) renderDeskMode();
          const labelMap = { auto: t("set.desk_limit_auto"), all: t("set.desk_limit_all") };
          showSnack(t("set.desk_limit_toast", { val: labelMap[state.deskMaxItems] || String(state.deskMaxItems) }));
        });
      });
    });

    document.querySelectorAll("[data-refresh-choice]").forEach((btn) => {
      btn.addEventListener("click", () => {
        haptic("click");
        state.refreshSec = Number(btn.dataset.refreshChoice);
        prefSet("refresh_sec", String(state.refreshSec));
        scheduleAutoRefresh();
        showSnack(
          state.refreshSec
            ? t("set.refresh_set_min", { m: Math.max(1, Math.round(state.refreshSec / 60)) })
            : t("set.refresh_set_manual")
        );
      });
    });

    bindAppUpdateUi();
    bindWebViewportKeyboard();
  }

  function bindWebViewportKeyboard() {
    if (native) return;
    const shell = document.querySelector(".app-shell");
    const syncViewport = () => {
      const vv = window.visualViewport;
      const focusedEl = document.activeElement;
      const isInputFocused = !!(
        focusedEl &&
        (focusedEl.tagName === "TEXTAREA" ||
          (focusedEl.tagName === "INPUT" && !["checkbox", "radio", "file", "button", "submit"].includes((focusedEl.type || "").toLowerCase())))
      );
      const layoutH = window.innerHeight || document.documentElement.clientHeight || 0;
      const vvH = vv ? Math.round(vv.height) : layoutH;
      const vvTop = vv ? Math.max(0, Math.round(vv.offsetTop)) : 0;
      const kbHeight = Math.max(0, layoutH - vvH - vvTop);
      const imeOpen = kbHeight > 90 || (isInputFocused && vvH < layoutH - 40) || isInputFocused;

      if (imeOpen) {
        document.documentElement.dataset.ime = "open";
        document.documentElement.style.setProperty("--ime-bottom", kbHeight + "px");
        if (shell && vv && vvH > 180) {
          shell.style.top = vvTop + "px";
          shell.style.height = vvH + "px";
          shell.style.bottom = "auto";
        }
        if (window.scrollY !== 0) {
          try { window.scrollTo(0, 0); } catch (_) {}
        }
      } else {
        delete document.documentElement.dataset.ime;
        document.documentElement.style.setProperty("--ime-bottom", "0px");
        if (shell) {
          shell.style.top = "";
          shell.style.height = "";
          shell.style.bottom = "";
        }
      }
    };
    if (window.visualViewport) {
      window.visualViewport.addEventListener("resize", syncViewport);
      window.visualViewport.addEventListener("scroll", syncViewport);
    }
    document.addEventListener("focusin", () => setTimeout(syncViewport, 60));
    document.addEventListener("focusout", () => setTimeout(syncViewport, 120));
  }

  function bindHomePullToRefresh() {
    const scroller = $("mainScroll");
    const ptr = $("homePtrIndicator");
    const ptrText = $("homePtrText");
    if (!scroller || !ptr || !ptrText) return;
    let startY = 0;
    let pulling = false;
    let pullDist = 0;
    let busy = false;

    const resetPtr = () => {
      ptr.style.transition = "";
      ptr.style.height = "0px";
      ptr.classList.remove("is-visible", "is-refreshing");
    };

    const runRefresh = async () => {
      if (busy) return;
      busy = true;
      ptr.style.transition = "";
      ptr.style.height = "40px";
      ptr.classList.add("is-visible", "is-refreshing");
      ptrText.textContent = t("home.ptr_syncing");
      haptic("click");
      try {
        if (!state.activeBaseUrl) {
          await connectAndSync(true);
        } else if (isHomeAllDevicesMode()) {
          await refreshAllDevicesQuotas(true);
          fetchSessions(true);
        } else {
          await fetchQuotas(true);
          fetchSessions(true);
        }
        ptr.classList.remove("is-refreshing");
        ptrText.textContent = t("home.ptr_done");
      } catch (_) {
        ptr.classList.remove("is-refreshing");
      } finally {
        setTimeout(() => {
          resetPtr();
          busy = false;
        }, 420);
      }
    };

    const onStart = (y) => {
      if (busy || state.tab !== "quotas" || scroller.scrollTop > 1) return;
      startY = y;
      pulling = true;
      pullDist = 0;
    };
    const onMove = (y) => {
      if (!pulling || busy) return;
      if (state.tab !== "quotas" || scroller.scrollTop > 1) {
        pulling = false;
        resetPtr();
        return;
      }
      const dy = y - startY;
      if (dy > 8) {
        pullDist = Math.min(64, dy * 0.5);
        ptr.style.transition = "none";
        ptr.style.height = `${Math.round(pullDist)}px`;
        ptr.classList.add("is-visible");
        ptrText.textContent = pullDist >= 42 ? t("home.ptr_release") : t("home.ptr_pull");
      }
    };
    const onEnd = () => {
      if (!pulling) return;
      pulling = false;
      if (pullDist >= 42) {
        runRefresh();
      } else {
        resetPtr();
      }
      pullDist = 0;
    };

    scroller.addEventListener("touchstart", (e) => {
      if (e.touches && e.touches.length === 1) onStart(e.touches[0].clientY);
    }, { passive: true });
    scroller.addEventListener("touchmove", (e) => {
      if (e.touches && e.touches.length === 1) onMove(e.touches[0].clientY);
    }, { passive: true });
    scroller.addEventListener("touchend", onEnd);
    scroller.addEventListener("touchcancel", onEnd);
  }

  /* ==================== GITHUB RELEASE UPDATE CHECK & ONE-CLICK UPGRADE ==================== */
  const APP_CURRENT_VERSION = (() => {
    try {
      if (native && typeof native.getAppVersion === "function") {
        const info = JSON.parse(native.getAppVersion() || "{}");
        if (info.versionName) return String(info.versionName).replace(/^v/i, "");
      }
    } catch (_) {}
    try {
      const foot = document.querySelector(".app-version-foot");
      const m = foot && foot.textContent ? foot.textContent.match(/v(\d+\.\d+\.\d+)/i) : null;
      if (m) return m[1];
    } catch (_) {}
    return "1.4.5";
  })();

  let latestUpdateInfo = null;

  function parseSemverTuple(v) {
    const m = String(v || "").match(/(\d+)\.(\d+)(?:\.(\d+))?/);
    return m ? [Number(m[1]), Number(m[2]), Number(m[3] || 0)] : [0, 0, 0];
  }

  function isSemverNewer(latest, current) {
    const a = parseSemverTuple(latest);
    const b = parseSemverTuple(current);
    for (let i = 0; i < 3; i++) {
      if (a[i] !== b[i]) return a[i] > b[i];
    }
    return false;
  }

  window.onAppUpdateProgress = function (status, pct, detail) {
    const subEl = $("appUpdateSub");
    const wrapEl = $("appUpdateProgressWrap");
    const barEl = $("appUpdateProgressBar");
    const applyBtn = $("btnApplyUpdate");
    const checkBtn = $("btnCheckUpdate");
    const safePct = Math.max(0, Math.min(100, Number(pct || 0)));
    if (status === "downloading") {
      if (wrapEl) wrapEl.hidden = false;
      if (barEl) barEl.style.width = `${safePct}%`;
      if (subEl) subEl.textContent = t("update.downloading", { pct: safePct });
      if (applyBtn) applyBtn.disabled = true;
      if (checkBtn) checkBtn.disabled = true;
    } else if (status === "verifying") {
      if (wrapEl) wrapEl.hidden = false;
      if (barEl) barEl.style.width = "100%";
      if (subEl) subEl.textContent = t("update.verifying");
    } else if (status === "installing") {
      if (wrapEl) wrapEl.hidden = true;
      if (subEl) subEl.textContent = t("update.installing");
      if (applyBtn) applyBtn.disabled = false;
      if (checkBtn) checkBtn.disabled = false;
    } else if (status === "error") {
      if (detail) console.warn("[update] download/install error:", detail);
      if (wrapEl) wrapEl.hidden = true;
      const friendly = t("update.check_failed_plain");
      if (subEl) subEl.textContent = friendly;
      if (applyBtn) applyBtn.disabled = false;
      if (checkBtn) checkBtn.disabled = false;
      showSnack(friendly, 3200);
    }
  };

  function setAppUpdateBadge(hasNewer, latestTag) {
    const dot = $("settingsUpdateDot");
    const sum = $("sumSetAbout");
    if (dot) dot.hidden = !hasNewer;
    if (sum) {
      sum.classList.toggle("has-update", !!hasNewer);
      if (hasNewer && latestTag) {
        sum.textContent = `新版本 ${latestTag}`;
      } else {
        sum.textContent = `v${APP_CURRENT_VERSION} · 最新`;
      }
    }
  }

  async function checkForAppUpdate(force, opts) {
    const silent = !!(opts && opts.silent);
    const subEl = $("appUpdateSub");
    const applyBtn = $("btnApplyUpdate");
    const checkBtn = $("btnCheckUpdate");
    if (!silent && checkBtn) checkBtn.disabled = true;
    if (!silent && subEl) subEl.textContent = t("update.checking");
    try {
      let info = null;
      const dev = getActiveDevice();
      const baseUrl = String(state.activeBaseUrl || "").replace(/\/+$/, "");
      if (baseUrl) {
        try {
          const res = await nativeRequest(
            "GET",
            `${baseUrl}/api/update/check${force ? "?force=1" : ""}`,
            "",
            12000,
            (dev && dev.token) || "",
          );
          if (res.ok && res.body) {
            const parsed = JSON.parse(res.body);
            if (parsed && parsed.ok && parsed.latest_tag) {
              info = parsed;
              info._proxyBase = baseUrl;
              info._proxyToken = (dev && dev.token) || "";
            }
          }
        } catch (_) {}
      }
      if (!info) {
        let gh = null;
        if (native && typeof native.httpRequest === "function") {
          const ghRes = await nativeRequest(
            "GET",
            "https://api.github.com/repos/Voport/voport-ai/releases/latest",
            "",
            12000,
            "",
          );
          if (!ghRes.ok || !ghRes.body) {
            throw new Error(`GitHub HTTP ${ghRes.status || 0}`);
          }
          gh = JSON.parse(ghRes.body);
        } else {
          const resp = await fetch("https://api.github.com/repos/Voport/voport-ai/releases/latest", {
            headers: { Accept: "application/vnd.github+json" },
          });
          if (!resp.ok) throw new Error(`GitHub HTTP ${resp.status}`);
          gh = await resp.json();
        }
        const tag = String((gh && gh.tag_name) || "").trim();
        if (!tag) throw new Error("Empty release tag");
        const ver = tag.replace(/^v/i, "");
        const apkAsset = (gh.assets || []).find((a) => a && a.name === "VoPort-Android.apk");
        info = {
          ok: true,
          latest_tag: tag,
          latest_version: ver,
          release_url: gh.html_url || `https://github.com/Voport/voport-ai/releases/tag/${tag}`,
          assets: {
            "VoPort-Android.apk": {
              name: "VoPort-Android.apk",
              url: (apkAsset && apkAsset.browser_download_url) || `https://github.com/Voport/voport-ai/releases/download/${tag}/VoPort-Android.apk`,
              sha256: "",
            },
          },
        };
      }
      latestUpdateInfo = info;
      prefSet("last_update_check_ts", String(Date.now()));
      const hasNewer = isSemverNewer(info.latest_version || info.latest_tag, APP_CURRENT_VERSION);
      setAppUpdateBadge(hasNewer, info.latest_tag);
      if (hasNewer) {
        if (subEl) subEl.textContent = t("update.available", { tag: info.latest_tag, ver: APP_CURRENT_VERSION });
        if (applyBtn) {
          applyBtn.hidden = false;
          applyBtn.textContent = t("update.install_btn", { tag: info.latest_tag });
        }
      } else {
        if (subEl) subEl.textContent = t("update.up_to_date", { ver: APP_CURRENT_VERSION });
        if (applyBtn) applyBtn.hidden = true;
      }
    } catch (err) {
      console.warn("[update] check failed:", err);
      if (!silent) {
        if (subEl) subEl.textContent = t("update.check_failed_plain");
      }
    } finally {
      if (!silent && checkBtn) checkBtn.disabled = false;
    }
  }

  function bindAppUpdateUi() {
    if ($("appUpdateVerPill")) $("appUpdateVerPill").textContent = `v${APP_CURRENT_VERSION}`;
    const checkBtn = $("btnCheckUpdate");
    const applyBtn = $("btnApplyUpdate");
    const openBtn = $("btnOpenRelease");
    const starBtn = $("btnStarGithub");
    if (checkBtn) {
      checkBtn.addEventListener("click", () => {
        haptic("click");
        checkForAppUpdate(true);
      });
    }
    if (starBtn) {
      starBtn.addEventListener("click", () => {
        haptic("click");
        const repoUrl = "https://github.com/Voport/voport-ai";
        if (native && typeof native.openExternalUrl === "function") {
          native.openExternalUrl(repoUrl);
        } else {
          window.open(repoUrl, "_blank", "noopener");
        }
      });
    }
    setTimeout(() => {
      const lastTs = Number(prefGet("last_update_check_ts", "0") || 0);
      if (Date.now() - lastTs > 3 * 3600 * 1000) {
        checkForAppUpdate(false, { silent: true });
      }
    }, 3500);
    if (applyBtn) {
      applyBtn.addEventListener("click", () => {
        haptic("click");
        if (!latestUpdateInfo) return;
        const tag = String(latestUpdateInfo.latest_tag || "");
        const apk = (latestUpdateInfo.assets || {})["VoPort-Android.apk"] || {};
        const primaryUrl = apk.url || `https://github.com/Voport/voport-ai/releases/download/${tag}/VoPort-Android.apk`;
        const sha = String(apk.sha256 || "");
        const proxyUrl = latestUpdateInfo._proxyBase
          ? `${latestUpdateInfo._proxyBase}/api/update/download?asset=VoPort-Android.apk&tag=${encodeURIComponent(tag)}${sha ? `&sha256=${encodeURIComponent(sha)}` : ""}`
          : "";
        if (native && typeof native.downloadAndInstallApk === "function") {
          native.downloadAndInstallApk(primaryUrl, proxyUrl, latestUpdateInfo._proxyToken || "", sha, tag);
        } else if (native && typeof native.openExternalUrl === "function") {
          native.openExternalUrl(latestUpdateInfo.release_url || primaryUrl);
        } else {
          window.open(latestUpdateInfo.release_url || primaryUrl, "_blank", "noopener");
        }
      });
    }
    if (openBtn) {
      openBtn.addEventListener("click", () => {
        haptic("click");
        const url = (latestUpdateInfo && latestUpdateInfo.release_url) || "https://github.com/Voport/voport-ai/releases/latest";
        if (native && typeof native.openExternalUrl === "function") {
          native.openExternalUrl(url);
        } else {
          window.open(url, "_blank", "noopener");
        }
      });
    }
  }

  function boot() {
    loadDevices();
    const webBootstrapPromise = bootstrapWebModeDevice();
    loadEnabledAgents();
    state.globalSkinChoice = prefGet("skin", "taste");
    state.globalThemeChoice = prefGet("theme", "system");
    const rawRefSec = Number(prefGet("refresh_sec", "300"));
    state.refreshSec = [0, 300, 900].includes(rawRefSec) ? rawRefSec : 300;
    state.autoSend = prefGet("auto_send", "0") === "1";
    state.soundEnabled = prefGet("sound_enabled", "1") !== "0";
    state.soundPack = prefGet("sound_pack", "arcade");
    const savedNotifyMode = prefGet("notify_mode", "finish");
    state.notifyMode = ["all", "start", "finish", "off"].includes(savedNotifyMode) ? savedNotifyMode : "finish";
    state.hapticEnabled = prefGet("haptic_enabled", "1") !== "0";
    state.ghostPromptEnabled = prefGet("ghost_prompt_enabled", "1") !== "0";
    state.deskMaxItems = prefGet("desk_max_items", "auto");
    state.replyDefaultTurns = Math.max(1, Number(prefGet("reply_default_turns", "3")) || 3);
    state.sessionAliases = loadSessionAliases();
    try {
      const savedUnread = JSON.parse(prefGet("unread_session_ids", "[]") || "[]");
      if (Array.isArray(savedUnread) && savedUnread.length) {
        savedUnread.forEach((id) => { if (id) state.unreadSessionIds.add(String(id)); });
      }
    } catch (_) {}
    applyReadScale(Number(prefGet("read_scale", "1")) || 1, false);
    state.screenTimeoutMode = prefGet("screen_timeout_mode", "system");
    state.screenTimeoutMinutes = Math.max(1, Number(prefGet("screen_timeout_min", "5")) || 5);
    state.settingsCat = prefGet("settings_cat", "devices");
    state.desktopSessionsOnly = prefGet("desktop_sessions_only", "1") !== "0";
    state.groupSessionsByProject = prefGet("group_sessions_by_project", "1") !== "0";
    state.appIcon = resolveAppIconChoice();
    const savedAgent = prefGet("selected_agent", "codex");
    state.agent = state.enabledAgents.includes(savedAgent) ? savedAgent : state.enabledAgents[0];

    applyDeviceAppearance(getActiveDevice());
    document.documentElement.dataset.tab = state.tab;
    bindEvents();
    switchSettingsCat(state.settingsCat, false);
    updateInteractionPrefsUi();
    syncNativeScreenTimeoutPolicy();
    updateSoundUi();
    updateNotifyUi();
    updateAppIconUi();
    renderDeviceList();
    renderAgentToggleList();
    renderAgentSwitcher();
    resizeComposeTextarea();
    updateMicUi();
    scheduleAutoRefresh();
    scheduleSessionsPolling();
    scheduleHostPoolKeepAlive();
    const bootOv = $("vpBootOverlay");
    if (bootOv) {
      setTimeout(() => bootOv.classList.add("phase-ready"), 25);
      setTimeout(() => bootOv.classList.add("phase-brand"), 780);
    }
    setTimeout(() => dismissBootOverlay(true), BOOT_MAX_WAIT_MS);
    if (!webBootstrapPromise) {
      connectAndSync(false);
    }
  }

  window.addEventListener("hashchange", () => {
    if (!native && window.location && /pair_code=|token=/.test(String(window.location.hash || ""))) {
      bootstrapWebModeDevice();
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && state.deskMode) {
      requestWebWakeLock();
    }
  });
  document.addEventListener("DOMContentLoaded", boot);
})();
