/* Neurosurgery Hub — Apple HIG Frontend Controller (v3) */

const SUBSPECIALTIES = [
  "Neuro-Oncology",
  "Cerebrovascular & Endovascular",
  "Spine",
  "Functional & Stereotactic",
  "Skull Base",
  "Neurotrauma",
  "Hydrocephalus & CSF",
  "Peripheral Nerve",
];

const LOCAL_BOOKMARKS_KEY = "nsgy_hub_bookmarks_v1";
const LOCAL_COLLECTIONS_KEY = "nsgy_hub_collections_v1";

const state = {
  activeTab: "briefing",
  user: null,
  window: "today",
  subspecialty: "All",
  studyType: "All",
  search: "",
  sort: "relevance",
  briefingData: null,
  landmarkTopic: "",
  landmarkSubspecialty: "All",
  landmarkEra: "all",
  landmarkSort: "landmark_score",
  landmarkLoaded: false,
  collections: ["Saved Reading", "Journal Club", "Operative Pearls"],
  activeCollection: "All",
  bookmarks: {},
  authMode: "login",
  aiItem: null,
  aiLang: "en",
  aiLastSummary: null,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

/* ---------------- Initialization ---------------- */
document.addEventListener("DOMContentLoaded", async () => {
  initTheme();
  registerPWA();
  loadLocalLibrary();
  initStaticControls();
  bindEvents();
  await checkAuth();
  await loadMeta();
  await loadBriefing();
  renderLibrary();
  refreshDigestPreview();
});

let deferredInstallPrompt = null;

window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  deferredInstallPrompt = e;
});

function initTheme() {
  const saved = localStorage.getItem("nsgy_hub_theme") || "dark";
  document.documentElement.setAttribute("data-theme", saved);
}

function registerPWA() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
}

function initStaticControls() {
  const lmSub = $("#landmark-subspecialty-filter");
  SUBSPECIALTIES.forEach((s) => {
    const opt = document.createElement("option");
    opt.value = s;
    opt.textContent = s;
    lmSub.appendChild(opt);
  });

  const wrap = $("#digest-subspecialty-checks");
  wrap.innerHTML = SUBSPECIALTIES.map(
    (s) => `
      <label class="check-item">
        <input type="checkbox" name="digest_sub" value="${escapeHtml(s)}" checked />
        <span>${escapeHtml(s)}</span>
      </label>
    `
  ).join("");
}

