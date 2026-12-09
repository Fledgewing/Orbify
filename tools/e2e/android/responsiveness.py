#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Release-tagged responsiveness budgets; elapsed time is measured inside KOReader.

ADB transport and its 200 ms driver interval are outside the measured window. The
10 ms observation timer only inspects the visible model; it never re-reads Library.
"""
import json
from pathlib import Path
import time

SCENARIOS = {'ui-'+name: {'release'} for name in
             ('home', 'all', 'authors', 'series', 'collections', 'search', 'details', 'idle')}
OPEN_MS = 300
STALL_MS = 100


def assert_budget(row):
    assert not row.get('error'), row.get('error')
    assert row['max_stall_ms'] <= STALL_MS, f"main-loop stall {row['max_stall_ms']:.1f} ms > {STALL_MS} ms"
    assert row['sqlite_reads'] == row['store_reads'] == row['lookups'] == row['probes'] == 0, 'synchronous store/lookup on UI thread'
    if row['operation'] == 'idle':
        assert row['reads'] == 0, f"idle screen repeated {row['reads']} library reads"
        assert row['store_file_reads'] == 0, f"idle screen read {row['store_file_reads']} store files"
        assert row['patches'] == 0, f"idle screen sent {row['patches']} companion patches"
    elif row['operation'] != 'refresh':
        assert row['elapsed_ms'] < OPEN_MS, f"open {row['elapsed_ms']:.1f} ms >= {OPEN_MS} ms"


def attach(run):
    if getattr(run, "responsiveness_attached", False): return
    run.responsiveness_attached=True
    run.device.push(Path(__file__).with_name('responsiveness_driver.lua'), '/sdcard/koreader/responsiveness-driver.lua')
    run.call("local f=assert(loadfile('/sdcard/koreader/responsiveness-driver.lua'));setfenv(f,getfenv(1));return f()")


def measure(run, operation):
    run.call('ResponsivenessE2e.begin('+json.dumps(operation)+');return true')
    deadline=time.monotonic()+35
    while True:
        row=json.loads(run.call('return ResponsivenessE2e.status()'))
        if not row.get('pending'):
            return row
        if time.monotonic()>deadline: raise TimeoutError('responsiveness observation never completed')
        time.sleep(.1)


def wait_prepared(run, timeout=30):
    # A completion toast can temporarily cover Home; generic projection helpers
    # intentionally ignore covered screens. Here setup must wait for real data.
    deadline=time.monotonic()+timeout
    while run.call('return ResponsivenessE2e.homeReady() and "ready" or "pending"') != 'ready':
        if time.monotonic()>deadline: raise TimeoutError('synthetic 10k Home setup did not become visible and ready')
        time.sleep(.1)


def run_scenario(run, name):
    """Called after release setup/full refresh, with the 10k performance corpus."""
    operation=name.removeprefix('ui-')
    run.call('ReaderPanel.close();if StorageUI.active then StorageUI.active:onClose() end;HomeHost.show();return true')
    wait_prepared(run)
    # Details and idle start from a fully materialized search result. Waiting here
    # is setup, not an opening measurement, and does not make measured calls warm.
    if operation in ('details','idle'):
        run.call('HomeHost.active:showList("Search","search",{q="Synthetic",sort="match"});return true')
        run.device.wait_projection()
    row=measure(run,operation)
    path=run.out/'responsiveness.json'
    rows=json.loads(path.read_text()) if path.exists() else []
    rows.append(row);path.write_text(json.dumps(rows,indent=2)+'\n')
    assert_budget(row)
    return row


def monitor_start(run):
    attach(run)
    run.call('ResponsivenessE2e.begin("refresh");return true')


def monitor_end(run):
    run.call('ResponsivenessE2e.monitorEnd();return true')
    deadline=time.monotonic()+5
    while True:
        row=json.loads(run.call('return ResponsivenessE2e.status()'))
        if not row.get('pending'):break
        if time.monotonic()>deadline:raise TimeoutError('refresh monitor did not finish')
        time.sleep(.1)
    path=run.out/'responsiveness.json'
    rows=json.loads(path.read_text()) if path.exists() else []
    rows.append(row);path.write_text(json.dumps(rows,indent=2)+'\n')
    assert_budget(row)
    return row
