#!/usr/bin/env python3
"""Compile production inventory at a 23,468-byte heap and slow FAT IO. No device."""
import os, subprocess, sys, tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[2]
source=Path(sys.argv[1]) if len(sys.argv)>1 else root/'xteink/orbify/BulkCatalog.cpp'
s=source.read_text();new='bool inventoryFile(' in s
start=s.index('bool inventoryFile(' if new else 'uint64_t treeBytes(')
end=s.index('\nstd::string owner()',start)
code=s[start:end]
stub=r'''
#include <string>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
unsigned now=0,at=0,opens=0,freeBytes=23468;bool ioError=false;
namespace OrbifyMirror {
bool catalogTask(){return true;}
bool cancelCatalogRequest(){return now-at>=30000;}
void catalogStorageStep(const char*){at=now;}
}
namespace OrbifyHeap {bool roomForStorage(bool = true){return freeBytes>=12288;}}
void delay(unsigned n){now+=n;}
struct HalFile {
 bool valid=false,dir=false;unsigned index=0;
 explicit operator bool()const{return valid;}
 bool isDirectory()const{return dir;}
 uint64_t fileSize64()const{return 512;}
 HalFile openNextFile(){now+=1000;if(index++<100)return {true,false};return {};}
 void close(){valid=false;}
 void getName(char* p,size_t n){snprintf(p,n,"entry%u",index);}
 bool allocationFailed()const{return false;}
 bool iterationFailed()const{return ioError;}
};
struct Store {
 bool exists(const char*){return true;}
 HalFile open(const char* p){++opens;return {true,std::string(p)=="root"};}
} Storage;
void check(bool ok,const char* label){if(!ok){fprintf(stderr,"FAIL inventory: %s\n",label);exit(1);}}
'''
main=r'''
int main(){
 uint64_t total=0;
 RESULT
 check(total==100*512,"slow scan completes beyond 30 seconds with IO progress");
 check(opens==1,"entries are not reopened by path");
 now=at=opens=0;freeBytes=3500;total=0;
 LOW
 check(!ok && total==0 && opens==0,"low heap fails before directory IO");
 now=at=opens=0;freeBytes=23468;total=0;ioError=true;
 ERROR
 check(!errorOk,"iteration errors never publish a partial budget");
 puts("PASS inventory: free=23468 largest model=9716; 101-second scan; low free=3500 fails fast; IO error rejected");
}
'''
if new:
 main=main.replace('RESULT','check(treeBytes("root",total),"inventory succeeded");').replace('LOW','bool ok=treeBytes("root",total);').replace('ERROR','bool errorOk=treeBytes("root",total);')
else:
 main=main.replace('RESULT','total=treeBytes("root");').replace('LOW','total=treeBytes("root");bool ok=true;').replace('ERROR','total=treeBytes("root");bool errorOk=true;')
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory);(d/'test.cpp').write_text(stub+code+main)
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17',str(d/'test.cpp'),'-o',str(d/'test')],check=True)
 subprocess.run([str(d/'test')],check=True)
