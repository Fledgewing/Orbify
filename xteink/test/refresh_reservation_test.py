#!/usr/bin/env python3
"""Real catalog path, early reserves, fragmented connected heap and bounded reboot.

Never retain or print raw firmware output, credentials or request targets.
"""
import sys,os,json,secrets,socket,subprocess,tempfile,threading,socketserver,re
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
sys.path.insert(0,str(Path(__file__).parent/'e2e'))
from sim import SdCard,SILENT_REBOOT_MAGIC
class Server(socketserver.ThreadingTCPServer):
 allow_reuse_address=True;daemon_threads=True
 def handle_error(self,*_):pass
class Handler(socketserver.StreamRequestHandler):
 def handle(self):
  while True:
   first=self.rfile.readline()
   if not first:return
   target=urlsplit(first.split(b' ')[1].decode());q=parse_qs(target.query);path=target.path
   while self.rfile.readline() not in (b'\r\n',b''):pass
   s=self.server;s.requests+=1
   body={'items':[],'sections':[],'total':0,'size':10}
   if path.endswith('/root'):body={'sections':[{'section':'all-books','title':'All books'}]}
   elif path.endswith('/manifest'):body={'items':[{'id':n,'title':'Fixture '+str(n)} for n in range(1,s.total+1)],'hasNext':False,'nextCursor':None}
   elif re.fullmatch(r'.*/books/\d+',path):
    n=int(path.rsplit('/',1)[1]);body={'id':n,'title':'Fixture '+str(n),'files':[]}
   elif path.endswith('/books'):
    page=int(q.get('page',['1'])[0]);size=int(q.get('size',['10'])[0]);s.pages.append((page,size))
    body={'items':[{'id':n,'title':'Fixture '+str(n)} for n in range((page-1)*size+1,min(page*size,s.total)+1)],'size':size,'total':s.total,'hasNext':page*size<s.total}
   raw=json.dumps(body,separators=(',',':')).encode()
   self.wfile.write(b'HTTP/1.1 200 OK\r\nContent-Length: '+str(len(raw)).encode()+b'\r\n\r\n'+raw);self.wfile.flush()
