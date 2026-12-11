#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Release-tagged responsiveness budgets; elapsed time is measured inside KOReader.

ADB transport and its 200 ms driver interval are outside the measured window. The
10 ms observation timer only inspects the visible model; it never re-reads Library.
"""
import json
from pathlib import Path
import statistics
import time

SCENARIOS = {'ui-'+name: {'release'} for name in
             ('home', 'all', 'authors', 'series', 'collections', 'search', 'details', 'idle')}
# Shared CI emulators cannot resolve a 25% change, so these limits catch the 2x
# slowdowns users hit on device. Each open is the median of OPEN_SAMPLES cold
# samples. The worst good median seen was 263.6 ms (ui-authors, release-tests
# run 48766335939); 500 ms is about 1.9x that, so a 2x slower base fails.
OPEN_MS = 500
OPEN_SAMPLES = 3
STALL_MS = 100
# Full refresh runs on the KOReader main loop beside the companion. The worst
# good refresh stall seen was 111.5 ms (release-tests run 48766340076); base is
# about 73 ms, so a 2x slower run (146 ms) fails.
REFRESH_STALL_MS = 140


def assert_budget(row):
    assert not row.get('error'), row.get('error')
    stall=REFRESH_STALL_MS if row['operation']=='refresh' else STALL_MS
    assert row['max_stall_ms'] <= stall, f"main-loop stall {row['max_stall_ms']:.1f} ms > {stall} ms"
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


def combine(rows):
    """One verdict row from every cold sample of an open: the median open time,
    the worst stall, and every sample's counters."""
    ordered=sorted(rows, key=lambda r: r.get('elapsed_ms', 0))
    row=dict(ordered[len(ordered)//2])
    for r in rows:
        if r.get('error'): row['error']=r['error']
    row['elapsed_ms']=round(statistics.median(r.get('elapsed_ms', 0) for r in rows), 1)
    row['max_stall_ms']=max(r['max_stall_ms'] for r in rows)
    for key in ('reads','sqlite_reads','store_reads','store_file_reads','lookups','probes','patches'):
        row[key]=max(r.get(key, 0) for r in rows)
    row['samples_ms']=[round(r.get('elapsed_ms', 0), 1) for r in rows]
    return row


def prepare(run, operation):
    run.call('ReaderPanel.close();if StorageUI.active then StorageUI.active:onClose() end;HomeHost.show();return true')
    wait_prepared(run)
    # Details and idle start from a fully materialized search result. Waiting here
    # is setup, not an opening measurement, and does not make measured calls warm.
    if operation in ('details','idle'):
        run.call('HomeHost.active:showList("Search","search",{q="Synthetic",sort="match"});return true')
        run.device.wait_projection()


def run_scenario(run, name):
    """Called after release setup/full refresh, with the 10k performance corpus."""
    operation=name.removeprefix('ui-')
    if operation=='idle':
        prepare(run, operation)
        row=measure(run, operation)
    else:
        rows=[]
        for _ in range(OPEN_SAMPLES):
            # Cold before setup: Home re-fetches its own windows and is ready
            # again, while the measured window is not in memory, as on a first visit.
            run.call('ResponsivenessE2e.cold();return true')
            prepare(run, operation)
            rows.append(measure(run, operation))
        row=combine(rows)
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
