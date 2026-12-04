// The Tailnet shim's API (Tailnet.h, TailnetNetPhase.h) for upstream's SDL simulator.
//
// Built only by tailnet_build.py's simulator mode (xteink/test/e2e/), never into a reader's
// firmware. Tailscale does not run on a host: the simulator reaches the test server directly, so
// defaults to "Tailscale off" and nothing parks. Opt-in admission scenarios model startup
// allocations and connection state, without running MicroLink or contacting a real tailnet.
#include <atomic>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <Arduino.h>
#include <esp_heap_caps.h>
#include "../../orbify/RefreshRunner.h"
#include "../../orbify/RefreshAdmission.h"

#include "Tailnet.h"
#include "TailnetNetPhase.h"

namespace {
// ORBIFY_SIM_TAILSCALE=joined: the Tailscale settings screen of a reader that is on and logged in,
// for the layout scenario (xteink/test/e2e/run.py tailscale_layout). Nothing connects either way.
bool simAdmission() {
  const char* mode = std::getenv("ORBIFY_SIM_TAILSCALE");
  return mode && (!std::strcmp(mode, "handoff") || !std::strcmp(mode, "required") || !std::strcmp(mode, "failure"));
}
std::atomic<tailnet_status_t> simStatus{TAILNET_OFF};
unsigned long startAt = 0;
std::atomic<bool> catalogTransportHeld{false};
void* loginMemory[3]{};
void admissionTick() {
  if (!simAdmission() || millis() < 5000 || simStatus == TAILNET_CONNECTED || simStatus == TAILNET_FAILED) return;
  if (!startAt) {
    // Drive user intent from a reached precondition, not host HTTP speed.
    const char* mode=std::getenv("ORBIFY_SIM_TAILSCALE");
    if (OrbifyRefreshAdmission::ready()) {
      // Prepaid refresh waits for this initial start without draining its TLS
      // reserve or restarting the tunnel.
    } else if (!std::strcmp(mode,"handoff")) {
      if(!catalogTransportHeld.load()) return;
    } else {
      const auto state=OrbifyMirror::snapshot();
      if(state.result.find("Paused:")!=0) return;
    }
    // Scripted user sign-in drives the same nonblocking admission contract as startMl.
    if (!OrbifyMirror::prepareTailnetStart()) return;
    for (auto& block : loginMemory) block = heap_caps_malloc(4096, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (!loginMemory[0] || !loginMemory[1] || !loginMemory[2]) {
      simStatus = TAILNET_FAILED;
      std::fprintf(stderr, "SIMRESOURCE tailnet start failed\n");
      return;
    }
    startAt = millis();
    simStatus = TAILNET_NEEDS_LOGIN;
    std::fprintf(stderr, "SIMRESOURCE tailnet sign-in started within profile budget\n");
  } else if (millis() - startAt >= 1000) {
    // The existing profile budget already includes the steady-state joined tailnet.
    for (auto& block : loginMemory) { heap_caps_free(block); block = nullptr; }
    simStatus = TAILNET_CONNECTED;
    OrbifyMirror::releaseTailnetStart();
    std::fprintf(stderr, "SIMRESOURCE tailnet connected\n");
  }
}
bool simJoined() {
  static const bool joined = [] {
    const char* v = std::getenv("ORBIFY_SIM_TAILSCALE");
    return v && std::strcmp(v, "joined") == 0;
  }();
  return joined;
}
}  // namespace

extern "C" {

void orbify_sim_catalog_transport_held(void) { catalogTransportHeld.store(true); }

tailnet_status_t tailnet_status(void) { return std::getenv("ORBIFY_SIM_CONNECTED_LOAD") ? TAILNET_CONNECTED : simAdmission() ? simStatus.load() : TAILNET_OFF; }
bool tailnet_login_url(char* buf, size_t len) {
  if (buf && len) buf[0] = '\0';
  return false;
}
uint32_t tailnet_ip(void) { return 0; }
uint32_t tailnet_generation(void) { return 0; }
bool tailnet_enabled(void) { return std::getenv("ORBIFY_SIM_CONNECTED_LOAD") || simAdmission() || simJoined(); }
void tailnet_set_enabled(bool) {}
bool tailnet_joined(void) { return std::getenv("ORBIFY_SIM_CONNECTED_LOAD") || simStatus == TAILNET_CONNECTED || simJoined(); }
void tailnet_logout(void) {}
bool tailnet_wait_connected(uint32_t) { return false; }
bool tailnet_wait_connected_for(const char*, uint32_t) { return false; }
bool tailnet_ensure_peer(uint32_t, uint32_t) { return false; }
bool tailnet_peer_ready(uint32_t, uint32_t) { return false; }
void tailnet_get_diag(tailnet_diag_t* out) {
  if (out) memset(out, 0, sizeof(*out));
}
tailnet_relay_mode_t tailnet_relay_mode(void) { return TAILNET_RELAY_AUTO; }
uint16_t tailnet_relay_fixed_region(void) { return 0; }
void tailnet_set_relay(tailnet_relay_mode_t, uint16_t) {}
int tailnet_relay_regions(uint16_t*, char (*)[8], int) { return 0; }
void tailnet_relay_code(uint16_t, char* out, size_t len) {
  if (out && len) out[0] = '\0';
}
bool tailnet_lite(void) { return false; }
void tailnet_permit_start(bool) {}
void tailnet_permit_on_demand(void) {}
bool tailnet_start_on_demand(const char*) { return false; }
tailnet_status_t tailnet_login_session(uint32_t) { return TAILNET_OFF; }
bool tailnet_saved_login_url(char* buf, size_t len) { return tailnet_login_url(buf, len); }
bool tailnet_wait_ready(uint32_t) { return false; }
void tailnet_wait_idle(uint32_t) {}
void tailnet_stop_before_wifi_off(uint32_t) {}
void tailnet_probe_permit_unparked(void) {}
void tailnet_probe_heap(const char*) {}
void tailnet_probe_window_begin(const char*) {}
void tailnet_probe_window_mark(const char*, const char*) {}
void tailnet_probe_window_end(const char*, const char*) {}
uint32_t tailnet_connect_count(void) { return 0; }
void tailnet_log_path(const char*) {}
bool tailnet_log_line(int, char* buf, size_t len) {
  if (buf && len) buf[0] = '\0';
  return false;
}
uint32_t tailnet_log_seq(void) { return 0; }
void tailnet_log_emit(const char* format, ...) {
  va_list ap;
  va_start(ap, format);
  std::vfprintf(stderr, format, ap);
  va_end(ap);
  std::fputc('\n', stderr);
}
void tailnet_log_install(void) {}
uint32_t tailnet_resolve(const char*) { return 0; }

// TailnetNetPhase.h: nothing parks, no boot runs Tailscale, the display is always ready. The
// login and BookOrbit authentication boots are the UI activities' own (tailnet/ui).
bool tailnet_koreader_upload_redirect(void) { return false; }
void tailnet_wifi_joined(void) {}
bool tailnet_boot_parks(void) { return false; }
bool tailnet_end_parked_network(void) { return false; }
void tailnet_network_phase_begin(uint32_t) {}
uint32_t tailnet_network_boot_target(void) { return 0; }
bool tailnet_wifi_parked_boot(uint32_t) { return false; }
bool tailnet_boot_runs_tailscale(void) { return false; }
bool tailnet_prompt_dropped_network(void) { return false; }
bool tailnet_download_progress_unpark(void) { return false; }
bool tailnet_display_render_gate(void) { return true; }
#if CROSSINK_TAILNET_ORBIFY_MIRROR
void orbify_sim_c3_park_tick(void);
#endif
void tailnet_display_tick(void) {
  admissionTick();
#if CROSSINK_TAILNET_ORBIFY_MIRROR
  if(std::getenv("ORBIFY_SIM_C3_PARKED"))orbify_sim_c3_park_tick();
#endif
}

bool tailnet_display_ready(uint32_t) { return true; }
void tailnet_catalog_connect(bool) {}
int tailnet_catalog_result(void) { return TAILNET_CATALOG_REFUSED; }

}  // extern "C"

extern "C" bool tailnet_refresh_display_park(){return true;}

extern "C" void tailnet_display_unpark(){}
