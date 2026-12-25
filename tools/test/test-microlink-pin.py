#!/usr/bin/env python3
"""The check image's MicroLink pin must equal the submodule commit.

The image is built from a source archive, which has no submodule commit, so
scripts/check-microlink.rev carries it. Inside the image this comparison always holds:
the snapshot is made from that file. The Project copy workflow runs it on a checkout.
"""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]


class MicroLinkPin(unittest.TestCase):
    def test_check_image_uses_the_submodule_commit(self):
        entry = subprocess.check_output(
            ['git', 'ls-files', '--stage', '--', 'xteink/third_party/microlink'],
            cwd=ROOT, text=True).split()
        self.assertEqual(entry[:1], ['160000'], 'MicroLink is not a submodule in this index')
        pin = (ROOT / 'scripts/check-microlink.rev').read_text().strip()
        self.assertEqual(pin, entry[1],
                         'update scripts/check-microlink.rev to the MicroLink submodule commit')


if __name__ == '__main__':
    unittest.main(verbosity=2)
