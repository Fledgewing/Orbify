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
   if hasattr(s,'response'):body=s.response(path,q)
   elif path.endswith('/root'):body={'sections':[{'section':'all-books','title':'All books'}]}
   elif path.endswith('/manifest'):body={'items':[{'id':n,'title':'Fixture '+str(n)} for n in range(1,s.total+1)],'hasNext':False,'nextCursor':None}
   elif re.fullmatch(r'.*/books/\d+',path):
    s.details+=1;n=int(path.rsplit('/',1)[1]);body={'id':n,'title':'Fixture '+str(n),'files':[]}
   elif path.endswith('/books'):
    page=int(q.get('page',['1'])[0]);size=int(q.get('size',['10'])[0]);s.pages.append((page,size))
    body={'items':[{'id':n,'title':'Fixture '+str(n),'authors':['Synthetic author'],'formats':['epub']} for n in range((page-1)*size+1,min(page*size,s.total)+1)],'size':size,'total':s.total,'hasNext':page*size<s.total}
   raw=json.dumps(body,separators=(',',':')).encode()
   self.wfile.write(b'HTTP/1.1 200 OK\r\nContent-Length: '+str(len(raw)).encode()+b'\r\n\r\n'+raw);self.wfile.flush()
def run(program,profile,block,mode='normal',captures=None):
 with Server(('localhost',0),Handler) as server,tempfile.TemporaryDirectory() as d:
  server.total=201 if profile=='x3' else 200;server.requests=0;server.pages=[];server.details=0;threading.Thread(target=server.serve_forever,daemon=True).start()
  user=secrets.token_hex(16);password=secrets.token_hex(16)
  url='http://'+socket.gethostbyname('localhost')+':'+str(server.server_address[1])
  card=SdCard(Path(d),url,{'username':user,'password':password})
  folder=card.crosspoint/'orbify';folder.mkdir();(folder/'mirror.request').write_text('1\n')
  env=dict(os.environ,SDL_VIDEODRIVER='dummy',SDL_RENDER_DRIVER='software',CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC),CROSSPOINT_SIM_SILENT_REBOOT_TARGET='36',CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD='0',ORBIFY_SIM_PROFILE_BUDGET=profile,CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD='4096',CROSSPOINT_SIM_INPUT_SCRIPT='9000:QUIT',CROSSINK_SIMULATOR_PSRAM_TOTAL='0' if profile=='x3' else '8388608',CROSSINK_SIMULATOR_PSRAM_FREE='7663980',CROSSINK_SIMULATOR_PSRAM_LARGEST='7602164',ORBIFY_SIM_HEAP='w0:28392/'+str(block),ORBIFY_SIM_CONNECTED_LOAD='measured')
  if profile=='x3':env['ORBIFY_SIM_C3_PARKED']='1'
  if mode!='normal':env['ORBIFY_SIM_RESERVE_FAIL']=mode;env['ORBIFY_SIM_REBOOT_SCRIPTS']='9000:QUIT'
  if mode.startswith('abort-'):
   env['ORBIFY_SIM_RESERVE_FAIL']='always'
   # Startup is slower on CI: absolute 150..350 ms pulses could expire
   # before the first input poll. Use the same post-boot epoch as Sim.run,
   # with observable presses still entirely before the 750 ms restart.
   env['ORBIFY_SIM_INPUT_FROM_POLL']='1'
   env['CROSSPOINT_SIM_INPUT_SCRIPT']=('250:CONFIRM:80;' if mode=='abort-back' else '150:RIGHT:80;300:RIGHT:80;450:CONFIRM:80;')+'3000:QUIT'
  if captures:
   captures.mkdir(parents=True,exist_ok=True)
   env['CROSSPOINT_SIM_SCREENSHOTS']='400:'+str(captures/'preparing-default.bmp')
   env['CROSSPOINT_SIM_SCREENSHOTS_AFTER_REBOOT']='6500:'+str(captures/'memory-default.bmp')
  proc=subprocess.run([str(program.resolve())],cwd=d,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=22)
  text=proc.stdout.decode(errors='replace')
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
    # Exercise the actual adapter, not only the standalone record codec.
    cache=card.crosspoint/'bookorbit-cache'
    records=list(cache.glob('*/*.json.rec'))
    assert len(records)>=server.total,'C3 one-file replies missing'
    assert not list(cache.glob('*/*.json.idx')),'new C3 reply created a sidecar'
    import struct,zlib
    for record in records:
     raw=record.read_bytes();heads=[]
     for index in (0,1):
      headerBlock=raw[index*512:(index+1)*512]
      if len(headerBlock)!=512 or headerBlock[:4]!=b'BSR1':continue
      if zlib.crc32(headerBlock[:508])!=struct.unpack_from('<I',headerBlock,508)[0]:continue
      seq,active,length=struct.unpack_from('<I',headerBlock,4)[0],struct.unpack_from('<I',headerBlock,16)[0],struct.unpack_from('<I',headerBlock,20)[0]
      offset=struct.unpack_from('<I',headerBlock,24+8*active)[0]
      heads.append((seq,raw[offset:offset+length]))
     assert heads,'C3 record has no committed header'
     body=json.loads(max(heads,key=lambda head:head[0])[1])
     assert isinstance(body,dict),'C3 record leaked its header or padding'
    if block==2048 and mode=='normal':
     # Recreate real legacy payload/sidecar pairs from the adapter's own
     # existing metadata encoding. A fresh walk migrates them only after the
     # one-file replacement is durable; other records exercise warm reuse.
     legacy=records
     for record in legacy:
      raw=record.read_bytes();heads=[]
      for index in (0,1):
       header=raw[index*512:(index+1)*512]
       if len(header)!=512 or header[:4]!=b'BSR1':continue
       if zlib.crc32(header[:508])!=struct.unpack_from('<I',header,508)[0]:continue
       heads.append((struct.unpack_from('<I',header,4)[0],header))
      header=max(heads,key=lambda item:item[0])[1];active=struct.unpack_from('<I',header,16)[0]
      length=struct.unpack_from('<I',header,20)[0];offset=struct.unpack_from('<I',header,24+8*active)[0]
      metaLength=struct.unpack_from('<I',header,40)[0]
      record.with_suffix('').write_bytes(raw[offset:offset+length]);record.with_suffix('.idx').write_bytes(header[48:48+metaLength]);record.unlink()
     (cache/'record-format').unlink(missing_ok=True)
     def checkBrowser():
      for old in (card.crosspoint/'orbify_series').glob('*.bin'):old.unlink()
      before=server.requests
      browseEnv=dict(env,CROSSPOINT_SIM_SILENT_REBOOT_TARGET='35',CROSSPOINT_SIM_INPUT_SCRIPT='2500:CONFIRM:100;4500:CONFIRM:100;7000:QUIT')
      browseEnv.pop('ORBIFY_SIM_HEAP',None);browseEnv.pop('ORBIFY_SIM_CONNECTED_LOAD',None)
      browse=subprocess.run([str(program.resolve())],cwd=d,env=browseEnv,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=22)
      output=browse.stdout.decode(errors='replace')
      assert browse.returncode==0,'cached browser failed (raw diagnostics suppressed)'
      assert 'Listing page 1 from cache' in output,'cached list was not parsed by the browser; '+repr([line for line in output.splitlines() if re.search(r'Small (read|query) [0-9]+',line)])
      assert list((card.crosspoint/'orbify_series').glob('*.bin')),'cached detail was not parsed into its reader card'
      assert server.requests==before,'cached records caused an HTTP request'
     checkBrowser() # installed legacy payload/sidecar replies, before migration
     firstSizes=None
     warmEnv=dict(env,ORBIFY_SIM_QUIT_BULK_DONE='1')
     for cycle in (1,2,3):
      (folder/'mirror.request').write_text('1\n');(folder/'refresh.fresh').write_text('1\n')
      before=server.requests
      cycleEnv=dict(warmEnv)
      if cycle==3:
       cycleEnv.pop('ORBIFY_SIM_HEAP',None);cycleEnv.pop('ORBIFY_SIM_CONNECTED_LOAD',None)
       cycleEnv['ORBIFY_SIM_EXPECT_MEMORY_IDENTITY']='1'
      rerun=subprocess.run([str(program.resolve())],cwd=d,env=cycleEnv,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=22)
      output=rerun.stdout.decode(errors='replace')
      assert rerun.returncode==0 and 'Full refresh: Done' in output,'warm/migration refresh failed (raw diagnostics suppressed)'
      assert server.requests-before>=server.total,'warm refresh did not fetch the catalog'
      if cycle==3:assert output.count('C3 small identity reply retained without SD')>=server.total,'small identity details still materialized to SD'
      assert not list(cache.glob('*/*.json.idx')) and not list(cache.glob('*/*.json')),'durable migration left legacy replies'
      sizes={str(item):item.stat().st_size for item in cache.glob('*/*.json.rec')}
      if firstSizes is not None:assert sizes==firstSizes,'unchanged warm records grew again'
      if cycle>=2:firstSizes=sizes
     checkBrowser() # new record files, after migration and repeated refreshes
     # Interrupt only the inactive generation, after the entire network walk.
     # The active head and its offline views must remain usable. Resume consumes
     # cached sources rather than repeating any per-book HTTP request.
     head=card.crosspoint/'orbify-small/head';committed=head.read_bytes()
     (folder/'mirror.request').write_text('1\n');(folder/'refresh.fresh').write_text('1\n')
     faultEnv=dict(warmEnv,ORBIFY_SIM_SMALL_STOP_PHASE='2')
     interrupted=subprocess.run([str(program.resolve())],cwd=d,env=faultEnv,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=22)
     output=interrupted.stdout.decode(errors='replace')
     assert interrupted.returncode==1 and 'Small staging interruption phase=2' in output,'staging interruption not reached; return='+str(interrupted.returncode)+'; '+repr([line for line in output.splitlines() if re.search(r'Small staging|Full refresh:|Refresh status:|allocation denied',line)])
     assert 'Full refresh: Done' not in output,'incomplete generation published'
     assert head.read_bytes()==committed,'interruption changed the active catalog pointer'
     (folder/'mirror.request').unlink(missing_ok=True)
     checkBrowser()
     (folder/'mirror.request').write_text('1\n');details=server.details
     resumed=subprocess.run([str(program.resolve())],cwd=d,env=warmEnv,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=22)
     assert resumed.returncode==0 and 'Full refresh: Done' in resumed.stdout.decode(errors='replace'),'derived generation did not resume'
     assert server.details==details,'local-index resume repeated detail HTTP'
     assert head.read_bytes()!=committed,'completed generation pointer not published'
     checkBrowser()
     print('PASS x3: interrupted staging preserves the old catalog; local-index resume makes zero detail requests')
     # The published W9/1 firmware queued ten-row page numbers. Do not
     # reinterpret page 2 as rows 101..200 after this upgrade.
     import shutil
     walk=folder/'walk';shutil.rmtree(walk);walk.mkdir()
     query='sort=recently_added'
     lane0='0\t1\t\n2\t1\t'+query+'\n'
     lane1=''.join('2\t'+str(page)+'\t'+query+'\n' for page in range(2,22))
     lane2=''.join('3\t1\t'+str(book)+'\n' for book in range(1,11))
     for lane,body in enumerate((lane0,lane1,lane2)):(walk/(str(lane)+'.q')).write_text(body)
     (folder/'small-v3').unlink(missing_ok=True)
     (folder/'small.state').write_text('W9 1\n'+str(len(lane0))+' 0 0 2 0 0 201 0 0 223\n')
     (folder/'mirror.request').write_text('1\n');server.pages.clear();details=server.details
     resumed=subprocess.run([str(program.resolve())],cwd=d,env=warmEnv,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=22)
     assert resumed.returncode==0 and 'Full refresh: Done' in resumed.stdout.decode(errors='replace'),'installed ten-row checkpoint did not resume'
     assert server.details-details==201,'ten-row checkpoint skipped detail IDs'
     assert server.pages and all(size==10 for _,size in server.pages),'legacy page numbers were widened'
     print('PASS x3: installed ten-row W9/1 queue resumes every detail without widening saved page numbers')
     print('PASS x3: production legacy migration, warm-region reuse and cached list/detail UI with zero HTTP')
   if mode=='once':assert text.count('one clean-heap restart pending')==1 and text.count('pending flag consumed before reserve/run')==1,'fallback did not resume once'
   else:assert 'one clean-heap restart pending' not in text,'normal path restarted'
   print('PASS '+profile+': '+mode+' reserve; connected largest='+str(block)+'; paged SD catalog completes')

  server.shutdown()

if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser(__doc__);p.add_argument('program',type=Path);p.add_argument('--profile',choices=['x3','x4-pro'],required=True);p.add_argument('--captures',type=Path);args=p.parse_args()
 for block in (2048,2292,7156):run(args.program,args.profile,block)
 run(args.program,args.profile,2292,'once')
 run(args.program,args.profile,2292,'always',args.captures)
 for action in ('abort-back','abort-cancel'):run(args.program,args.profile,2292,action)
