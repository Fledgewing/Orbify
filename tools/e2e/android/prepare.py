#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Prepare stage 0 with a larger variant of its existing synthetic fixture."""
import json
import os
from pathlib import Path
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kit

if __name__ == '__main__':
    spec=json.loads(kit.SPEC.read_text())
    spec['standalones']=420
    target=kit.STATE/'android-library.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(spec))
    kit.SPEC=target
    kit.compose('up', '-d', '--wait')
    manifest=kit.seed()
    assert len(manifest['books'])>=400
    print(f"Android release library: {len(manifest['books'])} synthetic books")
