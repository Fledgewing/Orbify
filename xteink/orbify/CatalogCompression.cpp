// SPDX-License-Identifier: GPL-3.0-or-later
#include "CatalogCompression.h"
#include "HeapFloor.h"
#include "Mirror.h"
#include "RefreshProfile.h"
#include "core/Gzip.h"
#include "core/CatalogProjection.h"
#include "core/BufferedSink.h"
#include <esp_heap_caps.h>
#include <cstring>
namespace OrbifyCompression {
bool decode(HalFile& file,const uint8_t* source,size_t wireSize,Memory& memory,size_t& jsonSize,const char* tmpPath){
  if(wireSize<18)return false;
  auto read=[&](size_t at,void* out,size_t n){
    if(at>wireSize||n>wireSize-at)return false;
    if(source){std::memcpy(out,source+at,n);return true;}
    REFRESH_IO();REFRESH_COUNT(reads,1);REFRESH_COUNT(readBytes,n);
    return (file.position()==at||file.seekSet(at))&&file.read(out,n)==int(n);
  };
  uint8_t footer[8];if(!read(wireSize-8,footer,sizeof(footer)))return false;
  jsonSize=orbify::gzip::little32(footer+4);
  // Catalog pages are bounded by the existing API; bound malicious expansion
  // before producing a temporary file or allocating an output arena.
  if(jsonSize>64*1024*1024)return false;
  constexpr unsigned caps=(CROSSINK_TAILNET_TLS_PSRAM?MALLOC_CAP_SPIRAM:MALLOC_CAP_INTERNAL)|MALLOC_CAP_8BIT;
#if !CROSSINK_TAILNET_TLS_PSRAM
  // TLS is closed and JSON pools are prepaid. A bounded contiguous reply
  // replaces the 32 KiB dictionary, rather than living beside it. Admit only
  // when both the allocation and a 16 KiB free block can coexist.
  constexpr size_t reserve=32768,fragmentReserve=16384,overhead=4096;
  if(jsonSize<=48*1024&&heap_caps_get_free_size(caps)>=reserve+overhead+jsonSize+sizeof(orbify::gzip::State)&&
      heap_caps_get_largest_free_block(caps)>=jsonSize+fragmentReserve+overhead){
    memory.reset(static_cast<uint8_t*>(heap_caps_malloc(std::max<size_t>(1,jsonSize),caps)));
    std::unique_ptr<orbify::gzip::State,void(*)(void*)> state(nullptr,heap_caps_free);
    if(memory&&heap_caps_get_largest_free_block(caps)>=sizeof(orbify::gzip::State)+fragmentReserve+overhead)
      state.reset(static_cast<orbify::gzip::State*>(heap_caps_malloc(sizeof(orbify::gzip::State),caps)));
    if(state){
      const bool ok=orbify::gzip::decodeMemory(wireSize,*state,memory.get(),jsonSize,read,[]{return OrbifyMirror::cancelCatalogRequest();});
      if(!ok)memory.reset();return ok;
    }
    memory.reset();
  }
#endif
  std::unique_ptr<orbify::gzip::Scratch,void(*)(void*)> scratch(static_cast<orbify::gzip::Scratch*>(heap_caps_malloc(sizeof(orbify::gzip::Scratch),caps)),heap_caps_free);
  if(!scratch){OrbifyHeap::noteBulkMemoryFailure();return false;}
#if CROSSINK_TAILNET_TLS_PSRAM
  if(source&&heap_caps_get_free_size(MALLOC_CAP_SPIRAM)>jsonSize+2*1024*1024)
    memory.reset(static_cast<uint8_t*>(heap_caps_malloc(std::max<size_t>(1,jsonSize),caps)));
#endif
  // C3 releases this 44 KiB scratch before JSON decoding. Its SD path never
  // overlaps inflate state with a live TLS session or retained JSON pools.
  const auto outputPath=std::string(tmpPath)+".tmp";HalFile output;
  if(!memory){REFRESH_COUNT(opens,1);if(!Storage.openFileForWrite("ORB",outputPath,output))return false;}
  size_t at=0;
  const bool ok=orbify::gzip::decode(wireSize,*scratch,read,[&](const uint8_t* data,size_t n){
    // decode() bounds produced bytes against ISIZE before calling this sink.
    if(memory)std::memcpy(memory.get()+at,data,n);
    else {REFRESH_IO();REFRESH_COUNT(writes,1);REFRESH_COUNT(writeBytes,n);if(output.write(data,n)!=n)return false;}
    at+=n;return true;
  },[]{return OrbifyMirror::cancelCatalogRequest();});
  if(!ok||at!=jsonSize){output.close();if(!memory)Storage.remove(outputPath.c_str());memory.reset();return false;}
  if(memory)return true;
  const bool synced=output.sync();output.close();if(!synced){Storage.remove(outputPath.c_str());return false;}
  file.close();
  if(!Storage.remove(tmpPath)&&Storage.exists(tmpPath))return false;
  if(!Storage.rename(outputPath.c_str(),tmpPath))return false;
  REFRESH_COUNT(opens,1);return Storage.openFileForRead("ORB",tmpPath,file);
}
#if !CROSSINK_TAILNET_TLS_PSRAM
bool project(uint8_t* bytes,size_t& size,const std::string& url){
  return url.find("/plugin/catalog/books?")==std::string::npos||orbify::projectListInPlace(bytes,size);
}
bool persist(const uint8_t* bytes,size_t length,const std::string& url,const JsonDocument& parsed,const char* tmpPath,uint32_t& hash,uint8_t* buffer,size_t capacity){
  HalFile output;if(!Storage.openFileForWrite("ORB",tmpPath,output))return false;
  struct Sink {
    HalFile& file;uint32_t hash=2166136261u;
    size_t write(const uint8_t* bytes,size_t n){REFRESH_IO();REFRESH_COUNT(writes,1);REFRESH_COUNT(writeBytes,n);
      const auto wrote=file.write(bytes,n);if(wrote==n)for(size_t i=0;i<n;++i)hash=(hash^bytes[i])*16777619u;return wrote;}
  } sink{output};
  orbify::bulk::BufferedSink<Sink> buffered(sink,buffer,capacity);
  bool ok=false;
  if(url.find("/plugin/catalog/books/")!=std::string::npos){
    // fetchBookDetail's filter already includes the complete reader card and
    // file/download context. Keep that exact projection, without a second DOM.
    ok=serializeJson(parsed,buffered)==measureJson(parsed)&&buffered.flush();
  }else ok=buffered.write(bytes,length)==length&&buffered.flush();
  ok=ok&&output.sync();output.close();if(ok)hash=sink.hash;return ok;
}
#endif

}
