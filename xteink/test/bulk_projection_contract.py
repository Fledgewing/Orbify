#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Keep the section projection in sync with the reader's real JSON filter."""
import json,re,sys
from pathlib import Path
root=Path(__file__).resolve().parents[2]
client=(Path(sys.argv[1])/'src/network/BookOrbitCatalogClient.cpp').read_text()
body=client.split('bool BookOrbitCatalogClient::fetchSectionEntries(',1)[1].split('std::string BookOrbitCatalogClient::bookDetailPath',1)[0]
reader=json.loads(re.search(r'R"\((\{.*?\})\)"',body,re.S)[1])
source=(root/'xteink/orbify/core/BulkProjection.h').read_text()
projections=[json.loads(s) for s in re.findall(r'R"\((\{.*?\})\)"',source,re.S)]
section=next(p for p in projections if 'count' in p.get('items',[{}])[0])
def covers(wanted,saved):
 if wanted is True:assert saved is True
 elif isinstance(wanted,list):assert isinstance(saved,list);covers(wanted[0],saved[0])
 else:
  for key,value in wanted.items():assert key in saved;covers(value,saved[key])
covers(reader,section)
assert section['items'][0]['readingCount'] and section['items'][0]['finishedCount']
assert 'books' not in section['items'][0]
print('PASS section projection retains every field the real reader requests and both local count filters')
