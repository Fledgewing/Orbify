#!/usr/bin/env python3
"""Execute the actual WG startup body with a stale cached peer and a fresh map."""
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
root = Path(__file__).resolve().parents[2]
source = root / "xteink/third_party/microlink/components/microlink/src/ml_wg_mgr.c"
with tempfile.TemporaryDirectory() as directory:
    tmp = Path(directory)
    original = source.read_text()
    generated = runpy.run_path(str(root / "xteink/tailnet/packet_sources.py"))["prepare"](source, tmp / source.name).read_text()
    def body(text):
        return text.split("static void wg_mgr_begin(microlink_t *ml) {", 1)[1].split("\n}\n", 1)[0]
    fixture = r"""
#include <assert.h>
#include <string.h>
#define ML_MAX_PEERS 2
#define ESP_LOGI(...) ((void)0)
typedef struct {int key, address, node_id, active;} peer;
typedef struct {peer peers[2]; int peer_count, cached_start_peer; struct {int priority_peer_ip;} config;} microlink_t;
static int pending_probes[2], s_disco_round, disco_probe_start_idx;
static int ml_peer_nvs_load_all(peer *p, int count, int first) {
 (void)count; (void)first; p[0]=(peer){1,7,0,1}; return 1;
}
static void begin(microlink_t *ml) {BODY}
int main(void) {
 microlink_t ml={0}; begin(&ml);
 /* Full-map peer has the same address and a rotated key/node identity.
    Cached records omit node_id; the actual add path cannot match rotation. */
 ml.peers[ml.peer_count++]=(peer){2,7,9,1};
 int matches=0, selected=0;
 for(int i=0;i<ml.peer_count;i++) if(ml.peers[i].active && ml.peers[i].address==7) {
  if(!matches) selected=ml.peers[i].key; matches++;
 }
 assert(matches==1 && selected==2);
 return 0;
}
"""
    for label, text in [("old", original), ("new", generated)]:
        code = tmp / (label+".c"); code.write_text(fixture.replace("BODY", body(text)))
        binary = tmp / label
        subprocess.run(["cc", "-std=c11", str(code), "-o", str(binary)], check=True)
        result = subprocess.run([str(binary)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        assert (result.returncode == 0) == (label == "new"), label
    # C3 uses the original source; S3 alone uses generated packet sources.
    build = (root/"xteink/tailnet/tailnet_build.py").read_text()
    assert 'if has_psram and name in packet_api["SOURCES"]:' in build
print("peer-preload: old duplicate-key startup FAIL; fresh-map startup PASS; C3 source preserved")