def run(program,profile,block,mode='normal',captures=None):
 with Server(('localhost',0),Handler) as server,tempfile.TemporaryDirectory() as d:
  server.total=201 if profile=='x3' else 200;server.requests=0;server.pages=[];threading.Thread(target=server.serve_forever,daemon=True).start()
  user=secrets.token_hex(16);password=secrets.token_hex(16)
  url='http://'+socket.gethostbyname('localhost')+':'+str(server.server_address[1])
  card=SdCard(Path(d),url,{'username':user,'password':password})
  folder=card.crosspoint/'orbify';folder.mkdir();(folder/'mirror.request').write_text('1\n')
  env=dict(os.environ,SDL_VIDEODRIVER='dummy',SDL_RENDER_DRIVER='software',CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC),CROSSPOINT_SIM_SILENT_REBOOT_TARGET='36',CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD='0',ORBIFY_SIM_PROFILE_BUDGET=profile,CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD='4096',CROSSPOINT_SIM_INPUT_SCRIPT='9000:QUIT',CROSSINK_SIMULATOR_PSRAM_TOTAL='0' if profile=='x3' else '8388608',CROSSINK_SIMULATOR_PSRAM_FREE='7663980',CROSSINK_SIMULATOR_PSRAM_LARGEST='7602164',ORBIFY_SIM_HEAP='w0:28392/'+str(block),ORBIFY_SIM_CONNECTED_LOAD='measured')
  if profile=='x3':env['ORBIFY_SIM_C3_PARKED']='1'
  if mode!='normal':env['ORBIFY_SIM_RESERVE_FAIL']=mode;env['ORBIFY_SIM_REBOOT_SCRIPTS']='9000:QUIT'
  if mode.startswith('abort-'):
   env['ORBIFY_SIM_RESERVE_FAIL']='always'
   env['CROSSPOINT_SIM_INPUT_SCRIPT']=('250:CONFIRM:20;' if mode=='abort-back' else '150:RIGHT:20;250:RIGHT:20;350:CONFIRM:20;')+'3000:QUIT'
  if captures:
   captures.mkdir(parents=True,exist_ok=True)
   env['CROSSPOINT_SIM_SCREENSHOTS']='400:'+str(captures/'preparing-default.bmp')
   env['CROSSPOINT_SIM_SCREENSHOTS_AFTER_REBOOT']='6500:'+str(captures/'memory-default.bmp')
  proc=subprocess.run([str(program.resolve())],cwd=d,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=22)
  server.shutdown();text=proc.stdout.decode(errors='replace')
  assert proc.returncode==0,'simulator failed; raw diagnostics suppressed'
  assert all(private not in text for private in (user,password,url)), 'private diagnostic'
  assert 'deviceId=' not in text,'private diagnostic'
  assert not (folder/'refresh.pending').exists(),'pending flag not consumed before run'
  if mode.startswith('abort-'):
   assert server.requests==0,'aborted preparation started network'
   assert 'pending flag consumed before reserve/run' not in text,'aborted preparation rebooted'
   if mode=='abort-back':
    assert 'Refresh preparation aborted by Back; checkpoint retained' in text
    assert (folder/'mirror.request').exists(),'Back lost checkpoint'
   else:
    assert not (folder/'mirror.request').exists(),'Cancel retained request'
    assert (folder/'walk.result').read_text()=='Cancelled'
   print('PASS '+profile+': '+mode+' immediately clears pending restart')
  elif mode=='always':
   assert server.requests==0,'network started without its reserve'
   assert text.count('one clean-heap restart pending')==1,'restart loop'
   assert text.count('pending flag consumed before reserve/run')==1,'pending flag was not consumed'
   assert 'Refresh status: Preparing…' in text
   assert 'Paused: not enough working memory' in (folder/'refresh.status').read_text()
   assert "Can't reach your server" not in text,'memory misreported as transport'
   if captures:
    from PIL import Image
    for name in ('preparing-default','memory-default'):
     Image.open(captures/(name+'.bmp')).save(captures/(name+'.png'))
   print('PASS '+profile+': one restart, no network, explicit memory pause; no loop')
  else:
   assert 'Refresh reserve ready before networking:' in text,'early reserve missing'
   assert 'Full refresh: Done' in text,'refresh failed at fragmented heap (raw diagnostics suppressed)'
   assert (folder/'walk.result').read_text()=='Done','durable completion absent'
   assert 'allocation denied' not in text,'late large heap allocation'
   assert any(page==2 for page,size in server.pages),'next page never fetched'
   assert 'largest='+str(block) in text,'fragmented connected fixture not reached'
   if profile=='x3':
    assert all(size<=100 for page,size in server.pages),'C3 transfer exceeded API cap'
    assert any(size==100 for page,size in server.pages),'C3 compact ID transfer not exercised'
   if mode=='once':assert text.count('one clean-heap restart pending')==1 and text.count('pending flag consumed before reserve/run')==1,'fallback did not resume once'
   else:assert 'one clean-heap restart pending' not in text,'normal path restarted'
   print('PASS '+profile+': '+mode+' reserve; connected largest='+str(block)+'; paged SD catalog completes')

if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser(__doc__);p.add_argument('program',type=Path);p.add_argument('--profile',choices=['x3','x4-pro'],required=True);p.add_argument('--captures',type=Path);args=p.parse_args()
 for block in (2048,2292,7156):run(args.program,args.profile,block)
 run(args.program,args.profile,2292,'once')
 run(args.program,args.profile,2292,'always',args.captures)
 for action in ('abort-back','abort-cancel'):run(args.program,args.profile,2292,action)
