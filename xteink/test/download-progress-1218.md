# Build 1218 download and search repair (0.11)

The supplied X4 Pro log excerpt reports 41–87 KB/s and 2,869–4,764 ms
of SD writes in each approximately ten-second window. No device was accessed
for this repair. Timeouts, response limits and download size limits are unchanged.

## Causes and owning code

- **Connecting throughout a download.** The cache-miss connection helper assigns
  `LOADING` and `STR_CONNECTING` and paints it
  (`xteink/overlay/patches/v2.0/0038d-orbify-catalog-cache-first.patch:124`).
  `downloadBook()` initially selected the download screen *before* fetching details
  or connecting; neither its transfer handoff nor the progress callback restored
  `DOWNLOADING`. The callback therefore repainted the loading branch. The repair
  restores the title and download state after the connection helper, and body-byte
  callbacks also own the state (`0133-download-search-progress.patch:59`,
  `xteink/orbify/CatalogDownload.inc:20`). The first byte is now notified even
  before the old HTTP 64 KiB/one-second notification threshold. Unknown-length
  responses report MB without inventing a percentage.
- **Search without feedback.** `CatalogSearch.inc` previously called the local
  `loadBooks()` synchronously without a status paint. The server path connected
  before requesting the generic loading frame. Both now wait for a status paint
  before their blocking work (`xteink/orbify/CatalogSearch.inc:14`, `:41`, `:52`).
  Search status paints clear and update only a 64-pixel band through
  `displayWindow`, preserving the framebuffer outside it. Results
  replace the status; failed online searches retain their saved result list.
- **SD share and throughput.** At the locked CrossInk commit
  `0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`,
  `src/network/HttpDownloader.cpp:359` says the SDK uses 1,024-byte body fragments;
  `:995` checkpoints each fragment. `lib/FsHelpers/TransferWriteCheckpoint.h:16`
  writes and `:17` syncs on every call. Our rate-log wrapper preserved that behavior
  (`xteink/overlay/patches/v2.0/0012-download-rate-log.patch:86`). The new writer
  coalesces those fragments into 32 KiB checkpoints, with aligned checkpoint ends
  after an unaligned resume (`xteink/orbify/core/ChunkedDownloadWriter.h:12`).
  Its fallible buffer uses the existing `makePsramByteBufferNoThrow` allocator;
  allocation failure and no-PSRAM X3 retain the previous direct writer. A response's
  tail is flushed before close, retry-offset selection, validation and publication;
  write/flush failure is a file error, never a retry using RAM-only bytes.

The baseline above is main `d47a5ee2fb159f371fabbdb0f1beb41f752d107e` plus its
0132 overlay at the locked CrossInk commit. The integration remains in BookSync;
no upstream repository changes or pin updates are needed.

## Presentation and platform constraints

`CatalogDownload.inc` paints Connecting before bytes, then Downloading, percent,
received/total MB and the progress bar. Its initial frame replaces the old list;
subsequent paints clear and update only a 140-pixel status/progress window instead
of the full-panel path, preserving the header and controller shadow outside it. The existing physical Back and Home polling remains in the transfer's
cancellation callback; touch Back and a visible touch Cancel join that same poll.
The paint interval uses elapsed time since the last paint, fixing the old comparison
against boot uptime. No networking runs inside a render lock.

The pinned SDK's `freeink-sdk/libs/display/FreeInkDisplay/src/driver/Uc8279X4Driver.cpp:526`
explains why narrowing the window cuts the gate-line scan. A window refresh still
uses the panel's DRF command; the improvement is its bounded PTL scan, not removal
of DRF. The driver may require a whole-panel baseline after boot or grayscale.

X4 Pro and X4 use PSRAM buffering. X3 retains its conditional framebuffer restoration
and its static Downloading screen when the framebuffer cannot fit beside TLS; it
does not allocate a 32 KiB internal-RAM buffer. Android retains its existing companion
worker; these firmware defects do not change its behavior.

## Regression tests and host benchmark

Run against the pinned, applied checkout:

```sh
python3 xteink/test/download_progress_test.py upstream/crossink-v2.0
python3 xteink/test/offline_search_flow_test.py upstream/crossink-v2.0
c++ -std=c++17 -O2 -Wall -Wextra -Ixteink/orbify/core \
  xteink/test/chunked_download_writer_test.cpp -o /tmp/booksync-writer-test
/tmp/booksync-writer-test --benchmark
```

The presentation test compiles the shipped download methods, HTTP notifier and
cancellation poll with host hardware shims. It reproduces a connection overwriting
the screen state, checks the first-byte transition, percentage/MB, partial-window
bounds and throttling, unknown totals, physical Back and touch Cancel/Home polling.
The search test compiles the shipped loader, routing and paint helper; cache reads,
connection attempts and server requests assert their status was already painted.
The writer test checks binary equality over fragment/chunk boundaries, unaligned
resumes, empty bodies, tails, direct fallback, and failed writes/final flushes.
All three are wired into `run-host-tests.sh`.

Measured on the local host filesystem with a 20 MiB + 71 byte binary payload,
1 KiB transport fragments and real `write` + `fsync` calls:

| Writer | KB/s | Write + sync calls | Seconds |
|---|---:|---:|---:|
| Previous per-fragment checkpoint | 45,729 | 20,481 | 0.448 |
| 32 KiB buffered checkpoint | 605,626 | 641 | 0.034 |

The output was read back and compared byte for byte in both runs. This is a host
checkpoint benchmark, not an emulator network benchmark or a prediction of SD,
TLS or Tailscale performance on a device. The input device figures above remain
the only measured device throughput; there is no post-fix device measurement.
