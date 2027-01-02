// SPDX-License-Identifier: GPL-3.0-or-later
void BookOrbitCatalogBrowserActivity::performSearch(const std::string& query) {
  if (query.empty()) {
    state = BrowserState::BROWSING;
    requestUpdate();
    return;
  }
#if CROSSINK_TAILNET_ORBIFY_MIRROR
  if (!offlineSession || !OrbifyBulk::active()) {
    searchBookOrbit(query);
    return;
  }
#endif
  showBusyBeforeFetch("Searching...");
  BookOrbitBookQuery bookQuery;
  bookQuery.sort = "title";
  bookQuery.query = query;
#if CROSSINK_TAILNET_ORBIFY_MIRROR
  if (!loadBooks(bookQuery, query, 1, false, PageLoad::Open, false)) searchBookOrbit(query);
#else
  openBookListing(bookQuery, query, /*fromFacet=*/false);
#endif
}

#if CROSSINK_TAILNET_ORBIFY_MIRROR
void BookOrbitCatalogBrowserActivity::searchBookOrbit(const std::string& text) {
  // Copy before a successful load replaces listQuery. Failed loads leave the
  // entries and navigation context untouched, so the local results survive.
  const std::string query = text;
  const bool keepResults = navLevel == NavLevel::Books && !listQuery.query.empty() && !entries.empty();
  const auto failed = [this, keepResults] {
    RenderLock lock(*this);
    errorMessage = "Couldn't connect to BookOrbit";
    if (keepResults) {
      offlineSession = true;
      for (auto& entry : entries) if (entry.type == EntryType::SERVER_SEARCH) entry.setTitle(errorMessage);
      state = BrowserState::BROWSING;
    } else state = BrowserState::ERROR;
    requestUpdate();
  };
  showBusyBeforeFetch("Connecting...");
  if (WiFi.status() != WL_CONNECTED) {
    cacheFirst = true; // a new explicit action may retry a previous failed connection
    if (!connectForMiss()) { failed(); return; }
  }
  BookOrbitBookQuery bookQuery;
  bookQuery.sort = "title";
  bookQuery.query = query;
  // Wi-Fi may have been brought up by a sync while this view stayed offline.
  // The existing session opener is idempotent when a live session is already open.
  BookOrbitCatalogClient::openBootSession();
  showBusyBeforeFetch("Searching BookOrbit...");
  serverSearch = true;
  const bool ok = loadBooks(bookQuery, query, 1, false);
  serverSearch = false;
  if (!ok) { failed(); return; }
  offlineSession = false;
}
#endif
