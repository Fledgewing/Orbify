#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Pair approved NAV references with emulator frames at their original resolution."""
import argparse
import html
from pathlib import Path
import shutil
from PIL import Image, ImageDraw
from run import ROOT


def gallery(evidence, launcher_reference, publish):
    destination=evidence.parent
    refs=ROOT/'docs/design/booksync-home/shots'
    screens=[('single-home',refs/'m8c-home-1.webp','Single Home opens BookSync Home'),
             ('double-home-book',launcher_reference,'Double Home from a book opens the companion launcher'),
             ('double-home-home',launcher_reference,'Double Home from BookSync Home opens the companion launcher'),
             ('bottom-tap',refs/'m8c-reader-bottom.webp','One bottom-zone tap opens reading settings')]
    destination.mkdir(parents=True,exist_ok=True)
    publish.mkdir(parents=True,exist_ok=True)
    content=['<!doctype html><html lang="en"><meta charset="utf-8"><title>NAV · Home and bottom tap</title><style>body{font:18px/1.5 system-ui;max-width:1500px;margin:30px auto;background:#eee;color:#111}article{background:white;padding:20px;margin:24px 0}img{max-width:100%;height:auto}pre{white-space:pre-wrap}</style><h1>NAV · Home and bottom tap</h1><p>Approved mockup left, native emulator frame right. Both images retain their original resolution. Android 14 ARM64 · 1404×1872 · 300 dpi · synthetic covered library through the fake ServerAdapter. No physical reader was accessed.</p><p>Remaining differences: bundled Noto faces and native rasterization; synthetic titles, covers, counts and device/setup status; emulator tablet taskbar/status chrome. The companion status content follows companion-settings §5.9. Existing panel renderer/control spacing is retained for PANEL/LOOK/FONTS; NAV changes activation and routing. Boox system gesture interception and warm frontlight require physical acceptance.</p>']
    for name,reference,title in screens:
        approved=Image.open(reference).convert('RGB')
        actual=Image.open(evidence/(name+'.png')).convert('RGB')
        pair=Image.new('RGB',(approved.width+actual.width+24,max(approved.height,actual.height)+48),'white')
        draw=ImageDraw.Draw(pair)
        draw.text((12,12),'APPROVED MOCKUP',fill='black')
        draw.text((approved.width+36,12),'NATIVE EMULATOR',fill='black')
        pair.paste(approved,(0,48));pair.paste(actual,(approved.width+24,48))
        filename=name+'-pair.webp'
        pair.save(destination/filename,lossless=True)
        shutil.copyfile(destination/filename,publish/filename)
        content.append(f'<article><h2>{html.escape(title)}</h2><img src="{filename}" alt="{html.escape(title)}"></article>')
    lines=[line for line in (evidence/'logcat.txt').read_text().splitlines() if any(part in line for part in ('home press: START_KOREADER','home press: SHOW_LAUNCHER','home: booksync -> command home','koreader started command=home','NAV:'))]
    excerpt='\n'.join(lines)+'\n'
    (destination/'home-log.txt').write_text(excerpt)
    (publish/'home-log.txt').write_text(excerpt)
    shutil.copyfile(evidence/'receipt.json',publish/'receipt.json')
    content.append('<article><h2>Input proof</h2><pre>'+html.escape(excerpt)+'</pre><p><a href="evidence/receipt.json">Native receipt</a> · <a href="evidence/logcat.txt">Full local logcat</a> · <a href="evidence/tasks.txt">Task state</a></p></article></html>')
    (destination/'index.html').write_text('\n'.join(content))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--evidence',type=Path,required=True)
    p.add_argument('--launcher-reference',type=Path,required=True)
    p.add_argument('--publish',type=Path,required=True)
    a=p.parse_args();gallery(a.evidence,a.launcher_reference,a.publish)
