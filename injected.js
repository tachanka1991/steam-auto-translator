(() => {
  const DEFAULT_SETTINGS = {
    enabled: true,
    autoTranslate: true,
    targetLang: "ru",
    sourceLang: "auto",
    skipTargetScript: true,
    showOriginalOnHover: true,
    showFloatingButton: true,
    translateAttributes: true,
    uiLang: "en"
  };

  function tr(en, ru) {
    return settings.uiLang === "ru" ? ru : en;
  }

  // Re-injection / settings update guard
  if (window.__satDesktopLoaded) {
    if (window.__satInitSettings) {
      window.__satUpdateSettings(window.__satInitSettings);
    }
    return;
  }
  window.__satDesktopLoaded = true;

  const SKIP_TAGS = new Set([
    "SCRIPT", "STYLE", "NOSCRIPT", "CODE", "PRE", "TEXTAREA", "INPUT",
    "SELECT", "OPTION", "SVG", "MATH", "CANVAS", "IFRAME", "KBD",
    "SAMP", "VAR", "HEAD", "TITLE"
  ]);

  const SKIP_SELECTOR = [
    "[data-sat-skip]",
    "[contenteditable='true']",
    "[contenteditable='']",
    ".discount_final_price",
    ".discount_original_price",
    ".game_purchase_price",
    ".market_listing_price",
    ".search_price",
    ".price",
    ".commentthread_author_link",
    ".actual_persona_name",
    ".persona_name",
    ".playerAvatar",
    ".profile_header_centered_persona",
    ".friend_block_content .friend_name",
    ".review_box .persona_name",
    ".bb_code",
    ".ReactVirtualized__Grid__innerScrollContainer",
    ".ReactVirtualized__List"
  ].join(",");

  const TRANSLATABLE_ATTRS = ["placeholder", "title", "aria-label"];
  const BATCH_SIZE = 38;
  const MUTATION_DEBOUNCE_MS = 400;

  let settings = { ...DEFAULT_SETTINGS, ...(window.__satInitSettings || {}) };
  let isTranslatedMode = false;
  let isTranslating = false;
  let lastError = null;
  let translatedCount = 0;
  let pendingCount = 0;
  let generationId = 0;

  const originalTextMap = new WeakMap();
  const translatedTextNodes = new Set();
  const addedTitleElements = new Set();
  const originalAttrMap = new WeakMap();
  const translatedAttrElements = new Set();

  const queuedNodesSet = new Set();
  let queuedNodes = [];
  let mutationObserver = null;
  let mutationTimer = null;
  let clickRescanTimer = null;
  const pendingMutationRoots = new Set();
  let selfMutating = false;

  let pillEl = null;
  let pillLabelEl = null;
  let pillDotEl = null;

  // CDP bridge promise map
  let nextReqId = 1;
  const pendingBridge = new Map();

  function sendBridgeEvent(payload) {
    if (typeof window.__satBridge === "function") {
      try {
        window.__satBridge(JSON.stringify(payload));
      } catch (_e) {
        // Ignore bridge send errors during page teardown
      }
    }
  }

  window.__satOnBridgeResult = (reqId, result) => {
    const entry = pendingBridge.get(reqId);
    if (!entry) return;
    pendingBridge.delete(reqId);
    clearTimeout(entry.timer);
    if (result && result.ok) {
      entry.resolve(result.translations);
    } else {
      entry.reject(new Error((result && result.error) || "Ошибка перевода"));
    }
  };

  function requestBatchTranslation(texts) {
    return new Promise((resolve, reject) => {
      if (typeof window.__satBridge !== "function") {
        reject(new Error("Мост с приложением не подключён"));
        return;
      }
      const id = nextReqId++;
      const timer = setTimeout(() => {
        pendingBridge.delete(id);
        reject(new Error("Таймаут ответа от приложения"));
      }, 30000);

      pendingBridge.set(id, { resolve, reject, timer });
      sendBridgeEvent({
        type: "translate",
        id,
        texts,
        sourceLang: settings.sourceLang,
        targetLang: settings.targetLang
      });
    });
  }

  function hasLetters(str) {
    return /\p{L}/u.test(str);
  }

  function isLikelyTargetScript(text, targetLang) {
    const letters = text.match(/\p{L}/gu);
    if (!letters || letters.length === 0) return true;

    if (targetLang === "ru" || targetLang === "uk") {
      const cyrillic = (text.match(/[\u0400-\u04FF]/g) || []).length;
      return cyrillic / letters.length >= 0.55;
    }
    if (targetLang === "en") {
      const latin = (text.match(/[A-Za-z]/g) || []).length;
      return letters.length - latin === 0 && letters.length >= 2;
    }
    if (targetLang === "zh-CN") {
      const cjk = (text.match(/[\u4E00-\u9FFF]/g) || []).length;
      return cjk / letters.length >= 0.45;
    }
    if (targetLang === "ja") {
      const jp = (text.match(/[\u3040-\u30FF\u4E00-\u9FFF]/g) || []).length;
      return jp / letters.length >= 0.4;
    }
    if (targetLang === "ko") {
      const ko = (text.match(/[\uAC00-\uD7AF\u1100-\u11FF]/g) || []).length;
      return ko / letters.length >= 0.45;
    }
    return false;
  }

  function shouldSkipText(rawText) {
    const trimmed = rawText.trim();
    if (!trimmed || trimmed.length < 2 || !hasLetters(trimmed)) return true;
    if (/^(https?:\/\/|www\.|ftp:\/\/|\S+@\S+\.\S+)/i.test(trimmed)) return true;
    if (/^[vV]?\d+([.,:/\-]\d+)*\s*(%|px|em|ms|s|min|hr|hrs|h|KB|MB|GB|TB|FPS|Hz|GHz|MHz|₽|\$|€|£|₴|₸|USD|EUR|RUB|UAH|KZT|JPY|CNY)?$/i.test(trimmed)) {
      return true;
    }
    if (settings.skipTargetScript && isLikelyTargetScript(trimmed, settings.targetLang)) {
      return true;
    }
    return false;
  }

  function isElementSkipped(el) {
    if (!el || el.nodeType !== Node.ELEMENT_NODE) return true;
    if (SKIP_TAGS.has(el.tagName)) return true;
    try {
      if (el.closest(SKIP_SELECTOR)) return true;
    } catch (_e) {
      return false;
    }
    return false;
  }

  function isElementVisible(el) {
    if (!el || !el.isConnected) return false;
    const style = window.getComputedStyle(el);
    return style.display !== "none" && style.visibility !== "hidden";
  }

  function isNearViewport(el) {
    try {
      const rect = el.getBoundingClientRect();
      const vh = window.innerHeight || document.documentElement.clientHeight;
      return rect.bottom >= -200 && rect.top <= vh + 500;
    } catch (_e) {
      return false;
    }
  }

  function collectTextNodes(root) {
    if (!root || (root.nodeType !== Node.ELEMENT_NODE && root.nodeType !== Node.DOCUMENT_NODE)) {
      return [];
    }
    const startNode = root.nodeType === Node.DOCUMENT_NODE ? document.body : root;
    if (!startNode) return [];

    const nodes = [];
    const walker = document.createTreeWalker(startNode, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        const parent = node.parentElement;
        if (!parent || isElementSkipped(parent)) return NodeFilter.FILTER_REJECT;
        if (shouldSkipText(node.nodeValue || "")) return NodeFilter.FILTER_REJECT;
        if (translatedTextNodes.has(node)) {
          const orig = originalTextMap.get(node);
          if (orig && node.nodeValue !== orig.lastApplied) {
            translatedTextNodes.delete(node);
            originalTextMap.delete(node);
          } else {
            return NodeFilter.FILTER_REJECT;
          }
        }
        return NodeFilter.FILTER_ACCEPT;
      }
    });

    let current;
    while ((current = walker.nextNode())) {
      if (!queuedNodesSet.has(current)) {
        nodes.push(current);
      }
    }
    return nodes;
  }

  function collectAttributeTargets(root) {
    if (!settings.translateAttributes || !root) return [];
    const startNode = root.nodeType === Node.DOCUMENT_NODE ? document.body : root;
    if (!startNode || startNode.nodeType !== Node.ELEMENT_NODE) return [];

    const selector = TRANSLATABLE_ATTRS.map((a) => `[${a}]`).join(",");
    const elements = [];
    if (startNode.matches && startNode.matches(selector)) elements.push(startNode);
    if (startNode.querySelectorAll) {
      startNode.querySelectorAll(selector).forEach((el) => elements.push(el));
    }

    const targets = [];
    for (const el of elements) {
      if (isElementSkipped(el)) continue;
      const saved = originalAttrMap.get(el) || {};
      for (const attr of TRANSLATABLE_ATTRS) {
        if (!el.hasAttribute(attr)) continue;
        if (attr === "title" && addedTitleElements.has(el)) continue;
        const val = el.getAttribute(attr);
        if (!val || shouldSkipText(val)) continue;
        if (saved[attr] && saved[attr].lastApplied === val) continue;
        targets.push({ el, attr, text: val });
      }
    }
    return targets;
  }

  function injectStyles() {
    const isDesktopWindow = location.protocol === "about:";
    const posCss = isDesktopWindow
      ? "left: 14px; bottom: 48px;"
      : "right: 18px; bottom: 18px;";
    const cssText = `
      .sat-floating-pill {
        position: fixed;
        ${posCss}
        z-index: 2147483640;
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 7px 12px;
        border: 1px solid rgba(102, 192, 244, 0.4);
        border-radius: 999px;
        background: rgba(23, 26, 33, 0.94);
        color: #c7d5e0;
        font-family: "Motiva Sans", Arial, sans-serif;
        font-size: 12px;
        font-weight: 600;
        line-height: 1;
        cursor: pointer;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.45);
        backdrop-filter: blur(8px);
        transition: transform 0.15s ease, border-color 0.15s ease, color 0.15s ease;
      }
      .sat-floating-pill:hover {
        transform: translateY(-1px);
        border-color: #66c0f4;
        color: #ffffff;
      }
      .sat-pill-dot {
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: #67707b;
        flex-shrink: 0;
      }
      .sat-floating-pill.sat-active { border-color: rgba(164, 208, 7, 0.6); }
      .sat-floating-pill.sat-active .sat-pill-dot { background: #a4d007; }
      .sat-floating-pill.sat-loading .sat-pill-dot { background: #66c0f4; }
      .sat-floating-pill.sat-error { border-color: rgba(217, 65, 65, 0.8); color: #ffb3b3; }
      .sat-floating-pill.sat-error .sat-pill-dot { background: #d94141; }
    `;
    let style = document.getElementById("sat-desktop-style");
    if (!style) {
      style = document.createElement("style");
      style.id = "sat-desktop-style";
      (document.head || document.documentElement).appendChild(style);
    }
    if (style.textContent !== cssText) {
      style.textContent = cssText;
    }
  }

  function updateFloatingPill() {
    if (!settings.showFloatingButton) {
      if (pillEl) {
        pillEl.remove();
        pillEl = null;
        pillLabelEl = null;
        pillDotEl = null;
      }
      return;
    }
    if (!document.body) return;
    injectStyles();

    if (!pillEl || !pillEl.isConnected) {
      pillEl = document.createElement("button");
      pillEl.type = "button";
      pillEl.className = "sat-floating-pill";
      pillEl.setAttribute("data-sat-skip", "1");

      pillDotEl = document.createElement("span");
      pillDotEl.className = "sat-pill-dot";
      pillLabelEl = document.createElement("span");
      pillLabelEl.className = "sat-pill-label";
      pillEl.appendChild(pillDotEl);
      pillEl.appendChild(pillLabelEl);

      pillEl.addEventListener("click", () => {
        if (lastError) {
          lastError = null;
          isTranslatedMode = true;
          enqueueRoot(document.body);
          sendStatusUpdate();
        } else if (isTranslatedMode || isTranslating) {
          restoreOriginal();
        } else {
          startTranslation(document.body);
        }
      });
      document.body.appendChild(pillEl);
    }

    const langUpper = (settings.targetLang || "ru").toUpperCase();
    pillEl.classList.remove("sat-active", "sat-loading", "sat-error");

    if (lastError) {
      pillEl.classList.add("sat-error");
      pillLabelEl.textContent = tr("Error (retry)", "Ошибка (повторить)");
      pillEl.title = `${lastError}\n${tr("Click to retry translation", "Нажмите, чтобы повторить перевод")}`;
    } else if (isTranslating) {
      pillEl.classList.add("sat-loading");
      pillLabelEl.textContent = `${tr("Translating...", "Перевод...")} (${translatedCount})`;
      pillEl.title = tr("Click to stop and restore original", "Нажмите, чтобы остановить и вернуть оригинал");
    } else if (isTranslatedMode) {
      pillEl.classList.add("sat-active");
      pillLabelEl.textContent = `${langUpper} • ${translatedCount}`;
      pillEl.title = tr("Click to restore original", "Нажмите, чтобы вернуть оригинал");
    } else {
      pillLabelEl.textContent = `${tr("Translate", "Перевести")} → ${langUpper}`;
      pillEl.title = tr("Click to translate this Steam page", "Нажмите, чтобы перевести страницу Steam");
    }
  }

  function sendStatusUpdate() {
    updateFloatingPill();
    sendBridgeEvent({
      type: "status",
      url: location.href,
      title: document.title || "",
      isTranslatedMode,
      isTranslating,
      translatedCount,
      pendingCount,
      lastError
    });
  }

  function applyTextNodeTranslation(node, origText, translatedText) {
    if (!node.isConnected || node.nodeValue !== origText) return;
    if (translatedText === origText) {
      translatedTextNodes.add(node);
      originalTextMap.set(node, { orig: origText, lastApplied: origText });
      return;
    }

    selfMutating = true;
    try {
      node.nodeValue = translatedText;
      translatedTextNodes.add(node);
      originalTextMap.set(node, { orig: origText, lastApplied: translatedText });

      if (settings.showOriginalOnHover && node.parentElement) {
        const parent = node.parentElement;
        if (!parent.hasAttribute("title") || addedTitleElements.has(parent)) {
          const cleanOrig = origText.trim();
          if (cleanOrig.length > 0 && cleanOrig.length <= 500) {
            const existing = addedTitleElements.has(parent) ? parent.getAttribute("title") : "";
            const nextTitle = existing ? `${existing}\n${cleanOrig}` : `${tr("Original", "Оригинал")}: ${cleanOrig}`;
            parent.setAttribute("title", nextTitle.slice(0, 600));
            addedTitleElements.add(parent);
          }
        }
      }
      translatedCount++;
    } finally {
      selfMutating = false;
    }
  }

  function applyAttrTranslation(target, translatedText) {
    const { el, attr, text } = target;
    if (!el.isConnected || el.getAttribute(attr) !== text) return;
    selfMutating = true;
    try {
      const saved = originalAttrMap.get(el) || {};
      saved[attr] = { orig: text, lastApplied: translatedText };
      originalAttrMap.set(el, saved);
      el.setAttribute(attr, translatedText);
      translatedAttrElements.add(el);
    } finally {
      selfMutating = false;
    }
  }

  async function processQueue(myGen) {
    if (isTranslating) return;
    isTranslating = true;
    lastError = null;
    sendStatusUpdate();

    try {
      while (queuedNodes.length > 0 && myGen === generationId && isTranslatedMode) {
        const batch = queuedNodes.splice(0, BATCH_SIZE);
        batch.forEach((item) => {
          if (item.kind === "text") queuedNodesSet.delete(item.node);
        });
        pendingCount = queuedNodes.length;

        const texts = batch.map((item) => (item.kind === "text" ? item.origText : item.text));
        let translations;
        try {
          translations = await requestBatchTranslation(texts);
        } catch (err) {
          lastError = err && err.message ? err.message : String(err);
          break;
        }

        if (myGen !== generationId || !isTranslatedMode) break;
        for (let i = 0; i < batch.length; i++) {
          const item = batch[i];
          const translated = translations[i];
          if (typeof translated !== "string") continue;
          if (item.kind === "text") {
            applyTextNodeTranslation(item.node, item.origText, translated);
          } else {
            applyAttrTranslation(item, translated);
          }
        }
        sendStatusUpdate();
      }
    } finally {
      if (myGen === generationId) {
        isTranslating = false;
        pendingCount = queuedNodes.length;
        sendStatusUpdate();
      }
    }
  }

  function enqueueRoot(root) {
    if (!root || !isTranslatedMode) return;

    const textNodes = collectTextNodes(root);
    const visibleItems = [];
    const hiddenItems = [];

    for (const node of textNodes) {
      const parent = node.parentElement;
      if (!parent || !isElementVisible(parent)) continue;
      const item = { kind: "text", node, origText: node.nodeValue };
      queuedNodesSet.add(node);
      if (isNearViewport(parent)) {
        visibleItems.push(item);
      } else {
        hiddenItems.push(item);
      }
    }

    const attrTargets = collectAttributeTargets(root);
    for (const target of attrTargets) {
      const item = { kind: "attr", ...target };
      if (isNearViewport(target.el)) {
        visibleItems.push(item);
      } else {
        hiddenItems.push(item);
      }
    }

    if (visibleItems.length > 0 || hiddenItems.length > 0) {
      queuedNodes = [...visibleItems, ...queuedNodes, ...hiddenItems];
      pendingCount = queuedNodes.length;
      processQueue(generationId);
    }
  }

  function handlePageClick(event) {
    if (!isTranslatedMode || selfMutating) return;
    if (event.target && event.target.closest && event.target.closest("[data-sat-skip]")) return;
    clearTimeout(clickRescanTimer);
    clickRescanTimer = setTimeout(() => {
      if (isTranslatedMode && document.body) enqueueRoot(document.body);
    }, 250);
  }

  function startObserver() {
    if (mutationObserver || !document.body) return;
    document.addEventListener("click", handlePageClick, true);
    mutationObserver = new MutationObserver((mutations) => {
      if (selfMutating || !isTranslatedMode) return;
      for (const mutation of mutations) {
        if (mutation.type === "childList") {
          for (const node of mutation.addedNodes) {
            if (node.nodeType === Node.ELEMENT_NODE && !isElementSkipped(node)) {
              pendingMutationRoots.add(node);
            } else if (node.nodeType === Node.TEXT_NODE && node.parentElement && !isElementSkipped(node.parentElement)) {
              pendingMutationRoots.add(node.parentElement);
            }
          }
        } else if (mutation.type === "characterData") {
          const parent = mutation.target.parentElement;
          if (parent && !isElementSkipped(parent)) pendingMutationRoots.add(parent);
        }
      }
      if (pendingMutationRoots.size > 0) {
        clearTimeout(mutationTimer);
        mutationTimer = setTimeout(() => {
          const roots = Array.from(pendingMutationRoots);
          pendingMutationRoots.clear();
          roots.forEach((r) => enqueueRoot(r));
        }, MUTATION_DEBOUNCE_MS);
      }
    });
    mutationObserver.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true
    });
  }

  function stopObserver() {
    document.removeEventListener("click", handlePageClick, true);
    if (mutationObserver) {
      mutationObserver.disconnect();
      mutationObserver = null;
    }
    clearTimeout(mutationTimer);
    clearTimeout(clickRescanTimer);
    pendingMutationRoots.clear();
  }

  function startTranslation(root = document.body) {
    if (!root) return;
    isTranslatedMode = true;
    lastError = null;
    startObserver();
    enqueueRoot(root);
    sendStatusUpdate();
  }

  function restoreOriginal() {
    generationId++;
    isTranslatedMode = false;
    isTranslating = false;
    lastError = null;
    queuedNodes = [];
    queuedNodesSet.clear();
    pendingCount = 0;
    stopObserver();

    selfMutating = true;
    try {
      for (const node of translatedTextNodes) {
        const saved = originalTextMap.get(node);
        if (saved && node.isConnected) node.nodeValue = saved.orig;
      }
      translatedTextNodes.clear();

      for (const el of addedTitleElements) {
        if (el.isConnected) el.removeAttribute("title");
      }
      addedTitleElements.clear();

      for (const el of translatedAttrElements) {
        const saved = originalAttrMap.get(el);
        if (saved && el.isConnected) {
          for (const [attr, info] of Object.entries(saved)) {
            el.setAttribute(attr, info.orig);
          }
        }
      }
      translatedAttrElements.clear();
    } finally {
      selfMutating = false;
    }

    translatedCount = 0;
    sendStatusUpdate();
  }

  window.__satTranslateNow = () => {
    if (isTranslatedMode) restoreOriginal();
    if (document.body) startTranslation(document.body);
  };

  window.__satRestoreOriginal = () => {
    restoreOriginal();
  };

  window.__satUpdateSettings = (newSettings) => {
    const prevLang = settings.targetLang;
    const prevSource = settings.sourceLang;
    const prevSkip = settings.skipTargetScript;
    settings = { ...DEFAULT_SETTINGS, ...(newSettings || {}) };

    if (!settings.enabled) {
      restoreOriginal();
    } else if (
      isTranslatedMode &&
      (prevLang !== settings.targetLang ||
        prevSource !== settings.sourceLang ||
        prevSkip !== settings.skipTargetScript)
    ) {
      restoreOriginal();
      if (document.body) startTranslation(document.body);
    } else if (settings.autoTranslate && !isTranslatedMode && document.body) {
      startTranslation(document.body);
    }
    sendStatusUpdate();
  };

  function boot() {
    if (!document.body) {
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", boot, { once: true });
      } else {
        setTimeout(boot, 100);
      }
      return;
    }
    updateFloatingPill();
    sendStatusUpdate();
    if (settings.enabled && settings.autoTranslate) {
      startTranslation(document.body);
    }
  }

  boot();
})();
