#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile the boot policy against the SDK allocator preference seam.

This is a controlled low-internal-memory fixture, not a full heap prediction.
The 2,312-byte software-copy size comes from the numeric allocation trace.
Explicit INTERNAL/DMA requests must remain internal on PSRAM boards.
"""
import os,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[2]
startup=Path(sys.argv[1]) if len(sys.argv)>1 else root/'xteink/tailnet/shim/Tailnet.cpp'
s=startup.read_text();boot=s[s.index('extern "C" void initVariant() {'):]
active='tailnet_default_memory_init();' in boot.split('s_queue =',1)[0]
with tempfile.TemporaryDirectory() as tmp:
 d=Path(tmp)
 (d/'esp_heap_caps.h').write_text("""
#pragma once
#include <cstddef>
#define MALLOC_CAP_SPIRAM 1
#define MALLOC_CAP_8BIT 2
#define MALLOC_CAP_INTERNAL 4
#define MALLOC_CAP_DMA 8
size_t heap_caps_get_total_size(unsigned);
void heap_caps_malloc_extmem_enable(size_t);
""")
 program=r'''
#include <cassert>
#include <cstdio>
#include "TailnetDefaultMemory.h"
size_t limit=4096,total=8*1024*1024,internal=60000,external=total;
size_t heap_caps_get_total_size(unsigned){return total;}
void heap_caps_malloc_extmem_enable(size_t n){limit=n;}
void request(size_t n,unsigned caps=0){
 // SDK seam: explicit DMA/INTERNAL never follows the default preference.
 if((caps&(MALLOC_CAP_DMA|MALLOC_CAP_INTERNAL))||!total||n<=limit){assert(internal>=n);internal-=n;}
 else {assert(external>=n);external-=n;}
}
int main(){
 BOOT
 // Sixteen concurrent CPU-owned Wi-Fi copies, static TX DMA and bounded
 // crypto DMA. Retain the control and catalog working reserve throughout.
 for(unsigned i=0;i<16;++i)request(2312);
 request(4*1600,MALLOC_CAP_INTERNAL|MALLOC_CAP_DMA);
 request(2*1600,MALLOC_CAP_INTERNAL|MALLOC_CAP_DMA);
#if defined(BOARD_HAS_PSRAM)
 assert(internal>=32768);
 assert(limit==512&&external==total-16*2312);
 printf("PASS controlled low-heap allocator seam: internal=%zu external software=%zu B\n",internal,total-external);
 total=0;limit=4096;tailnet_default_memory_init();assert(limit==4096);
#else
 assert(limit==4096&&external==total);
#endif
}
'''.replace('BOOT','tailnet_default_memory_init();' if active else '/* prior boot had no preference override */')
 for psram in (False,True):
  (d/'test.cpp').write_text(program)
  args=[os.environ.get('CXX','c++'),'-std=c++17','-I'+str(d),'-I'+str(root/'xteink/tailnet/shim')]
  if psram:args+=['-DBOARD_HAS_PSRAM=1']
  subprocess.run(args+[str(d/'test.cpp'),'-o',str(d/'test')],check=True)
  subprocess.run([str(d/'test')],check=True)
