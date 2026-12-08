#!/usr/bin/env python3
"""Exercise production reader persistence paths with counted storage writes."""
import argparse
import os
import subprocess
import tempfile
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('checkout', type=Path)
p.add_argument('--only', choices=('state', 'identity', 'loop'))
a = p.parse_args()


def method(text, name):
    start = text.index(name)
    left = text.index('{', start)
    depth = 1
    end = left + 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[start:end]


def check(name, code, includes=(), headers=None):
    with tempfile.TemporaryDirectory(prefix='reader-storage-') as directory:
        root = Path(directory)
        (root / 'KOReaderCredentialStore.h').write_text(
            '#pragma once\nenum class DocumentMatchMethod { FILENAME, BINARY };\n')
        for header_name, content in (headers or {}).items():
            (root / header_name).write_text(content)
        source = root / 'test.cpp'
        source.write_text(code)
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-Wall', '-Wextra',
                        '-I' + str(root), *['-I' + str(x) for x in includes], str(source),
                        '-o', str(root / 'test')], check=True)
        subprocess.run([str(root / 'test')], check=True)
    print('PASS reader refresh storage: ' + name)


if a.only in (None, 'state'):
    source = (a.checkout / 'src/CrossPointState.cpp').read_text()
    bodies = method(source, 'bool CrossPointState::saveToFile()') + '\n' + method(source, 'bool CrossPointState::loadFromFile()')
    code = r'''
#include <cassert>
#include <cstdint>
#include <mutex>
#include <string>
#define LOG_ERR(...) ((void)0)
#define LOG_DBG(...) ((void)0)
using JsonVariantConst = int;
struct JsonDocument { int value=0; bool overflowed()const{return false;} template<class T>T as()const{return value;} };
struct StateCrcWriter { uint32_t crc=0; };
void serializeJson(const JsonDocument& d,StateCrcWriter& w){w.crc=uint32_t(d.value);}
int writes=0,diskValue=7; bool fileExists=true,diskReadable=true,failWrites=false;
const char* STATE_FILE_JSON="state.json"; const char* STATE_FILE_BIN="state.bin"; const char* STATE_FILE_BAK="state.bak";
struct FakeStorage { bool exists(const char* p){return std::string(p)==STATE_FILE_JSON&&fileExists;} bool rename(const char*,const char*){return true;} } Storage;
bool hasStoreFile(const char*){return fileExists;}
struct PersistableStoreBase {
 static bool readDocFromFile(const char*,JsonDocument& d){d.value=diskValue;return diskReadable;}
 static bool writeDocToFile(const char*,const JsonDocument& d){++writes;if(failWrites)return false;diskValue=d.value;fileExists=diskReadable=true;return true;}
};
struct CrossPointState {
 mutable std::mutex storeMutex,_mutex; mutable uint32_t lastSavedCrc=0; mutable bool lastSavedCrcValid=false; int value=0;
 void toJson(JsonDocument& d)const{d.value=value;} bool fromJson(int v){value=v<0?0:v;return true;}
 bool loadFromBinaryFile(){return false;} bool saveToFile()const;bool loadFromFile();
};
''' + bodies + r'''
int main(){
 CrossPointState state;assert(state.loadFromFile());assert(state.value==7);
 assert(state.saveToFile());assert(writes==0); // A loaded, unchanged reader state needs no sync.
 state.value=8;assert(state.saveToFile());assert(writes==1&&diskValue==8);
 assert(state.saveToFile());assert(writes==1);
 fileExists=false;assert(state.saveToFile());assert(writes==2); // Missing file must still be repaired.
 diskReadable=false;assert(!state.loadFromFile());assert(state.saveToFile());assert(writes==3);
 diskValue=-5;assert(state.loadFromFile());assert(state.value==0);assert(state.saveToFile());assert(writes==4&&diskValue==0);
 state.value=9;failWrites=true;assert(!state.saveToFile());failWrites=false;assert(state.saveToFile());assert(writes==6&&diskValue==9);
}
'''
    check('verified load reuses CRC; changes, deletion and failed reload still persist', code)

