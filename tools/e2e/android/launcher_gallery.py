#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Pair the approved launcher display crop with M8C native frames."""
import argparse
import html
from pathlib import Path
import shutil
from PIL import Image, ImageDraw
from run import ROOT


def gallery(evidence,publish):
    out=evidence.parent;out.mkdir(parents=True,exist_ok=True);publish.mkdir(parents=True,exist_ok=True)
    # The unchanged approved reference embedded by NAV #273. Remove only bezel,
    # then scale proportionally to M8C width. Native frames are never resampled.
    prior=Image.open(ROOT/'docs/reviews/nav-home/double-home-book-pair.webp').convert('RGB')
    reference=prior.crop((0,48,720,1010)).crop((20,22,700,910))
    approved=reference.resize((1404,round(reference.height*1404/reference.width)),Image.Resampling.LANCZOS)
    page=['<!doctype html><html lang="en"><meta charset="utf-8"><title>NAV Round 1 · compact launcher</title><style>body{font:18px/1.5 system-ui;max-width:1550px;margin:30px auto;background:#eee;color:#111}article{padding:20px;background:white;margin:24px 0}img{max-width:100%;height:auto}a{color:#164d94}</style><h1>NAV Round 1 · compact companion launcher</h1><p>Approved display crop left; actual 1404×1872 / 300 dpi Android emulator right. The bezel is removed from the approved reference and its display crop is scaled proportionally to M8C width. The native image is unmodified.</p><p>The launcher uses the companion shared style module: destination hero, Other apps / Companion tiles, a two-line status card, and one compact needed-setup row. Detailed status, Wi-Fi control and Settings are behind Companion.</p>']
    for name,title in [('launcher','Double Home · BookSync Home destination'),('launcher-smart','Double Home · back to your book')]:
        actual=Image.open(evidence/(name+'.png')).convert('RGB')
        assert actual.size==(1404,1872)
        pair=Image.new('RGB',(2832,1920),'white');draw=ImageDraw.Draw(pair)
        draw.text((18,14),'APPROVED MOCKUP · DISPLAY CROP',fill='black')
        draw.text((1446,14),'NATIVE M8C EMULATOR',fill='black')
        pair.paste(approved,(0,48));pair.paste(actual,(1428,48))
        filename=name+'-pair.webp';pair.save(out/filename,lossless=True);shutil.copyfile(out/filename,publish/filename)
        page.append('<article><h2>'+html.escape(title)+'</h2><img src="'+filename+'" alt="Approved mockup beside native M8C launcher"></article>')
    for name in ('checks.json','launcher-ui.xml'):shutil.copyfile(evidence/name,publish/name)
    page.append('<article><h2>Native action checks</h2><p><a href="evidence/checks.json">Six native checks</a>: actual double Home, compact structure, Companion / Settings / Back, Other apps, hero destination and the alternate Home subtitle.</p><p><a href="evidence/companion.png">Companion destination</a> · <a href="evidence/logcat.txt">Local logcat</a></p><p>Remaining differences: the mockup names the retired BookOrbit Home; the current subtitle names BookSync Home. Android’s shared system sans, icon rasterization and system chrome differ from the mockup. Network state and setup count are actual emulator state; the 09:12 / 4 s sleep result is a synthetic local display fixture. Boox hardware status and e-ink rendering require device acceptance.</p></article></html>')
    (out/'index.html').write_text('\n'.join(page))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--evidence',type=Path,required=True);p.add_argument('--publish',type=Path,required=True)
    a=p.parse_args();gallery(a.evidence,a.publish)
