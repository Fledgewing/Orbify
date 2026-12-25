"""BookSync's additions to the fetched crossink-simulator package (simulator builds only).

tailnet_build.py runs this in a simulator env, after upstream's own package patcher
(test/integration/ci/patch_simulator_package.py, when the checkout has one). Each step looks for
its marker first, so a rerun is a no-op; a step whose anchor is gone stops the build, which is how
a re-pinned simulator that changed the code shows.

1. heap_caps_get_minimum_free_size (patch 0022's background sync logs it) and heap_caps_realloc
   (the write-through cache's PSRAM allocator, patch 0029): the package lacks both.
2. The scripted heap (ORBIFY_SIM_HEAP): a timeline that caps the internal heap the firmware is
   told about, so the heap floors' decisions run (wait, stop a transfer, skip a cover decode).
   "0:120000/60000;30000:20000/14000" = from 0 ms after the process started, at most 120000 B
   free with a 60000 B largest block; from 30 s, 20000/14000. A step written "w100:..." counts
   from the process's first WiFi.begin() instead: the heap a device has once its Wi-Fi driver
   (and Tailscale) took their share, which the firmware's own checks before starting Wi-Fi
   must not see. The profile cap now also rejects capability allocations and
   C++ new beyond the remaining free/block budget. Allocator bookkeeping and
   host-only screenshot pixel storage are excluded; application TLS is charged
   explicitly because host curl does not execute device wolfSSL. See the
   measured profile inputs in docs/design/XTEINK-BUILD-NOTES.md.
"""

from pathlib import Path

INPUT_CLOCK_HEADER = "orbify_sim_input.h"
INPUT_CLOCK = """\
// SPDX-License-Identifier: MIT
// BookSync: opt-in script time from the first input poll, after boot setup.
#pragma once
#include <cstdlib>
namespace orbify_sim_input {
struct Clock {
  bool started = false;
  unsigned long origin = 0;
  unsigned long elapsed(unsigned long processMs, bool relative) {
    if (!relative) return processMs;
    if (!started) { origin = processMs; started = true; }
    return processMs - origin;
  }
};
inline unsigned long now(unsigned long processMs) {
  static Clock clock;
  static const bool relative = std::getenv("ORBIFY_SIM_INPUT_FROM_POLL") != nullptr;
  return clock.elapsed(processMs, relative);
}
} // namespace orbify_sim_input
"""


def patch_input(src_dir):
    """Opt-in input epoch; absolute scripts/screenshots keep their existing clock."""
    changed = []
    header = Path(src_dir) / INPUT_CLOCK_HEADER
    if not header.exists() or header.read_text() != INPUT_CLOCK:
        header.write_text(INPUT_CLOCK)
        changed.append(INPUT_CLOCK_HEADER)
    include = '#include "SimulatorInput.h"\n'
    clock = "  const unsigned long now = millis();\n"

    def transform(text):
        if include not in text or clock not in text:
            return text
        return text.replace(include, include + '#include "orbify_sim_input.h"\n', 1).replace(
            clock, "  const unsigned long now = orbify_sim_input::now(millis());\n", 1)

    _edit(Path(src_dir) / "HalGPIO.cpp", "orbify_sim_input::now", transform, changed, "input poll clock")
    return changed

# The host has no flash cache. Model the ESP-IDF cache_utils.c stack assertion
# explicitly, so simulator builds exercise the same caps API as the S3 build.
FLASH_MODEL = """\
// SPDX-License-Identifier: MIT
#pragma once
#include <cstdlib>
#include <cstdio>
#include <esp_heap_caps.h>
#include <freertos/task.h>
namespace orbify_sim_flash {
inline thread_local uint32_t stackCaps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
inline void write() {
  if (!std::getenv("ORBIFY_SIM_FLASH_ON_CONNECT")) return;
  static thread_local bool done = false;
  if (done) return;
  done = true;
  if (!(stackCaps & MALLOC_CAP_INTERNAL)) {
    std::fprintf(stderr, "Flash cache disabled with external task stack\\n");
    std::fflush(nullptr); std::_Exit(87);
  }
  std::fprintf(stderr, "Flash write on internal task stack: %s\\n", pcTaskGetName(nullptr));
}
}
"""
CAPS_TASK = """\
// SPDX-License-Identifier: MIT
#pragma once
#include <freertos/task.h>
#include <orbify_sim_flash.h>
#include <memory>
struct OrbifySimCapsCall { void (*fn)(void*); void* arg; uint32_t caps; };
inline BaseType_t xTaskCreateWithCaps(void (*fn)(void*), const char* name,
    uint32_t bytes, void* arg, BaseType_t priority, TaskHandle_t* task, uint32_t caps) {
  auto* call = new OrbifySimCapsCall{fn, arg, caps};
  return xTaskCreate([](void* p) {
    std::unique_ptr<OrbifySimCapsCall> call(static_cast<OrbifySimCapsCall*>(p));
    orbify_sim_flash::stackCaps = call->caps;
    call->fn(call->arg);
  }, name, bytes, call, priority, task);
}
"""


