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

extern "C" __attribute__((weak)) bool booksync_sim_tls_reserve(){return true;}
extern "C" void orbify_sim_post_tls_heap(){
  if(!booksync_sim_tls_reserve()){std::fprintf(stderr,"SIMRESOURCE early TLS reserve exhausted\n");std::abort();}
  if(const char* spec=std::getenv("ORBIFY_SIM_POST_TLS_HEAP")){
    size_t free=0,block=0;if(std::sscanf(spec,"%zu/%zu",&free,&block)!=2)return;
    orbify_sim_alloc::Scope guard;
    orbify_sim_heap::phaseUsed.store(simulator_heap::internal.total-simulator_heap::internal.free);
    orbify_sim_heap::phaseFree.store(free);orbify_sim_heap::networkBlock.store(block);
    std::fprintf(stderr,"SIMNETWORK post TLS free=%zu largest=%zu\n",free,block);
  }
}
