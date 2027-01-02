// SPDX-License-Identifier: GPL-3.0-or-later
#include <cstdio>
static Rect catalogDownloadCancelRect(const GfxRenderer& renderer) {
  return Rect{20, renderer.getScreenHeight() - 80, renderer.getScreenWidth() - 40, 60};
}
void BookOrbitCatalogBrowserActivity::showDownloadScreen(const std::string& title) {
  {
    RenderLock lock(*this);
    state = BrowserState::DOWNLOADING;
    statusMessage = renderer.truncatedText(UI_10_FONT_ID, title.c_str(), renderer.getScreenWidth() - 40);
    downloadProgress = downloadTotal = 0;
    downloadLastPercent = -1;
    downloadLastUpdateMs = 0;
    downloadFramePainted = false;
    goHomeAfterCancel = false;
  }
  requestUpdateAndWait();
}

void BookOrbitCatalogBrowserActivity::onDownloadProgress(size_t downloaded, size_t total) {
  const int percent = total ? static_cast<int>(uint64_t(downloaded) * 100 / total) : 0;
  const unsigned long now = millis();
  bool paint;
  {
    RenderLock lock(*this);
    // connectForMiss() temporarily owns LOADING; body bytes always own DOWNLOADING.
    state = BrowserState::DOWNLOADING;
    const bool firstBytes = downloadProgress == 0 && downloaded > 0;
    downloadProgress = downloaded;
    downloadTotal = total;
    paint = firstBytes || downloadLastPercent < 0 || percent >= 100 ||
        (percent >= downloadLastPercent + DOWNLOAD_PROGRESS_STEP_PERCENT &&
         now - downloadLastUpdateMs >= DOWNLOAD_PROGRESS_MIN_UPDATE_MS) ||
        now - downloadLastUpdateMs >= DOWNLOAD_PROGRESS_MAX_UPDATE_MS;
    if (paint) { downloadLastPercent = percent; downloadLastUpdateMs = now; }
  }
  if (paint) requestUpdate(true);
}

void BookOrbitCatalogBrowserActivity::renderDownload(int pageWidth, int pageHeight) {
  renderer.drawCenteredText(UI_10_FONT_ID, pageHeight / 2 - 40,
                           (downloadProgress || tailnet_boot_parks()) ? tr(STR_DOWNLOADING) : tr(STR_CONNECTING));
  renderer.drawCenteredText(UI_10_FONT_ID, pageHeight / 2 - 10, statusMessage.c_str());
  if (downloadProgress) {
    const auto tenthsMB = [](size_t bytes) { return uint64_t(bytes) * 10 / (1024 * 1024); };
    const auto done = tenthsMB(downloadProgress), total = tenthsMB(downloadTotal);
    char text[80];
    if (downloadTotal) {
      snprintf(text, sizeof(text), "%u%%  %u.%u / %u.%u MB",
               unsigned(uint64_t(downloadProgress) * 100 / downloadTotal),
               unsigned(done / 10), unsigned(done % 10), unsigned(total / 10), unsigned(total % 10));
      GUI.drawProgressBar(renderer, Rect{50, pageHeight / 2 + 20, pageWidth - 100, 20},
                          downloadProgress, downloadTotal);
    } else snprintf(text, sizeof(text), "%u.%u MB", unsigned(done / 10), unsigned(done % 10));
    renderer.drawCenteredText(UI_10_FONT_ID, pageHeight / 2 + 50, text);
  }
  if (!downloadFramePainted) {
    const auto labels = mappedInput.mapLabels(tr(STR_CANCEL), "", "", "");
    GUI.drawButtonHints(renderer, labels.btn1, labels.btn2, labels.btn3, labels.btn4);
    if (mappedInput.hasTouchHardware()) {
      const auto cancel = catalogDownloadCancelRect(renderer);
      renderer.drawRect(cancel.x, cancel.y, cancel.width, cancel.height);
      renderer.drawCenteredText(UI_10_FONT_ID, cancel.y + 16, tr(STR_CANCEL));
    }
  }
  // First frame replaces the old list; subsequent updates touch only the status
  // and progress region. displayBuffer(FAST_REFRESH) uses full-panel DRF on Pro.
  if (!downloadFramePainted) renderer.displayWindow(0, 0, pageWidth, pageHeight);
  else renderer.displayWindow(0, pageHeight / 2 - 60, pageWidth, 140);
  downloadFramePainted = true;
}