def patch_storage(src_dir):
    """Opt-in SdFat semantics: creating an existing final directory fails.

    The package's POSIX EEXIST success hid device-only marker failures. Keep
    this in BookSync's package shim, never patch the upstream project.
    """
    changed = []
    anchor = '  return ::mkdir(full.c_str(), 0777) == 0 || errno == EEXIST;'
    def transform(text):
        return text.replace(anchor, '  if (std::getenv("ORBIFY_SIM_SDFAT_MKDIR"))\n'
                            '    return ::mkdir(full.c_str(), 0777) == 0;\n' + anchor, 1)
    _edit(Path(src_dir) / "HalStorage.cpp", "ORBIFY_SIM_SDFAT_MKDIR", transform,
          changed, "SdFat mkdir semantics")
    # The device's ensureDirectoryExists is idempotent even though mkdir is
    # not. Preserve that distinct contract when the strict model is enabled.
    ensure_anchor = 'bool HalStorage::ensureDirectoryExists(const char *path) { return mkdir(path); }'
    _edit(Path(src_dir) / "HalStorage.cpp", "return exists(path) || mkdir(path);",
          lambda text: text.replace(ensure_anchor,
                                    ensure_anchor.replace('return mkdir(path);', 'return exists(path) || mkdir(path);'), 1),
          changed, "idempotent ensureDirectoryExists")
    write_anchor = '  file = open(path, O_RDWR | O_CREAT | O_TRUNC);'
    def fail_marker(text):
        return text.replace(write_anchor,
                            '  if (std::getenv("ORBIFY_SIM_MARKER_IO_ERROR") &&\n'
                            '      std::string(path).find(".inflight.tmp") != std::string::npos) return false;\n'
                            + write_anchor, 1)
    _edit(Path(src_dir) / "HalStorage.cpp", "ORBIFY_SIM_MARKER_IO_ERROR", fail_marker,
          changed, "in-flight marker I/O failure")
    return changed



def patch_reader_storage(src_dir):
    """Model a slow durability boundary without delaying reads or page drawing."""
    changed = []
    anchor = "  return fsync(impl->fd) == 0;"
    def transform(text):
        if text.count(anchor) != 1:
            return text
        text = text.replace('#include "HalStorage.h"\n',
                            '#include "HalStorage.h"\n#include <chrono>\n#include <thread>\n', 1)
        fault = '''  // BookSync: deterministic coverage for reader-path durability stalls.
  const char* slow = std::getenv("ORBIFY_SIM_READER_SYNC_DELAY_MS");
  if (slow && (impl->path.find("/.crosspoint/state.json.tmp") != std::string::npos ||
               impl->path.find("/.crosspoint/sync_ids.bin.tmp") != std::string::npos)) {
    const auto ms = std::strtoul(slow, nullptr, 10);
    if (ms && ms <= 1000) std::this_thread::sleep_for(std::chrono::milliseconds(ms));
  }
'''
        return text.replace(anchor, fault + anchor, 1)
    _edit(Path(src_dir) / "HalStorage.cpp", "ORBIFY_SIM_READER_SYNC_DELAY_MS", transform,
          changed, "reader durability latency fixture")
    return changed


