// SPDX-License-Identifier: GPL-3.0-or-later
#include "core/JsonInput.h"
#include <CrossInkTailnetCuts.h>
#if CROSSINK_TAILNET_ORBIFY_MIRROR && !CROSSINK_TAILNET_TLS_PSRAM
#include "SmallCatalogStore.h"
#include "CacheStore.h"
#include "RefreshJournal.h"
#include "HeapFloor.h"
#include "Mirror.h"
#include "RefreshProfile.h"
#include "core/SmallCatalogQuery.h"
#include "core/OfflineSearch.h"
#include "core/EdgeBuckets.h"
#include "core/SmallCatalogWork.h"
#include <esp_heap_caps.h>
#include <Logging.h>
#include <ctime>
#include <memory>
#ifdef SIMULATOR
#include <fstream>
#endif
namespace OrbifySmallStore {
namespace {
using namespace orbify::small;
namespace record=orbify::cache::record;
constexpr const char* ROOT="/.crosspoint/orbify-small";
struct State {
  uint32_t owner=0,rows=0,clock=0,stamp=0,phase=0,page=1,ordinal=0,part=0,parts=64;
  uint64_t cursor=0,dataBytes=0,disk=0,rankDone=0,rankTotal=0;char generation='a';unsigned layout=4;
};
State stage,head;bool loaded=false;uint32_t loadedOwner=0;uint64_t disk=0;bool (*cancelled)()=nullptr;
bool stop(){return (cancelled&&cancelled())||OrbifyMirror::cancelCatalogRequest();}
struct HashedOutput {
  orbify::bulk::BufferedSink<HalFile>& output;uint32_t hash=2166136261u;
  size_t write(const uint8_t* bytes,size_t size){hash=fnv(bytes,size,hash);return output.write(bytes,size);}
  size_t write(uint8_t byte){return write(&byte,1);}
};
std::string path(char generation,const std::string& leaf){return std::string(ROOT)+"/"+generation+"/"+leaf;}
std::string numbered(const char* prefix,uint64_t value){char text[32];snprintf(text,sizeof(text),"%s%016llx",prefix,static_cast<unsigned long long>(value));return text;}
// Bounded FAT directories and 8.3 names avoid quadratic long-name scans.
// mixed() is a permutation; 11 base-37 digits encode all remaining 57 bits.
uint8_t ready[2][7][16]{};
std::string object(char generation,const char* kind,uint64_t value){
  const auto& state=stage.owner==OrbifyCache::ownerKey()&&stage.generation==generation?stage:head;
  if(state.layout==3)return path(generation,numbered(kind,value));
  uint64_t encoded=mixed(value);const unsigned bucket=encoded&127;encoded>>=7;
  constexpr const char* digits="0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_";char leaf[13]{};
  for(int n=11;n>=0;--n){if(n==8){leaf[n]='.';continue;}leaf[n]=digits[encoded%37];encoded/=37;}
  char prefix[8];snprintf(prefix,sizeof(prefix),"%c/%02X/",*kind,bucket);
  return path(generation,std::string(prefix)+leaf);
}
bool parent(const std::string& name){
  const auto base=std::string(ROOT).size()+3;
  if(name.size()<base+6||name[base+1]!='/'||name[base+4]!='/')return true;
  const char* kinds="rmnabeo";const char* kind=strchr(kinds,name[base]);if(!kind)return false;
  const auto digit=[](char c){return c<='9'?c-'0':c-'A'+10;};
  const unsigned bucket=unsigned(digit(name[base+2])*16+digit(name[base+3]));if(bucket>=128)return false;
  auto& bits=ready[name[std::string(ROOT).size()+1]=='b'][kind-kinds][bucket/8];const uint8_t mask=1u<<(bucket%8);
  if(bits&mask)return true;
  const auto type=name.substr(0,base+1),dir=name.substr(0,base+4);
  if((!Storage.exists(type.c_str())&&!Storage.mkdir(type.c_str()))||(!Storage.exists(dir.c_str())&&!Storage.mkdir(dir.c_str())))return false;
  bits|=mask;return true;
}
bool fail(){OrbifyCache::setStorageStop(orbify::mirror::Stop::Io);return false;}
bool rmTree(const std::string& name){
  if(!Storage.exists(name.c_str()))return true;HalFile dir=Storage.open(name.c_str());if(!dir)return false;
  unsigned visited=0;while(HalFile child=dir.openNextFile()){
    if(stop())return false;char leaf[64]{};child.getName(leaf,sizeof(leaf));const bool folder=child.isDirectory();const auto bytes=child.fileSize64();child.close();
    const auto target=name+"/"+leaf;if(folder){if(!rmTree(target))return false;}else {if(!Storage.remove(target.c_str()))return false;disk-=std::min(disk,bytes);}if(++visited%16==0)delay(1);
  }dir.close();return Storage.rmdir(name.c_str());
}
bool measure(HalFile& file,uint64_t& total){
  if(!file.isDirectory()){total+=file.fileSize64();return true;}
  unsigned visited=0;while(HalFile child=file.openNextFile()){if(stop()||!measure(child,total))return false;child.close();if(++visited%16==0)delay(1);}return !file.iterationFailed()&&!file.allocationFailed();
}
bool readBlob(const std::string& name,uint64_t id,void* bytes,size_t size){
  HalFile file=Storage.open(name.c_str());record::Header h;
  return file&&record::load(file,OrbifyCache::ownerKey(),uint32_t(id^(id>>32)),h,true)&&h.length()==size&&file.seekSet(h.offset())&&file.read(bytes,size)==int(size);
}
bool blob(const std::string& name,uint64_t id,const void* bytes,size_t size){
  if(!parent(name))return false;HalFile file=Storage.open(name.c_str(),O_RDWR|O_CREAT);if(!file)return false;const auto before=file.fileSize64();record::Header old;
  record::load(file,OrbifyCache::ownerKey(),uint32_t(id^(id>>32)),old,true);
  if(old.ioError)return false;
  const bool ok=record::write(file,old,OrbifyCache::ownerKey(),uint32_t(id^(id>>32)),size,
    [&](auto& sink){return sink.write(static_cast<const uint8_t*>(bytes),size)==size;},
    [](uint32_t,uint8_t* out,size_t,size_t& n){*out=1;n=1;return true;},
    [&](uint64_t replacing,uint64_t incoming){return OrbifyCache::admitWrite(replacing,incoming);},[]{return true;});
  disk+=file.fileSize64()-before;return ok;
}
void encode(const State& state,uint8_t* bytes){
  std::memset(bytes,0,96);std::memcpy(bytes,state.layout==3?"BSS3":"BSS4",4);
  const uint32_t values[]={state.owner,state.rows,state.clock,state.stamp,state.phase,state.page,state.ordinal,state.part,state.parts};
  for(unsigned n=0;n<9;++n)record::put32(bytes+4+n*4,values[n]);put64(bytes+40,state.cursor);put64(bytes+48,state.dataBytes);put64(bytes+56,disk);bytes[64]=state.generation;put64(bytes+72,state.rankDone);put64(bytes+80,state.rankTotal);
  record::put32(bytes+92,record::crc(bytes,92));
}
bool decode(const uint8_t* bytes,State& state){
  if((std::memcmp(bytes,"BSS3",4)&&std::memcmp(bytes,"BSS4",4))||record::get32(bytes+92)!=record::crc(bytes,92))return false;state.layout=bytes[3]=='3'?3:4;
  uint32_t* values[]={&state.owner,&state.rows,&state.clock,&state.stamp,&state.phase,&state.page,&state.ordinal,&state.part,&state.parts};
  for(unsigned n=0;n<9;++n)*values[n]=record::get32(bytes+4+n*4);
  state.cursor=get64(bytes+40);state.dataBytes=get64(bytes+48);state.disk=get64(bytes+56);state.generation=char(bytes[64]);state.rankDone=get64(bytes+72);state.rankTotal=get64(bytes+80);
  return state.owner==OrbifyCache::ownerKey()&&(state.generation=='a'||state.generation=='b')&&state.phase<=4&&state.rows<1000000&&state.ordinal<=state.rows&&state.page&&state.parts&&state.parts<=256&&!(state.parts&(state.parts-1))&&state.part<=state.parts;
}
bool saveState(const char* leaf,const State& state){uint8_t bytes[96];encode(state,bytes);return blob(std::string(ROOT)+"/"+leaf,key("state",leaf),bytes,sizeof(bytes));}
bool loadState(const char* leaf,State& state){uint8_t bytes[96];return readBlob(std::string(ROOT)+"/"+leaf,key("state",leaf),bytes,sizeof(bytes))&&decode(bytes,state);}
void load(){
  const auto owner=OrbifyCache::ownerKey();if(loaded&&loadedOwner==owner)return;head={};disk=0;loaded=true;loadedOwner=owner;
  if(loadState("head",head))disk=head.disk;
  State pending;if(loadState("stage",pending))disk=std::max(disk,pending.disk);
}
bool checkpoint(){
  if(stop()||!saveState("stage",stage))return false;
#ifdef SIMULATOR
  const char* inject=getenv("ORBIFY_SIM_SMALL_STOP_PHASE");
  if(inject&&unsigned(atoi(inject))==stage.phase){LOG_INF("ORB","Small staging interruption phase=%u",stage.phase);return false;}
#endif
  return true;
}
struct Scratch {
  std::unique_ptr<uint8_t,decltype(&heap_caps_free)> data{nullptr,heap_caps_free};size_t size=0;
  bool reserve(size_t wanted,bool required=true,size_t extra=0){
    constexpr unsigned caps=MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT;
#ifdef SIMULATOR
    constexpr size_t freeFloor=8192,blockFloor=0;
#else
    constexpr size_t freeFloor=32768,blockFloor=16384;
#endif
    const size_t free=heap_caps_get_free_size(caps),block=heap_caps_get_largest_free_block(caps);
    if(free<freeFloor+4096+extra+wanted||block<blockFloor+
#ifdef SIMULATOR
      wanted
#else
      4096+wanted
#endif
    ){if(required)OrbifyHeap::noteBulkMemoryFailure();return false;}
    data.reset(static_cast<uint8_t*>(heap_caps_malloc(wanted,caps)));size=data?wanted:0;if(!data&&required)OrbifyHeap::noteBulkMemoryFailure();return bool(data);
  }
};
bool metadata(const orbify::mirror::FacetQuery& query,bool all,int page,JsonDocument& out){
  JsonDocument filter;for(const char* field:{"total","size","page","buckets"})filter[field]=true;
  return OrbifyCache::readSavedPage(OrbifyCache::savedKey(sourcePath(query,page,all)),filter.as<JsonVariantConst>(),out);
}
bool scan(const orbify::mirror::FacetQuery& query,bool all,unsigned page,const std::function<bool(JsonObjectConst)>& visit){
  return !stop()&&OrbifyCache::visitSavedRows(OrbifyCache::savedKey(sourcePath(query,page,all)),visit);
}
struct Edges {
  Scratch scratch;unsigned parts;
#ifdef SIMULATOR
  static constexpr size_t chunk=128;
#else
  static constexpr size_t chunk=256;
#endif
  EdgeBuckets buckets;
  explicit Edges(unsigned count):parts(count),buckets(nullptr,count,chunk){}
  bool begin(){return scratch.reserve(parts*chunk)&&buckets.reset(scratch.data.get());}
  bool append(unsigned part,const uint8_t* bytes,size_t length){
    const auto name=object(stage.generation,"e",part);if(!parent(name))return false;HalFile file=Storage.open(name.c_str(),O_WRONLY|O_CREAT|O_APPEND);const auto before=file?file.fileSize64():0;
    if(!file||file.write(bytes,length)!=length)return false;disk+=file.fileSize64()-before;return true;
  }
  bool add(uint64_t scope,uint32_t ordinal){return buckets.push({scope,ordinal},[&](unsigned part,const uint8_t* bytes,size_t length){return append(part,bytes,length);});}
  bool finish(){
    if(!buckets.finish([&](unsigned part,const uint8_t* bytes,size_t length){return append(part,bytes,length);}))return false;
    for(unsigned n=0;n<parts;++n){HalFile file=Storage.open(object(stage.generation,"e",n).c_str(),O_RDWR);if(file&&!file.sync())return false;}return true;
  }
};

bool canonical(const std::function<void(unsigned)>& progress){
  orbify::mirror::FacetQuery query;query.sort="recently_added";JsonDocument meta;
  if(!metadata(query,true,1,meta))return false;const int total=meta["total"]|-1;
  if(total<0||total>=1000000)return false;
  if(!stage.rows){stage.rows=total;if(!OrbifyCache::admitWrite(0,uint64_t(stage.rows)*600+uint64_t(capacity(stage.rows))*SLOT+8*1024*1024))return false;}
  if(stage.rows!=uint32_t(total))return false;
  uint8_t sector[HEADER];const auto hashPath=path(stage.generation,"ids"),locPath=path(stage.generation,"loc"),dataPath=path(stage.generation,"rows");
  HalFile probe=Storage.open(hashPath.c_str());const auto previous=probe?probe.fileSize64():0;probe.close();
  HalFile table=Storage.open(hashPath.c_str(),O_RDWR|O_CREAT|O_TRUNC);
  if(!table||!initialize(table,"BSH1",stage.owner,stage.rows,SLOT,capacity(stage.rows),sector))return false;
  disk=disk-std::min(disk,previous)+table.fileSize64();
  HalFile loc=Storage.open(locPath.c_str(),O_RDWR|O_CREAT);HalFile data=Storage.open(dataPath.c_str(),O_RDWR|O_CREAT);
  if(!loc||!data)return false;
  if(!loc.fileSize()){header(sector,"BSL1",stage.owner,stage.rows);if(loc.write(sector,HEADER)!=HEADER||!loc.sync())return false;disk+=HEADER;}
  else {if(!loc.seekSet(0)||loc.read(sector,HEADER)!=int(HEADER)||!headerValid(sector,"BSL1",stage.owner,stage.rows))return false;}
  if(data.fileSize()<stage.dataBytes||!data.seekSet(stage.dataBytes))return false;
  Table<HalFile> index(table,sector,stage.owner,stage.rows);if(!index.good())return false;
  for(uint32_t ordinal=0;ordinal<stage.ordinal;++ordinal){Location entry;uint32_t actual;if(stop()||!readLocation(loc,ordinal,entry)||index.find(entry.id,actual,true,ordinal)!=Found::Yes)return false;}
  // Reconstructing canonical edges is idempotent (membership merges use OR).
  Edges edges(stage.parts);if(!edges.begin())return false;
  const size_t bitmapBytes=std::max<size_t>(1,(stage.rows+7)/8);Scratch epub,cbz;
  if(!epub.reserve(bitmapBytes)||!cbz.reserve(bitmapBytes))return false;
  std::memset(epub.data.get(),0,bitmapBytes);std::memset(cbz.data.get(),0,bitmapBytes);
  const unsigned pages=std::max(1,(total+99)/100);
  for(unsigned page=1;page<=pages;++page){
    const auto previousData=data.fileSize64(),previousLoc=loc.fileSize64();
    uint32_t ordinal=(page-1)*100;const bool writing=page>=stage.page;
    uint8_t buffer[512];orbify::bulk::BufferedSink<HalFile> output(data,buffer,sizeof(buffer));const auto pageStart=data.position();uint64_t rowBytes=0;
    if(!scan(query,true,page,[&](JsonObjectConst row){
      const int64_t id=row["id"]|int64_t(0);if(id<=0||ordinal>=stage.rows)return false;
      uint32_t mapped;if(index.find(id,mapped,writing,ordinal)!=Found::Yes||mapped!=ordinal)return false;
      if(writing){
        const auto length=measureJson(row);if(!length||length>UINT32_MAX||data.position()>UINT32_MAX-length)return false;
        Location entry{uint64_t(id),{0,uint32_t(pageStart+rowBytes),uint32_t(length),0,0,0}};
        HashedOutput sink{output};
        if(serializeJson(row,sink)!=length)return false;
        entry.reply.rowHash=sink.hash;if(!writeLocation(loc,ordinal,entry))return false;rowBytes+=length;
      }
      for(JsonVariantConst author:row["authors"].as<JsonArrayConst>())if(!edges.add(key("author",author.as<std::string>()),ordinal))return false;
      for(JsonVariantConst format:row["formats"].as<JsonArrayConst>()){
        const auto name=format.as<std::string>();
        if(name=="epub")epub.data.get()[ordinal/8]|=uint8_t(1u<<(ordinal%8));
        else if(name=="cbz")cbz.data.get()[ordinal/8]|=uint8_t(1u<<(ordinal%8));
        else if(!edges.add(key("format",name),ordinal))return false;
      }
      ++ordinal;return true;
    }))return false;
    if(writing){if(!output.flush()||ordinal!=std::min<uint32_t>(stage.rows,page*100)||!loc.sync()||!data.sync()||!table.sync())return false;
      disk+=data.fileSize64()-previousData+loc.fileSize64()-previousLoc;stage.page=page+1;stage.ordinal=ordinal;stage.dataBytes=data.position();if(!checkpoint())return false;
    }
    progress(75+page*4/pages);delay(1);
  }
  if(!edges.finish()||!blob(object(stage.generation,"m",key("format","epub")),key("format","epub"),epub.data.get(),bitmapBytes)||
     !blob(object(stage.generation,"m",key("format","cbz")),key("format","cbz"),cbz.data.get(),bitmapBytes))return false;
  stage.phase=2;stage.cursor=0;return checkpoint();
}
bool ranks(OrbifyMirror::RefreshJournal& journal,const std::function<void(unsigned)>& progress){
  uint8_t sector[HEADER];HalFile table=Storage.open(path(stage.generation,"ids").c_str());if(!table)return false;
  Table<HalFile> index(table,sector,stage.owner,stage.rows);if(!index.good())return false;
  Scratch dense;uint64_t firstDense=0;const auto denseBytes=index.denseBytes(32*1024,firstDense);
  if(!index.good())return false;
  // Keep another 8 KiB for query masks, wrappers and metadata. Denial of this
  // optional cache must not turn a correct disk lookup into a memory failure.
  if(denseBytes&&dense.reserve(denseBytes,false,8192)&&!index.loadDense(reinterpret_cast<uint16_t*>(dense.data.get()),denseBytes,firstDense))return false;
  const size_t count=journal.length(0);Scratch totalsMemory;RankTotals totals;
  progress(80); // Disk index/cache planning has completed.
  if(!stage.rankTotal){
    // Older staging checkpoints had no work counter. Replay local ranks from
    // cached sources; network checkpoints and the active generation stay put.
    stage.cursor=0;stage.rankDone=0;
    const auto records=journal.count(0);
    if(records&&records<=4096&&totalsMemory.reserve(records*sizeof(uint32_t),false,8192))totals.reset(reinterpret_cast<uint32_t*>(totalsMemory.data.get()),records);
    size_t at=0,scanned=0;orbify::mirror::Step source;int page,last;size_t next;
    while(at<count){
      if(stop()||!journal.readRange(0,at,source,page,last,next))return false;
      if(source.kind==orbify::mirror::Kind::Books&&page==1){
        orbify::mirror::FacetQuery query;bool all;if(!decodeSource(source.arg,query,all))return false;
        if(all&&query.shelf.empty()){
          JsonDocument meta;if(!metadata(query,true,1,meta))return false;const int total=meta["total"]|-1;
          if(total<0||total>int(stage.rows))return false;stage.rankTotal+=rankUnits(uint64_t(total));
          totals.remember(scanned,uint32_t(total),!meta["buckets"].isNull());
        }
      }
      ++scanned;at=next;progress(rankPreflightPercent(scanned,records));delay(1);
    }
    if(!journal.good()||!checkpoint())return false;
  }
  if(stage.rankDone>stage.rankTotal)return false;
  progress(83);
  auto advanced=[&](uint64_t units){stage.rankDone+=units;
    if(stage.rankDone>stage.rankTotal)return false;
    progress(rankPercent(stage.rankDone,stage.rankTotal));return true;};
  size_t visited=0,offset=stage.cursor,queryIndex=0;uint64_t checkpointWork=stage.rankDone;
  orbify::mirror::Step item;int page,last;size_t next;
  while(offset<count){
    if(!journal.readRange(0,offset,item,page,last,next))return false;const auto cacheIndex=queryIndex++;
    if(item.kind!=orbify::mirror::Kind::Books){offset=next;continue;}
    if(stop())return false;orbify::mirror::FacetQuery query;bool all;
    if(!decodeSource(item.arg,query,all))return false;
    if(page==1&&all&&query.shelf.empty()){
      const auto scope=scopeKey(query);const bool series=!query.seriesId.empty()||!query.series.empty();
      const bool ranked=(!scoped(query)&&query.readStatus.empty())||series;
      const uint64_t rankId=series?seriesRankKey(scope,order(query)):rankKey(query.sort.empty()?"recently_added":query.sort,order(query));
      JsonDocument meta;uint32_t cachedTotal=0;
      if(totals.get(cacheIndex,cachedTotal))meta["total"]=cachedTotal;
      else if(!metadata(query,true,1,meta))return false;
      const int total=meta["total"]|-1;if(total<0||total>int(stage.rows))return false;const int pages=std::max(1,(total+99)/100);
      const size_t bitmapBytes=(stage.rows+7)/8;Scratch bits;if(scope&&!bits.reserve(std::max<size_t>(1,bitmapBytes)))return false;
      if(scope)std::memset(bits.data.get(),0,bitmapBytes);
      HalFile rank;uint8_t buffer[512];std::unique_ptr<RankWriter<HalFile>> writer;uint64_t before=0;
      if(ranked){const auto name=object(stage.generation,"r",rankId);if(!parent(name))return false;HalFile old=Storage.open(name.c_str());before=old?old.fileSize64():0;old.close();rank=Storage.open(name.c_str(),O_RDWR|O_CREAT|O_TRUNC);
        if(!rank)return false;writer.reset(new RankWriter<HalFile>(rank,buffer,sizeof(buffer),stage.owner,stage.rows,rankId));}
      std::string seriesName;uint32_t found=0;
      for(int number=1;number<=pages;++number){const auto beforePage=found;if(!scan(query,true,number,[&](JsonObjectConst row){
        uint32_t ordinal;if(index.find(row["id"]|uint64_t(0),ordinal)!=Found::Yes)return false;
        if(scope)bits.data.get()[ordinal/8]|=uint8_t(1u<<(ordinal%8));
        if(seriesName.empty()&&series)seriesName=row["seriesName"].as<std::string>();++found;
        return !writer||writer->add(ordinal);
      }))return false;if(!advanced(found-beforePage))return false;delay(1);}
      if(found!=uint32_t(total))return false;
      if(writer){if(!writer->finish())return false;disk+=rank.fileSize64()-std::min(before,rank.fileSize64());writer.reset();rank.close();}
      // The second server direction validates membership; it writes only its
      // distinct rank. Recommitting identical scope/name/alias files adds no
      // reader information and doubles small-file work.
      if(series&&order(query)=="desc"){
        Scratch previous;if(!previous.reserve(std::max<size_t>(1,bitmapBytes))||
          !readBlob(object(stage.generation,"m",scope),scope,previous.data.get(),std::max<size_t>(1,bitmapBytes))||
          std::memcmp(previous.data.get(),bits.data.get(),bitmapBytes))return false;
      }else if(scope){
      // A nonempty fixed payload also represents an empty library's mask.
      if(!blob(object(stage.generation,"m",scope),scope,bits.data.get(),std::max<size_t>(1,bitmapBytes)))return false;
      if(series&&!seriesName.empty()){
        if(!blob(object(stage.generation,"n",scope),scope,seriesName.c_str(),seriesName.size()+1))return false;
        const auto alias=key("series",seriesName);uint8_t encoded[8];put64(encoded,scope);
        if(!blob(object(stage.generation,"a",alias),alias,encoded,8)||!blob(object(stage.generation,"m",alias),alias,bits.data.get(),std::max<size_t>(1,bitmapBytes)))return false;
      }
      }
      if(ranked&&!meta["buckets"].isNull()){
        std::string encoded;serializeJson(meta["buckets"],encoded);
        if(!blob(object(stage.generation,"b",rankId),rankId,encoded.c_str(),encoded.size()+1))return false;
      }
    }
    if(page==1&&all&&query.shelf.empty()&&!advanced(rankUnits(0)))return false;
    offset=next;stage.cursor=offset;
    if(++visited%16==0||stage.rankDone-checkpointWork>=rankUnits(1000)){if(!checkpoint())return false;checkpointWork=stage.rankDone;}delay(1);
  }
  if(!journal.good()||stage.rankDone!=stage.rankTotal)return false;stage.phase=3;stage.part=0;if(!checkpoint())return false;progress(93);return true;
}
bool members(const std::function<void(unsigned)>& progress){
  const size_t bytes=std::max<size_t>(1,(stage.rows+7)/8);Scratch memory;
  const size_t slots=std::max<size_t>(1,std::min<size_t>(6,6144/bytes));if(!memory.reserve(bytes*(slots+1)))return false;
  BitmapSlot bitmap[6];for(size_t n=0;n<slots;++n)bitmap[n].bits=memory.data.get()+n*bytes;
  auto* previous=memory.data.get()+slots*bytes;
  for(unsigned part=stage.part;part<stage.parts;++part){
    HalFile input=Storage.open(object(stage.generation,"e",part).c_str());
    if(input){const auto length=input.fileSize64();if(length%EDGE_BYTES)return false;char buffer[512];orbify::BufferedReader<HalFile> reader(input,buffer,sizeof(buffer));
      const bool ok=partition(length/EDGE_BYTES,part,stage.parts,stage.rows,bitmap,slots,
        [&](size_t,Edge& edge){uint8_t encoded[EDGE_BYTES];return reader.readBytes(reinterpret_cast<char*>(encoded),sizeof(encoded))==sizeof(encoded)&&decodeEdge(encoded,edge);},
        [&](uint64_t scope,const uint8_t* bits,size_t length){
          const auto name=object(stage.generation,"m",scope);std::memset(previous,0,bytes);
          if(Storage.exists(name.c_str())&&!readBlob(name,scope,previous,bytes))return false;
          for(size_t n=0;n<length;++n)previous[n]|=bits[n];return blob(name,scope,previous,bytes);
        },[]{return stop();});if(!ok)return false;
    }
    stage.part=part+1;if(!checkpoint())return false;progress(93+stage.part*4/stage.parts);delay(1);
  }
  stage.phase=4;return checkpoint();
}
bool queryFailure(unsigned stage){LOG_ERR("ORB","Small query %u",stage);return false;}
bool mask(char gen,uint64_t scope,uint8_t* bits,size_t bytes){
  const auto name=object(gen,"m",scope);if(!Storage.exists(name.c_str())){std::memset(bits,0,bytes);return true;}
  return readBlob(name,scope,bits,bytes);
}
}
bool begin(bool fresh,bool (*cancel)()){
  auto lock=OrbifyCache::lockForRead();cancelled=cancel;load();
  if(!Storage.exists(ROOT)&&!Storage.mkdir(ROOT))return fail();
  if(!fresh&&loadState("stage",stage)){HalFile root=Storage.open(ROOT);disk=0;return root&&measure(root,disk);}
  std::memset(ready,0,sizeof(ready));stage={};stage.owner=OrbifyCache::ownerKey();stage.generation=head.phase==4&&head.generation=='a'?'b':'a';
#ifdef SIMULATOR
  stage.parts=16;
#endif
  if(!rmTree(path(stage.generation,""))||!Storage.mkdir(path(stage.generation,"").c_str()))return fail();
  // One cancellable scan after interrupted growth; never per reply or per row.
  HalFile root=Storage.open(ROOT);disk=0;if(!root||!measure(root,disk))return fail();return checkpoint();
}
bool build(OrbifyMirror::RefreshJournal& journal,size_t,bool (*cancel)(),const std::function<void(unsigned)>& progress){
  cancelled=cancel;stage.owner=OrbifyCache::ownerKey();
  if(stage.phase<2&&!canonical(progress))return stop()?false:fail();
  if(stage.phase==2&&!ranks(journal,progress))return stop()?false:fail();
  if(stage.phase==3&&!members(progress))return stop()?false:fail();return stage.phase==4;
}
bool publish(){auto lock=OrbifyCache::lockForRead();if(stop()||stage.phase!=4)return false;stage.clock=OrbifyCache::clock();stage.stamp=time(nullptr);
#ifdef SIMULATOR
  if(const char* checks=getenv("ORBIFY_SIM_SMALL_VERIFY")){
    std::ifstream input(checks);if(!input)return fail();const State previous=head;head=stage;std::string line;size_t count=0;
    while(std::getline(input,line)){
      JsonDocument expected,actual,filter;bool ok=!deserializeJson(expected,line);
      for(const char* field:{"id","title","authors","seriesName","addedAt"})filter["items"][0][field]=true;
      const auto query=expected["query"].as<std::string>();
      if(ok&&!expected["patch"].isNull())patch(expected["patch"]["id"].as<int64_t>(),expected["patch"].as<JsonObjectConst>());
      ok=ok&&read(query,filter.as<JsonVariantConst>(),actual)&&actual["total"]==expected["total"]&&actual["items"]==expected["items"];
      if(!expected["buckets"].isNull())ok=ok&&actual["buckets"]==expected["buckets"];
      if(!ok){head=previous;LOG_ERR("ORB","Small verification failed case=%u",unsigned(count));return fail();}++count;
    }
    head=previous;LOG_INF("ORB","Small verification passed cases=%u",unsigned(count));
  }
#endif
  if(!saveState("head",stage))return fail();head=stage;return true;
}
bool active(){auto lock=OrbifyCache::lockForRead();load();return head.phase==4;}
std::string generation(){return active()?std::string("small3-")+head.generation+"-"+std::to_string(head.clock):std::string{};}
uint32_t savedAt(){return active()?head.stamp:0;}
bool available(const std::string& url){Request req;return active()&&request(url,req);}
bool observed(const std::string& url,const std::string& gen){return gen==generation()&&OrbifyCache::newerThan(url,head.clock);}
bool read(const std::string& url,JsonVariantConst filter,JsonDocument& out){
  auto lock=OrbifyCache::lockForRead();Request req;if(!active()||!request(url,req))return queryFailure(1);
  const size_t bytes=std::max<size_t>(1,(head.rows+7)/8);Scratch memory;if(!memory.reserve(bytes*2))return queryFailure(2);
  auto* selected=memory.data.get();auto* other=selected+bytes;std::memset(selected,255,bytes);
  for(const char* field:{"author","seriesId","series","collectionId","smartScopeId","libraryId","format","readStatus"}){
    const auto& value=req.fields[field];if(value.empty()||(req.smart&&std::strcmp(field,"smartScopeId"))||(!std::strcmp(field,"series")&&!req.fields["seriesId"].empty()))continue;
    if(!mask(head.generation,key(!std::strcmp(field,"readStatus")?"status":field,value),other,bytes))return queryFailure(3);
    for(size_t n=0;n<bytes;++n)selected[n]&=other[n];
  }
  if(req.series&&!req.fields["series"].empty()){uint8_t encoded[8];if(readBlob(object(head.generation,"a",req.scope),req.scope,encoded,8))req.scope=get64(encoded);}
  const auto rankId=req.series&&req.sort=="series"?seriesRankKey(req.scope,req.order):rankKey(req.sort,req.order);
  HalFile rank=Storage.open(object(head.generation,"r",rankId).c_str());if(!rank)return queryFailure(4);
  char buffer[512];RankReader<HalFile> input(rank,buffer,sizeof(buffer),head.owner,head.rows,rankId);if(!input.good())return queryFailure(5);
  JsonDocument buckets;const auto bucketName=object(head.generation,"b",rankId);
  if(req.fields["q"].empty()&&req.buckets&&(req.sort=="title"||req.sort=="author")){
    HalFile saved=Storage.open(bucketName.c_str());record::Header header;
    if(saved){if(!record::load(saved,head.owner,uint32_t(rankId^(rankId>>32)),header,true))return queryFailure(6);
    record::Slice<HalFile> slice{saved,header.offset(),header.length()};char small[256];orbify::BufferedReader<decltype(slice)> reader(slice,small,sizeof(small));
    if(orbify::readJsonStream(buckets,reader))return queryFailure(7);}
  }
  std::string seriesName;if(req.series){const auto name=object(head.generation,"n",req.scope);HalFile saved=Storage.open(name.c_str());record::Header h;
    if(saved&&record::load(saved,head.owner,uint32_t(req.scope^(req.scope>>32)),h,true)&&h.length()<4096){seriesName.resize(h.length());if(!saved.seekSet(h.offset())||saved.read(&seriesName[0],seriesName.size())!=int(seriesName.size()))return queryFailure(8);if(seriesName.back()!=0)return queryFailure(9);seriesName.pop_back();}}
  HalFile loc=Storage.open(path(head.generation,"loc").c_str()),data=Storage.open(path(head.generation,"rows").c_str());if(!loc||!data)return queryFailure(10);
  out.clear();out["page"]=req.page;out["size"]=req.size;auto items=out["items"].to<JsonArray>();size_t found=0,position=0;std::string last;
  JsonArray outputBuckets;if(req.buckets)outputBuckets=out["buckets"].to<JsonArray>();
  uint32_t ordinal;JsonDocument row;
  while(input.next(ordinal)){
    if(selected[ordinal/8]&(1u<<(ordinal%8))){
      if(req.buckets&&!buckets.isNull()){std::string letter="#";for(JsonObjectConst bucket:buckets.as<JsonArrayConst>())if((bucket["index"]|size_t(0))<=position)letter=bucket["key"]|"#";
        if(letter!=last){auto entry=outputBuckets.add<JsonObject>();entry["key"]=letter;entry["index"]=found;last=letter;}}
      if(!req.fields["q"].empty()||(found>=req.offset&&found-req.offset<req.size)){
        Location entry;if(!readLocation(loc,ordinal,entry)||!data.seekSet(entry.reply.offset))return queryFailure(11);
        record::Slice<HalFile> slice{data,entry.reply.offset,entry.reply.length};orbify::HashingFile<decltype(slice)> hashing(slice);char bytes[256];orbify::BufferedReader<decltype(hashing)> reader(hashing,bytes,sizeof(bytes));
        row.clear();if(orbify::readJsonStream(row,reader)||row.overflowed()||hashing.hash!=entry.reply.rowHash)return queryFailure(12);
        const auto overlay=object(head.generation,"o",entry.id);HalFile saved=Storage.open(overlay.c_str());record::Header h;
        if(saved){if(!record::load(saved,head.owner,uint32_t(entry.id^(entry.id>>32)),h,true))return queryFailure(13);
          record::Slice<HalFile> slice{saved,h.offset(),h.length()};char chunk[256];orbify::BufferedReader<decltype(slice)> reader(slice,chunk,sizeof(chunk));JsonDocument fields;
          if(orbify::readJsonStream(fields,reader))return queryFailure(14);for(JsonPairConst field:fields.as<JsonObjectConst>())row[field.key()].set(field.value());}
        if(!req.fields["q"].empty()&&!orbify::search::matches(row.as<JsonVariantConst>(),req.fields["q"])) {++position;continue;}
        if(req.series&&!seriesName.empty())row["seriesName"]=seriesName;
        if(found>=req.offset&&found-req.offset<req.size){
        auto item=items.add<JsonObject>();const auto wanted=filter["items"][0];
        for(JsonPairConst field:row.as<JsonObjectConst>())if(wanted==true||wanted[field.key()]==true)item[field.key()].set(field.value());
        }
      }++found;
    }++position;
  }
  if(!input.complete()||out.overflowed())return queryFailure(15);
  out["total"]=found;out["hasNext"]=req.offset<found&&req.size<found-req.offset;
  // The shared stored row contains precisely the list fields. Respect the
  // caller's filter through the same ArduinoJson decoder used by saved replies.
  (void)filter;return true;
}
void patch(int64_t id,JsonObjectConst fields){
  auto lock=OrbifyCache::lockForRead();if(id<=0||!active())return;
  const auto name=object(head.generation,"o",uint64_t(id));HalFile saved=Storage.open(name.c_str());record::Header h;JsonDocument overlay;
  if(saved){if(!record::load(saved,head.owner,uint32_t(uint64_t(id)^(uint64_t(id)>>32)),h,true))return;
    record::Slice<HalFile> slice{saved,h.offset(),h.length()};char chunk[256];orbify::BufferedReader<decltype(slice)> reader(slice,chunk,sizeof(chunk));if(orbify::readJsonStream(overlay,reader))return;}
  bool changed=false;for(const char* field:{"title","authors","seriesName","addedAt","updatedAt"})if(!fields[field].isUnbound()){overlay[field].set(fields[field]);changed=true;}
  if(!changed)return;std::string body;serializeJson(overlay,body);saved.close();if(!blob(name,uint64_t(id),body.data(),body.size()))fail();
}
void dropAll(){auto lock=OrbifyCache::lockForRead();loaded=false;head={};stage={};cancelled=nullptr;rmTree(ROOT);disk=0;}
uint64_t bytes(){load();return disk;}
}
#endif
