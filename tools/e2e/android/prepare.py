#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Prepare stage 0 with the deterministic 10,020-book responsiveness fixture."""
import argparse
import json
import os
from pathlib import Path
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kit

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--performance",action="store_true",help="10,020 books, 1,600 authors, 900 series and collections")
    args=p.parse_args()
    spec=kit.performance_spec() if args.performance else json.loads(kit.SPEC.read_text())
    if not args.performance: spec["standalones"]=420
    target=kit.STATE/'android-library.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(spec))
    kit.SPEC=target
    kit.compose('up', '-d', '--wait')
    manifest=kit.seed()
    assert len(manifest['books']) >= (10020 if args.performance else 400)
    print(f"Android release library: {len(manifest['books'])} synthetic books")