def patch_loading_capture(src_dir):
    """Capture the real Loading frame on SDL's main thread before blocking HTTP."""
    changed = []
    hook = r'''
// BookSync: deterministic Loading-frame capture, main thread only.
extern "C" void orbify_sim_capture_loading() {
  if (const char* path = std::getenv("ORBIFY_SIM_LOADING_SHOT")) {
    display.presentIfNeeded();
    saveRendererBmp(path);
  }
}
'''
    _edit(Path(src_dir) / "HalDisplay.cpp", "orbify_sim_capture_loading",
          lambda text: text + hook if "void HalDisplay::presentIfNeeded()" in text and
                                     "bool saveRendererBmp(" in text else text,
          changed, "Loading-frame capture")
    return changed


def patch_sleep_capture(src_dir):
    """Snapshot submitted panel pixels, not unflushed drawing memory, at power boundaries."""
    changed = []
    hook = r'''
// BookSync sleep panel capture: never submits an unflushed framebuffer.
extern "C" void orbify_sim_capture_panel(const char* key) {
  if (const char* path = std::getenv(key)) {
    if (FILE* file = std::fopen(path, "wb")) {
      std::fwrite(pixelBuf, 1, sizeof(pixelBuf), file);
      std::fclose(file);
    }
  }
}
'''
    _edit(Path(src_dir) / "HalDisplay.cpp", "orbify_sim_capture_panel",
          lambda t: t + hook if "void HalDisplay::presentIfNeeded()" in t else t,
          changed, "sleep panel capture")
    _edit(Path(src_dir) / "HalGPIO.cpp", "ORBIFY_SIM_SLEEP_PANEL",
          lambda t: t.replace('void HalGPIO::startDeepSleep() {',
              'extern "C" void orbify_sim_capture_panel(const char*);\n'
              'void HalGPIO::startDeepSleep() {\n'
              '  orbify_sim_capture_panel("ORBIFY_SIM_SLEEP_PANEL");\n'
              '  if (std::getenv("ORBIFY_SIM_EXIT_ON_SLEEP")) { std::fflush(nullptr); std::_Exit(0); }'),
          changed, "final panel before deep sleep")
    _edit(Path(src_dir) / "SimulatorLifecycle.cpp", "ORBIFY_SIM_RESTART_PANEL",
          lambda t: ('extern "C" void orbify_sim_capture_panel(const char*);\n' + t).replace(
              '[[noreturn]] void reboot() {',
              '[[noreturn]] void reboot() {\n'
              '  orbify_sim_capture_panel("ORBIFY_SIM_RESTART_PANEL");'),
          changed, "panel before sleep-sync restart")
    # Capture before the scripted Power press, after the Home paint settles.
    _edit(Path(src_dir) / "HalGPIO.cpp", "ORBIFY_SIM_BEFORE_SLEEP_PANEL",
          lambda t: t.replace('  const unsigned long now = orbify_sim_input::now(millis());',
              '  const unsigned long now = orbify_sim_input::now(millis());\n'
              '  static bool captured = false;\n'
              '  if (!captured && now >= 2000) {\n'
              '    captured = true;\n'
              '    orbify_sim_capture_panel("ORBIFY_SIM_BEFORE_SLEEP_PANEL");\n'
              '    unsetenv("ORBIFY_SIM_BEFORE_SLEEP_PANEL");\n'
              '  }'), changed, "pre-sleep panel")
    # The capture declaration must precede synthetic event processing too.
    p = Path(src_dir) / "HalGPIO.cpp"
    t = p.read_text()
    declaration = 'extern "C" void orbify_sim_capture_panel(const char*);\n'
    if not t.startswith(declaration): p.write_text(declaration + t)
    return changed


def patch_lifecycle(src_dir):
    """Drive consecutive real firmware restarts without replaying an old script."""
    changed=[]
    anchor="  promoteAfterWakeValue(kInputScriptEnv, kInputScriptAfterRebootEnv);"
    queued=r'''  // BookSync staged reboots: one input schedule per real firmware restart.
  if(const char* scripts=std::getenv("ORBIFY_SIM_REBOOT_SCRIPTS")) {
    const std::string queue(scripts);
    const auto split=queue.find('|');
    const auto current=queue.substr(0,split);
    setenv(kInputScriptAfterRebootEnv,current.c_str(),1);
    if(split==std::string::npos)unsetenv("ORBIFY_SIM_REBOOT_SCRIPTS");
    else setenv("ORBIFY_SIM_REBOOT_SCRIPTS",queue.substr(split+1).c_str(),1);
  }
'''
    _edit(Path(src_dir)/"SimulatorLifecycle.cpp","BookSync staged reboots",
          lambda text:("#include <string>\n"+text).replace(anchor,queued+anchor) if anchor in text else text,changed,"staged reboot scripts")
    path=Path(src_dir)/"SimulatorLifecycle.cpp"
    text=path.read_text()
    if "#include <string>" not in text:path.write_text("#include <string>\n"+text)
    return changed


