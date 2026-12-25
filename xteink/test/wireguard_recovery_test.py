#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile the pinned WireGuard service with deterministic transport/time seams."""
from pathlib import Path
import os,re,runpy,subprocess,sys,tempfile
repo=Path(__file__).resolve().parents[2]
source=repo/'xteink/third_party/microlink/components/microlink/components/wireguard_lwip/src/wireguardif.c'
api=runpy.run_path(str(repo/'xteink/tailnet/packet_sources.py'))
with tempfile.TemporaryDirectory() as tmp:
 p=Path(tmp);generated=api['prepare_wireguard'](source,p/'wireguardif.c');text=source.read_text() if len(sys.argv)>1 and sys.argv[1]=='--before' else generated.read_text()
 def function(name):
  m=re.search(r'static bool '+name+r'\([^\n]*\) \{',text);start=m.start();return text[start:text.index('\n}',start)+2]
 program=r'''
#include "TailnetWgRecovery.h"
#include <cassert>
#include <cstring>
#include <cstdio>
#define LOG_LOCAL_LEVEL 0
#define ESP_LOG_DEBUG 4
#define ESP_LOGD(...) do{}while(0)
int esp_log_level_get(const char*){return 0;}
#define WG_TAG "test"
#define IPADDR_STRLEN_MAX 16
#define REJECT_AFTER_TIME 180
#define MAX_TIMER_HANDSHAKES 18
uint32_t now=1000,booksync_wg_unanswered[2];unsigned handshakes=0,lockDepth=0;
struct keypair {bool valid=true,initiator=false;uint32_t keypair_millis=0;};
struct wireguard_peer {keypair next_keypair,curr_keypair,prev_keypair;uint32_t ip=1,connect_ip=1,last_initiation_tx=0;unsigned port=1,connect_port=1,handshake_attempts=0,keepalive_interval=25;bool active=true,send_handshake=false;unsigned char public_key[32]={0};};
struct wireguard_device {void* netif=nullptr;};
void wg_state_lock(){++lockDepth;}void wg_state_unlock(){assert(lockDepth);--lockDepth;}
uint32_t wireguard_sys_now(){return now;}bool wireguard_expired(uint32_t at,uint32_t seconds){return now-at>=seconds*1000;}
bool wireguardif_can_send_initiation(wireguard_peer* p){return !p->last_initiation_tx||now-p->last_initiation_tx>=5000;}
bool should_reset_peer(wireguard_peer*){return false;}bool should_destroy_current_keypair(wireguard_peer*){return false;}
bool should_send_keepalive(wireguard_peer*){return false;}void wireguardif_send_keepalive(wireguard_device*,wireguard_peer*){}
void keypair_destroy(keypair* k){k->valid=false;}void ip_addr_set_any(bool,uint32_t* p){*p=0;}
void ipaddr_ntoa_r(uint32_t*,char* out,unsigned){*out=0;}
void wireguard_start_handshake(void*,wireguard_peer* p){assert(!lockDepth);assert(p->curr_keypair.valid);++handshakes;++p->handshake_attempts;p->last_initiation_tx=now;p->send_handshake=false;}
FUNCTIONS
int main(){
 wireguard_device device;wireguard_peer peer;
 booksync_wg_data_sent(&booksync_wg_unanswered[0],now,false,0);assert(!booksync_wg_unanswered[0]);
 booksync_wg_data_sent(&booksync_wg_unanswered[0],now,true,0);assert(booksync_wg_unanswered[0]==16000);
 now=12000;booksync_wg_data_sent(&booksync_wg_unanswered[0],now,true,0);assert(booksync_wg_unanswered[0]==16000);
 now=15999;assert(wireguardif_service_peer(&device,&peer,0));assert(!handshakes);
 now=16000;assert(wireguardif_service_peer(&device,&peer,0));assert(handshakes==1);assert(peer.ip==0&&peer.connect_ip==1);assert(peer.curr_keypair.valid);assert(booksync_wg_unanswered[0]==21000);
 now=20999;wireguardif_service_peer(&device,&peer,0);assert(handshakes==1);
 now=21000;wireguardif_service_peer(&device,&peer,0);assert(handshakes==2);
 booksync_wg_data_sent(&booksync_wg_unanswered[0],now,true,0);booksync_wg_received(&booksync_wg_unanswered[0]);now+=20000;wireguardif_service_peer(&device,&peer,0);assert(handshakes==2);
 booksync_wg_data_sent(&booksync_wg_unanswered[0],now,true,0);peer.handshake_attempts=MAX_TIMER_HANDSHAKES;now+=15000;wireguardif_service_peer(&device,&peer,0);assert(handshakes==2);assert(!booksync_wg_unanswered[0]);
 uint32_t deadline=0;booksync_wg_data_sent(&deadline,UINT32_MAX-5000,true,333);assert(!booksync_wg_recovery_due(&deadline,10000));assert(booksync_wg_recovery_due(&deadline,10332));assert(!booksync_wg_recovery_due(&deadline,20000));
 puts("PASS WireGuard unanswered data: bounded recovery with valid responder keys, DERP fallback, keys preserved, RX clears, five-second retry/cap, keepalive exclusion and clock wrap");
}
'''.replace('FUNCTIONS',function('should_send_initiation')+'\n'+function('wireguardif_service_peer'))
 (p/'test.cpp').write_text(program)
 subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-O2','-I'+str(repo/'xteink/tailnet/shim'),str(p/'test.cpp'),'-o',str(p/'test')],check=True)
 subprocess.run([str(p/'test')],check=True)
