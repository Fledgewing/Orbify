# BookSync on jailbroken Kindle: 0.13 study

**Status: building; r1 test bundles exist, no device acceptance yet (2026-12-04).**
Original study: 2026-11-27. Owner ruling 2026-12-03: device-first; iterate on the
priority devices without a separate UI mockup approval gate. This docs PR releases nothing.

## 1. Recommendation and scope

Priority devices (2026-12-04): **Paperwhite 11th generation (PW5 in KOReader),
Oasis 1 and Oasis 2**; include some older Paperwhites after identifying their exact models
and validating them. **No button-only Kindles.** Oasis page buttons supplement touch;
they do not add Keyboard/K4 navigation scope. The historical matrix in §3 is research,
not the revised support promise; its old “first/later” tiers are superseded here.

**First release is basic: browse books, download, read.** Reading progress sync is optional
only if cheap after the basic path works; it must retain a single durable writer and the
approved position-consent policy. Defer custom Home/editor/widgets, personal-data provider
parity, fancy covers, grouping/series, account-wide statistics, OPDS/account login parity,
finish/Undo and reading decorations. Preserve existing KOReader functionality and user data.
Sections 4, 7 and 8 describe architecture and eventual coverage, not first-release parity.

**Tailscale on each Kindle is required.** A LAN gateway does not satisfy this decision.
An unsupported current runtime/kernel blocks that device; userspace networking does not
waive Go's kernel floor. [K2 evidence](toolchain.md) separates compilation from device proof.

Keep current KOReader, its local books, dictionaries, annotations, statistics, settings,
sidecars and reading position. Do not replace the reader engine or Amazon firmware.

### Architecture as built (2026-12-04)

