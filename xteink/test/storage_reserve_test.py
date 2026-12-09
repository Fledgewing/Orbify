#!/usr/bin/env python3
"""Actual preflight and prepaid cleanup guards at recorded residual heap."""
from pathlib import Path
import os,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[2]
s=(Path(sys.argv[1]) if len(sys.argv)>1 else root/'xteink/orbify/HeapFloor.cpp').read_text()
a=s.index('bool roomForStorage(');b=s.index('bool roomForBulk()',a);storage=s[a:b]
a=s.index('bool bulkTransferReady()');b=s.index('bool roomForRequest',a);transfer=s[a:b]
initial='roomForStorage(true)' if 'bool initial' in storage else 'roomForStorage()'
cleanup='roomForStorage(false)' if 'bool initial' in storage else 'roomForStorage()'
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory);(d/'test.cpp').write_text('''
#include <cassert>
#include <cstdio>
#include "HeapBudget.h"
#define CROSSINK_TAILNET_TLS_PSRAM 1
#define LOG_INF(...) ((void)0)
constexpr unsigned INTERNAL_CAPS=0;
unsigned freeBytes=5552,blockBytes=2292;bool blocked=false,reserved=true;
unsigned heap_caps_get_free_size(unsigned){return freeBytes;}
unsigned heap_caps_get_largest_free_block(unsigned){return blockBytes;}
namespace OrbifyRefreshAdmission {bool ready(){return reserved;}}
void noteBulkMemoryFailure(const char* = nullptr){blocked=true;}
bool bulkTransferReady();
'''+storage+transfer+'''
int main(){
 assert(!INITIAL);blocked=false;assert(CLEANUP&&!blocked);
 reserved=false;assert(!CLEANUP);reserved=true;
 freeBytes=3500;blocked=false;assert(!CLEANUP&&blocked);
 freeBytes=23468;blockBytes=9716;assert(!INITIAL); // actual failure: PSRAM cannot replace the internal radio reserve
 freeBytes=32768;blockBytes=16384;blocked=false;assert(INITIAL&&!blocked);
 blockBytes=1024;assert(!INITIAL&&!CLEANUP);
 puts("PASS storage reserve: strict S3 32/16 KiB preflight; recorded 23468/9716 rejected; prepaid cleanup retained");
}
'''.replace('INITIAL',initial).replace('CLEANUP',cleanup))
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-I'+str(root/'xteink/orbify/core'),str(d/'test.cpp'),'-o',str(d/'test')],check=True)
 subprocess.run([str(d/'test')],check=True)
