#!/usr/bin/env python3
"""Calibrated X4 Pro internal heap regression gate, deliberately red on 1025.
No device access. Constants are compiled from the same headers as firmware.
Opaque driver/allocator/crypto cost is a measured residual, not a guessed size.
See docs/design/device-loop.md for calibration and limits.
"""
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]

def budget():
    header = ROOT/'xteink/third_party/microlink/components/microlink/include/microlink_internal.h'
    source = header.read_text()
    names = ('ML_TASK_NET_IO_STACK', 'ML_TASK_DERP_TX_STACK', 'ML_TASK_COORD_STACK', 'ML_TASK_WG_MGR_STACK')
    # S3 ML_LITE_TASKS=0. Take the non-lite net_io definition; compile the
    # arithmetic expressions instead of duplicating their numeric values.
    macros = []
    for name in names:
        values = re.findall(r'^#define\s+'+name+r'\s+(\([^\n]+\))', source, re.M)
        assert values, 'missing pinned MicroLink stack constant'
        macros.append('#define '+name+' '+values[-1])
    build = (ROOT/'xteink/tailnet/tailnet_build.py').read_text()
    for name in ('ML_LITE_TASKS', 'ML_LITE_NO_DIRECT'):
        assert re.search(r'"'+name+r'":\s*\(\d+,\s*0,\s*0\)', build), 'update S3 model for task topology'
    worker = int(re.search(r'"TAILNET_WORKER_STACK":\s*\(\d+,\s*(\d+)', build)[1])
    admission = (ROOT/'xteink/orbify/RefreshAdmission.cpp').read_text()
    assert 'CROSSINK_TAILNET_TLS_PSRAM ? 65536 : 32768, memory' in admission
    assert 'heap_caps_malloc(2048, memory)' in admission
    assert 'if (!CROSSINK_TAILNET_TLS_PSRAM)' in admission
    # TLS arena (65536), catalog HTTP body/storage transfer (2048), session
    # object and JSON pages are PSRAM on S3. Their internal charge is zero;
    # fallback nodes, SDK TLS/DMA transients and object overhead are residual.
    with tempfile.TemporaryDirectory() as d:
        cpp = Path(d)/'budget.cpp'
        cpp.write_text('#include <cstdio>\n#include "xteink/orbify/core/HeapBudget.h"\n'+'\n'.join(macros)+
                       '\nint main(){printf("%u %u",unsigned('+ '+'.join(names)+'),unsigned(orbify::heap::bulkStackBytes(true)));}\n')
        subprocess.run(['c++', '-std=c++17', '-I', str(ROOT), str(cpp), '-o', str(Path(d)/'budget')], check=True)
        micro, catalog = map(int, subprocess.check_output([str(Path(d)/'budget')]).split())
    consumers = {'MicroLink task stacks': micro, 'Tailnet worker stack': worker,
                 'catalog stack': catalog, 'TLS arena (PSRAM)': 0,
                 'catalog session/body/storage (PSRAM)': 0,
                 'Wi-Fi init (measured driver delta)': 26336,
                 'other live/transient allocations (calibrated residual)': 61972}
    available = 155876  # original log line 47, before refresh reservation AND Wi-Fi
    reserve = 32768
    return consumers, available, reserve

if __name__ == '__main__':
    consumers, available, reserve = budget()
    for name, size in consumers.items():
        print(f'{name}: {size} B')
    remaining = available - sum(consumers.values())
    print(f'{"PASS" if remaining >= reserve else "FAIL"} internal budget: remaining={remaining} B required={reserve} B')
    raise SystemExit(0 if remaining >= reserve else 1)
