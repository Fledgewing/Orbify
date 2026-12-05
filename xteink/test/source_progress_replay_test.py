#!/usr/bin/env python3
"""Measured source-work timing replay; the complete CI image is authoritative.

CI1066 recorded a 62.847 s gap at the read-state boundary. First hydration of
5013 rows took about 61 guest s; rank pages cost about 1.06 s/100 rows, while
persisted read-state rereads cost about 1.4 s. Exercise both classes rather than
assuming all already-hydrated rows cost the same. Only numeric fixture data is
retained. No server contents or identifiers are used.
"""
from pathlib import Path
import re,sys
root=Path(__file__).resolve().parents[2]
source=Path(sys.argv[1])if len(sys.argv)>1 else root/'xteink/orbify/core/BulkCatalog.cpp'
s=source.read_text()
total_weight=int(re.search(r'sourceWorkTotal=(\d+)\*ids.size\(\)',s)[1])
m=re.search(r'sourceWorkTotal=\d+\*ids.size\(\)\+(?:(\d+)\*)?sourceMemberships;',s)
base=int(m[1]or 1)
state_extra=1 if 'key.compare(0,7,"status:")'in s else 0
m=re.search(r'sourceWorkDone=(?:(\d+)\*)?hydratedIds.size\(\)',s)
hydration_extra=int(m[1]or 1)
m=re.search(r'tick\((\d+)\+std::min<uint64_t>\(\d+,sourceWorkDone\*(\d+)',s)
start,span=map(int,m.groups())
assert total_weight==15*base+hydration_extra+state_extra
n=10020;total=total_weight*n+base*2*n;done=0;elapsed=last=0.;shown=start;gap=0.
def page(rows,new,cost,state=False):
 global done,elapsed,last,shown,gap
 done+=base*rows+hydration_extra*new+(state_extra*rows if state else 0);elapsed+=cost
 percent=start+min(span-1,done*span//total)
 if percent>shown:gap=max(gap,elapsed-last);last=elapsed;shown=percent
# Three disjoint library scopes perform first hydration. One additional
# catalog of memberships, fourteen ranks and disjoint states complete the plan.
for count in (5013,4800,207):
 for at in range(0,count,100):page(min(100,count-at),min(100,count-at),1.3)
for _ in range(15):
 for at in range(0,n,100):page(min(100,n-at),0,1.06)
for at in range(0,n,100):page(min(100,n-at),0,1.4,True)
assert done==total and shown==start+span-1
# Only completion advances the final source point; terminal success owns100%.
gap=max(gap,elapsed-last)
print(f'Source progress replay: rowUnits={base} hydrationExtra={hydration_extra} '
      f'stateExtra={state_extra} span={span} maxAdvanceGap={gap:.3f}s')
assert gap<=60, f'completed source work does not advance within60 seconds: {gap:.3f}'
print('Source progress replay PASS; full CI emulator gate remains required')
