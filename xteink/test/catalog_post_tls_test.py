#!/usr/bin/env python3
"""Real HTTPS SDK/catalog at the recorded post-handshake internal fragmentation."""
import hashlib,os,secrets,socket,ssl,subprocess,sys,tempfile,threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'e2e'))
from sim import SdCard,SILENT_REBOOT_MAGIC
from catalog_stall_test import Server,Handler
program=Path(sys.argv[1]).resolve()
for floor in (7924,5552,3500):
 with tempfile.TemporaryDirectory() as directory:
  d=Path(directory);key=d/'tls.key';cert=d/'tls.pem'
  subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
  with Server(('localhost',0),Handler) as server:
   server.pages=[];server.failed=False
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key)
   server.socket=context.wrap_socket(server.socket,server_side=True)
   threading.Thread(target=server.serve_forever,daemon=True).start()
   user=secrets.token_hex(16);password=secrets.token_hex(16)
   url='https://'+socket.gethostbyname('localhost')+':'+str(server.server_address[1])
   card=SdCard(d,url,{'username':user,'password':password});folder=card.crosspoint/'orbify';folder.mkdir();(folder/'mirror.request').write_text('1\n')
   env=dict(os.environ,SDL_VIDEODRIVER='dummy',SDL_RENDER_DRIVER='software',CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC),CROSSPOINT_SIM_SILENT_REBOOT_TARGET='36',CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD='0',ORBIFY_SIM_PROFILE_BUDGET='x4-pro',CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD='4096',CROSSINK_SIMULATOR_PSRAM_TOTAL='8388608',CROSSINK_SIMULATOR_PSRAM_FREE='7554224',CROSSINK_SIMULATOR_PSRAM_LARGEST='7380444',ORBIFY_SIM_HEAP='w0:16936/7156',ORBIFY_SIM_CONNECTED_LOAD='measured',ORBIFY_SIM_POST_TLS_HEAP=str(floor)+'/2292',CROSSPOINT_SIM_INPUT_SCRIPT='14000:QUIT' if floor>=4096 else '36000:QUIT')
   proc=subprocess.run([str(program)],cwd=d,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=22 if floor>=4096 else 44)
   text=proc.stdout.decode(errors='replace');server.shutdown()
   assert proc.returncode==0 and (floor==3500 or not server.failed),'simulator failed; code='+str(proc.returncode)+'; memory pause='+str('Paused: not enough working memory' in text)+'; raw output suppressed'
   assert 'SIMNETWORK post TLS free='+str(floor)+' largest=2292' in text,'post-TLS fragmentation was not exercised'
   assert user not in text and password not in text and hashlib.md5(password.encode()).hexdigest() not in text and url not in text,'private data reached diagnostics'
   assert 'deviceId=' not in text and 'x-auth-' not in text,'authentication metadata reached diagnostics'
   if floor>=4096:
    assert len(server.pages)>=2,'recorded post-TLS heap aborted the first page'
    assert 'Full refresh progress: 10%' in text,'manifest did not advance'
    assert "Can't reach your server" not in text,'memory was reported as a connection failure'
    print('PASS HTTPS SDK: pre-TLS 16936/7156, post-TLS '+str(floor)+'/2292, 200-row page advances')
   else:
    assert len(server.pages)<=1,'memory failure retried'
    assert 'Paused: not enough working memory' in text,'memory failure lacks its own status'
    assert "Can't reach your server" not in text,'memory failure reported as unreachable'
    print('PASS exhausted memory: explicit memory pause, no retry, no unreachable wording')
