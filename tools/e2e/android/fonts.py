#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""FONTS acceptance: run after setup with an OFL Abel TTF in koreader/fonts."""
import argparse
import json
from pathlib import Path
import sys
import time
sys.dont_write_bytecode = True
from PIL import Image, ImageDraw
from run import Emulator

ROOT = Path(__file__).resolve().parents[3]
BOOK = '/storage/emulated/0/Books/001 Seedfall.epub'


def review(device, out):
    out.mkdir(parents=True, exist_ok=True)
    device.wait_companion()
    device.dismiss_color_notice()
    device.command('Library.companion.setupLater();return true')
    device.command('plugin:showSettings("reading");return true')
    time.sleep(.5)
    device.shot(out / 'reading-settings.png')
    device.command('CustomReading.open("font",nil);assert(CustomReading.editor.available_faces.Abel,"Install Abel-Regular.ttf before starting KOReader");local face,path=Library.readingFace(1,"Abel");assert(face=="Abel" and path:find("Abel-Regular.ttf",1,true));return true')
    device.command('local function find(node) if type(node)~="table" then return end;if node.text=="Abel" and node.face then return node.face.realname end;for _,child in ipairs(node) do local face=find(child);if face then return face end end end;local face=find(CustomReading.editor);assert(face and face:find("Abel-Regular.ttf",1,true),"font label must use the installed face");return true')
    time.sleep(.5)
    device.shot(out / 'installed-fonts.png')
    # Exercise the visible native row callback, rather than injecting saved style state.
    device.command('click("Abel");assert(Library.readingCustom().face=="Abel");return true')
    time.sleep(.5)
    device.shot(out / 'installed-selected.png')
    device.command('local e=CustomReading.editor;click("Next");assert(e.font_page==2);return true')
    time.sleep(.5)
    device.shot(out / 'installed-page-2.png')
    device.command('CustomReading.close();SettingsView.active:close();Library.open({local_path=' + json.dumps(BOOK) + '});return true')
    device.wait_driver()
    deadline = time.monotonic() + 30
    while device.command('return liveUI() and liveUI().document and liveUI().document.file==' + json.dumps(BOOK) + ' and "ready" or "pending"') != 'ready':
        if time.monotonic() > deadline:
            raise TimeoutError('fixture book did not open')
        time.sleep(.2)
    device.command('Library.setReaderMenus(liveUI(),true);Library.readingApply(liveUI(),"font","custom");assert(liveUI().font.font_face=="Abel");ReaderPanel.show(liveUI(),"reader-bottom-panel");return true')
    time.sleep(1)
    device.wait_projection()
    device.shot(out / 'reader-selected.png')
    # Open the same editor via the panel's selected Custom callback.
    device.command('local found=false;for _,r in ipairs(CustomReading.panelRows(liveUI(),function() end)) do if r.key=="font" then r.choices[3].callback();found=true end end;assert(found);assert(CustomReading.editor);return true')
    time.sleep(.5)
    device.shot(out / 'reader-custom-font.png')
    device.command('assert(CustomReading.editor.font_page==1);assert(Library.readingCustom().face=="Abel");CustomReading.close();ReaderPanel.close();liveUI():onClose();return true')
    device.shell('am', 'force-stop', 'org.koreader.launcher')
    device.shell('am', 'start', '-n', 'org.koreader.launcher/.MainActivity')
    device.wait_driver(timeout=30)
    # Close flushed the native font_face setting. Reopen the real document to verify it.
    device.command('Library.open({local_path=' + json.dumps(BOOK) + '});return true')
    device.wait_driver()
    device.command('assert(liveUI().font.font_face=="Abel");assert(liveUI().doc_settings:readSetting("font_face")=="Abel");assert(Library.readingChoices(liveUI()).font=="custom");return true')
    (out / 'manifest.json').write_text(json.dumps(dict(serial=device.serial, size='1404x1872', dpi=300,
        installed_font='Abel (SIL Open Font License), /sdcard/koreader/fonts/Abel-Regular.ttf',
        label_font='Visible Abel label uses Abel-Regular.ttf (real widget face asserted)',
        persistence='Native document font_face and BookSync custom selection verified after close/reopen',
        data='tools/e2e fixture ServerAdapter and seeded 59-book library'), indent=2) + '\n')
    pairs = [('reading-settings', 'm8c-r10-3-settings-reading.webp'),
             ('installed-fonts', 'm8c-r10-4-custom-font.webp'),
             ('installed-selected', 'm8c-r10-4-custom-font.webp'),
             ('installed-page-2', 'm8c-r10-4-custom-font.webp'),
             ('reader-selected', 'm8c-r10-8-font-custom.webp'),
             ('reader-custom-font', 'm8c-r10-4-custom-font.webp')]
    sections = []
    for name, reference in pairs:
        source = Image.open(ROOT / 'docs/design/booksync-home/shots' / reference).convert('RGB')
        # Approved captures include a one-pixel frame on each side.
        source = source.crop((1, 0, 1405, 1872))
        native = Image.open(out / (name + '.png')).convert('RGB')
        assert native.size == (1404, 1872)
        pair = Image.new('RGB', (2824, 1912), 'white')
        ImageDraw.Draw(pair).text((10, 10), 'Approved mockup (left) / native M8C-size emulator (right)', fill='black')
        pair.paste(source, (0, 40)); pair.paste(native, (1420, 40))
        filename = 'pair-' + name + '.png'
        pair.save(out / filename, optimize=True)
        sections.append(f'<h2>{name}</h2><img src="{filename}">')
    (out / 'index.html').write_text('<!doctype html><meta charset="utf-8"><title>FONTS</title><style>body{margin:24px;font:18px system-ui}img{width:100%}</style><h1>FONTS · 1404×1872 / 300 dpi</h1><p>Approved left; real KOReader right. The requested complete list adds four alphabetized registered fonts per page and Previous/Next to the approved radio editor, increasing its height. Installed names render in their own cached font faces, falling back to the UI font if unavailable or unrenderable. The presets, weight stepper, preview and Done retain the owned design. Abel substitutes for proprietary Bookerly. Native font metrics and synthetic book content differ. The panel uses the base branch layout; its broader redesign belongs to PANEL.</p>' + ''.join(sections))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    review(Emulator(args.serial), args.out)
