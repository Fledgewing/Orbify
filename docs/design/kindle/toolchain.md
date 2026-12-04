# Kindle K2 toolchain and feasibility proof

Evidence date: 2026-12-04. Host-only experiments, no device tests. This is a
**partial neutral-service link/size proof**, not a completed daemon or release acceptance.
The owner requires on-device Tailscale; unknown kernel compatibility remains a blocker.

## Implementation update (2026-12-04)

[r1 bundles and validation](https://github.com/Fledgewing/booksync-firmware/blob/7cfce11b988b5b446c4ebb6b7875913cc082641a/docs/kindle/validation.md)
now exist; **no device acceptance yet**. The C++ daemon answers BASIC operations using
0.12 Library services. The [shipping-plugin contract](https://github.com/Fledgewing/BookSync/blob/daac6e0c8aea2b73b4e2fe1ae053165d7e50e4ad/docs/kindle/library-ops.md)
counts 65 BASIC / 90 LATER / 23 N/A inventory rows. The shipping 0.12.1 plugin is unchanged
above LibraryAdapter, with Kindle transport/native services below it. Userspace Tailscale
uses SOCKS5 and Settings → Private connection provides QR pairing.

BookOrbit has no per-device scoped-key creation. The approved fallback stores KOReader's
derived sync credential in a private device-bound authenticated vault with AAD, never the
password. Revocation requires changing that account's sync password. Root limitations and
0700/0600 permissions still apply. Owner ruling 2026-12-03 is device-first iteration.
The K2 measurements below remain historical subset evidence, not current bundle totals.

## Inputs and isolation

- BookSync docs branch `docs/kindle-013-decisions`, created from `origin/main` at `e38c10cc`.
  Main did not contain the study: DESIGN.md is imported from the supplied BookSync checkout's
  study commit `552d04b5`, then revised with the owner's decisions. Historical 0.12 source
  references remain historical evidence, not a claim that those features ship in Kindle.
- Firmware read-only export: `origin/dev/0.12-device` at
  `8f09e6dbccdabfcf1bf4a8fbbe567542da372dce`. No firmware sources changed, no K1 branch
  checkout or worktree mutation. Source code compiles as C++20, not C++17.
- Existing image `booksync-f46-simulator:local`, image ID prefix `24550055e8a0`,
  Linux/amd64 under Colima. Invocation uses `DOCKER_CONTEXT=colima`,
  `--platform linux/amd64 --pull=never --network none`; all mounted files are under `~`.
  No container image, package, TLS library or Tailscale binary was downloaded.
- Only the two approved KOReader release archives were downloaded. Git/API/web source
  inspection was read-only; no new third-party source checkout or dependency installation.

## Installed toolchains

[koxtoolchain release 2026.08](https://github.com/koreader/koxtoolchain/releases/tag/2026.08),
source commit `6a4407a3cbb5fb2e3513e63c0fd12fcdbe1380af`. Both report GCC 14.4.0.
Local SHA-256 values match the release asset API digests (integrity, not a separate signature).

| Profile | Compiler path (relative to home) | Archive SHA-256 |
|---|---|---|
| kindlehf | `booksync-review/toolchains/kindlehf/x-tools/arm-kindlehf-linux-gnueabihf/bin/arm-kindlehf-linux-gnueabihf-g++` | `8cc7dfbd71abd78f9e947d6b2e20670288a4402edc7b07176bca791f7eaf87d0` |
| kindlepw2 | `booksync-review/toolchains/kindlepw2/x-tools/arm-kindlepw2-linux-gnueabi/bin/arm-kindlepw2-linux-gnueabi-g++` | `84bc8b4143796ba0c9e6306aefc596ca2e2685cf9174a285bb14f36425de8104` |

Each toolchain includes `share/<triple>-ct-ng.config.bz2` (under its triple directory).
Reading those shipped configs gives the following **toolchain constraints**, not device kernels:

| Profile | CPU / floating-point ABI | Sysroot glibc | Linux headers | Configured minimum kernel |
|---|---|---|---|---|
| kindlehf | Cortex-A9 / hard | 2.20 | 4.1.52 | 4.1 |
| kindlepw2 | Cortex-A9 / softfp | 2.12.2 | 3.0.101 | 3.0.35 |

“softfp” still permits VFP instructions; it uses the soft calling convention. It is not
an ARMv6/no-FPU build. Runtime package selection must follow KOReader's loader detection,
not a generic “Oasis = hard-float” assumption. Oasis 1/2 do not become hard-float merely
because both toolchains compile; the original study records their 5.16.2.1.1 firmware ceiling.
PW1 predates the kindlepw2 family and needs `kindle5` if it is among the unspecified older
Paperwhites; that third download/build was outside this task.

## What was compiled

`probe`: a minimal C program calling `puts`, `-Os -static`, then target `strip`.
`services`: full object linkage of the following unmodified production units, C++20,
`-Os -static`, then target `strip`. **No LTO or section garbage collection** is used,
so an empty main cannot discard the selected service objects.

- Services: Queries, PositionPolicy, ProgressView, SyncOwner, Finish, Delivery.
- Storage: Index, Identity, ProjectionStore, FilePublish, LifecycleJournal, PositionStore,
  LocalReading, SourcePaths.
- System: ReadingGate.

Existing `test/host/file_publish/stubs/Logging.h` and in-memory `HalStorage.h` supply host
ports; the latter is copied outside firmware and gets only
`uint64_t fileSize64() const { return fileSize(); }` for the newer PositionStore API.
These map-backed test files are not POSIX durability or performance evidence. No backend,
ESP or Arduino implementation is linked. The only additional seam is `SourceFile::lookupDigest`: an external host stub returns
false (unavailable) without producing a digest. ProgressView's SourcePaths dependency
otherwise pulls in the production host OpenSSL hash implementation, which is not supplied
by these sysroots. This explicitly excludes real file hashing and download integrity from
the proof; no cryptographic verification is reported as successful. There are no unresolved-
symbol allowances.

An additional `services-dynamic` links identical objects with
`-static-libstdc++ -static-libgcc` and dynamic libc, exposing actual imported glibc versions.
Static binaries have no dynamic glibc symbol requirement: report that as **N/A**, not “GLIBC_0”.
They still embed the sysroot libc and retain its configured kernel requirement.

| Profile | Binary | Stripped bytes | MiB | Highest required dynamic glibc version |
|---|---|---:|---:|---|
| kindlehf | probe | 382,072 | 0.364 | N/A — static |
| kindlehf | services | 509,328 | 0.486 | N/A — static |
| kindlehf | services-dynamic | 141,288 | 0.135 | GLIBC_2.17 |
| kindlepw2 | probe | 371,876 | 0.355 | N/A — static |
| kindlepw2 | services | 499,124 | 0.476 | N/A — static |
| kindlepw2 | services-dynamic | 141,284 | 0.135 | GLIBC_2.4 |

Budget: §5 proposes stripped daemon plus private shared libraries ≤12 MiB (12,582,912
bytes). The selected core is below it on both ABIs, leaving substantial byte headroom.
This does **not** establish the complete daemon budget: TLS/HTTP, IPC/supervisor, vault,
JSON/projections beyond these units, download hashing, packaging, and any other retained
services are absent. Tailnet is additional to the daemon budget; it was not built or measured in this K2
experiment. The r1 implementation update above links later bundle evidence. No binary was run on a Kindle or under an old-kernel emulator; no RSS/latency
acceptance is claimed.

Local reproducibility artifacts are in `~/booksync-review/kindle-k2-proof/`: `build.sh`,
`probe.c`, `main.cpp`, the external stub copy, compiler logs, objects, binaries and per-binary
`*.elf.txt` from target `readelf -h -l -A -V`. The read-only firmware export is
`~/booksync-review/kindle-k2/`. Re-run with the same archive digests and source commit.
A second build from the documented recipe in a fresh output directory reproduced all
six binaries byte-for-byte. The reviewed build recipe is included below; use a fresh output directory to avoid reuse
of local objects.

```sh
# Export the firmware pin into ~/booksync-review/kindle-k2 first.
# Bind it read-only at /source, the installed toolchains read-only at /toolchains,
# and a fresh writable proof directory at /proof. Run inside the existing image.
mkdir -p /proof/stubs
cp /source/test/host/file_publish/stubs/HalStorage.h /proof/stubs/HalStorage.h
sed -i '/size_t fileSize() const/i\  uint64_t fileSize64() const { return fileSize(); }' /proof/stubs/HalStorage.h
cat > /proof/probe.c <<'EOF'
#include <stdio.h>
int main(void) { return puts("BookSync Kindle K2 probe") < 0; }
EOF
cat > /proof/main.cpp <<'EOF'
#include <cstdio>
int main() { return std::puts("BookSync neutral service link proof (host storage model)") < 0; }
EOF
cat > /proof/hash-unavailable.cpp <<'EOF'
#include "booksync/storage/SourceFile.h"
namespace booksync::storage {
bool SourceFile::lookupDigest(std::initializer_list<std::string_view>, Revision&) { return false; }
}
EOF
set -eu
cd /proof
for target in kindlehf kindlepw2; do
 case "$target" in kindlehf) triple=arm-kindlehf-linux-gnueabihf;; kindlepw2) triple=arm-kindlepw2-linux-gnueabi;; esac
 bin=/toolchains/$target/x-tools/$triple/bin/$triple
 mkdir -p "$target"
 "$bin-gcc" -Os -static probe.c -o "$target/probe"
 "$bin-strip" "$target/probe"
 for unit in services/Queries services/PositionPolicy services/ProgressView services/SyncOwner services/Finish services/Delivery storage/Index storage/Identity storage/ProjectionStore storage/FilePublish storage/LifecycleJournal storage/PositionStore storage/LocalReading storage/SourcePaths system/ReadingGate; do
   if [ -f "$target/$(basename "$unit").o" ]; then continue; fi
   "$bin-g++" -std=c++20 -Os -I/proof/stubs -I/source/test/host/file_publish/stubs -I/source/src -c "/source/src/booksync/$unit.cpp" -o "$target/$(basename "$unit").o"
 done
 "$bin-g++" -std=c++20 -Os -static -I/proof/stubs -I/source/test/host/file_publish/stubs -I/source/src main.cpp hash-unavailable.cpp "$target/"*.o -o "$target/services"
 "$bin-strip" "$target/services"
 "$bin-g++" -std=c++20 -Os -static-libstdc++ -static-libgcc -I/proof/stubs -I/source/test/host/file_publish/stubs -I/source/src main.cpp hash-unavailable.cpp "$target/"*.o -o "$target/services-dynamic"
 "$bin-strip" "$target/services-dynamic"
 for artifact in probe services services-dynamic; do
  wc -c "$target/$artifact"
  "$bin-readelf" -h -l -A -V "$target/$artifact" > "$target/$artifact.elf.txt"
 done
 "$bin-g++" -v 2> "$target/compiler.txt"
done
```

## TLS and HTTP dependency choice

Use the already locally present **Arduino-wolfSSL 5.7.2 / wolfSSL C library**, under the
firmware checkout's `.pio/libdeps/x4-pro/Arduino-wolfSSL/src/`; its
`wolfssl/version.h:31` identifies 5.7.2. The firmware pin declares it at
[`platformio.ini:264`](https://github.com/Fledgewing/booksync-firmware/blob/8f09e6dbccdabfcf1bf4a8fbbe567542da372dce/platformio.ini#L264).
For Kindle, compile its portable C/POSIX portions, not its Arduino or ESP glue. License
review and a current security/configuration review remain necessary before shipping.

wolfSSL supplies TLS, not HTTP. Use BookSync's bounded HTTP framing/streaming transport
behind the daemon adapter, with POSIX sockets and an explicit local Tailscale proxy; do
not add libcurl, another TLS stack, or borrow a desktop OpenSSL library. This is a transport
choice, **not a cross-built TLS/HTTP proof**: neither wolfSSL nor HTTP is included in the
reported core sizes. Certificate validation, hostname/SNI, trust roots, secure clock,
remote DNS, cancellation and fail-closed proxy behavior still require implementation and
tests. The existing download service's host SHA API also needs a reviewed wolfCrypt bridge;
it was not silently replaced with a no-op hash in this experiment.

## Kernel / Tailscale feasibility on paper

All K references below are the local pinned KOReader commit
`9192014d8bd82a91dc1012473be0f238dedfdb54`.
[K `device.lua:43–47`](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/device/kindle/device.lua#L43)
detects hard-float by `/lib/ld-linux-armhf.so.3`;
[K `device.lua:593–607`](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/device/kindle/device.lua#L593)
chooses `kindlehf`, `kindlepw2`, `kindle` or `kindle-legacy` at runtime.
It does not publish per-model Amazon firmware ranges or kernel release numbers.

| Priority-device scope | KOReader model / documented family | Kernel version documented in inspected K sources | Meets current Go ≥3.2 floor? |
|---|---|---|---|
| PW11 (2021) | PaperWhite5 / MTK; hard-float when armhf loader present, otherwise runtime-selected soft family | **Unknown** | **Unknown** |
| Oasis 2 | Oasis2 / Zelda, i.MX family; runtime-selected ABI | **Unknown** | **Unknown** |
| Oasis 1 | Oasis / i.MX family; runtime-selected ABI | **Unknown** | **Unknown** |
| Older PW2/PW3/PW4, exact target set unconfirmed | PaperWhite2/3/4; runtime-selected ABI | **Unknown** | **Unknown** |
| PW1, only if among “older Paperwhites” | PaperWhite / pre-Wario `kindle` family on soft firmware; would need kindle5 toolchain | **Unknown** | **Unknown** |

Model evidence: [PW1/PW2 K:982–1000](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/device/kindle/device.lua#L982),
[PW3/Oasis1/Oasis2 K:1018–1054](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/device/kindle/device.lua#L1018),
[PW4/PW5 K:1076–1126](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/device/kindle/device.lua#L1076),
[hardware-family detector K:18–40](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/frontend/device/kindle/device.lua#L18).
The firmware *package* families are documented above; numeric Amazon firmware versions
remain unknown from this source. Do not substitute the study's external jailbreak matrix
for a KOReader kernel/firmware assertion.

The related launcher checks `2.6.31-rt11-lab126`
([K `platform/kindle/koreader.sh:200`](https://github.com/koreader/koreader/blob/9192014d8bd82a91dc1012473be0f238dedfdb54/platform/kindle/koreader.sh#L200))
and a `<2.6.23` CLOEXEC threshold (same file:235–237), but does not map either to these
models. No per-model kernel conclusion follows. The pinned `base` submodule is not
populated locally; no additional source was downloaded to fill that gap.

Current stable Tailscale queried through GitHub releases is **v1.106.4**, commit
`495fc46e0376ace00c2c941cafd9d43a7be01e73`;
[its go.mod:3](https://github.com/tailscale/tailscale/blob/495fc46e0376ace00c2c941cafd9d43a7be01e73/go.mod#L3)
requires **Go 1.27.4**. [Go's minimum requirements](https://go.dev/wiki/MinimumRequirements)
specify Linux **3.2 or later for Go 1.24+**, plus futex/epoll kernel support. Thus a
confirmed 2.6.x or 3.0.x device would fail the current runtime floor; a confirmed ≥3.2
kernel passes that floor only, not full Tailscale acceptance. The kindlepw2 sysroot's
3.0.35 minimum is compatible with kernels below Go's floor and proves nothing about
Tailscale support.

[Tailscale userspace networking](https://tailscale.com/kb/1112/userspace-networking)
avoids TUN but not Go's syscall/kernel requirements. Neither a static C++ executable nor
a working compiler proves tailscaled, pairing, RSS, DNS, DERP or suspend behavior.
Owner-required on-device Tailscale is unresolved for **all listed devices** on this evidence;
there is no approved LAN-gateway or obsolete Go/Tailscale fallback.

## Separate on-device Tailscale feasibility note

The firmware worker's [Tailscale feasibility note on `kindle/0.13-tailscale`](https://github.com/Fledgewing/booksync-firmware/blob/kindle/0.13-tailscale/docs/kindle/tailscale.md)
([inspected revision `e4167b69`](https://github.com/Fledgewing/booksync-firmware/blob/e4167b691992011e061976b237dbeca70fc0b052/docs/kindle/tailscale.md))
records offline inspection of the official **1.106.4 static ARM EABI5 soft-float** build
(`GOARM=5`, `CGO_ENABLED=0`). The two unmodified binaries total **70,653,097 bytes
(67.38 MiB)**; this is additional to the C++ daemon. **RSS is unmeasured**: no successful
ARM32 execution, pairing or device acceptance is reported.

That note assesses **PW11, Oasis 2 and PW4 as plausible**, and **Oasis 1 and PW1–3 as
likely kernel-blocked**, conditional on its explicitly unverified kernel-family
recollections. These are hypotheses pending actual device kernel checks, not new kernel
facts from KOReader or support claims. The unknown entries above remain unknown.
The note's Go-floor discussion was not freshly verified there; the separately cited Go
requirements above provide this document's source for the ≥3.2 floor. No binaries or
libraries were downloaded for this documentation update.

## Next gates

Validate r1 on priority devices: kernel/runtime support, private storage and device-bound
vault, QR pairing, bounded BASIC flows, suspend/recovery and total memory including
Tailnet. Iterate the shipping UI on the device under the 2026-12-03 ruling; no separate
mockup approval gate applies. Test results and bundles do not constitute device acceptance.
