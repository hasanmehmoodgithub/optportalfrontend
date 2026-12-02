(() => {
  const storage = {
    get(key, fallback = "") {
      try {
        return localStorage.getItem(key) ?? fallback;
      } catch {
        return fallback;
      }
    },
    set(key, value) {
      try {
        localStorage.setItem(key, value);
      } catch {
        /* ignore */
      }
    },
  };

  const PIPE_STEPS = ["extract", "candidates", "match", "verdict"];
  const PIPE_COPY = {
    extract: ["Checking…", "Extracting query only"],
    candidates: ["Checking…", "DB partial match"],
    match: ["Checking…", "Image match on partial hits"],
    verdict: ["Checking…", "Finalizing"],
  };

  const els = {
    settings: document.getElementById("settings"),
    settingsToggle: document.getElementById("settings-toggle"),
    apiBase: document.getElementById("api-base"),
    apiToken: document.getElementById("api-token"),
    upstreamApiKey: document.getElementById("upstream-api-key"),
    saveKeys: document.getElementById("save-keys"),
    settingsStatus: document.getElementById("settings-status"),
    toastHost: document.getElementById("toast-host"),
    tabs: [...document.querySelectorAll(".tab")],
    panels: {
      check: document.getElementById("panel-check"),
      documents: document.getElementById("panel-documents"),
      flagged: document.getElementById("panel-flagged"),
      history: document.getElementById("panel-history"),
    },
    form: document.getElementById("check-form"),
    fileInput: document.getElementById("file-input"),
    browseBtn: document.getElementById("browse-btn"),
    checkBtn: document.getElementById("check-btn"),
    checkBtnLabel: document.getElementById("check-btn-label"),
    fileChip: document.getElementById("file-chip"),
    fileNameText: document.getElementById("file-name-text"),
    fileSizeText: document.getElementById("file-size-text"),
    clearFile: document.getElementById("clear-file"),
    dropTitle: document.getElementById("drop-title"),
    dropSub: document.getElementById("drop-sub"),
    checkOverlay: document.getElementById("check-overlay"),
    checkOverlayTitle: document.getElementById("check-overlay-title"),
    checkOverlaySub: document.getElementById("check-overlay-sub"),
    progressFill: document.getElementById("progress-fill"),
    progressLabel: document.getElementById("progress-label"),
    pipeline: document.getElementById("pipeline"),
    checkBanner: document.getElementById("check-banner"),
    statsStrip: document.getElementById("stats-strip"),
    result: document.getElementById("result"),
    verdictLabel: document.getElementById("verdict-label"),
    resultMeta: document.getElementById("result-meta"),
    resultTableBody: document.getElementById("result-table-body"),
    extractedFields: document.getElementById("extracted-fields"),
    bestMatch: document.getElementById("best-match"),
    matchesList: document.getElementById("matches-list"),
    docsSearch: document.getElementById("docs-search"),
    docsSearchBtn: document.getElementById("docs-search-btn"),
    docsQ: document.getElementById("docs-q"),
    docsList: document.getElementById("docs-list"),
    docsStatus: document.getElementById("docs-status"),
    docsPrev: document.getElementById("docs-prev"),
    docsNext: document.getElementById("docs-next"),
    historyList: document.getElementById("history-list"),
    historyStatus: document.getElementById("history-status"),
    refreshHistory: document.getElementById("refresh-history"),
    flaggedSearch: document.getElementById("flagged-search"),
    flaggedSearchBtn: document.getElementById("flagged-search-btn"),
    flaggedQ: document.getElementById("flagged-q"),
    flaggedList: document.getElementById("flagged-list"),
    flaggedStatus: document.getElementById("flagged-status"),
    dialog: document.getElementById("doc-dialog"),
    dialogTitle: document.getElementById("dialog-title"),
    dialogBody: document.getElementById("dialog-body"),
  };

  let selectedFile = null;
  let pipeTimer = null;
  let progressTimer = null;
  let progressValue = 8;
  const objectUrls = new Set();
  const DOCS_PAGE_SIZE = 50;
  let docsOffset = 0;
  let docsTotal = 0;
  let docsQuery = "";

  els.apiBase.value = storage.get("medbills.apiBase", "");
  els.apiToken.value = storage.get("medbills.apiToken", "");

  function apiBase() {
    return els.apiBase.value.trim().replace(/\/$/, "");
  }

  function authHeaders(extra = {}) {
    const headers = { ...extra };
    const token = els.apiToken.value.trim();
    if (token) headers.Authorization = `Bearer ${token}`;
    return headers;
  }

  async function api(path, options = {}) {
    const response = await fetch(`${apiBase()}${path}`, {
      ...options,
      headers: authHeaders(options.headers || {}),
    });
    if (!response.ok) {
      let detail = response.statusText;
      try {
        const body = await response.json();
        detail = body.detail || JSON.stringify(body);
      } catch {
        try {
          detail = await response.text();
        } catch {
          /* keep statusText */
        }
      }
      throw new Error(typeof detail === "string" ? detail : `${response.status}: ${detail}`);
    }
    const type = response.headers.get("content-type") || "";
    if (type.includes("application/json")) return response.json();
    return response;
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function toast(message, kind = "info") {
    const node = document.createElement("div");
    node.className = `toast ${kind}`;
    node.textContent = message;
    els.toastHost.appendChild(node);
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transform = "translateY(-6px)";
      node.style.transition = "opacity 0.2s ease, transform 0.2s ease";
      setTimeout(() => node.remove(), 220);
    }, 4200);
  }

  function setButtonLoading(button, loading, labelWhenLoading) {
    if (!button) return;
    button.classList.toggle("is-loading", loading);
    button.disabled = loading || button.dataset.forceDisabled === "1";
    const label = button.querySelector(".btn-label");
    if (!label) return;
    if (loading) {
      if (!label.dataset.originalText) {
        label.dataset.originalText = label.textContent || "Run check";
      }
      if (labelWhenLoading) label.textContent = labelWhenLoading;
    } else if (label.dataset.originalText) {
      label.textContent = label.dataset.originalText;
      delete label.dataset.originalText;
    }
  }

  function setProgress(value) {
    progressValue = Math.max(0, Math.min(99, Math.round(value)));
    if (els.progressFill) els.progressFill.style.width = `${progressValue}%`;
    if (els.progressLabel) els.progressLabel.textContent = `${progressValue}%`;
  }

  function startProgress() {
    setProgress(9);
    clearInterval(progressTimer);
    progressTimer = setInterval(() => {
      if (progressValue >= 92) return;
      const bump = progressValue < 40 ? 3 : progressValue < 70 ? 2 : 1;
      setProgress(progressValue + bump);
    }, 450);
  }

  function stopProgress(finalValue = 100) {
    clearInterval(progressTimer);
    progressTimer = null;
    setProgress(finalValue);
  }

  function setCheckingUI(active, step = "extract") {
    els.form.classList.toggle("is-busy", active);
    els.checkOverlay.hidden = !active;
    if (active) {
      const copy = PIPE_COPY[step] || PIPE_COPY.extract;
      els.checkOverlayTitle.textContent = copy[0];
      els.checkOverlaySub.textContent = copy[1];
      els.pipeline.hidden = false;
      startProgress();
      els.pipeline.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } else {
      stopProgress(progressValue);
    }
  }

  function setBanner(message, kind = "info") {
    if (!message) {
      els.checkBanner.hidden = true;
      els.checkBanner.textContent = "";
      els.checkBanner.className = "banner";
      return;
    }
    els.checkBanner.hidden = false;
    els.checkBanner.textContent = message;
    els.checkBanner.className = `banner ${kind}`;
  }

  function rememberUrl(url) {
    if (url && url.startsWith("blob:")) objectUrls.add(url);
    return url;
  }

  function revokeUrls() {
    objectUrls.forEach((url) => URL.revokeObjectURL(url));
    objectUrls.clear();
  }

  async function mediaSrc(path) {
    const url = path.startsWith("http") ? path : `${apiBase()}${path}`;
    const token = els.apiToken.value.trim();
    if (!token) return url;
    const response = await fetch(url, { headers: authHeaders() });
    if (!response.ok) throw new Error(`Could not load file (${response.status})`);
    return rememberUrl(URL.createObjectURL(await response.blob()));
  }

  function verdictCopy(verdict) {
    return (
      {
        duplicate: "Duplicate found",
        no_match: "No duplicate",
        no_candidates: "No candidates",
        insufficient_fields: "Insufficient fields",
        extract_failed: "Extraction failed",
        match_failed: "Image match failed",
      }[verdict] || verdict || "Unknown"
    );
  }

  function verdictKind(verdict) {
    if (verdict === "duplicate") return "error";
    if (verdict === "no_match" || verdict === "no_candidates") return "success";
    return "warn";
  }

  function skeletonList(count = 4, cols = 7) {
    return Array.from(
      { length: count },
      () => `<tr class="skeleton-tr"><td colspan="${cols}">&nbsp;</td></tr>`
    ).join("");
  }

  function emptyState(title, body) {
    return `<div class="empty-state"><strong>${escapeHtml(title)}</strong>${escapeHtml(body)}</div>`;
  }

  function emptyTableRow(cols, message) {
    return `<tr><td colspan="${cols}" class="table-empty">${escapeHtml(message)}</td></tr>`;
  }

  function actionViewButton(docId) {
    if (docId == null) return "—";
    return `<button type="button" class="table-action" data-doc-id="${escapeHtml(docId)}" title="View">👁</button>`;
  }

  function formatDate(value) {
    return value || "—";
  }

  function resetPipeline() {
    clearInterval(pipeTimer);
    pipeTimer = null;
    els.pipeline.hidden = true;
    els.pipeline.querySelectorAll(".pipe-step").forEach((step) => {
      step.classList.remove("is-active", "is-done", "is-error");
    });
  }

  function setPipelineStep(activeName, { error = false, doneAll = false } = {}) {
    els.pipeline.hidden = false;
    const activeIndex = PIPE_STEPS.indexOf(activeName);
    els.pipeline.querySelectorAll(".pipe-step").forEach((step) => {
      const name = step.dataset.step;
      const index = PIPE_STEPS.indexOf(name);
      step.classList.remove("is-active", "is-done", "is-error");
      if (doneAll) {
        step.classList.add("is-done");
        return;
      }
      if (error && index === activeIndex) {
        step.classList.add("is-error");
        return;
      }
      if (index < activeIndex) step.classList.add("is-done");
      if (index === activeIndex) step.classList.add("is-active");
    });
    if (!error && !doneAll && PIPE_COPY[activeName]) {
      els.checkOverlayTitle.textContent = PIPE_COPY[activeName][0];
      els.checkOverlaySub.textContent = PIPE_COPY[activeName][1];
      setBanner(PIPE_COPY[activeName][1], "info");
    }
  }

  function startPipelineAnimation() {
    let index = 0;
    setPipelineStep(PIPE_STEPS[index]);
    clearInterval(pipeTimer);
    pipeTimer = setInterval(() => {
      if (index < PIPE_STEPS.length - 2) {
        index += 1;
        setPipelineStep(PIPE_STEPS[index]);
      }
    }, 1600);
  }

  function finishPipeline(verdict) {
    clearInterval(pipeTimer);
    pipeTimer = null;
    if (verdict === "extract_failed") {
      setPipelineStep("extract", { error: true });
      return;
    }
    if (verdict === "match_failed") {
      setPipelineStep("match", { error: true });
      return;
    }
    if (verdict === "insufficient_fields" || verdict === "no_candidates") {
      setPipelineStep("candidates");
      els.pipeline.querySelector('[data-step="extract"]').classList.add("is-done");
      els.pipeline.querySelector('[data-step="candidates"]').classList.add("is-done");
      els.pipeline.querySelector('[data-step="match"]').classList.remove("is-active");
      els.pipeline.querySelector('[data-step="verdict"]').classList.add("is-done");
      return;
    }
    setPipelineStep("verdict", { doneAll: true });
  }

  function claimRow({
    date,
    type,
    patient,
    doctor,
    institute,
    confidence,
    docId,
    rowClass = "",
  }) {
    return `
      <tr class="${escapeHtml(rowClass)}">
        <td>${escapeHtml(formatDate(date))}</td>
        <td>${escapeHtml(type || "—")}</td>
        <td>${escapeHtml(patient || "—")}</td>
        <td>${escapeHtml(doctor || "—")}</td>
        <td>${escapeHtml(institute || "—")}</td>
        <td>${escapeHtml(confidence ?? "—")}</td>
        <td class="action-cell">${actionViewButton(docId)}</td>
      </tr>
    `;
  }

  async function showResult(payload) {
    revokeUrls();
    els.result.hidden = false;
    els.verdictLabel.textContent = verdictCopy(payload.verdict);
    els.verdictLabel.className = `verdict ${payload.verdict || ""}`;
    const parts = [
      payload.check_id != null ? `Check #${payload.check_id}` : null,
      payload.candidates_considered != null ? `${payload.candidates_considered} candidates` : null,
      payload.stored_doc_id != null ? `Stored as #${payload.stored_doc_id}` : null,
    ].filter(Boolean);
    els.resultMeta.textContent = parts.join(" · ");

    const rows = [];
    const extracted = payload.extracted || {};
    rows.push(
      claimRow({
        date: extracted.date_raw || extracted.date_iso,
        type: extracted.doc_type,
        patient: extracted.patient,
        doctor: extracted.doctor,
        institute: extracted.institute,
        confidence: "Query",
        docId: payload.stored_doc_id,
        rowClass: "is-query",
      })
    );

    const matches = payload.matches || [];
    if (matches.length) {
      for (const hit of matches) {
        const doc = hit.doc || {};
        const conf =
          hit.confidence == null ? "—" : Number(hit.confidence).toFixed(3);
        rows.push(
          claimRow({
            date: doc.date_raw || doc.date_iso,
            type: doc.doc_type,
            patient: doc.patient,
            doctor: doc.doctor,
            institute: doc.institute,
            confidence: conf,
            docId: hit.doc_id,
            rowClass: payload.best && hit.doc_id === payload.best.doc_id ? "is-best" : "",
          })
        );
      }
    } else if (!payload.extracted) {
      els.resultTableBody.innerHTML = emptyTableRow(7, "No result rows");
      return;
    }

    els.resultTableBody.innerHTML = rows.join("");
  }

  async function loadSettingsStatus() {
    try {
      const status = await api("/settings");
      if (!status.extract_key_configured) {
        els.settings.hidden = false;
        els.settingsStatus.textContent =
          "Extract API key missing — paste the X-API-Key and click Save.";
        els.settingsStatus.classList.add("error");
        setBanner("Extract API key not configured. Open settings, save the key, then retry.", "error");
      } else {
        els.settingsStatus.textContent = "Extract / match API key is configured on the server.";
        els.settingsStatus.classList.remove("error");
      }
    } catch (err) {
      setBanner(err.message, "error");
    }
  }

  async function loadStats() {
    els.statsStrip.innerHTML = `
      <div class="stat-card skeleton-block">…</div>
      <div class="stat-card skeleton-block">…</div>
      <div class="stat-card skeleton-block">…</div>
    `;
    try {
      const stats = await api("/stats");
      els.statsStrip.innerHTML = `
        <div class="stat-card">
          <span class="label">Documents</span>
          <strong>${stats.documents_ok ?? 0}</strong>
        </div>
        <div class="stat-card">
          <span class="label">Checks</span>
          <strong>${stats.checks_total ?? 0}</strong>
        </div>
        <div class="stat-card">
          <span class="label">Flagged</span>
          <strong>${stats.flagged_total ?? 0}</strong>
        </div>
      `;
    } catch (err) {
      els.statsStrip.innerHTML = `<div class="stat-card"><span class="label">Error</span><strong style="color:var(--accent);font-size:0.95rem">${escapeHtml(err.message)}</strong></div>`;
    }
  }

  async function openDocument(docId) {
    els.dialogTitle.textContent = `Document #${docId}`;
    els.dialogBody.innerHTML = `
      <div class="dialog-loading">
        <div class="skeleton-row"></div>
        <div class="skeleton-row"></div>
      </div>
    `;
    els.dialog.showModal();
    try {
      const doc = await api(`/documents/${docId}`);
      let media = `<div class="empty-state"><strong>Preview unavailable</strong>File could not be loaded.</div>`;
      try {
        const src = await mediaSrc(`/documents/${docId}/file`);
        const lower = (doc.filename || "").toLowerCase();
        media = lower.endsWith(".pdf")
          ? `<embed src="${src}" type="application/pdf" height="480">`
          : `<img src="${src}" alt="${escapeHtml(doc.filename || "document")}">`;
      } catch {
        /* keep placeholder */
      }
      els.dialogBody.innerHTML = `
        ${media}
        <dl class="fields" style="margin-top:14px">
          <dt>File</dt><dd>${escapeHtml(doc.filename)}</dd>
          <dt>Type</dt><dd>${escapeHtml(doc.doc_type ?? "—")}</dd>
          <dt>Date</dt><dd>${escapeHtml(doc.date_raw || doc.date_iso || "—")}</dd>
          <dt>Doctor</dt><dd>${escapeHtml(doc.doctor ?? "—")}</dd>
          <dt>Patient</dt><dd>${escapeHtml(doc.patient ?? "—")}</dd>
          <dt>Institute</dt><dd>${escapeHtml(doc.institute ?? "—")}</dd>
          <dt>Location</dt><dd>${escapeHtml(doc.location ?? "—")}</dd>
          <dt>Status</dt><dd><span class="pill ${doc.status === "ok" ? "ok" : "error"}">${escapeHtml(doc.status)}</span></dd>
        </dl>
      `;
    } catch (err) {
      els.dialogBody.innerHTML = emptyState("Could not open document", err.message);
      toast(err.message, "error");
    }
  }

  function updateDocsPager() {
    const hasPrev = docsOffset > 0;
    const hasNext = docsOffset + DOCS_PAGE_SIZE < docsTotal;
    els.docsPrev.disabled = !hasPrev;
    els.docsNext.disabled = !hasNext;
    if (!docsTotal) {
      els.docsStatus.textContent = docsQuery ? "No matches" : "No documents yet";
      return;
    }
    const from = docsOffset + 1;
    const to = Math.min(docsOffset + DOCS_PAGE_SIZE, docsTotal);
    const page = Math.floor(docsOffset / DOCS_PAGE_SIZE) + 1;
    const pages = Math.max(1, Math.ceil(docsTotal / DOCS_PAGE_SIZE));
    els.docsStatus.textContent = `${from}–${to} of ${docsTotal} · page ${page}/${pages}`;
  }

  async function loadDocuments(q = docsQuery, offset = docsOffset) {
    docsQuery = q;
    docsOffset = Math.max(0, offset);
    setButtonLoading(els.docsSearchBtn, true);
    els.docsStatus.textContent = "Loading documents…";
    els.docsPrev.disabled = true;
    els.docsNext.disabled = true;
    els.docsList.innerHTML = skeletonList(5);
    try {
      const params = new URLSearchParams({
        limit: String(DOCS_PAGE_SIZE),
        offset: String(docsOffset),
      });
      if (docsQuery) params.set("q", docsQuery);
      const data = await api(`/documents?${params}`);
      const items = data.items || [];
      docsTotal = Number(data.total ?? items.length);
      if (docsOffset > 0 && !items.length && docsTotal > 0) {
        docsOffset = Math.max(0, (Math.ceil(docsTotal / DOCS_PAGE_SIZE) - 1) * DOCS_PAGE_SIZE);
        return loadDocuments(docsQuery, docsOffset);
      }
      if (!items.length) {
        els.docsList.innerHTML = emptyTableRow(
          7,
          docsQuery ? "No matches" : "No documents yet"
        );
      } else {
        els.docsList.innerHTML = items
          .map(
            (doc) => `
            <tr>
              <td>${escapeHtml(formatDate(doc.date_raw || doc.date_iso))}</td>
              <td>${escapeHtml(doc.doc_type || "—")}</td>
              <td>${escapeHtml(doc.patient || "—")}</td>
              <td>${escapeHtml(doc.doctor || "—")}</td>
              <td>${escapeHtml(doc.institute || "—")}</td>
              <td><span class="pill ${doc.status === "ok" ? "ok" : "error"}">${escapeHtml(doc.status)}</span></td>
              <td class="action-cell">${actionViewButton(doc.id)}</td>
            </tr>
          `
          )
          .join("");
      }
      updateDocsPager();
    } catch (err) {
      els.docsList.innerHTML = emptyTableRow(7, err.message);
      els.docsStatus.textContent = err.message;
      els.docsStatus.classList.add("error");
      toast(err.message, "error");
    } finally {
      setButtonLoading(els.docsSearchBtn, false);
      els.docsStatus.classList.remove("error");
    }
  }

  async function loadHistory() {
    setButtonLoading(els.refreshHistory, true);
    els.historyStatus.textContent = "Loading history…";
    els.historyList.innerHTML = skeletonList(5);
    try {
      const data = await api("/checks?limit=50");
      const items = data.items || [];
      if (!items.length) {
        els.historyList.innerHTML = emptyTableRow(6, "No checks yet");
      } else {
        els.historyList.innerHTML = items
          .map((row) => {
            const conf =
              row.best_confidence == null ? "—" : Number(row.best_confidence).toFixed(3);
            const file = (row.query_path || "").split("/").pop() || row.query_path || "—";
            return `
              <tr>
                <td>#${escapeHtml(row.id)}</td>
                <td>${escapeHtml(verdictCopy(row.verdict))}</td>
                <td>${escapeHtml(file)}</td>
                <td>${escapeHtml(row.candidates_count ?? "—")}</td>
                <td>${escapeHtml(conf)}</td>
                <td class="action-cell">${
                  row.best_doc_id != null
                    ? actionViewButton(row.best_doc_id)
                    : row.stored_doc_id != null
                      ? actionViewButton(row.stored_doc_id)
                      : "—"
                }</td>
              </tr>
            `;
          })
          .join("");
      }
      els.historyStatus.textContent = `${items.length} shown`;
    } catch (err) {
      els.historyList.innerHTML = emptyTableRow(6, err.message);
      els.historyStatus.textContent = err.message;
      toast(err.message, "error");
    } finally {
      setButtonLoading(els.refreshHistory, false);
    }
  }

  function setFile(file) {
    selectedFile = file || null;
    const ready = Boolean(selectedFile);
    els.checkBtn.dataset.forceDisabled = ready ? "0" : "1";
    els.checkBtn.disabled = !ready || els.checkBtn.classList.contains("is-loading");
    els.form.classList.toggle("is-ready", ready);
    if (ready) {
      els.fileChip.hidden = false;
      els.fileNameText.textContent = selectedFile.name;
      els.fileSizeText.textContent = `${(selectedFile.size / 1024).toFixed(1)} KB`;
      els.dropTitle.innerHTML = `Ready · <button type="button" class="linkish" id="browse-btn">change</button>`;
      els.dropSub.textContent = "JPG · PNG · PDF";
    } else {
      els.fileChip.hidden = true;
      els.fileNameText.textContent = "";
      els.fileSizeText.textContent = "";
      els.dropTitle.innerHTML = `Drop bill or <button type="button" class="linkish" id="browse-btn">browse</button>`;
      els.dropSub.textContent = "JPG · PNG · PDF";
    }
    document.getElementById("browse-btn")?.addEventListener("click", () => els.fileInput.click());
  }

  function switchPanel(name) {
    els.tabs.forEach((tab) => {
      const active = tab.dataset.panel === name;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    Object.entries(els.panels).forEach(([key, panel]) => {
      panel.hidden = key !== name;
      panel.classList.toggle("is-active", key === name);
    });
    if (name === "documents") loadDocuments(els.docsQ.value.trim(), docsOffset);
    if (name === "flagged") loadFlagged(els.flaggedQ.value.trim());
    if (name === "history") loadHistory();
  }

  async function loadFlagged(q = "") {
    setButtonLoading(els.flaggedSearchBtn, true);
    els.flaggedStatus.textContent = "Loading flagged…";
    els.flaggedList.innerHTML = skeletonList(5, 8);
    try {
      const query = q ? `?q=${encodeURIComponent(q)}&limit=50` : "?limit=50";
      const data = await api(`/flagged${query}`);
      const items = data.items || [];
      if (!items.length) {
        els.flaggedList.innerHTML = emptyTableRow(8, "No flagged duplicates yet");
      } else {
        els.flaggedList.innerHTML = items
          .map((row) => {
            const conf =
              row.confidence == null ? "—" : Number(row.confidence).toFixed(3);
            const when = (row.created_at || "").replace("T", " ").slice(0, 16);
            return `
              <tr>
                <td>#${escapeHtml(row.id)}<div class="muted-mini">${escapeHtml(when)}</div></td>
                <td>${escapeHtml(formatDate(row.date_raw || row.date_iso))}</td>
                <td>${escapeHtml(row.doc_type || "—")}</td>
                <td>${escapeHtml(row.patient || "—")}</td>
                <td>${escapeHtml(row.institute || "—")}</td>
                <td>${row.matched_doc_id != null ? `#${escapeHtml(row.matched_doc_id)}` : "—"}</td>
                <td>${escapeHtml(conf)}</td>
                <td class="action-cell">
                  <button type="button" class="table-action" data-flagged-id="${escapeHtml(row.id)}" title="View detail">👁</button>
                </td>
              </tr>
            `;
          })
          .join("");
      }
      els.flaggedStatus.textContent = `${items.length} shown`;
    } catch (err) {
      els.flaggedList.innerHTML = emptyTableRow(8, err.message);
      els.flaggedStatus.textContent = err.message;
      toast(err.message, "error");
    } finally {
      setButtonLoading(els.flaggedSearchBtn, false);
    }
  }

  async function openFlagged(flaggedId) {
    els.dialogTitle.textContent = `Flagged #${flaggedId}`;
    els.dialogBody.innerHTML = `
      <div class="dialog-loading">
        <div class="skeleton-row"></div>
        <div class="skeleton-row"></div>
      </div>
    `;
    els.dialog.showModal();
    try {
      const row = await api(`/flagged/${flaggedId}`);
      let queryMedia = `<div class="empty-state"><strong>Query preview unavailable</strong></div>`;
      let matchedMedia = "";
      try {
        const src = await mediaSrc(`/flagged/${flaggedId}/file`);
        const lower = (row.filename || "").toLowerCase();
        queryMedia = lower.endsWith(".pdf")
          ? `<embed src="${src}" type="application/pdf" height="360">`
          : `<img src="${src}" alt="${escapeHtml(row.filename || "flagged")}">`;
      } catch {
        /* keep placeholder */
      }
      if (row.matched_doc_id != null) {
        try {
          const src = await mediaSrc(`/documents/${row.matched_doc_id}/file`);
          matchedMedia = `<h3 class="detail-subhead">Matched document #${escapeHtml(row.matched_doc_id)}</h3><img src="${src}" alt="Matched document">`;
        } catch {
          matchedMedia = `<h3 class="detail-subhead">Matched document #${escapeHtml(row.matched_doc_id)}</h3><p class="status error">Preview unavailable</p>`;
        }
      }
      const matched = row.matched_doc || {};
      const conf = row.confidence == null ? "—" : Number(row.confidence).toFixed(3);
      els.dialogBody.innerHTML = `
        <h3 class="detail-subhead">Submitted (flagged)</h3>
        ${queryMedia}
        <dl class="fields" style="margin-top:14px">
          <dt>File</dt><dd>${escapeHtml(row.filename)}</dd>
          <dt>When</dt><dd>${escapeHtml(row.created_at || "—")}</dd>
          <dt>Type</dt><dd>${escapeHtml(row.doc_type ?? "—")}</dd>
          <dt>Date</dt><dd>${escapeHtml(row.date_raw || row.date_iso || "—")}</dd>
          <dt>Doctor</dt><dd>${escapeHtml(row.doctor ?? "—")}</dd>
          <dt>Patient</dt><dd>${escapeHtml(row.patient ?? "—")}</dd>
          <dt>Institute</dt><dd>${escapeHtml(row.institute ?? "—")}</dd>
          <dt>Location</dt><dd>${escapeHtml(row.location ?? "—")}</dd>
          <dt>Match type</dt><dd>${escapeHtml(row.match_type ?? "—")}</dd>
          <dt>Confidence</dt><dd>${escapeHtml(conf)}</dd>
          <dt>Agreeing</dt><dd>${escapeHtml((row.agreeing_fields_list || []).join(", ") || "—")}</dd>
          <dt>Check</dt><dd>${row.check_id != null ? `#${escapeHtml(row.check_id)}` : "—"}</dd>
        </dl>
        ${matchedMedia}
        ${
          row.matched_doc_id != null
            ? `<dl class="fields" style="margin-top:14px">
                <dt>Matched file</dt><dd>${escapeHtml(matched.filename || "—")}</dd>
                <dt>Matched doctor</dt><dd>${escapeHtml(matched.doctor ?? "—")}</dd>
                <dt>Matched patient</dt><dd>${escapeHtml(matched.patient ?? "—")}</dd>
                <dt>Matched institute</dt><dd>${escapeHtml(matched.institute ?? "—")}</dd>
                <dt>Matched date</dt><dd>${escapeHtml(matched.date_raw || matched.date_iso || "—")}</dd>
              </dl>`
            : ""
        }
      `;
    } catch (err) {
      els.dialogBody.innerHTML = emptyState("Could not open flagged record", err.message);
      toast(err.message, "error");
    }
  }

  els.settingsToggle.addEventListener("click", () => {
    els.settings.hidden = !els.settings.hidden;
  });

  els.saveKeys.addEventListener("click", async () => {
    const key = els.upstreamApiKey.value.trim();
    if (!key) {
      els.settingsStatus.textContent = "Paste the extract/match X-API-Key first.";
      els.settingsStatus.classList.add("error");
      toast("Paste an API key first", "error");
      return;
    }
    setButtonLoading(els.saveKeys, true);
    els.settingsStatus.textContent = "Saving key…";
    els.settingsStatus.classList.remove("error");
    try {
      const result = await api("/settings/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: key }),
      });
      els.upstreamApiKey.value = "";
      els.settingsStatus.textContent = result.extract_key_configured
        ? "API key saved. You can run a check now."
        : "Saved, but extract key still looks empty.";
      toast("API key saved", "success");
      setBanner("API key saved. Retry the check.", "success");
      await loadSettingsStatus();
    } catch (err) {
      els.settingsStatus.textContent = err.message;
      els.settingsStatus.classList.add("error");
      toast(err.message, "error");
    } finally {
      setButtonLoading(els.saveKeys, false);
    }
  });

  ["change", "blur"].forEach((evt) => {
    els.apiBase.addEventListener(evt, () => storage.set("medbills.apiBase", els.apiBase.value.trim()));
    els.apiToken.addEventListener(evt, () => storage.set("medbills.apiToken", els.apiToken.value.trim()));
  });

  els.tabs.forEach((tab) => {
    tab.addEventListener("click", () => switchPanel(tab.dataset.panel));
  });

  els.clearFile.addEventListener("click", () => {
    els.fileInput.value = "";
    setFile(null);
  });
  els.fileInput.addEventListener("change", () => setFile(els.fileInput.files?.[0] || null));

  ["dragenter", "dragover"].forEach((evt) => {
    els.form.addEventListener(evt, (e) => {
      e.preventDefault();
      els.form.classList.add("is-drag");
    });
  });
  ["dragleave", "drop"].forEach((evt) => {
    els.form.addEventListener(evt, (e) => {
      e.preventDefault();
      els.form.classList.remove("is-drag");
    });
  });
  els.form.addEventListener("drop", (e) => {
    const file = e.dataTransfer?.files?.[0];
    if (file) setFile(file);
  });

  els.form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!selectedFile) return;

    setButtonLoading(els.checkBtn, true, "Checking…");
    setCheckingUI(true, "extract");
    els.result.hidden = true;
    setBanner("Extracting fields from the upload…", "info");
    startPipelineAnimation();

    try {
      const body = new FormData();
      body.append("file", selectedFile, selectedFile.name);
      const payload = await api("/check?store=true", {
        method: "POST",
        body,
      });
      stopProgress(100);
      finishPipeline(payload.verdict);
      await showResult(payload);
      if (payload.error) {
        setBanner(`Done with warning: ${payload.error}`, "warn");
        toast(payload.error, "info");
      } else if (payload.flagged_id != null) {
        setBanner(
          `${verdictCopy(payload.verdict)} · saved to Flag DB #${payload.flagged_id}`,
          "error"
        );
        toast(`Flagged #${payload.flagged_id}`, "error");
      } else {
        setBanner(`${verdictCopy(payload.verdict)} · check complete`, verdictKind(payload.verdict));
        toast(verdictCopy(payload.verdict), verdictKind(payload.verdict) === "error" ? "error" : "success");
      }
      loadStats();
    } catch (err) {
      stopProgress(progressValue);
      setPipelineStep("extract", { error: true });
      setBanner(err.message, "error");
      toast(err.message, "error");
    } finally {
      setCheckingUI(false);
      setButtonLoading(els.checkBtn, false);
      if (els.checkBtnLabel) els.checkBtnLabel.textContent = "Run check";
      els.checkBtn.disabled = !selectedFile;
    }
  });

  els.docsSearch.addEventListener("submit", (e) => {
    e.preventDefault();
    loadDocuments(els.docsQ.value.trim(), 0);
  });

  els.docsPrev.addEventListener("click", () => {
    if (docsOffset <= 0) return;
    loadDocuments(docsQuery, Math.max(0, docsOffset - DOCS_PAGE_SIZE));
  });

  els.docsNext.addEventListener("click", () => {
    if (docsOffset + DOCS_PAGE_SIZE >= docsTotal) return;
    loadDocuments(docsQuery, docsOffset + DOCS_PAGE_SIZE);
  });

  els.flaggedSearch.addEventListener("submit", (e) => {
    e.preventDefault();
    loadFlagged(els.flaggedQ.value.trim());
  });

  els.refreshHistory.addEventListener("click", () => loadHistory());

  document.addEventListener("click", (e) => {
    const flaggedBtn = e.target.closest("[data-flagged-id]");
    if (flaggedBtn) {
      openFlagged(flaggedBtn.getAttribute("data-flagged-id"));
      return;
    }
    const btn = e.target.closest("[data-doc-id]");
    if (!btn) return;
    openDocument(btn.getAttribute("data-doc-id"));
  });

  setFile(null);
  loadSettingsStatus();
  loadStats();
})();
