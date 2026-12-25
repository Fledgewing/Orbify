#!/usr/bin/env python3
"""Production admission and wolfSSL allocator callbacks, without device IO."""
import os,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[2]
up=Path(sys.argv[1])
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory)
 files={
 'CrossInkTailnetCuts.h':'#pragma once\n#define CROSSINK_TAILNET_TLS_ARENA 32768\n',
 'Arduino.h':'#pragma once\n#include <cstdint>\n#include <cstdlib>\nextern unsigned now;inline unsigned millis(){return now;}\n',
 'Logging.h':'#pragma once\n#define LOG_INF(...) ((void)sizeof(fakeLog(__VA_ARGS__)))\n#define LOG_ERR(...) ((void)sizeof(fakeLog(__VA_ARGS__)))\ninline int fakeLog(...){return 0;}\n',
 'freertos/FreeRTOS.h':'#pragma once\nusing TaskHandle_t=void*;\n',
 'freertos/task.h':'#pragma once\n#include "FreeRTOS.h"\nextern TaskHandle_t current;inline TaskHandle_t xTaskGetCurrentTaskHandle(){return current;}\n',
 'esp_heap_caps.h':'''#pragma once
#include <cstdlib>
#include <cstddef>
#define MALLOC_CAP_INTERNAL 1
#define MALLOC_CAP_8BIT 2
#define MALLOC_CAP_SPIRAM 4
extern bool fragmented;extern size_t live;
inline size_t heap_caps_get_free_size(unsigned){return 200000;}
inline size_t heap_caps_get_largest_free_block(unsigned){return 100000;}
inline void* heap_caps_malloc(size_t n,unsigned){if(fragmented&&n>2048)return nullptr;auto* p=malloc(n+sizeof(size_t));if(!p)return nullptr;*static_cast<size_t*>(p)=n;live+=n;return static_cast<size_t*>(p)+1;}
inline void heap_caps_free(void* p){if(p){auto* h=static_cast<size_t*>(p)-1;live-=*h;free(h);}}
''',
 'HalStorage.h':'''#pragma once
#include <map>
#include <string>
#include <cstring>
using std::size_t;
struct HalFile {std::string* data=nullptr;size_t write(uint8_t c){*data=char(c);return 1;}bool sync(){return true;}};
struct Store {std::map<std::string,std::string> files;bool openFileForWrite(const char*,const char* p,HalFile& f){f.data=&files[p];return true;}bool exists(const char* p){return files.count(p);}bool remove(const char* p){files.erase(p);return true;}bool readFileToBuffer(const char* p,char* out,size_t n){if(!exists(p))return false;strncpy(out,files[p].c_str(),n);return true;}};
extern Store Storage;
''',
 'SilentRestart.h':'''#pragma once
#include <cstdint>
enum class NetworkBootTarget:uint32_t {BOOKORBIT_HOME_REFRESH=36};
extern unsigned restarts;inline void silentRestartToNetwork(NetworkBootTarget){++restarts;}
''',
 'TailnetNetPhase.h':'#pragma once\nextern "C" void tailnet_display_unpark();\n',
 'network/SavedWifiConnect.h':'#pragma once\nnamespace SavedWifiConnect {void disconnect();}\n',
 'wolfssl/wolfcrypt/settings.h':'#pragma once\n',
 'wolfssl/wolfcrypt/memory.h':'''#pragma once
#include <cstddef>
using wolfSSL_Malloc_cb=void*(*)(size_t);using wolfSSL_Free_cb=void(*)(void*);using wolfSSL_Realloc_cb=void*(*)(void*,size_t);
extern wolfSSL_Malloc_cb get;extern wolfSSL_Free_cb put;extern wolfSSL_Realloc_cb resize;
inline int wolfSSL_GetAllocators(wolfSSL_Malloc_cb* a,wolfSSL_Free_cb* b,wolfSSL_Realloc_cb* c){*a=get;*b=put;*c=resize;return 0;}
inline int wolfSSL_SetAllocators(wolfSSL_Malloc_cb a,wolfSSL_Free_cb b,wolfSSL_Realloc_cb c){get=a;put=b;resize=c;return 0;}
''',
 'test.cpp':r'''
#include <cassert>
#include <cstring>
#include "Arduino.h"
#include "HalStorage.h"
#include "freertos/task.h"
#include "wolfssl/wolfcrypt/memory.h"
#include "RefreshAdmission.h"
#include "core/FixedArena.h"
unsigned now=100,restarts=0,failure=0,disconnects=0;size_t live=0;bool fragmented=false;TaskHandle_t current=(void*)1;Store Storage;
size_t spillCalls=0;bool spillFail=false;
void* previous(size_t n){++spillCalls;return spillFail?nullptr:malloc(n);}
wolfSSL_Malloc_cb get=previous;wolfSSL_Free_cb put=free;wolfSSL_Realloc_cb resize=realloc;
extern bool tlsArenaActive();extern void tlsArenaRelease();
extern "C" void booksync_http_failure(unsigned f){failure=f;}
extern "C" bool tailnet_refresh_display_park(){return true;}
extern "C" void tailnet_display_unpark(){}
namespace SavedWifiConnect {void disconnect(){++disconnects;}}
int main(int argc,char** argv){
 using namespace OrbifyRefreshAdmission;
 alignas(std::max_align_t) unsigned char memory[4096];orbify::memory::FixedArena a;a.reset(memory+1,sizeof(memory)-1);
 auto* p=a.allocate(1500);auto* q=a.allocate(1500);assert(p&&q&&reinterpret_cast<uintptr_t>(p)%alignof(std::max_align_t)==0);assert(!a.allocate(2000));a.release(p);a.release(q);assert(a.inUse()==0&&a.allocate(4000));
 initBootHooks();Storage.files["/.crosspoint/orbify/mirror.request"]="1";
 if(argc>1 && std::string(argv[1])=="spent"){
  Storage.files["/.crosspoint/orbify/refresh.restarted"]="1";fragmented=true;earlyBoot(true);present();assert(failed()&&!pendingBoot());now+=2000;poll();assert(restarts==0);
  // An explicit Retry re-admits the saved checkpoint without resetting the
  // persistent one-reboot latch. A second failure remains bounded too.
  cancel();fragmented=false;begin();assert(ready()&&!presented());present();
  assert(ready()&&Storage.exists("/.crosspoint/orbify/refresh.restarted"));
  finish();reaped();assert(live==0);return 0;
 }
 if(argc>1 && std::string(argv[1])=="cancel"){
  fragmented=true;earlyBoot(true);present();assert(pendingBoot());cancel();now+=2000;poll();assert(!pendingBoot()&&restarts==0&&live==0);return 0;
 }
 if(argc>1){ // Failed first admission: one durable fallback; consume before retry.
  fragmented=true;earlyBoot(true);assert(!ready());present();assert(preparing());assert(pendingBoot());now+=749;poll();assert(restarts==0);++now;poll();assert(restarts==1);poll();assert(restarts==1);
  // Simulate the next boot's marker consumption with the same failed heap.
  earlyBoot(false);assert(!pendingBoot());assert(!ready());
  // present is a one-shot per boot; use a second process below for its UI outcome.
  cancel();assert(!pendingBoot());assert(live==0);return 0;
 }
 earlyBoot(false);assert(!active()&&!ready()); // interrupted refresh never auto starts
 earlyBoot(true);assert(ready());auto reserved=live;assert(reserved>32768);
 auto* earlyStack=stack();Retry::resumeRequested();assert(ready()&&stack()==earlyStack&&live==reserved);
 fragmented=true;present();workerStarting();bindTask();assert(ready());
 // These allocations cannot come from the fragmented heap. They traverse the
 // exact callbacks registered by production TlsArena.cpp, including realloc.
 p=get(12000);q=get(8000);assert(p&&q);memset(p,42,12000);void* moved=resize(p,13000);if(moved){p=moved;assert(static_cast<unsigned char*>(p)[0]==42);}
 if(CROSSINK_TAILNET_TLS_PSRAM){
  // Device handshakes are not bounded by the host simulator's 24 KiB sample.
  // Overflow must reach the previously installed PSRAM allocator, including
  // realloc of an arena pointer, and return cleanly on actual exhaustion.
  auto calls=spillCalls;void* large=get(100000);assert(large&&spillCalls==calls+1);put(large);
  large=resize(p,100000);assert(large&&static_cast<unsigned char*>(large)[0]==42);p=large;
  spillFail=true;assert(!get(100000)&&failure==9);spillFail=false;
 }else assert(!get(100000)&&failure==9); // C3 remains strict
 current=(void*)2;auto* other=get(128);assert(other);put(other);current=(void*)1;
 put(q);current=(void*)2;q=resize(p,1024);assert(q&&static_cast<unsigned char*>(q)[0]==42);put(q);current=(void*)1;
 if(!CROSSINK_TAILNET_TLS_PSRAM){p=jsonAllocate(1000);assert(p&&jsonOwns(p));memset(p,37,1000);q=jsonReallocate(p,1500);assert(q&&static_cast<unsigned char*>(q)[0]==37);jsonFree(q);assert(!jsonAllocate(4096));}
 // Start over while a worker drains must reserve again after reaping.
 newRequest();assert(!presented());
 assert(live==reserved);p=get(4096);assert(p);finish();assert(!ready());assert(tlsArenaActive());reaped();assert(live==reserved);put(p);reaped();assert(live==0);assert(restarts==0);
 // Model a new request arriving after finish(), before task deletion.
 begin();present();workerStarting();bindTask();finish();newRequest();
 assert(!ready());fragmented=false;reaped();begin();assert(ready()&&!presented());
 present();assert(presented());finish();reaped();assert(live==0);
}
'''}
 runner=(root/'xteink/orbify/RefreshRunner.cpp').read_text()
 resume=runner[runner.index('void resumeRequested() {'):runner.index('void statusViewOpened() {')]
 harness=r'''
#include "Logging.h"
#include <atomic>
#include <mutex>
namespace Retry {
 std::atomic<bool> running{false},resumeIntent{false},stopping{false},userAuthorized{false},terminalThisBoot{false},sleeping{false};
 std::atomic<unsigned> retryAt{0},admissionWaitAt{0};
 namespace OrbifyRefreshNetwork {enum class Failure {None};}
 struct Network {std::atomic<bool> cancel{false};std::atomic<OrbifyRefreshNetwork::Failure> failure{OrbifyRefreshNetwork::Failure::None};} fullNetwork;
 struct State {bool retryable=true,finished=true;unsigned failures=1;std::string result;} state;
 std::mutex stateMutex;
'''+resume+'}\n'
 files['test.cpp']=files['test.cpp'].replace('int main(int argc,char** argv){',harness+'int main(int argc,char** argv){')
 files['test.cpp']=files['test.cpp'].replace('cancel();fragmented=false;begin();','Retry::resumeRequested();fragmented=false;begin();')
 for name,value in files.items():
  p=d/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(value)
 for psram in (0,1):
  exe=d/('test'+str(psram))
  subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-Wall','-Wextra','-DFREEINK_NET_WOLFSSL=1','-DCROSSINK_TAILNET_TLS_PSRAM='+str(psram),'-I'+str(d),'-I'+str(root/'xteink/orbify'),'-I'+str(root/'xteink'),str(d/'test.cpp'),str(root/'xteink/orbify/RefreshAdmission.cpp'),str(up/'src/network/TlsArena.cpp'),'-o',str(exe)],check=True)

  for mode in ([],['fallback'],['spent'],['cancel']):subprocess.run([str(exe)]+mode,check=True)
print('refresh admission: C3/S3 early reserve, strict production TLS callbacks, JSON lifetime, deferred stack release, no implicit boot, bounded pending restart')
