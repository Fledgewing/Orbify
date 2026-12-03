#!/usr/bin/env python3
"""Real 200-row/108-KiB manifest, SDK and SD adapter. Raw logs remain in memory."""
import argparse
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import statistics
sys.path.insert(0,str(Path(__file__).parent/'e2e'))
from sim import SdCard,SILENT_REBOOT_MAGIC
from catalog_stall_test import Server,Handler


def measure(program,latency,paint_window=True):
    with Server(('localhost',0),Handler) as server,tempfile.TemporaryDirectory() as directory:
        server.pages=[];server.failed=False
        threading.Thread(target=server.serve_forever,daemon=True).start()
        card=SdCard(Path(directory),'http://'+socket.gethostbyname('localhost')+':'+str(server.server_address[1]),
                    {'username':secrets.token_hex(16),'password':secrets.token_hex(16)})
        folder=card.crosspoint/'orbify';folder.mkdir();(folder/'mirror.request').write_text('1\n')
        env=dict(os.environ,SDL_VIDEODRIVER='dummy',SDL_RENDER_DRIVER='software',
            CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC),CROSSPOINT_SIM_SILENT_REBOOT_TARGET='36',CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD='0',
            ORBIFY_SIM_HEAP='w0:28392/16372',ORBIFY_SIM_CONNECTED_LOAD='measured',ORBIFY_SIM_PROFILE_BUDGET='x4-pro',
            CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD='4096',CROSSINK_SIMULATOR_PSRAM_TOTAL='8388608',
            CROSSINK_SIMULATOR_PSRAM_FREE='7448220',CROSSINK_SIMULATOR_PSRAM_LARGEST='7380444',
            ORBIFY_SIM_MANIFEST_WRITE_MS=str(latency),CROSSPOINT_SIM_INPUT_SCRIPT='13000:QUIT')
        if not paint_window:env['ORBIFY_SIM_QUIT_BULK_DONE']='1'
        proc=subprocess.Popen([str(program.resolve())],cwd=directory,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        try:raw,_=proc.communicate(timeout=22)
        except subprocess.TimeoutExpired:
            proc.kill();proc.communicate();raise AssertionError('benchmark stalled (raw output suppressed)') from None
        output=raw.decode(errors='replace')
        assert proc.returncode==0 and not server.failed,'simulator failed (raw output suppressed)'
        assert len(server.pages)>=2,'manifest page did not checkpoint and advance'
        elapsed=server.pages[1][0]-server.pages[0][0]
        # Snapshot after the second request: each file is synthetic book/index data.
        packed=list((card.crosspoint/'orbify-catalog/bulk/a/manifest/pages').glob('*'))
        times=[int(x) for x in re.findall(r'\[(\d+)\][^\n]*Full refresh paint:',output)]
        server.shutdown()
        return elapsed,200/elapsed,len(packed),times,output


def main():
    p=argparse.ArgumentParser();p.add_argument('before',type=Path);p.add_argument('after',type=Path);p.add_argument('--repeat',type=int,default=1);args=p.parse_args()
    assert args.repeat>0
    for latency in (0,40):
        before=measure(args.before,latency);after=measure(args.after,latency)
        before_times=[before[0]];after_times=[after[0]]
        for _ in range(args.repeat-1):
            before_times.append(measure(args.before,latency,False)[0]);after_times.append(measure(args.after,latency,False)[0])
        before_ms=statistics.median(before_times);after_ms=statistics.median(after_times)
        print(f'manifest 200 rows / 108 KiB; per-file SD fixture delay={latency} ms; median of {args.repeat}')
        print(f'  before: {before_ms:.3f} s, {200/before_ms:.1f} rows/s, status paints={before[4].count("Refresh status:")}')
        print(f'  after:  {after_ms:.3f} s, {200/after_ms:.1f} rows/s')
        assert 200/after_ms>50,'simulated page-save rate below target'
        assert after[2]>=1,'packed page was not exercised'
        times=after[3]
        assert times and all(b-a>=5000 for a,b in zip(times,times[1:])), 'automatic progress paints exceeded five-second cadence'
        assert 'Full refresh progress: 15%' in after[4]
        print(f'  after progress partial paints: {len(times)} (no input; minimum interval 5000 ms)')
    print('Host timing and the explicit SD delay model are not physical-device throughput measurements.')
if __name__=='__main__':main()
