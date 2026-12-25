// SPDX-License-Identifier: MIT
#include <FatLib/FatVolume.h>
#include <FatLib/FatFormatter.h>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <unordered_map>
#include <array>
#include <ctime>
struct Disk : FsBlockDevice {
  std::unordered_map<Sector_t,std::array<uint8_t,512>> data;Sector_t sectors;size_t reads=0,writes=0;
  explicit Disk(Sector_t count):sectors(count){}
  bool isBusy()override{return false;}bool syncDevice()override{return true;}
  Sector_t sectorCount()override{return sectors;}
  bool readSector(Sector_t sector,uint8_t* out)override{return readSectors(sector,out,1);}
  bool readSectors(Sector_t sector,uint8_t* out,size_t count)override{
    if(uint64_t(sector)+count>sectorCount())return false;reads+=count;
    for(size_t n=0;n<count;++n){const auto found=data.find(sector+n);if(found==data.end())std::memset(out+n*512,0,512);else std::memcpy(out+n*512,found->second.data(),512);}return true;}
  bool writeSector(Sector_t sector,const uint8_t* in)override{return writeSectors(sector,in,1);}
  bool writeSectors(Sector_t sector,const uint8_t* in,size_t count)override{
    if(uint64_t(sector)+count>sectorCount())return false;writes+=count;
    for(size_t n=0;n<count;++n)std::memcpy(data[sector+n].data(),in+n*512,512);return true;}
};
void test(Sector_t sectors){
  Disk disk(sectors);uint8_t sector[512]{};FatFormatter formatter;assert(formatter.format(&disk,sector,nullptr));
  FatVolume volume;assert(volume.begin(&disk));assert(volume.mkdir("rows"));const auto initial=volume.freeClusterCount();assert(initial>0);
  size_t queryReads=0;uint8_t body[3072]{};const auto began=std::clock();
  for(unsigned n=0;n<1000;++n){char name[32];std::snprintf(name,sizeof(name),"rows/row%04u.rec",n);FatFile file;
    assert(file.open(&volume,name,O_WRONLY|O_CREAT|O_TRUNC));assert(file.write(body,sizeof(body))==sizeof(body));assert(file.close());
    const auto before=disk.reads;const auto free=volume.freeClusterCount();queryReads+=disk.reads-before;assert(free<initial);
    if(n%100==99){FatVolume oracle;assert(oracle.init(&disk));assert(free==oracle.freeClusterCount());}
  }
  for(unsigned n=0;n<1000;n+=2){char name[32];std::snprintf(name,sizeof(name),"rows/row%04u.rec",n);FatFile file;
    assert(file.open(&volume,name,O_RDWR));assert(file.remove());const auto before=disk.reads;volume.freeClusterCount();queryReads+=disk.reads-before;}
  FatVolume oracle;assert(oracle.init(&disk));assert(volume.freeClusterCount()==oracle.freeClusterCount());
  // Growth, truncation and preallocation use different cluster paths.
  FatFile changing;assert(changing.open(&volume,"rows/row0001.rec",O_RDWR));
  assert(changing.truncate(0));assert(changing.preAllocate(16384));assert(changing.write(body,sizeof(body))==sizeof(body));assert(changing.close());
  FatVolume checked;assert(checked.init(&disk));assert(volume.freeClusterCount()==checked.freeClusterCount());
  const auto cpu=double(std::clock()-began)/CLOCKS_PER_SEC;
  std::printf("FAT free count: type=%u maintained=%d queries=1500 querySectorReads=%zu CPU=%.3fs\n",volume.fatType(),MAINTAIN_FREE_CLUSTER_COUNT,queryReads,cpu);
std::fflush(stdout);
#ifdef EXPECT_BOUNDED_FREE_COUNT
  assert(queryReads<=4&&cpu<10);
#endif
}

int main(){test(64*1024*1024/512);test(8388608u);}
