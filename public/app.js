const state = {
  abortController: null,
  running: false,
  markdownRaw: "",
  markdownBlobUrl: null,
  draftBlobUrls: [],
  stepCards: {},
  geminiConfigured: false,
};

const els = {
  goalInput: document.getElementById("goalInput"),
  maxStepsInput: document.getElementById("maxStepsInput"),
  demoModeToggle: document.getElementById("demoModeToggle"),
  sessionApiKey: document.getElementById("sessionApiKey"),
  envStatusText: document.getElementById("envStatusText"),
  runBtn: document.getElementById("runBtn"),
  stopBtn: document.getElementById("stopBtn"),
  demoCards: document.getElementById("demoCards"),
  timelineContainer: document.getElementById("timelineContainer"),
  timelineEmpty: document.getElementById("timelineEmpty"),
  deliverableEmpty: document.getElementById("deliverableEmpty"),
  markdownPreview: document.getElementById("markdownPreview"),
  draftsSection: document.getElementById("draftsSection"),
  draftsList: document.getElementById("draftsList"),
  criticSummarySlot: document.getElementById("criticSummarySlot"),
  downloadMdBtn: document.getElementById("downloadMdBtn"),
  copyMdBtn: document.getElementById("copyMdBtn"),
  apiModeBadge: document.getElementById("apiModeBadge"),
  phaseBadge: document.getElementById("phaseBadge"),
  stepCounter: document.getElementById("stepCounter"),
};

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderMarkdown(md) {
  const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
  let html = "";
  let inList = false;
  let inTable = false;

  const closeList = () => {
    if (inList) {
      html += "</ul>";
      inList = false;
    }
  };
  const closeTable = () => {
    if (inTable) {
      html += "</tbody></table>";
      inTable = false;
    }
  };

  const formatInline = (text) => {
    let s = escapeHtml(text);
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/\*([^*]+)\*/g, "<em>$1</em>");
    return s;
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trimEnd();

    if (!line.trim()) {
      closeList();
      closeTable();
      continue;
    }

    // Markdown table
    if (line.trim().startsWith("|") && line.trim().endsWith("|")) {
      closeList();
      const cells = line.trim().slice(1, -1).split("|").map((c) => c.trim());
      if (cells.every((c) => /^[-:]+$/.test(c))) {
        continue;
      }
      if (!inTable) {
        inTable = true;
        html += "<table><thead><tr>" + cells.map((c) => `<th>${formatInline(c)}</th>`).join("") + "</tr></thead><tbody>";
      } else {
        html += "<tr>" + cells.map((c) => `<td>${formatInline(c)}</td>`).join("") + "</tr>";
      }
      continue;
    } else {
      closeTable();
    }

    if (line.startsWith("### ")) {
      closeList();
      html += `<h3>${formatInline(line.slice(4))}</h3>`;
    } else if (line.startsWith("## ")) {
      closeList();
      html += `<h2>${formatInline(line.slice(3))}</h2>`;
    } else if (line.startsWith("# ")) {
      closeList();
      html += `<h1>${formatInline(line.slice(2))}</h1>`;
    } else if (/^[-*]\s+/.test(line.trim())) {
      if (!inList) {
        html += "<ul>";
        inList = true;
      }
      let item = line.trim().replace(/^[-*]\s+/, "");
      item = item.replace(/^\[ \]\s*/, "☐ ").replace(/^\[x\]\s*/i, "☑ ");
      html += `<li>${formatInline(item)}</li>`;
    } else if (/^\d+\.\s+/.test(line.trim())) {
      if (!inList) {
        html += "<ul>";
        inList = true;
      }
      html += `<li>${formatInline(line.trim())}</li>`;
    } else {
      closeList();
      html += `<p>${formatInline(line)}</p>`;
    }
  }
  closeList();
  closeTable();
  return html;
}

