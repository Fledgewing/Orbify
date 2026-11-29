#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fetch only immutable, reviewed Android release inputs."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import urllib.request

ROOT=Path(__file__).resolve().parents[3]
APK_SHA='3cd979cc6474308ce37c408a8753fce27898249599e6ec6875d34ecd9b3d4144'

def fetch(out):
    pins={row.split()[0]:row.split()[1:] for row in (ROOT/'tools/upstreams.lock').read_text().splitlines() if row and not row.startswith('#')}
    tag=pins['koreader'][1]
    assert tag=='v2026.07.1', 'review the x86 APK digest when repinning KOReader'
    out.mkdir(parents=True, exist_ok=True)
    apk=out/'koreader.apk'
    urllib.request.urlretrieve(f'https://github.com/koreader/koreader/releases/download/{tag}/koreader-android-x86-{tag}.apk', apk)
    assert hashlib.sha256(apk.read_bytes()).hexdigest()==APK_SHA, 'KOReader APK checksum mismatch'
    upstream=out/'bookorbit'
    subprocess.run(['git','init','-q',str(upstream)],check=True)
    repo,_,sha=pins['bookorbit']
    subprocess.run(['git','-C',str(upstream),'fetch','-q','--depth','1',f'https://github.com/{repo}',sha],check=True)
    subprocess.run(['git','-C',str(upstream),'checkout','-q','--detach','FETCH_HEAD'],check=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True)
    fetch(p.parse_args().out)
