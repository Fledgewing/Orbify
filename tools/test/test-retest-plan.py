#!/usr/bin/env python3
"""Real temporary Git repositories exercise manual evidence reuse, never a device."""
import copy
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
loader = importlib.machinery.SourceFileLoader('retest_plan', str(ROOT / 'tools/retest-plan'))
spec = importlib.util.spec_from_loader(loader.name, loader)
P = importlib.util.module_from_spec(spec)
loader.exec_module(P)


class CarryForward(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 'BookSync tests')
        self.git('config', 'user.email', 'test@users.noreply.github.com')
        self.git('config', 'commit.gpgsign', 'false')
        self.write('android/cache.kt', 'cache v1')
        self.write('android/open.lua', 'open v1')
        self.write('xteink/cache.cpp', 'cache v1')
        self.save('initial')
        self.git('tag', 'v1')
        self.config = dict(schema=1, platforms=['Android', 'X4'], areas=[
            dict(id='refresh', test='Refresh completes.', platforms=['Android', 'X4'],
                 paths={'Android': ['android/**/cache.*'], 'X4': ['xteink/**']}),
            dict(id='open', test='Book opens.', platforms=['Android'], paths={'Android': ['android/open.lua']})])
        self.rows = [self.row('refresh'), self.row('open')]

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], stderr=subprocess.PIPE).decode().strip()

    def write(self, path, content):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)

    def save(self, message):
        self.git('add', '--all')
        self.git('commit', '-qm', message)

    def row(self, area, result='pass', version='v1', platform='Android', device='M8C'):
        return dict(date='2026-11-28', version=version, platform=platform, device=device,
                    area=area, result=result, notes='approved caveat', issue='https://github.com/Fledgewing/BookSync/pull/134')

    def results(self, **kwargs):
        return {(r['platform'], r['area']): r for r in P.plan(self.repo, 'HEAD', self.config, self.rows, **kwargs)}

    def test_identical_and_unrelated_changes_carry(self):
        self.write('docs/guide.md', 'new documentation')
        self.save('docs only')
        results = self.results()
        self.assertFalse(results['Android', 'refresh']['retest'])
        self.assertIn('carried from v1', results['Android', 'open']['detail'])
        self.assertTrue(results['X4', 'refresh']['retest'])

    def test_changed_paths_are_specific_to_area_and_platform(self):
        self.rows.append(self.row('refresh', platform='X4', device='X4'))
        self.write('android/cache.kt', 'changed')
        self.save('cache change')
        results = self.results()
        self.assertIn('retest: changed android/cache.kt', results['Android', 'refresh']['detail'])
        self.assertFalse(results['Android', 'open']['retest'])
        self.assertFalse(results['X4', 'refresh']['retest'])

    def test_deletions_additions_and_renames_invalidate_both_paths(self):
        self.git('mv', 'android/cache.kt', 'android/renamed.kt')
        self.save('rename')
        self.assertTrue(self.results()['Android', 'refresh']['retest'])
        self.git('tag', 'v2')
        self.rows = [self.row('refresh', version='v2')]
        self.write('android/deep/cache.kt', 'new nested cache')
        self.save('addition')
        self.assertIn('android/deep/cache.kt', self.results()['Android', 'refresh']['detail'])

    def test_later_failure_blocks_old_pass_until_same_device_passes(self):
        self.rows += [self.row('refresh', 'fail'), self.row('refresh', device='Boox')]
        self.assertIn('last result failed', self.results()['Android', 'refresh']['detail'])
        self.rows.append(self.row('refresh', 'pass with notes'))
        detail = self.results()['Android', 'refresh']['detail']
        self.assertIn('carried from v1 (M8C; notes: approved caveat)', detail)
        self.assertIn('Boox', detail)
        self.assertNotIn('retest:', detail)

    def test_last_pass_is_used_even_when_older_would_be_unchanged(self):
        self.write('android/cache.kt', 'new')
        self.save('new')
        self.git('tag', 'v2')
        self.write('android/cache.kt', 'cache v1')
        self.save('revert')
        self.rows.append(self.row('refresh', version='v2'))
        self.assertTrue(self.results()['Android', 'refresh']['retest'])
        self.rows.pop()
        self.assertFalse(self.results()['Android', 'refresh']['retest'])

    def test_flag_forces_retest_and_unknown_flag_is_error(self):
        self.assertIn('explicitly flagged', self.results(flags=['open'])['Android', 'open']['detail'])
        with self.assertRaises(ValueError):
            self.results(flags=['typo'])

    def test_missing_ref_requires_retest_but_branch_divergence_uses_endpoint_diff(self):
        self.rows = [self.row('refresh', version='missing')]
        self.assertIn('ref unavailable', self.results()['Android', 'refresh']['detail'])
        self.git('checkout', '-qb', 'side')
        self.write('docs/side.md', 'side branch')
        self.save('side')
        self.git('tag', 'side-pass')
        self.git('checkout', '--detach', 'v1')
        self.rows = [self.row('refresh', version='side-pass')]
        self.assertFalse(self.results()['Android', 'refresh']['retest'])
        self.assertIn('carried from side-pass', self.results()['Android', 'refresh']['detail'])

    def test_x4_normal_refresh_pass_does_not_clear_full_refresh_or_offline_failures(self):
        version = 'xteink-v2.0.0.801+bookorbit.1'
        self.git('tag', version)
        config = P.load_areas(ROOT / 'docs/testing/areas.json')
        rows = P.load_log(ROOT / 'docs/testing/device-test-log.md', config)[:17]
        results = {(r['platform'], r['area']): r
                   for r in P.plan(self.repo, 'HEAD', config, rows)}
        self.assertNotIn(('X4 Pro', 'refresh'), results)
        self.assertNotIn(('X4 Pro', 'update-channel'), results)
        for area in ('x4-full-refresh', 'x4-lists-offline'):
            self.assertIn('last result failed', results['X4 Pro', area]['detail'])
            self.assertIn('/pull/294', results['X4 Pro', area]['detail'])
        for area in ('x4-normal-refresh', 'sleep-wake', 'x4-position-sync',
                     'reading-status-bar', 'x4-update-channel'):
            self.assertFalse(results['X4 Pro', area]['retest'], area)
            self.assertIn('carried from ' + version, results['X4 Pro', area]['detail'])
            if area in ('x4-normal-refresh', 'x4-position-sync', 'x4-update-channel'):
                self.assertTrue(results['X4', area]['retest'], area)

    def test_invalid_target_errors(self):
        with self.assertRaises(ValueError):
            P.plan(self.repo, '--help', self.config, self.rows)

    def test_cli_custom_log_and_only_retest(self):
        areas, log = self.repo / 'areas.json', self.repo / 'log.md'
        areas.write_text(json.dumps(self.config))
        log.write_text('| ' + ' | '.join(P.COLUMNS) + ' |\n|---|---|---|---|---|---|---|---|\n'
                       '| 2026-11-28 | v1 | Android | M8C | open | pass with notes | caveat | — |\n')
        output = subprocess.check_output([sys.executable, str(ROOT / 'tools/retest-plan'), 'HEAD',
                                          '--repo', str(self.repo), '--areas', str(areas), '--log', str(log),
                                          '--only-retest']).decode()
        self.assertIn('refresh: retest: no recorded pass', output)
        self.assertNotIn('open:', output)
        self.assertIn('X4:', output)
        self.assertIn('Test: Refresh completes.', output)