async function loadBootstrap() {
  try {
    const [healthRes, demosRes] = await Promise.all([fetch("/api/health"), fetch("/api/demos")]);
    const health = await healthRes.json();
    const demosData = await demosRes.json();

    state.geminiConfigured = Boolean(health.gemini_key_configured);
    if (state.geminiConfigured) {
      els.apiModeBadge.textContent = `Gemini Live (${health.model})`;
      els.apiModeBadge.className = "pill pill-live";
      els.envStatusText.textContent = `.env GEMINI_API_KEY detected (${health.model}).`;
      els.demoModeToggle.checked = false;
    } else {
      els.apiModeBadge.textContent = "Demo Mode Ready (No .env key)";
      els.apiModeBadge.className = "pill pill-demo";
      els.envStatusText.textContent = "No GEMINI_API_KEY in .env. Demo Mode is pre-selected, or paste a key below.";
      els.demoModeToggle.checked = true;
    }

    renderDemos(demosData.demos || []);
  } catch (err) {
    els.apiModeBadge.textContent = "Backend Unreachable";
    els.apiModeBadge.className = "pill pill-error";
  }
}

function renderDemos(demos) {
  els.demoCards.innerHTML = "";
  for (const d of demos) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "demo-card";
    btn.innerHTML = `
      <span class="demo-badge">${escapeHtml(d.badge)}</span>
      <div class="demo-title">${escapeHtml(d.title)}</div>
      <div class="demo-highlights">${(d.highlights || []).map(escapeHtml).join(" · ")}</div>
    `;
    btn.addEventListener("click", () => {
      els.goalInput.value = d.goal;
      els.goalInput.focus();
    });
    els.demoCards.appendChild(btn);
  }
}

function setRunningUI(isRunning) {
  state.running = isRunning;
  els.runBtn.disabled = isRunning;
  els.stopBtn.disabled = !isRunning;
  if (!isRunning) {
    state.abortController = null;
  }
}

function resetWorkspace() {
  if (state.markdownBlobUrl) {
    URL.revokeObjectURL(state.markdownBlobUrl);
    state.markdownBlobUrl = null;
  }
  for (const url of state.draftBlobUrls) {
    URL.revokeObjectURL(url);
  }
  state.draftBlobUrls = [];
  state.stepCards = {};
  state.markdownRaw = "";
  els.timelineContainer.innerHTML = "";
  els.markdownPreview.innerHTML = "";
  els.markdownPreview.classList.add("hidden");
  els.deliverableEmpty.classList.remove("hidden");
  els.draftsList.innerHTML = "";
  els.draftsSection.classList.add("hidden");
  els.criticSummarySlot.innerHTML = "";
  els.downloadMdBtn.classList.add("disabled");
  els.downloadMdBtn.setAttribute("href", "#");
  els.copyMdBtn.disabled = true;
  els.stepCounter.textContent = `Step 0 / ${els.maxStepsInput.value}`;
}

function getOrCreateStepCard(step) {
  if (state.stepCards[step]) return state.stepCards[step];
  const card = document.createElement("div");
  card.className = "t-card t-step";
  card.innerHTML = `
    <div class="t-head">
      <span class="role-tag role-executor">Executor · Step ${step}</span>
      <span class="badge-subtle" data-slot="step-status">Running...</span>
    </div>
    <div data-slot="body"></div>
  `;
  els.timelineContainer.appendChild(card);
  state.stepCards[step] = card;
  scrollTimeline();
  return card;
}

function appendSubblock(card, label, innerHtml) {
  const body = card.querySelector('[data-slot="body"]');
  const block = document.createElement("div");
  block.className = "t-subblock";
  block.innerHTML = `<div class="t-label">${escapeHtml(label)}</div>${innerHtml}`;
  body.appendChild(block);
  scrollTimeline();
}

function scrollTimeline() {
  if (els.timelineContainer.scrollHeight > els.timelineContainer.clientHeight + 4) {
    els.timelineContainer.scrollTop = els.timelineContainer.scrollHeight - els.timelineContainer.clientHeight;
  }
}

function finalizePendingStepStatuses(label) {
  for (const card of Object.values(state.stepCards)) {
    const statusSlot = card.querySelector('[data-slot="step-status"]');
    if (statusSlot && statusSlot.textContent === "Running...") {
      statusSlot.textContent = label;
    }
  }
}

