#!/usr/bin/env python3
"""Compile the actual TLS allocation hook under internal/PSRAM exhaustion."""
from pathlib import Path
import os,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[2]
source=Path(sys.argv[1]) if len(sys.argv)>1 else root/'xteink/tailnet/shim/TailnetTlsMem.c'
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory)
 (d/'esp_heap_caps.h').write_text(r'''
#pragma once
#include <cstdlib>
#include <cstddef>
#define MALLOC_CAP_INTERNAL 1
#define MALLOC_CAP_8BIT 2
#define MALLOC_CAP_SPIRAM 4
extern size_t internal,external;
inline void* heap_caps_calloc(size_t n,size_t size,unsigned caps){
 if(size&&n>SIZE_MAX/size)return nullptr;
 auto& pool=(caps&MALLOC_CAP_SPIRAM)?external:internal;
 if(n*size>pool)return nullptr;pool-=n*size;return calloc(n,size);
}
inline void* heap_caps_calloc_prefer(size_t n,size_t s,unsigned,unsigned first,unsigned second){
 auto* p=heap_caps_calloc(n,s,first);return p?p:heap_caps_calloc(n,s,second);
}
''')
 (d/'test.cpp').write_text(r'''
#include <cstdint>
#include <cassert>
#include <cstdio>
#include "esp_heap_caps.h"
size_t internal=3500,external=8388608;
extern void* __wrap_esp_mbedtls_mem_calloc(size_t,size_t);
int main(){
 auto* p=__wrap_esp_mbedtls_mem_calloc(1,2048);assert(p&&internal==3500&&external==8388608-2048);free(p);
 external=0;p=__wrap_esp_mbedtls_mem_calloc(1,1024);assert(!p&&internal==3500);
 assert(!__wrap_esp_mbedtls_mem_calloc(SIZE_MAX,2));
 puts("PASS TLS: internal=3500 unchanged, 2048-byte allocation external; no internal fallback on PSRAM exhaustion");
}
''')
 cmd=[os.environ.get('CXX','c++'),'-std=c++17','-DBOARD_HAS_PSRAM','-include','cstdint','-I'+str(d),str(d/'test.cpp'),'-x','c++',str(source),'-o',str(d/'test')]
 subprocess.run(cmd,check=True);subprocess.run([str(d/'test')],check=True)
