#!/usr/bin/env python3
"""Real Full refresh UI: input safety, 503 wording, and throttled partial paints."""
import argparse
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).parent/'e2e'))
from sim import SdCard,SILENT_REBOOT_MAGIC,dark_pixels
class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address=True;daemon_threads=True
    def handle_error(self,*_):self.failed=True
class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        if not self.rfile.readline():return
        while self.rfile.readline() not in (b'\r\n',b''):pass
        self.server.attempts+=1
        self.wfile.write(b'HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 2\r\n\r\n{}')
        self.wfile.flush()
def run(program,script,waiting=True,completed=None,offset=48,known=False,start_over=False,check_unknown=False):
    with Server(('localhost',0),Handler) as server,tempfile.TemporaryDirectory() as directory:
        server.attempts=0;server.failed=False
        threading.Thread(target=server.serve_forever,daemon=True).start()
        card=SdCard(Path(directory),'http://'+socket.gethostbyname('localhost')+':'+str(server.server_address[1]),
                    {'username':secrets.token_hex(16),'password':secrets.token_hex(16)})
        folder=card.crosspoint/'orbify';folder.mkdir();(folder/'mirror.request').write_text('1\n')
        if completed:
            (folder/'mirror.request').unlink();(folder/'mirror.view').write_text('1\n');(folder/'walk.result').write_text('Done')
            (folder/'mirror.state').write_text(str(completed)+'\tfixture\n')
            card.settings['clockUtcOffsetQ']=offset;card.save()
            if known:(folder/'timezone-configured').write_text('1')
        if start_over:(folder/'walk.state').write_text('37')
        env=dict(os.environ,TZ='UTC0',SDL_VIDEODRIVER='dummy',SDL_RENDER_DRIVER='software',CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC),
            CROSSPOINT_SIM_SILENT_REBOOT_TARGET='36',CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD='0',CROSSPOINT_SIM_INPUT_SCRIPT=script,
            ORBIFY_SIM_REBOOT_SCRIPTS='5000:QUIT',ORBIFY_SIM_PROFILE_BUDGET='x4-pro',CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD='4096',
            CROSSINK_SIMULATOR_PSRAM_TOTAL='8388608',CROSSINK_SIMULATOR_PSRAM_FREE='7663980',CROSSINK_SIMULATOR_PSRAM_LARGEST='7602164')
        if waiting:env['ORBIFY_SIM_HEAP_DELAY_MS']='60000'
        if check_unknown:env['CROSSPOINT_SIM_SCREENSHOTS']='2000:'+str(Path(directory)/'waiting.bmp')
        proc=subprocess.Popen([str(program.resolve())],cwd=directory,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        try:raw,_=proc.communicate(timeout=18)
        except subprocess.TimeoutExpired:proc.kill();proc.communicate();raise AssertionError('input was blocked (raw output suppressed)') from None
        output=raw.decode(errors='replace');assert proc.returncode==0 and not server.failed,'simulator failed (raw output suppressed)'
        if check_unknown:
            assert 'Refresh counts:' not in output,'unknown total rendered placeholder counts'
            # A wrapped phase title can move the explanation into this band.
            # Detect the bar's long horizontal rule, rather than forbidding text.
            image=(Path(directory)/'waiting.bmp').read_bytes()
            assert all(dark_pixels(image,42,y,396,1)<380 for y in range(240,330)),'unknown total rendered an empty progress bar'

        result=(folder/'walk.result').read_text() if(folder/'walk.result').exists() else ''
        retained=(folder/'mirror.request').exists();attempts=server.attempts;server.shutdown()
        if start_over:assert not (folder/'walk.state').exists() or (folder/'walk.state').read_text()!='37','Start over retained the old checkpoint'
        return output,retained,result,attempts

def terminal_back(program):
    for completed,script in [(int(time.time())-120,'2500:CONFIRM:100;4500:QUIT'),(None,'6500:CONFIRM:100;8000:QUIT')]:
        out,retained,result,attempts=run(program,script,waiting=False,completed=completed)
        assert 'Full refresh Back selected; progress retained' in out,'terminal Confirm did not activate Back'
        assert attempts==(0 if completed else 1),'terminal Confirm restarted the refresh'
        if completed:assert not retained and result=='Done','Back lost the terminal result'
    print('PASS terminal default Confirm goes Back for Done and failure without restarting')

def main():
    p=argparse.ArgumentParser();p.add_argument('program',type=Path);args=p.parse_args()
    out,retained,result,_=run(args.program,'2500:CONFIRM:100;4500:QUIT',check_unknown=True)
    assert 'Full refresh Back selected; progress retained' in out and retained and result!='Cancelled','default Confirm must activate Back'
    assert 'Confirm: Cancel' not in out and 'Right: Start over' not in out,'key mapping prose remains'
    assert 'Full refresh body: Full refresh keeps going if you go back.' in out
    print('PASS waiting hides unknown counts and bar; default Confirm goes Back')
    out,retained,result,_=run(args.program,'2000:RIGHT:100;2500:DOWN:100;3000:CONFIRM:100;6000:QUIT')
    assert not retained and result=='Cancelled','focused Cancel was not activated'
    assert 'focus=2 terminal=0' in out,'next/down did not select Cancel'
    assert 'focus=0 terminal=1' in out,'terminal focus did not reset to Back'
    cancelled=out[out.index('Full refresh terminal result: Cancelled'):]
    assert 'Full refresh body:' not in cancelled,'Cancelled claims work continues'
    print('PASS Right/Down move focus; explicit Cancel; terminal Back focus')
    out,retained,result,_=run(args.program,'2000:RIGHT:100;2500:CONFIRM:100;6000:QUIT',start_over=True)
    assert retained and result!='Cancelled','Start over must create a new requested run'
    print('PASS focused Start over resets the checkpoint')
    out,retained,result,_=run(args.program,'2500:TAP:400,760,100;5500:QUIT')
    assert not retained and result=='Cancelled','touch must directly activate Cancel without moving focus first'
    print('PASS direct touch activation')
    out,retained,result,_=run(args.program,'2000:LEFT:100;2500:UP:100;3000:BACK:100;5000:QUIT')
    assert retained and result!='Cancelled' and 'Full refresh Back selected; progress retained' in out
    print('PASS Left/Up and unconditional Back key')
    out,retained,result,attempts=run(args.program,'8000:QUIT',False)
    assert attempts==1,'503 was automatically retried'
    assert "Refresh status: Your server isn't ready yet (busy or starting up)" in out,'503 incorrectly described as transport failure'
    assert 'Refresh controls: Back | Start over' in out
    assert "Can't reach your server" not in out
    terminal=out[out.index("Full refresh terminal result: Your server isn't ready yet"):]
    assert 'Full refresh body:' not in terminal,'terminal screen claims work continues'
    assert 'focus=0 terminal=1' in terminal,'terminal Back must be leftmost and focused'
    paints=[int(x) for x in re.findall(r'\[(\d+)\][^\n]*Full refresh paint:',out)]
    assert paints and all(b-a>=5000 for a,b in zip(paints,paints[1:])), 'unchanged progress repainted too often'
    print('PASS 503 busy/startup wording, no retry, five-second partial progress paint bound')
    when=int(time.time())-120
    for offset,known in [(48,False),(16,False),(48,True)]:
        out,_,_,attempts=run(args.program,'4000:QUIT',completed=when,offset=offset,known=known)
        assert attempts==0,'terminal clock view started networking'
        assert 'Full refresh body:' not in out,'Done claims work continues'
        assert 'Full refresh terminal result: Full refresh done' in out
        assert 'Refresh controls: Back | Start over' in out and 'focus=0 terminal=1' in out
        if known or offset!=48:
            expected=datetime.fromtimestamp(when+(offset-48)*900,timezone.utc).strftime('%H:%M')
            assert 'Refresh status: Full refresh done at '+expected in out,'configured device offset ignored'
        else:
            assert 'Refresh status: Full refresh done 2 min ago' in out,'unset timezone must use relative age'
            assert 'Full refresh done at ' not in out
    out,_,_,attempts=run(args.program,'8500:QUIT',completed=int(time.time())-55)
    assert attempts==0
    assert 'Refresh status: Full refresh done just now' in out
    assert 'Refresh status: Full refresh done 1 min ago' in out,'relative completion age became stale'
    print('PASS local configured clock, explicit UTC, relative fallback and live completion aging')
    terminal_back(args.program)
if __name__=='__main__':main()