function renderPlanCard(payload) {
  const plan = payload.plan || {};
  const rev = payload.revision || 1;
  const card = document.createElement("div");
  card.className = "t-card t-plan";
  const stepsHtml = (plan.steps || []).map((s) => `<li>${escapeHtml(s)}</li>`).join("");
  const constraintsHtml = (plan.constraints || []).map((c) => `<span class="tool-chip">${escapeHtml(c)}</span>`).join(" ");
  card.innerHTML = `
    <div class="t-head">
      <span class="role-tag role-planner">Planner · Plan v${rev}</span>
      <span class="badge-subtle">${rev > 1 ? "Re-planned" : "Initial Plan"}</span>
    </div>
    <div><strong>${escapeHtml(plan.summary || "Execution Plan")}</strong></div>
    ${constraintsHtml ? `<div class="tool-chips" style="margin-top:8px;">${constraintsHtml}</div>` : ""}
    <ol class="plan-steps">${stepsHtml}</ol>
  `;
  els.timelineContainer.appendChild(card);
  scrollTimeline();
}

function renderAdaptationCard(payload) {
  const card = document.createElement("div");
  card.className = "t-card t-adapt";
  card.innerHTML = `
    <div class="t-head">
      <span class="role-tag role-adapt">Adaptation · Step ${payload.step || "?"}</span>
      <span class="badge-subtle">Triggering Planner Re-plan</span>
    </div>
    <div>${escapeHtml(payload.reason || "Constraint violation or tool failure detected.")}</div>
  `;
  els.timelineContainer.appendChild(card);
  scrollTimeline();
}

function renderCriticCard(payload) {
  const review = payload.review || {};
  const approved = Boolean(review.approved);
  const card = document.createElement("div");
  card.className = "t-card t-critic";
  const issues = (review.issues || []).map((i) => `<li>${escapeHtml(i)}</li>`).join("");
  card.innerHTML = `
    <div class="t-head">
      <span class="role-tag role-critic">Critic Review</span>
      <span class="pill ${approved ? "pill-live" : "pill-error"}">${approved ? "Approved" : "Needs Revision"} · ${review.score ?? "-"}/100</span>
    </div>
    <div>${escapeHtml(review.summary || "")}</div>
    ${issues ? `<ul class="plan-steps">${issues}</ul>` : ""}
  `;
  els.timelineContainer.appendChild(card);
  scrollTimeline();

  els.criticSummarySlot.innerHTML = `
    <div class="critic-banner">
      <strong>Critic Verdict:</strong> ${approved ? "Approved" : "Reviewed"} (${review.score ?? "-"}/100) — ${escapeHtml(review.summary || "")}
    </div>
  `;
}

function renderErrorCard(payload) {
  const card = document.createElement("div");
  card.className = "t-card t-error";
  const isMissingKey = payload.code === "MISSING_API_KEY";
  card.innerHTML = `
    <div class="t-head">
      <span class="role-tag role-error">Error${payload.code ? ` · ${escapeHtml(payload.code)}` : ""}</span>
    </div>
    <div>${escapeHtml(payload.message || "Unknown error occurred.")}</div>
    ${isMissingKey ? `<div style="margin-top:10px;"><button type="button" class="btn btn-accent btn-sm" id="retryDemoBtn">Run with Demo Mode instead</button></div>` : ""}
  `;
  els.timelineContainer.appendChild(card);
  scrollTimeline();

  const retryBtn = card.querySelector("#retryDemoBtn");
  if (retryBtn) {
    retryBtn.addEventListener("click", () => {
      els.demoModeToggle.checked = true;
      startRun();
    });
  }
}

