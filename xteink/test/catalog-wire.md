# Catalog wire regression

Build `x4-pro-simulator` from main and the PR in separate CrossInk checkouts,
using the same pinned upstream and AppVersion identity. Run:

```sh
python3 xteink/test/catalog_wire_test.py <main-program> <pr-program> --auth-pause
```

The test boots the real firmware twice per binary: a normal catalog network
boot and a persisted Full refresh. A loopback server captures the exact GET
request bytes in memory, returns 200 to regular requests and 401 to the bulk
manifest. Every common request, including its header order and values, must
match main byte for byte. Both paths must contain the expected synthetic auth
headers. Firmware output is discarded; wire bytes are never printed or saved.
The temporary synthetic account is removed with its SD directory.

The PR must issue just one manifest request, retain its refresh intent, publish
`Paused: sign in to BookOrbit to reach your server`, and schedule no timed retry.
A second boot must retain that pause without another manifest request. The
`catalog_auth_wire` release scenario runs these assertions on the built Pro
simulator; supplying a separate main binary additionally checks baseline parity.

Investigation baseline: main `4d6ff55c6c5d88fcd6bfc3a0b9a44c68627561ed`,
CrossInk `0695f2e1456e2cfcaa7218027f1b3b71050a8f7b`, SDK
`f7fa9b6` (the lock's SDK submodule). Main's generated SDK has neither external
header tables nor external transient text. The request comparison passes with
the PR's allocator. The old combined build `71c948d2` fails the single-attempt
assertion: `401 was retried`.

The catalog path supplies `x-auth-user` and `x-auth-key` after `begin()`;
HttpDownloader's Basic-auth arguments are empty on this path. `authHeaders()`
and its `DownloadOptions` remain alive throughout synchronous download/retry.
SDK `addHeader()` owns each complete line as a string; vector growth moves
owned strings, and request serialization copies them before synchronous write.
`SecureHttpClient` is noncopyable and nonmovable. Its borrowed body buffer is
used only for response reads and replaced before each subsequent request.

`packet_memory_test.cpp` separately forces 64 header-table insertions,
destroys/mutates their input strings, and exercises allocator copy, move,
assignment and swap. It verifies byte-preserving serialization and that all
external storage returns to the original allocation domain; the test also
passes with AddressSanitizer and UndefinedBehaviorSanitizer.

This excludes header loss in the exercised host path. It does not identify the
device server's reason for rejecting the bulk endpoint while accepting normal
refreshes, or constitute physical-device memory acceptance.
