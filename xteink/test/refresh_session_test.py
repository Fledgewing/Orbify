#!/usr/bin/env python3
"""Real UI remains cancellable while the transport waits for a late session."""
import os,re,secrets,socket,subprocess,sys,tempfile,threading,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'e2e'))
from sim import SdCard,SILENT_REBOOT_MAGIC
from catalog_stall_test import Server,Handler
program=Path(sys.argv[1]).resolve()
def run(bulk,script,action=None):
 with Server(('localhost',0),Handler) as server,tempfile.TemporaryDirectory() as directory:
  server.pages=[];server.failed=False
  threading.Thread(target=server.serve_forever,daemon=True).start()
  d=Path(directory);card=SdCard(d,'http://'+socket.gethostbyname('localhost')+':'+str(server.server_address[1]),{'username':secrets.token_hex(16),'password':secrets.token_hex(16)})
  folder=card.crosspoint/'orbify';folder.mkdir()
  if bulk:(folder/'mirror.request').write_text('1\n')
  else:(folder/'mirror.state').write_text('1700000000\tfixture\n')
  env=dict(os.environ,SDL_VIDEODRIVER='dummy',SDL_RENDER_DRIVER='software',CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC),CROSSPOINT_SIM_SILENT_REBOOT_TARGET='36',CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD='0',ORBIFY_SIM_PROFILE_BUDGET='x4-pro',CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD='4096',CROSSINK_SIMULATOR_PSRAM_TOTAL='8388608',CROSSINK_SIMULATOR_PSRAM_FREE='7554224',CROSSINK_SIMULATOR_PSRAM_LARGEST='7380444',ORBIFY_SIM_REFRESH_FAILURE='late_session',ORBIFY_SIM_REFRESH_CONNECT_MS='12000',CROSSPOINT_SIM_INPUT_SCRIPT=script,ORBIFY_SIM_REBOOT_SCRIPTS="2000:QUIT")
  began=time.monotonic();proc=subprocess.run([str(program)],cwd=d,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=24)
  text=proc.stdout.decode(errors='replace');server.shutdown()
  assert proc.returncode==0 and not server.failed,'simulator failed; raw output suppressed'
  statuses=re.findall(r'\[(\d+)\][^\n]*Refresh status: Connecting through Tailscale',text)
  if not action:assert statuses and int(statuses[0])<=(6500 if bulk else 2500),'session wait did not become visible promptly'
  if action:
   assert not server.pages,'cancelled session wait sent a request'
   if bulk and action=='Back':
    assert (folder/'mirror.request').exists(),'Back discarded the saved refresh'
    assert 'Tailscale connection wait aborted by Back; checkpoint retained' in text
   if bulk and action=='Cancel':assert not (folder/'mirror.request').exists()
   marker='Full refresh Back selected;' if bulk and action=='Back' else 'Home refresh Back handled;' if action=='Back' else 'Full refresh terminal result: Cancelled'
   event=re.search(r'\[(\d+)\][^\n]*'+re.escape(marker),text)
   assert event and 2000<=int(event[1])<=2400,'button blocked on the session wait'
   print('PASS '+('Full' if bulk else 'regular')+' refresh '+action+' aborts the session wait promptly')
  else:
   assert "Can't reach your server" not in text,'late session was rejected before its window ended'
   if bulk:assert server.pages and server.pages[0][0]-began>=12,'request did not wait for the session'
   print('PASS '+('Full' if bulk else 'regular')+' refresh shows connecting during a 12-second session startup')
run(True,'17000:QUIT')
run(False,'17000:QUIT')
run(True,'2000:BACK:100;6500:QUIT','Back')
run(True,'1500:RIGHT:100;1750:RIGHT:100;2000:CONFIRM:100;6500:QUIT','Cancel')
run(False,'2000:BACK:100;6500:QUIT','Back')
