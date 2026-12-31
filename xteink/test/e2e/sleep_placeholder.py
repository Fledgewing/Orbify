#!/usr/bin/env python3
"""Scripted sleep regression, using the existing simulator/SD/fault-proxy harness.

No live server required: 401, offline and successful empty replies are deterministic.
Compare the panel's submitted pixels (not unflushed RAM) immediately before deep sleep.
  python3 xteink/test/e2e/sleep_placeholder.py --checkout <CrossInk> [--profile x4-pro]
"""
import argparse
import os
import json
import struct
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / 'tools/e2e')]
import bofault
import kit
from sim import PROFILES, SdCard, Simulator


def placeholder_pixels(panel):
    pixels = struct.unpack('<' + 'I' * (len(panel) // 4), panel)
    # The physical panel is 800x480; portrait logical y maps to physical x.
    # Placeholder has two centered text lines and no extras in these settings.
    width, height = 800, 480
    assert len(pixels) == width * height
    ink = [(i % width, i // width) for i, p in enumerate(pixels) if p & 0xffffff != 0xffffff]
    assert len(ink) > 300, 'no placeholder text was submitted to the panel'
    assert all(width//2 - 5 <= x <= width//2 + 65 for x, y in ink), 'panel contains pre-sleep/sync UI'
    assert any(x < width//2+25 for x,y in ink) and any(x >= width//2+25 for x,y in ink), 'missing placeholder text line'


def batch_fixture(folder, ready):
    """SleepPick's version-2 SD record; one ready BMP or an empty batch."""
    stamp = 2166136261
    for b in b'library:1': stamp = ((stamp ^ b) * 16777619) & 0xffffffff
    body = struct.pack('<I H I I I Q B I I', 0x504c534f, 2, stamp, 0, 7, 0, 100, 0, 0)
    body += bytes(3 * (1 + 4 * 24))  # dashboard lists
    body += bytes([int(ready)])
    body += struct.pack('<IBB', 7, 0, 1) if ready else bytes(6)
    body += bytes(23 * 6)
    (folder / 'state.bin').write_bytes(body + struct.pack('<I', zlib.crc32(body)))
    (folder / 'state.bak').unlink(missing_ok=True)


def cover_fixture():
    # A valid monochrome cover, with a large black rectangle unlike Home/text.
    width, height = 480, 800
    pixels = bytearray(b'\xff' * (width//8 * height))
    for y in range(100, 700):
        pixels[y*60+10:y*60+50] = bytes(40)
    header = b'BM' + struct.pack('<IHHI', 62+len(pixels), 0, 0, 62)
    header += struct.pack('<IiiHHIIiiII', 40, width, height, 1, 1, 0, len(pixels), 0, 0, 2, 0)
    return header + b'\0\0\0\0\xff\xff\xff\0' + pixels


def retained_cover(program, proxy, source, root, out):
    card = SdCard(root, kit.PROXY.rsplit(':', 1)[0] + ':' + str(proxy.server_address[1]),
                  {'username':'synthetic-reader', 'password':'synthetic-password'})
    card.open_book(card.add_book(source))
    card.sync_on_sleep()
    folder = card.crosspoint / 'orbify_sleep'
    folder.mkdir()
    (folder / 'settings.json').write_text(json.dumps({'pick':True, 'from':'library:1', 'hours':0}))
    cover = cover_fixture()
    (folder / '7.bmp').write_bytes(cover)
    batch_fixture(folder, True)
    reference = None
    for name, ready, status in [('seed',True,401), ('upgrade',False,401),
                                ('offline',False,None), ('empty',False,200), ('corrupt',False,401)]:
        proxy.state.reset()
        rule = {'action':'drop'} if status is None else {'action':'status','status':status,
            'body':json.dumps({'items':[], 'books':[], 'section':{'books':[]}, 'total':0})}
        proxy.state.set_rules([{'match':{}, **rule}])
        if not ready: batch_fixture(folder, False)
        if name == 'upgrade': (folder / 'last.bmp').unlink()
        if name == 'offline': (folder / '7.bmp').unlink()
        if name == 'corrupt': (folder / 'last.bmp').write_bytes(b'broken bitmap')
        dest = out / ('retained-' + name)
        dest.mkdir(exist_ok=True)
        final = dest/'final.panel'
        final.unlink(missing_ok=True)
        run = Simulator(program, dest).run(card, name, script='2500:POWER:120',
            input_from_poll=True, after_reboot='', quit_after_sync=False, timeout_s=90,
            env={'ORBIFY_SIM_SLEEP_PANEL':str(final.resolve()), 'ORBIFY_SIM_EXIT_ON_SLEEP':'1'})
        assert final.exists(), f'{name}: did not reach deep sleep'
        if name == 'corrupt':
            placeholder_pixels(final.read_bytes())
        else:
            assert (folder/'last.bmp').exists() and (folder/'last.bmp').read_bytes() == cover, f'{name}: successful cover was not retained'
            if reference is None: reference = final.read_bytes()
            assert final.read_bytes() == reference, f'{name}: final panel lost the successful cover'
        print(f'PASS retained {name}')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--checkout', type=Path, required=True)
    ap.add_argument('--profile', choices=('x4-pro', 'x4-classic'), default='x4-pro')
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    os.environ.pop("CROSSINK_SIM_BOOKORBIT_QUIT_AFTER_SYNC", None)
    args.out.mkdir(parents=True, exist_ok=True)
    program = args.checkout.resolve() / '.pio/build' / PROFILES[args.profile] / 'program'
    proxy = bofault.serve(0, kit.SERVER)
    failures = []
    try:
        with tempfile.TemporaryDirectory(prefix='sleep-placeholder-') as tmp:
            tmp = Path(tmp)
            spec = json.loads(kit.SPEC.read_text())
            book = kit.books_from_spec(spec)[0]
            source = tmp / 'reading.epub'
            source.write_bytes(kit.epub_bytes(book, spec))
            for name, rule in (
                ('401', {'action':'status', 'status':401, 'body':'{}'}),
                ('429', {'action':'status', 'status':429, 'body':'{}'}),
                ('offline', {'action':'drop'}),
                ('empty', {'action':'status', 'status':200, 'body':json.dumps({
                    'items':[], 'books':[], 'section':{'books':[]}, 'total':0, 'totalPages':0,
                    'progress':'0', 'percentage':0,
                    'results':[{'more':False, 'toApply':{'add':[], 'delete':[]}}]})}),
            ):
                proxy.state.reset()
                proxy.state.set_rules([{'match':{}, **rule}])
                folder = args.out / name
                folder.mkdir(exist_ok=True)
                card = SdCard(tmp / name, kit.PROXY.rsplit(':', 1)[0] + ':' + str(proxy.server_address[1]),
                              {'username':'synthetic-reader', 'password':'synthetic-password'})
                card.open_book(card.add_book(source))
                card.sync_on_sleep()
                sleep = card.crosspoint / 'orbify_sleep'
                sleep.mkdir()
                (sleep / 'settings.json').write_text(json.dumps({'pick':True, 'from':'library:1', 'hours':0}))
                before, final = folder/'before.panel', folder/'final.panel'
                restart = folder/'restart.panel'
                for panel in (before, final, restart): panel.unlink(missing_ok=True)
                run = Simulator(program, folder).run(card, name, script='2500:POWER:120',
                    input_from_poll=True, after_reboot='', quit_after_sync=False, timeout_s=90,
                    env={'ORBIFY_SIM_RESTART_PANEL':str(restart.resolve()),
                         'ORBIFY_SIM_BEFORE_SLEEP_PANEL':str(before.resolve()),
                         'ORBIFY_SIM_SLEEP_PANEL':str(final.resolve()), 'ORBIFY_SIM_EXIT_ON_SLEEP':'1'})
                try:
                    assert 'Restarting into the BookOrbit sleep sync' in run.output
                    assert 'Drawing the sleep screen again after the BookOrbit sleep sync' in run.output
                    assert final.exists(), 'did not reach deep sleep'
                    assert before.exists(), 'pre-sleep panel missing'
                    assert final.read_bytes() != before.read_bytes(), 'final panel is the pre-sleep screen'
                    placeholder_pixels(final.read_bytes())
                    assert restart.read_bytes() == final.read_bytes(), 'pre-restart sleep panel differs from final sleep panel'
                    assert proxy.state.entries, 'sync did not exercise transport'
                    if name == 'empty':
                        assert '0 candidates' in run.output
                        # SYNC_COMPLETE in the pinned BookOrbitSyncActivity::State.
                        assert 'Sleep sync over (state=9)' in run.output
                        assert all(e['status'] == 200 for e in proxy.state.entries)
                    if name in ('401','429'):
                        assert all(e['status'] == int(name) for e in proxy.state.entries)
                    if name == 'offline':
                        assert all(e['action'] == 'drop' for e in proxy.state.entries)
                    print(f'PASS {args.profile} {name}: final panel is the sleep placeholder')
                except AssertionError as exc:
                    failures.append(name)
                    print(f'FAIL {args.profile} {name}: {exc}')
            try:
                retained_cover(program, proxy, source, tmp/'retained', args.out)
            except AssertionError as exc:
                failures.append('retained')
                print(f'FAIL retained: {exc}')
    finally:
        proxy.shutdown()
    return bool(failures)


if __name__ == '__main__':
    raise SystemExit(main())