class Catalog(unittest.TestCase):
    def test_globs(self):
        for path in ['android/cache.kt', 'android/a/cache.kt', 'android/a/b/cache.kt']:
            self.assertTrue(P.matches(path, 'android/**/cache.*'))
        self.assertFalse(P.matches('android/a/cache.kt', 'android/*.kt'))
        self.assertTrue(P.matches('xteink/patches/0059-refresh.patch', '**/*refresh*'))
        self.assertTrue(P.matches('a/X4.cpp', 'a/X[34].?pp'))
        self.assertFalse(P.matches('Android/cache.kt', 'android/**'))

    def test_real_catalog_and_seed_log(self):
        config = P.load_areas(ROOT / 'docs/testing/areas.json')
        self.assertEqual(config['platforms'], ['Android', 'X4 Pro', 'X4', 'X3'])
        rows = P.load_log(ROOT / 'docs/testing/device-test-log.md', config)
        self.assertGreaterEqual(len(rows), 17)
        self.assertEqual([r['area'] for r in rows[:10] if r['result'] == 'fail'], ['refresh'])
        self.assertEqual(sum(r['result'] == 'pass with notes' for r in rows[:10]), 2)

    def test_catalog_includes_logic_and_shared_credit_dependencies(self):
        config = P.load_areas(ROOT / 'docs/testing/areas.json')
        areas = {a['id']: a for a in config['areas']}
        for area, path in [
            ('reading-status-bar', 'android/koreader/orbit.koplugin/logic/status_layout.lua'),
            ('about-credit', 'shared/about/credits.json'),
            ('update-channel', 'android/koreader/orbit.koplugin/logic/update.lua'),
            ('storage-limits', 'android/companion/app/src/main/java/net/fledgewing/orbitcompanion/StorageLogic.kt'),
        ]:
            self.assertTrue(any(P.matches(path, glob) for glob in areas[area]['paths']['Android']), path)
        self.assertFalse(any(P.matches('shared/version.json', glob)
                             for glob in areas['open-book']['paths']['Android']))

    def test_invalid_evidence_is_rejected(self):
        config = P.load_areas(ROOT / 'docs/testing/areas.json')
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'log.md'
            prefix = '| ' + ' | '.join(P.COLUMNS) + ' |\n'
            for row in [
                '2026-11-28 | v1 | Android | M8C | refresh | fail | broken | —',
                '2026-11-28 | v1 | Android | M8C | unknown | pass | ok | —',
                '2026-11-28 | v1 | Android | M8C | refresh | PASS | ok | —',
                '2026-99-28 | v1 | Android | M8C | refresh | pass | ok | —',
                '2026-11-28 | v1 | X3 | X3 | x4-full-refresh | pass | ok | —',
            ]:
                log.write_text(prefix + '| ' + row + ' |\n')
                with self.assertRaises(ValueError):
                    P.load_log(log, config)

    def test_missing_platform_paths_are_rejected(self):
        config = P.load_areas(ROOT / 'docs/testing/areas.json')
        invalid = copy.deepcopy(config)
        del invalid['areas'][0]['paths']['X3']
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'areas.json'
            file.write_text(json.dumps(invalid))
            with self.assertRaises(ValueError):
                P.load_areas(file)


if __name__ == '__main__':
    unittest.main()
