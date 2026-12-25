#!/usr/bin/env python3
"""Report-only runner regression; reads a supplied runner, never edits it."""
import ast
import json
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

source = Path(sys.argv[1]).read_text()
node = next(n for n in ast.parse(source).body
            if isinstance(n, ast.FunctionDef) and n.name == 'auth_exit_intents')
namespace = {'Path': Path, 'json': json, 're': re}
exec(compile(ast.Module(body=[node], type_ignores=[]), '<runner-function>', 'exec'), namespace)
with tempfile.TemporaryDirectory() as directory:
    out = Path(directory)
    session = SimpleNamespace(out=out)

    def count(names, touch='touch:33,57'):
        rows = []
        for name in names:
            rows.extend(({'step': 'mark', 'name': name, 'ok': True},
                         {'step': 'touch', 'text': touch, 'ok': True}))
        (out / 'run.jsonl').write_text('\n'.join(json.dumps(r) for r in rows))
        return namespace['auth_exit_intents'](session)

    actual = count(['bookorbit-auth-exit'] + [f'bookorbit-auth-exit-{i}' for i in range(2, 6)])
    assert actual == 5, f'only {actual} of five authorized repeated Auth exits recognized'
    assert count(['bookorbit-auth-exit-6']) == 0
    assert count(['bookorbit-auth-exit-unrelated']) == 0
    assert count(['bookorbit-auth-exit'], 'touch:0,0') == 0
print('PASS runner repeat recognition: five explicit exits, unrelated marks/actions rejected')
