#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""PANEL acceptance on an explicitly named M8C-size emulator; real EPUB and native TOC/stats."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import time
from PIL import Image, ImageDraw
from run import Emulator, ROOT
import reader_panels
from reader_panels import prepare, style

def wait(device, code):
    deadline=time.monotonic()+45
    while True:
        try:
            if device.command(code)=="ready": return
        except RuntimeError as error:
            if not str(error).endswith("plugin not loaded"): raise
        if time.monotonic()>deadline: raise TimeoutError("native reader lifecycle did not become ready")
        time.sleep(.2)

reader_panels.wait=wait

FILES = ['ko/reading_style.lua', 'ko/reader_panel.lua', 'ko/ui/reader_surface.lua',
         'ko/status_layout.lua', 'logic/reader_panel.lua', 'logic/status_layout.lua']


def install(device, before, before_ref):
    device.command('ReaderPanel.close();local ui=liveUI();if ui and ui.document then ui:onClose() end;return true')
    device.shell('am', 'force-stop', 'org.koreader.launcher')
    with tempfile.TemporaryDirectory() as tmp:
        for name in FILES:
            target = Path(tmp) / Path(name).name
            target.write_bytes(subprocess.check_output(['git', 'show', before_ref + ':android/koreader/orbit.koplugin/' + name], cwd=ROOT)
                               if before else (ROOT / 'android/koreader/orbit.koplugin' / name).read_bytes())
            device.push(target, '/sdcard/koreader/plugins/orbit.koplugin/' + name)
    device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')
    device.wait_driver();device.wait_companion()


def capture(device, out, stage, page):
    device.command('ReaderPanel.close();Library.open({local_path="/storage/emulated/0/Documents/Panel unindexed.epub"});return true')
    wait(device, 'return liveUI() and liveUI().document and liveUI().document.file:find("Panel unindexed",1,true) and "ready" or "pending"')
    style(device)
    # Production settings API and real native engine controls only.
    device.command('liveUI().rolling:onSetStatusLine(1);Library.settings.write("status_orbit_layout",true);Library.settings.write("status_orbit_size","small");ReadingStatus.disable();ReadingStatus.enable(liveUI());assert(Library.readerGo(liveUI(),"' + str(page) + '",false));Library.readerAction(liveUI(),"light",62);return true')
    wait(device, 'assert(Library.cachedAccountState().signedIn==false);local p=Library.paint("reader-top-panel");local r=p:widget("reader-progress"):reader(liveUI().document.file);p:flush();if r.pending then return "pending" end;assert(#(r.items or {})==0,"open book must not have a library row");return "ready"')
    for name, screen in [('top','reader-top-panel'),('bottom','reader-bottom-panel')]:
        device.command('ReaderPanel.close();assert(ReaderPanel.show(liveUI(),"' + screen + '"));return true')
        time.sleep(3)
        device.shot(out / f'{stage}-{name}.png')
    if stage == 'after':
        evidence = device.command('assert(Library.cachedAccountState().signedIn==false);local s=ReaderPanel.sheet;assert(s.model.title=="The Lantern Room");assert(s.native.position:find("p. ",1,true));assert(s.native.chapter_title:find("Lantern Room",1,true));assert(s.native.time_left);return s.native.position.." / "..s.native.chapter_title.." / "..s.native.time_left')
        # Tap actual hit areas, including well away from the knob, then endpoints.
        for x, expected in [(471,75),(144,0),(579,100)]:
            device.shell('input','tap',str(x),'1650')
            time.sleep(.5)
            actual = int(device.command('return Library.readerSettings(liveUI()).light'))
            assert abs(actual-expected)<=1, (actual,expected)
        device.command('Library.readerAction(liveUI(),"light",62);ReaderPanel.show(liveUI(),"reader-bottom-panel");return true')
        # Supplemental hardware-contract demonstration only. The Android emulator
        # has no warm LEDs. Do not claim this as a physical warm-driver test.
        device.command('Device.hasNaturalLight=function() return true end;local power=Device:getPowerDevice();power.fl_warmth=35;power.setWarmthHW=function() end;ReaderPanel.show(liveUI(),"reader-bottom-panel");return true')
        device.shot(out / 'after-warmth-contract.png')
        device.shell('input','tap','1092','1650');time.sleep(.5)
        warmth = int(device.command('return Library.readerSettings(liveUI()).warmth'))
        assert abs(warmth-65)<=1, warmth
        device.command('Device.hasNaturalLight=function() return false end;ReaderPanel.close();return true')
        device.shot(out / 'after-status.png')
        device.command('ReaderPanel.navigation(liveUI(),"contents");return true')
        device.shot(out / 'after-contents.png')
        device.command('ReaderPanel.close();return true')
        (out / 'native-evidence.txt').write_text(evidence + '\nSigned in: false. Library reader rows: 0 (asserted before both panels).\nLight taps: 75%, 0%, 100%; warm-driver contract tap: 65%.\n')
    else:
        device.command('Device.hasNaturalLight=function() return true end;local power=Device:getPowerDevice();power.fl_warmth=35;power.setWarmthHW=function() end;ReaderPanel.show(liveUI(),"reader-bottom-panel");return true')
        device.shot(out / 'before-warmth-contract.png')
        device.command('Device.hasNaturalLight=function() return false end;ReaderPanel.close();return true');device.shot(out / 'before-status.png')


