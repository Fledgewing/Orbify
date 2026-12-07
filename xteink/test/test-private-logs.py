#!/usr/bin/env python3
"""Audit diagnostic sinks in owned code and the applied overlay, never secret data."""
import re,sys
from pathlib import Path
root=Path(__file__).resolve().parents[2]
CALL=re.compile(r'\b(?:LOG_[A-Z]+|TLOG[IEWD]|tailnet_log_emit|Serial\.(?:printf|print|println)|logSerial\.(?:printf|print|println))\s*\(')
def calls(source):
 for match in CALL.finditer(source):
  pos=match.end();depth=1;quote=None;escape=False
  while pos<len(source) and depth:
   c=source[pos]
   if quote:
    if escape:escape=False
    elif c=='\\':escape=True
    elif c==quote:quote=None
   elif c in '\"\'':quote=c
   elif c=='(':depth+=1
   elif c==')':depth-=1
   pos+=1
  yield match.start(),source[match.end():pos-1]
def bad(call):
 # Arguments only; safe fixed diagnostic words may discuss sign-in and keys.
 args=re.sub(r'"(?:\\.|[^"\\])*"', '""',call)
 args=re.sub(r'orbify::logging::endpoint\([^)]*\)','safeEndpoint',args)
 return bool(re.search(r'\b(?:\w*url\w*|\w*username\w*|\w*userkey\w*|\w*password\w*|\w*device_?id\w*|\w*auth_?key\w*|s_provision|\w*provision\w*|user|host|\w*hostname\w*|nodename)\b',args,re.I))
assert bad('"failure %s", url.c_str()')
assert bad('"failure %s", username.c_str()')
assert bad('"failure %s", user.c_str()')
assert bad('"key %s", cfg.auth_key')
assert bad('"key %s", s_provision.auth')
assert bad('"key %u", strlen(cfg.auth_key)')
assert bad('"failure %s", host')
assert bad('"failure %s", UrlUtils::forLog(currentUrl).c_str()')
assert not bad('"failure %s", orbify::logging::endpoint(url)')
paths=[]
for base in [root/'xteink/orbify',root/'xteink/tailnet/shim',root/'xteink/tailnet/ui']:
 paths.extend(p for p in base.rglob('*') if p.suffix in ('.cpp','.h','.c','.inc'))
if len(sys.argv)>1:
 checkout=Path(sys.argv[1]);paths.extend(p for base in [checkout/'src',checkout/'lib',checkout/'freeink-sdk/libs/network/SecureNet'] for p in base.rglob('*') if p.suffix in ('.cpp','.h','.c','.inc'))
errors=[];count=0
if len(sys.argv)>1:
 for p in (Path(sys.argv[1])/'src/activities').rglob('*.cpp'):
  assert 'GUI.drawPhysicalButtonHints(' not in p.read_text(),'touch footer bypass at '+str(p)
for path in paths:
 source=path.read_text()
 for offset,call in calls(source):
  count+=1
  if bad(call):errors.append(str(path)+':'+str(source.count('\n',0,offset)+1))
assert not errors,'private diagnostic arguments at '+', '.join(errors)
print(f'private diagnostics: {count} log/Serial calls audited; secret argument mutations rejected')