def patch_flash(src_dir):
    src = Path(src_dir)
    (src / "orbify_sim_flash.h").write_text(FLASH_MODEL)
    (src / "freertos/idf_additions.h").write_text(CAPS_TASK)
    changed = []
    return changed


MIN_FREE = """\
inline size_t heap_caps_get_minimum_free_size(const uint32_t caps) {
  simulator_heap::initialize();
  std::lock_guard<std::mutex> lock(simulator_heap::mutex);
  return simulator_heap::capabilityPoolFor(caps).minimumFree;
}
"""

REALLOC = """\
inline void *heap_caps_realloc(void *pointer, const size_t bytes, const uint32_t caps) {
  if (!pointer)
    return simulator_heap::allocate(bytes, caps);
  if (bytes == 0) {
    simulator_heap::release(pointer);
    return nullptr;
  }
  size_t old = 0;
  {
    std::lock_guard<std::mutex> lock(simulator_heap::mutex);
    const auto found = simulator_heap::live.find(pointer);
    if (found == simulator_heap::live.end())
      return std::realloc(pointer, bytes);
    old = found->second.size;
  }
  void *moved = simulator_heap::allocate(bytes, caps);
  if (!moved)
    return nullptr;
  std::memcpy(moved, pointer, std::min(old, bytes));
  simulator_heap::release(pointer);
  return moved;
}
"""

SCRIPTED_HEAP = """\
// BookSync: the scripted heap (xteink/tailnet/sim/sim_package.py).
namespace orbify_sim_heap {
// HTTP fixture phase: same fragmentation cap applies before/after the repair.
inline std::atomic<size_t> networkBlock{0}, networkMinimum{SIZE_MAX}, catalogStackCredit{0}, phaseFree{0}, phaseUsed{0};
struct Step {
  unsigned long atMs;
  size_t free;
  size_t largest;
  bool afterWifi;
};
inline const std::chrono::steady_clock::time_point started = std::chrono::steady_clock::now();
inline std::vector<Step> parse() {
  std::vector<Step> steps;
  const char *spec = std::getenv("ORBIFY_SIM_HEAP");
  if(!spec) {
    const char* profile=std::getenv("ORBIFY_SIM_PROFILE_BUDGET");
    if(profile) {
      // Build 967 measured a running tailnet beside a catalog worker, not an
      // ordinary Wi-Fi-only Home/sleep sync. Keep that stricter context explicit.
      spec=std::strcmp(profile,"x3")==0?"w0:53248/48128":
          (std::getenv("ORBIFY_SIM_CONNECTED_LOAD") || std::getenv("ORBIFY_SIM_TAILSCALE"))?
          "w0:16936/7156":"w0:21504/10240";
    }
  }
  while (spec && *spec) {
    char *end = nullptr;
    const bool afterWifi = *spec == 'w';
    Step step{std::strtoul(spec + (afterWifi ? 1 : 0), &end, 10), 0, 0, afterWifi};
    if (!end || *end != ':')
      break;
    step.free = std::strtoull(end + 1, &end, 10);
    step.largest = step.free;
    if (end && *end == '/')
      step.largest = std::strtoull(end + 1, &end, 10);
    steps.push_back(step);
    spec = end && *end == ';' ? end + 1 : nullptr;
  }
  return steps;
}
inline size_t cap(const simulator_heap::Pool &pool, const bool largest, const size_t modeled) {
  orbify_sim_alloc::Scope guard;
  static const std::vector<Step> steps = parse();
  if(!std::getenv("ORBIFY_SIM_HEAP") && !orbify_sim_wifi::enabled.load()) return modeled;
  if (steps.empty() || &pool != &simulator_heap::internal)
    return modeled;
  const auto now = static_cast<unsigned long>(std::chrono::duration_cast<std::chrono::milliseconds>(
                                                  std::chrono::steady_clock::now() - started)
                                                  .count());
  const long long wifiAt = orbify_sim_wifi::startedMs.load();
  const Step *current = nullptr;
  for (const auto &step : steps)
    if (step.afterWifi ? (wifiAt >= 0 && wifiAt + static_cast<long long>(step.atMs) <= static_cast<long long>(now))
                       : step.atMs <= now)
      current = &step;
  if (!current)
    return modeled;
  static const Step *announced = nullptr;
  static size_t usedAtStep=0;
  static std::mutex stepMutex;
  std::lock_guard<std::mutex> stepGuard(stepMutex);
  if (announced != current) {
    announced = current;
    usedAtStep=pool.total-pool.free;
    std::fprintf(stderr, "ORBIFY_SIM_HEAP t=%s%lu free=%zu largest=%zu\\n", current->afterWifi ? "w" : "",
                 current->atMs, current->free, current->largest);
    std::fflush(stderr);
  }
  const size_t used=pool.total-pool.free;
  const size_t extra=used>usedAtStep?used-usedAtStep:0;
  // Separate the measured input from savings in the real firmware stack size.
  // Explicit fault schedules already specify the exact available heap.
  const size_t capacity=current->free+(std::getenv("ORBIFY_SIM_HEAP")?0:catalogStackCredit.load());
  const size_t phase=phaseFree.load(),phaseExtra=used>phaseUsed.load()?used-phaseUsed.load():0;
  const size_t available=phase?(phase>phaseExtra?phase-phaseExtra:0):(capacity>extra?capacity-extra:0);
  const size_t fragmented = networkBlock.load();
  if(fragmented && !largest) {
    size_t lowest=networkMinimum.load();
    while(available<lowest && !networkMinimum.compare_exchange_weak(lowest,available)){}
  }
  const size_t block = fragmented ? std::min(current->largest,fragmented) : current->largest;
  return std::min(modeled,largest?std::min(block,available):available);
}
}  // namespace orbify_sim_heap

"""

