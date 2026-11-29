// SPDX-License-Identifier: MIT
#include <esp_heap_caps.h>
#include <orbify_sim_alloc.h>
#include <new>
#include <cstdio>
namespace {
void* allocate(size_t bytes){
  if(orbify_sim_alloc::inside || !orbify_sim_alloc::active.load())return std::malloc(bytes?bytes:1);
  orbify_sim_alloc::Scope guard;
  void* p=simulator_heap::allocateDefaultMalloc(bytes?bytes:1,alignof(std::max_align_t));
  if(!p){std::fprintf(stderr,"SIMRESOURCE allocation denied bytes=%zu\n",bytes);std::abort();}
  return p;
}
void release(void* p){
  if(!p)return;
  if(orbify_sim_alloc::inside || !orbify_sim_alloc::active.load()){std::free(p);return;}
  orbify_sim_alloc::Scope guard;simulator_heap::release(p);
}
}
void* operator new(size_t n){return allocate(n);}
void* operator new[](size_t n){return allocate(n);}
void operator delete(void* p) noexcept {release(p);}
void operator delete[](void* p) noexcept {release(p);}
void operator delete(void* p,size_t) noexcept {release(p);}
void operator delete[](void* p,size_t) noexcept {release(p);}
