# Full refresh memory admission (0.11)

User-approved design, 2026-12-03. Applies to X4 Pro, X4 Classic and X3/C3;
Android keeps its companion-owned worker.

The explicit Full refresh boot reserves its HTTP/TLS working memory immediately
after SD initialization, before fonts, optional dictionary work, Wi-Fi or
MicroLink startup. Ordinary interrupted work is still idle at boot. Only the
existing explicit start marker or the one pending admission restart authorizes
networking. Background reading sync cannot start while admission owns memory.

| Resource | S3 profiles | C3/default |
| --- | --- | --- |
| TLS arena | 64 KiB PSRAM | 32 KiB internal |
| Worker stack | 14 KiB internal | 16 KiB internal |
| HTTP body | 2 KiB PSRAM | 2 KiB internal |
| JSON | Existing PSRAM allocator | Six 2 KiB internal pools, 32-slot JSON blocks |
| Catalog | Existing 100-row bulk pages | Ten-row browse pages, SD journal |
| Display | Changed text/percent, partial paints at least 5 s apart | Static busy frame; parked framebuffer available to networking |

The worker uses its reserved stack, rather than asking for another contiguous
stack after connecting. Its wolfSSL allocator is strict: exhausted reserved
storage reports a memory failure and cannot fall back to fragmented internal
RAM. Other tasks retain their original allocator. Pointer ownership governs
free/reallocation, including deferred TLS cleanup and cross-task JSON cleanup.
The SDK requests the 2 KiB TLS maximum-fragment extension. A server may decline
that extension; arena exhaustion still ends with memory wording. HTTP body
storage remains owned until synchronous reads and TLS close have unwound.
Each page is saved before the next; optional finish-card enrichment is deferred.
The stack is freed only after the worker is deleted/suspended and reaped.

C3 paints before parking. Confirm/Back on the static frame returns to the
foreground, draining the worker and releasing its reserve. S3 retains the
approved focused controls. Preparing is a separate state, so Back/Cancel can
cancel the pending restart before it executes.

If the early reserve fails, it syncs a spent latch, explicit start marker and finally
`refresh.pending`, paints Preparing, then warm-restarts after a bounded 750 ms
presentation window. The replacement boot consumes the pending flag before
reserving or running. Start over persists the explicit request through the warm
restart and resumes a valid same-owner stage. A quarantined stage is retired by
the storage owner before repair starts a new generation. Only a new explicit request clears the spent latch;
Retry, power loss and another boot cannot permit a restart loop. A second
shortage, or marker-write failure, pauses with the existing memory wording.
Neither this recovery nor low memory tears down/restarts a live Tailscale
session. Shutdown after completion, cancellation or leaving the C3 static frame
belongs to normal operation cleanup.

Tests:

- `refresh_admission_test.py <checkout>` compiles the production admission and
  production wolfSSL allocation callbacks: strict exhaustion, realloc/copy,
  task isolation, deferred frees, stack lifetime, stale boot intent, spent
  latch and cancellation of a pending restart on C3 and S3.
- `transfer_reserve_test.py` compiles the actual transfer guard for reserved
  C3/S3 and unreserved C3. The C3 case fails against pre-fix `HeapFloor.cpp`.
- `refresh_reservation_test.py <program> --profile x3|x4-pro` drives the real
  SDK/catalog/SD paths with a connected-tailnet fixture at largest blocks
  2,048, 2,292 and 7,156 bytes, plus successful and failed single restarts.
  No PSRAM is available in the C3 fixture. The S3 fixture saves a 200-row
  manifest; C3 follows ten-row pages and detail jobs.
- `catalog_post_tls_test.py` separately drives real loopback HTTPS at the
  recorded pre/post-handshake heaps, including a 108 KiB/200-row page.

Host TLS uses OpenSSL; simulator tailnet state/fragmentation is a controlled
fixture, not a live MicroLink session. The callback tests exercise the device
allocator implementation separately. These are host proofs, not device timing
or memory acceptance. Diagnostics and captures contain no credentials or
server/device identifiers.