# Shared by the scripted heap and the package's WiFi: when this process first started Wi-Fi.
WIFI_CLOCK_HEADER = "orbify_sim_wifi.h"
WIFI_CLOCK = """\
// BookSync (xteink/tailnet/sim/sim_package.py): when this process first called WiFi.begin().
#pragma once
#include <atomic>
#include <chrono>
namespace orbify_sim_wifi {
inline const std::chrono::steady_clock::time_point processStart = std::chrono::steady_clock::now();
inline std::atomic<long long> startedMs{-1};
inline std::atomic<bool> enabled{false};
inline void began() {
  enabled.store(true);
  long long none = -1;
  startedMs.compare_exchange_strong(
      none, std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - processStart)
                .count());
}
}  // namespace orbify_sim_wifi
"""
WIFI_BEGIN_OLD = """    (void)pass;
    currentMode = WIFI_STA;
"""
WIFI_BEGIN_NEW = """    (void)pass;
    orbify_sim_wifi::began();
    currentMode = WIFI_STA;
"""

FREE_OLD = "  return simulator_heap::capabilityPoolFor(caps).free;\n}"
FREE_NEW = ("  const auto &pool = simulator_heap::capabilityPoolFor(caps);\n"
            "  return orbify_sim_heap::cap(pool, false, pool.free);\n}")
LARGEST_OLD = "  return simulator_heap::capabilityPoolFor(caps).largest;\n}"
LARGEST_NEW = ("  const auto &pool = simulator_heap::capabilityPoolFor(caps);\n"
               "  return orbify_sim_heap::cap(pool, true, pool.largest);\n}")


def _edit(path, marker, transform, changed, what):
    text = path.read_text()
    if marker in text:
        return
    updated = transform(text)
    if updated == text:
        raise RuntimeError(f"{path}: anchor for '{what}' not found; the simulator package changed, "
                           "update xteink/tailnet/sim/sim_package.py")
    path.write_text(updated)
    changed.append(what)


