/* VoPort AI Unified Frontend i18n Runtime (reads single source of truth i18n/voport_i18n.json) */
(function () {
  "use strict";

  // Compatibility polyfill for older Android System WebView (< 85) lacking String.prototype.replaceAll
  if (typeof String.prototype.replaceAll !== "function") {
    String.prototype.replaceAll = function (search, replacement) {
      if (search instanceof RegExp) {
        if (!search.global) throw new TypeError("replaceAll must be called with a global RegExp");
        return this.replace(search, replacement);
      }
      return this.split(String(search)).join(String(replacement));
    };
  }

  const SUPPORTED = ["en", "zh-CN", "zh-TW", "ja", "ko", "es"];
  const DEFAULT_LOCALE = "en";
  let PACK = { default_locale: DEFAULT_LOCALE, supported_locales: SUPPORTED, locale_names: {}, messages: {} };

  function getBridge() {
    return window.NativeBridge || window.VoPortNative || null;
  }

  function loadPackSync() {
    try {
      const nb = getBridge();
      if (nb && typeof nb.getI18nPackJson === "function") {
        const raw = nb.getI18nPackJson();
        if (raw) {
          const parsed = JSON.parse(raw);
          if (parsed && parsed.messages) {
            PACK = parsed;
            return;
          }
        }
      }
    } catch (_) {}
    try {
      const xhr = new XMLHttpRequest();
      xhr.open("GET", "i18n/voport_i18n.json", false);
      xhr.send(null);
      if (xhr.status === 0 || (xhr.status >= 200 && xhr.status < 300)) {
        const parsed = JSON.parse(xhr.responseText);
        if (parsed && parsed.messages) PACK = parsed;
      }
    } catch (_) {
      // Non-fatal fallback; keys fall back gracefully
    }
  }
  loadPackSync();

  function normalizeLocaleTag(raw) {
    const tag = String(raw || "").trim().replace(/_/g, "-").toLowerCase();
    if (!tag) return DEFAULT_LOCALE;
    if (tag.startsWith("zh")) {
      if (tag.includes("hant") || tag.includes("-tw") || tag.includes("-hk") || tag.includes("-mo")) {
        return "zh-TW";
      }
      return "zh-CN";
    }
    if (tag.startsWith("ja")) return "ja";
    if (tag.startsWith("ko")) return "ko";
    if (tag.startsWith("es")) return "es";
    if (tag.startsWith("en")) return "en";
    return DEFAULT_LOCALE;
  }

  function detectSystemLocale() {
    try {
      const nb = getBridge();
      if (nb && typeof nb.getSystemLocale === "function") {
        const nativeTag = nb.getSystemLocale();
        if (nativeTag) return normalizeLocaleTag(nativeTag);
      }
    } catch (_) {}
    const navLang = (navigator.languages && navigator.languages[0]) || navigator.language || "";
    return normalizeLocaleTag(navLang);
  }

  function getSavedChoice() {
    try {
      const nb = getBridge();
      const v = (nb && typeof nb.getPref === "function")
        ? nb.getPref("ui_language", "auto")
        : (localStorage.getItem("ui_language") || "auto");
      return (v === "auto" || SUPPORTED.includes(v)) ? v : "auto";
    } catch (_) {
      return "auto";
    }
  }

  function saveChoice(choice) {
    const clean = (choice === "auto" || SUPPORTED.includes(choice)) ? choice : "auto";
    try {
      const nb = getBridge();
      if (nb && typeof nb.setPref === "function") {
        nb.setPref("ui_language", clean);
      }
    } catch (_) {}
    try { localStorage.setItem("ui_language", clean); } catch (_) {}
    return clean;
  }

  let _choice = getSavedChoice();
  let _active = _choice === "auto" ? detectSystemLocale() : _choice;

  function syncHtmlLang() {
    try {
      document.documentElement.lang = _active;
      document.documentElement.setAttribute("data-lang", _active);
    } catch (_) {}
  }
  syncHtmlLang();

  function t(key, vars) {
    const entry = PACK.messages && PACK.messages[key];
    let text = "";
    if (entry && typeof entry === "object") {
      text = entry[_active] || entry[DEFAULT_LOCALE] || "";
    }
    if (!text) text = String(key || "");
    if (vars && typeof vars === "object") {
      Object.keys(vars).forEach((k) => {
        text = text.split("{" + k + "}").join(String(vars[k] != null ? vars[k] : ""));
      });
    }
    return text;
  }

  function applyDom(root) {
    const scope = root || document;
    scope.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (key) el.textContent = t(key);
    });
    scope.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const key = el.getAttribute("data-i18n-placeholder");
      if (key) el.setAttribute("placeholder", t(key));
    });
    scope.querySelectorAll("[data-i18n-title]").forEach((el) => {
      const key = el.getAttribute("data-i18n-title");
      if (key) el.setAttribute("title", t(key));
    });
    scope.querySelectorAll("[data-i18n-aria]").forEach((el) => {
      const key = el.getAttribute("data-i18n-aria");
      if (key) el.setAttribute("aria-label", t(key));
    });
  }

  function setLocaleChoice(choice) {
    _choice = saveChoice(choice);
    _active = _choice === "auto" ? detectSystemLocale() : _choice;
    syncHtmlLang();
    applyDom(document);
    return _active;
  }

  function getLocaleDisplayName(code) {
    if (code === "auto") return t("lang.follow_system");
    return (PACK.locale_names && PACK.locale_names[code]) || code;
  }

  window.VoPortI18n = {
    t,
    applyDom,
    setLocaleChoice,
    getLocaleChoice: () => _choice,
    getActiveLocale: () => _active,
    detectSystemLocale,
    normalizeLocaleTag,
    getSupportedLocales: () => SUPPORTED.slice(),
    getLocaleDisplayName,
  };
})();
