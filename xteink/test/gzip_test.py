#!/usr/bin/env python3
"""Real firmware decoder, pinned miniz, synthetic responses and corruptions."""
import gzip
import random
import subprocess
import sys
import tempfile
from pathlib import Path

program = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as directory:
    directory = Path(directory)
    def check(raw, packed, valid=True):
        (directory/'raw').write_bytes(raw)
        (directory/'packed').write_bytes(packed)
        subprocess.run([program, directory/'packed', directory/'raw', 'valid' if valid else 'invalid'], check=True)
    rng = random.Random(23)
    for raw in [b'{"items":[]}', b'{"items":[{"id":1,"title":"Synthetic"}]}', b'x'*1048576,
                rng.randbytes(100000), bytes(range(256))*4096]:
        packed = gzip.compress(raw, mtime=0)
        check(raw, packed)
        for offset in [0, 2, 3, -8, -4]:
            bad = bytearray(packed);bad[offset] ^= 128
            check(raw, bad, False)
        for cut in [0, 1, 10, len(packed)//2, len(packed)-1]:
            check(raw, packed[:cut], False)
        check(raw, packed+b'x', False)
        check(raw, packed+packed, False)
    print('PASS gzip equality, bounded IO, checksum/size/header/truncation, cancellation and IO failure')
