#!/usr/bin/env python3
"""Counted-work timing envelope calibrated to CI1064, not an emulator verdict.

The real run recorded a 63.768 s advancing-percent gap with completed requests.
A 5,013-row first hydration took about 61 guest seconds after buffered IO and
sharding; treating that work as eight times a rank row is now incorrect. Replay
20040 membership rows and fifteen complete catalog rank/state passes, at a
conservative 1.06 s per 100-row nonhydrating durable page. No server contents or
identifiers are recorded. Acceptance still requires the complete CI image gate.
"""
from pathlib import Path
import re,sys
root=Path(__file__).resolve().parents[2]
source=Path(sys.argv[1])if len(sys.argv)>1 else root/'xteink/orbify/core/BulkCatalog.cpp'
s=source.read_text()
total_weight=int(re.search(r'sourceWorkTotal=(\d+)\*ids.size\(\)\+sourceMemberships;',s)[1])
initial=int(re.search(r'sourceWorkDone=(\d+)\*hydratedIds.size\(\)',s)[1])
extra=int(re.search(r'sourceWorkDone\+=items.size\(\)\+(\d+)\*\(hydratedIds.size\(\)-hydratedBefore\)',s)[1])
assert initial==extra and total_weight==15+extra
n=10020;total=total_weight*n+2*n;done=0;elapsed=last=0.;shown=30;gap=0.
def page(rows,new,cost):
 global done,elapsed,last,shown,gap
 done+=rows+extra*new;elapsed+=cost
 percent=30+min(39,done*40//total)
 if percent>shown:gap=max(gap,elapsed-last);last=elapsed;shown=percent
# Three disjoint library scopes perform first hydration. A second catalog's
# memberships and all rank/state passes subsequently reuse their durable rows.
for count in (5013,4800,207):
 for at in range(0,count,100):
  rows=min(100,count-at);page(rows,rows,1.3*rows/100)
for _ in range(16):
 for at in range(0,n,100):
  rows=min(100,n-at);page(rows,0,1.06*rows/100)
assert done==total and shown==69
# Completion of source work owns 70%; terminal success alone owns 100%.
gap=max(gap,elapsed-last)
print(f'Source progress envelope: hydrationExtra={extra} maxAdvanceGap={gap:.3f}s')
assert gap<=60, f'completed source work does not advance within 60 seconds: {gap:.3f}'
print('Source progress envelope PASS; full CI emulator gate remains required')
