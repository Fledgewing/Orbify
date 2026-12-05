#!/usr/bin/env python3
"""Compile the production Wi-Fi tier/initializer at the S3 static-TX seam."""
import ast,os,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[2]
source=Path(sys.argv[1]) if len(sys.argv)>1 else root/'xteink/tailnet/shim/TailnetWifiMem.c'
s=source.read_text();table=ast.parse((root/'xteink/tailnet/tailnet_build.py').read_text())
values=next(n.value for n in table.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='SWITCHES' for t in n.targets))
switches={ast.literal_eval(k):ast.literal_eval(v) for k,v in zip(values.keys,values.values) if isinstance(k,ast.Constant) and k.value.startswith('TAILNET_WIFI_')}
a=s.index('typedef struct {');b=s.index('#if TAILNET_WIFI_ALLOC_COUNT',a)
c=s.index('static int lower(');e=s.index('\n#endif',c)
f=s.index('esp_err_t __real_esp_wifi_init(')
code=s[a:b]+s[c:e]+s[f:]
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory)
 for column in (0,1,2):
  defines='\n'.join('#define '+k+' '+str(v[column]) for k,v in switches.items())
  flags='''
#include <cstdint>
#include <cstddef>
#include <cstdio>
#include <cassert>
#include "HeapBudget.h"
#define BOARD_HAS_PSRAM 1
#define MALLOC_CAP_INTERNAL 1
#define MALLOC_CAP_8BIT 2
#define WIFI_INIT_CONFIG_MAGIC 123
#define ESP_ERR_NO_MEM -1
#define TAILNET_WIFI_SMALL_BUFFERS 1
#define TAILNET_WIFI_PARKED_TIER 0
#define TAILNET_STACK_LOG 0
using esp_err_t=int;
struct wifi_init_config_t {int magic=123,static_rx_buf_num=8,dynamic_rx_buf_num=32,dynamic_tx_buf_num=32,static_tx_buf_num=8,tx_buf_type=0,ampdu_tx_enable=1,ampdu_rx_enable=1,rx_ba_win=16,rx_mgmt_buf_num=5,nvs_enable=1;};
size_t freeBytes=100000,largest=50000;wifi_init_config_t observed;
size_t heap_caps_get_free_size(unsigned){return freeBytes;}
size_t heap_caps_get_largest_free_block(unsigned){return largest;}
void tailnet_log_emit(const char*,...){}
uint32_t tailnet_network_boot_target(){return 0;}
bool tailnet_wifi_parked_boot(uint32_t){return false;}
esp_err_t __real_esp_wifi_init(const wifi_init_config_t* cfg){observed=*cfg;return 0;}
'''
  main=r'''
int main(){wifi_init_config_t cfg;assert(__wrap_esp_wifi_init(&cfg)==0);
 EXPECT
 freeBytes=3500;assert(__wrap_esp_wifi_init(&cfg)==ESP_ERR_NO_MEM);
}
'''
  if column:
   main=main.replace('EXPECT','''assert(observed.static_tx_buf_num==4&&observed.static_rx_buf_num==4);
 const unsigned saving=((8-observed.static_rx_buf_num)+(8-observed.static_tx_buf_num))*1600;
 assert(saving==12800);
 printf("PASS S3 driver config: static RX/TX 8/8 -> 4/4; buffer model saving=%u, recorded free/min replay=%u/%u (counterfactual only)\\n",saving,23468+saving,4080+saving);
 cfg.tx_buf_type=1;assert(__wrap_esp_wifi_init(&cfg)==0&&observed.dynamic_tx_buf_num==16);''')
  else:main=main.replace('EXPECT','assert(observed.static_tx_buf_num==8&&observed.static_rx_buf_num==2);')
  (d/'test.cpp').write_text(flags+defines+'\n'+code+main)
  subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-I'+str(root/'xteink/orbify/core'),str(d/'test.cpp'),'-o',str(d/'test')],check=True)
  subprocess.run([str(d/'test')],check=True)
