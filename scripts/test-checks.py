#!/usr/bin/env python3
"""Standard-library regression tests for the offline check dispatchers."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checks = load('run_checks', 'run-checks.py')
host = checks.host_test


class LuaSelectors(unittest.TestCase):
    def test_helper_dispatch_and_deduplication(self):
        with patch.object(checks, 'run') as run:
            checks.main(['android/koreader/test/test_registry.lua',
                         'android/koreader/test/test_logic.lua'])
        run.assert_called_once_with(['luajit', 'android/koreader/test/test_logic.lua'])

    def test_new_suites_and_unmapped_helpers(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            suite = directory / 'test_new.lua'
            suite.write_text('local function test(name, fn) end\n')
            self.assertEqual(checks.lua_selectors(directory), {str(suite): [str(suite)]})
            (directory / 'test_unmapped.lua').write_text('return {}\n')
            with self.assertRaisesRegex(SystemExit, 'unmapped Lua test helper: .*test_unmapped.lua'):
                checks.lua_selectors(directory)

    def test_helper_owner_must_load_it(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            (directory / 'test_logic.lua').write_text('local function test(name, fn) end\n')
            (directory / 'test_registry.lua').write_text('return {}\n')
            with self.assertRaisesRegex(SystemExit, 'unmapped Lua test helper: .*test_registry.lua'):
                checks.lua_selectors(directory)

    def test_helper_can_have_multiple_owners(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            (directory / 'test_helper.lua').write_text('return {}\n')
            owners = [directory / 'test_first.lua', directory / 'test_second.lua']
            for owner in owners:
                owner.write_text('local function test(name, fn) end\n'
                                 'local helper = dofile(here .. "/test_helper.lua")\n')
            self.assertEqual(checks.lua_selectors(directory)[str(directory / 'test_helper.lua')],
                             [str(owner) for owner in owners])


class FlowsSelector(unittest.TestCase):
    def flows_runs(self, arguments):
        with patch.object(checks, 'run') as run, patch.object(checks, 'lint'), \
                patch.object(checks, 'package'), patch.object(checks, 'require_simulator_headers'):
            checks.main(arguments)
        return [(call.kwargs.get('env') or {}).get('ORBIT_TEST_ONLY') for call in run.call_args_list
                if call.args[0] == ['luajit', checks.FLOWS]]

    def test_targeted_flows_run_the_startup_cases_like_the_full_check(self):
        self.assertEqual(self.flows_runs([checks.FLOWS]), [None, 'startup'])
        self.assertEqual(self.flows_runs([]), [None, 'startup'])

    def test_other_suites_do_not_run_the_startup_cases(self):
        self.assertEqual(self.flows_runs(['android/koreader/test/test_logic.lua']), [])


class HostRecipes(unittest.TestCase):
    def setUp(self):
        self.source = (ROOT / 'xteink/test/run-host-tests.sh').read_text()

    def test_every_supported_test_has_recipe(self):
        self.assertEqual(set(host.supported_tests()), checks.host_files)
        for path in host.supported_tests():
            with self.subTest(test=path):
                self.assertTrue(host.recipe(Path(path).name, self.source))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            host.main(['--check-recipes'])
        self.assertEqual(len(output.getvalue().splitlines()), len(checks.host_files))

    def test_unknown_test_fails_with_name(self):
        with self.assertRaisesRegex(SystemExit, 'unsupported host test: xteink/test/unknown_test.cpp'):
            host.main(['xteink/test/unknown_test.cpp'])

    def test_removed_recipes_fail_with_name(self):
        for path in host.supported_tests():
            name = Path(path).name
            stem = name.removesuffix('_test.cpp')
            changed = self.source.replace('orbify_test ' + stem + '\n', 'removed\n')
            changed = changed.replace('orbify_test ' + stem + ' ', 'removed ')
            changed = changed.replace('"$here/' + name + '"', '"removed"')
            with self.subTest(test=name), self.assertRaisesRegex(SystemExit, name):
                host.recipe(name, changed)

    def test_changed_standalone_invocations_fail_with_name(self):
        for path in host.supported_tests():
            name = Path(path).name
            if 'orbify_test ' + name.removesuffix('_test.cpp') in self.source:
                continue
            binary = name.rsplit('.', 1)[0]
            changed = self.source.replace('"$out/' + binary + '"\n', '"$out/changed"\n')
            with self.subTest(test=name), self.assertRaisesRegex(SystemExit, name):
                host.recipe(name, changed)

    def test_changed_function_fails_with_name(self):
        for old in ('orbify_test() {', '"$here/${name}_test.cpp"',
                    '"$out/${name}_test" "$repo/shared/fixtures/bookorbit"'):
            with self.subTest(anchor=old), self.assertRaisesRegex(SystemExit, 'registry_test.cpp'):
                host.recipe('registry_test.cpp', self.source.replace(old, 'changed'))

    def test_duplicate_and_extra_invocations_fail_with_name(self):
        for changed in (self.source + '\norbify_test registry\n',
                        self.source.replace('"$out/lwip_lock_test"\n',
                                            '"$out/lwip_lock_test"\n"$out/lwip_lock_test"\n')):
            name = 'registry_test.cpp' if changed.endswith('orbify_test registry\n') else 'lwip_lock_test.c'
            with self.subTest(test=name), self.assertRaisesRegex(SystemExit, name):
                host.recipe(name, changed)

    def test_full_check_validates_and_executes_helper(self):
        with patch.object(checks, 'run') as run, patch.object(checks, 'lint'), \
                patch.object(checks, 'package'), patch.object(checks, 'require_simulator_headers'):
            checks.main([])
        self.assertEqual(run.call_args_list[0].args[0],
                         ['python3', 'scripts/host-test.py', '--check-recipes'])
        self.assertEqual(run.call_args_list[1].args[0],
                         ['python3', 'scripts/host-test.py', 'xteink/test/lwip_lock_test.c'])
        self.assertIn(['python3', '-I', 'scripts/test-checks.py'],
                      [call.args[0] for call in run.call_args_list])


class Preflight(unittest.TestCase):
    def test_missing_dependencies_fail_before_dispatch_in_order(self):
        shell = shutil.which('sh')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'scripts').mkdir()
            shutil.copyfile(ROOT / 'scripts/check.sh', root / 'scripts/check.sh')
            binaries = root / 'bin'
            binaries.mkdir()
            dirname = binaries / 'dirname'
            dirname.write_text('#!/bin/sh\nprintf "%s\\n" "${1%/*}"\n')
            dirname.chmod(0o755)
            python = binaries / 'python3'
            python.write_text('#!/bin/sh\necho DISPATCH\n')
            python.chmod(0o755)
            pieces = [(f'upstream/{name}/.git', f'upstream/{name} checkout')
                      for name in ('bookorbit', 'crossink-v2.0', 'koreader', 'koreader-base', 'ArduinoJson')]
            pieces += [('xteink/third_party/microlink/.git', 'xteink/third_party/microlink checkout'),
                       ('upstream/crossink-v2.0/freeink-sdk/.git', 'upstream/crossink-v2.0/freeink-sdk checkout'),
                       ('upstream/crossink-v2.0/.pio/libdeps/x4-pro-simulator/simulator/src/orbify_sim_alloc.h',
                        'patched simulator headers'),
                       ('tools/attest-check/node_modules', 'tools/attest-check/node_modules'),
                       ('bin/shellcheck', 'shellcheck'), ('bin/actionlint', 'actionlint')]
            for relative, missing in pieces:
                for arguments in ([], ['--lint'], ['--test', 'android/koreader/test/test_registry.lua']):
                    result = subprocess.run([shell, 'scripts/check.sh', *arguments], cwd=root,
                                            env=dict(os.environ, PATH=str(binaries)),
                                            capture_output=True, text=True)
                    with self.subTest(missing=missing, arguments=arguments):
                        self.assertEqual(result.returncode, 1)
                        self.assertEqual(result.stdout, '')
                        self.assertEqual(result.stderr, f'missing {missing}; use: docker compose -f compose.test.yml run --build --rm gate\n')
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                if relative.endswith('.h'):
                    path.touch()
                elif relative.startswith('bin/'):
                    path.write_text('#!/bin/sh\nexit 0\n')
                    path.chmod(0o755)
                else:
                    path.mkdir()
            result = subprocess.run([shell, 'scripts/check.sh', '--lint'], cwd=root,
                                    env=dict(os.environ, PATH=str(binaries)),
                                    capture_output=True, text=True)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, 'DISPATCH\n', ''))



class ProjectDeclaration(unittest.TestCase):
    def test_targeted_runs_the_script_directly(self):
        # Opilio refuses a shell as a test runner, so the script is the runner and must be executable.
        project = (ROOT / '.opilio' / 'project.yaml').read_text()
        self.assertRegex(project, r'(?m)^\s+targeted: \[scripts/check\.sh, --test, "\{tests\}"\]$')
        self.assertTrue(os.stat(ROOT / 'scripts' / 'check.sh').st_mode & 0o111)

if __name__ == '__main__':
    unittest.main(verbosity=2)