The Kindle runs the shipping **0.12.1 KOReader plugin unchanged above the LibraryAdapter
boundary**, with a Kindle transport and native device services underneath. The
[operation contract on `kindle/0.13-plugin-v2`](https://github.com/Fledgewing/BookSync/blob/daac6e0c8aea2b73b4e2fe1ae053165d7e50e4ad/docs/kindle/library-ops.md)
classifies **65 BASIC / 90 LATER / 23 N/A** inventory rows; LATER returns unsupported
with capabilities disabled. These are inventory rows, not 65 daemon endpoints.

The [C++ daemon on `kindle/0.13-foundation`](https://github.com/Fledgewing/booksync-firmware/blob/7cfce11b988b5b446c4ebb6b7875913cc082641a/docs/kindle/daemon.md)
answers BASIC operations from the 0.12 Library services behind POSIX storage and IPC.
Server protocol remains inside its adapter; the plugin has no heavy fallback.
Tailscale runs in userspace with SOCKS5; QR pairing is in **Settings → Private connection**.
The exact product-version handshake and single durable sync owner remain required.

[r1 test bundles and host validation](https://github.com/Fledgewing/booksync-firmware/blob/7cfce11b988b5b446c4ebb6b7875913cc082641a/docs/kindle/validation.md)
exist for both ABIs. They are test artifacts, not device acceptance or a release.

The Android/X4 Pro/X4/X3 plans continue unchanged. Kindle is a third platform family,
not another Xteink board. The r1 bundles are test artifacts, so this documentation update
adds no shipped cell to `shared/features.json` and does not regenerate FEATURES. Implementation must add a truthful
Kindle capability column while retaining all four existing cells and their reasons.
No child/friend reader data or existing reader feature may be sacrificed to make a port fit.

## 2. Evidence and confidence

Read BookSync `origin/feature/0.12` at `e80a7425` (study baseline), including
[FEATURES](../../FEATURES.md), [Home](https://github.com/Fledgewing/BookSync/blob/e80a7425/docs/design/booksync-home/DESIGN.md),
[backend independence](../backend-independence.md), [security](../security.md),
[INTERFACE](../../../android/docs/INTERFACE.md), [firmware plan](https://github.com/Fledgewing/BookSync/blob/e80a7425/docs/design/booksync-firmware/PLAN.md)
and [release signing](../release-signing.md). Source references below use that baseline;
implementation must re-audit the final 0.12 state. Some opening paragraphs of INTERFACE
and server-contract describe historical ownership; the current code and later cutover
sections establish companion-owned sync, not a new Lua server client.

Upstream source pins from `tools/upstreams.lock` (not changed by this study):

- KOReader `9192014d8bd82a91dc1012473be0f238dedfdb54` (v2026.07.1), abbreviated K.
- BookOrbit `c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7` (v3.9.0), abbreviated B.
- Legacy CrossInk-Bookorbit `87e2e1984481e8a3d996f12b34b50a383f9013b8`, abbreviated X.

The main repo's firmware gitlink is `83740f9197cf833325fc090b464c274b34b51474`.
It is the foundation, **not all planned services**. Read-only inspection also covered
firmware slice commits `272c6ff3f24d0824d892805f33bdb9f836e684be` (F17) and
`5c5f30ff491b593c984307a87182a7e133ae5ea5` (F15). Those are evidence for reuse,
not authorization to integrate unmerged branches or a claim that 0.12 is complete:

| Evidence | Consequence |
|---|---|
| [F17 `services/SyncOwner.h:19`](https://github.com/Fledgewing/booksync-firmware/blob/272c6ff3f24d0824d892805f33bdb9f836e684be/src/booksync/services/SyncOwner.h#L19), [host CMake:1](https://github.com/Fledgewing/booksync-firmware/blob/272c6ff3f24d0824d892805f33bdb9f836e684be/test/host/sync_owner/CMakeLists.txt#L1) | Worker-only single owner, caller-supplied scratch, step per phase; the actual services compile natively in host tests. Historical evidence predating the r1 daemon above. |
| [F17 `storage/FilePublish.h:4`](https://github.com/Fledgewing/booksync-firmware/blob/272c6ff3f24d0824d892805f33bdb9f836e684be/src/booksync/storage/FilePublish.h#L4), [`.cpp:17`](https://github.com/Fledgewing/booksync-firmware/blob/272c6ff3f24d0824d892805f33bdb9f836e684be/src/booksync/storage/FilePublish.cpp#L17) | HAL/FsFile dependency remains; simulator directory fsync is useful evidence, not a production POSIX abstraction. |
| [F15 `services/ReadModel.h:7`](https://github.com/Fledgewing/booksync-firmware/blob/5c5f30ff491b593c984307a87182a7e133ae5ea5/src/booksync/services/ReadModel.h#L7) | Bounded windows and publication epochs are reusable; Linux IPC serialization and Android projection parity still need work. |
| [F15 `server/bookorbit/Auth.h:14`](https://github.com/Fledgewing/booksync-firmware/blob/5c5f30ff491b593c984307a87182a7e133ae5ea5/src/booksync/server/bookorbit/Auth.h#L14) | AuthTransport is an injectable private seam; it does not implement a Kindle HTTP transport/vault. |

External research is read-only. [KOReader's current Kindle installation guide](https://github.com/koreader/koreader/wiki/Installation-on-Kindle-devices)
confirms modern and legacy launcher paths; its general compatibility statement is not
BookSync acceptance. The dated jailbreak matrix below comes from the live
[model database](https://kindlemodding.org/models.json),
[jailbreak rules](https://kindlemodding.org/jailbreaks.json) and
[wizard logic](https://kindlemodding.org/jailbreakFinder.js), retrieved directly over HTTPS.
These are mutable and can disagree with guide prose; verify again for the exact device.
**Unverified** always means no device evidence, not a license to assume success.

## 3. Device matrix

RAM/CPU/storage below are **planning specifications, unverified per physical variant**;
Amazon does not publish a complete CPU/RAM matrix. Do not buy hardware or freeze a
minimum from these values. Screen/input capabilities are corroborated by K
[`frontend/device/kindle/device.lua:916`](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/device/kindle/device.lua#L916)
through the model declarations. Confirm free storage and available RAM separately;
nominal flash includes OS space. All screens here are grayscale E Ink.

| Model / year | CPU class / RAM / nominal storage (planning, unverified) | Screen; input; frontlight | Wi-Fi; firmware / jailbreak eligibility | Proposed tier |
|---|---|---|---|---|
| Kindle 1, 2007 | ARM9 ~400 MHz / 64 MiB / 256 MB | 6 in 600×800; keyboard/wheel; no light | No Wi-Fi; 1.2.1 historical jailbreak | Exclude: no current KOReader model implementation verified and no normal network path |
| Kindle 2 / DX / DX Graphite, 2009–10 | ARM11 ~532 MHz / 128 MiB / 2 or 4 GB | 6 in 600×800 / DX 9.7 in 824×1200; keyboard/buttons; no light | No Wi-Fi; 2.x through 2.5.8, legacy K2/DX installer | KOReader legacy exists; BookSync deferred, no usable built-in Wi-Fi |
| Keyboard / K3, 2010 | ARM11 ~532 MHz / 256 MiB / 4 GB | 6 in 600×800, 167 ppi; keyboard/5-way/page buttons; no light | 2.4 GHz b/g; 3.x through 3.4.3, legacy K3 installer | Later ARMv6/button target |
| Kindle 4 / black Kindle 5 non-touch, 2011–12 | ARMv7 Cortex-A8 ~800 MHz / 256 MiB / 2 GB | 6 in 600×800, 167 ppi; 5-way/page buttons; no light | 2.4 GHz b/g/n; 4.x through 4.1.4, diagnostics K4 jailbreak | Later button target |
| Touch / KT, 2011 | ARMv7 Cortex-A8 ~800 MHz / 256 MiB / 4 GB | 6 in 600×800, 167 ppi; touch/Home key; no light | 2.4 GHz b/g/n; 5.0.x–5.3.7.3, legacy K5 method | Later low-RAM touch target |
| Paperwhite 1 / PW, 2012 | ARMv7 Cortex-A8 ~800 MHz / 256 MiB / 2 GB | 6 in 758×1024, 212 ppi; touch; white light | 2.4 GHz b/g/n; legacy ≤5.4.4.2, or WB/WB2 at 5.6.1.1 | Later; oldest TLS/kernel risk |
| Paperwhite 2, 2013 | ARMv7 Cortex-A9 ~1 GHz / 256 MiB / 2 or 4 GB | 6 in 758×1024, 212 ppi; touch; white light | 2.4 GHz b/g/n; 5.4.x–5.12.2.2; legacy low firmware, WB/WB2 ≥5.6.1.1 | First extension / RAM gate |
| Basic 2014 / KT2 | ARMv7 Cortex-A9 ~1 GHz / 512 MiB / 4 GB | 6 in 600×800, 167 ppi; touch; no light | 2.4 GHz b/g/n; WB/WB2 5.6.1.1–5.12.2.2 | Later small-screen/no-light profile |
| Voyage / KV, 2014 | ARMv7 Cortex-A9 ~1 GHz / 512 MiB / 4 GB | 6 in 1072×1448, 300 ppi; touch + pressure page sensors; white light | 2.4 GHz b/g/n; WB/WB2 5.6.1.1–5.13.6 | First, alongside PW3 |
| Paperwhite 3, 2015 | ARMv7 Cortex-A9 ~1 GHz / 512 MiB / 4 GB (32 GB variant) | 6 in 1072×1448, 300 ppi; touch; white light | 2.4 GHz b/g/n; WB/WB2 5.6.1.1–5.16.2.1.1 | First default |
| Basic 2016 / KT3; Oasis 1, 2016 | ARMv7 Cortex-A9 ~1 GHz / 512 MiB / 4 GB | Basic 6 in 600×800/no light; Oasis 6 in 1072×1448/light; touch, Oasis page buttons | 2.4 GHz b/g/n; WB/WB2 from shipping 5.8.0 / 5.7.1.1 through 5.16.2.1.1 | Later input variants |
| Oasis 2, 2017 | ARMv7 i.MX7 dual-core ~1 GHz / 512 MiB / 8 or 32 GB | 7 in 1264×1680, 300 ppi; touch/page buttons; white light | 2.4 GHz b/g/n; WB/WB2 5.9.0.6–5.16.2.1.1 | Later 7 in/button profile |
| Paperwhite 4, 2018; Basic 2019 / KT4 | ARMv7 ~1 GHz / 512 MiB / PW 8 or 32 GB, Basic 4 or 8 GB | PW 6 in 1072×1448; Basic 6 in 600×800; touch; white light | 2.4 GHz b/g/n; WB/WB2 on older versions; SpiderCat ≥5.16.3–5.19.5 (only versions actually issued for model); see method table | Later hard-float test target |
| Oasis 3, 2019 | ARMv7 i.MX7 dual-core ~1 GHz / 512 MiB / 8 or 32 GB | 7 in 1264×1680; touch/page buttons; warm + white light | 2.4 GHz b/g/n; WB/WB2 older versions; SpiderCat 5.16.3–5.18.2 model ceiling in database | Later warmth/buttons |
| PW5 2021; Basic 2022 / KT5 | ARMv7 ~1 GHz / 512 MiB / PW 8–32 GB, Basic 16 GB | PW 6.8 in 1236×1648 warm light; Basic 6 in 1072×1448 white light; touch | Dual-band Wi-Fi; WB/WB2 on older versions, SpiderCat/Véra on newer; see below | Outside initial old-device scope |

Matrix firmware ceilings are the database snapshot, not a recommendation to update.
A method's numeric envelope does not establish that every intermediate version exists
or that a factory-only build has an exploit offset. Model nicknames are easy to confuse:
Kindle 5 non-touch is K4-family, while KT5 means the 2022 Basic.

### Methods by range, as researched today

| Method | Model/range and constraints | Source / handling |
|---|---|---|
| Legacy K2/DX/K3 installer; K4 diagnostics; K5 Touch | K2/DX 2.x, K3 3.x; K4 4.x; Touch 5.0.x–5.3.7.3. No Amazon registration required in current rules. | [K2/DX/K3 guide](https://kindlemodding.org/jailbreaking/Legacy/K2DXDXGK3-Jailbreak/), [K4 guide](https://kindlemodding.org/jailbreaking/Legacy/K4-Jailbreak/), [K5 guide](https://kindlemodding.org/jailbreaking/Legacy/K5-Jailbreak/) |
| Legacy touch jailbreak | Touch/PW-era ≤5.4.4.2; model-specific packages and bridge. Intermediate pre-5.6.1.1 models require exact legacy guide; not a universal safe downgrade. | [Legacy index](https://www.mobileread.com/forums/showthread.php?t=320564); historical instructions require revalidation |
| WinterBreak (WB) | PW1 and later listed models, 5.6.1.1–5.18.0.2; registered device, Wi-Fi/store access; never ≥5.18.1. | [WB guide](https://kindlemodding.org/jailbreaking/WinterBreak/) |
| WinterBreak2 (WB2) | PW1/PW2/Voyage/KT2/PW3/Oasis1/KT3/Oasis2/PW4/KT4/Oasis3/PW5/KT5/Scribe; 5.6.1.1–5.16.3, explicit 5.16.5 exception in current rules; no registration. | [WB2 guide](https://kindlemodding.org/jailbreaking/WinterBreak2/); exact browser/build must match |
| SpiderCat | PW4/KT4/Oasis3 and newer listed models; hard-float firmware 5.16.3–5.19.5; no registration/ads. Not PW3/Voyage just because their versions look close. | [Maintained exploit source](https://github.com/KindleModding/SpiderCat); entry point patched at 5.19.6 |
| AdBreak | Registered, ad-enabled PW4/KT4 at 5.18.1; Oasis3/PW5/KT5 and listed newer devices 5.18.1–5.18.5.0.1. Ads and exact hardware support are prerequisites. | [AdBreak guide](https://kindlemodding.org/jailbreaking/AdBreak/); prefer current wizard over historical claims of “all Kindles” |
| Sanctuary / Nosebleed / SpringBreak | Alternatives: Sanctuary listed newer models 5.16.4–5.18.3 except 5.16.5; Nosebleed Oasis3/PW5/KT5 5.16.4–5.18.6; SpringBreak PW4/KT4 5.18.1–5.18.1.1.1 and PW5/KT5 5.18.1–5.19.2.0.1 (registration needed). | [Sanctuary](https://kindlemodding.org/jailbreaking/Sanctuary/), [Nosebleed](https://kindlemodding.org/jailbreaking/Nosebleed/), [SpringBreak](https://kindlemodding.org/jailbreaking/SpringBreak/); not initial-device dependencies |
| Véra / Shadow | Véra rules now list PW5/KT5 and newer 5.17.1–5.20.2.0.1; guide prose still discusses ≤5.19.6. **Upper-range applicability unverified** until exact model/build offsets confirmed. Shadow is for newer MTP models, 5.19.4–5.19.6, not old Kindles. | [Véra](https://kindlemodding.org/jailbreaking/Vera/), [Shadow](https://kindlemodding.org/jailbreaking/Shadow/); do not say all ≥5.18.6 are unjailbreakable |

Confirm the exact model and complete firmware string, existing jailbreak/hotfix and
launcher, KOReader version and package family, registration availability and whether
ads are enabled. These are inventory facts, not approval questions. Never ask to post a
serial, Amazon account, credentials, network address or device dump. The maintainer can
use the identification wizard privately and report only its model/method verdict.

### Amazon updates and OTA

Firmware updates patch exploit entry points, can remove custom system files/launchers,
change ABI or power/network behavior, and can strand KOReader even when the bridge
survives. Reset plus update can destroy the jailbreak. Stock reading remains available;
BookSync must never recommend a reset to repair sync. Historical warnings are in the
[legacy index](https://www.mobileread.com/forums/showthread.php?t=320564).

Before jailbreaking, stay offline/airplane mode until following the exact current guide.
The [temporary filling guide](https://kindlemodding.org/jailbreaking/prevent-auto-update/)
is a preparation technique, **not a permanent BookSync storage policy**. Current modern
jailbreaks say OTA blocking is installed automatically; complete the
[post-jailbreak steps](https://kindlemodding.org/jailbreaking/whats-next/) and verify its
status before normal Wi-Fi use. For legacy devices use the matching bridge/hotfix and
maintained OTA blocker for that firmware. A folder named `update.bin.tmp.partial` alone
is not reliable on newer firmware. Router blocking can supplement, not prove, protection.
BookSync will not alter Amazon OTA services, install a jailbreak, downgrade firmware or
bundle a blocker. A changed firmware requires renewed compatibility acceptance.

## 4. What the companion owns, and the Kindle mapping

The table is the historical parity mapping; the BASIC implementation and deferred
capabilities are defined by the LibraryAdapter contract linked in §1.

Paths in this table are under `android/companion/app/src/main/java/net/fledgewing/orbitcompanion/`.
They are source evidence, not Kotlin code to run on Kindle. INTERFACE's Android
ContentProvider, JNI, UID/certificate checks, activities, wake locks and click channel
cannot be transplanted as-is.

| Android jobs / code read | Kindle design |
|---|---|
| `Worker.kt:20`, `LibraryReadModel.kt`, `LibraryFacets.kt`, `server/bookorbit/BookOrbitProjection.kt` | Daemon queue and neutral projections; port filters/counts/grouping/series/search and each operation's semantics, not just the C++ type names. UI gets bounded immutable windows. |
| `SyncOwner.kt:8`, `LifecycleQueue.kt:5` | One process and durable account/adapter-scoped journal owns match → stats → annotations/bookmarks → state → progress, position overrides/declines, unknown outcomes and retirement. Capture locators promptly, acknowledge only after durable commit. Reuse C++ owner/journal where equivalent; Android fixtures define parity. |
| `server/bookorbit/CacheStore.kt`, `server/bookorbit/CopiesLogic.kt`, catalog refresh/copy/finish commands | SQLite companion catalog with sole daemon writer, read-only bounded plugin snapshots; durable ledger/outboxes separated from rebuildable cache. C++ flat index is an internal alternative, not already an Android DB implementation. File identity, finish/Undo, copy replacement and generation recovery must be added to parity audit. |
| `server/bookorbit/AdapterWorker.kt:184` and download jobs exposed by Library | Streaming HTTPS to same-volume partial file, resume only for matching revision, size/digest/free-space admission, atomic rename and cancellation. Never replace an open book. Preserve sidecars and unresolved edition matches. No shell URL interpolation. |
| `server/bookorbit/BookOrbitCovers.kt`, `SleepPoolBuilder.kt`, `StorageLogic.kt` | Daemon ETag/cache/eviction and bounded image conversion; publish local references. Low-res grayscale thumbnails first, one decoder job at a time. Preserve protected books/history; cached-only sleep picture and post-paint cover batches of four. |
| `LibraryAccount.kt`, `AccountVault.kt:23`, `server/bookorbit/ServerCredentials.kt`, `server/bookorbit/BookOrbitAccount.kt:14` | Separate optional account/sync/acquisition slots, provenance and sign-out behavior. Local vault design below replaces Android Keystore. No password/key in snapshots, command line, logs or catalog DB. |
| `PersonalReading.kt`, `DevicePersonalReading.kt`, `ReadingStats.kt`, `StatsStore.kt`, `NextStop.kt`, `LocalDecor.kt` | Daemon reads KOReader statistics/sidecars using stable snapshots, aggregates/deduplicates and labels local/account coverage. Port all retained providers: highlights, anniversaries, vocabulary, buddy, recommendations, daily picks, calendar, progress geometry and battery history. Never scan on paint. |
| `OrbitService.kt`, `Core.kt`, `VpnConnectGate.kt`, `Reading.kt:19`, `Attention.kt` | KOReader owns hardware and foreground events through Library device services; daemon tracks reading/view/account epochs, bounded network leases and deadlines. No independent display, notification or restart path. |
| `Battery.kt`, battery logic and device settings | Sample native battery/charging scalars; daemon computes measured drain and uncertainty. Recalibrate per Kindle battery; do not import Android rate coefficients. Light and warmth only if native capability exists. |
| `Updater.kt`, `AndroidReleaseFeed.kt`, `PatchInstaller.kt` | Signed paired plugin+daemon installation; no APK, PackageManager or Android installer. Stage during idle, activate after KOReader exits; preserve data and rollback binaries as a pair. |
| `CommandProvider.kt`, `CallerTrust.kt`, settings sync, PIN, setup/status/report/diagnostics | Local IPC trust/limits, neutral settings and local diagnostics; UI stays in KOReader. Retain Settings PIN as a convenience gate, not root security. No Android launch intents or shared launcher apps page. |
| Add-on helpers, accessibility clicks, device-admin lock, companion activities/launcher | **Not needed on Kindle.** No Full/Add-on selector. Native keys, navigation and sleep use KOReader. Keep any applicable reader setting and escape route; Android permissions screens are inapplicable, not missing reading features. |

### Credential storage without Android Keystore

A jailbroken Kindle has no equivalent hardware-backed app sandbox. FAT-visible USB
storage cannot enforce Unix permission bits. Approved vault (owner, 2026-12-04):
device-bound authenticated encrypted records in BookSync-owned storage, key in a private non-exported filesystem directory
with mode 0700 and files 0600, created via a narrowly scoped installer operation.
Verify mount type, permissions and USB invisibility on each accepted firmware; exact
private location is **unverified**. Bind records to slot/origin/account using AAD, use
OS CSPRNG, atomic save and secret redaction. Do not derive a key from a serial or disguise
an adjacent file as secure encryption. Same-device root compromise can recover the key;
state this limitation plainly.

**Approved fallback in use (2026-12-04):** BookOrbit exposes no per-device scoped-key
creation. The adapter derives KOReader's sync credential from a transient password;
the vault stores only that derived credential, never the password. Storage uses
device-bound authenticated encryption with AAD in a private non-USB-visible directory
(0700; files 0600), with the documented root limitation and no passphrase by default.
The desired independently revocable per-Kindle key is not available on this server.
**Revoking one Kindle therefore means changing that account's sync password**, affecting
other clients using the same sync credential. Sign-out preserves pending reading events;
account changes isolate queues for explicit recovery. Private mount and device-binding
behavior still need device acceptance.

## 5. Architecture and lifecycle

| Option | Assessment |
|---|---|
| **A. C++ service port + Linux daemon (recommended)** | Shared firmware policy/journal/read-model work, small native runtime, real process isolation from UI; POSIX port and Lua IPC compatibility cost. GPL C++ code remains GPL; daemon distribution includes corresponding source/build recipe/licenses. AGPL plugin remains AGPL. Do not relabel firmware reuse MIT. |
| B. Companion inside KOReader, Lua + subprocesses | Pure Lua UI/model helpers reuse well. In-process networking, parsing and scans violate the free-UI-thread rule. A long-lived Lua subprocess with its own storage/network worker could satisfy it, but becomes another companion implementation and duplicates firmware policy. One subprocess per query/paint is rejected. |
| C. Portable Kotlin/JVM, Kotlin/Native, or remote helper | JVM brings runtime/RAM/old-ABI cost; Android APIs still need replacement. Kotlin/Native old ARM/kernel support is unverified. An optional BookSync server or LAN gateway can reduce local work, but must keep local capture/offline journals and direct mode; cannot become mandatory without a separate approval. A Rust rewrite offers no demonstrated advantage over existing host-tested C++. |

### Port boundaries

Build services only, not ESP display, FreeRTOS scheduler, Arduino HTTP or native reader.
Introduce POSIX storage handles, directory iteration, atomic publication, locks and
barriers; network TLS/HTTP/streaming with cancellation; monotonic deadlines and wall-clock
capture; worker executor and entropy. Use an actively maintained TLS/HTTP library built
for the actual ABI/kernel with CA verification, bounded redirects and no credential
forwarding across origins. Old system TLS/cert stores are not assumed usable. Never
set insecure TLS as the compatibility solution.

Host stubs prove compilation/testability, not POSIX correctness. Port `FilePublish`'s
failure semantics, fsync files and parent directories, reconcile uncertain publication,
handle short writes/EINTR, no-space/read-only media and mount loss. FAT durability needs
power-cut tests; ext filesystem assumptions must not leak onto the USB-visible volume.
Use a process lock in addition to C++'s process-local single-owner guard.

Native captures preserve KOReader XPointers/page locators and file revisions; do not
convert them to firmware locators. Match/stats/annotation/state/progress adapter services
need an explicit equivalence checklist against Android. C++ numeric identity fields must
not freeze backend-neutral opaque IDs into BookOrbit integer IDs; extend internal mapping
before adding Grimmory. This is a port, not an assertion of current feature completeness.

### IPC behind Library

Replace Android transport under Library with a Unix-domain socket in the private runtime
directory (never a world-writable socket on FAT or network listener). Versioned framed
messages, hard lengths, request IDs, protocol/product versions, capabilities, account epoch,
view ticket, deadlines and idempotency tokens. Owner/path validation rejects symlinks,
traversal, arbitrary writes and commands outside the fixed allowlist. Verify peer credentials
where the kernel supports them; same-root jailbreak apps cannot be isolated by UID alone.

UI invokes only Library; private transport services serialize requests and publish
ready snapshots. Preserve existing budgets: one batch/Home paint, ≤24 displayed catalog
rows, ≤16 KiB/widget, ≤16 requests/128 KiB request batch, four-cover completion windows.
Paint uses ready local data and never waits on daemon work or launches a subprocess.
Use nonblocking socket integration in KOReader's loop; bounded cache reads may be retained
where already permitted. Durable enqueue completion differs from transport acceptance:
reader intent is not acknowledged until persisted, including while reading. A killed daemon
leaves cached reading usable and retries from durable checkpoints; no second sync writer.

### Toolchain and resource gates

[KOReader's koxtoolchain](https://github.com/koreader/koxtoolchain#notes) distinguishes:
`kindle` → kindle-legacy (K2/DX/K3), `kindle5` → kindle (K4/Touch/PW1),
`kindlepw2` → PW2 and later soft-float, `kindlehf` → firmware ≥5.16.3 hard-float.
K `device.lua:593` selects these OTA families. Pin the cross-toolchain/sysroot and libc
symbol floor per family; do not use the desktop Linux or generic modern ARM binary.
Build kindlehf and kindlepw2 separately; select by the installed loader, never the model
name alone. ARMv6 is outside scope. The authorized [K2 proof](toolchain.md) pins both
toolchains and records stripped sizes and ABI requirements; it is not device acceptance.
Linux CI/container builds and QEMU user-mode loader tests precede physical tests; QEMU
on a modern host does not validate an old Kindle kernel.

**Proposed budgets, not measurements:** daemon stripped ≤12 MiB including private shared
libraries, installation pair ≤30 MiB excluding KOReader/caches; idle RSS ≤8 MiB, active
RSS ≤24 MiB excluding KOReader and any Tailnet process; one network/cover worker at a time.
On 256 MiB devices target active RSS ≤16 MiB or reduce concurrency and re-measure.
Reserve at least two update bundles plus journal growth and download staging before accepting
an install; never evict unacknowledged events to meet a quota. Measure p95/p99 RSS and Home
latency with a large EPUB open, 10k catalog and long history. Initial screen targets inherit
Home <500 ms/widget <50 ms as proposals; do not claim them from host tests. OOM must not
kill KOReader. Tailnet memory is additional and presently unverified.

### Start, stop, suspend and Wi-Fi

Start through a BookSync wrapper around the supported KOReader launcher: KUAL extension
on old devices, current scriptlet/KPM path where supported. Keep the stock KOReader launch
and Amazon reader escape. Daemon runs only for the KOReader session, with supervisor/PID
lock, bounded crash backoff and stale-socket recovery. On normal exit checkpoint, cancel
transfers, release network leases and stop daemon; on crash, lease expiry/orphan detection
must stop work. No boot init scripts or always-on polling in the first version. Always-on
would consume battery and continue after KOReader exits; defer until separately justified.

K [`device.lua:424`](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/device/kindle/device.lua#L424)
binds NetworkMgr's Wi-Fi on/off/reconnect and profile operations. K
[`device.lua:845`](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/device/kindle/device.lua#L845)
handles ReadyToSuspend; K
[`powerd.lua:323`](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/device/kindle/powerd.lua#L323)
emits Suspend/Resume through native device hooks. Use those services, not Android broadcasts
or an independent daemon Wi-Fi controller. Observe actual connected/disconnected state;
Wi-Fi enabled is not a usable route. Preserve manual Wi-Fi ownership and restore only a
lease BookSync acquired.

Capture/journal first; opportunistic sync on open/close/wake, explicit Sync and idle.
At suspend, best-effort bounded drain (10/15/20 s policy), with monotonic deadline and
cancellation; no promise that a Suspend callback can postpone physical sleep for 20 s.
ReadyToSuspend timing, powerd inhibition and hibernation behavior require model tests.
If no safe bounded hold is available, retain pending work for wake rather than defeat sleep.
Never wait synchronously in Lua. Release hold/route on every failure; prevent wake loops.
Sleeping CPUs do not run the daemon, timers or network. Resume revalidates clock, route,
TLS and account epoch. No spontaneous Wi-Fi-on, screensaver change, popup or restart
while foreground reading; retain only the already-approved position prompt exception.
Battery/charging and light scalars use K `powerd.lua:84,137,174,180,198` through Library;
no-light/no-warmth capability returns unavailable, not a dummy slider.

### Tailscale feasibility

[Userspace networking](https://tailscale.com/kb/1112/userspace-networking) removes the TUN
requirement and exposes an application proxy; it does **not** remove Go runtime/kernel
requirements. [Go's Linux support table](https://go.dev/wiki/Linux) requires Linux ≥3.2
for current Go; ARM's old ≥3.1 support ended at Go 1.23.12. Old Kindle kernels may be 2.6.x
or 3.0.x (**actual per-model kernels unverified**). An ARM download or static link therefore
does not prove current tailscaled works. A TUN device/module also cannot repair a syscall
ABI mismatch. Never ship an abandoned Go/Tailscale merely because it starts.

During device acceptance, test supported userspace tailscaled on the actual accepted kernel.
Adapter HTTP uses an explicit local SOCKS5/HTTP CONNECT proxy, remote DNS resolution,
TLS origin verification and no direct fallback when Tailnet is required. Do not set a
process-wide proxy for Amazon/KOReader traffic. Bind locally, protect control socket and
node keys, redact pairing material; use scoped device access. Revalidate reconnect, DERP,
DNS, time/expiry, sleep and revocation. Do not promise on-device pairing before these pass.

Owner decision (2026-12-04): **no gateway fallback** for this release; Tailscale must run
on-device. Unsupported kernels block acceptance rather than silently changing topology. Reusing MicroLink would require removing ESP/lwIP/FreeRTOS coupling and
security review; not an already proven POSIX option. Native current Tailscale feasibility,
RSS and old-kernel support remain a release blocker because on-device Tailnet is mandatory.

## 6. Auth verdict and operation coverage

**The premise that BookSync's Android path requires App Attest is not supported by the
pinned code.** BookOrbit's official mobile routes can require it; BookSync never produces
or forges it. Android's `server/bookorbit/BookOrbitAccount.kt:50,86,197` uses native account
login plus a deliberate allowlist, while sync/acquisition credentials stay independent.
See [server-contract: App attestation](../../server-contract.md#app-attestation).

Legacy X authentication sends `x-auth-user` and `x-auth-key` using a **separate KOReader
sync login**, with the legacy MD5-derived password key, not the web-account password.
X [`lib/BookOrbitSync/BookOrbitSyncClient.cpp:473`](https://github.com/agosez/CrossInk-Bookorbit/blob/87e2e1984481e8a3d996f12b34b50a383f9013b8/lib/BookOrbitSync/BookOrbitSyncClient.cpp#L473)
and [`:604`](https://github.com/agosez/CrossInk-Bookorbit/blob/87e2e1984481e8a3d996f12b34b50a383f9013b8/lib/BookOrbitSync/BookOrbitSyncClient.cpp#L604)
show headers and `/users/auth`. F15 `server/bookorbit/Auth.cpp:31` supports either deriving
this key or accepting an already-derived key. The derived value itself is a credential,
not secure password storage. Never log it or substitute the web password automatically.

B [`koreader-auth.guard.ts:22`](https://github.com/bookorbit/bookorbit/blob/c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7/server/src/modules/koreader/koreader-auth.guard.ts#L22)
checks sync enabled, secret, active account and KOReaderSync permission. Catalog/plugin
controllers apply that guard, not App Attest. Authentication does not waive per-operation
permissions, file visibility, edition compatibility or validation.

| Required operation | Legacy sync login verdict at B | Evidence / gap |
|---|---|---|
| Validate sync login; pull/push position | Covered | [`koreader.controller.ts:55–76`](https://github.com/bookorbit/bookorbit/blob/c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7/server/src/modules/koreader/koreader.controller.ts#L55); bulk plugin progress also available |
| Match, page stats, annotations/exchange/pending/ack, bookmarks/exchange/ack, book states, progress | Covered by protocol; Kindle transport/locators still need parity tests | [`koreader-plugin.controller.ts:29–92`](https://github.com/bookorbit/bookorbit/blob/c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7/server/src/modules/koreader/koreader-plugin.controller.ts#L29) |
| Catalog/root/dashboard/sections, books/manifest/detail/series, thumbnails, file download, read status/rating | Covered by protocol, subject to library rights | [`koreader-catalog.controller.ts:24–112`](https://github.com/bookorbit/bookorbit/blob/c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7/server/src/modules/koreader/koreader-catalog.controller.ts#L24); bounded local projections replace server Home UI |
| OPDS acquisition and sharp covers | Independent OPDS login/token, **not covered by sync credentials** | [`opds.controller.ts:229`](https://github.com/bookorbit/bookorbit/blob/c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7/server/src/modules/opds/opds.controller.ts#L229); sync-auth catalog thumbnails remain available |
| Account-wide days/hours/sessions/finishes/goals; create/provision connector; account session | **Not covered by legacy sync login alone** | Android allowlist in `BookOrbitAccount.kt:86,197`; native bearer login path requires its own port and audit. Manual connector provisioning elsewhere works for initial sync. Local stats stay available and labeled; do not silently promise account parity. |
| Official mobile endpoints, attested journals/notebooks/widgets/preferences/uploads/TTS | Unavailable when guarded; not needed to bypass for core reading | B [`app-attest.guard.ts:26`](https://github.com/bookorbit/bookorbit/blob/c1dd6b4f1947ff50843a155e12e70f1e7d15f0c7/server/src/modules/app-attest/app-attest.guard.ts#L26); preserve unsupported local data for export/future adapters |
| Reading controls, layout, decor, updates, battery, local highlights/stats | Local Library services; no server login needed | Capability gating must preserve signed-out/offline reading |

Thus **yes for core catalog/download/reading lifecycle; no for every Android account
operation with that one login**. Account bearer and OPDS slots can close authorized gaps;
a future BookSync server can aggregate only what its own backend credentials permit.
Neither a gateway nor server mode launders App Attest rights. A 401/403 must leave local
queues intact, disable only the denied capability and never retry via another credential
kind or unofficial mobile identity. Re-run `tools/attest-check` against the release pin;
new server versions can revoke this feasibility result.

## 7. Shared plugin and device iteration

The shipping 0.12.1 screens, widgets and reading flows run above LibraryAdapter; Kindle
supplies transport and native device services rather than separate screens. BASIC
capabilities are backed by the C++ Library services; LATER/N/A entries stay explicitly
unsupported or use the appropriate native device service. Preserve native books,
sidecars, reading history and stock KOReader/Amazon escape routes.

Owner ruling **2026-12-03: device-first, iterate on the device**. There is no prerequisite
UI mockup approval. Use the r1 bundles to validate the existing basic flows, Private
connection QR pairing, grayscale layout, page buttons and reading gate on priority devices,
then fix observed issues. No device acceptance is claimed by host tests or this docs PR.

## 8. Updates, trust and recovery

Extend the [existing Ed25519 root → release-key certificate → artifact signature](../release-signing.md)
chain. Keep its existing domain strings and serial revocation semantics; do not invent an
unsigned Kindle exception. Proposed assets: a Kindle bundle per ABI containing stamped
plugin, daemon, dependency manifest/licenses and compatibility manifest, signed as one
artifact. The manifest binds product version, ABI/firmware family, protocol and hashes;
outer signature binds immutable release tag, exact asset name and digest. Preserve stable,
RC and preview ordering and withdrawal/recovery policy. No tags/releases/workflows are
created by this study; feed path/schema and unified-release integration are future work.

Pin root public key/minimum serial in installer/updater; first installation is a manual
verified bootstrap, not trust-on-first-download. Require signatures from day one on Kindle
even if legacy enforcement defaults are permissive. Verify signed feed **and** artifact,
HTTPS/origin restrictions, length/hash, key certificate/revocation, version and ABI before
unpacking. SHA256SUMS alone is not authenticity. Reject traversal, symlinks, special files,
extra executable paths, decompression bombs and insufficient staging space.

Stage versioned directories with a small installer separate from the daemon being replaced.
While nobody is reading, exit KOReader normally, stop worker, atomically select the complete
pair, restart only through the chosen launcher, then validate handshake/local open/capture.
Keep prior binaries and a durable activation journal. Never mix plugin and daemon versions;
never update KOReader, jailbreak or Amazon firmware as a side effect. Activation cannot
rewrite user data destructively; version storage, preserve unknown records, back up before
migration and support old-binary return or forward recovery without discarding newer queues.
A failed validation restores the pair with compatible data; incompatible downgrade refuses
activation rather than resetting the library. Offline manual recovery must remain possible.

Use existing signing tools and shared version source; build jobs have no signing secrets,
separate publication job signs/verifies completed artifacts. New Kindle tests must join
emulated release gates; maintainer device acceptance precedes any release. This docs PR
publishes nothing and never calls sideload tools.

## 9. Phases, estimates and acceptance

Estimates are **worker-days**, not elapsed time or approved work. Re-estimated 2026-12-04
for browse/download/read on PW11 and Oasis, with mandatory on-device Tailscale. These are
historical planning ranges, not a remaining-work estimate after r1. BASIC services and
test bundles now exist; kernel, vault and UI behavior still need device acceptance.
The device-first ruling replaces a separate mockup approval stage.

| Slice | Basic-release outcome / dependency | Days |
|---|---|---:|
| K0 | Exact PW11/Oasis/older-PW model, firmware, loader and kernel inventory; choose acceptance profiles | 1–2 |
| K1 | POSIX storage + IPC foundation, supervisor and recovery; existing worker owns implementation | 4–6 |
| K2 | Both pinned toolchains, neutral-service link/size/ABI proof; then complete transport/RSS/loader proof | 2–3 |
| K3 | Mandatory current on-device Tailscale kernel/RSS/reconnect/suspend feasibility; stop per unsupported device | 2–4 |
| K4 | Iterate basic flows on priority devices; approved credential fallback in use | 1–2 |
| K5 | Bounded neutral catalog windows, cached browse and Library transport | 3–5 |
| K6 | Streaming authenticated download, digest/space/cancel/recovery and native read/open path | 3–5 |
| K7 | Derived sync-credential vault, account-wide revocation and TLS/proxy trust | 2–4 |
| K8 | Reading gate, session lifetime, Wi-Fi/suspend and Tailnet hardening | 3–5 |
| K9 | Signed paired bootstrap/recovery packaging and basic-release fault gates | 3–5 |
| K10 | Maintainer-run PW11/Oasis acceptance, preservation evidence and capability/docs update | 3–5 |
| **Basic total** | **Conditional on on-device Tailscale feasibility; includes foundation work, not a new assignment** | **27–46** |
| Optional progress | Capture/persist/reconcile progress with one owner; include only if cheap after audit | 2–4 |
| Older Paperwhites | Per-device ABI/kernel/RAM acceptance and mitigation, after exact inventory | 2–4 |

K2 downloads and host cross-compilation are explicitly authorized by the owner. K1 is already
being built by a separate worker on `kindle/0.13-foundation`; this docs work does not modify
that branch. The credential fallback is implemented; proceed with device-first iteration.
This docs task does not operate devices. Full Home/widgets/account parity
and button-only navigation are excluded, rather than hidden inside the smaller estimate.
If current Tailscale cannot run on a priority device kernel, re-estimate or narrow the supported
matrix with the owner; no gateway or obsolete runtime substitution is approved.

Acceptance evidence for the implemented basic surfaces must include (five-phase sync
and position-specific cases apply only if progress sync is enabled):

- Source guards: no UI/private transport/backend dependency leaks; a fake second backend
  proves neutral requests and unsupported/error behavior, including opaque identifiers.
- Protocol and storage fault tests: truncated frames, lost ACK, timeout after server commit,
  duplicate/reordered events, restart in every phase, corrupt journal tail, power loss during
  generation/update, ENOSPC/read-only/USB mount loss, malicious paths and account switches.
- Realistic synthetic library/history: 10k books, large annotations, offline open/turn/close,
  edition changes, sleep mid-request and wake with expired auth; no double writes,
  no unacknowledged eviction, no stale-view redraw or unexpected reader restarts.
- Preservation comparison before/after: books, sidecars, highlights/bookmarks, dictionaries,
  fonts, native stats, settings, reading position and queued captures. Failed imports retain
  originals and report gaps. Never use a child's/friend's only data copy as a test fixture.
- Maintainer alone runs device checks: launcher/escape, suspend/hibernation, USB ownership,
  light/battery, installed ABI, OOM pressure and measured latency/RSS/idle battery drain.
  Agents never use adb, serial or jailbreak/install/sideload commands.

Principal risks: old-kernel TLS/Go incompatibility; C++ services not yet merged/feature complete;
IPC projection mismatch; FAT/private-key storage assumptions; duplicate native sync writers;
suspend interrupting durability; tiny flash/free space and aged batteries; page-button UI;
firmware updates invalidating launchers/ABI; license obligations and update rollback across
schema versions. Core reading and durable intent take priority over catalog freshness.

## 10. Maintainer decisions and next evidence

Owner decisions recorded **2026-12-04**, superseding the study's assumptions:

1. **Priority devices:** Paperwhite 11th generation, Oasis 1 and Oasis 2, plus some older
   Paperwhites. Priority PW11 + Oasis. No button-only Kindles; exact older PW models unknown.
2. **Network decided:** Tailscale on-device is required. A LAN Tailnet gateway is not an
   accepted substitute. Current-runtime kernel compatibility is a per-device release gate.
3. **Secrets approved fallback in use, 2026-12-04:** BookOrbit has no per-device scoped-key
   creation. Store KOReader's derived sync credential, never the password, in the private
   device-bound authenticated vault with AAD (directory 0700/files 0600, not USB-visible).
   Document root access limits; no passphrase by default. Revoking a Kindle requires
   changing that account's sync password; independent per-Kindle revocation is unavailable.
4. **First-release scope decided:** browse books, download, read; reading progress sync only
   if cheap. No fancy UI/provider/account parity requirement for the first release. Preserve
   native books, sidecars, settings and history, including unsupported records and queues.
5. **Toolchain download approved:** KOReader koxtoolchain for kindlehf and kindlepw2; Linux
   builds in existing local Docker images under Colima. No device access, new container
   images or unrelated downloads. [Toolchain findings and limits](toolchain.md).
6. **UI iteration decided, 2026-12-03:** device-first; iterate on priority devices without
   a prerequisite UI mockup approval. Shared shipping plugin UI is retained above
   LibraryAdapter; BASIC daemon services and r1 test bundles exist.

Next evidence: device acceptance of r1 on priority devices, including actual kernel/ABI,
private mount and vault behavior, QR pairing, browse/download/read/progress, suspend and
recovery. Measure daemon plus Tailnet memory and preserve all reading data. Record only
sanitized results; no serials, secrets, hostnames, account names or network addresses.
Paired-update recovery and backend independence remain requirements. No release or device
acceptance is implied by these implementation notes.
