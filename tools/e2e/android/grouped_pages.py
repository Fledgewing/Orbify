#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Five-row grouped Library proof with both author and series pagination.

After ordinary setup/home.seed, assign the 48 synthetic standalone titles to
8 more synthetic series. No production adapter or query replacement is used.
"""
import argparse
import json
from pathlib import Path
import re
import tempfile
from run import Emulator
from author_covers import review


def seed_series(d):
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        d.adb("pull","/sdcard/Books",root)
        for file in (root/"Books").glob("*.sdr/metadata.epub.lua"):
            number=int(file.parent.name.split(" ",1)[0])-12
            if number<0:
                continue
            text=file.read_text()
            text=re.sub(r'\["series(?:_index)?"\]=[^,}]+,?',"",text)
            fields=f'["series"]="Shelf {chr(65+number//6)}",["series_index"]={number%6+1},'
            text=text.replace('["doc_props"]={','["doc_props"]={'+fields)
            file.write_text(text)
        d.push(root/"Books","/sdcard/")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--serial",required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--seed",action="store_true")
    a=p.parse_args()
    d=Emulator(a.serial)
    if a.seed:
        d.shell("am","force-stop","org.koreader.launcher")
        d.shell("am","force-stop","net.fledgewing.orbitcompanion")
        seed_series(d)
        d.shell("am","start","-n","net.fledgewing.orbitcompanion/.LauncherActivity")
        d.shell("am","start","-n","org.koreader.launcher/.MainActivity")
        d.wait_driver()
    review(d,a.out)
    checks=json.loads((a.out/"checks.json").read_text())
    assert all(c.get("groups_per_page")==5 and c.get("cached_next_first_paint") and c.get("cached_back_first_paint") for c in checks)
    assert {c["group"]:c["pages"] for c in checks}=={"author":2,"series":3}
