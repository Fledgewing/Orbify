#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Seed an isolated tools/e2e server with the anonymized 10,020-book shape.

No account data or request targets are printed. Setup uses the existing seed
administration API; firmware acceptance calls only the existing plugin API.
Use a separate state directory and Docker project. Leave the process running
for its fault proxy; remove the disposable Compose project when finished.
"""
from pathlib import Path
import argparse,fcntl,gzip,re,tempfile
import concurrent.futures,collections,importlib.util,io,json,os,random,socket,struct,subprocess,sys,time,zipfile,xml.etree.ElementTree as ET
os.umask(0o077)
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--state',type=Path,required=True)
parser.add_argument('--project',default='booksync-refresh-shape')
args=parser.parse_args()
if not re.fullmatch(r"booksync-refresh-shape(?:-[a-z0-9-]+)?",args.project):raise SystemExit("use a disposable booksync-refresh-shape project")
repo=Path(__file__).resolve().parents[2];state=args.state.resolve()
if (state/'ready').exists():raise SystemExit('refusing an already seeded state')
state.mkdir(parents=True,exist_ok=True)
os.environ['ORBIFY_E2E_STATE']=str(state)
sys.path.insert(0,str(repo/'tools/e2e'));import kit

def available_port():
 with socket.socket() as sock:sock.bind((socket.gethostbyname('localhost'),0));return sock.getsockname()[1]
project_lock=(Path(tempfile.gettempdir())/(args.project+'.lock')).open('a')
try:fcntl.flock(project_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError:raise SystemExit('another synthetic project owner is active')
ports_path=state/'ports.json';project_owner=state/'compose-project'
resuming=ports_path.exists() and project_owner.exists() and project_owner.read_text()==args.project
ports=json.loads(ports_path.read_text()) if ports_path.exists() else {'app':available_port(),'proxy':available_port()}
while ports['proxy']==ports['app']:ports['proxy']=available_port()
ports_path.write_text(json.dumps(ports));server='http://localhost:'+str(ports['app'])
kit.ENV['APP_PORT']=str(ports['app']);kit.ENV['BOFAULT_PORT']=str(ports['proxy']);kit.SERVER=server
shape=json.loads(gzip.decompress((repo/'xteink/test/fixtures/refresh-shape.json.gz').read_bytes()));spec=json.loads(kit.SPEC.read_text());spec.update(chapters=1,paragraphs_per_chapter=1)
phase='bootstrap'
def label(prefix,number,length):
 rng=random.Random(prefix+str(number));first=prefix+str(number).zfill(5)
 return first+''.join(rng.choice('abcdefghijklmnopqrstuvwxyz') for _ in range(max(0,min(500,length)-len(first))))
authors=[label('A',n,x['bytes']) for n,x in enumerate(shape['authors'])]
series=[label('S',n,x['bytes']) for n,x in enumerate(shape['series'])]

def content(book,format,variant):
 if format=='epub':
  data=kit.epub_bytes(book,spec);source=zipfile.ZipFile(io.BytesIO(data));out=io.BytesIO()
  with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as dest:
   for item in source.infolist():
    payload=source.read(item.filename)
    if item.filename.endswith('.opf'):
     root=ET.fromstring(payload);meta=root.find('{http://www.idpf.org/2007/opf}metadata')
     for element in list(meta):
      if element.tag=='{http://purl.org/dc/elements/1.1/}creator':meta.remove(element)
     for author in book['authors']:ET.SubElement(meta,'{http://purl.org/dc/elements/1.1/}creator').text=author
     ET.SubElement(meta,'{http://purl.org/dc/elements/1.1/}identifier').text='synthetic-variant-'+str(variant)
     payload=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    dest.writestr(item,payload)
  return out.getvalue()
 if format=='cbz':
  root=ET.Element('ComicInfo');ET.SubElement(root,'Title').text=book['title'];ET.SubElement(root,'Writer').text=', '.join(book['authors'])
  if book['series']:ET.SubElement(root,'Series').text=book['series'];ET.SubElement(root,'Number').text=str(book['index'])
  out=io.BytesIO()
  with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as dest:
   dest.writestr('ComicInfo.xml',ET.tostring(root,encoding='utf-8',xml_declaration=True));dest.writestr('001.png',kit._png(1,1,book['number']%255))
  return out.getvalue()
 # Full refresh consumes metadata only. These isolated fixtures retain the
 # existing validator's signatures; rare fallback metadata is set through its
 # existing administrative metadata API after ingestion.
 suffix=(book['title']+' synthetic '+str(variant)).encode()
 if format in ('mobi','azw3'):return bytes(60)+b'BOOKMOBI'+bytes(100)+suffix
 if format=='cbr':return b'Rar!\x1a\x07\x00'+suffix
 if format=='mp3':return b'ID3'+bytes(64)+suffix
 if format=='m4b':return struct.pack('>I',24)+b'ftypM4B '+bytes(16)+suffix
 raise RuntimeError('unsupported synthetic format')

def upload(admin,path,route):
 boundary='booksync-shape-'+str(time.time_ns());data=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()+path.read_bytes()+f'\r\n--{boundary}--\r\n'.encode()
 return admin.call('POST',route,data=data,ok=(200,201,409),headers={'Content-Type':'multipart/form-data; boundary='+boundary,'Connection':'close'})

def main():
 global phase
 if not resuming:
  existing=subprocess.run(['docker','ps','-a','--filter','label=com.docker.compose.project='+args.project,'--format','{{.ID}}'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True)
  if existing.stdout.strip():raise RuntimeError('existing disposable project has another state directory')
 project_owner.write_text(args.project)
 env=dict(os.environ,APP_PORT=str(ports['app']))
 subprocess.run(['docker','compose','-p',args.project,'--env-file',str(repo/'tools/e2e/e2e.env'),'-f',str(repo/'tools/e2e/compose.yml'),'up','-d','--wait'],cwd=repo,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
 admin=kit.Admin(base=server);admin.wait_healthy();admin.sign_in()
 credentials={'username':kit.ENV['E2E_KOSYNC_USER'],'password':kit.ENV['E2E_KOSYNC_PASSWORD']}
 status,_=kit.request('POST',server+'/api/v1/koreader/credentials',{'Accept':'application/json','Authorization':'Bearer '+admin.token},credentials)
 if status not in (200,201):admin.call('PATCH','/koreader/credentials',credentials)
 libraries=admin.call('GET','/libraries')
 if not libraries:admin.call('POST','/libraries',{'name':'Synthetic shape','icon':'book','folders':['/data/library']});libraries=admin.call('GET','/libraries')
 library=int(libraries[0]['id']);known={b.get('title') for b in admin.books()};folder=state/'library';folder.mkdir(exist_ok=True)
 phase='generate';books=[]
 for n,row in enumerate(shape['books'],1):
  names=[authors[a] for a in row['authors']];book={'number':n,'title':label('B',n,row['titleBytes']),'authors':names,'author':names[0] if names else '', 'series':series[row['series']] if 'series' in row else None,'index':row.get('seriesIndex',1),'cover':False,'uuid':'urn:uuid:00000000-0000-4000-8000-'+str(n).zfill(12)}
  formats=[f['format'] for f in row['files']];primary='epub' if 'epub' in formats else formats[0]
  book['format']=primary;book['path']=folder/(book['title']+'.'+primary);book['path'].write_bytes(content(book,primary,0));remaining=formats.copy();remaining.remove(primary);book['extra']=remaining;books.append(book)
 print('Generated isolated shape:',len(books),'books,',len(authors),'authors,',len(series),'series',flush=True)
 phase='upload';done=0
 def one(book):
  if book['title'] not in known:
   try:upload(admin,book['path'],f'/libraries/{library}/upload')
   except BaseException as error:
    line=getattr(error,'line','')
    diagnostic={'syntheticOrdinal':book['number'],'format':book['format'],'type':type(error).__name__,'statusLineBytes':len(line),'statusPrefix':bool(str(line).startswith('HTTP/')),'chunkTerminator':str(line).strip()=='0'}
    (state/'upload-failure-numeric.json').write_text(json.dumps(diagnostic));raise
 with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
  for _ in pool.map(one,books):
   done+=1
   if done%1000==0:print('Processed seed books:',done,flush=True)
 phase='metadata';records=admin.books();by_title={b.get('title'):b for b in records}
 assert len(records)==len(books) and all(b['title'] in by_title for b in books)
 # Validate and repair extraction differences using ordinary seed APIs only.
 for book in books:
  record=by_title[book['title']]
  if book['format'] not in ('epub','cbz'):
   admin.call('PATCH',f"/books/{record['id']}/metadata",{'title':book['title'],'authors':book['authors'],'seriesName':book['series'],'seriesIndex':str(book['index']) if book['series'] else None})
 phase='additional files'
 for book in books:
  for variant,format in enumerate(book['extra'],1):
   path=folder/(book['title']+'-variant'+str(variant)+'.'+format);path.write_bytes(content(book,format,variant));upload(admin,path,f"/books/{by_title[book['title']]['id']}/files")
 phase='verify';device=kit.Device(base=server);cursor='';counts=collections.Counter();author_set=set();series_set=set();total=0
 while True:
  from urllib.parse import quote
  response=device.call('GET','/plugin/catalog/manifest?size=200'+('&cursor='+quote(cursor,safe='') if cursor else ''))
  for row in response['items']:
   total+=1;author_set.update(row.get('authors',[]))
   if row.get('seriesName'):series_set.add(row['seriesName'])
   counts.update(f['format'] for f in row.get('files',[]))
  if not response.get('hasNext'):break
  cursor=response['nextCursor']
 summary={'books':total,'authors':len(author_set),'series':len(series_set),'formats':dict(counts)}
 (state/'numeric-summary.json').write_text(json.dumps(summary,indent=2));print('Seeded shape:',summary,flush=True)
 assert total==10020 and len(author_set)==len(authors) and len(series_set)==len(series)
 import bofault
 proxy=bofault.serve(ports['proxy'],server,log=None)
 (state/'ready').write_text('synthetic only\n');print('Isolated synthetic shape server ready',flush=True)
 while True:time.sleep(30)
try:main()
except BaseException as error:
 if isinstance(error,KeyboardInterrupt):raise SystemExit(0)
 print('Shape seed failed in phase:',phase,'type:',type(error).__name__,'status:',getattr(error,'status',None),flush=True)
 raise SystemExit(1)