if a.only in (None, 'identity'):
    path = a.checkout / 'src/sync'
    source = (path / 'BookSyncFile.cpp').read_text()
    body = method(source, 'std::string BookSyncFile::documentId(')
    readonly = 'persistSyncState' in body
    call = 'BookSyncFile::documentId("book.epub", false)' if readonly else 'BookSyncFile::documentId("book.epub")'
    code = r'''
#include <cassert>
#include <cstring>
#include "BookSyncFile.h"
int writes=0,cacheReads=0;bool badId=false;
struct Store { DocumentMatchMethod method=DocumentMatchMethod::FILENAME;DocumentMatchMethod getMatchMethod(){return method;} } KOREADER_STORE;
namespace KOReaderDocumentId {
std::string calculateFromFilename(const std::string&){return badId?"":std::string(32,'a');}
std::string calculate(const std::string&,uint32_t* size=nullptr){if(size)*size=123;return badId?"":std::string(32,'b');}
}
namespace FsHelpers {bool hasEpubExtension(const std::string&){return true;}}
struct BookReadingStats {static bool peekCompleted(const std::string&){return false;}};
namespace SyncIds {uint32_t generation(){return 1;} uint32_t record(const std::string&,const uint8_t*){++writes;return 1;}}
bool parseHex(const std::string& id,uint8_t* out){std::memset(out,1,16);return id.size()==32;}
std::string BookSyncFile::cachePathFor(const std::string&){return "cache";}
bool BookSyncFile::read(const std::string&,BookSyncFile& out){++cacheReads;out={};return false;}
bool BookSyncFile::write(const std::string&,const BookSyncFile&){++writes;return true;}
''' + body + '\nint main(){\n' + r'''
 for(auto method:{DocumentMatchMethod::FILENAME,DocumentMatchMethod::BINARY}){
  KOREADER_STORE.method=method;writes=cacheReads=0;
''' + '  auto readonly=' + call + ';\n' + r'''
  assert(readonly==std::string(32,method==DocumentMatchMethod::FILENAME?'a':'b'));
  assert(writes==0);assert(cacheReads==0); // Intervals do not publish position/cache metadata.
  assert(BookSyncFile::documentId("book.epub")==readonly);assert(writes==2); // Normal sync retains publication.
 }
 badId=true;writes=0;
''' + ' assert(' + call + '.empty());assert(writes==0);\n}\n'
    check('filename/binary interval IDs make no writes; sync still publishes', code, [path])
    journal = (a.checkout / 'src/activities/reader/ReadingSessionJournal.cpp').read_text()
    assert 'BookSyncFile::documentId(bookPath, /*persistSyncState=*/false)' in journal
    print('PASS reader interval journal uses the non-publishing identity path')


if a.only in (None, 'loop'):
    source = (a.checkout / 'src/main.cpp').read_text()
    start = source.index('  const unsigned long loopDuration = millis() - loopStartTime;')
    end = source.index('  // Add delay at the end of the loop', start)
    code = r"""
#define SIMULATOR 1
#include <cassert>
#include <cstdarg>
#include <cstring>
#include <vector>
std::vector<unsigned long> slow;int armed=0;unsigned long now=0;bool reader=false;
unsigned long millis(){return now;}
struct Manager {bool isReaderActivity(){return reader;}} activityManager;
void log(const char*,const char* format,...){
 if(std::strstr(format,"Reader loop monitor armed"))++armed;
 if(std::strstr(format,"Reader loop duration:")){va_list a;va_start(a,format);slow.push_back(va_arg(a,unsigned long));va_end(a);}
}
#define LOG_DBG(...) log(__VA_ARGS__)
void dispatch(bool reading,unsigned long duration){
 reader=reading;now=duration;unsigned long maxLoopDuration=500,loopStartTime=0,activityDuration=duration-1;
""" + source[start:end] + r"""
}
int main(){
 dispatch(true,150);assert(slow.size()==1&&slow[0]==150&&armed==1);
 dispatch(true,100);assert(slow.size()==2&&slow[1]==100);
 dispatch(true,50);assert(slow.size()==2);
 dispatch(false,250);assert(slow.size()==2);
}
"""
    check('reader dispatch stalls remain visible below a larger boot maximum', code)

if a.only is None:
    import importlib.util
    spec = importlib.util.spec_from_file_location('reader_storage_package',
                Path(__file__).resolve().parents[1] / 'tailnet/sim/sim_package.py')
    package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)
    with tempfile.TemporaryDirectory(prefix='reader-storage-package-') as directory:
        root = Path(directory)
        file = root / 'HalStorage.cpp'
        original = '#include "HalStorage.h"\nbool HalFile::sync() {\n  return fsync(impl->fd) == 0;\n}\n'
        file.write_text(original)
        assert package.patch_reader_storage(root)
        assert not package.patch_reader_storage(root)
        assert file.read_text().count('ORBIFY_SIM_READER_SYNC_DELAY_MS') == 1
        fixture = file.read_text()
        file.write_text(original.replace('return fsync(impl->fd) == 0;', 'return changed();'))
        try:
            package.patch_reader_storage(root)
            raise AssertionError('changed simulator durability anchor was accepted')
        except RuntimeError:
            pass
    print('PASS reader durability fixture is guarded and idempotent')

    check('slow durability fixture reaches state and sync-index writes', fixture + r"""
#include <cassert>
int main(){
 setenv("ORBIFY_SIM_READER_SYNC_DELAY_MS","35",1);
 for(const char* path:{"/fs/.crosspoint/state.json.tmp","/fs/.crosspoint/sync_ids.bin.tmp"}){
  HalFile file;file.impl->path=path;
  auto started=std::chrono::steady_clock::now();assert(file.sync());
  assert(std::chrono::steady_clock::now()-started>=std::chrono::milliseconds(30));
 }
}
""", headers={'HalStorage.h': r"""
#pragma once
#include <cstdlib>
#include <string>
inline int fsync(int){return 0;}
struct HalFile {
 struct Impl {std::string path;int fd=0;} storage;
 Impl* impl=&storage;bool sync();
};
"""})
