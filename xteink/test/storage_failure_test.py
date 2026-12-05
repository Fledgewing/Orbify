#!/usr/bin/env python3
"""Compile the production failure mapping; keep the first specific storage cause."""
from pathlib import Path
import os,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[2]
s=(Path(sys.argv[1]) if len(sys.argv)>1 else root/'xteink/orbify/BulkCatalog.cpp').read_text()
line=next(x for x in s.splitlines() if 'if(!ok&&!cancelled()' in x and 'setStorageStop' in x)
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory);(d/'test.cpp').write_text('''#include <cassert>
#include <string>
#include <cstdio>
namespace orbify::mirror {enum class Stop {None,SdFull,Limit,Io};}
namespace OrbifyCache {auto reason=orbify::mirror::Stop::None;auto storageStop(){return reason;}void setStorageStop(orbify::mirror::Stop r){reason=r;}}
namespace OrbifyHeap {bool memory=false;bool bulkMemoryBlocked(){return memory;}}
bool stopped=false;bool cancelled(){return stopped;}
void map(bool ok,const std::string& error){struct {std::string error;}catalog{error};
'''+line+'''
}
int main(){using orbify::mirror::Stop;
 for(auto specific:{Stop::SdFull,Stop::Limit}){OrbifyCache::reason=specific;map(false,"SD write error");assert(OrbifyCache::reason==specific);}
 OrbifyCache::reason=Stop::None;map(false,"SD write error");assert(OrbifyCache::reason==Stop::Io);
 for(int mode=0;mode<3;++mode){OrbifyCache::reason=Stop::None;stopped=mode==0;OrbifyHeap::memory=mode==1;map(false,mode==2?"network":"failure");assert(OrbifyCache::reason==Stop::None);}
 puts("PASS storage failure mapping: specific full/limit reasons retained; unexplained IO classified; network/cancel/memory untouched");
}
''')
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17',str(d/'test.cpp'),'-o',str(d/'test')],check=True)
 subprocess.run([str(d/'test')],check=True)
