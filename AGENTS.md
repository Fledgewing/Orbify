# BookSync

BookSync is one ecosystem for e-readers syncing with a BookOrbit server over Tailscale: Android
readers (KOReader + the BookSync plugin + BookSync Companion) and Xteink readers (CrossInk-Bookorbit
firmware + the Tailnet overlay). Reason about both platforms together: a new feature ships on
every platform whose hardware allows it.

## Map

| Path | What | License |
|---|---|---|
| `android/koreader/` | The BookSync KOReader plugin `orbit.koplugin` (the user patch `2-orbit-android.lua` up to 0.7.x), its tests and `package.sh` (the release zip) | AGPL-3.0-or-later |
| `android/companion/` | BookSync Companion app, package `net.fledgewing.orbitcompanion` | MIT |
| `android/docs/` | Android designs, the plugin–companion interface, setup guide | MIT |
| `xteink/` | CrossInk-Tailnet overlay: MicroLink submodule, shim, UI, patch series per CrossInk line | MIT; firmware code moved out of the patches (`SPDX-License-Identifier: GPL-3.0-or-later`) and the binaries GPL-3.0, see `xteink/README.md` |
| `docs/FEATURES.md` | What BookSync ships, per platform | MIT |
| `ROADMAP.md` | What BookSync plans: outcomes and status | MIT |
| `docs/server-contract.md` | The BookOrbit endpoints we use and how the server really behaves | MIT |
| `docs/design/` | Cross-platform feature designs | MIT |
| `shared/fixtures/` | Recorded responses that both platforms' tests read | MIT |
| `tools/install-usb.sh` | One-shot Android install over USB | MIT |
| `tools/sideload-android.sh`, `tools/sideload-xteink.sh` | Put a test build on a test device over USB ("Test builds" below) | MIT |
| `tools/upstreams` | Clones pinned upstream source into `upstream/` (gitignored) | MIT |
| `tools/attest-check/` | Fails when the pinned BookOrbit server requires app attestation on a route BookSync calls | MIT |
| `tools/feed-keys/`, `shared/release-signing.json` | Release signing keys for firmware, the feed and the plugin zip ([design](docs/design/release-signing.md)) | MIT |

## Platforms

| Column | Device | Build |
|---|---|---|
| KOReader-Android | Android e-readers (Boox, Meebook…) | plugin + companion |
| X4 Pro | Xteink X4 Pro, ESP32-S3 + PSRAM | `x4-pro` |
| X4 | Xteink X4 Classic, ESP32-S3 + PSRAM | `x4-classic` |
| X3 | Xteink X3 and C3 X4, ESP32-C3, no PSRAM; flash nearly full | `default` |

Xteink firmware is built on CrossInk 2.x only. CrossInk 1.6 is retired: no builds, no patches
(they are in git history); its readers stay on the stable `xteink-v1.6.1.114` until a stable
CrossInk 2.x bridge and the later stable BookSync releases become available (`xteink/README.md` "Releases and the update feed").

## Product principles

