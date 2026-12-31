(() => {
  "use strict";

  const state = {
    config: null,
    sessions: [],
    currentSessionId: null,
    currentSession: null,
    isStreaming: false,
  };

  const els = {
    sidebar: document.getElementById("sidebar"),
    sidebarBackdrop: document.getElementById("sidebarBackdrop"),
    sidebarToggleBtn: document.getElementById("sidebarToggleBtn"),
    themeToggleBtn: document.getElementById("themeToggleBtn"),
    themeIcon: document.getElementById("themeIcon"),
    endpointLabel: document.getElementById("endpointLabel"),
    newChatBtn: document.getElementById("newChatBtn"),
    sessionList: document.getElementById("sessionList"),
    settingsForm: document.getElementById("settingsForm"),
    modelInput: document.getElementById("modelInput"),
    maxStepsInput: document.getElementById("maxStepsInput"),
    autoCompactInput: document.getElementById("autoCompactInput"),
    extensionsList: document.getElementById("extensionsList"),
    instructionsInput: document.getElementById("instructionsInput"),
    saveSettingsBtn: document.getElementById("saveSettingsBtn"),
    settingsStatus: document.getElementById("settingsStatus"),
    envBadges: document.getElementById("envBadges"),
    activeToolsList: document.getElementById("activeToolsList"),
    chatTitle: document.getElementById("chatTitle"),
    modelBadge: document.getElementById("modelBadge"),
    contextText: document.getElementById("contextText"),
    contextBarFill: document.getElementById("contextBarFill"),
    compactionBadge: document.getElementById("compactionBadge"),
    compactBtn: document.getElementById("compactBtn"),
    resetBtn: document.getElementById("resetBtn"),
    apiKeyBanner: document.getElementById("apiKeyBanner"),
    apiKeyBannerText: document.getElementById("apiKeyBannerText"),
    messagesContainer: document.getElementById("messagesContainer"),
    emptyState: document.getElementById("emptyState"),
    messagesList: document.getElementById("messagesList"),
    starterPrompts: document.getElementById("starterPrompts"),
    chatForm: document.getElementById("chatForm"),
    promptInput: document.getElementById("promptInput"),
    sendBtn: document.getElementById("sendBtn"),
    sendBtnLabel: document.getElementById("sendBtnLabel"),
    runStatus: document.getElementById("runStatus"),
  };

  /* ---------------- Theme ---------------- */

  function initTheme() {
    const saved = localStorage.getItem("minimalist-agent-theme");
    const theme = saved || "dark";
    applyTheme(theme);
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("minimalist-agent-theme", theme);
    els.themeIcon.textContent = theme === "light" ? "☾" : "☀";
  }

  els.themeToggleBtn.addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(current === "dark" ? "light" : "dark");
  });

  /* ---------------- Mobile sidebar ---------------- */

  function setSidebarOpen(open) {
    els.sidebar.classList.toggle("open", open);
    els.sidebarBackdrop.hidden = !open;
  }

  els.sidebarToggleBtn.addEventListener("click", () => {
    setSidebarOpen(!els.sidebar.classList.contains("open"));
  });

  els.sidebarBackdrop.addEventListener("click", () => setSidebarOpen(false));

  /* ---------------- Helpers ---------------- */

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatNumber(n) {
    const num = Number(n) || 0;
    if (num >= 1000) {
      return `${(num / 1000).toFixed(num >= 10000 ? 0 : 1)}k`;
    }
    return String(num);
  }

  function prettyJson(raw) {
    if (raw == null) return "";
    if (typeof raw !== "string") {
      try {
        return JSON.stringify(raw, null, 2);
      } catch {
        return String(raw);
      }
    }
    const trimmed = raw.trim();
    if (!trimmed) return "{}";
    try {
      return JSON.stringify(JSON.parse(trimmed), null, 2);
    } catch {
      return raw;
    }
  }

  function scrollToBottom() {
    els.messagesContainer.scrollTop = els.messagesContainer.scrollHeight;
  }

  function formatInlineMarkdown(escaped) {
    const codeTokens = [];
    let out = escaped.replace(/`([^`\n]+)`/g, (_, code) => {
      const idx = codeTokens.length;
      codeTokens.push(`<code class="inline-code">${code}</code>`);
      return `\u0000CODE${idx}\u0000`;
    });

    out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, label, url) => {
      return `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`;
    });
    out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/__([^_]+)__/g, "<strong>$1</strong>");
    out = out.replace(/(^|[^\*])\*([^*\n]+)\*/g, "$1<em>$2</em>");

    out = out.replace(/\u0000CODE(\d+)\u0000/g, (_, idx) => codeTokens[Number(idx)]);
    return out;
  }

  function renderMarkdown(text) {
    if (!text) return "";
    const normalized = String(text).replace(/\r\n/g, "\n");
    const fencedBlocks = [];
    const withPlaceholders = normalized.replace(
      /```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g,
      (_, lang, code) => {
        const idx = fencedBlocks.length;
        const cleanLang = escapeHtml(lang || "text");
        const cleanCode = escapeHtml(code.replace(/\n$/, ""));
        fencedBlocks.push(
          `<div class="code-block-wrap">` +
            `<div class="code-block-header">` +
              `<span>${cleanLang}</span>` +
              `<button type="button" class="copy-code-btn">Copy</button>` +
            `</div>` +
            `<pre><code>${cleanCode}</code></pre>` +
          `</div>`
        );
        return `\n\u0000FENCE${idx}\u0000\n`;
      }
    );

    const lines = withPlaceholders.split("\n");
    const htmlParts = [];
    let listType = null;
    let paragraph = [];

    function flushParagraph() {
      if (paragraph.length) {
        htmlParts.push(`<p>${paragraph.join("<br>")}</p>`);
        paragraph = [];
      }
    }

    function closeList() {
      if (listType) {
        htmlParts.push(`</${listType}>`);
        listType = null;
      }
    }

    for (const rawLine of lines) {
      const fenceMatch = rawLine.trim().match(/^\u0000FENCE(\d+)\u0000$/);
      if (fenceMatch) {
        flushParagraph();
        closeList();
        htmlParts.push(fencedBlocks[Number(fenceMatch[1])]);
        continue;
      }

      if (!rawLine.trim()) {
        flushParagraph();
        closeList();
        continue;
      }

      const headingMatch = rawLine.match(/^(#{1,4})\s+(.+)$/);
      if (headingMatch) {
        flushParagraph();
        closeList();
        const level = headingMatch[1].length;
        htmlParts.push(
          `<h${level}>${formatInlineMarkdown(escapeHtml(headingMatch[2]))}</h${level}>`
        );
        continue;
      }

      const quoteMatch = rawLine.match(/^>\s?(.*)$/);
      if (quoteMatch) {
        flushParagraph();
        closeList();
        htmlParts.push(
          `<blockquote>${formatInlineMarkdown(escapeHtml(quoteMatch[1]))}</blockquote>`
        );
        continue;
      }

      const ulMatch = rawLine.match(/^\s*[-*]\s+(.+)$/);
      if (ulMatch) {
        flushParagraph();
        if (listType !== "ul") {
          closeList();
          listType = "ul";
          htmlParts.push("<ul>");
        }
        htmlParts.push(`<li>${formatInlineMarkdown(escapeHtml(ulMatch[1]))}</li>`);
        continue;
      }

      const olMatch = rawLine.match(/^\s*\d+\.\s+(.+)$/);
      if (olMatch) {
        flushParagraph();
        if (listType !== "ol") {
          closeList();
          listType = "ol";
          htmlParts.push("<ol>");
        }
        htmlParts.push(`<li>${formatInlineMarkdown(escapeHtml(olMatch[1]))}</li>`);
        continue;
      }

      closeList();
      paragraph.push(formatInlineMarkdown(escapeHtml(rawLine)));
    }

    flushParagraph();
    closeList();
    return htmlParts.join("\n");
  }

  async function apiJson(url, options = {}) {
    const resp = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || `Request failed (${resp.status})`);
    }
    return data;
  }

  /* ---------------- UI Rendering ---------------- */

  function renderEnvStatus() {
    if (!state.config) return;
    const cfg = state.config;
    els.endpointLabel.textContent = cfg.base_url.replace(/^https?:\/\//, "");
    els.endpointLabel.title = cfg.base_url;

    const badges = [
      { label: cfg.api_key_env, ok: cfg.api_key_configured },
      { label: cfg.tavily_api_key_env, ok: cfg.tavily_api_key_configured },
    ];
    els.envBadges.innerHTML = badges
      .map(
        (b) =>
          `<span class="env-badge" title="${b.label} ${b.ok ? "is set" : "is not set"}">` +
            `<span class="dot ${b.ok ? "dot-ok" : "dot-warn"}"></span>${escapeHtml(b.label)}` +
          `</span>`
      )
      .join("");

    if (!cfg.api_key_configured) {
      els.apiKeyBanner.hidden = false;
      els.apiKeyBannerText.textContent =
        `Set ${cfg.api_key_env} in your environment and restart the server before sending messages.`;
    } else {
      els.apiKeyBanner.hidden = true;
    }
  }

  function renderActiveTools(toolNames) {
    els.activeToolsList.innerHTML = (toolNames || [])
      .map((name) => `<span class="tool-pill">${escapeHtml(name)}</span>`)
      .join("");
  }

  function renderContextStats(stats) {
    if (!stats) return;
    const est = stats.estimated_tokens || 0;
    const win = stats.context_window || 128000;
    const pct = Math.min(100, Math.round((est / Math.max(1, win)) * 100));
    els.contextText.textContent = `~${formatNumber(est)} / ${formatNumber(win)} tokens`;
    els.contextBarFill.style.width = `${pct}%`;
    els.contextBarFill.classList.remove("warn", "high");
    const thresholdPct = (stats.compaction_threshold || 0.8) * 100;
    if (pct >= thresholdPct) {
      els.contextBarFill.classList.add("high");
    } else if (pct >= thresholdPct * 0.75) {
      els.contextBarFill.classList.add("warn");
    }

    if (stats.compaction_count > 0) {
      els.compactionBadge.hidden = false;
      els.compactionBadge.textContent = `${stats.compaction_count}× compacted`;
    } else {
      els.compactionBadge.hidden = true;
    }
  }

  function renderSessionList() {
    els.sessionList.innerHTML = "";
    for (const s of state.sessions) {
      const li = document.createElement("li");
      li.className = `session-item${s.id === state.currentSessionId ? " active" : ""}`;
      li.dataset.id = s.id;

      const main = document.createElement("div");
      main.className = "session-item-main";
      main.innerHTML =
        `<div class="session-item-title">${escapeHtml(s.title || "New Chat")}</div>` +
        `<div class="session-item-meta">${escapeHtml(s.model)} · ${s.message_count} msg${s.message_count === 1 ? "" : "s"}</div>`;

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "session-delete-btn";
      delBtn.title = "Delete session";
      delBtn.textContent = "×";
      delBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteSession(s.id);
      });

      li.appendChild(main);
      li.appendChild(delBtn);
      li.addEventListener("click", () => {
        if (!state.isStreaming && s.id !== state.currentSessionId) {
          selectSession(s.id);
          setSidebarOpen(false);
        }
      });
      els.sessionList.appendChild(li);
    }
  }

  function renderSettingsForm(session) {
    if (!session || !state.config) return;
    const cfg = session.config;
    els.modelInput.value = cfg.model;
    els.maxStepsInput.value = cfg.max_steps;
    els.autoCompactInput.checked = Boolean(cfg.auto_compact);
    els.instructionsInput.value = cfg.instructions || "";

    const enabled = new Set(cfg.extensions || []);
    els.extensionsList.innerHTML = "";
    for (const ext of state.config.extensions) {
      const label = document.createElement("label");
      label.className = "ext-option";
      label.innerHTML =
        `<input type="checkbox" name="extension" value="${escapeHtml(ext.name)}" ${enabled.has(ext.name) ? "checked" : ""}>` +
        `<div>` +
          `<div class="ext-option-name">${escapeHtml(ext.name)}</div>` +
          `<div class="ext-option-desc">${escapeHtml(ext.description)}</div>` +
        `</div>`;
      els.extensionsList.appendChild(label);
    }
  }

  function createToolCardElement(tool) {
    const details = document.createElement("details");
    details.className = "tool-card";
    if (tool.call_id) {
      details.dataset.callId = tool.call_id;
    }

    const summary = document.createElement("summary");
    const statusClass = tool.status === "running" ? "running" : "done";
    const statusLabel = tool.status === "running" ? "Running…" : "Done";
    summary.innerHTML =
      `<span class="tool-summary-left">` +
        `<span class="tool-step">Step ${escapeHtml(tool.step || "?")}</span>` +
        `<span class="tool-name">${escapeHtml(tool.name || "tool")}</span>` +
      `</span>` +
      `<span class="tool-status ${statusClass}">${statusLabel}</span>`;

    const body = document.createElement("div");
    body.className = "tool-body";
    body.innerHTML =
      `<div>` +
        `<div class="tool-block-label">Arguments</div>` +
        `<pre class="tool-pre tool-args">${escapeHtml(prettyJson(tool.arguments))}</pre>` +
      `</div>` +
      `<div class="tool-output-section" ${tool.output == null ? "hidden" : ""}>` +
        `<div class="tool-block-label">Output</div>` +
        `<pre class="tool-pre tool-output">${escapeHtml(tool.output ?? "")}</pre>` +
      `</div>`;

    details.appendChild(summary);
    details.appendChild(body);
    return details;
  }

  function updateToolCardOutput(card, output) {
    const status = card.querySelector(".tool-status");
    if (status) {
      status.classList.remove("running");
      status.classList.add("done");
      status.textContent = "Done";
    }
    const section = card.querySelector(".tool-output-section");
    const pre = card.querySelector(".tool-output");
    if (section && pre) {
      section.hidden = false;
      pre.textContent = output ?? "";
    }
  }

  function createCompactionNoteElement(comp) {
    const div = document.createElement("div");
    div.className = "compaction-note";
    div.textContent =
      `Context compacted (${comp.reason}): ${comp.before_items} → ${comp.after_items} items ` +
      `(~${formatNumber(comp.before_tokens)} → ~${formatNumber(comp.after_tokens)} tokens)`;
    return div;
  }

  function createMessageElement(msg) {
    const row = document.createElement("div");
    row.className = `msg-row ${msg.role}`;

    if (msg.role === "system") {
      const pill = document.createElement("div");
      pill.className = "system-notice";
      if (msg.compaction) {
        const c = msg.compaction;
        pill.textContent =
          `${msg.content} (${c.before_items} → ${c.after_items} items, ` +
          `~${formatNumber(c.before_tokens)} → ~${formatNumber(c.after_tokens)} tokens)`;
      } else {
        pill.textContent = msg.content;
      }
      row.appendChild(pill);
      return row;
    }

    const bubble = document.createElement("div");
    bubble.className = "msg-bubble";

    if (msg.role === "user") {
      bubble.textContent = msg.content;
      row.appendChild(bubble);
      return row;
    }

    const header = document.createElement("div");
    header.className = "msg-header";
    header.innerHTML = `<span class="msg-role">${msg.role === "error" ? "Error" : "Agent"}</span>`;
    bubble.appendChild(header);

    if (Array.isArray(msg.compactions) && msg.compactions.length) {
      for (const comp of msg.compactions) {
        bubble.appendChild(createCompactionNoteElement(comp));
      }
    }

    if (Array.isArray(msg.tools) && msg.tools.length) {
      const trace = document.createElement("div");
      trace.className = "tool-trace";
      for (const tool of msg.tools) {
        trace.appendChild(createToolCardElement(tool));
      }
      bubble.appendChild(trace);
    }

    const body = document.createElement("div");
    body.className = msg.role === "assistant" ? "markdown-body" : "error-body";
    if (msg.role === "assistant") {
      body.innerHTML = renderMarkdown(msg.content);
    } else {
      body.textContent = msg.content;
    }
    bubble.appendChild(body);
    row.appendChild(bubble);
    return row;
  }

  function renderCurrentSession() {
    const session = state.currentSession;
    if (!session) return;

    els.chatTitle.textContent = session.title || "New Chat";
    els.modelBadge.textContent = session.config.model;
    renderContextStats(session.stats);
    renderActiveTools(session.active_tools);
    renderSettingsForm(session);

    els.messagesList.innerHTML = "";
    const hasMessages = session.messages && session.messages.length > 0;
    els.emptyState.hidden = hasMessages;
    if (hasMessages) {
      for (const msg of session.messages) {
        els.messagesList.appendChild(createMessageElement(msg));
      }
      scrollToBottom();
    }
  }

  function setStreaming(busy, statusText = "") {
    state.isStreaming = busy;
    els.sendBtn.disabled = busy;
    els.compactBtn.disabled = busy;
    els.resetBtn.disabled = busy;
    els.newChatBtn.disabled = busy;
    els.saveSettingsBtn.disabled = busy;
    els.sendBtnLabel.textContent = busy ? "Running…" : "Send";
    els.runStatus.textContent = statusText;
  }

  /* ---------------- Session API actions ---------------- */

  async function refreshSessionList() {
    const data = await apiJson("/api/sessions");
    state.sessions = data.sessions || [];
    renderSessionList();
  }

  async function createNewSession() {
    const session = await apiJson("/api/sessions", {
      method: "POST",
      body: JSON.stringify({}),
    });
    state.currentSessionId = session.id;
    state.currentSession = session;
    await refreshSessionList();
    renderCurrentSession();
    els.promptInput.focus();
  }

  async function selectSession(sessionId) {
    const session = await apiJson(`/api/sessions/${encodeURIComponent(sessionId)}`);
    state.currentSessionId = session.id;
    state.currentSession = session;
    renderSessionList();
    renderCurrentSession();
  }

  async function deleteSession(sessionId) {
    if (state.isStreaming) return;
    try {
      await apiJson(`/api/sessions/${encodeURIComponent(sessionId)}`, {
        method: "DELETE",
      });
    } catch (err) {
      alert(err.message);
      return;
    }
    await refreshSessionList();
    if (sessionId === state.currentSessionId) {
      if (state.sessions.length > 0) {
        await selectSession(state.sessions[0].id);
      } else {
        await createNewSession();
      }
    }
  }

  async function saveSettings(e) {
    e.preventDefault();
    if (!state.currentSessionId || state.isStreaming) return;
    const checkedExts = Array.from(
      els.extensionsList.querySelectorAll('input[name="extension"]:checked')
    ).map((el) => el.value);

    const payload = {
      model: els.modelInput.value.trim(),
      max_steps: Number(els.maxStepsInput.value),
      auto_compact: els.autoCompactInput.checked,
      extensions: checkedExts,
      instructions: els.instructionsInput.value,
    };

    els.settingsStatus.textContent = "Saving…";
    els.settingsStatus.classList.remove("error");
    try {
      const updated = await apiJson(
        `/api/sessions/${encodeURIComponent(state.currentSessionId)}`,
        {
          method: "PATCH",
          body: JSON.stringify(payload),
        }
      );
      state.currentSession = updated;
      await refreshSessionList();
      renderCurrentSession();
      els.settingsStatus.textContent = "Saved";
      setTimeout(() => {
        if (els.settingsStatus.textContent === "Saved") {
          els.settingsStatus.textContent = "";
        }
      }, 2000);
    } catch (err) {
      els.settingsStatus.textContent = err.message;
      els.settingsStatus.classList.add("error");
    }
  }

  async function resetCurrentSession() {
    if (!state.currentSessionId || state.isStreaming) return;
    const updated = await apiJson(
      `/api/sessions/${encodeURIComponent(state.currentSessionId)}/reset`,
      { method: "POST" }
    );
    state.currentSession = updated;
    await refreshSessionList();
    renderCurrentSession();
  }

  async function compactCurrentSession() {
    if (!state.currentSessionId || state.isStreaming) return;
    setStreaming(true, "Compacting context…");
    try {
      const result = await apiJson(
        `/api/sessions/${encodeURIComponent(state.currentSessionId)}/compact`,
        { method: "POST" }
      );
      await selectSession(state.currentSessionId);
      await refreshSessionList();
      els.runStatus.textContent = result.message || "Compaction complete.";
      setTimeout(() => {
        if (!state.isStreaming) els.runStatus.textContent = "";
      }, 3000);
    } catch (err) {
      els.runStatus.textContent = err.message;
    } finally {
      setStreaming(false, els.runStatus.textContent);
    }
  }

  /* ---------------- Streaming Chat ---------------- */

  async function sendMessage(promptText) {
    const trimmed = promptText.trim();
    if (!trimmed || state.isStreaming) return;
    if (!state.currentSessionId) {
      await createNewSession();
    }

    const isSlashCommand = trimmed === "/reset" || trimmed === "/compact";

    els.promptInput.value = "";
    autoResizeTextarea();
    setStreaming(true, isSlashCommand ? `Running ${trimmed}…` : "Thinking…");

    let liveRow = null;
    let liveTrace = null;
    let liveCompactions = null;
    let liveBody = null;
    const liveToolCards = new Map();

    if (!isSlashCommand) {
      els.emptyState.hidden = true;
      els.messagesList.appendChild(
        createMessageElement({ role: "user", content: trimmed })
      );

      liveRow = document.createElement("div");
      liveRow.className = "msg-row assistant";
      const bubble = document.createElement("div");
      bubble.className = "msg-bubble";

      const header = document.createElement("div");
      header.className = "msg-header";
      header.innerHTML = `<span class="msg-role">Agent</span>`;
      bubble.appendChild(header);

      liveCompactions = document.createElement("div");
      bubble.appendChild(liveCompactions);

      liveTrace = document.createElement("div");
      liveTrace.className = "tool-trace";
      liveTrace.hidden = true;
      bubble.appendChild(liveTrace);

      liveBody = document.createElement("div");
      liveBody.className = "markdown-body";
      liveBody.innerHTML =
        `<div class="thinking-indicator"><span class="spinner"></span><span>Waiting for model…</span></div>`;
      bubble.appendChild(liveBody);

      liveRow.appendChild(bubble);
      els.messagesList.appendChild(liveRow);
      scrollToBottom();
    }

    function handleSseEvent(eventName, data) {
      if (eventName === "user_message" && data.title) {
        els.chatTitle.textContent = data.title;
      } else if (eventName === "step") {
        els.runStatus.textContent = `Step ${data.step} / ${data.max_steps}…`;
        if (liveBody && liveBody.querySelector(".thinking-indicator")) {
          liveBody.querySelector(".thinking-indicator span:last-child").textContent =
            `Thinking (step ${data.step}/${data.max_steps})…`;
        }
      } else if (eventName === "tool_call") {
        els.runStatus.textContent = `Running tool: ${data.name}…`;
        if (liveTrace) {
          liveTrace.hidden = false;
          const card = createToolCardElement({
            step: data.step,
            call_id: data.call_id,
            name: data.name,
            arguments: data.arguments,
            output: null,
            status: "running",
          });
          liveTrace.appendChild(card);
          if (data.call_id) {
            liveToolCards.set(String(data.call_id), card);
          }
          scrollToBottom();
        }
      } else if (eventName === "tool_result") {
        const card = liveToolCards.get(String(data.call_id || ""));
        if (card) {
          updateToolCardOutput(card, data.output);
        }
        els.runStatus.textContent = "Processing tool output…";
        scrollToBottom();
      } else if (eventName === "compaction") {
        if (liveCompactions) {
          liveCompactions.appendChild(createCompactionNoteElement(data));
          scrollToBottom();
        }
      } else if (eventName === "usage") {
        renderContextStats(data);
      } else if (eventName === "done") {
        if (liveBody) {
          liveBody.innerHTML = renderMarkdown(data.reply || "");
        }
        if (data.stats) {
          renderContextStats(data.stats);
        }
        scrollToBottom();
      } else if (eventName === "command") {
        els.runStatus.textContent = data.message || "";
      } else if (eventName === "error") {
        if (liveRow) {
          liveRow.className = "msg-row error";
          const roleEl = liveRow.querySelector(".msg-role");
          if (roleEl) roleEl.textContent = "Error";
          if (liveBody) {
            liveBody.className = "error-body";
            liveBody.textContent = data.error || "Unknown error.";
          }
        } else {
          els.emptyState.hidden = true;
          els.messagesList.appendChild(
            createMessageElement({ role: "error", content: data.error || "Unknown error." })
          );
        }
        if (data.stats) {
          renderContextStats(data.stats);
        }
        scrollToBottom();
      }
    }

    try {
      const response = await fetch(
        `/api/sessions/${encodeURIComponent(state.currentSessionId)}/stream`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: trimmed }),
        }
      );

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}));
        throw new Error(errData.error || `Request failed (${response.status})`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let boundary;
        while ((boundary = buffer.indexOf("\n\n")) !== -1) {
          const rawEvent = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          if (!rawEvent.trim() || rawEvent.startsWith(":")) {
            continue;
          }

          let eventName = "message";
          const dataLines = [];
          for (const line of rawEvent.split("\n")) {
            if (line.startsWith("event:")) {
              eventName = line.slice(6).trim();
            } else if (line.startsWith("data:")) {
              dataLines.push(line.slice(5).trimStart());
            }
          }
          if (!dataLines.length) continue;

          try {
            const parsed = JSON.parse(dataLines.join("\n"));
            handleSseEvent(eventName, parsed);
          } catch {
            // Ignore malformed SSE frames
          }
        }
      }

      // Sync canonical session state from server after stream finishes
      await selectSession(state.currentSessionId);
      await refreshSessionList();
    } catch (err) {
      handleSseEvent("error", { error: err.message });
    } finally {
      setStreaming(false, "");
      els.promptInput.focus();
    }
  }

  /* ---------------- Composer & Copy Delegation ---------------- */

  function autoResizeTextarea() {
    els.promptInput.style.height = "auto";
    els.promptInput.style.height = `${Math.min(els.promptInput.scrollHeight, 180)}px`;
  }

  els.promptInput.addEventListener("input", autoResizeTextarea);

  els.promptInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!state.isStreaming && els.promptInput.value.trim()) {
        sendMessage(els.promptInput.value);
      }
    }
  });

  els.chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    sendMessage(els.promptInput.value);
  });

  els.starterPrompts.addEventListener("click", (e) => {
    const btn = e.target.closest(".starter-chip");
    if (!btn) return;
    const prompt = btn.dataset.prompt;
    if (prompt) {
      sendMessage(prompt);
    }
  });

  els.messagesList.addEventListener("click", async (e) => {
    const copyBtn = e.target.closest(".copy-code-btn");
    if (!copyBtn) return;
    const codeEl = copyBtn.closest(".code-block-wrap")?.querySelector("pre code");
    if (!codeEl) return;
    try {
      await navigator.clipboard.writeText(codeEl.textContent || "");
      copyBtn.textContent = "Copied";
      setTimeout(() => {
        copyBtn.textContent = "Copy";
      }, 1500);
    } catch {
      copyBtn.textContent = "Failed";
    }
  });

  els.newChatBtn.addEventListener("click", () => {
    if (!state.isStreaming) {
      createNewSession();
      setSidebarOpen(false);
    }
  });

  els.settingsForm.addEventListener("submit", saveSettings);
  els.resetBtn.addEventListener("click", resetCurrentSession);
  els.compactBtn.addEventListener("click", compactCurrentSession);

  /* ---------------- Bootstrap ---------------- */

  async function init() {
    initTheme();
    try {
      state.config = await apiJson("/api/config");
      renderEnvStatus();
      await refreshSessionList();
      if (state.sessions.length > 0) {
        await selectSession(state.sessions[0].id);
      } else {
        await createNewSession();
      }
    } catch (err) {
      els.runStatus.textContent = `Initialization error: ${err.message}`;
    }
  }

  init();
})();