ALLOCATOR_GUARD = r'''// SPDX-License-Identifier: MIT
#pragma once
#include <atomic>
#include <cstdlib>
namespace orbify_sim_alloc {
inline thread_local bool inside=false;
inline std::atomic<bool> active{false};
struct Scope { bool old=inside; Scope(){inside=true;} ~Scope(){inside=old;} };
inline void start(){
  if(std::getenv("ORBIFY_SIM_PROFILE_BUDGET") && !active.exchange(true))
    std::atexit([]{active.store(false);});
}
}
'''
def patch_budget(src_dir):
    root=Path(src_dir);changed=[]
    guard=root/"orbify_sim_alloc.h"
    if not guard.exists() or guard.read_text()!=ALLOCATOR_GUARD:guard.write_text(ALLOCATOR_GUARD)
    wifi=root/"WiFi.h"
    _edit(wifi,"orbify_sim_alloc::start",lambda t:t.replace('#include "orbify_sim_wifi.h"', '#include "orbify_sim_wifi.h"\n#include "orbify_sim_alloc.h"').replace('    orbify_sim_wifi::began();','    orbify_sim_wifi::began();\n    orbify_sim_alloc::start();').replace('    currentStatus = WL_DISCONNECTED;\n    return true;','    if(wifioff) orbify_sim_wifi::enabled.store(false);\n    currentStatus = WL_DISCONNECTED;\n    return true;',1).replace('    currentMode = mode;','    currentMode = mode;\n    if(mode==WIFI_OFF)orbify_sim_wifi::enabled.store(false);'),changed,"profile radio lifetime")
    display=root/"HalDisplay.cpp"
    _edit(display,"BookSync host capture bookkeeping",lambda t:t.replace('#include "HalDisplay.h"','#include "HalDisplay.h"\n#include "orbify_sim_alloc.h"').replace('bool saveRendererBmp(const std::string &path) {','bool saveRendererBmp(const std::string &path) {\n  orbify_sim_alloc::Scope captureScope; // BookSync host capture bookkeeping'),changed,"host-only SDL capture storage")
    heap=root/"esp_heap_caps.h"
    def admission(t):
        t=t.replace('#include <algorithm>','#include <algorithm>\n#include "orbify_sim_alloc.h"')
        anchor='inline void *allocateFromPool(Pool &pool, const bool poolIsPsram,\n                              const size_t bytes, const size_t alignment) {'
        forward='namespace orbify_sim_heap { size_t cap(const simulator_heap::Pool&,bool,size_t); }\n'
        # The profile helper needs Pool declared but sits outside simulator_heap.
        t=t.replace('inline void *allocateFromPool(', '} // namespace simulator_heap\n'+forward+'namespace simulator_heap {\ninline void *allocateFromPool(',1)
        t=t.replace(anchor,anchor+'\n  if(!poolIsPsram && (bytes>orbify_sim_heap::cap(pool,false,pool.free) || bytes>orbify_sim_heap::cap(pool,true,pool.largest))) return nullptr; // BookSync enforced allocation budget')
        for anchor in ['inline void *heap_caps_malloc(const size_t bytes, const uint32_t caps) {','inline void heap_caps_free(void *pointer) {','inline void *heap_caps_realloc(void *pointer, const size_t bytes, const uint32_t caps) {']:
            if anchor not in t: raise RuntimeError('heap allocator anchor changed: '+anchor)
            t=t.replace(anchor,anchor+'\n  orbify_sim_alloc::Scope allocatorScope;')
        for marker in ["inline void initialize() {", "inline void *allocate(const size_t bytes", "inline void *allocateDefaultMalloc(", "inline void release(void *pointer)"]:
            at=t.index(marker);brace=t.index("{",at)+1
            t=t[:brace]+"\n  orbify_sim_alloc::Scope modelScope;"+t[brace:]
        return t
    _edit(heap,"BookSync enforced allocation budget",admission,changed,"enforced profile allocations")
    text=heap.read_text()
    if "BookSync network phase minimum" not in text:
        anchor="    pool.minimumFree = std::min(pool.minimumFree, pool.free);"
        if text.count(anchor)!=1:raise RuntimeError("simulator allocation minimum anchor changed")
        text=text.replace(anchor,anchor+"\n    if(!poolIsPsram)orbify_sim_heap::cap(pool,false,pool.free); // BookSync network phase minimum")
    for marker in ["inline void initialize() {", "inline void *allocate(const size_t bytes", "inline void *allocateDefaultMalloc(", "inline void release(void *pointer)"]:
        at=text.index(marker);brace=text.index("{",at)+1
        if "orbify_sim_alloc::Scope modelScope;" not in text[brace:brace+90]:
            text=text[:brace]+"\n  orbify_sim_alloc::Scope modelScope;"+text[brace:]
    if heap.read_text()!=text:heap.write_text(text)
    return changed

