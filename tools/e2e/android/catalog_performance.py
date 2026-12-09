#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Release acceptance on the real stage-0 API and a QEMU-verified Android reader."""
import json
import re
import time

SCENARIOS = {'catalog-full-performance': {'release'}, 'catalog-unchanged-performance': {'release'}}
# Full's stricter regression budget leaves headroom below the three-minute goal;
# preview 83 takes ~177 seconds on the controlled 10k ARM64 fixture.
# The unchanged refresh fingerprints every page of the last Full run (~2,200
# requests). The 30-second goal is measured on an ARM64 AVD (10-13 s). The
# shared x86_64 CI runner serves the same requests server-bound in ~31 s, so the
# gate allows 60 s: still far below preview 83's ~200 s full rebuild.
BUDGETS = {'catalog-full-performance': 120, 'catalog-unchanged-performance': 60}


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
    offset = len(run.proxy.state.entries)
    budget = BUDGETS[name]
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
        assert elapsed < budget, f'{name}: {elapsed:.3f}s exceeds {budget}s'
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
                         'seconds': round(elapsed, 3), 'budget_seconds': budget,
                         'requests': len(requests), 'bytes': sum(row['bytes'] for row in requests)})
    except Exception as error:
        run.rows.append({'scenario': name, 'tags': ['release'], 'verdict': 'FAIL',
                         'seconds': round(time.monotonic()-started, 3), 'budget_seconds': budget, 'error': str(error)})
        raise
    finally:
        (run.out/'results.json').write_text(json.dumps(run.rows, indent=2)+'\n')
        run.device.adb('pull', '/sdcard/koreader/release-events.jsonl', run.out/'native-events.jsonl')
