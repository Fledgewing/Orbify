#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile the real initialization function with synthetic MicroLink/NVS."""
from pathlib import Path
import subprocess
import tempfile
root = Path(__file__).resolve().parents[2]
source = (root/'xteink/tailnet/shim/Tailnet.cpp').read_text()
start = source.index('bool initMl() {')
end = source.index('\n}\n', start)+2
function = source[start:end]
assert 'if (st == ML_STATE_CONNECTED) s_provision.connected();' in source
fixture = (root/'xteink/test/provision_test.cpp').read_text()
fixture = fixture.replace('int main() {', '''
struct microlink_t {};
struct microlink_config_t { const char* auth_key; const char* device_name; };
microlink_t handle;
microlink_t* s_ml = nullptr;
tailnet_provision::Config s_provision;
microlink_config_t captured;
microlink_t* microlink_init(microlink_config_t* cfg) { captured = *cfg; return &handle; }
void onState() {}
void microlink_set_state_callback(microlink_t*, void(*)(), void*) {}
int esp_get_free_heap_size() { return 0; }
constexpr int TAILNET_FAILED = 1;
void setStatus(int) {}
#define TLOGE(...) ((void)0)
''' + function + '''
int main() {
  assert(initMl()); assert(captured.auth_key == nullptr && captured.device_name == nullptr);
  s_ml = nullptr;
  values={{"auth_key","synthetic-secret"},{"device_name","synthetic"}};
  assert(initMl()); assert(std::strcmp(captured.auth_key,"synthetic-secret")==0);
  assert(std::strcmp(captured.device_name,"synthetic")==0);
  assert(values.count("auth_key"));
  s_provision.connected(); assert(!values.count("auth_key"));
  values.clear();
''')
fixture = fixture.replace('"../tailnet/shim/', '"'+str(root/'xteink/tailnet/shim')+'/')
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    (path/'test.cpp').write_text(fixture)
    subprocess.run(['c++','-std=c++17','-Wall','-Wextra','-I'+str(root/'xteink/test/provision_stubs'),
                    str(path/'test.cpp'),'-o',str(path/'test')], check=True)
    result = subprocess.run([str(path/'test')], capture_output=True, check=True)
    assert result.stdout == result.stderr == b'', 'provisioning emitted diagnostics'
print('PASS provisioning: real config wiring, successful erase, no diagnostic output')