function bindEvents() {
  $$(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  $(".brand").addEventListener("click", (e) => {
    e.preventDefault();
    switchTab("briefing");
  });

  $("#install-app-btn").addEventListener("click", async () => {
    if (deferredInstallPrompt) {
      deferredInstallPrompt.prompt();
      const { outcome } = await deferredInstallPrompt.userChoice;
      deferredInstallPrompt = null;
      if (outcome === "accepted") showToast("Neurosurgery Hub installed.");
    } else {
      $("#install-modal").classList.remove("hidden");
    }
  });
  $$("[data-close-install='true']").forEach((el) => {
    el.addEventListener("click", () => $("#install-modal").classList.add("hidden"));
  });

  $("#theme-toggle").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("nsgy_hub_theme", next);
  });

  $$("#view-briefing .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$("#view-briefing .seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.window = btn.dataset.window;
      loadBriefing();
    });
  });

  let searchTimer = null;
  $("#briefing-search").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.search = e.target.value;
      loadBriefing();
    }, 260);
  });

  $("#study-type-filter").addEventListener("change", (e) => {
    state.studyType = e.target.value;
    loadBriefing();
  });

  $("#briefing-sort").addEventListener("change", (e) => {
    state.sort = e.target.value;
    loadBriefing();
  });

  $("#sync-now-btn").addEventListener("click", async () => {
    const btn = $("#sync-now-btn");
    btn.disabled = true;
    btn.textContent = "Syncing...";
    try {
      const res = await fetch("/api/sync?days_back=30", { method: "POST" });
      const data = await res.json();
      showToast(`Updated: ${data.articles_saved} new articles.`);
      await loadMeta();
      await loadBriefing();
      refreshDigestPreview();
    } catch {
      showToast("Sync failed. Check connection.");
    } finally {
      btn.disabled = false;
      btn.textContent = "Refresh";
    }
  });

  $("#landmark-search-form").addEventListener("submit", (e) => {
    e.preventDefault();
    state.landmarkTopic = $("#landmark-topic-input").value.trim();
    loadLandmarks();
  });

  $$(".topic-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      state.landmarkTopic = chip.dataset.topic;
      $("#landmark-topic-input").value = state.landmarkTopic;
      loadLandmarks();
    });
  });

  $$("#era-control .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$("#era-control .seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.landmarkEra = btn.dataset.era;
      loadLandmarks();
    });
  });

  $("#landmark-subspecialty-filter").addEventListener("change", (e) => {
    state.landmarkSubspecialty = e.target.value;
    loadLandmarks();
  });

  $("#landmark-sort").addEventListener("change", (e) => {
    state.landmarkSort = e.target.value;
    loadLandmarks();
  });

  $("#add-collection-btn").addEventListener("click", addCollection);
  $("#export-bibtex-btn").addEventListener("click", exportBibtex);
  $("#export-ama-btn").addEventListener("click", copyAmaCitations);

  $("#digest-form").addEventListener("submit", subscribeDigest);
  $("#refresh-preview-btn").addEventListener("click", refreshDigestPreview);
  $("#digest-subspecialty-checks").addEventListener("change", refreshDigestPreview);
  $("#digest-name").addEventListener("change", refreshDigestPreview);

  $("#auth-open-btn").addEventListener("click", () => openAuthModal("login"));
  $("#logout-btn").addEventListener("click", logout);
  $$("[data-close-modal='true']").forEach((el) => el.addEventListener("click", closeAuthModal));
  $$(".auth-tab").forEach((tab) => tab.addEventListener("click", () => setAuthMode(tab.dataset.authMode)));
  $("#auth-form").addEventListener("submit", submitAuthForm);

  // AI Summary Popup
  $$("[data-close-ai='true']").forEach((el) => el.addEventListener("click", closeAiModal));
  $$("[data-ai-lang]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.aiLang = btn.dataset.aiLang;
      $$("[data-ai-lang]").forEach((b) => b.classList.toggle("active", b.dataset.aiLang === state.aiLang));
      if (state.aiItem) fetchAndRenderAiSummary(state.aiItem, state.aiLang);
    });
  });
  $("#ai-copy-btn").addEventListener("click", copyAiSummary);

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeAiModal();
      closeAuthModal();
      $("#install-modal").classList.add("hidden");
    }
  });
}

