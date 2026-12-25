# Device 1008: session startup, transfer reserve and private diagnostics

Only numeric diagnostics were extracted from the supplied device log. Startup
waits were 5,000 ms and then 0 ms. Transfer guards observed internal free/largest
7,924/2,292, 5,556/2,292 and 5,552/2,292 bytes. Each transfer returned error 3 with
zero body bytes. No device identifiers, network names, addresses or URLs are
retained here.

`HttpDownloader::DownloadError` in the pinned CrossInk checkout defines 3 as
`ABORTED`. The catalog's cancellation callback invokes `bulkTransferReady`,
whose old 8 KiB free-space floor rejects these envelopes. It does not prove a
connection failure or a failed buffer allocation. S3 TLS, packet/socket RX,
HTTP header tables/transient text, the borrowed 2 KiB body buffer and JSON are
already external. The post-TLS guard now retains 4 KiB internal free and a
2 KiB contiguous block for the remaining transport/DMA work. C3 keeps its
8 KiB floor. No software allocation falls back from PSRAM into internal RAM.
A failed guard records Memory before generic transport classification and
stops the Full refresh with its checkpoint and memory wording, rather than
reconnecting in a loop.

`catalog_post_tls_test.py` drives the real SecureHttpClient and catalog adapter
over loopback HTTPS with an ephemeral certificate and random credentials.
Host TLS uses OpenSSL; the simulator injects the device heap envelope at the
successful handshake boundary because host TLS does not allocate device RAM.
The same 200-row/108 KiB manifest advances at both 7,924/2,292 and 5,552/2,292.
At 3,500/2,292 it stops with a memory pause, no automatic retry and no unreachable
wording. Raw stdout, credentials, request data and certificates stay temporary.
`transfer_reserve_test.py` compiles the actual firmware guard; the old 8 KiB
function fails its recorded-envelope assertion, while the repaired function
passes and rejects exhausted/smaller-block cases. These are host/model results,
not a physical-device throughput or memory acceptance claim.

Previously `ensure_peer` returned true for a known peer even if WireGuard
failed, and both the Full refresh and lwIP wrapper then asked `peer_ready(0)`.
It now returns true only for a ready session. `core/TunnelWindow.h` owns the
configurable `BOOKSYNC_TAILNET_SESSION_MS` (30,000 ms default). Active refresh
startup is charged from MicroLink's start, across connection, control/map and
handshake stages. A later explicit retry gets a fresh attempt window; all stages
within an attempt share its anchor. No stage resets that budget or performs a zero-duration
second wait. The 10-second HTTP watchdog is suspended only during the bounded
session phase and restarts afterward. UI snapshots show the translated
“Connecting through Tailscale…” status. Cancel interrupts the request; Back
also stops a pending session attempt while preserving the Full refresh marker
for explicit Start over. Back during an established refresh keeps its approved
background behavior.

`tunnel_window_test.cpp` checks a session arriving after 12 seconds, expiry at
30 seconds including prior-stage time, cancellation and clock wraparound.
`tailnet_unreachable_test.py` executes the production resolver wrapper and
fails if the removed second peer-ready call happens. `refresh_session_test.py`
drives regular and Full refresh UI through a 12-second fake session delay and
checks responsive Cancel/Back and no request after cancellation.

The privacy audit covers owned overlay sources plus the applied firmware,
including sync, catalog, downloader, plugin and SDK Serial diagnostics. Request
logs use a fixed endpoint vocabulary without origins, queries or IDs; credential
setter logs contain no values. A bounded allocation-free filter protects serial
and retained application/MicroLink logs, including previously retained lines.
`test-private-logs.py` checks diagnostic arguments and mutation examples;
`catalog_post_tls_test.py` checks that random credentials, their auth hash,
origin and auth/device query labels never reach captured output. The previous
catalog URL diagnostics fail the guard. Application screens must use the
standard footer renderer, which already suppresses physical hints for every
touch theme; the audit rejects the former physical-footer bypass.

Pro before/after pairs are in `captures/refresh-controls/`: `before-touch-*`
versus the updated `after-*` Pro frames (waiting, 37%/62 books, Done and 503).
The standard X3/Classic physical hints remain. No device, server configuration,
release or tag is changed by these checks.
