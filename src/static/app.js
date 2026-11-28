(() => {
  "use strict";

  const state = {
    filings: [],
    detailsCache: new Map(),
    selectedId: null,
    activeFilter: "ALL",
    searchQuery: "",
    activeView: "brief",
    showQuotes: false,
    demoMode: false,
    ws: null,
    reconnectDelay: 1000,
    pingTimer: null,
  };

  const els = {
    wsIndicator: document.getElementById("ws-indicator"),
    wsLabel: document.getElementById("ws-label"),
    replayBtn: document.getElementById("replay-demo-btn"),
    searchInput: document.getElementById("search-input"),
    filterTabs: Array.from(document.querySelectorAll(".filter-tab")),
    filingCountLabel: document.getElementById("filing-count-label"),
    watchlistCountLabel: document.getElementById("watchlist-count-label"),
    filingList: document.getElementById("filing-list"),
    emptyReader: document.getElementById("empty-reader"),
    summaryArticle: document.getElementById("summary-article"),
    sourceBadge: document.getElementById("report-source-badge"),
    tickers: document.getElementById("report-tickers"),
    quarter: document.getElementById("report-quarter"),
    callDate: document.getElementById("report-date"),
    sentiment: document.getElementById("report-sentiment"),
    companyName: document.getElementById("report-company-name"),
    telemetry: document.getElementById("report-telemetry"),
    processingBanner: document.getElementById("processing-banner"),
    segTabs: Array.from(document.querySelectorAll(".seg-tab")),
    copyJsonBtn: document.getElementById("copy-json-btn"),
    toggleQuotesBtn: document.getElementById("toggle-quotes-btn"),
    viewBrief: document.getElementById("view-brief"),
    viewMarkdown: document.getElementById("view-markdown"),
    viewJson: document.getElementById("view-json"),
    briefTldr: document.getElementById("brief-tldr"),
    metricsContainer: document.getElementById("metrics-container"),
    guidanceContainer: document.getElementById("guidance-container"),
    commentaryList: document.getElementById("commentary-list"),
    segmentsContainer: document.getElementById("segments-container"),
    qaContainer: document.getElementById("qa-container"),
    risksList: document.getElementById("risks-list"),
    markdownRendered: document.getElementById("markdown-rendered"),
    jsonPre: document.getElementById("json-pre"),
  };

  function escapeHtml(raw) {
    const str = String(raw ?? "");
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatStatusLabel(status) {
    const labels = {
      DISCOVERED: "Discovered",
      EXTRACTED: "Extracted",
      SUMMARIZING: "Summarizing…",
      COMPLETED: "Completed",
      FAILED: "Rejected",
    };
    return labels[status] || status;
  }

  function setWsStatus(mode, text) {
    els.wsIndicator.className = `ws-pill ws-${mode}`;
    els.wsLabel.textContent = text;
  }

  function upsertFiling(filing) {
    const idx = state.filings.findIndex((item) => item.id === filing.id);
    if (idx >= 0) {
      state.filings[idx] = { ...state.filings[idx], ...filing };
    } else {
      state.filings.unshift(filing);
    }
  }

  function getFilteredFilings() {
    const q = state.searchQuery.trim().toLowerCase();
    return state.filings.filter((f) => {
      if (state.activeFilter === "COMPLETED" && f.status !== "COMPLETED") return false;
      if (state.activeFilter === "FAILED" && f.status !== "FAILED") return false;
      if (
        state.activeFilter === "IN_PROGRESS" &&
        !["DISCOVERED", "EXTRACTED", "SUMMARIZING"].includes(f.status)
      ) {
        return false;
      }
      if (!q) return true;
      const hay = `${f.company_name} ${f.nse_symbol} ${f.bse_scrip} ${f.quarter}`.toLowerCase();
      return hay.includes(q);
    });
  }

  function renderFilingList() {
    const visible = getFilteredFilings();
    els.filingCountLabel.textContent = `${visible.length} of ${state.filings.length} filings`;

    if (visible.length === 0) {
      els.filingList.innerHTML = `<li class="filing-item"><p class="muted-empty">No matching concall filings yet.</p></li>`;
      return;
    }

    els.filingList.innerHTML = visible
      .map((f) => {
        const isSelected = f.id === state.selectedId;
        const ticker = f.nse_symbol || f.bse_scrip || "EQUITY";
        const qtr = f.quarter ? `<span>${escapeHtml(f.quarter)}</span>` : "";
        return `
          <li class="filing-item ${isSelected ? "selected" : ""}" role="option"
              aria-selected="${isSelected}" tabindex="0" data-filing-id="${escapeHtml(f.id)}">
            <div class="filing-item-top">
              <span class="filing-symbol">${escapeHtml(ticker)}</span>
              <span class="status-badge status-${escapeHtml(f.status)}">${escapeHtml(formatStatusLabel(f.status))}</span>
            </div>
            <p class="filing-company">${escapeHtml(f.company_name)}</p>
            <div class="filing-meta-row">
              <span>${escapeHtml(f.source)}</span>
              ${qtr}
              <span>${escapeHtml(f.call_date)}</span>
            </div>
          </li>
        `;
      })
      .join("");
  }

  function renderInlineMarkdown(text) {
    return escapeHtml(text)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/_(.+?)_/g, "<em>$1</em>")
      .replace(/`(.+?)`/g, "<code>$1</code>");
  }

  function renderMarkdownToHtml(markdown) {
    if (!markdown) return "<p class='muted-empty'>Markdown summary not available.</p>";
    const lines = markdown.split(/\r?\n/);
    const out = [];
    let inList = false;
    let inTable = false;

    const closeBlocks = () => {
      if (inList) {
        out.push("</ul>");
        inList = false;
      }
      if (inTable) {
        out.push("</tbody></table>");
        inTable = false;
      }
    };

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (!line) {
        closeBlocks();
        continue;
      }
      if (line.startsWith("|") && line.endsWith("|")) {
        if (inList) {
          out.push("</ul>");
          inList = false;
        }
        const cells = line
          .slice(1, -1)
          .split(/(?<!\\)\|/)
          .map((c) => c.replace(/\\\|/g, "|").trim());
        if (cells.every((c) => /^:?-+:?$/.test(c))) continue;
        if (!inTable) {
          out.push("<table><thead><tr>" + cells.map((c) => `<th>${renderInlineMarkdown(c)}</th>`).join("") + "</tr></thead><tbody>");
          inTable = true;
        } else {
          out.push("<tr>" + cells.map((c) => `<td>${renderInlineMarkdown(c)}</td>`).join("") + "</tr>");
        }
        continue;
      }
      closeBlocks();
      if (line.startsWith("### ")) {
        out.push(`<h3>${renderInlineMarkdown(line.slice(4))}</h3>`);
      } else if (line.startsWith("## ")) {
        out.push(`<h2>${renderInlineMarkdown(line.slice(3))}</h2>`);
      } else if (line.startsWith("# ")) {
        out.push(`<h1>${renderInlineMarkdown(line.slice(2))}</h1>`);
      } else if (line.startsWith("- ")) {
        if (!inList) {
          out.push("<ul>");
          inList = true;
        }
        out.push(`<li>${renderInlineMarkdown(line.slice(2))}</li>`);
      } else {
        out.push(`<p>${renderInlineMarkdown(line)}</p>`);
      }
    }
    closeBlocks();
    return out.join("\n");
  }

  function linkifyErrorText(msg) {
    const escaped = escapeHtml(msg);
    return escaped.replace(
      /(https?:\/\/[^\s)&]+)/g,
      '<a href="$1" target="_blank" rel="noopener">$1</a>'
    );
  }

  function applyActiveTabVisibility(hasSummary) {
    els.segTabs.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === state.activeView);
      btn.disabled = !hasSummary;
    });
    els.copyJsonBtn.disabled = !hasSummary;

    if (!hasSummary) {
      els.viewBrief.classList.add("hidden");
      els.viewMarkdown.classList.add("hidden");
      els.viewJson.classList.add("hidden");
      return;
    }

    els.viewBrief.classList.toggle("hidden", state.activeView !== "brief");
    els.viewMarkdown.classList.toggle("hidden", state.activeView !== "markdown");
    els.viewJson.classList.toggle("hidden", state.activeView !== "json");
  }

  function renderSelectedDetail(detail) {
    if (!detail || !detail.filing) {
      els.emptyReader.classList.remove("hidden");
      els.summaryArticle.classList.add("hidden");
      return;
    }

    els.emptyReader.classList.add("hidden");
    els.summaryArticle.classList.remove("hidden");

    const { filing, summary, summary_markdown, model_used, input_tokens, output_tokens } = detail;
    els.sourceBadge.textContent = filing.source;
    const tickerParts = [filing.nse_symbol, filing.bse_scrip].filter(Boolean);
    els.tickers.textContent = tickerParts.join(" / ");
    els.quarter.textContent = (summary && summary.quarter) || filing.quarter || "Earnings call";
    els.callDate.textContent = filing.call_date;
    els.companyName.textContent = filing.company_name;

    if (summary) {
      els.sentiment.className = `tone-pill tone-${summary.overall_sentiment}`;
      els.sentiment.textContent = `Tone: ${summary.overall_sentiment}`;
      els.sentiment.classList.remove("hidden");
      const tokenStr =
        input_tokens != null
          ? `Model: ${model_used || "Gemini"} | Input: ${input_tokens.toLocaleString()} tokens | Output: ${(output_tokens || 0).toLocaleString()} tokens`
          : "";
      els.telemetry.textContent = tokenStr;
      els.processingBanner.classList.add("hidden");
    } else {
      els.sentiment.classList.add("hidden");
      els.telemetry.textContent = "";
      els.processingBanner.classList.remove("hidden");
      if (filing.status === "FAILED") {
        els.processingBanner.className = "state-banner failed";
        els.processingBanner.innerHTML = `<strong>Transcript rejected before AI summarization:</strong> ${linkifyErrorText(
          filing.error_message || "Document could not be parsed."
        )}`;
      } else {
        els.processingBanner.className = "state-banner in-flight";
        els.processingBanner.textContent = `Pipeline stage: ${formatStatusLabel(
          filing.status
        )} — this view updates automatically via WebSocket as soon as verification completes.`;
      }
    }

    applyActiveTabVisibility(Boolean(summary));
    if (!summary) return;

    els.briefTldr.textContent = summary.tldr;

    // Metrics Ledger Table
    if (summary.key_metrics && summary.key_metrics.length > 0) {
      const rowsHtml = summary.key_metrics
        .map((m) => {
          const mainRow = `
            <tr>
              <td><strong>${escapeHtml(m.metric_name)}</strong></td>
              <td class="metric-num">${escapeHtml(m.reported_value)}</td>
              <td class="metric-num">${escapeHtml(m.yoy_change || "—")}</td>
              <td class="metric-num">${escapeHtml(m.qoq_change || "—")}</td>
              <td class="metric-num">${escapeHtml(m.period || "—")}</td>
            </tr>
          `;
          const quoteRow = state.showQuotes && m.evidence_quote
            ? `<tr class="evidence-quote-row"><td colspan="5">Transcript quote: “${escapeHtml(m.evidence_quote)}”</td></tr>`
            : "";
          return mainRow + quoteRow;
        })
        .join("");

      els.metricsContainer.innerHTML = `
        <table class="metrics-table">
          <thead>
            <tr>
              <th>Metric</th>
              <th>Reported figure</th>
              <th>YoY change</th>
              <th>QoQ change</th>
              <th>Period</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      `;
    } else {
      els.metricsContainer.innerHTML = `<p class="muted-empty">No explicit quantitative metrics stated in this transcript.</p>`;
    }

    // Guidance
    if (summary.guidance && summary.guidance.length > 0) {
      els.guidanceContainer.innerHTML = summary.guidance
        .map(
          (g) => `
          <div class="guidance-card">
            <div class="guidance-title">
              <span>${escapeHtml(g.topic)}</span>
              ${g.target_range_or_value ? `<span class="mono-meta">${escapeHtml(g.target_range_or_value)}</span>` : ""}
            </div>
            <div>${escapeHtml(g.statement)}</div>
            ${state.showQuotes && g.evidence_quote ? `<div class="guidance-quote">“${escapeHtml(g.evidence_quote)}”</div>` : ""}
          </div>
        `
        )
        .join("");
    } else {
      els.guidanceContainer.innerHTML = `<p class="muted-empty">No formal quantitative guidance stated on the call.</p>`;
    }

    // Commentary
    els.commentaryList.innerHTML =
      summary.management_commentary && summary.management_commentary.length > 0
        ? summary.management_commentary.map((c) => `<li>${escapeHtml(c)}</li>`).join("")
        : `<li class="muted-empty">No prepared commentary items captured.</li>`;

    // Segments
    els.segmentsContainer.innerHTML =
      summary.segment_performance && summary.segment_performance.length > 0
        ? summary.segment_performance
            .map(
              (s) => `
              <div class="segment-item">
                <div class="segment-head">
                  <span>${escapeHtml(s.segment_name)}</span>
                  ${s.reported_metric ? `<span class="mono-meta">${escapeHtml(s.reported_metric)}</span>` : ""}
                </div>
                <div>${escapeHtml(s.performance_summary)}</div>
              </div>
            `
            )
            .join("")
        : `<p class="muted-empty">No standalone segment breakdown discussed.</p>`;

    // Notable Q&A
    els.qaContainer.innerHTML =
      summary.notable_qa && summary.notable_qa.length > 0
        ? summary.notable_qa
            .map(
              (qa) => `
              <div class="qa-item">
                <div class="qa-header">
                  <span>${escapeHtml(qa.question_topic)}</span>
                  <span class="qa-analyst">${escapeHtml(qa.analyst_name_or_firm)}</span>
                </div>
                <p class="qa-q"><strong>Question:</strong> ${escapeHtml(qa.question_summary)}</p>
                <p class="qa-a"><strong>Management response:</strong> ${escapeHtml(qa.management_answer)}</p>
              </div>
            `
            )
            .join("")
        : `<p class="muted-empty">No Q&amp;A exchanges recorded in this transcript.</p>`;

    // Risks
    els.risksList.innerHTML =
      summary.risks_and_headwinds && summary.risks_and_headwinds.length > 0
        ? summary.risks_and_headwinds.map((r) => `<li>${escapeHtml(r)}</li>`).join("")
        : `<li class="muted-empty">No explicit risks or headwinds highlighted on the call.</li>`;

    // Markdown & JSON views
    els.markdownRendered.innerHTML = renderMarkdownToHtml(summary_markdown);
    els.jsonPre.textContent = JSON.stringify(summary, null, 2);
  }

  async function selectFiling(filingId) {
    state.selectedId = filingId;
    renderFilingList();

    if (state.detailsCache.has(filingId)) {
      const cached = state.detailsCache.get(filingId);
      if (cached.summary) {
        renderSelectedDetail(cached);
        return;
      }
    }

    try {
      const res = await fetch(`/api/filings/${encodeURIComponent(filingId)}`);
      if (!res.ok) return;
      const detail = await res.json();
      state.detailsCache.set(filingId, detail);
      if (state.selectedId === filingId) {
        renderSelectedDetail(detail);
      }
    } catch (err) {
      console.error("Failed to load filing detail:", err);
    }
  }

  async function refreshInitialData() {
    try {
      const [healthRes, companiesRes, filingsRes] = await Promise.all([
        fetch("/api/health"),
        fetch("/api/companies"),
        fetch("/api/filings?limit=100"),
      ]);
      if (healthRes.ok) {
        const health = await healthRes.json();
        state.demoMode = Boolean(health.demo_mode);
        els.replayBtn.classList.toggle("hidden", !state.demoMode);
      }
      if (companiesRes.ok) {
        const companies = await companiesRes.json();
        els.watchlistCountLabel.textContent = `${companies.length} tracked equities`;
      }
      if (filingsRes.ok) {
        state.filings = await filingsRes.json();
        renderFilingList();
        if (!state.selectedId && state.filings.length > 0) {
          const preferred =
            state.filings.find((f) => f.status === "COMPLETED") || state.filings[0];
          await selectFiling(preferred.id);
        } else if (state.selectedId) {
          await selectFiling(state.selectedId);
        }
      }
    } catch (err) {
      console.error("Initial API fetch failed:", err);
    }
  }

  function connectWebSocket() {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${window.location.host}/ws/feed`;
    setWsStatus("connecting", "Connecting stream…");

    const ws = new WebSocket(wsUrl);
    state.ws = ws;

    ws.addEventListener("open", () => {
      state.reconnectDelay = 1000;
      setWsStatus("connected", "Live stream connected");
      clearInterval(state.pingTimer);
      state.pingTimer = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send("ping");
      }, 25000);
    });

    ws.addEventListener("message", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.event === "DEMO_RESET") {
          state.filings = [];
          state.detailsCache.clear();
          state.selectedId = null;
          renderFilingList();
          renderSelectedDetail(null);
          return;
        }
        if (msg.event === "FILING_STATUS" && msg.data && msg.data.filing) {
          const f = msg.data.filing;
          upsertFiling(f);
          if (state.detailsCache.has(f.id)) {
            const prev = state.detailsCache.get(f.id);
            state.detailsCache.set(f.id, { ...prev, filing: f });
          }
          renderFilingList();
          if (!state.selectedId) {
            selectFiling(f.id);
          } else if (state.selectedId === f.id && f.status !== "COMPLETED") {
            renderSelectedDetail({ filing: f, summary: null });
          }
          return;
        }
        if (msg.event === "NEW_SUMMARY" && msg.data) {
          const { filing_id, filing, summary, summary_markdown, model_used, input_tokens, output_tokens } = msg.data;
          if (filing) upsertFiling(filing);
          const fullDetail = {
            filing,
            summary,
            summary_markdown,
            model_used,
            input_tokens,
            output_tokens,
          };
          state.detailsCache.set(filing_id, fullDetail);
          renderFilingList();

          const currentDetail = state.selectedId ? state.detailsCache.get(state.selectedId) : null;
          if (!state.selectedId || state.selectedId === filing_id || !(currentDetail && currentDetail.summary)) {
            state.selectedId = filing_id;
            renderFilingList();
            renderSelectedDetail(fullDetail);
          }
        }
      } catch (err) {
        console.error("Error handling WS frame:", err);
      }
    });

    ws.addEventListener("close", () => {
      clearInterval(state.pingTimer);
      setWsStatus("disconnected", "Stream disconnected — retrying…");
      const delay = state.reconnectDelay;
      state.reconnectDelay = Math.min(state.reconnectDelay * 2, 10000);
      setTimeout(async () => {
        await refreshInitialData();
        connectWebSocket();
      }, delay);
    });
  }

  // Event Listeners
  els.filingList.addEventListener("click", (e) => {
    const item = e.target.closest("[data-filing-id]");
    if (item) selectFiling(item.dataset.filingId);
  });

  els.filingList.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      const item = e.target.closest("[data-filing-id]");
      if (item) {
        e.preventDefault();
        selectFiling(item.dataset.filingId);
      }
    }
  });

  els.searchInput.addEventListener("input", (e) => {
    state.searchQuery = e.target.value;
    renderFilingList();
  });

  els.filterTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      state.activeFilter = tab.dataset.filter;
      els.filterTabs.forEach((t) => t.classList.toggle("active", t === tab));
      renderFilingList();
    });
  });

  els.segTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      state.activeView = tab.dataset.view;
      const current = state.selectedId ? state.detailsCache.get(state.selectedId) : null;
      applyActiveTabVisibility(Boolean(current && current.summary));
    });
  });

  els.toggleQuotesBtn.addEventListener("click", () => {
    state.showQuotes = !state.showQuotes;
    els.toggleQuotesBtn.textContent = state.showQuotes
      ? "Hide verbatim quotes"
      : "Show verbatim quotes";
    const current = state.selectedId ? state.detailsCache.get(state.selectedId) : null;
    if (current) renderSelectedDetail(current);
  });

  els.copyJsonBtn.addEventListener("click", async () => {
    const current = state.selectedId ? state.detailsCache.get(state.selectedId) : null;
    if (!current || !current.summary) return;
    await navigator.clipboard.writeText(JSON.stringify(current.summary, null, 2));
    els.copyJsonBtn.textContent = "Copied JSON";
    setTimeout(() => {
      els.copyJsonBtn.textContent = "Copy JSON";
    }, 1800);
  });

  els.replayBtn.addEventListener("click", async () => {
    els.replayBtn.disabled = true;
    els.replayBtn.textContent = "Streaming samples…";
    try {
      await fetch("/api/demo/replay", { method: "POST" });
    } finally {
      setTimeout(() => {
        els.replayBtn.disabled = false;
        els.replayBtn.textContent = "Replay demo stream";
      }, 2500);
    }
  });

  refreshInitialData().then(connectWebSocket);
})();
