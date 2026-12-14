#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Tripwire between current Android wire operations, Kindle policy and inventory."""
from pathlib import Path
import re
import subprocess

root = Path(__file__).resolve().parents[2]
contract = (root / 'docs/kindle/library-ops.md').read_text().split('## Exact')[0]
rows, layer = [], ''
for line in contract.splitlines():
    if line.startswith('### '): layer = line[4:]
    m = re.match(r'\| `([^`]+)` \| (BASIC|LATER|N/A-on-Kindle) \|', line)
    if m:
        assert len(line.split('|')) >= 8, 'missing implementation/deferral reason: ' + m[1]
        rows.append((layer, *m.groups()))
known = {op for _, op, _ in rows}
assert len(rows) == 178
commands = (root / 'android/companion/app/src/main/java/net/fledgewing/orbitcompanion/ServerCommands.kt').read_text()
registered = re.search(r'require\(op in setOf\((.*?)\)\)', commands).group(1)
assert set(re.findall(r'"([^"]+)"', registered)) <= known, 'unclassified companion command'
# Only transport/interface reads; generic settings/file read() is not a wire op.
for p in (root / 'android/koreader/orbit.koplugin/ko').glob('library*.lua'):
    literal = set(re.findall(r'(?:self|paint):read\("([^"]+)"', p.read_text()))
    assert literal <= known, 'unclassified read: ' + str(literal - known)
checks = ["local P=dofile('android/koreader/orbit.koplugin/kindle/operations.lua')"]
for layer, op, phase in rows:
    if phase == 'N/A-on-Kindle': continue
    expected = 'true' if phase == 'BASIC' else 'false'
    if layer == 'read': expr = f"P.read('{op}')"
    elif layer == 'command': expr = f"P.command('{op}',{{kind='sync',action='{('full' if op == 'catalog.control' else 'initialize')}'}})"
    elif layer == 'catalog.action': expr = f"P.command('catalog.action',{{action='{op}'}})"
    elif layer == 'catalog.control': expr = f"P.command('catalog.control',{{action='{op}'}})"
    else: continue
    checks.append(f"assert({expr}=={expected},'{layer}:{op}')")
checks += ["assert(not P.command('login.save',{kind='opds'}))", "assert(not P.command('login.remove',{kind='opds'}))"]
subprocess.run(['luajit', '-'], input='\n'.join(checks), text=True, cwd=root, check=True)
print('178 contract rows classified; current companion commands, literal reads and Kindle policy agree')
