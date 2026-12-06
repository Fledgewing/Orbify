#!/usr/bin/env python3
"""Compile actual Wi-Fi initialization and MicroLink task allocation tables."""
import ast,os,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[2]
source=Path(sys.argv[1]) if len(sys.argv)>1 else root/'xteink/tailnet/shim/TailnetWifiMem.c'
s=source.read_text();policy=Path(sys.argv[2]) if len(sys.argv)>2 else root/'xteink/tailnet/tailnet_build.py'
table=ast.parse(policy.read_text())
values=next(n.value for n in table.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='SWITCHES' for t in n.targets))
switches={ast.literal_eval(k):ast.literal_eval(v) for k,v in zip(values.keys,values.values) if isinstance(k,ast.Constant) and (k.value.startswith('TAILNET_WIFI_') or k.value in ('ML_LITE_TASKS','ML_LITE_NO_DIRECT','ML_TASK_TUNNEL_STACK'))}
a=s.index('typedef struct {');b=s.index('#if TAILNET_WIFI_ALLOC_COUNT',a)
c=s.index('static int lower(');e=s.index('\n#endif',c)
f=s.index('esp_err_t __real_esp_wifi_init(')
code=s[a:b]+s[c:e]+s[f:]
ml=root/'xteink/third_party/microlink/components/microlink'
header=(ml/'include/microlink_internal.h').read_text()
header=header[header.index('/* Task configuration */'):header.index('// Was a bare')]
creation=(ml/'src/microlink.c').read_text()
start=creation.index('    static const struct {\n        TaskFunction_t fn;')
creation=creation[start:creation.index('    };',start)+6]
tasks_preamble="""
using TaskFunction_t=void(*)(void*);using UBaseType_t=unsigned;using BaseType_t=int;
void ml_net_io_task(void*){} void ml_tunnel_task(void*){} void ml_derp_tx_task(void*){}
void ml_coord_task(void*){} void ml_wg_mgr_task(void*){}
#define ML_TASK_BIT_NET_IO 1
#define ML_TASK_BIT_DERP_TX 2
#define ML_TASK_BIT_WG_MGR 4
#define ML_TASK_BIT_COORD 8
"""
with tempfile.TemporaryDirectory() as directory:
 d=Path(directory)
 for column in (0,1,2):
  defines='\n'.join('#define '+k+' '+str(v[column]) for k,v in switches.items() if v[column] is not None)
  flags='''
#include <cstdint>
#include <cstddef>
#include <cstdio>
#include <cassert>
#include <algorithm>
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
int main(){wifi_init_config_t cfg;
 // Arduino's real caller overrides the SDK static defaults before our wrapper.
 cfg.static_rx_buf_num=4;cfg.static_tx_buf_num=0;cfg.tx_buf_type=1;
 assert(__wrap_esp_wifi_init(&cfg)==0);
 EXPECT
 freeBytes=3500;assert(__wrap_esp_wifi_init(&cfg)==ESP_ERR_NO_MEM);
}
'''
  if column:
   main=main.replace('EXPECT','''assert(observed.static_rx_buf_num==2&&observed.dynamic_rx_buf_num>=2&&observed.dynamic_tx_buf_num>=1);
 // The prior idle/stack-only model omitted the driver's variable-size DMA
 // copies. Exercise the actual initialized limits against the measured live
 // baseline, including bounded crypto DMA and two small C++ work buffers.
 const long baseline=64200,frame=2304,crypto=2*1600,software=8192;
 const long burst=(observed.dynamic_rx_buf_num+observed.dynamic_tx_buf_num)*frame;
 long remaining=baseline-crypto-software,low=remaining;
 bool allocationFailed=false;
 // Runtime SDK-copy seam: permit every configured frame to be retained at
 // once. Admission must bound the lowest free value, not the idle average.
 for(int i=0;i<observed.dynamic_rx_buf_num+observed.dynamic_tx_buf_num;++i){
   if(remaining<frame){allocationFailed=true;break;}
   remaining-=frame;low=std::min(low,remaining);
 }
 assert(!allocationFailed&&low>=32768);
 printf("PASS bounded S3 driver burst: DMA-copy capacity=%ld budget remainder=%ld B\\n",burst,remaining);
 unsigned stacks=0;for(const auto& task:tasks)stacks+=task.stack;
 assert(sizeof(tasks)/sizeof(tasks[0])==3&&stacks==33280);
 const unsigned saving=43008-stacks+(4-observed.static_rx_buf_num)*1600;
 assert(saving==12928);
 printf("PASS S3 active Arduino driver + actual MicroLink task table: stacks=%u driver/task saving=%u (not a full heap model)\\n",stacks,saving);
 cfg=wifi_init_config_t{};assert(__wrap_esp_wifi_init(&cfg)==0);
 assert(observed.static_tx_buf_num==4&&observed.static_rx_buf_num==2); // alternate SDK-static caller
''')
  else:main=main.replace('EXPECT','assert(observed.static_tx_buf_num==0&&observed.static_rx_buf_num==2&&observed.dynamic_tx_buf_num==4);')
  (d/'test.cpp').write_text(flags+defines+'\n'+tasks_preamble+header+creation+code+main)
  subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-I'+str(root/'xteink/orbify/core'),str(d/'test.cpp'),'-o',str(d/'test')],check=True)
  subprocess.run([str(d/'test')],check=True)
