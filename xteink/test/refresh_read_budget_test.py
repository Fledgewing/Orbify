#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""A real SDK parser must keep a connected request through a temporary path gap."""
from pathlib import Path
import os,re,shutil,subprocess,sys,tempfile
repo=Path(__file__).resolve().parents[2];up=Path(sys.argv[1]);sdk=up/'freeink-sdk/libs/network/SecureNet';before=len(sys.argv)>2
header=Path(sys.argv[2]) if before else sdk/'include/SecureHttpClient.h'
http=Path(sys.argv[3]) if before else up/'src/network/HttpDownloader.cpp'
selector=re.search(r'http\.setTimeout\(OrbifyRefreshNetwork::active\(\)\?.*?;',http.read_text())[0]
program=r'''
#include "RefreshNetwork.h"
#include <SecureHttpClient.h>
#include <cassert>
#include <cstdio>
unsigned connectBudget=5000;unsigned observedConnect=0;
extern "C" unsigned booksync_http_budget_ms(){return connectBudget;}
extern "C" void booksync_http_connected(){}
extern "C" void booksync_http_failure(unsigned){}
extern "C" uint32_t booksync_http_read_wait(size_t){return 0;}
extern "C" void* tailnet_packet_malloc(size_t n){return std::malloc(n);}
extern "C" void tailnet_packet_free(void* p){std::free(p);}
namespace OrbifyRefreshNetwork {bool active(){return true;}}
constexpr int HTTP_TIMEOUT_MS=60000;
namespace freeink {
SecureClient::~SecureClient()=default;
void SecureClient::setCACert(const char*){} void SecureClient::setInsecure(){}
int SecureClient::connect(IPAddress ip,uint16_t port){return _transport.connect(ip,port);}
int SecureClient::connect(const char* host,uint16_t port){observedConnect=getTimeout();return _transport.connect(host,port);}
size_t SecureClient::write(uint8_t b){return _transport.write(b);}
size_t SecureClient::write(const uint8_t* p,size_t n){return _transport.write(p,n);}
int SecureClient::available(){return _transport.available();} int SecureClient::read(){return _transport.read();}
int SecureClient::read(uint8_t* p,size_t n){return _transport.read(p,n);}
int SecureClient::peek(){return _transport.peek();}void SecureClient::flush(){}void SecureClient::stop(){_transport.stop();}
uint8_t SecureClient::connected(){return _transport.connected();}bool SecureClient::tls13Available(){return false;}
bool hostResolves(const char*){return true;}
}
void reset(unsigned gap){fakeNow()=0;FakeNet::replies()={"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"};FakeNet::requests().clear();FakeNet::releaseAt()=gap;FakeNet::holdOpen()=true;connectBudget=5000;FakeNet::connectMs()=0;}
int main(){
 reset(12000);
 {freeink::SecureHttpClient http;SET_TIMEOUT;http.setInsecure();assert(http.begin("https://fixture.invalid/catalog"));assert(http.GET()==200);assert(http.responseComplete()&&http.getString()=="ok");assert(FakeNet::requests().size()==1);assert(observedConnect==5000);assert(millis()==12000);}
 reset(12000);
 {freeink::SecureHttpClient http;SET_TIMEOUT;assert(http.begin("https://fixture.invalid/catalog"));assert(http.GET([](const uint8_t*,size_t){return true;},[]{return millis()>=50;})<0);assert(http.aborted());assert(millis()<=51);assert(observedConnect==5000);}
 reset(60001);
 {freeink::SecureHttpClient http;SET_TIMEOUT;assert(http.begin("https://fixture.invalid/catalog"));assert(http.GET()<0);assert(millis()==OrbifyRefreshNetwork::READ_IDLE_MS);assert(FakeNet::requests().size()==1);}
 reset(0);
 {freeink::SecureHttpClient http;SET_TIMEOUT;assert(http.begin("http://fixture.invalid/catalog"));assert(http.GET()==200);assert(FakeNet::connectMs()==5000);}
 reset(0);connectBudget=0;
 {freeink::SecureHttpClient http;http.setTimeout(17000);assert(http.begin("https://fixture.invalid/catalog"));assert(http.GET()==200);assert(observedConnect==17000);}
 puts("PASS connected HTTP: 12-second path gap, one request; 5-second connect budget; prompt cancellation; bounded idle failure; non-refresh policy retained");
}
'''.replace('SET_TIMEOUT',selector)
with tempfile.TemporaryDirectory() as tmp:
 p=Path(tmp);shutil.copytree(sdk/'test/host/stubs',p/'stubs')
 f=p/'stubs/WiFiClient.h';s=f.read_text().replace('struct FakeNet {','struct FakeNet {\n static unsigned long& releaseAt(){static unsigned long value=0;return value;}')
 s=s.replace('void setConnectionTimeout(unsigned long) {}','void setConnectionTimeout(unsigned long value){FakeNet::connectMs()=value;}')
 s=s.replace('struct FakeNet {','struct FakeNet {\n static unsigned long& connectMs(){static unsigned long value=0;return value;}')
 s=s.replace('int available() override { return open_ ?','int available() override { if(millis()<FakeNet::releaseAt())return 0;return open_ ?');f.write_text(s)
 f=p/'stubs/Client.h';s=f.read_text().replace('void setTimeout(unsigned long) {}','void setTimeout(unsigned long value){testTimeout=value;}\n unsigned long getTimeout()const{return testTimeout;}\n private: unsigned long testTimeout=0;');f.write_text(s)
 shutil.copy2(header,p/'SecureHttpClient.h');(p/'test.cpp').write_text(program)
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-I'+str(p/'stubs'),'-I'+str(p),'-I'+str(sdk/'include'),'-I'+str(repo/'xteink/orbify'),str(p/'test.cpp'),'-o',str(p/'test')],check=True)
 subprocess.run([str(p/'test')],check=True)