function renderDeliverable(data) {
  state.markdownRaw = data.markdown || "";
  els.deliverableEmpty.classList.add("hidden");
  els.markdownPreview.classList.remove("hidden");
  els.markdownPreview.innerHTML = renderMarkdown(state.markdownRaw);
  if (state.markdownRaw) {
    if (state.markdownBlobUrl) URL.revokeObjectURL(state.markdownBlobUrl);
    state.markdownBlobUrl = URL.createObjectURL(new Blob([state.markdownRaw], { type: "text/markdown;charset=utf-8" }));
    els.downloadMdBtn.href = state.markdownBlobUrl;
    els.downloadMdBtn.setAttribute("download", data.filename || "deliverable.md");
    els.downloadMdBtn.classList.remove("disabled");
  } else if (data.download_url) {
    els.downloadMdBtn.href = data.download_url;
    els.downloadMdBtn.setAttribute("download", data.filename || "deliverable.md");
    els.downloadMdBtn.classList.remove("disabled");
  }
  els.copyMdBtn.disabled = !state.markdownRaw;
}

function renderDraft(draft) {
  els.draftsSection.classList.remove("hidden");
  const card = document.createElement("div");
  card.className = "draft-card";
  const kindLabel = draft.kind === "calendar" ? "Calendar Invite (.ics)" : "Email Draft (.eml)";
  const meta = draft.kind === "calendar"
    ? `${draft.start_datetime || ""} → ${draft.end_datetime || ""} · ${draft.location || ""}`
    : `To: ${draft.to || ""}`;
  let downloadHref = draft.download_url || "#";
  if (draft.file_content) {
    const mime = draft.kind === "calendar" ? "text/calendar;charset=utf-8" : "message/rfc822;charset=utf-8";
    downloadHref = URL.createObjectURL(new Blob([draft.file_content], { type: mime }));
    state.draftBlobUrls.push(downloadHref);
  }
  card.innerHTML = `
    <div class="draft-card-head">
      <span class="demo-badge">${escapeHtml(kindLabel)}</span>
      <a class="btn btn-ghost btn-sm" href="${escapeHtml(downloadHref)}" download="${escapeHtml(draft.filename || "draft")}">Download</a>
    </div>
    <div><strong>${escapeHtml(draft.subject || "")}</strong></div>
    <div class="draft-meta">${escapeHtml(meta)}</div>
    <div class="draft-body">${escapeHtml(draft.body || "")}</div>
  `;
  els.draftsList.appendChild(card);
}

function handleSSEEvent(eventName, d) {
  if (eventName === "status") {
    els.phaseBadge.textContent = d.phase || "Running";
    els.phaseBadge.className = "pill pill-running";
    if (d.mode === "demo") {
      els.apiModeBadge.textContent = "Demo Mode Active";
      els.apiModeBadge.className = "pill pill-demo";
    } else if (d.mode && d.mode.startsWith("gemini:")) {
      els.apiModeBadge.textContent = `Gemini Live (${d.mode.slice(7)})`;
      els.apiModeBadge.className = "pill pill-live";
    }
    return;
  }
  if (eventName === "plan") {
    renderPlanCard(d);
    return;
  }
  if (eventName === "step_start") {
    els.stepCounter.textContent = `Step ${d.step} / ${d.max_steps}`;
    getOrCreateStepCard(d.step);
    return;
  }
  if (eventName === "thought") {
    const card = getOrCreateStepCard(d.step);
    appendSubblock(card, "Thought", `<div>${escapeHtml(d.thought)}</div>`);
    return;
  }
  if (eventName === "tool_call") {
    const card = getOrCreateStepCard(d.step);
    appendSubblock(
      card,
      `Act · Tool: ${d.tool}`,
      `<pre class="code-block">${escapeHtml(JSON.stringify(d.args || {}, null, 2))}</pre>`
    );
    return;
  }
  if (eventName === "observation") {
    const card = getOrCreateStepCard(d.step);
    const obs = d.observation || {};
    const ok = Boolean(obs.ok);
    const summary = ok ? obs.summary || "Success" : obs.error || "Tool failed";
    const badge = `<span class="${ok ? "obs-ok" : "obs-fail"}">${ok ? "✓ OK" : "✕ Failed"}</span> — ${escapeHtml(summary)}`;
    const extra = obs.data ? `<details style="margin-top:4px;"><summary style="cursor:pointer;color:var(--muted);font-size:0.75rem;">Inspect raw observation</summary><pre class="code-block">${escapeHtml(JSON.stringify(obs.data, null, 2))}</pre></details>` : "";
    appendSubblock(card, "Observe", `<div>${badge}</div>${extra}`);
    const statusSlot = card.querySelector('[data-slot="step-status"]');
    if (statusSlot) statusSlot.textContent = ok ? "Observed" : "Tool Error";
    return;
  }
  if (eventName === "reflection") {
    const card = getOrCreateStepCard(d.step);
    const ref = d.reflection || {};
    appendSubblock(card, "Reflect", `<div>${escapeHtml(ref.reflection || "")}</div>`);
    return;
  }
  if (eventName === "adaptation") {
    renderAdaptationCard(d);
    return;
  }
  if (eventName === "critic") {
    finalizePendingStepStatuses("Sent to Critic");
    renderCriticCard(d);
    return;
  }
  if (eventName === "deliverable") {
    renderDeliverable(d);
    return;
  }
  if (eventName === "draft") {
    renderDraft(d);
    return;
  }
  if (eventName === "error") {
    finalizePendingStepStatuses("Stopped");
    renderErrorCard(d);
    els.phaseBadge.textContent = "Error";
    els.phaseBadge.className = "pill pill-error";
    setRunningUI(false);
    return;
  }
  if (eventName === "done") {
    finalizePendingStepStatuses("Completed");
    if (d.deliverable) renderDeliverable(d.deliverable);
    els.phaseBadge.textContent = d.approved ? "Completed ✓" : "Finished";
    els.phaseBadge.className = "pill pill-live";
    setRunningUI(false);
  }
}

