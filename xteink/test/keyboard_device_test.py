#!/usr/bin/env python3
"""X4 Pro portrait keyboard -> real UC8279 driver -> recorded controller commands."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

checkout = Path(sys.argv[1]).resolve()
lib = checkout / 'freeink-sdk/libs/display/FreeInkDisplay'
host = lib / 'test/host'
gfx = (checkout / 'lib/GfxRenderer/GfxRenderer.cpp').read_text()
# Compile the production rotation/alignment code, rather than a portrait stub.
rotate = gfx[gfx.index('static inline void rotateCoordinates('):gfx.index('enum class TextRotation')]
activity = (checkout / 'src/activities/util/KeyboardEntryActivity.cpp').read_text()
begin = activity.index('  if (firstPaint) renderer.displayBuffer(HalDisplay::FAST_REFRESH);')
end = activity.index('  painted = true;', begin)
present = activity[begin:end]
code = r'''
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>
#define private public
#include "FreeInkDisplay.h"
#undef private
struct GfxRenderer { enum Orientation {Portrait, LandscapeClockwise, PortraitInverted, LandscapeCounterClockwise}; };
''' + rotate + r'''
using namespace freeink;
FreeInkDisplay display(12,11,13,18,14,6);
auto& bus = display._bus;
uint8_t* pixels = nullptr;
struct HalDisplay { enum { FAST_REFRESH }; };
struct Renderer {
  void displayBuffer(int) { display.displayBuffer(FreeInkDisplay::FAST_REFRESH, false); }
  void displayWindow(int x, int y, int w, int h) {
    auto r = screenRectToAlignedMemRect(GfxRenderer::Portrait,x,y,w,h,800,480);
    assert(r.valid);
    display.displayWindow(r.x,r.y,r.w,r.h,false);
  }
} renderer;
void present(bool firstPaint) {
  // The production keyboard's dirty box includes the full-width field plus
  // feedback key. In portrait this covers ALL native gate rows.
  struct {int left=0,top=100,right=480,bottom=740;} dirty;
''' + present + r'''
}
void dot(int x,int y) {
  int px,py;
  rotateCoordinates(GfxRenderer::Portrait,x,y,&px,&py,800,480);
  pixels[py*100+px/8] ^= 0x80 >> (px%8);
}
int main() {
  BoardConfig::ACTIVE.displayController = BoardConfig::DisplayController::UC8279;
  display.begin();
  pixels = display.getFrameBuffer();
  std::memset(pixels,0xff,48000);
  // An unchanged full-width underline, as drawn by GUI.drawTextField.
  for (int x=20;x<460;++x) dot(x,150);
  present(true);
  bus.clear();
  // Touch-down key feedback, then text insertion, then feedback removal.
  for (int phase=0;phase<3;++phase) {
    if (phase!=1) for (int x=25;x<60;++x) for(int y=560;y<610;++y) dot(x,y);
    else for (int x=235;x<250;++x) for(int y=110;y<135;++y) dot(x,y);
    present(false);
    bool fast=false, refresh=false, window=false;
    for(const auto& write:bus.writes) {
      if(write.command==0xe5) {assert(write.bytes[0]==0x5a);fast=true;}
      if(write.command==0x90) {
        assert(write.bytes.size()==9);
        const auto& b=write.bytes;
        int first=(b[4]<<8)|b[5], last=(b[6]<<8)|b[7];
        assert(last-first+1<480 && "keyboard still scans every X4 Pro gate row");
        // Assert exact coverage too: a tiny window that clips the glyph/key
        // must not satisfy the latency regression.
        assert(first==(phase==1 ? 350 : 540));
        assert(last==(phase==1 ? 364 : 574));
        int left=(b[0]<<8)|b[1], right=(b[2]<<8)|b[3];
        assert(left==(phase==1 ? 104 : 560));
        assert(right==(phase==1 ? 135 : 615));
        window=true;
      }
      if(write.command==0x12) refresh=true;
    }
    assert(fast && refresh && window);
    bus.clear();
  }
  present(false);
  for(const auto& write:bus.writes)
    assert(write.command!=0x12 && "unchanged feedback triggered another waveform");
  // Losing the controller baseline must retain the safe whole-panel fallback.
  display.requestResync(1);
  dot(260,115);
  present(false);
  bool gc=false;
  for(const auto& write:bus.writes)
    if(write.command==0xe5 && write.bytes[0]==0x1e) gc=true;
  assert(gc);
  puts("PASS X4 Pro keyboard: native gate window, FAST waveform, unchanged frame, resync fallback");
}
'''
with tempfile.TemporaryDirectory(prefix='keyboard-device-') as directory:
    root = Path(directory)
    for folder in ('src/driver', 'src/bus', 'src/lut', 'include'):
        (root/folder).mkdir(parents=True, exist_ok=True)
    for folder in ('src/driver','src/lut','include'):
        for path in (lib/folder).iterdir():
            if path.is_file():
                shutil.copy2(path, root/folder/path.name)
    for name in ('Arduino.h','BoardConfig.h','SPI.h','esp_heap_caps.h','sdkconfig.h'):
        shutil.copy2(host/'pro_stubs'/name, root/name)
    shutil.copy2(host/'pro_stubs/EpdBus.h',root/'src/bus/EpdBus.h')
    shutil.copy2(lib/'src/FreeInkDisplay.cpp',root/'src/FreeInkDisplay.cpp')
    (root/'test.cpp').write_text(code)
    subprocess.run([os.environ.get('CXX','c++'),'-std=c++17','-Wall','-Wextra',
                    '-Wno-unused-parameter','-Wno-unused-function','-DARDUINO=1',
                    '-DFREEINK_DEVICE_X4PRO=1','-DFREEINK_DRIVER_UC8279_X4=1','-DBOARD_HAS_PSRAM=1',
                    '-DEINK_DISPLAY_SINGLE_BUFFER_MODE=1','-I'+str(root),'-I'+str(root/'include'),
                    str(root/'test.cpp'),str(root/'src/FreeInkDisplay.cpp'),
                    str(root/'src/driver/Uc8279X4Driver.cpp'),
                    '-o',str(root/'test')],check=True)
    subprocess.run([str(root/'test')],check=True)
