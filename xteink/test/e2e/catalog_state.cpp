// SPDX-License-Identifier: GPL-3.0-or-later
// Read-only E2E oracle using production logical storage, including quarantine
// and legacy fallback. Never print owner/account records or physical layouts.
#include "BulkCatalog.h"
#include "PageJournal.h"
#include <filesystem>
#include <fstream>
#include <iostream>
namespace fs=std::filesystem;
struct Disk:orbify::bulk::Files {
 fs::path root;
 explicit Disk(const char* p):root(p){}
 fs::path path(const std::string& p){return root/p;}
 bool read(const std::string& p,std::string& out)override {
  std::ifstream f(path(p),std::ios::binary);if(!f)return false;
  out.assign(std::istreambuf_iterator<char>(f),{});return !f.bad();
 }
 bool readRange(const std::string& p,void* out,size_t at,size_t n)override{
  std::ifstream f(path(p),std::ios::binary);if(!f)return false;f.seekg(at);if(n)f.read(static_cast<char*>(out),n);return bool(f);
 }
 bool exists(const std::string& p)override{return fs::exists(path(p));}
 bool parentExists(const std::string& p)override{return fs::is_directory(path(p));}
 size_t size(const std::string& p)override{std::error_code e;auto n=fs::file_size(path(p),e);return e?0:n;}
 bool write(const std::string&,const std::string&)override{return false;}
 bool erase(const std::string&)override{return false;}
};
int main(int argc,char** argv){
 if(argc<4)return 3;Disk disk(argv[1]);JsonDocument arena;orbify::bulk::PageJournal files(disk,arena.allocator());
 const std::string mode=argv[2],key=argv[3];
 if(mode=="read"){
  if(key!="bulk/active"&&key!="bulk/a/complete"&&key!="bulk/b/complete")return 3;
  std::string value;if(!files.read(key,value))return 2;std::cout<<value;return 0;
 }
 if(mode!="books")return 3;
 orbify::bulk::Catalog catalog(files);JsonDocument output;auto rows=output.to<JsonArray>();
 for(int i=3;i<argc;++i){
  const std::string id=argv[i];if(id.empty()||id.find_first_not_of("0123456789")!=std::string::npos)return 3;
  JsonDocument row;if(!catalog.reply("/plugin/catalog/books/"+id,row))return 2;
  rows.add(row.as<JsonVariantConst>());
 }
 serializeJson(output,std::cout);return 0;
}