def refresh_scripted_heap(heap):
    """Replace our complete block once; unchanged package headers keep their mtime."""
    text=heap.read_text()
    marker="namespace orbify_sim_heap {\n"
    start=text.index(marker)
    prefix="// BookSync: the scripted heap (xteink/tailnet/sim/sim_package.py).\n"
    # Older local caches duplicated this prefix on every build.
    while text[:start].endswith(prefix):start-=len(prefix)
    end=text.index("}  // namespace orbify_sim_heap",start)+len("}  // namespace orbify_sim_heap")
    updated=text[:start]+SCRIPTED_HEAP.rstrip()+text[end:]
    if updated==text:return False
    heap.write_text(updated)
    return True


def patch(src_dir):
    """Patch the package sources in src_dir (.pio/libdeps/<env>/simulator/src). Returns what changed."""
    heap = Path(src_dir) / "esp_heap_caps.h"
    changed = patch_input(src_dir) + patch_flash(src_dir) + patch_storage(src_dir) + patch_reader_storage(src_dir) + patch_loading_capture(src_dir) + patch_lifecycle(src_dir) + patch_sleep_capture(src_dir)
    clock = Path(src_dir) / WIFI_CLOCK_HEADER
    if not clock.exists() or clock.read_text() != WIFI_CLOCK:
        clock.write_text(WIFI_CLOCK)
        changed.append(WIFI_CLOCK_HEADER)
    wifi = Path(src_dir) / "WiFi.h"
    _edit(wifi, "orbify_sim_wifi::began", lambda t: t.replace(WIFI_BEGIN_OLD, WIFI_BEGIN_NEW, 1).replace(
        '#include "NetworkClient.h"\n', '#include "NetworkClient.h"\n#include "orbify_sim_wifi.h"\n', 1)
        if WIFI_BEGIN_OLD in t else t, changed, "Wi-Fi start time for the scripted heap")
    _edit(heap, "heap_caps_get_minimum_free_size", lambda t: t.replace(
        "inline void *heap_caps_malloc(", MIN_FREE + "inline void *heap_caps_malloc(", 1),
        changed, "heap_caps_get_minimum_free_size")

    _edit(heap, "heap_caps_realloc", lambda t: t.replace(
        "inline void heap_caps_free(", REALLOC + "inline void heap_caps_free(", 1), changed, "heap_caps_realloc")

    def scripted(t):
        anchors = ("#include <algorithm>\n", "inline size_t heap_caps_get_total_size(", FREE_OLD, LARGEST_OLD)
        if not all(a in t for a in anchors):
            return t
        t = t.replace(anchors[0], anchors[0] + "#include <chrono>\n#include \"orbify_sim_wifi.h\"\n", 1)
        t = t.replace(anchors[1], SCRIPTED_HEAP + anchors[1], 1)
        return t.replace(FREE_OLD, FREE_NEW, 1).replace(LARGEST_OLD, LARGEST_NEW, 1)

    # This is our owned block; update old local package caches as well as cold builds.
    text=heap.read_text()
    marker="namespace orbify_sim_heap {\n"
    if marker in text:
        if refresh_scripted_heap(heap):changed.append("scripted heap model update")
    else:
        _edit(heap, "orbify_sim_heap", scripted, changed, "scripted heap (ORBIFY_SIM_HEAP)")
    secure=Path(src_dir)/"SecureClient.cpp"
    if secure.exists():
        text=secure.read_text()
        if "BookSync post-TLS heap fixture" not in text:
            anchor="      _connected = true;"
            if text.count(anchor)!=1:raise RuntimeError("simulator TLS completion anchor changed")
            text='// BookSync post-TLS heap fixture: host TLS does not allocate device buffers.\nextern "C" void orbify_sim_post_tls_heap();\n'+text
            text=text.replace(anchor,anchor+'\n      orbify_sim_post_tls_heap();')
            secure.write_text(text);changed.append("post-TLS heap fixture")
    changed += patch_budget(src_dir)
    return changed
