#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Release acceptance on the real stage-0 API and a QEMU-verified Android reader."""
import json
import re
import statistics
import time

SCENARIOS = {'catalog-full-performance': {'release'}, 'catalog-unchanged-performance': {'release'}}
# Both refreshes are bound partly by the test server's CPU (sorted pages cost
# hundreds of milliseconds each under the refresh's load) and partly by the
# device (indexing, fingerprinting, publication), and GitHub runners differ in
# server speed, so an absolute deadline measured the runner. A pure ratio over
# the calibration failed the other way: the device part does not shrink on a
# fast server, so a 28 ms calibration shrank the unchanged budget to 44.8 s while
# the same code needed 45.9 s (fix 7042d608).
#
# Each budget is therefore MARGIN times (DEVICE_SECONDS plus
# SERVER_SECONDS_PER_MS times the calibration median). The model is fitted to
# the core runs of the 0.12.1 line from 12-08 to 12-11 (calibrations 28-65 ms;
# e.g. base e6794c96: full 59.0 s and unchanged 43.5 s at 31.5 ms). Unchanged
# has no measurable fixed part: its ~2,200 fingerprint requests are almost all
# server time. Shared runners cannot resolve a 25% change: the model alone
# failed a good slow-runner run by 6% (full 123.7 s over 116.7 s at 54.6 ms,
# release-tests run 48757042053), so the gates catch the 2x slowdowns users
# hit on device instead. MARGIN passes every measured run with room and still
# fails a run 2x slower than base (full 117.9 s over 91.1 s, unchanged 87.1 s
# over 66.8 s).
DEVICE_SECONDS = {'catalog-full-performance': 13.0, 'catalog-unchanged-performance': 3.0}
SERVER_SECONDS_PER_MS = {'catalog-full-performance': 1.9, 'catalog-unchanged-performance': 1.6}
MARGIN = 1.25
# The calibration is taken before and again after each refresh and the gate
# uses the median of both sets pooled: one pre-run median moved with the
# runner's load (single-run min/max 16-91 ms), and the refresh runs between.
# The abort deadline is a hang guard, not the verdict: the verdict waits for
# the post-run calibration, so the deadline allows twice the pre-run budget.
DEADLINE_FACTOR = 2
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


CALIBRATION_ROUNDS = 2


def summary(samples):
    return {'median_ms': round(statistics.median(samples), 1), 'requests': len(samples),
            'min_ms': round(min(samples), 1), 'max_ms': round(max(samples), 1)}


def calibrate(fetch, clock=time.monotonic, rounds=CALIBRATION_ROUNDS):
    """Time the fixed server workload; fetch(path) performs one request."""
    for sort, order in CALIBRATION_ORDERS:
        fetch(f'/plugin/catalog/books?page=1&size=100&sort={sort}&order={order}')
    samples = []
    for _ in range(rounds):
        for path in calibration_paths():
            started = clock()
            fetch(path)
            samples.append((clock()-started)*1000)
    return {**summary(samples), 'samples': [round(x, 1) for x in samples]}


def pooled(*calibrations):
    """One median over every sample taken around a refresh."""
    return summary([x for c in calibrations if c for x in c['samples']])


def budget_seconds(name, calibration_ms):
    return MARGIN*(DEVICE_SECONDS[name] + SERVER_SECONDS_PER_MS[name]*calibration_ms)


def gate(name, seconds, calibration_ms):
    """The machine-relative verdict: a margin over a fixed device part plus a server-scaled part."""
    budget = budget_seconds(name, calibration_ms)
    return {'raw_seconds': round(seconds, 3), 'calibration_ms': calibration_ms,
            'budget_seconds': round(budget, 3), 'pass': seconds < budget}


def server_calibration(run, name, when):
    """Calibrate before or after a refresh; the latest one also serves as the next 'before'."""
    import kit
    device = kit.Device()
    def fetch(path):
        # A calibration over empty pages would measure nothing.
        assert len(device.call('GET', path).get('items') or ()) == 100, 'calibration page was not a full sorted page'
    result = calibrate(fetch)
    run.calibration = result
    log = getattr(run, 'calibrations', None)
    if log is None:
        log = run.calibrations = []
    log.append({'scenario': name, 'when': when, **{k: v for k, v in result.items() if k != 'samples'}})
    (run.out/'catalog-calibration.json').write_text(json.dumps(log, indent=2)+'\n')
    return result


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
        # The previous refresh's after-calibration is this one's before.
        before_cal = getattr(run, 'calibration', None) or server_calibration(run, name, 'before')
    except Exception as error:
        run.rows.append({'scenario': name, 'tags': ['release'], 'verdict': 'FAIL', 'error': 'calibration: '+str(error)})
        (run.out/'results.json').write_text(json.dumps(run.rows, indent=2)+'\n')
        raise
    offset = len(run.proxy.state.entries)
    budget = DEADLINE_FACTOR*budget_seconds(name, before_cal['median_ms'])
    after_cal = None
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
        after_cal = server_calibration(run, name, 'after')
        calibration_ms = pooled(before_cal, after_cal)['median_ms']
        verdict = gate(name, elapsed, calibration_ms)
        assert verdict.pop('pass'), (f"{name}: {elapsed:.3f}s exceeds the {verdict['budget_seconds']}s budget "
                                     f"(calibration {calibration_ms} ms before and after)")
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
        if after_cal is None:
            try:
                after_cal = server_calibration(run, name, 'after')
            except Exception:
                run.calibration = None
        calibration_ms = pooled(before_cal, after_cal)['median_ms']
        verdict = gate(name, elapsed, calibration_ms); verdict.pop('pass')
        run.rows.append({'scenario': name, 'tags': ['release'], 'verdict': 'FAIL',
                         'seconds': round(elapsed, 3), **verdict, 'error': str(error)})
        raise
    finally:
        (run.out/'results.json').write_text(json.dumps(run.rows, indent=2)+'\n')
        run.device.adb('pull', '/sdcard/koreader/release-events.jsonl', run.out/'native-events.jsonl')
