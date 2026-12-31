// SPDX-License-Identifier: GPL-3.0-or-later
#include "Gzip.h"
#include <cassert>
#include <cstring>
#include <fstream>
#include <iterator>
#include <memory>
#include <string>
int main(int argc,char** argv){
  assert(argc==4);
  assert(orbify::gzip::crc32Update(0,reinterpret_cast<const uint8_t*>("123456789"),9)==0xcbf43926u);
  auto load=[](const char* p){std::ifstream f(p,std::ios::binary);return std::string(std::istreambuf_iterator<char>(f),{});};
  const auto input=load(argv[1]),expected=load(argv[2]);
  const bool valid=std::string(argv[3])=="valid";
  auto scratch=std::make_unique<orbify::gzip::Scratch>();
  std::string output;size_t reads=0,writes=0;bool cancel=false;
  auto read=[&](size_t at,void* p,size_t n){++reads;if(at>input.size()||n>input.size()-at)return false;std::memcpy(p,input.data()+at,n);return true;};
  auto write=[&](const uint8_t* p,size_t n){++writes;output.append(reinterpret_cast<const char*>(p),n);return true;};
  const bool ok=orbify::gzip::decode(input.size(),*scratch,read,write,[&]{return cancel;});
  assert(ok==valid);if(valid){assert(output==expected);assert(reads<=8+input.size()/2048);assert(writes<=2+expected.size()/32768);}
  auto state=std::make_unique<orbify::gzip::State>();
  auto memory=std::make_unique<uint8_t[]>(std::max<size_t>(1,expected.size()));
  const bool inMemory=orbify::gzip::decodeMemory(input.size(),*state,memory.get(),expected.size(),read,[]{return false;});
  assert(inMemory==valid);if(valid)assert(std::memcmp(memory.get(),expected.data(),expected.size())==0);
  if(valid&&expected.size()>1)assert(!orbify::gzip::decodeMemory(input.size(),*state,memory.get(),expected.size()-1,read,[]{return false;}));
  assert(!orbify::gzip::decodeMemory(input.size(),*state,memory.get(),expected.size(),read,[]{return true;}));
  cancel=true;assert(!orbify::gzip::decode(input.size(),*scratch,read,write,[&]{return cancel;}));
  assert(!orbify::gzip::decode(input.size(),*scratch,[](size_t,void*,size_t){return false;},write,[]{return false;}));
  assert(!orbify::gzip::decode(input.size(),*scratch,read,[](const uint8_t*,size_t){return false;},[]{return false;}));
}
