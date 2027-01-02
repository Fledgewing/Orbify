#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Production C3 disk backend vs server ordering, membership and bucket oracles.

Synthetic account only. Firmware output and request targets are never printed.
"""
import json,os,secrets,socket,struct,subprocess,sys,tempfile,threading,time
from pathlib import Path
from urllib.parse import urlencode
from refresh_reservation_test import Handler,Server,SdCard,SILENT_REBOOT_MAGIC

SORTS=('recently_added','recently_read','recently_updated','title','author','series','published')
ROWS=[dict(id=n*32768+5,title=('Alpha ' if n%2 else 'Zulu ')+str(n%19),authors=['Name '+str(n%120),'Extra '+str(n%7)],seriesName='Series '+str(n%55+1),formats=['epub'] if n%2 else ['cbz'],addedAt='2026-01-%02dT00:00:00Z'%(1+n%28),updatedAt='2026-02-%02dT00:00:00Z'%(1+n%28)) for n in range(1,202)]
POSITIONS={row['id']:n for n,row in enumerate(ROWS)}
def membership(row):
 n=POSITIONS[row['id']]+1
 return {n%55+1,(n+1)%55+1} if n%9==0 else {n%55+1}
def status(row):return ('unread','reading','finished')[POSITIONS[row['id']]%3]
def ordered(q):
 smart=q.get('smartScopeId');scope=q.get('seriesId');name=q.get('series')
 if name and name.startswith('series:'):scope=name[7:];name=None
 if name:scope=name.removeprefix('Series ')
 chosen=[]
 for row in ROWS:
  n=POSITIONS[row['id']]
  if smart:
   match=n%2==int(smart)%2 # SmartScope ignores ordinary predicates, including EPUB.
  else:
   match=(not q.get('format') or q['format'] in row['formats']) and (not q.get('author') or q['author'] in row['authors']) and (not q.get('readStatus') or q['readStatus']==status(row)) and (scope is None or int(scope) in membership(row)) and (not q.get('libraryId') or n%2==int(q['libraryId'])%2) and (not q.get('collectionId') or n%3==int(q['collectionId'])%3)
  if q.get('q'):
   needle=q['q'].lower()
   match=match and any(needle in value.lower() for value in [row['title'],*row['authors']])
  if match:chosen.append(dict(row,seriesName='Series '+str(scope)) if scope is not None and not smart else row)
 sort=q.get('sort','recently_added');direction=q.get('order','desc' if sort.startswith('recently_') else 'asc')
 def key(row):
  n=POSITIONS[row['id']]
  # Hidden secondary keys, repeated primary keys and independent directions:
  # neither local title sorting nor reversing one direction can pass.
  primary={'title':row['title'],'author':row['authors'][0],'series':(n%7 if scope is not None else n%55),'published':n%11,'recently_added':n%28,'recently_read':n%23,'recently_updated':n%13}[sort]
  return (primary,n%17 if direction=='asc' else -(n%5),row['id'])
 chosen.sort(key=key,reverse=direction=='desc');return chosen

def buckets(rows,sort):
 result=[];last=None
 for at,row in enumerate(rows):
  letter=row['title'][0] if sort=='title' else row['authors'][0][0]
  if letter!=last:result.append(dict(key=letter,index=at));last=letter
 return result

def response(path,values):
 q={name:value[0] for name,value in values.items()}
 if path.endswith('/root'):return dict(sections=[dict(section=name,title=name) for name in ['all-books','authors','series','libraries','collections','smart-scopes']])
 if path.endswith('/counts'):return dict(books=len(ROWS),authors=127,series=55,libraries=2,collections=3,smartScopes=2)
 if '/sections/' in path:
  section=path.rsplit('/',1)[1];entries=[]
  if section=='authors':entries=[dict(id=name,title=name,count=sum(name in row['authors'] for row in ROWS)) for name in sorted({name for row in ROWS for name in row['authors']})]
  elif section=='series':entries=[dict(id='series:'+str(n),seriesId=n,title='Series '+str(n),count=sum(n in membership(row) for row in ROWS)) for n in range(1,56)]
  elif section in ['libraries','collections','smart-scopes']:entries=[dict(id=str(n),title=section+str(n),count=len(ROWS)) for n in range(1,4 if section=='collections' else 3)]
  page=int(q.get('page',1));size=int(q.get('size',10));return dict(items=entries[(page-1)*size:page*size],total=len(entries),size=size,page=page,hasNext=page*size<len(entries))
 if path.endswith('/books'):
  rows=ordered(q);page=int(q.get('page',1));size=int(q.get('size',10));result=dict(items=rows[(page-1)*size:page*size],total=len(rows),page=page,size=size)
  if q.get('buckets') and q.get('sort') in ('title','author'):result['buckets']=buckets(rows,q['sort'])
  return result
 if '/books/' in path:return dict(next(row for row in ROWS if row['id']==int(path.rsplit('/',1)[1])),files=[])
 return dict(items=[],sections=[],total=0,size=10)

def main(program):
 with Server(('localhost',0),Handler) as server,tempfile.TemporaryDirectory() as directory:
  server.response=response;server.requests=0;server.details=0;server.total=len(ROWS);server.pages=[]
  threading.Thread(target=server.serve_forever,daemon=True).start()
  user=secrets.token_hex(16);password=secrets.token_hex(16);url='http://'+socket.gethostbyname('localhost')+':'+str(server.server_address[1])
  card=SdCard(Path(directory),url,dict(username=user,password=password));folder=card.crosspoint/'orbify';folder.mkdir();(folder/'mirror.request').write_text('1\n')
  queries=[]
  facets=[{},dict(author='Name 1'),dict(author='Extra 2'),dict(seriesId='1'),dict(series='Series 2'),dict(series='series:3'),dict(libraryId='1'),dict(collectionId='2'),dict(smartScopeId='1',author='Name 1',readStatus='finished')]
  for sort in SORTS:
   for direction in ('asc','desc'):
    for facet in facets:
     for state in ('','reading','finished'):
      q=dict(facet,sort=sort,order=direction,format='epub',size=10,page=1)
      if state:q['readStatus']=state
      rows=ordered(q);expected=dict(query='/plugin/catalog/books?'+urlencode(q),total=len(rows),items=[{k:row[k] for k in ('id','title','authors','seriesName','addedAt')} for row in rows[:10]])
      if sort in ('title','author'):q['buckets']='true';expected['query']='/plugin/catalog/books?'+urlencode(q);expected['buckets']=buckets(rows,sort)
      queries.append(expected)
  # Offset, empty and later pages use the same rank and exact count.
  for offset in (10,99,200,201,400):
   q=dict(sort='title',order='asc',format='epub',size=10,page=1,offset=offset);rows=ordered(q)
   queries.append(dict(query='/plugin/catalog/books?'+urlencode(q),total=len(rows),items=[{k:row[k] for k in ('id','title','authors','seriesName','addedAt')} for row in rows[offset:offset+10]]))
  # Search uses the same production saved rows, including secondary authors,
  # mixed case, empty matches, offsets and combined membership filters.
  for term in ('alpha','eXtRa 2','name 11','missing title'):
   for offset in (0,10,200):
    for scope in ({},dict(author='Name 1')):
     q=dict(scope,sort='title',format='epub',size=10,page=1,offset=offset,q=term)
     rows=ordered(q)
     queries.append(dict(query='/plugin/catalog/books?'+urlencode(q),total=len(rows),items=[{k:row[k] for k in ('id','title','authors','seriesName','addedAt')} for row in rows[offset:offset+10]]))
  checks=Path(directory)/'checks.jsonl';checks.write_text(''.join(json.dumps(q,separators=(',',':'))+'\n' for q in queries))
  env=dict(os.environ,SDL_VIDEODRIVER='dummy',SDL_RENDER_DRIVER='software',CROSSPOINT_SIM_SILENT_REBOOT_MAGIC=str(SILENT_REBOOT_MAGIC),CROSSPOINT_SIM_SILENT_REBOOT_TARGET='36',CROSSPOINT_SIM_SILENT_REBOOT_PAYLOAD='0',ORBIFY_SIM_PROFILE_BUDGET='x3',CROSSINK_SIMULATOR_DEFAULT_PSRAM_THRESHOLD='4096',CROSSINK_SIMULATOR_PSRAM_TOTAL='0',ORBIFY_SIM_C3_PARKED='1',ORBIFY_SIM_QUIT_BULK_DONE='1',ORBIFY_SIM_SMALL_VERIFY=str(checks),CROSSPOINT_SIM_INPUT_SCRIPT='18000:QUIT')
  began=time.monotonic();proc=subprocess.run([str(program.resolve())],cwd=directory,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=25);elapsed=time.monotonic()-began;output=proc.stdout.decode(errors='replace')
  assert all(private not in output for private in (user,password,url)),'private diagnostic'
  assert proc.returncode==0 and 'Full refresh: Done' in output,'C3 oracle refresh failed; '+str([line for line in output.splitlines() if 'Small verification' in line or 'Small query' in line])
  assert 'Small verification passed cases='+str(len(queries)) in output,'query oracle was not exercised'
  generation=card.crosspoint/'orbify-small/a'
  # All keyed objects use bounded bucket directories and strict 8.3 names.
  for kind in generation.iterdir():
   if not kind.is_dir():continue
   assert len(list(kind.iterdir()))<=128
   for bucket in kind.iterdir():
    for record in bucket.iterdir():
     assert len(record.stem)==8 and len(record.suffix)==4 and len(record.name)==12,'long FAT filename returned'
  for prefix in ('n','a'):
   records=list((generation/prefix).glob('*/*'));assert len(records)==55,'series metadata missing'
   assert all(record.read_bytes()[:4]==b'BSR1' and struct.unpack_from('<I',record.read_bytes(),4)[0]==1 for record in records),'second series direction recommitted identical metadata'
  assert server.requests<500,'per-facet sort/status enumeration returned'
  assert elapsed<22,'host replay exceeded its work/time bound'
  server.shutdown();print('PASS C3 production disk views: '+str(len(queries))+' rank/filter/bucket oracles; '+str(server.requests)+' HTTP requests; '+format(elapsed,'.3f')+' host seconds')
if __name__=='__main__':main(Path(sys.argv[1]))
