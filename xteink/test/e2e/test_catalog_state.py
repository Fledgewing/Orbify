#!/usr/bin/env python3
"""Smoke the read-only production oracle against legacy, journal and quarantine."""
import struct,sys,tempfile
from pathlib import Path
from types import SimpleNamespace
from catalog_state import CatalogState
up=Path(sys.argv[1]).resolve()
ctx=SimpleNamespace(sim=SimpleNamespace(program=up/'.pio/build/x4-pro-simulator/program'))
with tempfile.TemporaryDirectory() as directory:
 card=SimpleNamespace(crosspoint=Path(directory));root=card.crosspoint/'orbify-catalog'
 (root/'bulk/a').mkdir(parents=True);(root/'bulk/active').write_text('a');(root/'bulk/a/complete').write_text('1')
 state=CatalogState(ctx,card);assert state.generation()=='a' and state.complete()
 journal=root/'page-journal';(journal/'a').mkdir(parents=True)
 def segment(records):
  data=struct.pack('<II',0x42535031,len(records))
  for key,value in records:
   data+=struct.pack('<II',len(key),len(value) if value is not None else 0xffffffff)+key
   if value is not None:data+=value
  (journal/'a/0').write_bytes(data);(journal/'head').write_text('1 0')
 segment([(b'bulk/active',b'b')]);assert state.generation()=='b' and not state.complete()
 (root/'bulk/b').mkdir();(root/'bulk/b/complete').write_text('1');assert state.complete()
 segment([(b'bulk/',None),(b'bulk/active',b'b')]);assert state.generation()=='b' and not state.complete()
 segment([(b'bulk/',None),(b'bulk/active',b'b'),(b'bulk/b/complete',b'1')]);assert state.complete()
 (journal/'quarantine').write_text('1');assert state.generation()=='b'
 (journal/'quarantine').write_text('2');(journal/'a/0').write_bytes(b'corrupt')
 before={p.relative_to(root):p.read_bytes() for p in root.rglob('*') if p.is_file()}
 assert state.generation() is None and not state.complete()
 assert before=={p.relative_to(root):p.read_bytes() for p in root.rglob('*') if p.is_file()}
print('PASS catalog state oracle: production legacy fallback, journal precedence, tombstones and quarantine; no writes')
