#!/usr/bin/env python3
"""Actual patched SDK/catalog/SD, with numeric-only diagnostics and random auth."""
import argparse, hashlib, json, os, re, secrets, socket, socketserver, subprocess, sys, tempfile, threading, time
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
sys.path.insert(0,str(Path(__file__).parent/'e2e'))
from sim import SdCard,SILENT_REBOOT_MAGIC
class Server(socketserver.ThreadingTCPServer):
 allow_reuse_address=True;daemon_threads=True
 def handle_error(self,*_):
  if not isinstance(sys.exc_info()[1],(BrokenPipeError,ConnectionResetError)):self.failed=True
class Handler(socketserver.StreamRequestHandler):
 def handle(self):
  while True:
   first=self.rfile.readline()
   if not first:return
   target=urlsplit(first.split(b' ')[1].decode());path=target.path;q=parse_qs(target.query)
   while self.rfile.readline() not in (b'\r\n',b''):pass
   s=self.server;s.requests+=1
   manifest=path.endswith('/manifest');books=path.endswith('/books');count=s.total if manifest or books else 0
   if manifest:s.manifest+=1
   if s.mode=='fresh' and s.requests==1:return
   if s.mode in ('stale','partial') and s.requests==2:
    s.drop+=1
    if s.mode=='partial':self.wfile.write(b'HTTP/1.1 ');self.wfile.flush()
    return
   if q.get('readStatus',[''])[0] in ('reading','finished'):count=0
   size=int(q.get('size',['100'])[0]);page=int(q.get('page',['1'])[0]);offset=int(q.get('cursor',['0'])[0]) if manifest else (page-1)*size
   items=[]
   for i in range(offset,min(offset+size,count)):
    n=s.total-i if q.get('order',[''])[0]=='desc' else i+1
    items.append({'id':n,'title':'Synthetic '+str(n),'authors':['Synthetic author'],'formats':['epub'],'readStatus':'unread','updatedAt':1,'padding':'x'*350})
   body={'items':items,'size':size,'total':count,'hasNext':offset+size<count}
   if manifest and offset+size<count:body['nextCursor']=str(offset+size)
   payload=json.dumps(body,separators=(',',':')).encode()
   self.wfile.write(b'HTTP/1.1 200 OK\r\nContent-Length: '+str(len(payload)).encode()+b'\r\n\r\n'+payload);self.wfile.flush()
def run(program,mode,total,latency):
 with tempfile.TemporaryDirectory() as directory,Server(('localhost',0),Handler) as server:
  server.total=total;server.mode=mode;server.requests=server.manifest=server.drop=0;server.failed=False
  threading.Thread(target=server.serve_forever,daemon=True).start()
  user=secrets.token_hex(16);password=secrets.token_hex(16)
  origin='http://'+socket.gethostbyname('localhost')+':'+str(server.server_address[1])
  card=SdCard(Path(directory),origin,{'username':user,'password':password});folder=card.crosspoint/'orbify';folder.mkdir();(folder/'mirror.request').write_text('1\n')
  env=dict(os.environ,SDL_VIDEODRIVER='dummy',SDL_RENDER_DRIVER='software',CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC),CROSSPOINT_SIM_SILENT_REBOOT_TARGET='36',CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD='0',ORBIFY_SIM_PROFILE_BUDGET='x4-pro',ORBIFY_SIM_HEAP='w0:28392/7156',ORBIFY_SIM_CONNECTED_LOAD='measured',CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD='4096',CROSSINK_SIMULATOR_PSRAM_TOTAL='8388608',CROSSINK_SIMULATOR_PSRAM_FREE='7554224',CROSSINK_SIMULATOR_PSRAM_LARGEST='7380444',ORBIFY_SIM_SD_SYNC_MS=str(latency),CROSSPOINT_SIM_INPUT_SCRIPT='590000:QUIT' if mode in ('large','dip','stale') else '9000:QUIT')
  if mode=='dip':env['ORBIFY_SIM_READ_DIP_BYTES']='62012'
  if mode in ('large','dip','stale'):env['ORBIFY_SIM_QUIT_BULK_DONE']='1'
  began=time.monotonic()
  try:proc=subprocess.run([str(program.resolve())],cwd=directory,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=600 if mode in ('large','dip','stale') else 16)
  except subprocess.TimeoutExpired:raise AssertionError('catalog exceeded deadline; raw diagnostics suppressed') from None
  elapsed=time.monotonic()-began;out=proc.stdout.decode(errors='replace');server.shutdown()
  assert all(value not in out for value in (origin,user,password,hashlib.md5(password.encode()).hexdigest())),'private diagnostic'
  assert proc.returncode==0 and not server.failed,'simulator failed: code='+str(proc.returncode)+' serverFailure='+str(server.failed)+' allocDenied='+str(re.findall(r"allocation denied bytes=(\d+)",out))+' phase='+str(re.findall(r"Catalog phase=(\d+)",out))+' memory='+str('not enough working memory' in out)+' stale='+str(server.drop)
  if mode in ('large','dip','stale'):
   assert 'Full refresh: Done' in out,'catalog did not finish; raw diagnostics suppressed'
   assert 'Catalog consolidation finished: ok=1' in out,'page collection did not complete'
   assert (folder/'walk.result').read_text()=='Done'
   assert elapsed<600
   if mode=='large':
    updates=re.findall(r'Bulk manifest saved: rows=(\d+)',out);assert updates and int(updates[-1])==total,'manifest count did not follow saved rows'
    assert 'Refresh counts:' in out and 'books saved' in out,'visible manifest counts missing'
    assert len(set(re.findall(r'Full refresh paint: partial percent=(\d+)',out)))>3,'visible progress stuck'
   if mode=='stale':assert server.drop==1 and server.manifest>=2,'stale reused request not exercised'
   if mode=='dip':
    assert out.count('Catalog reads paused for memory:')==1,'transient dip not exercised once'
    assert 'Catalog reads resumed:' in out and 'Paused: not enough working memory' not in out,'live transfer aborted on transient dip'
   print('PASS',mode,'books='+str(total),'syncLatencyMs='+str(latency),'requests='+str(server.requests),'wallSeconds='+format(elapsed,'.3f'),flush=True)
  else:
   assert "Can't reach your server" in out,'transport failure not surfaced'
   assert server.requests==(1 if mode=='fresh' else 2),'fresh/partial-response request was retried'
   print('PASS',mode,'no automatic replay after fresh/partial-response failure',flush=True)
if __name__=='__main__':
 p=argparse.ArgumentParser(__doc__);p.add_argument('program',type=Path);p.add_argument('--large',action='store_true');args=p.parse_args()
 if args.large:run(args.program,'large',10020,20)
 else:
  for mode in ('stale','fresh','partial','dip'):run(args.program,mode,220,0)