def gallery(out):
    specs=[('top','m8c-reader-top.webp',0,480),('bottom','m8c-r10-1-panel-custom.webp',720,1872),
           ('warmth-contract','m8c-r10-1-panel-custom.webp',720,1872),('status',None,0,1872)]
    sections=[]
    for name, reference, y, end in specs:
        if reference:
            approved=Image.open(ROOT/'docs/design/booksync-home/shots'/reference).convert('RGB').crop((1,y,1405,end))
        else:
            subprocess.run(['sips','-s','format','png',str(ROOT/'docs/design/reading-status-layout.svg'),'--out',str(out/'approved-status.png')],check=True,capture_output=True)
            approved=Image.open(out/'approved-status.png').convert('RGB').crop((35,100,415,670)).resize((1404,1872))
        images=[approved]
        images += [Image.open(out/f'{stage}-{name}.png').convert('RGB').crop((0,y,1404,end)) for stage in ['before','after']]
        pair=Image.new('RGB',(4244,end-y+42),'#eee');draw=ImageDraw.Draw(pair)
        for i,(img,label) in enumerate(zip(images,['Approved mockup','Before · PANEL round 0 + merged target','After · PANEL round 1'])):
            pair.paste(img,(i*1420,42));draw.text((i*1420+12,12),label,fill='black')
        pair.save(out/f'pair-{name}.png',optimize=True)
        sections.append(f'<h2>{name}</h2>' + ('<p>Status reference is the approved conceptual SVG; Small weight follows the 0.11.4-rc.1 repair. Its sample text and proportions differ from M8C pagination.</p>' if name=='status' else '') + f'<img src="pair-{name}.png">')
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>PANEL · M8C visual proof</title><style>body{font:17px/1.5 system-ui;margin:24px;background:#eee}img{width:100%;height:auto}h2{margin-top:40px}</style><h1>PANEL · approved / before / after</h1><p>1404×1872 at 300 dpi. Real EPUB, native table of contents and native statistics database; signed out, open file under Documents, outside all configured library roots; Library reader result asserted empty. Local fake ServerAdapter uses the tools/e2e seeded library. Captures are native screenshots, with no supplied display models. Title, chapter, position and time remain populated despite the empty library result.</p><p>Remaining differences: synthetic pagination and narrative; native font/icon metrics; generic emulator has no warm-light hardware. Supplemental warmth-contract capture uses a clearly emulated native power driver; physical M8C acceptance remains required. Light knob and rail contrast are enlarged for e-ink touch targets.</p>'+''.join(sections)+'<h2>Supplemental warm-driver contract (emulated hardware)</h2><img style="max-width:702px" src="after-warmth-contract.png"><h2>Real native table of contents</h2><img style="max-width:702px" src="after-contents.png">')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial',required=True);parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--prepared',action='store_true')
    parser.add_argument('--before-ref',required=True,help='Immutable base commit used for the before captures')
    args=parser.parse_args();d=Emulator(args.serial);out=args.out;out.mkdir(parents=True,exist_ok=True)
    fixture=json.loads((out/'fixture.json').read_text()) if args.prepared else prepare(d,out)
    (out/'fixture.json').write_text(json.dumps(fixture,indent=2))
    d.shell('mkdir','-p','/sdcard/Documents');d.push(out/'seed/060 The Lantern Room.epub','/sdcard/Documents/Panel unindexed.epub')
    for stage in ['before','after']:
        install(d,stage=='before',args.before_ref);capture(d,out,stage,fixture['page'])
    gallery(out)
