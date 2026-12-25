#!/usr/bin/env python3
"""Execute the production retained-client selector for stream and file requests."""
from pathlib import Path
import subprocess
import tempfile
import sys
source=Path(sys.argv[1])/'src/network/HttpDownloader.cpp'
text=source.read_text()
start=text.index('    auto* retained = ')
selector=text[start:text.index(';',start)+1]
fixture=r'''
#include <cassert>
#include <string>
struct Client {};
struct Session {Client client;Client* acquire(const std::string&){return &client;}};
struct Options {Client* wolfSslClient=nullptr;Session* session=nullptr;};
struct Sink {Options* options;};
Client* keptWolfSslClient=nullptr;
Client* select(Sink& sink){std::string currentUrl;SELECTOR return retained;}
int main(){
 Client owned;Options options;options.wolfSslClient=&owned;Sink sink{&options};
 // Stream requests have no downloadToFile global scope.
 assert(select(sink)==&owned);
 Session session;options.session=&session;assert(select(sink)==&owned);
 options.wolfSslClient=nullptr;assert(select(sink)==&session.client);
 options.session=nullptr;assert(select(sink)==nullptr);
 // An unrelated file request must never replace the current request's owner.
 keptWolfSslClient=&session.client;options.wolfSslClient=&owned;assert(select(sink)==&owned);
}
'''
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory);p=d/'test.cpp';p.write_text(fixture.replace('SELECTOR',selector))
 subprocess.run(['c++','-std=c++17',str(p),'-o',str(d/'test')],check=True)
 result=subprocess.run([str(d/'test')],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 assert result.returncode==0,'request-owned client was ignored or replaced by global state'
print('PASS HTTP retained client: stream/file ownership, session fallback, no cross-request global')
