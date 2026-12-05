#!/usr/bin/env python3
"""Check actual linked firmware, usable as a CI release gate; no device IO."""
import argparse
from pathlib import Path
p = argparse.ArgumentParser(__doc__)
p.add_argument('image', type=Path)
p.add_argument('--test-build', action='store_true')
a = p.parse_args()
image = a.image.read_bytes()
markers = (b'[TEST] READY', b'[TEST] RESULT scenario=', b'test full-refresh', b'device_test')
found = [marker in image for marker in markers]
assert all(found) if a.test_build else not any(found), 'device test protocol isolation failed'
print('PASS compiled image test protocol '+('present' if a.test_build else 'absent'))