async function startRun() {
  const goal = els.goalInput.value.trim();
  if (goal.length < 3) {
    els.goalInput.focus();
    return;
  }

  resetWorkspace();
  const controller = new AbortController();
  state.abortController = controller;
  setRunningUI(true);
  els.phaseBadge.textContent = "Starting...";
  els.phaseBadge.className = "pill pill-running";

  try {
    const res = await fetch("/api/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({
        goal,
        max_steps: Number(els.maxStepsInput.value || 10),
        demo_mode: els.demoModeToggle.checked,
        api_key: els.sessionApiKey.value.trim() || null,
      }),
    });
    if (!res.ok || !res.body) {
      const errBody = await res.json().catch(() => ({}));
      throw new Error(errBody.detail || `Failed to start stream (${res.status})`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");

      let sepIdx;
      while ((sepIdx = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, sepIdx);
        buffer = buffer.slice(sepIdx + 2);
        if (!frame.trim() || frame.startsWith(":")) continue;

        let eventName = "message";
        const dataLines = [];
        for (const line of frame.split("\n")) {
          if (line.startsWith("event:")) {
            eventName = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            dataLines.push(line.slice(5).trim());
          }
        }
        if (dataLines.length > 0) {
          const payload = JSON.parse(dataLines.join("\n"));
          handleSSEEvent(eventName, payload);
        }
      }
    }
  } catch (err) {
    if (err.name === "AbortError") {
      finalizePendingStepStatuses("Stopped");
      els.phaseBadge.textContent = "Stopped";
      els.phaseBadge.className = "pill pill-error";
    } else {
      finalizePendingStepStatuses("Failed");
      renderErrorCard({ message: err.message });
      els.phaseBadge.textContent = "Failed";
      els.phaseBadge.className = "pill pill-error";
    }
  } finally {
    setRunningUI(false);
  }
}

els.runBtn.addEventListener("click", startRun);

els.stopBtn.addEventListener("click", () => {
  if (state.abortController) {
    state.abortController.abort();
  }
});

els.copyMdBtn.addEventListener("click", async () => {
  if (!state.markdownRaw) return;
  await navigator.clipboard.writeText(state.markdownRaw);
  els.copyMdBtn.textContent = "Copied!";
  setTimeout(() => { els.copyMdBtn.textContent = "Copy MD"; }, 1400);
});

loadBootstrap();