- **UI calls BookSync's library interface.** Binding on the KOReader plugin, Android companion
  and Xteink overlay. Maintainer rule 2026-11-26, verbatim:
  "all API calls the UI makes should be to our own interface so that we can plumb BookOrbit / Grimmory separately."
  UI code calls only BookSync's library interface; BookOrbit and Grimmory are adapters behind it.
  Gate server-dependent features on adapter capabilities, never server identity. Filters are
  neutral objects that adapters translate, with local fallback on the cached catalog.
  The interface is introduced in 0.12 ([BookSync Home's owned-client design](docs/design/backend-independence.md#1-owned-android-client-and-ledger)).

- **Nothing interrupts reading.** While a book is open in the foreground, nothing from BookSync,
  the companion or BookOrbit (as far as we can intercept it) appears on screen, restarts KOReader
  or takes focus. It waits for the next moment nobody is reading, or is dropped when stale. The
  only exceptions are what the reader does in the book: menus they open, the end-of-book sheet;
  and, by the user's ruling, BookSync position sync's one-draw "Continue from <device>, p. N? Yes / No" popup
  ([position sync](docs/design/position-sync.md)).
  Enforced by one gate per side (plugin `reading()`/`Gate.show`, companion `Reading`) and guard
  tests that fail on a new show or notify path that bypasses it
  ([design](docs/design/reading-gate.md)). Xteink firmware follows the same rule.

- **KOReader's UI thread stays free; the companion does the work.** Network, parsing, comparing,
  file writes and folder scans for BookSync's own background work run in the BookSync Companion, never on
  KOReader's single thread ([design](docs/design/companion-worker.md)). The companion is required
  and ships with the plugin: no fallback path in the plugin for a job the companion owns, and no
  version-skew handling. One check (`Companion.workerProblem`): missing or another version shows
  "BookSync Companion needed" or "Update BookSync Companion" and nothing heavy runs.

## Read the source, not memory

`tools/upstreams` checks out BookOrbit (server, web app, `koreader-plugin/`), CrossInk-Bookorbit
2.x, and KOReader at the commits in `tools/upstreams.lock`. Cite `file:line` at the pinned
commit when a design or `docs/server-contract.md` relies on upstream behaviour; re-pin with
`tools/upstreams pin <name> <ref>`.

## Features and roadmap

- Plan every feature across Android, X4 Pro, X4 and X3. The platform reference is
  `shared/features.json`, rendered as `docs/FEATURES.md`. Every PR that adds or changes a
  user-facing feature or setting updates all four platform cells, with a reason for every
  partial, missing or not-applicable cell. Put "why not on this device" and maintainer rulings
  in the cell's `reason`; put later ideas in `deferred` (and `ROADMAP.md`). Regenerate with
  `python3 tools/features.py`; check with `python3 tools/test/test-features.py`.
- Every new feature request goes into `ROADMAP.md` first, as a one-line outcome with its
  platforms and status (idea, designing, approved, building, shipped).
- Its design doc (`docs/design/`) and mockups need the user's approval before the item moves to
  building.
- `docs/FEATURES.md` lists what is shipped. When an item ships, move it from `ROADMAP.md` into
  `shared/features.json` and regenerate `docs/FEATURES.md` in the same change, so the two never
  disagree.
- Both list only what **we** add, never features of KOReader, BookOrbit or CrossInk themselves.
  Where a feature only makes up for an upstream behaviour, give that behaviour one line, linked to
  its section in `docs/server-contract.md`.

## Releases

One repo releases both platforms; the tag prefix says which. From 0.12, the product
version comes from shared/version.json on the release commit, shared by the companion,
packaged plugin and every firmware build. The ordering is -preview.N, then -rc.N, then stable. release.yml dispatches firmware at the same immutable tag. Previews may retain older
unchanged platform builds; RC/stable stamp every platform with the same version.
Source fingerprints select preview builds and permit reuse of passing component/release
tests at the same scope; cheap artifact/version/signature checks still run. Android
companion and plugin remain one publication unit with matching installed versions.
See [the rollout and bridge](docs/design/unified-version.md). Main stays on 0.11 until its
bridge has reached devices; 0.12 is prepared on feature/0.12.

The legacy Xteink version policy below applies through 0.11. From 0.12,
firmware tags are xteink-v<booksync version>+crossink.<upstream tag>, with the upstream
"+" replaced by ".". BookSync preview/rc labels remain pre-releases; stable also requires explicit firmware promotion. Daily publication
remains limited to the legacy bridge line; upstream pins change only through PRs. Unified
builds keep the release commit's pin and publish only at the matching Android tag.

- Android: `v<version>` (`.github/workflows/release.yml`): signed APK, stamped plugin zip,
  `SHA256SUMS`, attestations. Stable Android releases take "latest". Keep the package id and the signing
  certificate (SHA-256 `F5:07:8C:…:0A:15`, checked by the workflow): either change breaks updates.
- Android/plugin builds start as `vMAJOR.MINOR.PATCH-preview.N`; use `-rc.N` only when a
  maintainer judges it a real release candidate, then the plain version for stable. Preview
  release titles are `BookSync 0.11.4 preview 1`. The next published preview is
  `v0.11.4-preview.1`: bumping the patch makes it newer than every `0.11.3-rc.N` already
  installed. Within a patch, semver orders `preview.N < rc.N < stable`.
  See [version encoding](docs/design/release-versions.md) for Android package codes.
- Xteink: `xteink-v<version>` (`.github/workflows/xteink.yml`, daily or by hand): firmware per
  reader, source archive, licenses, `SHA256SUMS`, attestations. Always `make_latest=false`.
  Every build defaults to a pre-release (preview), including final upstream tags. Only a
  maintainer-requested manual `promote_stable=true` after device testing can publish stable;
  upstream rc/beta tags always remain pre-releases (`xteink/scripts/upstream-line.sh`).
  Ordinary publication and `feed_only` preserve the feed's existing stable entries. Firmware tags keep CrossInk's upstream rc/beta labels;
  they describe the upstream base, not a judgment that our overlay is a release candidate.
- "latest" must stay an Android release: older companions and plugins (and the old patch) read
  `releases/latest` (0.6.x through the old BookOrbit-Android URL, parsing only `v<version>` tags).
  The companion now verifies the signed Android feed on `android-feed`, at `android/releases.json`;
  withdrawals and recovery are described in `docs/design/release-safety.md`.
- GitHub orders the release list by version-like tag name: `v…` tags first, prefixed tags
  after all of them. So Android keeps plain `v…` tags (older pre-release checks read the list),
  and readers find firmware through the feed `xteink/releases.json` on the `xteink-feed`
  branch (current stable/prerelease plus retained legacy bridges, written by the xteink workflow), never the list. The
  Android pieces also read `android-v` tags and skip `xteink-v` ones.
- A tag is never moved: fix forward with the next version.
- Both release workflows require passing emulated release tests (`release-tests.yml`, below).
  From 0.12, identical source fingerprints may reuse passing evidence; version-only promotion
  still rebuilds and checks artifacts. Missing evidence runs the full gate. See the
  [selective release policy](docs/design/unified-version.md#selective-previews-and-promotion).

## Test builds: sideload first, release after

Before asking the maintainer to test a build, run `tools/retest-plan <build-ref>` and only list areas not carried forward.

Test a change on a real device before any release: build a test build, sideload it over USB,
and publish the release only once it works there. Test builds are workflow artifacts only: no
tag, no release, never offered by any updater. The scripts print what they will change and
ask before changing it (`--yes` skips the question). Agents never run them against a device.

- Android: `gh workflow run release.yml --ref <branch> -f publish=false`, then
  `tools/sideload-android.sh <run id> [--serial S] [--plugin-only]`. The build is release-signed
  (the only key that updates an installed companion) and versioned `<patch>-preview.<run>`
  (`tools/android-test-version.sh`): the helper continues a preview patch or bumps the patch
  after an RC/stable tag. These workflow artifacts create no release or tag. Published previews
  use the same version format and are offered with Include previews and release candidates;
  choose a number above any preview already sideloaded. Legacy `-0.test.N` artifacts remain
  excluded from release selection and publication. The script checks SHA256SUMS and the signing
  certificate, `adb install
  -r`s the APK (its settings stay), swaps in the plugin as the companion does, and restarts
  KOReader with the companion's `restart` command.
- Xteink: `gh workflow run xteink.yml --ref <branch> -f test_build=true` (a pull request's
  build works too), then `tools/sideload-xteink.sh <run id> --port /dev/cu.usbmodemXXXX --env
  x4-pro|x4|x3`. It checks the image's SHA-256 and chip, refuses a reader whose chip doesn't
  match `--env` or a port another program holds (it stops nothing), reads the offsets from the
  reader's partition table (checked against the build's `.parttable`), writes the image to
  `ota_0` and blanks `otadata` so `ota_0` boots. NVS (Wi-Fi, Tailscale keys, settings) and the
  SD card are untouched. Through 0.11, the test build's fourth version number is below every later run's.
  From 0.12, its BookSync identity is <version core>-0.test.<run>, below preview/rc/stable,
  so the reader takes the next release over the air. Test identities are rejected by the feed picker.
- Tests: `bash tools/test/test-sideload.sh` (CI: android.yml).

## Checks

- Android: `luajit android/koreader/test/test_logic.lua`, `.../test_flows.lua`,
  `bash tools/test/test-install-usb.sh`, `bash tools/test/test-sideload.sh`, and in `android/companion`
  `./gradlew verifySharedVersion testDebugUnitTest assembleDebug lintDebug` (CI: `.github/workflows/android.yml`).
- Xteink: `xteink/scripts/apply.sh <CrossInk checkout>`, `xteink/test/run-host-tests.sh <checkout>`,
  then `pio run -e <env>` (CI: `.github/workflows/xteink.yml`, all three readers; pushes build the
  CrossInk pinned as `crossink-v2.0` in `tools/upstreams.lock`; every event builds that same
  reviewed pin. Update it through a PR with passing firmware and emulated release tests).
- Workflows: `python3 tools/test/test-workflows.py`, `python3 tools/test/test-release-inputs.py` and actionlint (CI: `.github/workflows/workflow-lint.yml`):
  actions pinned by SHA, no stored checkout credentials, and no write permission, secret or token
  in a job that runs a build tool. Steps shared by several workflows live in `.github/actions/`.
- BookOrbit app attestation: `tools/upstreams check` (CI: the app-attest job in
  `.github/workflows/plugin-compat.yml`): fails when the pinned server requires app attestation on
  a route BookSync calls (`docs/server-contract.md` "App attestation"). Tests:
  `node --test tools/attest-check/test/check.test.mjs` after `npm ci --prefix tools/attest-check`.
- BookOrbit plugin hooks: `luajit android/koreader/test/plugin_compat.lua <plugin dir>`
  (weekly in `.github/workflows/plugin-compat.yml`).
- KOReader hooks: `luajit android/koreader/test/koreader_compat.lua <koreader> [<koreader-base>]`
  (`.github/workflows/koreader-compat.yml`: the pinned `koreader` from `tools/upstreams.lock` on
  every push, KOReader's newest stable tag weekly and on demand). Add each new KOReader symbol the
  plugin uses to that file's list.

## Emulated release tests

What a release must pass with no device (`docs/design/emulated-release-tests.md`;
CI: `.github/workflows/release-tests.yml`, called by both release workflows, run on pull requests
that change the tests, or by hand from the Actions tab). Locally, with Docker:

- Stage 0, the server kit: `python3 tools/e2e/kit.py up` starts BookOrbit (pinned by digest in
  `tools/e2e/compose.yml`) and seeds the synthetic library (`shared/fixtures/e2e/library.json`);
  `python3 tools/e2e/test_kit.py` tests the fault proxy, `ORBIFY_E2E_LIVE=1` adds the live server.
  `kit.py down` removes it all.
- Stage 1, Xteink: after `apply.sh`, `pio run -e x4-pro-simulator` (or `x4-classic-simulator`,
  `simulator-X3`) in the CrossInk checkout, then
  `python3 xteink/test/e2e/run.py --checkout <checkout> --profile x4-pro [--scenario NAME]`.
  Logs, screenshots and the proxy's request log land in `--out`. Linux needs `libsdl2-dev
  libssl-dev libwolfssl-dev pkg-config`.
- Stage 2, Android: `./gradlew testDebugUnitTest` in `android/companion` (Robolectric included;
  every push runs it in `android.yml`).
- Stage 3, Android emulator: `tools/e2e/android/release.py --tag release` runs the real
  companion and pinned KOReader on an explicitly selected, QEMU-verified AVD against stage 0.
  `release-tests.yml` caches its KVM x86_64 snapshot; JSONL/logcat assertions cover concurrent
  Full refresh, companion-death resume, leave/return and fault-proxy network recovery.
- A failing scenario is a bug in the firmware or in the test, never retried into green.

## Upstream projects

BookSync only. Never open pull requests or issues, or send patches, to the projects we build on
(CrossInk-Bookorbit, BookOrbit, KOReader, MicroLink, the CrossInk simulator). Work around
anything upstream inside BookSync: an overlay patch, a build-time edit of a fetched package
(`xteink/tailnet/sim/sim_package.py`), or a test-side shim.

## Repo rules

- Commits use the repo's noreply identity; stage explicit paths.
- No personal names, emails, hostnames or IPs in the repo; never print or commit secrets.

## Dependency checksum updates

The companion uses strict Gradle dependency verification, including POM and module metadata,
in `android/companion/gradle/verification-metadata.xml`. For a dependency update, regenerate
with `./gradlew --write-verification-metadata sha256 testDebugUnitTest assembleDebug assembleRelease lintDebug`,
review the changed coordinates and checksums against their publishing repositories, and run
again without the generation flag. Include Linux's aapt2 artifact as well as the local platform's.
Never disable verification or add broad trust exceptions to make CI pass.
