/* Home page: hero search with the site switch, the library row (titles with
   episodes waiting online), browse rows, the status strip and the download
   modal. */

(function () {
  const el = (id) => document.getElementById(id);

  const searchInput = el("searchInput");
  const searchBtn = el("searchBtn");
  const randomBtn = el("randomBtn");
  const searchSpinner = el("searchSpinner");
  const resultsGrid = el("results");
  const browse = el("browse");
  const pageRoot = document.querySelector(".v3home");
  const searchClear = el("searchClear");
  const genreBar = el("genreBar");
  const genreList = el("genreList");
  const genreMore = el("genreMore");
  const genreMoreBtn = el("genreMoreBtn");

  const seriesOverlay = el("seriesOverlay");
  const seriesLoading = el("seriesLoading");
  const seriesContent = el("seriesContent");
  const languageSelect = el("languageSelect");
  const providerSelect = el("providerSelect");
  const languageProviderRow = el("languageProviderRow");
  const mangaFireRow = el("mangaFireRow");
  const customPathRow = el("customPathRow");
  const customPathSelect = el("customPathSelect");
  const autosyncRow = el("autosyncRow");
  const autosyncExclude = el("autosyncExclude");
  const accordion = el("seasonAccordion");
  const episodeSpinner = el("episodeSpinner");
  const selectAll = el("selectAll");
  const downloadSelectedBtn = el("downloadSelectedBtn");
  const downloadAllBtn = el("downloadAllBtn");

  const siteButtons = Array.from(document.querySelectorAll(".segmented-btn"));

  // Browse rows are cached per process on the server, refresh occasionally here
  const BROWSE_REFRESH_MS = 300000;
  // Browser verification can take longer than a normal HTTP request.
  const MOFLIX_TIMEOUT_MS = 120000;

  const SEARCH_PLACEHOLDERS = {
    aniworld: "Search AniWorld...",
    sto: "Search SerienStream...",
    burningseries: "Search BurningSeries...",
    megakino: "Search MegaKino...",
    moflix: "Search Moflix...",
    kinox: "Search Kinox...",
    filmpalast: "Search FilmPalast...",
    filmo: "Search Filmo...",
    mediathek: "Search ARD, ZDF, ARTE...",
    archive: "Search Internet Archive...",
    htv: "Search Hanime...",
    hentaitv: "Search HentaiTV...",
    hentaihaven: "Search HentaiHaven...",
    mangafire: "Search MangaFire..."
  };

  const LANGUAGE_BADGES = {
    "German Dub": { flags: ["de"], text: "Dub", css: "badge-german-dub" },
    "German Sub": { flags: ["jp", "de"], text: "Sub", css: "badge-german-sub" },
    "English Dub": { flags: ["gb"], text: "Dub", css: "badge-english-dub" },
    "English Sub": { flags: ["jp", "gb"], text: "Sub", css: "badge-english-sub" },
    Japanese: { flags: ["jp"], text: "Dub", css: "badge-german-dub" }
  };

  // Any site can be switched off in the settings, so the page opens on the
  // first tab that is actually there rather than on a fixed one
  const firstSite = () => (siteButtons[0] ? siteButtons[0].dataset.site : "aniworld");

  let currentSite = firstSite();
  let downloadedFolders = [];
  let unnumberedFolders = [];
  let downloadedImdb = new Set();
  let downloadedShows = [];
  let customPaths = [];

  // Open series state
  let openToken = 0;
  let seriesUrl = "";
  let seriesTitle = "";
  let seasons = [];
  let episodeCache = {};
  let episodeLoads = {};
  let availableProviders = null;

  // Sites that stream from their own player with a single track, so there is
  // no language or hoster to choose
  const FIXED_STREAMS = {
    "hanime.tv": { language: "Japanese", provider: "HanimeTV" },
    "hentai.tv": { language: "English Sub", provider: "HentaiTV" },
    "hentaihaven.xxx": { language: "English Sub", provider: "HentaiHaven" }
  };

  function fixedStream(url) {
    try {
      return FIXED_STREAMS[new URL(url).hostname.replace(/^www\./, "")] || null;
    } catch (e) {
      return null;
    }
  }

  const isMangaFire = (url) => url.includes("mangafire.to/");

  /* ===== Site switch =====
     A radio group of pills. Arrow keys move between them like real radios,
     only the checked one sits in the tab order. */
  function switchSite(site) {
    currentSite = site;
    document.body.dataset.site = site;
    siteButtons.forEach((btn) => {
      const on = btn.dataset.site === site;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-checked", on ? "true" : "false");
      btn.tabIndex = on ? 0 : -1;
      // On a phone the row scrolls sideways; never move the page itself
      if (on) btn.parentElement.scrollLeft = btn.offsetLeft - btn.parentElement.offsetLeft - 40;
    });
    {
      const name = (SEARCH_PLACEHOLDERS[site] || "Search...").replace(/^Search\s*/, "").replace(/\.\.\.$/, "");
      searchInput.placeholder = name
        ? t("index.search_on", "Search {site}...").replace("{site}", name)
        : t("index.search_any", "Search...");
    }
    randomBtn.hidden = site !== "aniworld";
    resultsGrid.innerHTML = "";
    searchInput.value = "";
    syncClear();
    resetGenre();
    updateGenreBar();
    showBrowseRows();
  }

  siteButtons.forEach((btn, index) => {
    btn.addEventListener("click", () => switchSite(btn.dataset.site));
    btn.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      const next = siteButtons[(index + step + siteButtons.length) % siteButtons.length];
      next.focus();
      switchSite(next.dataset.site);
    });
  });

  // Search results and genre pages take the place of the rows below the hero
  function setBrowsing(on) {
    browse.hidden = !on;
    if (pageRoot) pageRoot.classList.toggle("is-searching", !on);
  }

  /* ===== Browse rows ===== */
  const browseState = {};

  function visibleSections() {
    return Array.from(browse.querySelectorAll(".browse-section")).filter((section) =>
      section.dataset.sites.split(",").includes(currentSite)
    );
  }

  function showBrowseRows() {
    setBrowsing(true);
    browse.querySelectorAll(".browse-section").forEach((section) => {
      section.hidden = !section.dataset.sites.split(",").includes(currentSite);
    });
    visibleSections().forEach((section) => loadRow(section));
  }

  function rowError(error) {
    return /requires verification/.test(error.message)
      ? t("index.row_verification", "The site is asking for verification right now. Please try again later.")
      : error.message;
  }

  async function loadRow(section, force) {
    const key = section.dataset.row;
    const state = browseState[key] || (browseState[key] = { loadedAt: 0, pending: null });
    if (state.pending) return state.pending;
    if (!force && Date.now() - state.loadedAt < BROWSE_REFRESH_MS) return;

    const grid = section.querySelector(".browse-grid");
    if (!grid.children.length) {
      grid.innerHTML = `<div class="empty-state">${t("common.loading", "Loading...")}</div>`;
    }

    state.pending = apiFetch(`/api/${key.replace(/_/g, "-")}`, {
      timeoutMs: key === "moflix_movies" ? MOFLIX_TIMEOUT_MS : undefined
    })
      .then((data) => {
        state.loadedAt = Date.now();
        renderCards(grid, data.results || []);
        // The server is still finding out which titles are only announced
        if (data.checking && (state.asked = (state.asked || 0) + 1) <= 6) {
          window.setTimeout(() => !section.hidden && !browse.hidden && loadRow(section, true), 12000);
        }
      })
      .catch((error) => {
        grid.innerHTML = `
          <div class="empty-state" role="alert">${esc(rowError(error))}</div>
          <button type="button" class="btn btn-secondary">${t("common.retry", "Try again")}</button>`;
        grid.querySelector("button").addEventListener("click", () => loadRow(section, true));
      })
      .finally(() => {
        state.pending = null;
      });
    return state.pending;
  }

  /* This has to stay the same rule as folder_matches_title on the server, or
     the badge on a card and the ticks inside it end up disagreeing. */
  const DECORATION_OPENERS = "([{";
  const DECORATION_SEPARATORS = "-\u2013\u2014_~.";

  function normalizeTitle(value) {
    return decodeEntities(value || "")
      .replace(/[\u2018\u2019]/g, "'")
      .replace(/[\u201C\u201D]/g, '"')
      .replace(/[\u2013\u2014]/g, "-")
      // the downloader strips these from folder names
      .replace(/[<>:"/\\|?*]/g, "")
      .toLowerCase()
      .replace(/\s+/g, " ")
      .trim();
  }

  function isDecoration(rest) {
    if (!rest) return true;
    if (DECORATION_OPENERS.includes(rest[0])) return true;
    if (DECORATION_SEPARATORS.includes(rest[0])) {
      const tail = rest.slice(1).trimStart();
      return Boolean(tail) && (/[0-9]/.test(tail[0]) || DECORATION_OPENERS.includes(tail[0]));
    }
    return false;
  }

  /* A film site names the cut behind the title, "Fast & Furious 7 (Extended)".
     The badge answers "do I have this film", so the cut does not count. */
  const CUT_LABEL =
    /\s*[([](?:extended|uncut|unrated|remastered|director'?s cut|kinofassung)(?: (?:cut|edition|version))?[)\]]\s*$/;

  /* Some sites name the IMDb number of a film. The same number is the same film
     whatever it is called, another number is another one ("Hellboy" 2004/2019).
     Only folders without a number are then still compared by title. */
  /* MegaKino has a page per season, "Hijack - 2 Staffel" */
  const SEASON_LABEL = /\s*[-\u2013]?\s*(?:\bstr?af+el\s*(\d+)|\b(\d+)\.?\s*str?af+el)\s*$/i;

  function isDownloaded(title, imdb) {
    const season = SEASON_LABEL.exec(title);
    if (season) {
      const show = title.slice(0, season.index);
      const number = Number(season[1] || season[2]);
      return downloadedShows.some((entry) =>
        entry.seasons.includes(number) && entry.names.some((name) => holdsTitle(name, normalizeTitle(show))));
    }
    if (imdb && downloadedImdb.has(imdb)) return true;
    const folders = imdb ? unnumberedFolders : downloadedFolders;
    const normalized = normalizeTitle(title).replace(CUT_LABEL, "");
    if (!normalized) return false;
    return folders.some((folder) => holdsTitle(folder, normalized));
  }

  function holdsTitle(folder, normalized) {
    const name = normalizeTitle(folder);
    if (!normalized || !name.startsWith(normalized)) return false;
    return isDecoration(name.slice(normalized.length).trimStart());
  }

  /* "2027-01-10" as a day; "" when there is none or it has passed already */
  function releaseDay(day, options) {
    const date = new Date(`${day}T12:00:00`);
    if (!day || Number.isNaN(date.getTime())) return "";
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    if (date < today) return "";
    return date.toLocaleDateString(window.UI_LANGUAGE === "de" ? "de-DE" : "en-GB", options);
  }

  function upcomingBadge(day) {
    // The year only matters when the day is far away
    const far = new Date(`${day}T12:00:00`) - Date.now() > 300 * 86400000;
    const short = releaseDay(day, { day: "numeric", month: "short", ...(far ? { year: "numeric" } : {}) });
    const label = short
      ? t("index.upcoming_from", "From {day}").replace("{day}", short)
      : t("index.upcoming", "Announced");
    return `<span class="upcoming-badge"><i class="fa-regular fa-clock" aria-hidden="true"></i> ${esc(label)}</span>`;
  }

  function upcomingText(day) {
    const long = releaseDay(day, { day: "numeric", month: "long", year: "numeric" });
    return long
      ? t("index.upcoming_on", "Announced for {day}").replace("{day}", long)
      : t("index.upcoming", "Announced");
  }

  const isUpcoming = (item) => typeof item.upcoming === "string";

  function renderCards(grid, items) {
    if (!items.length) {
      grid.innerHTML = `<div class="empty-state">${t("index.no_results", "No results found.")}</div>`;
      return;
    }

    grid.innerHTML = items
      .map((item) => {
        const title = decodeEntities(item.title);
        const badge = isDownloaded(title, item.imdb_id)
          ? '<span class="downloaded-badge">&#10003;</span>'
          : isUpcoming(item)
            ? upcomingBadge(item.upcoming)
            : "";
        const subtitle = item.genre
          ? `<span class="subtitle">${esc(item.genre)}</span>`
          : "";
        // A button, so the card is reachable by keyboard; it opens the
        // download dialog, hence the plus
        return `
          <button type="button" class="poster-card${isUpcoming(item) ? " is-upcoming" : ""}" data-url="${esc(item.url)}">
            ${badge}
            <img src="${esc(item.poster_url || "")}" alt="" loading="lazy" />
            <span class="info">
              <span class="info-text">
                <span class="title" title="${esc(title)}">${esc(title)}</span>
                ${subtitle}
              </span>
              <span class="poster-add" aria-hidden="true"><i class="fa-solid fa-plus"></i></span>
            </span>
          </button>`;
      })
      .join("");
  }

  document.addEventListener("click", (event) => {
    const card = event.target.closest(".poster-card");
    if (card && card.dataset.url) openSeries(card.dataset.url);
  });

  /* ===== Genres =====
     Every site that has genre pages of its own gets the chip bar, GENRE_SITES
     says which those are. Picking a genre takes over the results grid so the
     chips stay reachable and you can hop straight to the next one. */
  const genreChips = {};
  let activeGenre = null;
  let activeGenreSite = null;
  let genrePage = 1;
  let genreItems = [];
  let genreLoading = 0; // view token of the genre page being loaded, 0 = none

  function updateGenreBar() {
    genreList.innerHTML = "";
    genreBar.hidden = !(window.GENRE_SITES || []).includes(currentSite);
    if (!genreBar.hidden) loadGenres(currentSite);
  }

  async function loadGenres(site) {
    if (genreChips[site]) {
      genreList.innerHTML = genreChips[site];
      return;
    }

    genreList.innerHTML =
      `<span class="genre-hint">${t("common.loading", "Loading...")}</span>`;
    try {
      const data = await apiFetch(`/api/genres?site=${encodeURIComponent(site)}`);
      genreChips[site] = (data.genres || [])
        .map(
          (genre) =>
            `<button type="button" class="genre-chip" role="listitem"
               data-slug="${esc(genre.slug)}">${esc(genre.name)}</button>`
        )
        .join("");
    } catch (error) {
      // the bar is a shortcut, not the only way in, so it steps aside quietly
      if (site === currentSite) {
        genreList.innerHTML = "";
        genreBar.hidden = true;
      }
      return;
    }
    // a slow list can land after the user already moved on to another site
    if (site === currentSite) genreList.innerHTML = genreChips[site];
  }

  // Every switch of the result view (site, genre, search, back to browse)
  // gets a new token; an answer that arrives for an older one is dropped.
  let viewToken = 0;

  function resetGenre() {
    viewToken += 1;
    // a request of the previous view may still hold these
    genreLoading = 0;
    searchSpinner.classList.remove("active");
    searchBtn.disabled = false;
    activeGenre = null;
    activeGenreSite = null;
    genreItems = [];
    genreMore.hidden = true;
    genreList
      .querySelectorAll(".genre-chip.active")
      .forEach((chip) => chip.classList.remove("active"));
  }

  // Back to the site's default view: no genre open, chips and browse rows back
  function clearGenre() {
    resetGenre();
    resultsGrid.innerHTML = "";
    updateGenreBar();
    showBrowseRows();
  }

  genreList.addEventListener("click", (event) => {
    const chip = event.target.closest(".genre-chip");
    if (!chip) return;
    // clicking the open genre again goes back to the browse rows
    if (chip.dataset.slug === activeGenre) {
      clearGenre();
      return;
    }
    resetGenre();
    activeGenre = chip.dataset.slug;
    activeGenreSite = currentSite;
    chip.classList.add("active");
    searchInput.value = "";
    syncClear();
    setBrowsing(false);
    resultsGrid.innerHTML = "";
    loadGenrePage(1);
  });

  genreMoreBtn.addEventListener("click", () => loadGenrePage(genrePage + 1));

  async function loadGenrePage(page) {
    if (genreLoading === viewToken || !activeGenre) return;
    const token = viewToken;
    const slug = activeGenre;
    const site = activeGenreSite;
    genreLoading = token;
    genreMoreBtn.disabled = true;
    if (page === 1) searchSpinner.classList.add("active");

    try {
      const data = await apiFetch(
        `/api/genre?site=${encodeURIComponent(site)}` +
          `&slug=${encodeURIComponent(slug)}&page=${page}`
      );
      // a slow page can land after the user already moved on
      if (token !== viewToken || slug !== activeGenre || site !== activeGenreSite) return;
      genrePage = page;
      genreItems = genreItems.concat(data.results || []);
      renderCards(resultsGrid, genreItems);
      // serienstream and burningseries list no posters, fill them in per card
      loadMissingPosters();
      genreMore.hidden = !data.has_more;
    } catch (error) {
      if (token !== viewToken) return;
      showToast(`${t("browse.genre_failed", "Could not load genre")}: ${error.message}`);
      if (page === 1) clearGenre();
    } finally {
      if (token === viewToken) {
        genreLoading = 0;
        genreMoreBtn.disabled = false;
        searchSpinner.classList.remove("active");
      }
    }
  }

  /* ===== Search ===== */
  async function doSearch() {
    syncClear();
    const keyword = searchInput.value.trim();
    // submitting an empty box is the way back out of a search
    if (!keyword) {
      clearGenre();
      return;
    }

    resetGenre();
    const token = viewToken;
    // the chips discover what a site has, a hit list is not that, so they go
    // with the browse rows and come back with them
    genreBar.hidden = true;
    searchBtn.disabled = true;
    searchSpinner.classList.add("active");
    resultsGrid.innerHTML = "";
    setBrowsing(false);

    try {
      const data = await apiSend("/api/search", "POST", { keyword, site: currentSite }, {
        timeoutMs: currentSite === "moflix" ? MOFLIX_TIMEOUT_MS : undefined
      });
      // an older search (or a genre picked meanwhile) must not overwrite this
      if (token !== viewToken) return;
      renderCards(resultsGrid, data.results || []);
      loadMissingPosters();
    } catch (error) {
      if (token !== viewToken) return;
      showToast(`${t("index.search_failed", "Search failed")}: ${error.message}`);
    } finally {
      if (token === viewToken) {
        searchBtn.disabled = false;
        searchSpinner.classList.remove("active");
      }
    }
  }

  // serienstream and burningseries give no posters, fetch them per card. One
  // request per card is enough of a round trip to keep the answers around: a
  // genre's "Load more" re-renders every card that is already on screen.
  const posterCache = {};

  function loadMissingPosters() {
    // these come with their pictures; a blank one has none to fetch
    if (["mediathek", "archive"].includes(currentSite)) return;
    resultsGrid.querySelectorAll(".poster-card").forEach(async (card) => {
      const image = card.querySelector("img");
      if (image.getAttribute("src")) return;
      const url = card.dataset.url;
      if (posterCache[url]) {
        image.src = posterCache[url];
        return;
      }
      try {
        const data = await apiFetch(`/api/series?url=${encodeURIComponent(url)}`);
        if (data.poster_url) {
          posterCache[url] = data.poster_url;
          image.src = data.poster_url;
        }
      } catch (e) {
        /* a missing poster is not worth reporting */
      }
    });
  }

  searchBtn.addEventListener("click", doSearch);
  searchInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") doSearch();
  });

  // The little cross in the box: empty it and go back to the rows
  function syncClear() {
    if (searchClear) searchClear.hidden = !searchInput.value;
  }
  searchInput.addEventListener("input", syncClear);
  if (searchClear) {
    searchClear.addEventListener("click", () => {
      searchInput.value = "";
      syncClear();
      clearGenre();
      searchInput.focus();
    });
  }

  randomBtn.addEventListener("click", async () => {
    randomBtn.disabled = true;
    try {
      const data = await apiFetch(`/api/random?site=${currentSite}`);
      openSeries(data.url);
    } catch (error) {
      showToast(error.message);
    } finally {
      randomBtn.disabled = false;
    }
  });

  /* ===== Custom paths ===== */
  async function loadCustomPaths() {
    try {
      const data = await apiFetch("/api/custom-paths");
      customPaths = data.paths || [];
    } catch (e) {
      customPaths = [];
    }

    customPathRow.hidden = customPaths.length === 0;
    customPathSelect.innerHTML = `<option value="">${t("index.default", "Default")}</option>`;
    customPaths.forEach((path) => {
      const option = document.createElement("option");
      option.value = String(path.id);
      option.textContent = path.name;
      customPathSelect.appendChild(option);
    });

    // The person's own choice first, then a path marked as the default for this site
    const preferred = customPaths.find((path) => path.id === window.OWN_PATH_ID) ||
      customPaths.find((path) => (path.default_sites || "").split(",").includes(currentSite));
    customPathSelect.value = preferred ? String(preferred.id) : "";
  }

  async function loadDownloadedFolders() {
    try {
      const data = await apiFetch("/api/downloaded-folders");
      downloadedFolders = data.folders || [];
      unnumberedFolders = data.unnumbered || downloadedFolders;
      downloadedImdb = new Set(data.imdb || []);
      downloadedShows = data.shows || [];
    } catch (e) {
      downloadedFolders = [];
      unnumberedFolders = [];
      downloadedImdb = new Set();
      downloadedShows = [];
    }
  }

  /* ===== Series modal ===== */
  // Skeleton while loading, real content only once everything is in
  function showSkeleton(loading) {
    seriesLoading.hidden = !loading;
    seriesContent.hidden = loading;
  }

  function resetModal() {
    el("seriesPoster").removeAttribute("src");
    el("seriesTitle").textContent = "";
    el("seriesGenres").textContent = "";
    el("seriesYear").textContent = "";
    el("seriesDesc").textContent = "";
    accordion.innerHTML = "";
    selectAll.checked = false;
    selectAll.disabled = false;
    episodeCache = {};
    episodeLoads = {};
    availableProviders = null;
    downloadSelectedBtn.disabled = downloadBusy;
    downloadAllBtn.disabled = downloadBusy;
  }

  function rebuildLanguageOptions() {
    const languages = (
      window.SITE_LANGUAGES[currentSite] || window.SITE_LANGUAGES.aniworld
    ).filter((language) => !(window.ENGLISH_SUB_DISABLED && language === "English Sub"));
    languageSelect.innerHTML = languages
      .map((language) => `<option value="${esc(language)}">${esc(language)}</option>`)
      .join("");
    if (languages.includes(window.DEFAULT_LANGUAGE)) {
      languageSelect.value = window.DEFAULT_LANGUAGE;
    }
  }

  function fillProviderSelect(providers) {
    providerSelect.innerHTML = providers
      .map((name) => `<option value="${esc(name)}">${esc(name)}</option>`)
      .join("");
    providerSelect.value = providers.includes("VOE") ? "VOE" : providers[0] || "";
  }

  function updateProviderSelect() {
    const forLanguage = availableProviders && availableProviders[languageSelect.value];
    if (forLanguage && forLanguage.length) {
      fillProviderSelect(forLanguage);
    } else if (!["megakino", "moflix"].includes(currentSite)) {
      fillProviderSelect(window.STATIC_PROVIDERS);
    } else {
      providerSelect.innerHTML = "";
    }
  }

  // Hide language options the title does not actually offer. The probe only
  // sees the first episode, so this can be switched off in the settings.
  function restrictLanguages() {
    if (!availableProviders || window.SHOW_ALL_LANGUAGES) return;
    const offered = Object.keys(availableProviders);
    if (!offered.length) return;

    const previous = languageSelect.value;
    Array.from(languageSelect.options).forEach((option) => {
      option.hidden = !offered.includes(option.value);
    });

    const visible = Array.from(languageSelect.options).filter((option) => !option.hidden);
    if (visible.length && !visible.some((option) => option.value === previous)) {
      languageSelect.value = visible[0].value;
    }
  }

  // BurningSeries can list a language starting partway through a season.
  // Probe one real URL per language, including newly opened seasons.
  async function loadBurningSeriesProviders(episodes, token) {
    if (!availableProviders) availableProviders = {};
    const providers = availableProviders;
    let refresh = false;
    for (const { value: language } of languageSelect.options) {
      if (token !== openToken) return;
      if (providers[language]) continue;
      const episode = episodes.find((ep) => ep.language_urls?.[language]);
      if (!episode) continue;

      providers[language] = [];
      const params = new URLSearchParams({ url: episode.language_urls[language], language });
      try {
        const data = await apiFetch(`/api/providers?${params}`);
        providers[language] = data.providers[language] || [];
        if (language === languageSelect.value) refresh = true;
      } catch (e) {
        // Keep the listed language selectable with the static provider list.
      }
    }
    if (token !== openToken) return;
    const previous = languageSelect.value;
    restrictLanguages();
    if (refresh || previous !== languageSelect.value) updateProviderSelect();
  }

  async function fetchProviders(episodeUrl, token) {
    try {
      const data = await apiFetch(`/api/providers?url=${encodeURIComponent(episodeUrl)}`);
      if (token !== openToken) return;
      availableProviders = data.providers || null;
      restrictLanguages();
      updateProviderSelect();
    } catch (e) {
      // keep the static provider list when the probe fails
    }
  }

  languageSelect.addEventListener("change", updateProviderSelect);

  async function openSeries(url) {
    const token = ++openToken;
    seriesUrl = url;
    seriesTitle = "";
    resetModal();
    showSkeleton(true);
    openModal("seriesOverlay");

    const fixed = fixedStream(url);
    const manga = isMangaFire(url);
    languageProviderRow.hidden = Boolean(fixed) || manga;
    mangaFireRow.hidden = !manga;
    if (!fixed && !manga) {
      rebuildLanguageOptions();
      fillProviderSelect(["megakino", "moflix"].includes(currentSite) ? [] : window.STATIC_PROVIDERS);
    }
    loadCustomPaths().then(() => token === openToken && loadUsualSize());
    loadAutosyncExclusion(url);
    loadWatchState(url);

    try {
      const [series, seasonData] = await Promise.all([
        apiFetch(`/api/series?url=${encodeURIComponent(url)}`),
        apiFetch(`/api/seasons?url=${encodeURIComponent(url)}${manga ? `&mangafire_format=${encodeURIComponent(el("mangaFireFormat").value)}` : ""}`)
      ]);
      if (token !== openToken) return;

      seriesTitle = series.title || "Unknown";
      el("seriesTitle").innerHTML = `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(seriesTitle)}</a>`;
      if (series.poster_url) el("seriesPoster").src = series.poster_url;
      el("seriesGenres").textContent = (series.genres || []).join(", ");
      el("seriesYear").textContent = series.release_year || "";
      el("seriesDesc").textContent = series.description || "";

      seasons = seasonData.seasons || [];
      // Wait for the first season's episodes so the list is populated on reveal
      const firstEpisodes = await buildAccordion(token);
      if (token !== openToken) return;

      // The provider probe narrows the language/provider selects, so resolve it
      // before revealing or the dropdowns would visibly change afterwards
      const announced = seasons.length === 1 && firstEpisodes.length > 0 && firstEpisodes.every(isUpcoming);
      if (announced) {
        // Nothing to download yet, the star above is what helps here
        const days = firstEpisodes.map((episode) => episode.upcoming).filter(Boolean).sort();
        el("seriesYear").innerHTML =
          `<span class="upcoming-note"><i class="fa-regular fa-clock" aria-hidden="true"></i> ${esc(upcomingText(days[0] || ""))}</span>`;
        downloadSelectedBtn.disabled = true;
        downloadAllBtn.disabled = true;
        selectAll.disabled = true;
        accordion.querySelectorAll("[data-season-all]").forEach((box) => { box.disabled = true; });
      }
      // BurningSeries is asked while its seasons load, one page per language
      if (firstEpisodes.length && !fixed && !manga && !announced && currentSite !== "burningseries") {
        await fetchProviders(firstEpisodes[0].url, token);
        if (token !== openToken) return;
      }

      showSkeleton(false);
    } catch (error) {
      if (token !== openToken) return;
      showSkeleton(false);
      // Leaving the modal blank would look like a hang
      el("seriesTitle").textContent = t("index.load_failed", "Failed to load title");
      el("seriesDesc").textContent = error.message;
      accordion.innerHTML = "";
      episodeSpinner.classList.remove("active");
      showToast(`${t("index.load_failed", "Failed to load title")}: ${error.message}`);
    }
  }

  el("mangaFireFormat").addEventListener("change", () => {
    if (isMangaFire(seriesUrl)) openSeries(seriesUrl);
  });

  // Watch list, a star that waits for the German dub
  const watchBtn = el("watchBtn");
  const watchNote = el("watchNote");
  let watched = false;

  function paintWatch(entry) {
    if (!watchBtn) return;
    watchBtn.setAttribute("aria-pressed", watched ? "true" : "false");
    watchBtn.classList.toggle("is-on", watched);
    watchBtn.querySelector("i").className = watched ? "fa-solid fa-star" : "fa-regular fa-star";
    el("watchLabel").textContent = watched
      ? t("index.watching", "On the watch list")
      : t("index.watch", "Notify me when it is out in German");
    let note = "";
    if (watched && entry) {
      note = entry.found_at
        ? t("index.watch_found", "Out in German, {n} episodes queued. New ones follow on their own.", { n: entry.queued_count })
        : t("index.watch_waiting", "Checked every few hours. As soon as episodes are out in German, you get a push and they are downloaded.");
    }
    watchNote.textContent = note;
    watchNote.hidden = !note;
  }

  async function loadWatchState(url) {
    if (!watchBtn) return;
    watchBtn.hidden = true;
    watchNote.hidden = true;
    try {
      const data = await apiFetch(`/api/watchlist/state?url=${encodeURIComponent(url)}`);
      if (url !== seriesUrl || !data.supported) return;
      watched = Boolean(data.watched);
      paintWatch(data.entry);
      watchBtn.hidden = false;
    } catch (e) {
      watchBtn.hidden = true;
    }
  }

  if (watchBtn) {
    watchBtn.addEventListener("click", async () => {
      watchBtn.disabled = true;
      try {
        const data = await apiSend("/api/watchlist", "POST", {
          series_url: seriesUrl,
          title: seriesTitle,
          poster_url: el("seriesPoster").getAttribute("src") || "",
          custom_path_id: customPathSelect.value || null,
          watched: !watched
        });
        watched = Boolean(data.watched);
        paintWatch(data.entry);
        showToast(
          watched
            ? t("index.watch_added", "Watching. You get a push once it is out in German.")
            : t("index.watch_removed", "Removed from the watch list")
        );
      } catch (error) {
        showToast(error.message);
      } finally {
        watchBtn.disabled = false;
      }
    });
  }

  // Only meaningful for aniworld titles, that is all Auto-Sync looks at
  async function loadAutosyncExclusion(url) {
    if (!autosyncRow) return;
    autosyncRow.hidden = true;
    if (!window.AUTOSYNC_ENABLED || !url.includes("aniworld.to/")) return;
    try {
      const data = await apiFetch(
        `/api/autosync/excluded?url=${encodeURIComponent(url)}`
      );
      autosyncExclude.checked = Boolean(data.excluded);
      autosyncRow.hidden = false;
    } catch (e) {
      autosyncRow.hidden = true;
    }
  }

  if (autosyncExclude) {
    autosyncExclude.addEventListener("change", async () => {
      try {
        await apiSend("/api/autosync/excluded", "POST", {
          series_url: seriesUrl,
          title: seriesTitle,
          excluded: autosyncExclude.checked
        });
        showToast(
          autosyncExclude.checked
            ? t("index.autosync_excluded", "Excluded from Auto-Sync")
            : t("index.autosync_included", "Included in Auto-Sync again")
        );
      } catch (error) {
        showToast(error.message);
        autosyncExclude.checked = !autosyncExclude.checked;
      }
    });
  }

  function seasonLabel(season, count) {
    const shown = typeof count === "number" ? count : season.episode_count;
    if (currentSite === "mangafire") {
      const label = season.is_volume ? t("index.volume", "Volume") : t("index.chapter", "Chapter");
      return `${label} ${season.season_number}`;
    }
    const name = season.are_movies
      ? t("index.movies", "Movies")
      : `${t("index.season", "Season")} ${season.season_number}`;
    return typeof shown === "number" ? `${name} (${shown})` : name;
  }

  // Returns the first season's episodes so the caller can wait for them
  async function buildAccordion(token) {
    accordion.innerHTML = "";
    if (!seasons.length) {
      accordion.innerHTML = `<div class="accordion-message">${t("index.no_episodes", "No episodes available.")}</div>`;
      return [];
    }

    seasons.forEach((season, index) => {
      const section = document.createElement("div");
      section.className = "season-section";
      section.dataset.index = String(index);
      section.innerHTML = `
        <div class="season-header${index === 0 ? " expanded" : ""}">
          <span class="season-label"><span class="arrow">&#9654;</span> ${esc(seasonLabel(season))}</span>
          <label class="checkbox" style="margin:0">
            <input type="checkbox" data-season-all="${index}" />
            <span>${t("index.all", "All")}</span>
          </label>
        </div>
        <div class="season-body${index === 0 ? " expanded" : ""}" id="seasonBody-${index}">
          <div class="accordion-message">${t("index.loading_episodes", "Loading episodes...")}</div>
        </div>`;
      accordion.appendChild(section);
    });

    return loadEpisodes(0, token);
  }

  function episodesUrl(season) {
    let url = `/api/episodes?url=${encodeURIComponent(season.url || seriesUrl)}`;
    // HanimeTV seasons carry no URL of their own, and MangaFire needs the series
    if (!season.url || currentSite === "mangafire") {
      url += `&series_url=${encodeURIComponent(seriesUrl)}`;
    }
    return url;
  }

  function loadEpisodes(index, token = openToken) {
    if (episodeCache[index]) return Promise.resolve(episodeCache[index]);
    if (episodeLoads[index]) return episodeLoads[index];

    const season = seasons[index];
    const body = el(`seasonBody-${index}`);
    if (!season || !body) return Promise.resolve([]);

    episodeLoads[index] = apiFetch(episodesUrl(season))
      .then(async (data) => {
        if (token !== openToken) return [];
        const episodes = data.episodes || [];
        if (currentSite === "burningseries" && episodes.length) {
          await loadBurningSeriesProviders(episodes, token);
          if (token !== openToken) return [];
        }
        episodeCache[index] = episodes;
        renderEpisodes(index, episodes);
        return episodes;
      })
      .catch(() => {
        if (token === openToken) {
          body.innerHTML = `<div class="accordion-message">${t("index.episodes_failed", "Failed to load episodes.")}</div>`;
        }
        return [];
      })
      .finally(() => {
        // Another title may be open by now, its loads are not ours to drop
        if (token === openToken) delete episodeLoads[index];
      });

    return episodeLoads[index];
  }

  function renderBadges(labels) {
    if (!labels || !labels.length) return "";
    const badges = labels
      .map((label) => {
        const badge = LANGUAGE_BADGES[label];
        if (!badge) {
          return `<span class="lang-badge">${esc(label)}</span>`;
        }
        const flags = badge.flags
          .map((flag) => `<img src="/static/flags/${flag}.svg" alt="" aria-hidden="true" />`)
          .join("");
        return `<span class="lang-badge ${badge.css}" title="${esc(label)}">${flags}${badge.text}</span>`;
      })
      .join("");
    return `<span class="lang-badges">${badges}</span>`;
  }

  function renderEpisodes(index, episodes) {
    const body = el(`seasonBody-${index}`);
    const section = accordion.querySelector(`[data-index="${index}"]`);
    if (!body || !section) return;

    if (!episodes.length) {
      body.innerHTML = `<div class="accordion-message">${t("index.no_episodes", "No episodes available.")}</div>`;
      return;
    }

    const manga = currentSite === "mangafire";
    body.innerHTML = episodes
      .map((episode) => {
        const name = manga
          ? `${t("index.page", "Page")} ${episode.page_number}`
          : episode.title_en || episode.title_de;
        const coming = isUpcoming(episode);
        const missing = coming ? upcomingText(episode.upcoming) : t("index.not_available", "[Not available]");
        const title = name
          ? `<span class="ep-title">${esc(name)}</span>`
          : `<span class="ep-title ep-title-missing">${esc(missing)}</span>`;
        const done = episode.downloaded ? '<span class="ep-done">&#10003;</span>' : "";
        const value = manga
          ? `${episode.chapter_url || episode.url}##${episode.page_number}`
          : episode.url;
        const extra = manga
          ? ` data-chapter-url="${esc(episode.chapter_url || episode.url)}" data-page="${episode.page_number}"`
          : "";

        return `
          <div class="episode-item">
            <input type="checkbox" value="${esc(value)}" data-season="${index}"${extra}${coming ? " disabled" : ""} />
            <span class="ep-num">${manga ? "P" : "E"}${episode.episode_number}</span>
            ${done}
            <div class="ep-main">${title}${coming && name ? `<span class="ep-title-missing">${esc(missing)}</span>` : ""}${renderBadges(episode.available_languages)}</div>
          </div>`;
      })
      .join("");

    // Refresh the header now that the real episode count is known
    const label = section.querySelector(".season-label");
    const allDone = episodes.every((episode) => episode.downloaded);
    label.innerHTML =
      `<span class="arrow">&#9654;</span> ${esc(seasonLabel(seasons[index], episodes.length))}` +
      (allDone ? ' <span class="ep-done">&#10003;</span>' : "");
  }

  accordion.addEventListener("click", async (event) => {
    if (event.target.closest(".checkbox")) return;
    const header = event.target.closest(".season-header");
    if (!header) return;

    const section = header.closest(".season-section");
    const index = Number(section.dataset.index);
    const body = section.querySelector(".season-body");
    if (!body.classList.contains("expanded") && !episodeCache[index]) {
      await loadEpisodes(index);
    }
    header.classList.toggle("expanded");
    body.classList.toggle("expanded");
  });

  accordion.addEventListener("change", async (event) => {
    const seasonAll = event.target.dataset.seasonAll;
    if (seasonAll !== undefined) {
      const index = Number(seasonAll);
      if (!episodeCache[index]) await loadEpisodes(index);
      el(`seasonBody-${index}`)
        .querySelectorAll("input[type=checkbox]")
        .forEach((box) => {
          box.checked = event.target.checked && !box.disabled;
        });
    }
    syncSelectAll();
  });

  /* How much room the ticked episodes will take, from earlier downloads */
  let usualSize = null;

  async function loadUsualSize() {
    usualSize = null;
    paintSize();
    if (!seriesUrl || isMangaFire(seriesUrl)) return;
    const token = openToken;
    const query = new URLSearchParams({ url: seriesUrl, language: languageSelect.value });
    if (customPathSelect.value) query.set("custom_path_id", customPathSelect.value);
    try {
      const data = await apiFetch(`/api/download/size?${query}`);
      if (token === openToken) usualSize = data;
    } catch (e) {
      // only a hint
    }
    paintSize();
  }

  function paintSize() {
    const hint = el("sizeHint");
    const n = accordion.querySelectorAll(selector(false)).length;
    hint.hidden = !n || !usualSize || !usualSize.episode;
    if (hint.hidden) return;
    const gigabytes = (bytes) =>
      `${(bytes / 1024 ** 3).toLocaleString(window.UI_LANGUAGE || undefined, { maximumFractionDigits: 1 })} GB`;
    const needed = n * usualSize.episode;
    const values = { n, size: gigabytes(needed), free: gigabytes(usualSize.free || 0) };
    const full = usualSize.free !== null && needed > usualSize.free;
    hint.classList.toggle("is-bad", full);
    hint.textContent = full
      ? t("index.size_full", "{n} selected, about {size}. Only {free} are free.", values)
      : t("index.size", "{n} selected, about {size}", values);
  }

  accordion.addEventListener("change", () => window.setTimeout(paintSize));
  customPathSelect.addEventListener("change", loadUsualSize);

  function syncSelectAll() {
    const boxes = accordion.querySelectorAll(selector(true));
    selectAll.checked = boxes.length > 0 && Array.from(boxes).every((box) => box.checked);
  }

  selectAll.addEventListener("change", async () => {
    if (selectAll.checked) await loadAllSeasons();
    accordion.querySelectorAll("input[type=checkbox]").forEach((box) => {
      box.checked = selectAll.checked && !box.disabled;
    });
    paintSize();
  });

  async function loadAllSeasons() {
    // Keep enough parallelism for a responsive modal without starting one
    // source-site request per season at the same time as a background download.
    let nextIndex = 0;
    async function worker() {
      while (nextIndex < seasons.length) {
        const index = nextIndex++;
        await loadEpisodes(index);
      }
    }
    const workerCount = Math.min(2, seasons.length);
    await Promise.all(Array.from({ length: workerCount }, () => worker()));
    // a season whose list did not load is not cached; name it instead of
    // quietly downloading everything except it
    return seasons
      .map((season, index) => (episodeCache[index] ? null : seasonLabel(season)))
      .filter(Boolean);
  }

  /* ===== Download ===== */
  function selector(all) {
    return all
      ? ".episode-item input[type=checkbox]:not(:disabled)"
      : ".episode-item input[type=checkbox]:checked";
  }

  function collectEpisodes(all) {
    const boxes = Array.from(accordion.querySelectorAll(selector(all)));
    if (currentSite !== "mangafire") return boxes.map((box) => box.value);

    // MangaFire downloads native chapters or volumes with a page selection
    const chapters = new Map();
    boxes.forEach((box) => {
      const chapter = box.dataset.chapterUrl;
      const page = Number(box.dataset.page || 0);
      if (!chapter || !page) return;
      if (!chapters.has(chapter)) chapters.set(chapter, new Set());
      chapters.get(chapter).add(page);
    });
    return Array.from(chapters.entries()).map(([url, pages]) => ({
      url,
      series_url: seriesUrl,
      selected_pages: Array.from(pages).sort((a, b) => a - b)
    }));
  }

  let downloadBusy = false;

  // BurningSeries has one page per language, and not every episode has each one.
  function inLanguage(urls, language) {
    if (currentSite !== "burningseries") return urls;
    const pages = new Map(
      Object.values(episodeCache).flat().map((ep) => [ep.url, ep.language_urls])
    );
    return urls
      .map((url) => (pages.get(url) ? pages.get(url)[language] : url))
      .filter(Boolean);
  }

  async function startDownload(all) {
    // Lock first: loading all seasons takes a while and a second click would
    // otherwise queue everything twice
    if (downloadBusy) return;
    downloadBusy = true;
    downloadAllBtn.disabled = true;
    downloadSelectedBtn.disabled = true;
    try {
      if (all) {
        episodeSpinner.classList.add("active");
        const token = openToken;
        const failed = await loadAllSeasons();
        episodeSpinner.classList.remove("active");
        if (token !== openToken) return;
        if (failed.length) {
          const question = t(
            "index.seasons_failed_confirm",
            "These could not be loaded and would be missing: {list}. Queue the rest anyway?"
          ).replace("{list}", failed.join(", "));
          if (!window.confirm(question)) return;
        }
      }

      const episodes = collectEpisodes(all);
      if (!episodes.length) {
        showToast(
          all
            ? t("index.no_episodes", "No episodes available.")
            : t("index.no_episodes_selected", "No episodes selected.")
        );
        return;
      }

      const fixed = fixedStream(seriesUrl);
      const manga = isMangaFire(seriesUrl);
      const language = fixed ? fixed.language : manga ? "MangaFire" : languageSelect.value;
      const wanted = inLanguage(episodes, language);
      const left = episodes.length - wanted.length;
      const leftOut = left
        ? t("index.language_skipped", "{count} without {language} left out")
            .replace("{count}", left)
            .replace("{language}", language)
        : "";
      if (!wanted.length) {
        showToast(leftOut);
        return;
      }
      const body = {
        episodes: wanted,
        title: seriesTitle,
        series_url: seriesUrl,
        language,
        provider: fixed ? fixed.provider : manga ? "MangaFire" : providerSelect.value
      };
      if (manga) body.mangafire_format = el("mangaFireFormat").value;
      const poster = el("seriesPoster").getAttribute("src") || "";
      if (poster && poster.length < 2000) body.poster = poster;
      if (customPathSelect.value) body.custom_path_id = Number(customPathSelect.value);

      try {
        const res = await apiSend("/api/download", "POST", body);
        if (res && res.requested) {
          showToast(
            res.through
              ? t("index.requested_through", "Added to the queue")
              : t("index.requested", "Request sent. An admin decides; see Requests for its state.")
          );
          if (window.refreshRequestBadge) window.refreshRequestBadge();
          return;
        }
        const skipped = (res && res.skipped) || 0;
        const queued = (res && res.queued) || wanted.length;
        const done = skipped
          ? t("index.queued_partial", "{queued} added, {skipped} were already in the queue")
              .replace("{queued}", queued)
              .replace("{skipped}", skipped)
          : t("index.queued_count", "{count} added to the download queue").replace(
              "{count}",
              queued
            );
        showToast([done, leftOut].filter(Boolean).join(". "));
        if (window.refreshQueue) window.refreshQueue();
      } catch (error) {
        showToast(
          error.message === "already_queued"
            ? t("index.already_queued", "Already in the queue, nothing added")
            : error.message
        );
      }
    } finally {
      episodeSpinner.classList.remove("active");
      downloadBusy = false;
      downloadAllBtn.disabled = false;
      downloadSelectedBtn.disabled = false;
    }
  }

  downloadSelectedBtn.addEventListener("click", () => startDownload(false));
  downloadAllBtn.addEventListener("click", () => startDownload(true));

  seriesOverlay.addEventListener("modal-closed", () => {
    openToken += 1;
  });

  /* ===== Library row =====
     Titles from the last completeness check that have episodes online which
     are not on disk yet, or whose language is still on its way. Admin only
     (the report is), the section is not in the page otherwise. */
  const libSection = el("homeLibrary");
  const libRow = el("homeLibraryRow");
  const libNote = el("homeLibraryNote");
  const LIB_MAX = 12;
  let libLocations = null;
  const libBusy = new Set();

  function libKey(row) {
    return `${row.where || ""}|${row.folder}`;
  }

  // The poster endpoint wants the location's path id, the report row only
  // names the location by its label
  function libPoster(row) {
    const loc = (libLocations || []).find((entry) => (entry.where || entry.label) === row.where);
    const params = new URLSearchParams();
    if (loc && loc.custom_path_id) params.set("path_id", loc.custom_path_id);
    if (loc && loc.lang_folder) params.set("lang_folder", loc.lang_folder);
    params.set("folder", row.folder);
    return `/api/library/poster?${params.toString()}`;
  }

  function libChip(row) {
    if (row.missing) {
      const text =
        row.missing === 1
          ? t("home.lib.available_one", "1 episode available")
          : t("home.lib.available_n", "{n} episodes available").replace("{n}", row.missing);
      return `<span class="v3home-chip v3home-chip-new">${esc(text)}</span>`;
    }
    const languages = row.languages || [];
    const text = languages.some((language) => /dub/i.test(language))
      ? t("home.lib.dub_pending", "Dub pending")
      : t("home.lib.lang_pending", "{lang} pending").replace("{lang}", languages.join(", ") || "?");
    return `<span class="v3home-chip v3home-chip-wait">${esc(text)}</span>`;
  }

  function libCard(row) {
    const title = row.matched_title || row.folder;
    const href = `/series?folder=${encodeURIComponent(row.folder)}&where=${encodeURIComponent(row.where || "")}`;
    const total = Number(row.online_total) || 0;
    const have = Math.min(Number(row.have) || 0, total || Infinity);
    const percent = total ? Math.round((have / total) * 100) : 0;
    const sub = total
      ? t("home.lib.on_disk", "{have} of {total} on disk")
          .replace("{have}", have)
          .replace("{total}", total)
      : "";
    const waiting = row.missing && row.waiting
      ? `<span class="v3home-libcard-wait">${esc(
          t("home.lib.waiting_n", "+{n} waiting for {lang}")
            .replace("{n}", row.waiting)
            .replace("{lang}", (row.languages || []).join(", "))
        )}</span>`
      : "";
    const queue = row.missing && row.status === "incomplete"
      ? `<button type="button" class="v3home-libcard-queue" data-folder="${esc(row.folder)}"
           data-where="${esc(row.where || "")}"${libBusy.has(libKey(row)) ? " disabled" : ""}
           aria-label="${esc(
             t("home.lib.queue_aria", "Download the missing episodes of {title}").replace("{title}", title)
           )}" title="${esc(t("home.lib.queue", "Download missing"))}">
           <i class="fa-solid fa-download" aria-hidden="true"></i>
         </button>`
      : "";
    return `
      <article class="v3home-libcard">
        <a class="v3home-libcard-link" href="${esc(href)}">
          <span class="v3home-libcard-art">
            <span class="v3home-libcard-fallback" aria-hidden="true"><i class="fa-solid fa-film"></i></span>
            <img src="${esc(libPoster(row))}" alt="" loading="lazy" decoding="async" onerror="this.remove()" />
            ${libChip(row)}
          </span>
          <span class="v3home-libcard-body">
            <span class="v3home-libcard-title" title="${esc(title)}">${esc(title)}</span>
            <span class="v3home-libcard-sub">${esc(sub)}${waiting}</span>
            ${total ? `<span class="v3home-progress" aria-hidden="true"><span style="width:${percent}%"></span></span>
            <span class="v3home-progress-num">${percent}%</span>` : ""}
          </span>
        </a>
        ${queue}
      </article>`;
  }

  function showLibNote(html) {
    libNote.innerHTML = html;
    libNote.hidden = !html;
  }

  async function loadLibraryRow() {
    if (!libSection) return;
    let data;
    try {
      if (!libLocations) {
        const locations = await apiFetch("/api/library/locations").catch(() => ({}));
        libLocations = locations.locations || [];
      }
      data = await apiFetch("/api/library/check/status");
    } catch (e) {
      // no report for this account or the call failed: the row stays away
      libSection.hidden = true;
      return;
    }
    const report = data.report;
    libSection.hidden = false;
    const link = `<a href="/library">${esc(t("home.lib.open", "Open the library"))}</a>`;
    if (!report || !Array.isArray(report.results)) {
      libRow.innerHTML = "";
      showLibNote(
        `${esc(t("home.lib.unchecked", "The library has not been checked yet."))} ${link}`
      );
      return;
    }
    const rows = report.results
      .filter((row) => row.status === "incomplete" || Number(row.waiting) > 0)
      .sort((a, b) => (b.missing || 0) - (a.missing || 0) || (b.waiting || 0) - (a.waiting || 0));
    if (!rows.length) {
      libRow.innerHTML = "";
      showLibNote(
        '<img class="v3home-libnote-art" src="/static/art/all-complete.webp" alt="" loading="lazy" />' +
          esc(t("home.lib.all_complete", "Every checked title is complete, nothing new online."))
      );
      return;
    }
    showLibNote(
      data.running ? esc(t("home.lib.running", "A check is running, the list updates when it is done.")) : ""
    );
    libRow.innerHTML = rows.slice(0, LIB_MAX).map(libCard).join("");
  }

  if (libRow) {
    libRow.addEventListener("click", async (event) => {
      const button = event.target.closest(".v3home-libcard-queue");
      if (!button) return;
      const key = `${button.dataset.where}|${button.dataset.folder}`;
      if (libBusy.has(key)) return;
      libBusy.add(key);
      button.disabled = true;
      try {
        const res = await apiSend("/api/library/queue-missing", "POST", {
          folder: button.dataset.folder,
          where: button.dataset.where
        });
        showToast(
          res.status === "queued"
            ? t("library.queued_n", "{n} episode(s) queued").replace("{n}", res.episodes)
            : res.reason ||
                (res.status === "up-to-date"
                  ? t("library.queue_uptodate", "Already complete, the list was updated")
                  : t("library.queue_nothing", "Nothing to queue"))
        );
        if (window.refreshQueue) window.refreshQueue();
        loadStatus();
      } catch (error) {
        showToast(error.message);
      } finally {
        libBusy.delete(key);
        loadLibraryRow();
      }
    });
  }

  /* ===== Status strip =====
     Queue numbers, why downloads are held back (if they are) and the free
     space of each download location. */
  const statusBar = el("homeStatus");
  const statusParts = el("homeStatusParts");
  const statusIcon = el("homeStatusIcon");

  function clock(seconds) {
    const date = new Date(seconds * 1000);
    const time = date.toLocaleTimeString(window.UI_LANGUAGE || undefined, {
      hour: "2-digit",
      minute: "2-digit"
    });
    // a time tomorrow or later gets its weekday, "23:00" alone would lie
    if (date.toDateString() === new Date().toDateString()) return time;
    const day = date.toLocaleDateString(window.UI_LANGUAGE || undefined, { weekday: "short" });
    return `${day} ${time}`;
  }

  function sizeText(gb) {
    return formatBytes(gb * 1024 ** 3);
  }

  // /api/health answers 503 when something needs a look, the body is still
  // the same JSON, so it is read either way (apiFetch would throw on it).
  // It measures every disk, which can hang on a dead network mount, so it
  // gets its own deadline and the strip does not wait for it.
  const HEALTH_TIMEOUT_MS = 8000;
  async function loadDisks() {
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS) : null;
    try {
      const response = await fetch("/api/health", controller ? { signal: controller.signal } : undefined);
      const data = await response.json();
      return Array.isArray(data.disks) ? data.disks : [];
    } catch (e) {
      return [];
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  // queue numbers and the pause state come fast, the disks may not: the
  // strip is drawn from the first two and the disks join when they arrive
  let statusSeq = 0;
  let lastDisks = [];

  async function loadStatus() {
    if (!statusBar) return;
    const seq = ++statusSeq;
    const disksPromise = loadDisks();
    const [counts, pause] = await Promise.all([
      apiFetch("/api/queue/counts").then((d) => d.counts || null).catch(() => null),
      apiFetch("/api/queue/pause").catch(() => null)
    ]);
    if (seq !== statusSeq) return;
    drawStatus(counts, pause, lastDisks);
    const disks = await disksPromise;
    if (seq !== statusSeq) return;
    lastDisks = disks;
    drawStatus(counts, pause, disks);
  }

  function drawStatus(counts, pause, disks) {
    if (!counts && !pause && !disks.length) {
      statusBar.hidden = true;
      return;
    }

    const parts = [];
    let tone = "ok";
    if (counts) {
      const queueBits = [];
      if (counts.running) {
        queueBits.push(t("home.status.running", "{n} downloading").replace("{n}", counts.running));
      }
      queueBits.push(t("home.status.waiting", "{n} waiting").replace("{n}", counts.queued || 0));
      if (counts.failed) {
        tone = "warn";
        queueBits.push(
          counts.failed === 1
            ? t("home.status.attention_one", "1 needs a look")
            : t("home.status.attention", "{n} need a look").replace("{n}", counts.failed)
        );
      }
      parts.push(`${t("home.status.queue", "Queue")}: ${queueBits.join(", ")}`);
    }

    if (pause) {
      const blocked = pause.blocked;
      if (blocked && blocked.reason === "manual") {
        tone = "pause";
        parts.push(t("home.status.paused", "Downloads paused"));
      } else if (blocked && blocked.reason === "disk") {
        tone = "pause";
        parts.push(t("home.status.disk_full", "Disk full, downloads wait"));
      } else if (blocked && blocked.reason === "window" && blocked.until) {
        tone = "pause";
        parts.push(t("home.status.next_window", "Next download window {time}").replace("{time}", clock(blocked.until)));
      } else if (blocked && blocked.reason === "throttle") {
        tone = "pause";
        parts.push(
          blocked.until
            ? t("home.status.throttled_until", "Held back by the site until {time}").replace("{time}", clock(blocked.until))
            : t("home.status.throttled", "Held back by the site")
        );
      } else if (pause.window) {
        parts.push(t("home.status.window", "Download window {window}").replace("{window}", pause.window));
      }
    }

    // libraries on the same disk share its free space: one entry per disk
    const groups = [];
    const byDevice = new Map();
    disks.forEach((disk) => {
      if (disk.free_gb === null || disk.free_gb === undefined) return;
      const key = disk.device === null || disk.device === undefined ? "label:" + disk.label : "dev:" + disk.device;
      let group = byDevice.get(key);
      if (!group) {
        group = { free_gb: disk.free_gb, low: false, labels: [] };
        byDevice.set(key, group);
        groups.push(group);
      }
      group.labels.push(disk.label);
      group.low = group.low || Boolean(disk.low);
    });
    groups.forEach((group) => {
      if (group.low) tone = "warn";
      const free = t("home.status.disk_free", "{size} free").replace("{size}", sizeText(group.free_gb));
      if (groups.length === 1) {
        parts.push(`${t("home.status.disk", "Disk")}: ${free}`);
      } else if (group.labels.length === 1) {
        parts.push(`${group.labels[0]}: ${free}`);
      } else {
        const more = t("home.status.disk_more", "+{n} more").replace("{n}", group.labels.length - 1);
        parts.push(`${group.labels[0]} ${more}: ${free}`);
      }
    });

    const icons = { ok: "fa-check", warn: "fa-triangle-exclamation", pause: "fa-pause" };
    statusBar.dataset.tone = tone;
    statusIcon.innerHTML = `<i class="fa-solid ${icons[tone]}"></i>`;
    statusParts.innerHTML = parts
      .map((part) => `<span class="v3home-status-part">${esc(part)}</span>`)
      .join("");
    statusBar.setAttribute("aria-label", `${t("home.status.label", "Download status")}: ${parts.join(", ")}`);
    statusBar.hidden = false;
  }

  const STATUS_REFRESH_MS = 30000;
  setInterval(() => {
    if (!document.hidden) loadStatus();
  }, STATUS_REFRESH_MS);

  /* ===== Boot ===== */
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    visibleSections().forEach((section) => loadRow(section));
    loadStatus();
  });

  loadLibraryRow();
  loadStatus();

  loadDownloadedFolders().then(() => {
    switchSite(firstSite());
    openLinkedTitle();
  });

  // "/?site=filmo&open=<page>" from the film series of the library: the title's
  // download dialog, nothing is queued before its button is pressed
  function openLinkedTitle() {
    const params = new URLSearchParams(window.location.search);
    const url = params.get("open") || "";
    if (!url) return;
    const site = params.get("site") || "";
    params.delete("open");
    params.delete("site");
    const rest = params.toString();
    history.replaceState(null, "", window.location.pathname + (rest ? `?${rest}` : ""));
    if (!/^https:\/\//.test(url)) return;
    if (siteButtons.some((btn) => btn.dataset.site === site)) switchSite(site);
    openSeries(url);
  }
})();
