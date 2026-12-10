#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Release acceptance on the real stage-0 API and a QEMU-verified Android reader."""
import json
import re
import statistics
import time

SCENARIOS = {'catalog-full-performance': {'release'}, 'catalog-unchanged-performance': {'release'}}
# Both refreshes are bound by the test server's CPU (sorted pages cost hundreds
# of milliseconds each under the refresh's load), and GitHub runners differ in
# speed, so an absolute deadline measured the runner. Each gate is instead a
# ratio: refresh milliseconds over the median calibration request (below),
# measured on the same server in the same run.
#
# BUDGETS are today's thresholds in seconds on a normal-speed runner; the gate
# ratio is that budget over NORMAL_CALIBRATION_MS. Dispatches of d9a455f9 and
# 134cdcf7 measured the unchanged refresh at 1276-1325 calibration requests
# (calibration 44-47 ms, raw 58.5-59.8 s), so a normal runner's 46-50 s
# corresponds to a ~37.5 ms calibration (one run measured 36.1 ms). Full
# measured 1689-1812, so its 120 s budget leaves ~1.8x headroom: Full keeps its
# old regression budget below the three-minute goal (preview 83 took ~177 s).
# The unchanged refresh fingerprints every page of the last Full (~2,200
# requests; 10-13 s on an ARM64 AVD), still far below preview 83's ~200 s
# rebuild; its gate leaves ~1.2x headroom, so a 1.5x slowdown fails.
BUDGETS = {'catalog-full-performance': 120, 'catalog-unchanged-performance': 60}
NORMAL_CALIBRATION_MS = 37.5
GATE_RATIOS = {name: seconds*1000/NORMAL_CALIBRATION_MS for name, seconds in BUDGETS.items()}
# The calibration fetches the same sorted pages the unchanged audit verifies,
# straight from the host to the test server (no proxy, no companion), one at a
# time, after one untimed request per order. Its median is the server's speed.
CALIBRATION_ORDERS = (('author', 'asc'), ('author', 'desc'), ('title', 'asc'), ('title', 'desc'),
                      ('published', 'asc'), ('published', 'desc'), ('series', 'asc'), ('series', 'desc'),
                      ('recently_read', 'asc'), ('recently_read', 'desc'), ('recently_added', 'desc'))
CALIBRATION_PAGES = (1, 50, 100)


def calibration_paths():
    return [f'/plugin/catalog/books?page={page}&size=100&sort={sort}&order={order}'
            for sort, order in CALIBRATION_ORDERS for page in CALIBRATION_PAGES]


def calibrate(fetch, clock=time.monotonic):
    """Time the fixed server workload; fetch(path) performs one request."""
    for sort, order in CALIBRATION_ORDERS:
        fetch(f'/plugin/catalog/books?page=1&size=100&sort={sort}&order={order}')
    samples = []
    for path in calibration_paths():
        started = clock()
        fetch(path)
        samples.append((clock()-started)*1000)
    return {'median_ms': round(statistics.median(samples), 1), 'requests': len(samples),
            'min_ms': round(min(samples), 1), 'max_ms': round(max(samples), 1)}


def gate(name, seconds, calibration_ms):
    """The machine-relative verdict: elapsed time over the calibration median."""
    ratio = seconds*1000/calibration_ms
    return {'raw_seconds': round(seconds, 3), 'calibration_ms': calibration_ms,
            'ratio': round(ratio, 2), 'gate_ratio': round(GATE_RATIOS[name], 2),
            'budget_seconds': round(GATE_RATIOS[name]*calibration_ms/1000, 3),
            'pass': ratio < GATE_RATIOS[name]}


def server_calibration(run):
    if getattr(run, 'calibration', None) is None:
        import kit
        device = kit.Device()
        def fetch(path):
            # A calibration over empty pages would measure nothing.
            assert len(device.call('GET', path).get('items') or ()) == 100, 'calibration page was not a full sorted page'
        run.calibration = calibrate(fetch)
        (run.out/'catalog-calibration.json').write_text(json.dumps(run.calibration, indent=2)+'\n')
    return run.calibration['median_ms']


def run_scenario(run, name):
    run.name = name
    run.proxy.state.set_rules([])
    if name == 'catalog-unchanged-performance' and not getattr(run, 'performance_full', False):
        # An individually selected normal-refresh scenario still needs a complete
        # large cache. This warmup is reported separately and is never retried.
        run.before_finishes = run.status()['finishes']
        run.start(); run.done(timeout=2400)
    before = run.status()
    run.before_finishes = before['finishes']
    try:
        calibration_ms = server_calibration(run)
    except Exception as error:
        run.rows.append({'scenario': name, 'tags': ['release'], 'verdict': 'FAIL', 'error': 'calibration: '+str(error)})
        (run.out/'results.json').write_text(json.dumps(run.rows, indent=2)+'\n')
        raise
    offset = len(run.proxy.state.entries)
    budget = GATE_RATIOS[name]*calibration_ms/1000
    started = time.monotonic()
    try:
        if name == 'catalog-full-performance':
            run.start()
            run.done(timeout=max(.1, budget - (time.monotonic() - started)))
            run.performance_full = True
        else:
            run.call('assert(Library.refreshCatalog("refresh",true));return true')
            run.wait(lambda state: state.get('run') != before.get('run') and state.get('running'), budget)
            run.done(timeout=max(.1, budget - (time.monotonic() - started)), announce=False)
        elapsed = time.monotonic() - started
        verdict = gate(name, elapsed, calibration_ms)
        assert verdict.pop('pass'), (f"{name}: ratio {verdict['ratio']} ({elapsed:.3f}s over a {calibration_ms} ms "
                                     f"calibration) exceeds {verdict['gate_ratio']}")
        assert run.status().get('catalog_duplicates') == 0, 'duplicate catalog publication invalidation'
        logs = run.logs()
        current = logs.rsplit('bulk: start op=', 1)[-1]
        from release import assert_clean, assert_no_pauses
        assert_clean(logs, run.app_pids); assert_no_pauses(current)
        requests = [row for row in run.proxy.state.entries[offset:] if '/plugin/catalog/' in row['path']]
        assert requests and all(row['status'] == 200 for row in requests), 'catalog request failed'
        assert not any('/books/' in row['path'] and not row['path'].endswith('/thumbnail') for row in requests), 'eager book detail'
        phases = re.findall(r'bulk: ([^\n]*requests=\d+ bytes=\d+ failures=\d+ elapsedMs=\d+[^\n]*)', current)
        (run.out/(name+'-phases.json')).write_text(json.dumps(phases, indent=2)+'\n')
        if name == 'catalog-unchanged-performance':
            assert 'retaining published catalog after' in current, 'unchanged refresh did not verify response fingerprints'
        run.rows.append({'scenario': name, 'tags': ['release'], 'verdict': 'PASS',
                         'seconds': round(elapsed, 3), **verdict,
                         'requests': len(requests), 'bytes': sum(row['bytes'] for row in requests)})
    except Exception as error:
        elapsed = time.monotonic()-started
        verdict = gate(name, elapsed, calibration_ms); verdict.pop('pass')
        run.rows.append({'scenario': name, 'tags': ['release'], 'verdict': 'FAIL',
                         'seconds': round(elapsed, 3), **verdict, 'error': str(error)})
        raise
    finally:
        (run.out/'results.json').write_text(json.dumps(run.rows, indent=2)+'\n')
        run.device.adb('pull', '/sdcard/koreader/release-events.jsonl', run.out/'native-events.jsonl')
