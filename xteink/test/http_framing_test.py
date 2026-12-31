#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Real patched SDK: bounded transport calls and framing/body byte equality."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

sdk=Path(sys.argv[1])/'freeink-sdk/libs/network/SecureNet'
program=r'''
#include <SecureHttpClient.h>
#include <cassert>
#include <cstdio>
#include <string>
extern "C" unsigned booksync_http_budget_ms(){return 0;}
extern "C" void booksync_http_connected(){}
extern "C" void booksync_http_failure(unsigned){}
extern "C" uint32_t booksync_http_read_wait(size_t){return 0;}
extern "C" void* tailnet_packet_malloc(size_t n){return std::malloc(n);}
extern "C" void tailnet_packet_free(void* p){std::free(p);}
namespace freeink {
SecureClient::~SecureClient()=default;
void SecureClient::setCACert(const char*){} void SecureClient::setInsecure(){}
int SecureClient::connect(IPAddress ip,uint16_t port){return _transport.connect(ip,port);}
int SecureClient::connect(const char* host,uint16_t port){return _transport.connect(host,port);}
size_t SecureClient::write(uint8_t b){return _transport.write(b);}
size_t SecureClient::write(const uint8_t* p,size_t n){return _transport.write(p,n);}
int SecureClient::available(){return _transport.available();} int SecureClient::read(){return _transport.read();}
int SecureClient::read(uint8_t* p,size_t n){return _transport.read(p,n);}
int SecureClient::peek(){return _transport.peek();}void SecureClient::flush(){}void SecureClient::stop(){_transport.stop();}
uint8_t SecureClient::connected(){return _transport.connected();}bool SecureClient::tls13Available(){return false;}
bool hostResolves(const char*){return true;}
}
void check(const std::string& response,const std::string& expected,bool bound){
  FakeNet::replies()={response};FakeNet::requests().clear();FakeNet::calls()=0;FakeNet::holdOpen()=false;
  freeink::SecureHttpClient http;uint8_t buffer[2048];http.setBodyBuffer(buffer,sizeof(buffer));
  assert(http.begin("http://fixture.invalid/catalog"));std::string body;
  assert(http.GET([&](const uint8_t* p,size_t n){body.append(reinterpret_cast<const char*>(p),n);return true;})==200);
  assert(http.responseComplete()&&body==expected&&FakeNet::requests().size()==1);
  if(bound)assert(FakeNet::calls()<45);
}
int main(){
  const std::string headers="HTTP/1.1 200 OK\r\nContent-Security-Policy: "+std::string(6000,'x')+"\r\n";
  const std::string body=std::string(65000,'x')+std::string("\0last",5);
  check(headers+"Content-Length: "+std::to_string(body.size())+"\r\n\r\n"+body,body,true);
  check(headers+"Connection: close\r\n\r\n"+body,body,true);
  const std::string chunks="7\r\nabcdefg\r\n1\r\nh\r\n9\r\nijklmnopq\r\n0\r\nX-Trace: ignored\r\n\r\n";
  check(headers+"Transfer-Encoding: chunked\r\n\r\n"+chunks,"abcdefghijklmnopq",true);
  check("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"+chunks,"abcdefghijklmnopq",true);
  // Header, binary body and later chunk delimiters can occupy the same prepaid
  // buffer. Prefix compaction must preserve bytes the parser has not read.
  check("HTTP/1.1 200 OK\r\nContent-Length: "+std::to_string(body.size())+"\r\n\r\n"+body,body,true);
  FakeNet::maxRead()=3;
  check("HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello","hello",false);
  check("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"+chunks,"abcdefghijklmnopq",false);
  puts("PASS SDK framing: bounded TCP reads, large CSP, binary fixed/close bodies, chunk/trailer boundaries and short reads");
}
'''
with tempfile.TemporaryDirectory() as temporary:
    root=Path(temporary)
    shutil.copytree(sdk/'test/host/stubs',root/'stubs')
    if len(sys.argv)>2:shutil.copy2(sys.argv[2],root/'SecureHttpClient.h')
    stub=root/'stubs/WiFiClient.h';source=stub.read_text()
    source=source.replace('struct FakeNet {','struct FakeNet {\n static size_t& calls(){static size_t n=0;return n;}\n static size_t& maxRead(){static size_t n=SIZE_MAX;return n;}')
    source=source.replace('  int read() override {','  int read() override {\n    ++FakeNet::calls();')
    source=source.replace('  int read(uint8_t* buf, size_t size) override {','  int read(uint8_t* buf, size_t size) override {\n    ++FakeNet::calls();size=std::min(size,FakeNet::maxRead());')
    stub.write_text(source)
    (root/'test.cpp').write_text(program)
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-I'+str(root/'stubs'),'-I'+str(root),'-I'+str(sdk/'include'),str(root/'test.cpp'),'-o',str(root/'test')],check=True)
    subprocess.run([str(root/'test')],check=True)
