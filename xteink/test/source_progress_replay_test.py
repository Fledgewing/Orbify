#!/usr/bin/env python3
"""Measured source-work timing replay; the complete CI image is authoritative.

CI1071 recorded a 62.159 s advancing gap during a global rank. Rank HTTP
median was 592 ms, p90 1202 ms and maximum 5556 ms; durable SD page completion
adds work beyond HTTP. Replay 1.45 s/100 rows and a 5.5 s first-page setup cost,
with hydration/state classes retained. These measured classes replace the old
1.06 s/rank assumption. No server contents or identifiers are retained.

CI1080 later recorded 60.950 s: this nominal component replay was not a
complete-run upper bound. Retained-buffer admission has a separate regression;
the unchanged progress weights still require the actual CI-image emulator gate.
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
n=10020
# Include the measured interval from Full's first0% marker to manifest HTTP,
# then 200-row pages with network+SD time. Leave startup margin, not just space
# for the steady-state source stream.
manifest_span=int(re.search(r'min<uint64_t>\(\d+,ids.size\(\)\*(\d+)/stats.stepTotal',s)[1])
clock=14.513;last_manifest=0.;manifest_gap=0.;manifest_shown=0
for saved in range(200,n+200,200):
 clock+=2.5
 percent=min(manifest_span-1,min(saved,n)*manifest_span//n)
 if percent>manifest_shown:manifest_gap=max(manifest_gap,clock-last_manifest);last_manifest=clock;manifest_shown=percent
manifest_gap=max(manifest_gap,clock-last_manifest)
print(f'Manifest progress replay: span={manifest_span} maxAdvanceGap={manifest_gap:.3f}s')
assert manifest_gap<=60
total=total_weight*n+base*2*n;done=0;elapsed=last=0.;shown=start;gap=0.
def page(rows,new,cost,state=False):
 global done,elapsed,last,shown,gap
 done+=base*rows+hydration_extra*new+(state_extra*rows if state else 0);elapsed+=cost
 percent=start+min(span-1,done*span//total)
 if percent>shown:gap=max(gap,elapsed-last);last=elapsed;shown=percent
# Three disjoint library scopes perform first hydration. One additional
# catalog of memberships, fourteen ranks and disjoint states complete the plan.
for count in (5013,4800,207):
 for at in range(0,count,100):page(min(100,count-at),min(100,count-at),1.4)
for _ in range(15):
 for at in range(0,n,100):page(min(100,n-at),0,1.45+(5.5 if at==0 else 0))
for at in range(0,n,100):page(min(100,n-at),0,1.45,True)
assert done==total and shown==start+span-1
# Only completion advances the final source point; terminal success owns100%.
gap=max(gap,elapsed-last)
print(f'Source progress replay: rowUnits={base} hydrationExtra={hydration_extra} '
      f'stateExtra={state_extra} span={span} maxAdvanceGap={gap:.3f}s')
assert gap<=60, f'completed source work does not advance within60 seconds: {gap:.3f}'
print('Source progress replay PASS; full CI emulator gate remains required')
