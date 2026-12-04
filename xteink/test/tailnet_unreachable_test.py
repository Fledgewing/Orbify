#!/usr/bin/env python3
"""Exercise the production lwIP wrapper: a known peer is not a WireGuard session."""
import os
import re
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
for relative in ("xteink/orbify/RefreshRunner.cpp","xteink/tailnet/shim/TailnetResolver.cpp"):
    assert not re.search(r"tailnet_peer_ready\s*\([^,]+,\s*0\s*\)",(root/relative).read_text()), "zero-length second wait returned"
with tempfile.TemporaryDirectory() as directory:
    out = Path(directory)
    files = {
        'lwip/netdb.h': '#include <netdb.h>\n#include <arpa/inet.h>\ntypedef struct in_addr ip4_addr_t;\n#define ip4addr_aton inet_aton\n',
        'lwip/sockets.h': '#include <sys/socket.h>\n#include <arpa/inet.h>\n#define lwip_ntohl ntohl\n#define lwip_ntohs ntohs\n',
        'freertos/FreeRTOS.h': '#pragma once\nusing TaskHandle_t=void*;\n',
        'freertos/task.h': '#include "FreeRTOS.h"\ninline TaskHandle_t xTaskGetCurrentTaskHandle(){return (void*)1;}\n',
        'esp_log.h': 'inline unsigned esp_log_timestamp(){return 0;}\n',
        'test.cpp': r'''
#include <cassert>
#include <cerrno>
#include <arpa/inet.h>
#include <netdb.h>
#include "RefreshNetwork.h"
#include "Tailnet.h"
static bool ready=false;
static unsigned calls=0,budget=0;
static OrbifyRefreshNetwork::Failure recordedFailure=OrbifyRefreshNetwork::Failure::None;
namespace OrbifyRefreshNetwork {void fail(Failure value){recordedFailure=value;}void tunnelWait(bool){}}
extern "C" unsigned booksync_http_budget_ms(){return 5000;}
extern "C" bool tailnet_lwip_started(){return true;}
extern "C" bool tailnet_enabled(){return true;}
extern "C" uint32_t tailnet_resolve(const char*){return 0;}
extern "C" bool tailnet_start_on_demand(const char*){return false;}
extern "C" bool tailnet_wait_connected_for(const char*,uint32_t){return true;}
extern "C" void tailnet_log_emit(const char*,...){} // Never print target addresses.
extern "C" bool tailnet_ensure_peer(uint32_t,uint32_t timeout){budget=timeout;return ready;}
extern "C" bool tailnet_peer_ready(uint32_t,uint32_t){assert(false && "second zero-length session wait");return ready;}
extern "C" int __real_lwip_connect(int,const sockaddr*,socklen_t){++calls;return 0;}
extern "C" int __real_lwip_getaddrinfo(const char*,const char*,const addrinfo*,addrinfo**){return EAI_FAIL;}
extern "C" int __wrap_lwip_connect(int,const sockaddr*,socklen_t);
int main(){
 sockaddr_in addr{};addr.sin_family=AF_INET;addr.sin_addr.s_addr=htonl(0x64400001u);
 assert(__wrap_lwip_connect(1,reinterpret_cast<sockaddr*>(&addr),sizeof(addr))==-1);
 assert(errno==EHOSTUNREACH && calls==0 && budget==30000);
 assert(recordedFailure==OrbifyRefreshNetwork::Failure::Tunnel);
 ready=true;
 assert(__wrap_lwip_connect(1,reinterpret_cast<sockaddr*>(&addr),sizeof(addr))==0 && calls==1);
}
'''}
    for name, value in files.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
    subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-Wall', '-Wextra', '-I' + str(out),
                    '-I' + str(root / 'xteink/orbify'), '-I' + str(root / 'xteink/tailnet/shim'),
                    str(out / 'test.cpp'), os.environ.get('BOOKSYNC_TEST_RESOLVER', str(root / 'xteink/tailnet/shim/TailnetResolver.cpp')),
                    '-o', str(out / 'test')], check=True)
    subprocess.run([str(out / 'test')], check=True)
print('tailnet-unreachable: known peer without session fails before TCP; 30000 ms session budget; no second wait')
