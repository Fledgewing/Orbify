#include <esp_heap_caps.h>
#include <orbify_sim_alloc.h>
#include <orbify_sim_wifi.h>
#include <cassert>
#include <cstdio>
int main(){
  orbify_sim_wifi::began();orbify_sim_alloc::start();
  const auto initial=heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
  const bool psram=heap_caps_get_total_size(MALLOC_CAP_SPIRAM)>0;
  const bool connected=std::getenv("ORBIFY_SIM_CONNECTED_LOAD");
  assert(initial==(psram?(connected?16936:21504):53248));
  assert(!heap_caps_malloc(psram?(connected?7500:11000):49000,MALLOC_CAP_INTERNAL));
  auto* cpp=new char[4096];
  assert(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)==initial-4096);
  delete[] cpp;
  assert(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)==initial);
  void* p=heap_caps_malloc(6000,MALLOC_CAP_INTERNAL);assert(p);
  assert(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)==initial-6000);
  void* extra=heap_caps_malloc(131072,MALLOC_CAP_SPIRAM);
  assert(bool(extra)==psram);heap_caps_free(extra);
  heap_caps_free(p);assert(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)==initial);
  std::printf("budget enforced: internal=%zu psram=%d\n",initial,psram);
}
