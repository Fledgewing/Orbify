#!/usr/bin/env python3
"""Only the packet source edits, SDK probes and actual allocation policy. No devices."""
import importlib.util
import os
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode=True
root=Path(__file__).resolve().parents[2]
checkout=Path(sys.argv[1]).resolve()
def module(name):
    spec=importlib.util.spec_from_file_location(name,root/"xteink/tailnet"/(name+".py"))
    result=importlib.util.module_from_spec(spec);spec.loader.exec_module(result);return result
with tempfile.TemporaryDirectory(prefix="booksync-packet-test-") as directory:
    tmp=Path(directory)
    edits=module("packet_sources")
    for name in edits.SOURCES:
        source=root/"xteink/third_party/microlink/components/microlink/src"/name
        generated=edits.prepare(source,tmp/name)
        assert "tailnet_packet_malloc(" in generated.read_text()
        before=generated.stat().st_mtime_ns
        edits.prepare(source,generated)
        assert before==generated.stat().st_mtime_ns
        changed=tmp/"bad"/name;changed.parent.mkdir(exist_ok=True);changed.write_text("// upstream drift")
        try:edits.prepare(changed,tmp/"bad-output"/name)
        except RuntimeError:pass
        else:raise AssertionError("source drift must fail closed")
    # Test the pinned allocation anchor without relying on a globally patched SDK.
    sample=tmp/"NetworkClient.cpp"
    sample.write_text('#include "NetworkClient.h"\n      _buffer = (uint8_t *)malloc(_size);\n')
    generated=edits.prepare_network(sample,tmp/"network-copy.cpp")
    assert "tailnet_packet_malloc(_size) : malloc(_size)" in generated.read_text()
    before=generated.stat().st_mtime_ns;edits.prepare_network(sample,generated)
    assert generated.stat().st_mtime_ns==before
    sample.write_text("// drift")
    try:edits.prepare_network(sample,generated)
    except RuntimeError:pass
    else:raise AssertionError("NetworkClient drift must fail closed")
    sdk=module("sdk_package")
    for relative in ("include/SecureHttpClient.h","src/SecureClient.cpp"):
        content=subprocess.check_output(["git","show","HEAD:libs/network/SecureNet/"+relative],cwd=checkout/"freeink-sdk",text=True)
        p=tmp/"freeink-sdk/libs/network/SecureNet"/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content)
    link=tmp/".pio/libdeps/test/SecureNet.pio-link"
    link.parent.mkdir(parents=True)
    link.write_text(json.dumps({"cwd":str(tmp/"old-checkout"),"spec":{"uri":"symlink://freeink-sdk/libs/network/SecureNet"}}))
    sdk.patch(tmp)
    assert json.loads(link.read_text())["cwd"]==str(tmp.resolve())
    link_time=link.stat().st_mtime_ns
    sdk.patch(tmp);assert link.stat().st_mtime_ns==link_time
    header=tmp/"freeink-sdk/libs/network/SecureNet/include/SecureHttpClient.h"
    client=tmp/"freeink-sdk/libs/network/SecureNet/src/SecureClient.cpp"
    before=(header.read_text(),client.read_text());sdk.patch(tmp)
    assert before==(header.read_text(),client.read_text())
    assert "#if CROSSINK_TAILNET_TLS_PSRAM" not in header.read_text(), "SDK consumers require a uniform class definition"
    assert client.read_text().count('tailnet_packet_probe("')==3
    pristine=subprocess.check_output(["git","show","HEAD:libs/network/SecureNet/src/SecureClient.cpp"],cwd=checkout/"freeink-sdk",text=True)
    # No sign-in, hostname lookup or transport connection expression changes.
    for line in pristine.splitlines():
        if "hostResolves(" in line or "hostByName(" in line or "_transport.connect(" in line:
            assert line in client.read_text()
    client.write_text("// upstream drift")
    try:sdk.patch(tmp)
    except RuntimeError:pass
    else:raise AssertionError("SDK drift must fail closed")
    source=header.read_text()
    at=source.index("// BookSync external HTTP header tables")
    end=source.index("class SecureHttpClient {",at)
    (tmp/"SdkPacketAllocator.h").write_text("#include <string>\n#include <cstdlib>\n#include <cstdint>\n"+source[at:end]+"\n} // namespace freeink\n")
    headers=next(p.parent for p in sorted((checkout/".pio/libdeps").glob("*/simulator/src/orbify_sim_alloc.h")) if "catalogStackCredit" in (p.parent/"esp_heap_caps.h").read_text())
    sim_spec=importlib.util.spec_from_file_location("sim_package",root/"xteink/tailnet/sim/sim_package.py")
    sim_module=importlib.util.module_from_spec(sim_spec);sim_spec.loader.exec_module(sim_module)
    heap=tmp/"esp_heap_caps.h"
    model=sim_module.SCRIPTED_HEAP
    prefix=model[:model.index("namespace orbify_sim_heap {\n")]
    heap.write_text(prefix+prefix+model+"\n// next header declaration\n")
    assert sim_module.refresh_scripted_heap(heap)
    assert heap.read_text().count(prefix)==1
    before=heap.stat().st_mtime_ns
    assert not sim_module.refresh_scripted_heap(heap)
    assert heap.stat().st_mtime_ns==before
    budget=tmp/"budget-package";budget.mkdir()
    for name in ("esp_heap_caps.h","WiFi.h","HalDisplay.cpp"):
        (budget/name).write_text((headers/name).read_text())
    sim_module.patch_budget(budget)
    mtimes={p.name:p.stat().st_mtime_ns for p in budget.iterdir()}
    sim_module.patch_budget(budget)
    assert mtimes=={p.name:p.stat().st_mtime_ns for p in budget.iterdir()}
    program=tmp/"packet-test"
    subprocess.run([os.environ.get("CXX","c++"),"-std=c++17","-pthread","-DSIMULATOR","-DBOARD_HAS_PSRAM",
        "-I"+str(headers),"-I"+str(tmp),str(root/"xteink/test/packet_memory_test.cpp"),"-x","c++",
        str(root/"xteink/tailnet/shim/TailnetPacketMemory.c"),"-o",str(program)],check=True)
    env=dict(os.environ,ORBIFY_SIM_PROFILE_BUDGET="x4-pro",ORBIFY_SIM_CONNECTED_LOAD="1",
        CROSSINK_SIMULATOR_PSRAM_TOTAL="8388608",CROSSINK_SIMULATOR_PSRAM_FREE="7663980",
        CROSSINK_SIMULATOR_PSRAM_LARGEST="7602164")
    subprocess.run([str(program)],env=env,check=True)
    env["CROSSINK_SIMULATOR_PSRAM_TOTAL"]="0"
    subprocess.run([str(program)],env=env,check=True)
print("packet memory: source drift, idempotence, zeroing, overflow, no internal fallback and modeled margins pass")
