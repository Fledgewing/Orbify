#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Audit the exported numeric graph: no titles, paths, identities or origin values."""
import collections,gzip,json
from pathlib import Path
root=Path(__file__).resolve().parents[2]
shape=json.loads(gzip.decompress((root/'xteink/test/fixtures/refresh-shape.json.gz').read_bytes()))
allowed={'epub','m4b','cbz','azw3','mobi','mp3','cbr'}
def audit(value):
 if isinstance(value,str):assert value in allowed,'non-format string in numeric shape'
 elif isinstance(value,list):
  for item in value:audit(item)
 elif isinstance(value,dict):
  assert set(value)<={'books','authors','series','pages','manifestBytes','bytes','titleBytes','jsonBytes','seriesIndex','files','format','devicePathBytes','sizeBytes'},'unexpected graph field'
  for item in value.values():audit(item)
 else:assert isinstance(value,(int,float)), 'unexpected scalar'
audit(shape)
assert len(shape['books'])==10020 and len(shape['authors'])==2725 and len(shape['series'])==1482
authors=collections.Counter();series=collections.Counter();formats=collections.Counter()
for book in shape['books']:
 assert set(book)<=set(['titleBytes','jsonBytes','authors','series','seriesIndex','files'])
 assert isinstance(book['titleBytes'],int) and 0<=book['titleBytes']<10000
 for author in book['authors']:assert 0<=author<len(shape['authors']);authors[author]+=1
 if 'series' in book:assert 0<=book['series']<len(shape['series']);series[book['series']]+=1
 for file in book['files']:
  assert set(file)=={'format','devicePathBytes','sizeBytes'};formats[file['format']]+=1
assert all(authors[n]==row['books'] for n,row in enumerate(shape['authors']))
assert all(series[n]==row['books'] for n,row in enumerate(shape['series']))
assert formats==dict(epub=5135,m4b=72,cbz=4893,azw3=28,mobi=4,mp3=1,cbr=1)
print('PASS anonymized refresh shape: 10,020 books, 2,725 authors, 1,482 primary series; numeric graph and format labels only')
