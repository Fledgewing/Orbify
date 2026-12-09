#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the production logger with a disconnected HWCDC queue after warm reset."""
from pathlib import Path
import subprocess
import sys
import tempfile

up = Path(sys.argv[1])
source = (up / 'lib/Logging/Logging.cpp').read_text()
# Compile the actual translation unit using a narrow transport/header double.
source = source.replace('#include "Logging.h"', '#include <Logging.h>')
source = source.replace('#include "../../src/orbify/core/PrivateLog.h"', '#include <PrivateLog.h>')
with tempfile.TemporaryDirectory() as directory:
    out = Path(directory)
    (out / 'Logging.h').write_text('''#pragma once
#include <algorithm>
#include <cstdint>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <string>
#define RTC_NOINIT_ATTR
#define FREEINK_LOG_TRANSPORT 0
#define FREEINK_LOG_TRANSPORT_ROM_PRINTF 2
#define ARDUINO_USB_MODE 1
#define ARDUINO_USB_CDC_ON_BOOT 1
extern std::string serialOutput,romOutput;
struct Port {void print(const char* text){serialOutput+=text;}};
extern Port logSerial;
inline unsigned long millis(){return 10;}
void logPrintf(const char*,const char*,const char*,...);
''')
    (out / 'PrivateLog.h').write_text('#pragma once\n#include <cstddef>\nnamespace orbify::logging {inline void redact(char*,size_t){}}\n')
    (out / 'BoardConfig.h').write_text('#pragma once\n')
    (out / 'esp_rom_sys.h').write_text('int esp_rom_printf(const char*,...);\n')
    (out / 'logger.cpp').write_text(source)
    (out / 'test.cpp').write_text('''#include <Logging.h>
#include <cassert>
std::string serialOutput,romOutput;Port logSerial;
int esp_rom_printf(const char* fmt,...){char text[512];va_list args;va_start(args,fmt);int n=vsnprintf(text,sizeof(text),fmt,args);va_end(args);romOutput+=text;return n;}
int main(){
 logPrintf("INF","MEM","heap free=%u\\n",123u);
 logPrintf("ERR","ORB","Refresh memory stop\\n");
#if FREEINK_MCU_S3
 assert(serialOutput.empty());assert(romOutput.find("[MEM] heap free=123")!=std::string::npos);
 assert(romOutput.find("[ERR] [ORB] Refresh memory stop")!=std::string::npos);
#else
 assert(romOutput.empty());assert(!serialOutput.empty());
#endif
}
''')
    for s3 in (0, 1):
        exe = out / 'test'
        subprocess.run(['c++', '-std=c++17', f'-DFREEINK_MCU_S3={s3}', '-I'+str(out),
                        str(out/'logger.cpp'), str(out/'test.cpp'), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
print('refresh serial: S3 MEM/error logs bypass HWCDC; other transports retained')
