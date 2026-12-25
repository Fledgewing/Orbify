# BookSync for e-readers

Keeps e-readers in sync with a [BookOrbit](https://github.com/bookorbit/bookorbit) server over
Tailscale, on Android and on Xteink readers.

- **Android** ([`android/`](android/README.md)): a KOReader patch and the BookSync Companion app.
  They bring Wi-Fi and Tailscale up for the BookOrbit plugin, sync on sleep and while reading,
  and add a Home button, lists by series and author, battery stats, clicker buttons and a
  settings PIN. New here? The [setup guide](android/docs/SETUP.md).
- **Xteink** ([`xteink/`](xteink/README.md)): CrossInk-Bookorbit firmware with the reader on your
  tailnet (X4 Pro, X4 Classic, X3), formerly CrossInk-Tailnet.

What ships where: [`docs/FEATURES.md`](docs/FEATURES.md). What's next: [`ROADMAP.md`](ROADMAP.md).
How the server behaves: [`docs/server-contract.md`](docs/server-contract.md).

<!-- feature-counts:start -->
Generated support counts (settings included): ✅ supported, 🟡 partial, ❌ missing, ➖ not applicable.

| Platform | ✅ | 🟡 | ❌ | ➖ |
|---|---:|---:|---:|---:|
| Android (M8C / Boox) | 75 | 1 | 1 | 3 |
| X4 Pro | 55 | 12 | 1 | 12 |
| X4 classic | 54 | 12 | 1 | 13 |
| X3 | 22 | 21 | 24 | 13 |
<!-- feature-counts:end -->

## Releases

One [releases page](https://github.com/Fledgewing/BookSync/releases) for both platforms:

- `v…`: BookSync Companion APK and the KOReader plugin. They ship together: the companion updates itself and then installs the plugin of its release.
- `xteink-v…`: firmware for each reader, installed over the air from **Settings > Check for
  updates**, or flashed from an SD card or USB.

Every release carries `SHA256SUMS` and build attestations:
`gh attestation verify <file> -R Fledgewing/BookSync`. Before it is published, each release passes
the emulated release tests: a real BookOrbit server behind a fault proxy, Xteink scenarios in
the CrossInk simulator and the companion's JVM tests (`AGENTS.md`, "Emulated release tests").

## License

Per directory: `android/koreader/` is AGPL-3.0-or-later; `android/companion/`, `xteink/`
(source) and everything else are MIT. Firmware binaries are GPL-3.0-or-later (they include
wolfSSL; see `xteink/README.md`). Each directory has its `LICENSE`.

Repository rename compatibility and rollout: [`docs/repository-rename.md`](docs/repository-rename.md).

## Credits

BookSync is an independent project and isn't affiliated with any of the book servers it works with.

[That said, it wouldn't exist without BookOrbit.](https://github.com/bookorbit/bookorbit)

Copyright (C) 2025-2026 neon. Additional copyright is held by the respective BookOrbit contributors.

BookOrbit is licensed under the GNU AGPLv3 with additional terms.

BookSync licences: BookSync Companion is MIT. The Xteink overlay source is MIT, except firmware code marked GPL-3.0-or-later; Xteink firmware binaries are GPL-3.0-or-later. BookSync is AGPL-3.0-or-later as a KOReader plugin.


### Shared release versions from 0.12

[One BookSync version](docs/design/unified-version.md) covers the companion, KOReader
plugin and all Xteink readers, from shared/version.json. The release order is
preview.N → rc.N → stable. Android keeps v<version> tags; firmware uses
xteink-v<version>+crossink.<base> and shows both BookSync and CrossInk in About.
The release workflow dispatches firmware from that same release commit. Previews
publish only changed platforms; release notes show each platform's current build,
including unchanged earlier previews. Companion and plugin stay together. RC and
stable stamp all platforms with the same version. Passing tests are reused when
source fingerprints match; artifact, version and signature checks still run.

Before 0.12, install the firmware bridge released during 0.11 stabilization. It keeps
the old 2.0.0.<run> tag so existing devices can install it, then understands BookSync
versions. The feed retains legacy bridges for devices that have not migrated.
The bridge must be validated on a real reader before the coordinator releases 0.12.

## Developer gate

Build and run the offline Linux checks with
`docker compose -f compose.test.yml run --build --rm gate` on arm64 or amd64.
The image contains the checkout, locked npm dependencies and pinned upstream source.
It runs the Lua plugin suites and packaging checks, every `tools/test` script,
shared credits, product copy and feature checks, workflow lint, attestation tests
and pinned-source compatibility checks, local fault-proxy tests, Android release
harness unit tests, and the C++ host suite with required FreeType/PNG rendering.
Use `sh scripts/check.sh --test <paths>` for named test files, or
`docker compose -f compose.test.yml run --rm gate sh scripts/check.sh --test tools/test/test-features.py`.
Dependencies must already be installed when running directly; checks never download them.

The build context can be a plain `git archive` with no `.git`. Git metadata is
excluded entirely. Before installing dependencies, the image creates a disposable
repository with one commit of the copied source and restores the MicroLink gitlink
from `scripts/check-microlink.rev`. Update that file with the submodule; the
Project copy workflow fails when they differ. Tracked-copy and current-tree checks use this snapshot;
history tests create their own commits and tags. Pinned upstream checks use the
repositories fetched at build time. The snapshot does not represent release history.
Node 24, Ubuntu packages and host compilers use the native image architecture;
actionlint 1.7.12 uses the published checksum for that architecture.

GitHub Actions retains companion JVM tests, APK builds and Android lint (Android SDK
34 and build tools are required), firmware and SDL simulator builds, live-server
release scenarios, emulator tests, signing and publication. Device validation stays
on devices. Simulator headers are fetched and patched at image build time so the
host heap-budget test runs without building the SDL simulator. Live kit cases
retain their existing opt-in condition; the gate runs the local stub-server cases with no external network.
