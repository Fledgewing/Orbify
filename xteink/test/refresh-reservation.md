# Early Full refresh reserve evidence

Base: PR #308 at `c6606620`. Approved all-profile design: 2026-12-03.
See `docs/design/refresh-admission-011.md` for ownership and restart ordering.

`transfer_reserve_test.py` fails against that base's actual `HeapFloor.cpp`:
prepaid C3 at 7,924 free / 2,292 largest is rejected. The fixed guard passes
C3 and S3 at that heap and 5,552 / 2,292, rejects 3,500 free, and preserves
the higher floor for C3 without an owned reserve.

The real SDK/catalog/SD simulator path completes at connected internal free
28,392 with largest blocks 2,048, 2,292 and 7,156 on both profiles. X3 has zero
PSRAM, uses ten-row pages, and advances past the first page. Pro saves a
200-row manifest and advances its catalog pages. Both profiles also pass:

- First reserve failure -> Preparing -> exactly one replacement boot -> Done.
- Both reserves fail -> pending consumed before run -> explicit memory pause,
  no network request and no further restart.
- Back and Cancel during Preparing remove the pending restart immediately.

The production callback tests exercise strict TLS allocation, exhaustion,
reallocation from another task, deferred free, JSON reuse and stack lifetime.
An interrupted refresh does not authorize admission at boot; a spent restart
latch survives Retry; a new explicit request is the only reset.

The real BookOrbit C3 memory scenario also completes with a 65-second injected
admission delay, an unchanged parked frame, durable checkpoints, and offline
navigation after completion. S3's two connected-tailnet memory scenarios pass,
as do real loopback HTTPS transfers at post-TLS 7,924 / 2,292 and
5,552 / 2,292. At 3,500 free, HTTPS pauses with memory wording without retry.
The permanent injected admission wait ends at 120 seconds with one reason.
Initial Tailscale startup proceeds beside the reserve, without a catalog
memory handoff; an injected transport drop stops rather than silently retrying.
The existing single-401/sign-in pause regression remains intact.

Host TLS is OpenSSL and tailnet connectivity/fragmentation is simulated; the
production wolfSSL allocator callbacks are tested separately. No device was
used. Raw request targets and account data are neither retained nor printed.

X3 captures: `~/booksync-review/captures/refresh-controls/preparing-default.png`
and `memory-default.png` in the same directory.