function switchTab(tab) {
  state.activeTab = tab;
  $$(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${tab}`));

  if (tab === "landmarks" && !state.landmarkLoaded) loadLandmarks();
  if (tab === "library") renderLibrary();
  if (tab === "digest") refreshDigestPreview();
}

/* ---------------- Focused AI Summary Popup ---------------- */
function openAiSummary(item) {
  state.aiItem = item;
  state.aiLastSummary = null;
  $("#ai-modal-article-title").textContent = item.title || "Untitled Article";
  const dateOrYear = item.published_date ? formatDate(item.published_date) : item.year || "";
  $("#ai-modal-meta").innerHTML = `
    <span class="journal-name">${escapeHtml(item.journal || "")}</span>
    ${dateOrYear ? `<span>&middot;</span><span>${escapeHtml(String(dateOrYear))}</span>` : ""}
    ${item.subspecialty ? `<span>&middot;</span><span>${escapeHtml(item.subspecialty)}</span>` : ""}
  `;

  const links = [];
  if (item.pubmed_url) links.push(`<a class="ext-link" href="${escapeHtml(item.pubmed_url)}" target="_blank" rel="noopener">PubMed &nearr;</a>`);
  if (item.doi_url) links.push(`<a class="ext-link" href="${escapeHtml(item.doi_url)}" target="_blank" rel="noopener">DOI &nearr;</a>`);
  if (item.oa_url) links.push(`<a class="ext-link" href="${escapeHtml(item.oa_url)}" target="_blank" rel="noopener">Full Text &nearr;</a>`);
  $("#ai-modal-links").innerHTML = links.join("");

  $("#ai-summary-modal").classList.remove("hidden");
  fetchAndRenderAiSummary(item, state.aiLang);
}

function closeAiModal() {
  $("#ai-summary-modal").classList.add("hidden");
}

async function fetchAndRenderAiSummary(item, lang) {
  $("#ai-engine-label").textContent = "Summarizing...";
  $("#ai-summary-body").innerHTML = `
    <div class="ai-loading">
      <div class="spinner"></div>
      <div>Extracting study overview and main conclusions...</div>
    </div>
  `;

  const rawAbstract = item.abstract || item.landmark_note || item.takeaway || "";

  try {
    const res = await fetch("/api/ai-summary", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: item.title || "",
        abstract: rawAbstract,
        journal: item.journal || "",
        study_type: item.study_type || item.category || "",
        subspecialty: item.subspecialty || "",
        authors: item.authors || "",
        year_or_date: String(item.published_date || item.year || ""),
        lang,
      }),
    });
    const data = await res.json();
    state.aiLastSummary = data;

    $("#ai-engine-label").textContent = data.engine || "Summary";

    const metricsHtml = (data.metrics_detected || []).length
      ? `<div class="ai-metrics-row">${data.metrics_detected
          .map((m) => `<span class="metric-chip">${escapeHtml(m)}</span>`)
          .join("")}</div>`
      : `<div style="height:0.9rem;"></div>`;

    const labels =
      lang === "it"
        ? {
            about: "Di cosa parla lo studio",
            conclusions: "Conclusioni Principali",
            results: "Risultati Chiave",
            raw: "Mostra abstract originale",
          }
        : {
            about: "What This Study Is About",
            conclusions: "Main Conclusions",
            results: "Key Results",
            raw: "Show original abstract",
          };

    const resultsBlock =
      data.key_results && data.key_results.length
        ? `
          <div class="ai-block">
            <div class="ai-block-label">${labels.results}</div>
            <ul class="ai-findings-list">
              ${data.key_results.map((r) => `<li>${escapeHtml(r)}</li>`).join("")}
            </ul>
          </div>
        `
        : "";

    const rawAbstractBlock = rawAbstract
      ? `
        <div style="margin-top:0.85rem;">
          <button class="link-btn" id="toggle-raw-abstract-btn">${labels.raw}</button>
          <div class="ai-raw-abstract hidden" id="ai-raw-abstract-box">${escapeHtml(rawAbstract)}</div>
        </div>
      `
      : "";

    $("#ai-summary-body").innerHTML = `
      ${metricsHtml}
      <div class="ai-block">
        <div class="ai-block-label">${labels.about}</div>
        <p>${escapeHtml(data.what_it_is_about)}</p>
      </div>
      <div class="ai-block ai-block-conclusions">
        <div class="ai-block-label">${labels.conclusions}</div>
        <p>${escapeHtml(data.main_conclusions)}</p>
      </div>
      ${resultsBlock}
      ${rawAbstractBlock}
    `;

    const toggleRaw = $("#toggle-raw-abstract-btn");
    if (toggleRaw) {
      toggleRaw.addEventListener("click", () => {
        const box = $("#ai-raw-abstract-box");
        const isHidden = box.classList.toggle("hidden");
        toggleRaw.textContent = isHidden ? labels.raw : lang === "it" ? "Nascondi abstract" : "Hide abstract";
      });
    }
  } catch {
    $("#ai-summary-body").innerHTML = `<div class="empty-state">Unable to generate summary right now.</div>`;
  }
}

function copyAiSummary() {
  if (!state.aiItem || !state.aiLastSummary) return;
  const s = state.aiLastSummary;
  const text = [
    `${state.aiItem.title} (${state.aiItem.journal})`,
    "",
    `What This Study Is About: ${s.what_it_is_about}`,
    "",
    `Main Conclusions: ${s.main_conclusions}`,
    ...(s.key_results && s.key_results.length ? ["", "Key Results:", ...s.key_results.map((r) => `- ${r}`)] : []),
  ].join("\n");
  navigator.clipboard.writeText(text).then(() => showToast("Summary copied."));
}

/* ---------------- Metadata & Morning Briefing ---------------- */
async function loadMeta() {
  try {
    const res = await fetch("/api/meta");
    const meta = await res.json();
    const dt = new Date(meta.edition_date + "T07:00:00");
    $("#edition-date-label").textContent = dt.toLocaleDateString("en-US", {
      weekday: "long",
      month: "long",
      day: "numeric",
    });
    $("#last-sync-label").textContent = `${meta.total_articles} papers indexed`;
  } catch {
    $("#edition-date-label").textContent = "Morning Edition";
  }
}

async function loadBriefing() {
  const feedEl = $("#briefing-feed");
  const heroEl = $("#top-story-container");
  feedEl.innerHTML = `<div class="empty-state">Loading publications...</div>`;

  const params = new URLSearchParams({
    window: state.window,
    subspecialty: state.subspecialty,
    study_type: state.studyType,
    search: state.search,
    sort: state.sort,
  });

  try {
    const res = await fetch(`/api/briefing?${params.toString()}`);
    const data = await res.json();
    state.briefingData = data;

    renderSubspecialtyPills(data.counts_by_subspecialty || {});

    const notice = $("#briefing-notice");
    if (data.fallback_note) {
      notice.textContent = data.fallback_note;
      notice.classList.remove("hidden");
    } else {
      notice.classList.add("hidden");
    }

    $("#briefing-count-label").textContent = `${data.total} papers`;

    if (!data.top_story) {
      heroEl.innerHTML = "";
      feedEl.innerHTML = `<div class="empty-state">No publications matched these filters. Try widening the time range.</div>`;
      return;
    }

    heroEl.innerHTML = renderTopStory(data.top_story);
    feedEl.innerHTML = data.articles.length
      ? data.articles.map((art) => renderArticleCard(art)).join("")
      : `<div class="empty-state">Only the featured paper matched these filters.</div>`;

    bindCardActions(heroEl);
    bindCardActions(feedEl);
  } catch {
    feedEl.innerHTML = `<div class="empty-state">Unable to load briefing.</div>`;
  }
}

function renderSubspecialtyPills(counts) {
  const container = $("#briefing-subspecialty-pills");
  const totalAll = Object.values(counts).reduce((a, b) => a + b, 0);
  const items = ["All", ...SUBSPECIALTIES];
  container.innerHTML = items
    .map((sub) => {
      const cnt = sub === "All" ? totalAll : counts[sub] || 0;
      const active = state.subspecialty === sub ? "active" : "";
      return `
        <button class="pill ${active}" data-sub="${escapeHtml(sub)}">
          <span>${escapeHtml(sub)}</span>
          <span class="pill-count">${cnt}</span>
        </button>
      `;
    })
    .join("");

  container.querySelectorAll(".pill").forEach((p) => {
    p.addEventListener("click", () => {
      state.subspecialty = p.dataset.sub;
      loadBriefing();
    });
  });
}

function renderTopStory(art) {
  const saved = Boolean(state.bookmarks[art.item_key]);
  return `
    <article class="top-story-card" data-key="${escapeHtml(art.item_key)}">
      <div class="card-kicker">
        <span>Featured &middot; ${escapeHtml(art.subspecialty)}</span>
        <span class="kicker-muted">&middot; ${escapeHtml(art.study_type)}</span>
        ${art.is_open_access ? `<span class="kicker-muted">&middot; Open Access</span>` : ""}
      </div>
      <h2 class="top-story-title" data-open-ai="${escapeHtml(art.item_key)}">${escapeHtml(art.title)}</h2>
      <p class="top-story-excerpt">${escapeHtml(art.takeaway || art.abstract.slice(0, 260))}</p>
      <div class="article-meta" style="margin-bottom: 1.2rem;">
        <span class="journal-name">${escapeHtml(art.journal)}</span>
        <span>&middot;</span>
        <span>${formatDate(art.published_date)}</span>
        ${art.authors ? `<span>&middot;</span><span>${escapeHtml(art.authors)}</span>` : ""}
      </div>
      <div class="card-footer">
        <div class="card-links">
          <button class="btn-ai" data-open-ai="${escapeHtml(art.item_key)}">&#10022; Summarize</button>
          ${art.pubmed_url ? `<a class="ext-link" href="${escapeHtml(art.pubmed_url)}" target="_blank" rel="noopener">PubMed &nearr;</a>` : ""}
          ${art.doi_url ? `<a class="ext-link" href="${escapeHtml(art.doi_url)}" target="_blank" rel="noopener">DOI &nearr;</a>` : ""}
          ${art.oa_url ? `<a class="ext-link" href="${escapeHtml(art.oa_url)}" target="_blank" rel="noopener">Full Text &nearr;</a>` : ""}
        </div>
        <button class="save-btn ${saved ? "saved" : ""}" data-save-item="${escapeHtml(art.item_key)}">
          ${saved ? "Saved" : "Save"}
        </button>
      </div>
    </article>
  `;
}

function renderArticleCard(art) {
  const saved = Boolean(state.bookmarks[art.item_key]);
  return `
    <article class="article-card" data-key="${escapeHtml(art.item_key)}">
      <div>
        <div class="card-kicker">
          <span>${escapeHtml(art.subspecialty)}</span>
          <span class="kicker-muted">&middot; ${escapeHtml(art.study_type)}</span>
        </div>
        <h3 class="article-title" data-open-ai="${escapeHtml(art.item_key)}">${escapeHtml(art.title)}</h3>
        <p class="card-excerpt">${escapeHtml(art.takeaway || art.abstract.slice(0, 210))}</p>
      </div>
      <div>
        <div class="article-meta" style="margin-bottom: 0.85rem;">
          <span class="journal-name">${escapeHtml(art.journal)}</span>
          <span>&middot;</span>
          <span>${formatDate(art.published_date)}</span>
        </div>
        <div class="card-footer">
          <div class="card-links">
            <button class="btn-ai" data-open-ai="${escapeHtml(art.item_key)}">&#10022; Summarize</button>
            ${art.pubmed_url ? `<a class="ext-link" href="${escapeHtml(art.pubmed_url)}" target="_blank" rel="noopener">PubMed &nearr;</a>` : ""}
            ${art.doi_url ? `<a class="ext-link" href="${escapeHtml(art.doi_url)}" target="_blank" rel="noopener">DOI &nearr;</a>` : ""}
          </div>
          <button class="save-btn ${saved ? "saved" : ""}" data-save-item="${escapeHtml(art.item_key)}">
            ${saved ? "Saved" : "Save"}
          </button>
        </div>
      </div>
    </article>
  `;
}

function bindCardActions(root, itemsLookup = null) {
  root.querySelectorAll("[data-open-ai]").forEach((el) => {
    el.addEventListener("click", () => {
      const key = el.dataset.openAi;
      const item = findItemPayload(key, itemsLookup);
      if (item) openAiSummary(item);
    });
  });

  root.querySelectorAll("[data-save-item]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.saveItem;
      const item = findItemPayload(key, itemsLookup);
      if (item) toggleBookmark(key, item, btn);
    });
  });
}

function findItemPayload(key, itemsLookup) {
  if (itemsLookup && itemsLookup[key]) return itemsLookup[key];
  if (state.briefingData) {
    const all = [state.briefingData.top_story, ...(state.briefingData.articles || [])].filter(Boolean);
    const found = all.find((a) => a.item_key === key);
    if (found) return found;
  }
  if (state.bookmarks[key]) return state.bookmarks[key].payload;
  return null;
}

/* ---------------- Landmark Archive ---------------- */
async function loadLandmarks() {
  state.landmarkLoaded = true;
  const listEl = $("#landmark-results");
  const tlWrap = $("#landmark-timeline-wrap");
  listEl.innerHTML = `<div class="empty-state">Searching OpenAlex &amp; PubMed...</div>`;

  const params = new URLSearchParams({
    topic: state.landmarkTopic,
    subspecialty: state.landmarkSubspecialty,
    era: state.landmarkEra,
    sort_by: state.landmarkSort,
  });

  try {
    const res = await fetch(`/api/landmarks?${params.toString()}`);
    const data = await res.json();

    $("#landmark-mode-label").textContent =
      data.mode === "curated_classics"
        ? `${data.total} Foundational Classics`
        : `${data.total} papers for "${data.topic}"`;

    if (data.timeline && data.timeline.length > 0) {
      tlWrap.classList.remove("hidden");
      $("#landmark-timeline").innerHTML = data.timeline
        .map(
          (node) => `
          <div class="timeline-node">
            <div class="timeline-year">${node.year}</div>
            <div class="timeline-node-title">${escapeHtml(node.short_title)}</div>
            <div class="timeline-cites">${Number(node.citations).toLocaleString()} citations</div>
          </div>
        `
        )
        .join("");
    } else {
      tlWrap.classList.add("hidden");
    }

    if (!data.papers || !data.papers.length) {
      listEl.innerHTML = `<div class="empty-state">No landmark papers matched this query.</div>`;
      return;
    }

    const lookup = {};
    listEl.innerHTML = data.papers
      .map((p) => {
        const key = p.pmid || p.doi || p.id;
        lookup[key] = { ...p, item_key: key };
        const saved = Boolean(state.bookmarks[key]);
        return `
          <article class="landmark-card" data-key="${escapeHtml(key)}">
            <div class="citation-box">
              <div class="citation-num">${formatCompactNumber(p.citations)}</div>
              <div class="citation-lbl">Citations</div>
              <div class="citation-year">${p.year}</div>
              <div class="citation-lbl">${p.citations_per_year}/yr</div>
            </div>
            <div>
              <div class="card-kicker">
                <span>${p.is_curated_classic ? "Classic" : "Landmark"} &middot; ${escapeHtml(p.subspecialty)}</span>
                <span class="kicker-muted">&middot; ${escapeHtml(p.category)}</span>
              </div>
              <h3 class="article-title" style="font-size:1.18rem;" data-open-ai="${escapeHtml(key)}">${escapeHtml(p.title)}</h3>
              ${p.landmark_note ? `<p class="card-excerpt" style="margin-bottom:0.75rem;-webkit-line-clamp:3;">${escapeHtml(p.landmark_note)}</p>` : ""}
              <div class="article-meta" style="margin-bottom:0.9rem;">
                <span class="journal-name">${escapeHtml(p.journal)}</span>
                <span>&middot;</span>
                <span>${p.year}</span>
                ${p.authors ? `<span>&middot;</span><span>${escapeHtml(p.authors)}</span>` : ""}
              </div>
              <div class="card-footer">
                <div class="card-links">
                  <button class="btn-ai" data-open-ai="${escapeHtml(key)}">&#10022; Summarize</button>
                  ${p.pubmed_url ? `<a class="ext-link" href="${escapeHtml(p.pubmed_url)}" target="_blank" rel="noopener">PubMed &nearr;</a>` : ""}
                  ${p.doi_url ? `<a class="ext-link" href="${escapeHtml(p.doi_url)}" target="_blank" rel="noopener">DOI &nearr;</a>` : ""}
                  ${p.oa_url ? `<a class="ext-link" href="${escapeHtml(p.oa_url)}" target="_blank" rel="noopener">Open Access &nearr;</a>` : ""}
                </div>
                <button class="save-btn ${saved ? "saved" : ""}" data-save-item="${escapeHtml(key)}">
                  ${saved ? "Saved" : "Save"}
                </button>
              </div>
            </div>
          </article>
        `;
      })
      .join("");

    bindCardActions(listEl, lookup);
  } catch {
    listEl.innerHTML = `<div class="empty-state">Unable to search Landmark Archive.</div>`;
  }
}

/* ---------------- Saved Library ---------------- */
function loadLocalLibrary() {
  try {
    const rawBm = localStorage.getItem(LOCAL_BOOKMARKS_KEY);
    if (rawBm) state.bookmarks = JSON.parse(rawBm);
    const rawCol = localStorage.getItem(LOCAL_COLLECTIONS_KEY);
    if (rawCol) state.collections = JSON.parse(rawCol);
  } catch {
    state.bookmarks = {};
  }
  updateSavedCountBadge();
}

function persistLocalLibrary() {
  localStorage.setItem(LOCAL_BOOKMARKS_KEY, JSON.stringify(state.bookmarks));
  localStorage.setItem(LOCAL_COLLECTIONS_KEY, JSON.stringify(state.collections));
  updateSavedCountBadge();
}

function updateSavedCountBadge() {
  $("#nav-saved-count").textContent = Object.keys(state.bookmarks).length;
}

async function toggleBookmark(key, payload, btnEl) {
  const exists = Boolean(state.bookmarks[key]);
  if (exists) {
    delete state.bookmarks[key];
    if (btnEl) {
      btnEl.classList.remove("saved");
      btnEl.textContent = "Save";
    }
    if (state.user) {
      await fetch(`/api/library/bookmarks/${encodeURIComponent(key)}`, { method: "DELETE" }).catch(() => {});
    }
    showToast("Removed from Library.");
  } else {
    const col = state.activeCollection !== "All" ? state.activeCollection : state.collections[0] || "Saved Reading";
    state.bookmarks[key] = { item_key: key, collection_name: col, payload };
    if (btnEl) {
      btnEl.classList.add("saved");
      btnEl.textContent = "Saved";
    }
    if (state.user) {
      await fetch("/api/library/bookmarks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item_key: key, collection_name: col, payload }),
      }).catch(() => {});
    }
    showToast(`Saved to ${col}.`);
  }
  persistLocalLibrary();
  if (state.activeTab === "library") renderLibrary();
}

async function addCollection() {
  const input = $("#new-collection-input");
  const name = input.value.trim();
  if (!name) return;
  if (!state.collections.includes(name)) {
    state.collections.push(name);
    persistLocalLibrary();
    if (state.user) {
      await fetch("/api/library/collections", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      }).catch(() => {});
    }
  }
  input.value = "";
  state.activeCollection = name;
  renderLibrary();
  showToast(`Collection "${name}" created.`);
}

function renderLibrary() {
  const pillsEl = $("#library-collection-pills");
  const allItems = Object.values(state.bookmarks);
  const cols = ["All", ...state.collections];

  pillsEl.innerHTML = cols
    .map((c) => {
      const cnt = c === "All" ? allItems.length : allItems.filter((b) => b.collection_name === c).length;
      const active = state.activeCollection === c ? "active" : "";
      return `<button class="pill ${active}" data-col="${escapeHtml(c)}"><span>${escapeHtml(c)}</span><span class="pill-count">${cnt}</span></button>`;
    })
    .join("");

  pillsEl.querySelectorAll(".pill").forEach((p) => {
    p.addEventListener("click", () => {
      state.activeCollection = p.dataset.col;
      renderLibrary();
    });
  });

  const filtered =
    state.activeCollection === "All"
      ? allItems
      : allItems.filter((b) => b.collection_name === state.activeCollection);

  const listEl = $("#library-list");
  if (!filtered.length) {
    listEl.innerHTML = `<div class="empty-state">No saved papers yet. Click Save on any article to build your reading list.</div>`;
    return;
  }

  const lookup = {};
  listEl.innerHTML = filtered
    .map((bm) => {
      const p = bm.payload || {};
      lookup[bm.item_key] = p;
      const yearOrDate = p.published_date ? formatDate(p.published_date) : p.year || "";
      return `
        <article class="article-card" data-key="${escapeHtml(bm.item_key)}">
          <div>
            <div class="card-kicker">
              <span>${escapeHtml(bm.collection_name)}</span>
              ${p.subspecialty ? `<span class="kicker-muted">&middot; ${escapeHtml(p.subspecialty)}</span>` : ""}
            </div>
            <h3 class="article-title" data-open-ai="${escapeHtml(bm.item_key)}">${escapeHtml(p.title || "Untitled")}</h3>
            <div class="article-meta">
              <span class="journal-name">${escapeHtml(p.journal || "")}</span>
              ${yearOrDate ? `<span>&middot;</span><span>${escapeHtml(String(yearOrDate))}</span>` : ""}
            </div>
          </div>
          <div class="card-footer">
            <div class="card-links">
              <button class="btn-ai" data-open-ai="${escapeHtml(bm.item_key)}">&#10022; Summarize</button>
              <select class="select-input" style="padding:0.25rem 0.5rem;font-size:0.74rem;" data-move-key="${escapeHtml(bm.item_key)}">
                ${state.collections
                  .map((c) => `<option value="${escapeHtml(c)}" ${c === bm.collection_name ? "selected" : ""}>${escapeHtml(c)}</option>`)
                  .join("")}
              </select>
            </div>
            <button class="save-btn saved" data-save-item="${escapeHtml(bm.item_key)}">Remove</button>
          </div>
        </article>
      `;
    })
    .join("");

  bindCardActions(listEl, lookup);
  listEl.querySelectorAll("[data-move-key]").forEach((sel) => {
    sel.addEventListener("change", async () => {
      const k = sel.dataset.moveKey;
      if (state.bookmarks[k]) {
        state.bookmarks[k].collection_name = sel.value;
        persistLocalLibrary();
        if (state.user) {
          await fetch("/api/library/bookmarks", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(state.bookmarks[k]),
          }).catch(() => {});
        }
        renderLibrary();
      }
    });
  });
}

function exportBibtex() {
  const items = Object.values(state.bookmarks);
  if (!items.length) return showToast("Save at least one paper first.");
  const bib = items
    .map((bm, i) => {
      const p = bm.payload || {};
      const year = p.year || (p.published_date ? p.published_date.slice(0, 4) : "2026");
      return `@article{nsgyhub_${year}_${i + 1},\n  title = {${p.title || ""}},\n  author = {${p.authors || ""}},\n  journal = {${p.journal || ""}},\n  year = {${year}},\n  doi = {${p.doi || ""}}\n}`;
    })
    .join("\n\n");
  const blob = new Blob([bib], { type: "application/x-bibtex;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "neurosurgery-hub-library.bib";
  a.click();
  URL.revokeObjectURL(url);
  showToast("Exported BibTeX.");
}

function copyAmaCitations() {
  const items = Object.values(state.bookmarks);
  if (!items.length) return showToast("Save at least one paper first.");
  const ama = items
    .map((bm, i) => {
      const p = bm.payload || {};
      const year = p.year || (p.published_date ? p.published_date.slice(0, 4) : "");
      return `${i + 1}. ${p.authors || "Authors"}. ${p.title || ""}. ${p.journal || ""}. ${year}.${p.doi ? ` doi:${p.doi}` : ""}`;
    })
    .join("\n");
  navigator.clipboard.writeText(ama).then(() => showToast("Copied AMA citations."));
}

/* ---------------- Daily 07:00 Digest ---------------- */
function getSelectedDigestSubspecialties() {
  const checked = $$("input[name='digest_sub']:checked").map((el) => el.value);
  if (checked.length === SUBSPECIALTIES.length || checked.length === 0) return ["ALL"];
  return checked;
}

function refreshDigestPreview() {
  const subs = getSelectedDigestSubspecialties().join(",");
  const name = encodeURIComponent($("#digest-name").value.trim());
  $("#digest-preview-frame").src = `/api/digest/preview?subspecialties=${encodeURIComponent(subs)}&name=${name}`;
}

async function subscribeDigest(e) {
  e.preventDefault();
  const feedback = $("#digest-feedback");
  const email = $("#digest-email").value.trim();
  const full_name = $("#digest-name").value.trim();
  const subspecialties = getSelectedDigestSubspecialties();

  try {
    const res = await fetch("/api/digest/subscribe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, full_name, subspecialties }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Subscription failed");
    feedback.textContent =
      data.delivery_mode === "resend_live"
        ? `Subscribed ${data.email}. Next briefing arrives at 07:00 CET.`
        : `Saved for ${data.email} (07:00 CET). Add RESEND_API_KEY in .env to enable live email dispatch.`;
    feedback.classList.remove("hidden");
    showToast("Digest subscription saved.");
  } catch (err) {
    feedback.textContent = err.message;
    feedback.classList.remove("hidden");
  }
}

/* ---------------- Optional Authentication ---------------- */
async function checkAuth() {
  try {
    const res = await fetch("/api/auth/me");
    const data = await res.json();
    setUser(data.user);
    if (data.user) await syncServerLibrary();
  } catch {
    setUser(null);
  }
}

function setUser(user) {
  state.user = user;
  if (user) {
    $("#auth-open-btn").classList.add("hidden");
    $("#user-pill").classList.remove("hidden");
    $("#user-pill-name").textContent = user.full_name || user.email;
    $("#library-sync-subtitle").textContent = `Signed in as ${user.email}. Your collections are synced.`;
  } else {
    $("#auth-open-btn").classList.remove("hidden");
    $("#user-pill").classList.add("hidden");
    $("#library-sync-subtitle").textContent = "Saved locally in your browser. Sign in optionally to sync collections across devices.";
  }
}

async function syncServerLibrary() {
  try {
    const res = await fetch("/api/library");
    const data = await res.json();
    if (!data.authenticated) return;
    if (data.collections && data.collections.length) {
      state.collections = Array.from(new Set([...data.collections, ...state.collections]));
    }
    (data.bookmarks || []).forEach((bm) => {
      state.bookmarks[bm.item_key] = bm;
    });
    persistLocalLibrary();
    renderLibrary();
  } catch {}
}

function openAuthModal(mode) {
  setAuthMode(mode);
  $("#auth-error").classList.add("hidden");
  $("#auth-modal").classList.remove("hidden");
}

function closeAuthModal() {
  $("#auth-modal").classList.add("hidden");
}

function setAuthMode(mode) {
  state.authMode = mode;
  $$(".auth-tab").forEach((t) => t.classList.toggle("active", t.dataset.authMode === mode));
  $("#auth-name-group").classList.toggle("hidden", mode !== "register");
  $("#auth-submit-btn").textContent = mode === "register" ? "Create Account" : "Sign In";
}

async function submitAuthForm(e) {
  e.preventDefault();
  const errEl = $("#auth-error");
  errEl.classList.add("hidden");
  const endpoint = state.authMode === "register" ? "/api/auth/register" : "/api/auth/login";
  const body = {
    email: $("#auth-email").value.trim(),
    password: $("#auth-password").value,
    full_name: $("#auth-name").value.trim(),
  };

  try {
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Authentication failed");
    setUser(data.user);
    closeAuthModal();
    await syncServerLibrary();
    showToast(`Signed in as ${data.user.full_name || data.user.email}.`);
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
}

async function logout() {
  await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
  setUser(null);
  showToast("Signed out.");
}

/* ---------------- Utilities ---------------- */
function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatDate(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso + "T00:00:00");
    return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  } catch {
    return iso;
  }
}

function formatCompactNumber(n) {
  const num = Number(n || 0);
  if (num >= 1000) return (num / 1000).toFixed(1).replace(/\.0$/, "") + "k";
  return String(num);
}

let toastTimer = null;
function showToast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2800);
}
