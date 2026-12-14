# Kindle desktop basic-flow gate

Run from the plugin checkout:

```sh
tools/kindle-emu basic
```

The command builds the native daemon and runs the merged shipping plugin in
KOReader's real SDL desktop runtime using its dummy video driver. Only the
hardware identity/Wi-Fi bindings select the Kindle transport on SDL. The real
loader, Library, command queue, bounded snapshots, Unix socket, daemon, TLS,
reader engine, native sidecars and position owner run normally. Pairing uses a
synthetic local control service, not a real Tailscale identity. All application
actions go through Library; server protocol exists only in the daemon adapter
and its synthetic test server. No real server or device is contacted. Docker
runs with `--network=none`, no device mounts and a fresh disposable reader profile.

Offline prerequisites (no implicit downloads):

- Adjacent firmware checkout `../kindle-013` with the daemon and
  `test/host/kindle/server/bookorbit/basic_fixture.py`.
- The firmware checkout's already-local wolfSSL 5.7.2 source.
- Local Linux build image `booksync-classic-reading:local`, with CMake, a C++20
  compiler, Python 3 and OpenSSL's certificate generation command. The image and
  extracted reader must use the same CPU architecture.
- Official KOReader v2026.07.1 AppImage extracted under
  `~/booksync-review/toolchains/squashfs-root`. The tested aarch64 archive's
  SHA-256 matches GitHub's release asset digest:
  `fff2394e2d896f4df61501d89c1ae7f53903c34433b5e587551ed2279f90ab10`.
  The pinned source is `9192014d8bd82a91dc1012473be0f238dedfdb54`.

Use `--firmware`, `--toolchains`, `--runtime` and `--image` for other local paths.
`--runtime` names the extracted `usr/lib/koreader` directory. Native build output
is cached in toolchains, outside either source checkout. The runtime copy and
all synthetic credentials, private state, certificates and books are discarded.
Do not give the runner a real account or configuration.

The scenario pairs, uses the existing sign-in form to save a sync login, reads
a bounded catalog window, checks a nonmatching and a matching search, selects
and downloads one generated EPUB, opens it in the native reader, changes the
page, closes to FileManager, and checks both native sidecar persistence and the
fixture server's exact document/locator/percentage update. A nonzero exit,
protocol exception, missing stage or assertion is a failed run, never retried.
No timeout or application budget is enlarged.

`tools/kindle-tests` includes this command after the plugin tests, operation
policy audit and boundary guards. The cheap operation audit also runs in the
existing plugin CI action. The full desktop gate requires the offline runtime
and build image; it is not silently substituted by loader fakes in CI.

On 2026-12-14 the basic command passed once after fixing build, dispatch and
position-queue failures. Its successful output ends:

```text
BASIC pair
BASIC sign-in form
BASIC catalog
BASIC search
BASIC download
BASIC open
BASIC progress
BASIC PASS: paired, browsed, searched, downloaded, opened EPUB, saved native and server progress
```

See [basic-proof.json](basic-proof.json) for source fingerprints of that run.
This is host evidence. Real Kindle ABI/kernel compatibility, Tailscale pairing,
private storage/identity, RAM, native display/input, suspend/wake and supervisor
cleanup still need device acceptance. Account tokens, account/local statistics,
annotation/statistics lifecycle delivery, advanced workflows and updater remain
gaps; [library-ops.md](library-ops.md) lists deferrals explicitly. A position
receipt is not full lifecycle parity.
